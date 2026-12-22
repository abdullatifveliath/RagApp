import pytest

from app.services.chunking import chunk_document, chunk_text


def test_short_text_is_one_chunk():
    assert chunk_text("Hello world.", size=100, overlap=10) == ["Hello world."]


def test_empty_text_has_no_chunks():
    assert chunk_text("   \n\n  ", size=100, overlap=10) == []


def test_chunks_respect_size_and_overlap():
    text = " ".join(f"Sentence number {i} is here." for i in range(200))
    chunks = chunk_text(text, size=200, overlap=50)
    assert len(chunks) > 1
    assert all(len(c) <= 200 for c in chunks)
    # the end of each chunk reappears at the start of the next one
    for prev, nxt in zip(chunks, chunks[1:], strict=False):
        assert prev[-20:].strip() in nxt


def test_paragraph_boundaries_are_preferred():
    text = ("A" * 80) + "\n\n" + ("B" * 80)
    chunks = chunk_text(text, size=100, overlap=0)
    assert chunks == ["A" * 80, "B" * 80]


def test_overlap_must_be_smaller_than_size():
    with pytest.raises(ValueError):
        chunk_text("x", size=10, overlap=10)


def test_chunk_text_file(tmp_path):
    f = tmp_path / "notes.md"
    f.write_text("# Notes\n\nRedis is an in-memory data store.\n\nPostgres is relational.")
    chunks = chunk_document(f, size=1000, overlap=100)
    assert len(chunks) == 1
    assert chunks[0].page is None
    assert "Redis" in chunks[0].text
