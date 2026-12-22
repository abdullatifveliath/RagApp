"""The question-answering endpoint, streamed with Server-Sent Events (SSE).

SSE is a simple one-way stream over plain HTTP: the server writes lines like
`event: token\\ndata: {...}\\n\\n` and the browser reads them as they arrive. That lets the
UI render Claude's answer word by word instead of waiting for the whole thing.

Events we send, in order:
  meta    {conversation_id}        - so a new chat knows its id
  sources [{index, filename, ...}] - the retrieved chunks (shown as citations)
  token   {text}                   - many of these: pieces of the answer
  done    {message_id}             - answer saved to Postgres
  error   {detail}                 - something failed mid-stream
"""

import json
import logging
from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.config import get_settings
from app.db import SessionLocal, get_db
from app.models import Conversation, Document, DocumentStatus, Message, User
from app.schemas import ChatRequest, ConversationOut, MessageOut, Source
from app.services.embeddings import Embedder, get_embedder
from app.services.llm import LLM, get_llm
from app.services.vectorstore import VectorStore, get_vector_store

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["chat"])


def get_session_factory() -> Callable[[], Session]:
    """The stream outlives the request-scoped session, so it opens its own."""
    return SessionLocal


def sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _own_conversation(db: Session, conversation_id: str, user: User) -> Conversation:
    """The conversation, if it belongs to the caller. Another user's chat gets the same 404 as
    a missing one."""
    conv = db.get(Conversation, conversation_id)
    if conv is None or conv.user_id != user.id:
        raise HTTPException(404, "Conversation not found")
    return conv


@router.get("/conversations", response_model=list[ConversationOut])
def list_conversations(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.scalars(
        select(Conversation)
        .where(Conversation.user_id == user.id)
        .order_by(Conversation.created_at.desc())
    ).all()


@router.get("/conversations/{conversation_id}/messages", response_model=list[MessageOut])
def list_messages(
    conversation_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return _own_conversation(db, conversation_id, user).messages


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(
    conversation_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    db.delete(_own_conversation(db, conversation_id, user))
    db.commit()


@router.post("/chat")
async def chat(
    req: ChatRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    embedder: Embedder = Depends(get_embedder),
    store: VectorStore = Depends(get_vector_store),
    llm: LLM = Depends(get_llm),
    session_factory: Callable[[], Session] = Depends(get_session_factory),
):
    s = get_settings()

    # 1. Find or create the conversation, and load recent history for follow-ups.
    if req.conversation_id:
        conv = _own_conversation(db, req.conversation_id, user)
    else:
        conv = Conversation(user_id=user.id, title=req.question[:80])
        db.add(conv)
        db.flush()
    history = [{"role": m.role, "content": m.content} for m in conv.messages][-s.history_turns :]

    # 2. Only search the user's own documents that finished processing. document_ids from the
    #    request can only narrow this list, never add someone else's document to it.
    ready = select(Document.id).where(
        Document.user_id == user.id, Document.status == DocumentStatus.READY
    )
    if req.document_ids:
        ready = ready.where(Document.id.in_(req.document_ids))
    doc_ids = list(db.scalars(ready))

    # 3. Retrieve: embed the question, then nearest-neighbour search (pgvector).
    #    Both calls are blocking CPU/network work, so run them off the event loop.
    hits = []
    if doc_ids:
        query_vec = await run_in_threadpool(embedder.embed_query, req.question)
        hits = await run_in_threadpool(store.query, query_vec, s.top_k, doc_ids)

    sources = [
        Source(
            index=i,
            document_id=h.document_id,
            filename=h.filename,
            page=h.page,
            text=h.text,
            score=h.score,
        ).model_dump()
        for i, h in enumerate(hits, start=1)
    ]

    db.add(Message(conversation_id=conv.id, role="user", content=req.question))
    db.commit()
    conv_id = conv.id

    # 4. Generate: stream Claude's answer, then save it.
    async def event_stream():
        yield sse("meta", {"conversation_id": conv_id})
        yield sse("sources", sources)
        answer = []
        try:
            async for text in llm.stream_answer(req.question, hits, history):
                answer.append(text)
                yield sse("token", {"text": text})
        except Exception:
            log.exception("LLM streaming failed")
            yield sse("error", {"detail": "The model request failed. Please try again."})
            return

        with session_factory() as session:
            msg = Message(
                conversation_id=conv_id, role="assistant", content="".join(answer), sources=sources
            )
            session.add(msg)
            session.commit()
            yield sse("done", {"message_id": msg.id})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
