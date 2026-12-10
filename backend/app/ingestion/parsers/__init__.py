"""Importing this package registers every parser."""

from app.ingestion.parsers import excel, text  # noqa: F401  (registers xlsx/xlsm, csv, pdf, docx, txt ...)
from app.ingestion.parsers.base import ParseResult, get_parser, supported_types

__all__ = ["ParseResult", "get_parser", "supported_types"]
