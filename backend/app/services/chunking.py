"""Step 1 of RAG: turn a file into small, overlapping text chunks.

Why chunk at all? An embedding is one vector for a whole piece of text. Embed a 50-page PDF
as one vector and every question looks "sort of similar" to it. Small chunks (~1000 chars)
give precise matches, and we only send the relevant few to Claude.

Why overlap? A sentence that answers the question might straddle a chunk boundary.
Repeating the last ~200 characters at the start of the next chunk keeps it intact somewhere.
"""

import re
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader

SUPPORTED_EXTENSIONS = {".pdf", ".txt", ".md"}

# Try to split on the "biggest" natural boundary first, falling back to smaller ones.
_SEPARATORS = ["\n\n", "\n", ". ", " "]


@dataclass
class Chunk:
    text: str
    page: int | None  # 1-based PDF page, None for text files
    index: int  # position of the chunk within the document


def extract_pages(path: Path) -> list[tuple[int | None, str]]:
    """Return [(page_number, text), ...]. Text files are a single 'page' with number None."""
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        reader = PdfReader(str(path))
        return [(i + 1, page.extract_text() or "") for i, page in enumerate(reader.pages)]
    if suffix in {".txt", ".md"}:
        return [(None, path.read_text(encoding="utf-8", errors="replace"))]
    raise ValueError(f"Unsupported file type: {suffix}")


def _normalize(text: str) -> str:
    text = text.replace("\x00", "")
    text = re.sub(r"[ \t]+", " ", text)  # collapse runs of spaces
    text = re.sub(r"\n{3,}", "\n\n", text)  # at most one blank line
    return text.strip()


def _split(text: str, size: int, separators: list[str]) -> list[str]:
    """Recursively split text into pieces no longer than `size`."""
    if len(text) <= size:
        return [text]
    if not separators:  # no natural boundary left: hard cut
        return [text[i : i + size] for i in range(0, len(text), size)]

    sep, rest = separators[0], separators[1:]
    pieces: list[str] = []
    for part in text.split(sep):
        part = part + sep  # keep the separator so merged chunks read naturally
        if len(part) > size:
            pieces.extend(_split(part, size, rest))
        else:
            pieces.append(part)
    return pieces


def _merge(pieces: list[str], size: int, overlap: int) -> list[str]:
    """Greedily pack small pieces into chunks of ~size, carrying `overlap` chars forward."""
    chunks: list[str] = []
    current = ""
    for piece in pieces:
        if current and len(current) + len(piece) > size:
            chunks.append(current.strip())
            current = current[-overlap:] if overlap else ""
        current += piece
    if current.strip():
        chunks.append(current.strip())
    return chunks


def chunk_text(text: str, size: int = 1000, overlap: int = 200) -> list[str]:
    if overlap >= size:
        raise ValueError("overlap must be smaller than size")
    text = _normalize(text)
    if not text:
        return []
    return _merge(_split(text, size, _SEPARATORS), size, overlap)


def chunk_document(path: Path, size: int = 1000, overlap: int = 200) -> list[Chunk]:
    """Extract + chunk a file, remembering which page every chunk came from (for citations)."""
    chunks: list[Chunk] = []
    for page, text in extract_pages(path):
        for piece in chunk_text(text, size, overlap):
            chunks.append(Chunk(text=piece, page=page, index=len(chunks)))
    return chunks
