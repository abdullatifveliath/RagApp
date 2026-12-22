"""The real pgvector store. Needs Postgres with the pgvector extension, so it runs in CI
(and locally with DATABASE_URL pointing at the docker compose Postgres); SQLite skips it."""

import pytest

from app.config import get_settings
from app.db import SessionLocal, engine
from app.models import Document
from app.services.chunking import Chunk
from app.services.vectorstore import PgVectorStore

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql", reason="needs Postgres with pgvector"
)


def one_hot(i: int) -> list[float]:
    v = [0.0] * get_settings().embedding_dim
    v[i] = 1.0
    return v


def test_add_query_filter_delete(client):  # the client fixture gives a fresh database
    with SessionLocal() as db:
        for doc_id, name in (("d1", "geo.md"), ("d2", "food.pdf")):
            db.add(Document(id=doc_id, filename=name, stored_path="-", size_bytes=1))
        db.commit()

    store = PgVectorStore()
    store.add(
        "d1",
        "geo.md",
        [Chunk("Paris", None, 0), Chunk("Berlin", None, 1)],
        [one_hot(0), one_hot(1)],
    )
    store.add("d2", "food.pdf", [Chunk("Pasta", 3, 0)], [one_hot(2)])

    hits = store.query(one_hot(1), k=2)
    assert hits[0].text == "Berlin" and hits[0].score == 1.0
    assert hits[0].filename == "geo.md"  # joined from the documents table

    only_d2 = store.query(one_hot(1), k=5, document_ids=["d2"])
    assert [(h.text, h.page, h.filename) for h in only_d2] == [("Pasta", 3, "food.pdf")]

    store.delete_document("d1")
    assert [h.text for h in store.query(one_hot(0), k=5)] == ["Pasta"]
