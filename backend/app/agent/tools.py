"""Tools the agent can call. They are the ONLY way the LLM reaches data.

Each tool returns plain text (compact and easy for small models to read). Errors are
returned as text too, so the model can correct itself instead of the request failing.
"""

import json
from datetime import date
from typing import Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from sqlalchemy import text

from app.agent.sandbox import MAX_ROWS, QueryError, chat_sandbox, chat_tables, dataset_sandbox
from app.db import transaction

SAMPLE_ROWS = 3
READ_CHUNK_CHARS = 8_000
# How much of the text of the files attached to a message goes straight into that message
# (~6k tokens of the 16k context); longer files are read further with read_chat_file.
ATTACH_TEXT_CHARS = 24_000


class DatasetNotFound(Exception):
    pass


# ---------------------------------------------------------------- helpers
def all_datasets() -> list[dict]:
    with transaction() as conn:
        rows = conn.execute(
            text(
                """
                SELECT d.id, d.name, d.description,
                       array_agg(DISTINCT f.snapshot_date ORDER BY f.snapshot_date)
                         FILTER (WHERE f.status IN ('ready', 'partial')) AS snapshots
                FROM datasets d LEFT JOIN files f ON f.dataset_id = d.id AND f.scope = 'drive'
                GROUP BY d.id ORDER BY d.name
                """
            )
        ).mappings().all()
    return [{**dict(r), "snapshots": [s.isoformat() for s in (r["snapshots"] or []) if s]} for r in rows]


def resolve_dataset(name: str) -> dict:
    """Find a dataset by name, ignoring case, spaces and punctuation."""
    def norm(s: str) -> str:
        return "".join(ch for ch in (s or "").lower() if ch.isalnum())

    datasets = all_datasets()
    wanted = norm(name)
    exact = [d for d in datasets if norm(d["name"]) == wanted]
    partial = [d for d in datasets if wanted and (wanted in norm(d["name"]) or norm(d["name"]) in wanted)]
    match = exact or (partial if len(partial) == 1 else [])
    if not match:
        names = ", ".join(f'"{d["name"]}"' for d in datasets) or "none"
        raise DatasetNotFound(f'Dataset "{name}" not found. Available datasets: {names}.')
    return match[0]


def format_table(columns: list[str], rows: list[list[Any]]) -> str:
    def cell(v: Any) -> str:
        if v is None:
            return ""
        return json.dumps(v) if isinstance(v, (list, dict)) else str(v)

    lines = [" | ".join(columns), " | ".join("---" for _ in columns)]
    lines += [" | ".join(cell(v) for v in row) for row in rows]
    return "\n".join(lines)


def _parse_dates(values: list[str] | None) -> list[date] | None:
    if not values:
        return None
    return [date.fromisoformat(v) for v in values]


# ---------------------------------------------------------------- tools
@tool
def list_datasets() -> str:
    """List all datasets in the Drive with their description and available snapshot dates."""
    datasets = all_datasets()
    if not datasets:
        return "There are no datasets yet."
    lines = []
    for d in datasets:
        snaps = ", ".join(d["snapshots"]) or "no files yet"
        lines.append(f'- "{d["name"]}": {d["description"] or "no description"} | snapshots: {snaps}')
    return "\n".join(lines)


@tool
def list_snapshots(dataset: str) -> str:
    """List the files (snapshots) of a dataset: snapshot date, file name, status and sheets with row counts."""
    try:
        ds = resolve_dataset(dataset)
    except DatasetNotFound as exc:
        return str(exc)
    with transaction() as conn:
        files = conn.execute(
            text(
                """
                SELECT f.snapshot_date, f.original_name, f.status,
                       string_agg(s.sheet_name || ' (' || s.row_count || ' rows)', ', ' ORDER BY s.sheet_index) AS sheets
                FROM files f LEFT JOIN sheets s ON s.file_id = f.id
                WHERE f.dataset_id = :d AND f.scope = 'drive'
                GROUP BY f.id ORDER BY f.snapshot_date, f.id
                """
            ),
            {"d": ds["id"]},
        ).mappings().all()
    if not files:
        return f'Dataset "{ds["name"]}" has no files.'
    rows = [[f["snapshot_date"].isoformat(), f["original_name"], f["status"], f["sheets"] or ""] for f in files]
    return f'Dataset "{ds["name"]}":\n' + format_table(["snapshot_date", "file", "status", "sheets"], rows)


