"""Test setup: real FastAPI app + real database, fake embedder / vector store / LLM / queue.

The database is SQLite by default (zero setup). CI sets DATABASE_URL to a real Postgres
(with pgvector) service container, so the same tests also run against Postgres there, plus
the pgvector-only tests that SQLite skips.
"""

import os
import tempfile

_tmp = tempfile.mkdtemp()
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_tmp}/test.db")
os.environ["UPLOAD_DIR"] = f"{_tmp}/uploads"
# A test-only admin account (the real one comes from .env and never appears in code).
ADMIN = {"email": "admin@example.com", "password": "admin-test-password"}
os.environ["ADMIN_EMAIL"] = ADMIN["email"]
os.environ["ADMIN_PASSWORD"] = ADMIN["password"]

import math  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import ratelimit  # noqa: E402
from app.db import Base, engine, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.queue import get_queue  # noqa: E402
from app.services.embeddings import get_embedder  # noqa: E402
from app.services.llm import get_llm  # noqa: E402
from app.services.vectorstore import Hit, get_vector_store  # noqa: E402


class FakeEmbedder:
    """Bag-of-letters vectors: crude, but similar texts get similar vectors."""

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * 26
        for ch in text.lower():
            if "a" <= ch <= "z":
                v[ord(ch) - 97] += 1
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]

    def embed_documents(self, texts):
        return [self._vec(t) for t in texts]

    def embed_query(self, text):
        return self._vec(text)


class FakeStore:
    def __init__(self):
        self.rows = []  # (document_id, filename, chunk, vector)

    def add(self, document_id, filename, chunks, embeddings):
        self.rows += [
            (document_id, filename, c, e) for c, e in zip(chunks, embeddings, strict=True)
        ]

    def query(self, embedding, k, document_ids=None):
        rows = [r for r in self.rows if not document_ids or r[0] in document_ids]
        scored = sorted(
            rows, key=lambda r: -sum(a * b for a, b in zip(r[3], embedding, strict=True))
        )
        return [
            Hit(text=c.text, document_id=d, filename=f, page=c.page, score=1.0)
            for d, f, c, _ in scored[:k]
        ]

    def delete_document(self, document_id):
        self.rows = [r for r in self.rows if r[0] != document_id]


class FakeLLM:
    def __init__(self):
        self.calls = []

    async def stream_answer(self, question, hits, history):
        self.calls.append({"question": question, "hits": hits, "history": history})
        for word in ["The ", "answer ", "is ", "42 ", "[1]."]:
            yield word


class FakeQueue:
    def __init__(self):
        self.jobs = []

    def enqueue(self, func, *args):
        self.jobs.append((func, args))


@pytest.fixture
def fakes():
    return {
        "embedder": FakeEmbedder(),
        "store": FakeStore(),
        "llm": FakeLLM(),
        "queue": FakeQueue(),
    }


@pytest.fixture
def client(fakes):
    Base.metadata.drop_all(engine)
    init_db()  # same setup as the app: on Postgres this also enables pgvector
    for limiter in ratelimit.ALL:
        limiter.clear()
    app.dependency_overrides = {
        get_embedder: lambda: fakes["embedder"],
        get_vector_store: lambda: fakes["store"],
        get_llm: lambda: fakes["llm"],
        get_queue: lambda: fakes["queue"],
    }
    with TestClient(app) as c:
        # Every request from this client is made as a logged-in user, "alice".
        c.headers.update(auth_headers(c, "alice@example.com"))
        yield c
    app.dependency_overrides = {}


def auth_headers(client, email, password="correct horse battery"):
    """Create an account and return the header that authenticates as it."""
    res = client.post("/api/auth/register", json={"email": email, "password": password})
    assert res.status_code == 201, res.text
    return {"Authorization": f"Bearer {res.json()['token']}"}


@pytest.fixture
def bob(client):
    """Headers for a second user, to check that users can't see each other's data."""
    return auth_headers(client, "bob@example.com")


@pytest.fixture
def admin(client):
    """Headers for the admin account, which the app creates at startup."""
    res = client.post("/api/auth/login", json=ADMIN)
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['token']}"}
