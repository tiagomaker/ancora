import io

import docx
import pytest

from ancora.services.parsing import EmptyDocumentError, UnsupportedFormatError, clean_text, parse


def test_csv_rows_become_self_describing_lines():
    data = b"sku;name;price\nA1;Blue shoe;99.90\nB2;Red cap;29.00\n"
    doc = parse(data, "catalog.csv")
    assert "sku: A1; name: Blue shoe; price: 99.90" in doc.text
    assert doc.meta["rows"] == 2


def test_csv_escaped_quote_after_sniff_window():
    rows = ["sku,name,note"]
    rows += [f"A{i},Item number {i},plain note here" for i in range(200)]
    rows.append('B1,"He said ""hello, world"" loudly",tail')
    text = "\n".join(rows) + "\n"
    assert text.index('""') > 4096
    doc = parse(text.encode(), "catalog.csv")
    assert 'sku: B1; name: He said "hello, world" loudly; note: tail' in doc.text
    assert doc.meta["rows"] == 201


def test_csv_semicolon_without_quotes_still_sniffed():
    data = b"sku;name;price\nA1;Blue shoe;99.90\nB2;Red cap;29.00\n"
    doc = parse(data, "catalog.csv")
    assert "sku: A1; name: Blue shoe; price: 99.90" in doc.text
    assert "sku: B2; name: Red cap; price: 29.00" in doc.text


def test_json_records():
    doc = parse(b'[{"name": "Lamp", "price": 10}]', "items.json")
    assert "name: Lamp; price: 10" in doc.text


def test_html_strips_scripts():
    doc = parse(b"<html><title>T</title><script>evil()</script><p>Visible</p></html>", "p.html")
    assert "Visible" in doc.text
    assert "evil" not in doc.text


def test_docx_tables_stay_under_their_heading():
    document = docx.Document()
    for plan, price in (("Basic", "R$ 49"), ("Pro", "R$ 199")):
        document.add_heading(plan, level=1)
        cells = document.add_table(rows=1, cols=2).rows[0].cells
        cells[0].text, cells[1].text = "Monthly price", price
    document.add_paragraph("Prices include support.")
    file = io.BytesIO()
    document.save(file)
    assert parse(file.getvalue(), "plans.docx").text == (
        "## Basic\n\nMonthly price | R$ 49\n\n## Pro\n\nMonthly price | R$ 199\n\nPrices include support."
    )


def test_text_cp1252_fallback():
    doc = parse("Preço: R$ 10".encode("cp1252"), "a.txt")
    assert "Preço" in doc.text


def test_unsupported_and_empty():
    with pytest.raises(UnsupportedFormatError):
        parse(b"x", "file.exe")
    with pytest.raises(EmptyDocumentError):
        parse(b"   \n\n ", "empty.txt")


def test_clean_text_collapses_whitespace():
    assert clean_text("a   b\r\n\r\n\r\n\r\nc\x00") == "a b\n\nc"


def _pdf_bytes(title: str | None = None, encrypt: dict | None = None) -> bytes:
    from fpdf import FPDF
    from pypdf import PdfReader, PdfWriter

    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("helvetica", size=12)
    pdf.cell(text="Hello secret world")
    writer = PdfWriter()
    writer.append(PdfReader(io.BytesIO(bytes(pdf.output()))))
    if title is not None:
        writer.add_metadata({"/Title": title})
    if encrypt:
        writer.encrypt(**encrypt)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_pdf_aes_encrypted_without_password_opens():
    data = _pdf_bytes(encrypt={"user_password": "", "owner_password": "owner", "algorithm": "AES-256"})
    assert "Hello secret world" in parse(data, "x.pdf").text


def test_pdf_with_password_says_so():
    data = _pdf_bytes(encrypt={"user_password": "secret", "owner_password": "owner", "algorithm": "AES-256"})
    with pytest.raises(UnsupportedFormatError, match="password protected"):
        parse(data, "x.pdf")


def test_pdf_title_nul_is_removed():
    doc = parse(_pdf_bytes(title="Bad\x00Title"), "x.pdf")
    assert doc.meta["title"] == "BadTitle"


def test_html_inline_tags_do_not_break_sentences():
    data = b"<html><body><p>Hello <b>brave</b> new <a href='/x'>world</a>.</p><p>Next one.</p></body></html>"
    doc = parse(data, "p.html")
    assert "Hello brave new world." in doc.text
    assert "Next one." in doc.text


def test_docx_merged_cells_are_not_repeated():
    document = docx.Document()
    table = document.add_table(rows=2, cols=3)
    table.cell(0, 0).merge(table.cell(0, 1))
    table.cell(0, 0).text = "Merged"
    table.cell(0, 2).text = "Side"
    table.cell(1, 0).text = "A"
    table.cell(1, 1).text = "B"
    table.cell(1, 2).text = "C"
    file = io.BytesIO()
    document.save(file)
    doc = parse(file.getvalue(), "t.docx")
    assert "Merged | Side" in doc.text
    assert "A | B | C" in doc.text


def test_html_table_cells_and_block_edges_are_separated():
    data = b"<table><tr><td>Garrafa</td><td>10,00</td></tr></table><h1>Titulo</h1>Texto solto"
    doc = parse(data, "p.html")
    assert "Garrafa | 10,00" in doc.text
    assert "Titulo" in doc.text and "TituloTexto" not in doc.text
