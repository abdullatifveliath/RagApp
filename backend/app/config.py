"""Application settings, loaded from environment variables (or a .env file).

pydantic-settings maps each field to an env var of the same name, case-insensitive:
`database_url` <- DATABASE_URL, `cors_origins` <- CORS_ORIGINS, and so on.
"""

import json
from functools import lru_cache
from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Infrastructure. One Postgres holds everything: users, chats, and the document chunks
    # with their embeddings (via the pgvector extension).
    database_url: str = "postgresql+psycopg://rag:rag@localhost:5432/rag"
    upload_dir: str = "./data/uploads"
    # Which websites may call this API from the browser. Comma-separated, e.g.
    # CORS_ORIGINS=https://docchat.netlify.app,http://localhost:3000
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:3000"]

    # Claude. The API key itself is read by the SDK from ANTHROPIC_API_KEY.
    claude_model: str = "claude-haiku-5-5"
    claude_effort: str = "medium"  # low | medium | high | xhigh | max
    claude_max_tokens: int = 16000

    # RAG knobs
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384  # must match the model; bge-small makes 384-number vectors
    # Chunks the model embeds at once. Memory grows with it: measured in the Docker image,
    # 8 peaks around 415 MB in total and 32 around 590 MB, so 8 is what fits Render's free
    # 512 MB. Raise it on a bigger server for faster uploads.
    embed_batch_size: int = 8
    chunk_size: int = 1000  # characters per chunk
    chunk_overlap: int = 200  # characters shared between neighbouring chunks
    top_k: int = 5  # chunks retrieved per question
    history_turns: int = 6  # previous messages sent to Claude for follow-up questions
    max_upload_mb: int = 20

    # Accounts
    session_days: int = 30  # how long a login lasts before the user must sign in again
    # The admin account, created (or its password reset) at API startup. Leave unset for none.
    # Set these in .env, which is git-ignored, never in code.
    admin_email: str | None = None
    admin_password: str | None = None

    @field_validator("database_url")
    @classmethod
    def _use_psycopg3(cls, url: str) -> str:
        """Hosts like Neon and Render hand out URLs starting "postgresql://" or "postgres://".
        SQLAlchemy reads those as "use psycopg2", which isn't installed; we use psycopg 3."""
        for prefix in ("postgresql://", "postgres://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix) :]
        return url

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value):
        if isinstance(value, str):
            # Also accept the older JSON form: ["http://a", "http://b"]
            value = json.loads(value) if value.lstrip().startswith("[") else value.split(",")
        # "https://x.netlify.app/" and "https://x.netlify.app" are the same origin to a user,
        # but only the second matches what the browser sends.
        return [origin.strip().rstrip("/") for origin in value if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
