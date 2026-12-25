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


def _merge(pieces: list[str], size: int, overlap: int) -> list[tuple[str, int]]:
    """Greedily pack pieces into chunks of up to `size`, carrying `overlap` chars forward.

    Each chunk comes with the index of its first piece, so the caller can map the chunk
    back to its position in the original text (the overlap tail belongs to earlier text
    than the piece that triggered the new chunk).
    """
    chunks: list[tuple[str, int]] = []
    current: list[tuple[int, str]] = []
    length = 0
    for index, piece in enumerate(pieces):
        if length + len(piece) > size and current:
            chunks.append(("".join(p for _, p in current), current[0][0]))
            # keep a tail of the previous chunk as context for the next one
            tail: list[tuple[int, str]] = []
            tail_len = 0
            for prev in reversed(current):
                if tail_len + len(prev[1]) > overlap:
                    break
                tail.insert(0, prev)
                tail_len += len(prev[1])
            current, length = tail, tail_len
        current.append((index, piece))
        length += len(piece)
    if current:
        chunks.append(("".join(p for _, p in current), current[0][0]))
    return [(text, start) for text, start in chunks if text.strip()]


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

    pieces = _split(text, size, _SEPARATORS)
    offsets: list[int] = []
    position = 0
    for piece in pieces:
        offsets.append(position)
        position += len(piece)
    marks = [(m.start(), int(m.group(1))) for m in _PAGE_RE.finditer(text)]

    def page_at(offset: int) -> int | None:
        page: int | None = None
        for mark_offset, number in marks:
            if mark_offset > offset:
                break
            page = number
        return page

    chunks: list[TextChunk] = []
    for raw, first_piece in _merge(pieces, size, overlap):
        # Also drop a marker fragment left when a hard size split cut through a marker.
        content = _PAGE_RE.sub("", raw)
        if "\u0000" in content[-12:]:
            content = re.sub(r"\u0000[^\u0000]*$", "", content)
        if "\u0000" in content[:12]:
            content = re.sub(r"^[^\u0000]*\u0000", "", content)
        content = content.strip()
        if not content:
            continue
        start_offset = offsets[first_piece] + (len(raw) - len(raw.lstrip()))
        end_offset = offsets[first_piece] + len(raw.rstrip())
        start = page_at(start_offset)
        end = page_at(max(start_offset, end_offset - 1))
        chunks.append(TextChunk(len(chunks), content, start, end if end is not None else start))
    return chunks