@tool
def describe_dataset(dataset: str) -> str:
    """Show the SQL tables of a dataset: one table per Excel sheet with all snapshots stacked,
    column names and types, which snapshots each column exists in, and sample rows.
    Call this before writing a query for a dataset."""
    try:
        ds = resolve_dataset(dataset)
    except DatasetNotFound as exc:
        return str(exc)
    with dataset_sandbox(ds["id"]) as sb:
        if not sb.tables:
            return f'Dataset "{ds["name"]}" has no parsed data yet.'
        parts = [f'Dataset "{ds["name"]}": {ds["description"] or ""}'.strip(), "", sb.schema_text(), ""]
        for name in sb.tables:
            sample = sb.query(
                f'SELECT * FROM "{name}" WHERE _snapshot_date = (SELECT max(_snapshot_date) FROM "{name}") '
                f"LIMIT {SAMPLE_ROWS}"
            )
            parts.append(f"Sample rows of {name} (latest snapshot):")
            parts.append(format_table(sample.columns, sample.rows))
            parts.append("")
    return "\n".join(parts).strip()


@tool
def query_data(dataset: str, sql: str) -> str:
    """Run ONE read-only DuckDB SQL SELECT on a dataset's tables (see describe_dataset).
    Every table has a _snapshot_date DATE column: filter on it to pick a day, use
    max(_snapshot_date) for the latest, or group by it to compare days.
    Returns at most 200 rows."""
    try:
        ds = resolve_dataset(dataset)
    except DatasetNotFound as exc:
        return str(exc)
    with dataset_sandbox(ds["id"]) as sb:
        try:
            result = sb.query(sql)
        except QueryError as exc:
            return (
                f"SQL error: {exc}\n\nThe tables and columns that exist in this dataset are:\n"
                f"{sb.schema_text()}\n\nFix the query using exactly these names and try again."
            )
        notes = sb.context_notes(sql)
    out = format_table(result.columns, result.rows) if result.rows else "Query returned 0 rows."
    if result.truncated:
        out += f"\n(Only the first {MAX_ROWS} rows are shown; aggregate or filter to see everything.)"
    if notes:
        out += "\n\nNotes:\n" + "\n".join(f"- {n}" for n in notes)
    return out


# ---------------------------------------------------------------- chat attachments
# The conversation id comes from the server-side run config (thread_id), never from the
# model, so a chat can only ever see its own attachments.
def _conversation_id(config: RunnableConfig) -> str:
    return str(config["configurable"]["thread_id"])


def chat_files(conversation_id: str, include_staged: bool = False) -> list[dict]:
    """Files of one chat. By default only those sent with a message (message_index set):
    a file still waiting in the composer is not visible to the assistant."""
    staged = "" if include_staged else "AND f.message_index IS NOT NULL"
    with transaction() as conn:
        rows = conn.execute(
            text(
                f"""
                SELECT f.id, f.original_name, f.file_type, f.size_bytes, f.status, f.error, f.message_index,
                       t.char_count,
                       coalesce(json_agg(json_build_object('sheet', s.sheet_name, 'rows', s.row_count)
                                ORDER BY s.sheet_index) FILTER (WHERE s.id IS NOT NULL), '[]') AS sheets
                FROM files f
                LEFT JOIN file_texts t ON t.file_id = f.id
                LEFT JOIN sheets s ON s.file_id = f.id
                WHERE f.scope = 'chat' AND f.conversation_id = CAST(:c AS uuid) {staged}
                GROUP BY f.id, t.char_count ORDER BY f.message_index NULLS LAST, f.uploaded_at, f.id
                """
            ),
            {"c": str(conversation_id)},
        ).mappings().all()
    return [dict(r) for r in rows]


def attachment_context(conversation_id: str, file_ids: list[int]) -> str:
    """The content of the files sent with ONE message, put into that message so the model
    answers without a reading round trip (like attaching a file in other chat assistants).
    Text files go in (up to ATTACH_TEXT_CHARS in total); spreadsheets as their tables, columns
    and a few sample rows, because numbers must still come from query_chat_data."""
    files = [f for f in chat_files(conversation_id) if f["id"] in set(file_ids)]
    if not files:
        return ""
    text_files = [f for f in files if not f["sheets"] and f["status"] != "failed"]
    budget = ATTACH_TEXT_CHARS // max(1, len(text_files))
    tables = chat_tables(conversation_id)
    parts = ["[Files attached to this message]"]
    for f in files:
        name = f["original_name"]
        if f["status"] == "failed":
            parts.append(f'--- "{name}": this file could not be read ({f["error"]}).')
        elif f["sheets"]:
            names = [t for t, info in tables.items() if info["file_id"] == f["id"]]
            with chat_sandbox(conversation_id) as sb:
                blocks = [sb.schema_text(only=names)]
                for t in names:
                    sample = sb.query(f"SELECT * FROM {t} LIMIT 3")
                    blocks.append(f"First rows of {t}:\n{format_table(sample.columns, sample.rows)}")
            parts.append(f'--- "{name}" (spreadsheet). Use query_chat_data for any numbers, totals or lists.\n'
                         + "\n\n".join(blocks))
        else:
            with transaction() as conn:
                content = conn.execute(
                    text("SELECT content FROM file_texts WHERE file_id = :id"), {"id": f["id"]}
                ).scalar_one_or_none() or ""
            part = content[:budget]
            share = round(100 * len(part) / max(1, len(content)))
            note = (f'\n[This is only the first {len(part):,} of {len(content):,} characters (about {share}%). '
                    f'To describe the file, use this part and say it covers the beginning. For a specific '
                    f'question, read_chat_file("{name}", offset=N) reads {READ_CHUNK_CHARS:,} characters from position N.]'
                    ) if len(part) < len(content) else ""
            parts.append(f'--- "{name}"\n{part}{note}')
    return "\n\n".join(parts)


