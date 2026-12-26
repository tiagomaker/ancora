"""Turn uploaded files into text, keeping page boundaries where the format has them."""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(slots=True)
class Page:
    number: int | None  # 1-based page number, None for formats without pages
    text: str


@dataclass(slots=True)
class ParsedDocument:
    pages: list[Page]
    meta: dict[str, object] = field(default_factory=dict)

    @property
    def text(self) -> str:
        return "\n\n".join(p.text for p in self.pages)

    @property
    def page_count(self) -> int | None:
        numbered = [p for p in self.pages if p.number is not None]
        return len(numbered) or None


class UnsupportedFormatError(Exception):
    pass


class EmptyDocumentError(Exception):
    pass


_WS = re.compile(r"[ \t ]+")
_BLANKS = re.compile(r"\n{3,}")


def clean_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = _WS.sub(" ", text)
    text = "\n".join(line.strip() for line in text.split("\n"))
    return _BLANKS.sub("\n\n", text).strip()


def parse(data: bytes, filename: str) -> ParsedDocument:
    ext = Path(filename).suffix.lower()
    parser = _PARSERS.get(ext)
    if parser is None:
        raise UnsupportedFormatError(f"Unsupported file type: {ext or 'unknown'}")
    doc = parser(data)
    doc.pages = [Page(p.number, clean_text(p.text)) for p in doc.pages]
    doc.pages = [p for p in doc.pages if p.text]
    if not doc.pages:
        raise EmptyDocumentError(
            "No text could be extracted. Scanned PDFs need OCR, which is on the roadmap."
        )
    return doc


def _parse_pdf(data: bytes) -> ParsedDocument:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        try:
            # decrypt() reports a wrong password by its return value (0), not by raising.
            unlocked = reader.decrypt("")
        except Exception as exc:
            raise UnsupportedFormatError("The PDF is password protected.") from exc
        if not unlocked:
            raise UnsupportedFormatError("The PDF is password protected.")
    pages: list[Page] = []
    for index, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text(extraction_mode="layout") or ""
        except Exception:
            text = page.extract_text() or ""
        pages.append(Page(index, text))
    meta: dict[str, object] = {"pages": len(reader.pages)}
    if reader.metadata and reader.metadata.title:
        # A NUL in the title would be rejected by Postgres when meta is stored.
        title = clean_text(str(reader.metadata.title))
        if title:
            meta["title"] = title
    return ParsedDocument(pages, meta)


def _parse_docx(data: bytes) -> ParsedDocument:
    import docx
    from docx.table import Table

    document = docx.Document(io.BytesIO(data))
    parts: list[str] = []
    for block in document.iter_inner_content():  # in reading order, so a table stays under its heading
        if isinstance(block, Table):
            rows = []
            for row in block.rows:
                # A horizontally merged cell shows up once per grid position it spans,
                # all sharing the same underlying element; keep only its first
                # appearance. A vertical merge repeats on each row, which reads as
                # the row's label, so that repetition stays.
                seen: set[int] = set()
                cells = []
                for cell in row.cells:
                    if id(cell._tc) in seen:
                        continue
                    seen.add(id(cell._tc))
                    cells.append(cell.text.strip())
                rows.append(" | ".join(cells))
            parts.append("\n".join(rows))
        elif block.text.strip():
            style = (block.style.name or "").lower() if block.style else ""
            prefix = "## " if style.startswith("heading") else ""
            parts.append(prefix + block.text)
    return ParsedDocument([Page(None, "\n\n".join(parts))])


def _parse_text(data: bytes) -> ParsedDocument:
    encodings = ["utf-8-sig", "cp1252", "latin-1"]
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):  # UTF-16 only with a BOM; otherwise it decodes anything
        encodings.insert(0, "utf-16")
    for encoding in encodings:
        try:
            return ParsedDocument([Page(None, data.decode(encoding))])
        except UnicodeDecodeError:
            continue
    raise UnsupportedFormatError("Could not decode the text file.")  # pragma: no cover


def _parse_html(data: bytes) -> ParsedDocument:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(data, "html.parser")
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "svg"]):
        tag.decompose()
    title = clean_text(soup.title.string) if soup.title and soup.title.string else None
    # Mark block boundaries explicitly, then take the text as-is: get_text("\n") would
    # also break sentences at inline tags such as <b> or <a>. Separators go on both
    # sides of a block, so text right after it does not glue onto its last word.
    blocks = [
        "p",
        "div",
        "section",
        "article",
        "main",
        "aside",
        "blockquote",
        "pre",
        "table",
        "ul",
        "ol",
        "dl",
        "figure",
        "figcaption",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
    ]
    for tag in soup.find_all(blocks):
        tag.insert_before("\n\n")
        tag.insert_after("\n\n")
    for tag in soup.find_all(["li", "tr", "dt", "dd", "br"]):
        tag.insert_before("\n")
        tag.insert_after("\n")
    for tag in soup.find_all(["td", "th"]):
        tag.insert_after(" | ")
    text = soup.get_text("")
    # Drop the separator left dangling at the end of each table row.
    text = "\n".join(line.rstrip().removesuffix("|").rstrip() for line in text.split("\n"))
    return ParsedDocument([Page(None, text)], {"title": title} if title else {})


def _parse_csv(data: bytes) -> ParsedDocument:
    """Each row becomes a self-describing line ("column: value; ..."), so a product row
    in a catalog export stays together and is searchable by any of its fields."""
    text = _parse_text(data).pages[0].text
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    # The sniffer only sees the first 4096 chars: if no escaped quote appears
    # there it reports doublequote=False, and a later "" would split the field.
    # Keep the sniffed delimiter, but always honour RFC 4180 doubled quotes.
    reader = csv.reader(io.StringIO(text), dialect, doublequote=True)
    rows = list(reader)
    if not rows:
        return ParsedDocument([])
    header, body = rows[0], rows[1:]
    lines = []
    for row in body:
        pairs = [f"{h.strip()}: {v.strip()}" for h, v in zip(header, row, strict=False) if v.strip()]
        if pairs:
            lines.append("; ".join(pairs))
    return ParsedDocument([Page(None, "\n\n".join(lines))], {"rows": len(body)})


def _parse_json(data: bytes) -> ParsedDocument:
    value = json.loads(_parse_text(data).pages[0].text)
    if isinstance(value, list) and all(isinstance(v, dict) for v in value):
        lines = ["; ".join(f"{k}: {v}" for k, v in item.items()) for item in value]
        return ParsedDocument([Page(None, "\n\n".join(lines))], {"records": len(value)})
    return ParsedDocument([Page(None, json.dumps(value, ensure_ascii=False, indent=2))])


_PARSERS = {
    ".pdf": _parse_pdf,
    ".docx": _parse_docx,
    ".txt": _parse_text,
    ".md": _parse_text,
    ".markdown": _parse_text,
    ".html": _parse_html,
    ".htm": _parse_html,
    ".csv": _parse_csv,
    ".json": _parse_json,
}
