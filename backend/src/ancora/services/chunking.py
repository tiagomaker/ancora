"""Split documents into overlapping chunks that respect natural boundaries.

The splitter prefers paragraph breaks, then line breaks, then sentence ends, then spaces,
so a product entry in a catalog or a clause in a policy tends to stay in one chunk.
Each chunk remembers which pages it came from.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ancora.services.parsing import ParsedDocument

_SEPARATORS = ["\n\n", "\n", ". ", "? ", "! ", "; ", ", ", " "]


@dataclass(slots=True)
class TextChunk:
    ordinal: int
    content: str
    page_start: int | None
    page_end: int | None


def _split(text: str, size: int, separators: list[str]) -> list[str]:
    """Recursively split text into pieces no longer than `size`."""
    if len(text) <= size:
        return [text]
    for i, sep in enumerate(separators):
        if sep in text:
            parts = text.split(sep)
            pieces: list[str] = []
            for j, part in enumerate(parts):
                piece = part + (sep if j < len(parts) - 1 else "")
                if len(piece) > size:
                    pieces.extend(_split(piece, size, separators[i + 1 :]))
                elif piece:
                    pieces.append(piece)
            return pieces
    return [text[k : k + size] for k in range(0, len(text), size)]


def _merge(pieces: list[str], size: int, overlap: int) -> list[str]:
    """Greedily pack pieces into chunks of up to `size`, carrying `overlap` chars forward."""
    chunks: list[str] = []
    current: list[str] = []
    length = 0
    for piece in pieces:
        if length + len(piece) > size and current:
            chunks.append("".join(current).strip())
            # keep a tail of the previous chunk as context for the next one
            tail: list[str] = []
            tail_len = 0
            for prev in reversed(current):
                if tail_len + len(prev) > overlap:
                    break
                tail.insert(0, prev)
                tail_len += len(prev)
            current, length = tail, tail_len
        current.append(piece)
        length += len(piece)
    if current:
        chunks.append("".join(current).strip())
    return [c for c in chunks if c]


_PAGE_MARK = "\u0000PAGE:{}\u0000"
_PAGE_RE = re.compile("\u0000PAGE:(\\d+)\u0000")


def chunk_document(doc: ParsedDocument, size: int = 1200, overlap: int = 200) -> list[TextChunk]:
    if overlap >= size:
        raise ValueError("overlap must be smaller than chunk size")

    # Join pages with invisible markers so chunks can be mapped back to page numbers.
    marked = []
    for page in doc.pages:
        mark = _PAGE_MARK.format(page.number) if page.number is not None else ""
        marked.append(mark + page.text)
    text = "\n\n".join(marked)

    raw_chunks = _merge(_split(text, size, _SEPARATORS), size, overlap)

    chunks: list[TextChunk] = []
    last_page: int | None = None
    for raw in raw_chunks:
        pages = [int(n) for n in _PAGE_RE.findall(raw)]
        content = _PAGE_RE.sub("", raw).strip()
        if not content:
            if pages:
                last_page = pages[-1]
            continue
        # A chunk that starts mid-page belongs to the page whose marker came before it.
        starts_with_mark = raw.lstrip().startswith("\u0000PAGE:")
        start = pages[0] if pages and starts_with_mark else (last_page or (pages[0] if pages else None))
        end = pages[-1] if pages else start
        chunks.append(TextChunk(len(chunks), content, start, end))
        if pages:
            last_page = pages[-1]
    return chunks
