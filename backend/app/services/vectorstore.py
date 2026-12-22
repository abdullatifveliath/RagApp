"""Step 3 of RAG: store embeddings and find the nearest ones to a question.

The vectors live in Postgres itself, in the `chunks` table, thanks to the pgvector extension:
no separate vector database to host. Each row holds a chunk's text, its page, the document it
came from, and its embedding. A question is answered with plain SQL:

    SELECT ... FROM chunks JOIN documents ...
    WHERE document_id IN (...)              -- only the asking user's documents
    ORDER BY embedding <=> :question_vector  -- <=> is cosine distance
    LIMIT 5

The `VectorStore` protocol keeps the rest of the app independent of how this is done, and
lets the tests use an in-memory fake.
"""

from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import Chunk as ChunkRow
from app.models import Document
from app.services.chunking import Chunk


@dataclass
class Hit:
    text: str
    document_id: str
    filename: str
    page: int | None
    score: float  # cosine similarity, 1.0 = identical


class VectorStore(Protocol):
    def add(
        self, document_id: str, filename: str, chunks: list[Chunk], embeddings: list[list[float]]
    ) -> None: ...

    def query(
        self, embedding: list[float], k: int, document_ids: list[str] | None = None
    ) -> list[Hit]: ...

    def delete_document(self, document_id: str) -> None: ...


class PgVectorStore:
    """Opens its own short-lived sessions: it's called both from requests and from the
    background ingestion thread, which have no shared session."""

    def __init__(self, session_factory: Callable[[], Session] = SessionLocal):
        self._session = session_factory

    def add(self, document_id, filename, chunks, embeddings) -> None:
        # filename isn't stored per chunk: query() joins it from the documents table.
        with self._session() as db:
            db.add_all(
                ChunkRow(
                    document_id=document_id,
                    chunk_index=c.index,
                    page=c.page,
                    text=c.text,
                    embedding=vector,
                )
                for c, vector in zip(chunks, embeddings, strict=True)
            )
            db.commit()

    def query(self, embedding, k, document_ids=None) -> list[Hit]:
        distance = ChunkRow.embedding.cosine_distance(embedding)
        stmt = (
            select(ChunkRow.text, ChunkRow.document_id, ChunkRow.page, Document.filename, distance)
            .join(Document, Document.id == ChunkRow.document_id)
            .order_by(distance)
            .limit(k)
        )
        if document_ids is not None:
            stmt = stmt.where(ChunkRow.document_id.in_(document_ids))
        with self._session() as db:
            rows = db.execute(stmt).all()
        return [
            Hit(text=text, document_id=doc_id, filename=filename, page=page, score=round(1 - d, 4))
            for text, doc_id, page, filename, d in rows
        ]

    def delete_document(self, document_id: str) -> None:
        with self._session() as db:
            db.execute(delete(ChunkRow).where(ChunkRow.document_id == document_id))
            db.commit()


@lru_cache
def get_vector_store() -> VectorStore:
    return PgVectorStore()
