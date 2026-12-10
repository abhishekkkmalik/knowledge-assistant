"""Read-only query sandbox for the agent's `query_data` tool.

Loads only the requested dataset's (or chat's) rows from Postgres into a fresh in-memory
DuckDB, then locks it down before running any LLM-written SQL:
  * external access (files, network, extensions) disabled and configuration locked
  * exactly one SELECT statement allowed
  * time limit (interrupt) and returned-row cap
Each sheet becomes one table; all snapshots are stacked with `_snapshot_date` and `_file`.
"""

import math
import re
import threading
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

import duckdb
import pandas as pd
from sqlalchemy import text

from app.db import transaction

MAX_ROWS = 200
TIMEOUT_SECONDS = 10
DUCK_TYPES = {"number": "DOUBLE", "date": "DATE", "bool": "BOOLEAN", "text": "VARCHAR", "empty": "VARCHAR"}


class QueryError(Exception):
    """Error the LLM should see and can fix (bad SQL, unknown column, not allowed ...)."""


@dataclass
class TableInfo:
    name: str
    sheet_name: str
    columns: list[dict[str, Any]]      # {key, name, type, format, present_in: [dates]}
    snapshots: list[str]
    row_count: int


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool
    row_count: int


@dataclass
class Sandbox:
    con: duckdb.DuckDBPyConnection
    tables: dict[str, TableInfo] = field(default_factory=dict)

    def close(self) -> None:
        self.con.close()

    def __enter__(self) -> "Sandbox":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ---------------------------------------------------------------- query
    def query(self, sql: str, max_rows: int = MAX_ROWS) -> QueryResult:
        sql = validate_sql(self.con, sql)
        timer = threading.Timer(TIMEOUT_SECONDS, self.con.interrupt)
        timer.start()
        try:
            cur = self.con.execute(sql)
            columns = [d[0] for d in cur.description]
            fetched = cur.fetchmany(max_rows + 1)
        except duckdb.InterruptException:
            raise QueryError(f"Query took longer than {TIMEOUT_SECONDS} s and was stopped; simplify it")
        except duckdb.Error as exc:
            raise QueryError(_friendly_error(str(exc)))
        finally:
            timer.cancel()
        truncated = len(fetched) > max_rows
        rows = [[_json_safe(v) for v in row] for row in fetched[:max_rows]]
        return QueryResult(columns=columns, rows=rows, truncated=truncated, row_count=len(rows))

    def context_notes(self, sql: str) -> list[str]:
        """Facts the model needs to answer honestly from a query result, which the rows alone
        do not show: which snapshots the referenced tables hold (so it can name the date it
        used) and which referenced columns exist only in some snapshots."""
        words = set(re.findall(r"[a-z_][a-z0-9_]*", (sql or "").lower()))
        notes = []
        for t in self.tables.values():
            if t.name.lower() not in words or not t.snapshots:
                continue
            notes.append(f"Table {t.name} holds snapshots {', '.join(t.snapshots)} (latest {t.snapshots[-1]}). "
                         "State the snapshot date(s) your answer is based on.")
            for c in t.columns:
                if c["key"].lower() in words and len(c["present_in"]) < len(t.snapshots):
                    missing = [s for s in t.snapshots if s not in c["present_in"]]
                    notes.append(f'Column {c["key"]} ("{c["name"]}") exists only in snapshot(s) '
                                 f'{", ".join(c["present_in"])}; it is missing (NULL) in {", ".join(missing)}. '
                                 "Tell the user.")
        return notes

    def schema_text(self, only: list[str] | None = None) -> str:
        """Compact description of the loaded tables (or just the named ones), for the LLM."""
        lines = []
        for t in self.tables.values():
            if only is not None and t.name not in only:
                continue
            lines.append(f'TABLE {t.name}  (sheet "{t.sheet_name}", {t.row_count} rows, snapshots: {", ".join(t.snapshots)})')
            lines.append("  _snapshot_date DATE, _file VARCHAR")
            for c in t.columns:
                note = []
                if c["format"]:
                    note.append(c["format"] + (" stored as fraction, 0.25 = 25%" if c["format"] == "percent" else ""))
                if len(c["present_in"]) < len(t.snapshots):
                    note.append("only in " + ", ".join(c["present_in"]))
                extra = f"  -- {'; '.join(note)}" if note else ""
                lines.append(f'  {c["key"]} {DUCK_TYPES.get(c["type"], "VARCHAR")}  "{c["name"]}"{extra}')
        return "\n".join(lines)


