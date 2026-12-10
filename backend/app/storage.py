"""Stores uploaded originals on local disk under DATA_DIR with random names.

The user's filename is never used as a path (prevents path traversal). Swapping this
module for S3 later (see full plan) does not change callers.
"""

import hashlib
import logging
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException, UploadFile

from app.config import get_settings

CHUNK = 1024 * 1024
log = logging.getLogger(__name__)


@dataclass
class StoredFile:
    storage_path: str   # relative to DATA_DIR
    size_bytes: int
    sha256: str


def extension_of(filename: str) -> str:
    return Path(filename or "").suffix.lower().lstrip(".")


async def save_upload(upload: UploadFile) -> StoredFile:
    settings = get_settings()
    limit = settings.max_upload_mb * 1024 * 1024
    ext = extension_of(upload.filename or "")
    rel = f"{uuid.uuid4().hex}.{ext}" if ext else uuid.uuid4().hex
    dest = settings.data_path / rel
    dest.parent.mkdir(parents=True, exist_ok=True)

    digest = hashlib.sha256()
    size = 0
    try:
        with dest.open("wb") as out:
            while chunk := await upload.read(CHUNK):
                size += len(chunk)
                if size > limit:
                    raise HTTPException(
                        status_code=413,
                        detail=f"'{upload.filename}' is larger than {settings.max_upload_mb} MB",
                    )
                digest.update(chunk)
                out.write(chunk)
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    if size == 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"'{upload.filename}' is empty")
    return StoredFile(storage_path=rel, size_bytes=size, sha256=digest.hexdigest())


def stored_path(storage_path: str) -> Path | None:
    """The absolute path of a stored original, only if it is inside DATA_DIR and exists."""
    root = get_settings().data_path.resolve()
    path = (root / storage_path).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        return None
    return path


def delete_stored(storage_path: str) -> None:
    path = Path(storage_path)
    if not path.is_absolute():
        path = get_settings().data_path / path
    # On Windows, antivirus/indexer can hold a new file open for a moment: retry briefly.
    for attempt in range(5):
        try:
            path.unlink(missing_ok=True)
            return
        except PermissionError:
            if attempt == 4:
                log.warning("Could not delete %s (file in use); leaving it", path)
                return
            time.sleep(0.2 * (attempt + 1))
