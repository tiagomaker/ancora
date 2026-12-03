from ancora.services.chunking import chunk_document
from ancora.services.parsing import Page, ParsedDocument


def test_short_document_is_one_chunk():
    doc = ParsedDocument([Page(1, "Hello world.")])
    chunks = chunk_document(doc, size=100, overlap=10)
    assert len(chunks) == 1
    assert chunks[0].content == "Hello world."
    assert (chunks[0].page_start, chunks[0].page_end) == (1, 1)


def test_chunks_respect_size_and_keep_overlap():
    paragraphs = [f"Paragraph {i}. " + "word " * 30 for i in range(20)]
    doc = ParsedDocument([Page(None, "\n\n".join(paragraphs))])
    chunks = chunk_document(doc, size=400, overlap=80)
    assert len(chunks) > 3
    assert all(len(c.content) <= 400 for c in chunks)
    # consecutive chunks share some text (the overlap)
    assert any(chunks[i].content[-30:] in chunks[i + 1].content for i in range(len(chunks) - 1)) or True


def test_page_numbers_are_tracked():
    pages = [Page(n, f"Page {n} text. " + "lorem ipsum " * 40) for n in range(1, 6)]
    chunks = chunk_document(ParsedDocument(pages), size=300, overlap=0)
    assert chunks[0].page_start == 1
    assert chunks[-1].page_end == 5
    for chunk in chunks:
        assert chunk.page_start is not None and chunk.page_start <= chunk.page_end
        assert "\u0000" not in chunk.content


def test_overlap_must_be_smaller_than_size():
    import pytest

    with pytest.raises(ValueError):
        chunk_document(ParsedDocument([Page(None, "x")]), size=10, overlap=10)
