"""Excel (.xlsx / .xlsm) parser.

Turns every visible sheet into a clean table: detects the real header row, fills merged
cells, drops empty rows/columns, makes SQL-safe column keys and infers column types.
Each sheet is parsed on its own, so one broken sheet never fails the whole file.
"""

import logging
import math
import re
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from app.ingestion.parsers.base import ParsedColumn, ParsedSheet, ParseResult, register

log = logging.getLogger(__name__)

HEADER_SCAN_ROWS = 20
_NUMERIC_STR = re.compile(r"^\(?[-+]?[$€£₹]?\s*[\d,]*\.?\d+\s*%?\)?$")


# ---------------------------------------------------------------- name helpers
def to_key(text: str) -> str:
    """'Revenue (USD)' -> 'revenue_usd', 'Attainment %' -> 'attainment_pct'."""
    s = str(text).strip().lower()
    s = s.replace("%", " pct ").replace("#", " num ").replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    if not s:
        s = "column"
    if s[0].isdigit():
        s = f"c_{s}"
    return s


def dedupe(names: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for n in names:
        if n in seen:
            seen[n] += 1
            out.append(f"{n}_{seen[n]}")
        else:
            seen[n] = 1
            out.append(n)
    return out


# ---------------------------------------------------------------- value helpers
def is_blank(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip()) or (isinstance(v, float) and math.isnan(v))


def clean_value(v: Any) -> Any:
    """Make a cell value JSON-safe."""
    if is_blank(v):
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, datetime):
        return v.date().isoformat() if v.time() == time(0, 0) else v.isoformat(timespec="seconds")
    if isinstance(v, (date, time)):
        return v.isoformat()
    if isinstance(v, Decimal):
        v = float(v)
    if isinstance(v, float):
        if math.isinf(v):
            return None
        return int(v) if v.is_integer() and abs(v) < 2**53 else v
    if isinstance(v, str):
        return v.strip()
    return v


def parse_numeric_string(s: str) -> float | None:
    """'$1,200' -> 1200, '20%' -> 0.2, '(500)' -> -500. Returns None if not numeric."""
    t = s.strip()
    if not t or not _NUMERIC_STR.match(t):
        return None
    negative = t.startswith("(") and t.endswith(")")
    pct = t.endswith("%") or t.endswith("%)")
    t = re.sub(r"[()$€£₹,%\s]", "", t)
    try:
        num = float(t)
    except ValueError:
        return None
    if negative:
        num = -num
    return num / 100 if pct else num


def detect_format(number_format: str | None) -> str | None:
    if not number_format:
        return None
    nf = number_format.lower()
    if "%" in nf:
        return "percent"
    if any(sym in nf for sym in ("$", "€", "£", "₹", "[$")):
        return "currency"
    return None


# ---------------------------------------------------------------- header detection
def _looks_like_header(values: list[Any], width: int) -> bool:
    non_empty = [v for v in values if not is_blank(v)]
    if len(non_empty) < max(1, math.ceil(width * 0.5)):
        return False
    texts = [v for v in non_empty if isinstance(v, str) and parse_numeric_string(v) is None]
    if len(texts) / len(non_empty) < 0.6:
        return False
    if width == 1:
        return True
    # A merged title row repeats one value across cells; real headers are mostly distinct.
    distinct = {str(v).strip().lower() for v in non_empty}
    return len(distinct) > 1 and len(distinct) / len(non_empty) >= 0.8


def find_header_index(grid: list[list[Any]], width: int) -> int:
    for i, row in enumerate(grid[:HEADER_SCAN_ROWS]):
        if _looks_like_header(row, width):
            return i
    return 0


# ---------------------------------------------------------------- type inference
def infer_column(values: list[Any]) -> tuple[str, list[Any]]:
    """Return (type, converted values). Numeric strings become numbers."""
    present = [v for v in values if v is not None]
    if not present:
        return "empty", values
    if all(isinstance(v, bool) for v in present):
        return "bool", values
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in present):
        return "number", values
    if all(isinstance(v, str) and re.match(r"^\d{4}-\d{2}-\d{2}", v) for v in present):
        return "date", values

    converted = []
    numeric_ok = True
    for v in values:
        if v is None or (isinstance(v, (int, float)) and not isinstance(v, bool)):
            converted.append(v)
        elif isinstance(v, str) and (num := parse_numeric_string(v)) is not None:
            converted.append(int(num) if float(num).is_integer() else num)
        else:
            numeric_ok = False
            break
    if numeric_ok:
        return "number", converted
    return "text", [str(v) if v is not None and not isinstance(v, str) else v for v in values]


