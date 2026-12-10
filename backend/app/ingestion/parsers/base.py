"""Common parser interface and registry.

Every file type (xlsx today; csv, pdf, docx later) gets a parser that turns the file
into the same ParseResult shape, so the rest of the pipeline never cares about the type.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

# parser(path_on_disk, original_name) -> ParseResult. Stored files have random names,
# so parsers that name things after the file (e.g. CSV) must use original_name.
ParserFn = Callable[[Path, str | None], "ParseResult"]


@dataclass
class ParsedColumn:
    name: str          # original header text, e.g. "Revenue (USD)"
    key: str           # SQL-safe key, e.g. "revenue_usd"
    type: str          # number | date | text | bool | empty
    format: str | None = None  # currency | percent | None (display hint for the LLM)

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "key": self.key, "type": self.type, "format": self.format}


@dataclass
class ParsedSheet:
    sheet_name: str
    table_name: str                    # SQL-safe table name, e.g. "regional_sales"
    sheet_index: int
    header_row: int | None             # 1-based row number in the original sheet
    columns: list[ParsedColumn]
    rows: list[dict[str, Any]]         # one dict per data row, keyed by column key
    row_numbers: list[int]             # original 1-based row number of each row
    warnings: list[str] = field(default_factory=list)


@dataclass
class ParseResult:
    sheets: list[ParsedSheet] = field(default_factory=list)
    text: str | None = None            # for text-type files (pdf, docx, txt) later
    warnings: list[str] = field(default_factory=list)   # file-level notes (skipped sheets ...)
    errors: list[str] = field(default_factory=list)     # sheets that failed to parse


_REGISTRY: dict[str, ParserFn] = {}


def register(*extensions: str) -> Callable[[ParserFn], ParserFn]:
    def decorator(fn: ParserFn) -> ParserFn:
        for ext in extensions:
            _REGISTRY[ext.lower().lstrip(".")] = fn
        return fn

    return decorator


def get_parser(file_type: str) -> ParserFn | None:
    return _REGISTRY.get(file_type.lower().lstrip("."))


def supported_types() -> list[str]:
    return sorted(_REGISTRY)
