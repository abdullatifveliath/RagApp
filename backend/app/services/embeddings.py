"""Step 2 of RAG: turn text into vectors (embeddings).

Claude generates text but does not produce embeddings, so we use a separate embedding model.
FastEmbed runs BAAI/bge-small-en-v1.5 locally on CPU via ONNX: free, no extra API key,
~130 MB download on first use, 384-dimensional vectors. Texts with similar meaning end up
close together in that 384-d space, which is what makes semantic search work.

The `Embedder` protocol lets you swap in a hosted model (e.g. Voyage AI) without touching
the rest of the code, and lets tests use a fake.
"""

from functools import lru_cache
from typing import Protocol

from app.config import get_settings


class Embedder(Protocol):
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class FastEmbedEmbedder:
    def __init__(self, model_name: str, batch_size: int):
        from fastembed import TextEmbedding  # imported lazily: it's heavy

        self._model = TextEmbedding(model_name=model_name)
        self._batch_size = batch_size

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        # passage_embed / query_embed add the prefixes BGE models were trained with.
        return [
            vec.tolist() for vec in self._model.passage_embed(texts, batch_size=self._batch_size)
        ]

    def embed_query(self, text: str) -> list[float]:
        return next(iter(self._model.query_embed(text))).tolist()


@lru_cache
def get_embedder() -> Embedder:
    """Load the model once per process and reuse it."""
    s = get_settings()
    return FastEmbedEmbedder(s.embedding_model, s.embed_batch_size)
