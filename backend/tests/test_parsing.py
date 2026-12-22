import io

import docx
import pytest

from ancora.services.parsing import EmptyDocumentError, UnsupportedFormatError, clean_text, parse


def test_csv_rows_become_self_describing_lines():
    data = b"sku;name;price\nA1;Blue shoe;99.90\nB2;Red cap;29.00\n"
    doc = parse(data, "catalog.csv")
    assert "sku: A1; name: Blue shoe; price: 99.90" in doc.text
    assert doc.meta["rows"] == 2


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
