from datetime import date, datetime
from typing import Any

from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import text

from app.db import transaction
from app.ingestion.pipeline import ingest_file
from app.storage import delete_stored, extension_of, save_upload, stored_path
from app.utils import date_from_filename

router = APIRouter(tags=["files"])

DRIVE_TYPES = {"xlsx", "xlsm"}


class SheetInfo(BaseModel):
    sheet_name: str
    table_name: str
    row_count: int
    columns: list[dict[str, Any]]
    warnings: list[str]


class FileInfo(BaseModel):
    id: int
    original_name: str
    file_type: str
    size_bytes: int
    snapshot_date: date | None
    status: str
    error: str | None
    warnings: list[str]
    uploaded_at: datetime
    message_index: int | None = None   # chat files: the message it was sent with (None = not sent yet)
    sheets: list[SheetInfo] = []


class UploadResult(BaseModel):
    original_name: str
    file_id: int | None = None
    snapshot_date: date | None = None
    status: str          # processing | skipped_duplicate | rejected
    message: str | None = None


def _file_infos(where: str, params: dict) -> list[dict]:
    with transaction() as conn:
        files = conn.execute(
            text(
                f"""
                SELECT id, original_name, file_type, size_bytes, snapshot_date, status, error,
                       warnings, uploaded_at, message_index
                FROM files WHERE {where}
                ORDER BY snapshot_date DESC NULLS LAST, uploaded_at DESC
                """
            ),
            params,
        ).mappings().all()
        ids = [f["id"] for f in files]
        sheets = (
            conn.execute(
                text(
                    """
                    SELECT file_id, sheet_name, table_name, row_count, columns, warnings
                    FROM sheets WHERE file_id = ANY(:ids) ORDER BY sheet_index
                    """
                ),
                {"ids": ids},
            ).mappings().all()
            if ids
            else []
        )
    by_file: dict[int, list] = {}
    for s in sheets:
        by_file.setdefault(s["file_id"], []).append(dict(s))
    return [{**dict(f), "sheets": by_file.get(f["id"], [])} for f in files]


def _ensure_dataset(dataset_id: int) -> None:
    with transaction() as conn:
        if conn.execute(text("SELECT 1 FROM datasets WHERE id = :id"), {"id": dataset_id}).first() is None:
            raise HTTPException(404, "Dataset not found")


@router.get("/datasets/{dataset_id}/files", response_model=list[FileInfo])
def list_files(dataset_id: int) -> list[dict]:
    _ensure_dataset(dataset_id)
    return _file_infos("dataset_id = :id AND scope = 'drive'", {"id": dataset_id})


@router.post("/datasets/{dataset_id}/files", response_model=list[UploadResult], status_code=202)
async def upload_files(
    dataset_id: int,
    background: BackgroundTasks,
    files: list[UploadFile] = File(..., description="One or more .xlsx files"),
    snapshot_date: date | None = Form(None, description="Applies to all files; default = date in filename, else today"),
    allow_duplicate: bool = Form(False, description="Store even if the identical file exists for that date"),
) -> list[UploadResult]:
    _ensure_dataset(dataset_id)
    with transaction() as conn:
        source_id = conn.execute(text("SELECT id FROM sources WHERE type = 'manual_upload'")).scalar_one()

    results: list[UploadResult] = []
    for upload in files:
        name = upload.filename or "upload"
        ext = extension_of(name)
        if ext not in DRIVE_TYPES:
            results.append(UploadResult(original_name=name, status="rejected",
                                        message=f"Only Excel files ({', '.join(sorted(DRIVE_TYPES))}) can be added to the Drive"))
            continue

        snap = snapshot_date or date_from_filename(name) or date.today()
        try:
            stored = await save_upload(upload)
        except HTTPException as exc:
            results.append(UploadResult(original_name=name, status="rejected", message=exc.detail))
            continue

        with transaction() as conn:
            duplicate = conn.execute(
                text("SELECT id FROM files WHERE dataset_id = :d AND snapshot_date = :s AND sha256 = :h"),
                {"d": dataset_id, "s": snap, "h": stored.sha256},
            ).scalar_one_or_none()
            if duplicate and not allow_duplicate:
                delete_stored(stored.storage_path)
                results.append(UploadResult(original_name=name, file_id=duplicate, snapshot_date=snap,
                                            status="skipped_duplicate",
                                            message="This exact file is already stored for this date"))
                continue
            file_id = conn.execute(
                text(
                    """
                    INSERT INTO files (scope, dataset_id, source_id, original_name, file_type, mime_type,
                                       size_bytes, sha256, snapshot_date, storage_path)
                    VALUES ('drive', :d, :src, :name, :ext, :mime, :size, :sha, :snap, :path)
                    RETURNING id
                    """
                ),
                {
                    "d": dataset_id, "src": source_id, "name": name, "ext": ext,
                    "mime": upload.content_type, "size": stored.size_bytes, "sha": stored.sha256,
                    "snap": snap, "path": stored.storage_path,
                },
            ).scalar_one()

        background.add_task(ingest_file, file_id)
        results.append(UploadResult(original_name=name, file_id=file_id, snapshot_date=snap, status="processing"))
    return results


