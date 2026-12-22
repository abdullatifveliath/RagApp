import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.config import get_settings
from app.db import get_db
from app.models import Document, User
from app.queue import JobQueue, get_queue
from app.schemas import DocumentOut
from app.services.chunking import SUPPORTED_EXTENSIONS
from app.services.ingestion import ingest_document
from app.services.vectorstore import VectorStore, get_vector_store

# Every route needs a logged-in user, and only ever sees that user's documents.
router = APIRouter(prefix="/api/documents", tags=["documents"])


def get_own_document(
    document_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Document:
    """The document, if it exists AND belongs to the caller. Another user's document gets the
    same 404 as a missing one, so ids can't be probed."""
    doc = db.get(Document, document_id)
    if doc is None or doc.user_id != user.id:
        raise HTTPException(404, "Document not found")
    return doc


@router.post("", response_model=DocumentOut, status_code=status.HTTP_202_ACCEPTED)
async def upload_document(
    file: UploadFile,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    queue: JobQueue = Depends(get_queue),
):
    """Save the file, record it as 'queued', and hand the heavy work to the background queue.

    Returns 202 Accepted: the request succeeded, but processing happens later.
    """
    s = get_settings()
    filename = Path(file.filename or "upload").name  # strip any client-supplied path
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise HTTPException(400, f"Unsupported file type. Allowed: {sorted(SUPPORTED_EXTENSIONS)}")

    upload_dir = Path(s.upload_dir)
    upload_dir.mkdir(parents=True, exist_ok=True)
    doc_id = str(uuid.uuid4())
    dest = upload_dir / f"{doc_id}{suffix}"  # never trust the user's filename on disk

    # Stream to disk in 1 MB pieces so a large upload never sits fully in memory.
    max_bytes = s.max_upload_mb * 1024 * 1024
    size = 0
    with dest.open("wb") as out:
        while piece := await file.read(1024 * 1024):
            size += len(piece)
            if size > max_bytes:
                out.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(413, f"File larger than {s.max_upload_mb} MB")
            out.write(piece)

    doc = Document(
        id=doc_id, user_id=user.id, filename=filename, stored_path=str(dest), size_bytes=size
    )
    db.add(doc)
    db.commit()

    queue.enqueue(ingest_document, doc_id)
    return doc


@router.get("", response_model=list[DocumentOut])
def list_documents(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.scalars(
        select(Document).where(Document.user_id == user.id).order_by(Document.created_at.desc())
    ).all()


@router.get("/{document_id}", response_model=DocumentOut)
def get_document(doc: Document = Depends(get_own_document)):
    return doc


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(
    doc: Document = Depends(get_own_document),
    db: Session = Depends(get_db),
    store: VectorStore = Depends(get_vector_store),
):
    store.delete_document(doc.id)  # vectors first, so no orphaned chunks remain searchable
    Path(doc.stored_path).unlink(missing_ok=True)
    db.delete(doc)
    db.commit()