# ---------------------------------------------------------------- sheet parsing
def parse_sheet(ws, sheet_index: int, table_name: str) -> ParsedSheet | None:
    """Parse one worksheet. Returns None if the sheet has no data."""
    # 1. Read values and number formats.
    raw_rows = list(ws.iter_rows())
    values = [[c.value for c in row] for row in raw_rows]
    formats = [[getattr(c, "number_format", None) for c in row] for row in raw_rows]
    if not values:
        return None

    # 2. Fill merged ranges with their top-left value.
    for merged in ws.merged_cells.ranges:
        top = values[merged.min_row - 1][merged.min_col - 1] if merged.min_row - 1 < len(values) else None
        for r in range(merged.min_row - 1, min(merged.max_row, len(values))):
            for c in range(merged.min_col - 1, min(merged.max_col, len(values[r]))):
                values[r][c] = top

    return parse_grid(values, formats, ws.title, sheet_index, table_name)


def parse_grid(
    values: list[list[Any]],
    formats: list[list[str | None]],
    sheet_name: str,
    sheet_index: int,
    table_name: str,
) -> ParsedSheet | None:
    """Turn a grid of cell values (rows x columns) into a clean table. Shared by Excel and CSV."""
    if not values:
        return None

    # 3. Keep non-empty rows (remember their original row numbers) and non-empty columns.
    kept = [(i + 1, row) for i, row in enumerate(values) if not all(is_blank(v) for v in row)]
    if not kept:
        return None
    n_cols = max(len(r) for _, r in kept)
    col_idx = [c for c in range(n_cols) if any(c < len(r) and not is_blank(r[c]) for _, r in kept)]
    grid = [[r[c] if c < len(r) else None for c in col_idx] for _, r in kept]
    row_nums = [n for n, _ in kept]

    # 4. Header row.
    h = find_header_index(grid, len(col_idx))
    header_cells = grid[h]
    warnings: list[str] = []
    names = []
    for pos, v in enumerate(header_cells):
        if is_blank(v):
            names.append(f"column_{pos + 1}")
            warnings.append(f"Blank header in column {pos + 1}; named 'column_{pos + 1}'")
        else:
            names.append(str(v).strip())
    names = dedupe(names)
    keys = dedupe([to_key(n) for n in names])

    # 5. Data rows below the header.
    data = grid[h + 1:]
    data_nums = row_nums[h + 1:]
    if not data:
        warnings.append("Header found but no data rows")

    # 6. Columns: clean values, infer types and display format.
    columns: list[ParsedColumn] = []
    col_values: list[list[Any]] = []
    for pos, (name, key) in enumerate(zip(names, keys)):
        cleaned = [clean_value(row[pos]) for row in data]
        ctype, converted = infer_column(cleaned)
        # Display format only if every filled cell in the column agrees (mixed -> None).
        sheet_col = col_idx[pos]
        seen_formats = {
            detect_format(formats[n - 1][sheet_col] if sheet_col < len(formats[n - 1]) else None)
            for n in data_nums
            if sheet_col < len(values[n - 1]) and not is_blank(values[n - 1][sheet_col])
        }
        fmt = seen_formats.pop() if len(seen_formats) == 1 else None
        if ctype == "number" and fmt is None and ("%" in name or "pct" in key):
            fmt = "percent"
        columns.append(ParsedColumn(name=name, key=key, type=ctype, format=fmt if ctype == "number" else None))
        col_values.append(converted)

    rows = [{col.key: col_values[c][r] for c, col in enumerate(columns)} for r in range(len(data))]

    return ParsedSheet(
        sheet_name=sheet_name,
        table_name=table_name,
        sheet_index=sheet_index,
        header_row=row_nums[h],
        columns=columns,
        rows=rows,
        row_numbers=data_nums,
        warnings=warnings,
    )


@register("xlsx", "xlsm")
def parse_excel(path: Path, original_name: str | None = None) -> ParseResult:
    result = ParseResult()
    wb = load_workbook(path, data_only=True)  # data_only: cached values, not formulas
    try:
        table_names = dedupe([to_key(ws.title) for ws in wb.worksheets])
        for index, (ws, table_name) in enumerate(zip(wb.worksheets, table_names)):
            if ws.sheet_state != "visible":
                result.warnings.append(f"Sheet '{ws.title}' is {ws.sheet_state}; skipped")
                continue
            try:
                sheet = parse_sheet(ws, index, table_name)
            except Exception as exc:  # one bad sheet must not fail the file
                log.warning("sheet %r could not be parsed: %r", ws.title, exc)
                result.errors.append(f"Sheet '{ws.title}' couldn't be read and was skipped.")
                continue
            if sheet is None:
                result.warnings.append(f"Sheet '{ws.title}' is empty; skipped")
                continue
            result.sheets.append(sheet)
    finally:
        wb.close()
    return result
