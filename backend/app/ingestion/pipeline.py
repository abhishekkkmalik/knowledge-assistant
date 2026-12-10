"""Ingestion pipeline: stored file -> parser -> sheets/rows in Postgres -> status.

Used for Drive uploads and chat attachments alike (and later for SharePoint files).
Re-running it for a file replaces that file's parsed data, so it is safe to retry.
"""

import json
import logging
from pathlib import Path

from sqlalchemy import text

from app.config import get_settings
from app.db import transaction
from app.ingestion.parsers import ParseResult, get_parser

log = logging.getLogger(__name__)
ROW_BATCH = 1000


def _resolve(storage_path: str) -> Path:
    p = Path(storage_path)
    return p if p.is_absolute() else get_settings().data_path / p


def _set_status(file_id: int, status: str, error: str | None, warnings: list[str]) -> None:
    with transaction() as conn:
        conn.execute(
            text("UPDATE files SET status = :s, error = :e, warnings = CAST(:w AS jsonb) WHERE id = :id"),
            {"s": status, "e": error, "w": json.dumps(warnings), "id": file_id},
        )


def _store(file_id: int, result: ParseResult) -> None:
    """Replace this file's parsed data in one transaction."""
    with transaction() as conn:
        conn.execute(text("DELETE FROM sheets WHERE file_id = :id"), {"id": file_id})
        conn.execute(text("DELETE FROM file_texts WHERE file_id = :id"), {"id": file_id})

        for sheet in result.sheets:
            sheet_id = conn.execute(
                text(
                    """
                    INSERT INTO sheets (file_id, sheet_name, table_name, sheet_index, header_row,
                                        columns, row_count, warnings)
                    VALUES (:file_id, :sheet_name, :table_name, :sheet_index, :header_row,
                            CAST(:columns AS jsonb), :row_count, CAST(:warnings AS jsonb))
                    RETURNING id
                    """
                ),
                {
                    "file_id": file_id,
                    "sheet_name": sheet.sheet_name,
                    "table_name": sheet.table_name,
                    "sheet_index": sheet.sheet_index,
                    "header_row": sheet.header_row,
                    "columns": json.dumps([c.to_dict() for c in sheet.columns]),
                    "row_count": len(sheet.rows),
                    "warnings": json.dumps(sheet.warnings),
                },
            ).scalar_one()

            params = [
                {"sheet_id": sheet_id, "row_num": num, "data": json.dumps(row, default=str)}
                for num, row in zip(sheet.row_numbers, sheet.rows)
            ]
            for i in range(0, len(params), ROW_BATCH):
                conn.execute(
                    text("INSERT INTO sheet_rows (sheet_id, row_num, data) VALUES (:sheet_id, :row_num, CAST(:data AS jsonb))"),
                    params[i : i + ROW_BATCH],
                )

        if result.text:
            conn.execute(
                text("INSERT INTO file_texts (file_id, content, char_count) VALUES (:id, :c, :n)"),
                {"id": file_id, "c": result.text, "n": len(result.text)},
            )


def ingest_file(file_id: int) -> str:
    """Parse a stored file and save the result. Returns the final status."""
    with transaction() as conn:
        row = conn.execute(
            text("SELECT file_type, storage_path, original_name FROM files WHERE id = :id"),
            {"id": file_id},
        ).mappings().one_or_none()
    if row is None:
        raise ValueError(f"File {file_id} not found")

    parser = get_parser(row["file_type"])
    if parser is None:
        _set_status(file_id, "failed", f"Unsupported file type: .{row['file_type']} files can't be read.", [])
        return "failed"

    try:
        result = parser(_resolve(row["storage_path"]), row["original_name"])
    except Exception as exc:
        log.exception("Parsing failed for file %s (%s)", file_id, row["original_name"])
        _set_status(file_id, "failed", f"This file couldn't be read. It may be damaged, password-protected or not really a .{row['file_type']} file.", [])
        return "failed"

    try:
        _store(file_id, result)
    except Exception as exc:
        log.exception("Saving parsed data failed for file %s", file_id)
        _set_status(file_id, "failed", "The file was read but couldn't be saved. Please upload it again.", result.warnings)
        return "failed"

    warnings = result.warnings + [f"{s.sheet_name}: {w}" for s in result.sheets for w in s.warnings]
    if not result.sheets and not result.text:
        status, error = "failed", "; ".join(result.errors) or "No data found in file"
    elif result.errors:
        status, error = "partial", "; ".join(result.errors)
    else:
        status, error = "ready", None
    _set_status(file_id, status, error, warnings)
    log.info("Ingested file %s (%s): %s", file_id, row["original_name"], status)
    return status