@router.get("/files/{file_id}", response_model=FileInfo)
def get_file(file_id: int) -> dict:
    found = _file_infos("id = :id", {"id": file_id})
    if not found:
        raise HTTPException(404, "This file doesn't exist any more.")
    return found[0]


@router.get("/files/{file_id}/preview")
def preview_file(
    file_id: int,
    sheet: str | None = Query(None, description="Sheet name or table name; default = first sheet"),
    limit: int = Query(50, ge=1, le=500),
) -> dict:
    with transaction() as conn:
        sheets = conn.execute(
            text("SELECT id, sheet_name, table_name, columns, row_count FROM sheets WHERE file_id = :f ORDER BY sheet_index"),
            {"f": file_id},
        ).mappings().all()
        if not sheets:
            raise HTTPException(404, "There's no table to show for this file (it may still be processing, or couldn't be read).")
        chosen = next((s for s in sheets if sheet in (s["sheet_name"], s["table_name"])), None) if sheet else sheets[0]
        if chosen is None:
            raise HTTPException(404, f"This file has no sheet called '{sheet}'.")
        rows = conn.execute(
            text("SELECT data FROM sheet_rows WHERE sheet_id = :s ORDER BY row_num LIMIT :n"),
            {"s": chosen["id"], "n": limit},
        ).scalars().all()
    return {
        "sheet_name": chosen["sheet_name"],
        "table_name": chosen["table_name"],
        "columns": chosen["columns"],
        "row_count": chosen["row_count"],
        "rows": rows,
        "available_sheets": [s["sheet_name"] for s in sheets],
    }


# Types the browser may show inside the app. Everything else is always downloaded: an uploaded
# HTML or SVG file shown inline could run script in the app's page.
INLINE_TYPES = {
    "pdf": "application/pdf",
    "txt": "text/plain; charset=utf-8",
    "md": "text/plain; charset=utf-8",
    "csv": "text/plain; charset=utf-8",
    "tsv": "text/plain; charset=utf-8",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
}
DOWNLOAD_TYPES = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "xlsm": "application/vnd.ms-excel.sheet.macroEnabled.12",
    "xls": "application/vnd.ms-excel",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
TEXT_PREVIEW_CHARS = 200_000


def _file_row(file_id: int) -> dict:
    with transaction() as conn:
        row = conn.execute(
            text("SELECT id, original_name, file_type, storage_path FROM files WHERE id = :id"), {"id": file_id}
        ).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "This file doesn't exist any more.")
    return dict(row)


def _disposition(kind: str, name: str) -> str:
    # ASCII fallback plus the exact (UTF-8) name, so any file name survives the download
    ascii_name = "".join(c if 32 <= ord(c) < 127 and c not in '"\\' else "_" for c in name) or "file"
    return f"{kind}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"


@router.get("/files/{file_id}/content")
def file_content(file_id: int, download: bool = Query(False, description="Always save instead of showing")) -> FileResponse:
    """The original file as it was uploaded: shown in the browser (PDF, text, images) or downloaded."""
    row = _file_row(file_id)
    path = stored_path(row["storage_path"])
    if path is None:
        raise HTTPException(404, "The original file is missing from storage.")
    ext = row["file_type"].lower()
    inline = not download and ext in INLINE_TYPES
    media = INLINE_TYPES.get(ext) if inline else DOWNLOAD_TYPES.get(ext, INLINE_TYPES.get(ext, "application/octet-stream"))
    if not inline and media.startswith("text/"):
        media = "application/octet-stream"
    headers = {
        "Content-Disposition": _disposition("inline" if inline else "attachment", row["original_name"]),
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, max-age=300",
    }
    if ext != "pdf":
        # Text and images can't run anything; lock them down anyway. (Not PDFs: the browser's
        # PDF viewer refuses to open in a sandboxed response.)
        headers["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox"
    return FileResponse(path, media_type=media, headers=headers)


@router.get("/files/{file_id}/text")
def file_text(file_id: int) -> dict:
    """The text the assistant reads from a PDF, Word or text file (for the preview panel)."""
    row = _file_row(file_id)
    with transaction() as conn:
        content = conn.execute(
            text("SELECT content FROM file_texts WHERE file_id = :id"), {"id": file_id}
        ).scalar_one_or_none()
    if content is None:
        raise HTTPException(404, "There's no text to show for this file.")
    return {"name": row["original_name"], "text": content[:TEXT_PREVIEW_CHARS],
            "char_count": len(content), "truncated": len(content) > TEXT_PREVIEW_CHARS}


@router.delete("/files/{file_id}", status_code=204)
def delete_file(file_id: int) -> None:
    with transaction() as conn:
        path = conn.execute(
            text("DELETE FROM files WHERE id = :id RETURNING storage_path"), {"id": file_id}
        ).scalar_one_or_none()
    if path is None:
        raise HTTPException(404, "This file doesn't exist any more.")
    delete_stored(path)
