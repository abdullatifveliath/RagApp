"""The background job: file -> chunks -> embeddings -> Postgres (pgvector).

Embedding a 300-page PDF can take a minute; doing that inside the HTTP request would block
the upload and time out. Instead the API saves the file, writes a row with status "queued",
hands `ingest_document` to the background queue (app/queue.py), and returns immediately.
The frontend polls the document's status until it's "ready".
"""

import logging
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.models import Document, DocumentStatus
from app.services.chunking import chunk_document
from app.services.embeddings import Embedder, get_embedder
from app.services.vectorstore import VectorStore, get_vector_store

log = logging.getLogger(__name__)

EMBED_BATCH = 32  # chunks embedded and saved per step (the model splits further: embed_batch_size)


def process_document(db: Session, doc: Document, embedder: Embedder, store: VectorStore) -> None:
    """Pure-ish pipeline, separated from the job wrapper so tests can call it directly."""
    s = get_settings()
    doc.status = DocumentStatus.PROCESSING
    doc.error = None
    db.commit()

    try:
        if not Path(doc.stored_path).exists():
            # Free hosts wipe their disk on restart; a file uploaded just before that is gone.
            raise ValueError(
                "The server restarted before this file was processed. Upload it again."
            )
        chunks = chunk_document(Path(doc.stored_path), s.chunk_size, s.chunk_overlap)
        if not chunks:
            raise ValueError(
                "No text could be extracted. Scanned PDFs need OCR before they can be indexed."
            )

        store.delete_document(doc.id)  # makes re-processing idempotent
        for start in range(0, len(chunks), EMBED_BATCH):
            batch = chunks[start : start + EMBED_BATCH]
            vectors = embedder.embed_documents([c.text for c in batch])
            store.add(doc.id, doc.filename, batch, vectors)

        doc.num_chunks = len(chunks)
        doc.status = DocumentStatus.READY
        log.info("Indexed %s: %d chunks", doc.filename, len(chunks))
    except Exception as exc:  # record the failure so the UI can show it
        log.exception("Ingestion failed for %s", doc.id)
        doc.status = DocumentStatus.FAILED
        doc.error = str(exc)[:1000]
    db.commit()


def ingest_document(document_id: str) -> None:
    """Background job entry point. Takes only an id and loads everything else itself,
    because the request that queued it (and its database session) is long gone."""
    with SessionLocal() as db:
        doc = db.get(Document, document_id)
        if doc is None:
            log.warning("Document %s vanished before ingestion", document_id)
            return
        process_document(db, doc, get_embedder(), get_vector_store())


def resume_unfinished(queue) -> None:
    """At startup, queue again any document that was waiting or half-processed when the
    server last stopped (free hosts restart and sleep often)."""
    with SessionLocal() as db:
        unfinished = db.scalars(
            select(Document.id)
            .where(Document.status.in_([DocumentStatus.QUEUED, DocumentStatus.PROCESSING]))
            .order_by(Document.created_at)
        ).all()
    for document_id in unfinished:
        queue.enqueue(ingest_document, document_id)
    if unfinished:
        log.info("Resuming %d unfinished document(s)", len(unfinished))
