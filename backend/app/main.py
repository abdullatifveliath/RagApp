import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.auth import ensure_admin
from app.config import get_settings
from app.db import SessionLocal, init_db
from app.queue import get_queue
from app.routers import admin, auth, chat, documents
from app.services.embeddings import get_embedder
from app.services.ingestion import resume_unfinished


@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.basicConfig(level=logging.INFO)
    init_db()
    with SessionLocal() as db:
        ensure_admin(db)
    # Load the embedding model in the background, so the server starts answering at once
    # but the first question or upload doesn't have to wait for the model either.
    # (dependency_overrides is how the tests swap in fakes; in production it's empty.)
    deps = app.dependency_overrides
    threading.Thread(
        target=_warm_up, args=(deps.get(get_embedder, get_embedder),), daemon=True
    ).start()
    resume_unfinished(deps.get(get_queue, get_queue)())
    yield


def _warm_up(load_embedder) -> None:
    try:
        load_embedder()
    except Exception:
        logging.getLogger(__name__).exception("Could not load the embedding model")


app = FastAPI(title="Chat with your documents", lifespan=lifespan)

# The browser calls the API from a different origin (localhost:3000 -> localhost:8000),
# so the API must explicitly allow it.
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(documents.router)
app.include_router(chat.router)


@app.get("/api/health")
def health():
    return {"status": "ok"}