# ---------------------------------------------------------------- SQL guard
def validate_sql(con: duckdb.DuckDBPyConnection, sql: str) -> str:
    cleaned = (sql or "").strip().rstrip(";").strip()
    if not cleaned:
        raise QueryError("Empty query")
    try:
        statements = con.extract_statements(cleaned)
    except duckdb.Error as exc:
        raise QueryError(_friendly_error(str(exc)))
    if len(statements) != 1:
        raise QueryError("Only one statement is allowed per query")
    if statements[0].type != duckdb.StatementType.SELECT:
        raise QueryError("Only read-only SELECT queries are allowed")
    return cleaned


def _friendly_error(message: str) -> str:
    # DuckDB errors are already descriptive ("Referenced column x not found ... Candidate bindings: ...").
    return re.sub(r"\s+", " ", message).strip()[:600]


def _json_safe(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, float):
        if math.isnan(v) or math.isinf(v):
            return None
        return int(v) if v.is_integer() and abs(v) < 2**53 else round(v, 6)
    if isinstance(v, Decimal):
        return _json_safe(float(v))
    if isinstance(v, datetime):
        return v.isoformat(timespec="seconds")
    if isinstance(v, (date, time)):
        return v.isoformat()
    if isinstance(v, pd.Timestamp):
        return v.date().isoformat()
    return v


# ---------------------------------------------------------------- loading
def _merged_type(types: set[str]) -> str:
    types = types - {"empty"}
    if not types:
        return "empty"
    return types.pop() if len(types) == 1 else "text"


def _fetch(where: str, params: dict) -> tuple[list[dict], list[dict]]:
    with transaction() as conn:
        sheets = conn.execute(
            text(
                f"""
                SELECT s.id, s.table_name, s.sheet_name, s.columns, f.snapshot_date, f.original_name, f.id AS file_id
                FROM sheets s JOIN files f ON f.id = s.file_id
                WHERE f.status IN ('ready', 'partial') AND {where}
                ORDER BY f.snapshot_date NULLS LAST, f.id, s.sheet_index
                """
            ),
            params,
        ).mappings().all()
        ids = [s["id"] for s in sheets]
        rows = (
            conn.execute(
                text("SELECT sheet_id, data FROM sheet_rows WHERE sheet_id = ANY(:ids) ORDER BY sheet_id, row_num"),
                {"ids": ids},
            ).mappings().all()
            if ids
            else []
        )
    return [dict(s) for s in sheets], [dict(r) for r in rows]