def _norm(s: str) -> str:
    return "".join(ch for ch in (s or "").lower() if ch.isalnum())


def _find_chat_file(files: list[dict], name: str) -> dict | None:
    wanted = _norm(name)
    exact = [f for f in files if _norm(f["original_name"]) == wanted]
    partial = [
        f for f in files
        if wanted and (wanted in _norm(f["original_name"]) or _norm(f["original_name"].rsplit(".", 1)[0]) in wanted)
    ]
    if exact:
        return exact[0]
    if len(partial) == 1:
        return partial[0]
    if not wanted and len(files) == 1:
        return files[0]
    return None


@tool
def list_chat_files(config: RunnableConfig) -> str:
    """List the files the user attached to THIS chat (not the Drive): type, status, and for
    spreadsheets the SQL tables you can query with query_chat_data."""
    files = chat_files(_conversation_id(config))
    if not files:
        return "No files are attached to this chat."
    lines = []
    for f in files:
        if f["status"] == "failed":
            lines.append(f'- "{f["original_name"]}" ({f["file_type"]}): could not be read: {f["error"]}')
        elif f["sheets"]:
            sheets = ", ".join(f'{s["sheet"]} ({s["rows"]} rows)' for s in f["sheets"])
            lines.append(f'- "{f["original_name"]}" (spreadsheet): {sheets}. Use query_chat_data.')
        else:
            lines.append(f'- "{f["original_name"]}" ({f["file_type"]}, {f["char_count"] or 0:,} characters). Use read_chat_file.')
    if any(f["sheets"] for f in files):
        with chat_sandbox(_conversation_id(config)) as sb:
            lines += ["", "Tables for query_chat_data:", sb.schema_text()]
    return "\n".join(lines)


@tool
def read_chat_file(file_name: str, config: RunnableConfig, offset: int = 0) -> str:
    """Read the text of a PDF / Word / text file attached to THIS chat. Long files are returned in
    parts: call again with the given offset to continue."""
    files = chat_files(_conversation_id(config))
    f = _find_chat_file([x for x in files if not x["sheets"]], file_name)
    if f is None:
        names = ", ".join(f'"{x["original_name"]}"' for x in files) or "none"
        return f'No readable attached file matches "{file_name}". Attached files: {names}.'
    if f["status"] == "failed":
        return f'"{f["original_name"]}" could not be read: {f["error"]}'
    with transaction() as conn:
        content = conn.execute(
            text("SELECT content FROM file_texts WHERE file_id = :id"), {"id": f["id"]}
        ).scalar_one_or_none() or ""
    offset = max(0, int(offset or 0))
    part = content[offset : offset + READ_CHUNK_CHARS]
    end = offset + len(part)
    header = f'"{f["original_name"]}", characters {offset:,}-{end:,} of {len(content):,}'
    footer = f"\n\n[More text follows: call read_chat_file with offset={end}]" if end < len(content) else "\n\n[End of file]"
    return f"{header}\n\n{part}{footer}"


@tool
def query_chat_data(sql: str, config: RunnableConfig) -> str:
    """Run ONE read-only DuckDB SQL SELECT on the spreadsheets/CSVs attached to THIS chat
    (see list_chat_files for table names). Returns at most 200 rows."""
    with chat_sandbox(_conversation_id(config)) as sb:
        if not sb.tables:
            return "No spreadsheet is attached to this chat."
        try:
            result = sb.query(sql)
        except QueryError as exc:
            return (
                f"SQL error: {exc}\n\nThe tables and columns attached to this chat are:\n"
                f"{sb.schema_text()}\n\nFix the query using exactly these names and try again."
            )
    if not result.rows:
        return "Query returned 0 rows."
    out = format_table(result.columns, result.rows)
    if result.truncated:
        out += f"\n(Only the first {MAX_ROWS} rows are shown; aggregate or filter to see everything.)"
    return out


# list_datasets is not offered to the model: the datasets are already in the system prompt,
# and offering it made small models call a tool even for "how are you".
TOOLS = [list_snapshots, describe_dataset, query_data, list_chat_files, read_chat_file, query_chat_data]
