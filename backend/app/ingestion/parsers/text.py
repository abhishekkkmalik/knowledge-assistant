"""Parsers for non-Excel files: CSV (as a table) and PDF / DOCX / plain text (as text).

Used for chat attachments today; the same parsers serve the document knowledge base later.
"""

import csv
import io
from pathlib import Path

from app.ingestion.parsers.base import ParseResult, register
from app.ingestion.parsers.excel import parse_grid, to_key

TEXT_ENCODINGS = ("utf-8-sig", "cp1252", "latin-1")


def _read_text(path: Path) -> str:
    data = path.read_bytes()
    for enc in TEXT_ENCODINGS:
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


@register("csv", "tsv")
def parse_csv(path: Path, original_name: str | None = None) -> ParseResult:
    raw = _read_text(path)
    try:
        dialect = csv.Sniffer().sniff(raw[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel_tab if path.suffix.lower() == ".tsv" else csv.excel
    rows = [list(r) for r in csv.reader(io.StringIO(raw), dialect)]
    formats = [[None] * len(r) for r in rows]
    result = ParseResult()
    stem = Path(original_name).stem if original_name else path.stem
    sheet = parse_grid(rows, formats, stem, 0, to_key(stem))
    if sheet is None:
        result.warnings.append("CSV file is empty")
    else:
        result.sheets.append(sheet)
    return result


@register("pdf")
def parse_pdf(path: Path, original_name: str | None = None) -> ParseResult:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    pages = []
    for number, page in enumerate(reader.pages, start=1):
        page_text = (page.extract_text() or "").strip()
        if page_text:
            pages.append(f"--- Page {number} ---\n{page_text}")
    result = ParseResult(text="\n\n".join(pages))
    if not pages:
        result.errors.append(
            "No text could be extracted. It may be a scanned PDF (image only); OCR is not supported yet."
        )
    elif len(pages) < len(reader.pages):
        result.warnings.append(f"{len(reader.pages) - len(pages)} of {len(reader.pages)} pages had no extractable text")
    return result


@register("docx")
def parse_docx(path: Path, original_name: str | None = None) -> ParseResult:
    import docx

    document = docx.Document(str(path))
    parts = []
    for para in document.paragraphs:
        text = para.text.strip()
        if not text:
            continue
        style = (para.style.name or "").lower() if para.style is not None else ""
        if style.startswith("heading"):
            level = "".join(ch for ch in style if ch.isdigit()) or "1"
            parts.append("#" * min(int(level), 6) + " " + text)
        else:
            parts.append(text)
    for t_index, table in enumerate(document.tables, start=1):
        parts.append(f"\n[Table {t_index}]")
        for row in table.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells))
    result = ParseResult(text="\n".join(parts).strip())
    if not result.text:
        result.errors.append("The document contains no text")
    return result


@register("txt", "md", "json", "log", "xml", "html", "htm", "yaml", "yml")
def parse_plain_text(path: Path, original_name: str | None = None) -> ParseResult:
    text = _read_text(path).strip()
    result = ParseResult(text=text)
    if not text:
        result.errors.append("The file is empty")
    return result