def _build(sheets: list[dict], rows: list[dict], table_key) -> Sandbox:
    con = duckdb.connect(":memory:", config={"threads": 2, "memory_limit": "1GB"})
    sandbox = Sandbox(con=con)

    rows_by_sheet: dict[int, list[dict]] = {}
    for r in rows:
        rows_by_sheet.setdefault(r["sheet_id"], []).append(r["data"])

    groups: dict[str, list[dict]] = {}
    for s in sheets:
        groups.setdefault(table_key(s), []).append(s)

    for table_name, group in groups.items():
        # Union of columns across snapshots, in first-seen order.
        col_meta: dict[str, dict] = {}
        for s in group:
            snap = s["snapshot_date"].isoformat() if s["snapshot_date"] else s["original_name"]
            for c in s["columns"]:
                meta = col_meta.setdefault(c["key"], {"key": c["key"], "name": c["name"], "types": set(),
                                                      "format": c.get("format"), "present_in": []})
                meta["types"].add(c["type"])
                if meta["format"] != c.get("format"):
                    meta["format"] = None  # formats disagree across snapshots
                meta["name"] = c["name"]  # latest header text wins
                if snap not in meta["present_in"]:
                    meta["present_in"].append(snap)

        records = []
        for s in group:
            snap_date = s["snapshot_date"]
            for data in rows_by_sheet.get(s["id"], []):
                records.append({"_snapshot_date": snap_date, "_file": s["original_name"], **data})

        columns = ["_snapshot_date", "_file", *col_meta]
        df = pd.DataFrame.from_records(records, columns=columns) if records else pd.DataFrame(columns=columns)
        df["_snapshot_date"] = pd.to_datetime(df["_snapshot_date"], errors="coerce").dt.date
        final_cols = []
        for key, meta in col_meta.items():
            ctype = _merged_type(meta["types"])
            if ctype == "number":
                df[key] = pd.to_numeric(df[key], errors="coerce").astype("float64")
            elif ctype == "date":
                df[key] = pd.to_datetime(df[key], errors="coerce").dt.date
            elif ctype == "bool":
                df[key] = df[key].astype("boolean")
            else:
                df[key] = df[key].map(lambda v: None if v is None or (isinstance(v, float) and math.isnan(v)) else str(v))
            final_cols.append({"key": key, "name": meta["name"], "type": ctype,
                               "format": meta["format"] if ctype == "number" else None,
                               "present_in": meta["present_in"]})

        con.register("_incoming", df)
        casts = ", ".join(
            [
                '"_snapshot_date"::DATE AS "_snapshot_date"',
                '"_file"::VARCHAR AS "_file"',
                *[f'"{c["key"]}"::{DUCK_TYPES[c["type"]]} AS "{c["key"]}"' for c in final_cols],
            ]
        )
        con.execute(f'CREATE TABLE "{table_name}" AS SELECT {casts} FROM _incoming')
        con.unregister("_incoming")

        snapshots = sorted({c for meta in col_meta.values() for c in meta["present_in"]})
        sandbox.tables[table_name] = TableInfo(
            name=table_name, sheet_name=group[-1]["sheet_name"], columns=final_cols,
            snapshots=snapshots, row_count=len(records),
        )

    # Lock down BEFORE any LLM-written SQL runs.
    con.execute("SET enable_external_access = false")
    con.execute("SET lock_configuration = true")
    return sandbox


def dataset_sandbox(dataset_id: int, snapshot_dates: list[date] | None = None) -> Sandbox:
    """All (or the given) snapshots of one Drive dataset; one table per sheet, snapshots stacked."""
    where = "f.scope = 'drive' AND f.dataset_id = :d"
    params: dict[str, Any] = {"d": dataset_id}
    if snapshot_dates:
        where += " AND f.snapshot_date = ANY(:dates)"
        params["dates"] = list(snapshot_dates)
    sheets, rows = _fetch(where, params)
    return _build(sheets, rows, table_key=lambda s: s["table_name"])


# Only files that were sent with a message: one still waiting in the composer is not visible.
_CHAT_WHERE = "f.scope = 'chat' AND f.conversation_id = CAST(:c AS uuid) AND f.message_index IS NOT NULL"


def _chat_table_key(sheets: list[dict]):
    """Table naming for chat files: files are not stacked, so with several files the table
    is <file>_<sheet>."""
    from app.ingestion.parsers.excel import to_key

    multi = len({s["file_id"] for s in sheets}) > 1

    def table_key(s: dict) -> str:
        if not multi:
            return s["table_name"]
        prefix = to_key(s["original_name"].rsplit(".", 1)[0])
        # A CSV's only "sheet" is named after the file: don't repeat it.
        return prefix if s["table_name"] == prefix else f"{prefix}_{s['table_name']}"

    return table_key


def chat_sandbox(conversation_id: str) -> Sandbox:
    """Spreadsheets attached to one chat. Files are not stacked: table = <file>_<sheet>."""
    sheets, rows = _fetch(_CHAT_WHERE, {"c": str(conversation_id)})
    return _build(sheets, rows, table_key=_chat_table_key(sheets))


def chat_tables(conversation_id: str) -> dict[str, dict]:
    """Table name -> {file_id, file_name, sheet_name} for a chat, without loading any rows."""
    with transaction() as conn:
        sheets = [dict(r) for r in conn.execute(
            text(f"""
                SELECT s.file_id, s.sheet_name, s.table_name, f.original_name
                FROM sheets s JOIN files f ON f.id = s.file_id
                WHERE {_CHAT_WHERE} AND f.status IN ('ready', 'partial')
            """),
            {"c": str(conversation_id)},
        ).mappings()]
    key = _chat_table_key(sheets)
    return {key(s): {"file_id": s["file_id"], "file_name": s["original_name"], "sheet_name": s["sheet_name"]}
            for s in sheets}
