"""Shared test setup.

The tests never touch the app's real data: before any app code is loaded they switch to
the tests' own database (<DB_NAME>_test, created by scripts/init_db.py / setup.ps1) and to
a temporary folder for uploaded files, which is deleted afterwards.
"""

import atexit
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
SAMPLES_DIR = BACKEND_DIR.parent / "samples"
sys.path.insert(0, str(BACKEND_DIR))


def _isolate() -> None:
    from app.config import Settings, get_settings

    real = Settings()
    if not real.db_name.endswith("_test"):
        os.environ["DB_NAME"] = f"{real.db_name}_test"
    files = tempfile.mkdtemp(prefix="ka-test-files-")
    atexit.register(shutil.rmtree, files, ignore_errors=True)
    os.environ["DATA_DIR"] = files
    os.environ["OLLAMA_WARMUP"] = "false"
    get_settings.cache_clear()


_isolate()


@pytest.fixture(scope="session", autouse=True)
def test_database():
    """Bring the test database's tables up to date (the same migrations the server runs)."""
    import psycopg

    from app.config import get_settings
    from app.migrate import upgrade_db

    try:
        upgrade_db()
    except Exception as exc:
        if isinstance(getattr(exc, "orig", exc), psycopg.OperationalError) or isinstance(exc, psycopg.OperationalError):
            pytest.exit(f"Can't use the test database '{get_settings().db_name}': {exc}\n"
                        "Create it once with setup.ps1 (or backend\\scripts\\init_db.py).", returncode=2)
        raise
    yield


@pytest.fixture(scope="session")
def samples_dir() -> Path:
    if not (SAMPLES_DIR / "answer_key.json").exists():
        subprocess.run([sys.executable, str(BACKEND_DIR / "evals" / "generate_samples.py")], check=True)
    return SAMPLES_DIR


@pytest.fixture(scope="session")
def answer_key(samples_dir: Path) -> dict:
    return json.loads((samples_dir / "answer_key.json").read_text(encoding="utf-8"))


def _load_temp_dataset(pattern: str, samples_dir: Path):
    """Create a throw-away dataset from sample files (stored in place, not copied)."""
    from sqlalchemy import text

    from app.db import transaction
    from app.ingestion.pipeline import ingest_file
    from app.utils import date_from_filename

    name = f"pytest-{uuid.uuid4().hex[:8]}"
    with transaction() as conn:
        dataset_id = conn.execute(
            text("INSERT INTO datasets (name, slug) VALUES (:n, :n) RETURNING id"), {"n": name}
        ).scalar_one()
        source_id = conn.execute(text("SELECT id FROM sources WHERE type = 'manual_upload'")).scalar_one()
        file_ids = []
        for path in sorted(samples_dir.glob(pattern)):
            file_ids.append(conn.execute(
                text(
                    """
                    INSERT INTO files (scope, dataset_id, source_id, original_name, file_type, size_bytes,
                                       sha256, snapshot_date, storage_path)
                    VALUES ('drive', :d, :s, :n, 'xlsx', :sz, :h, :snap, :p) RETURNING id
                    """
                ),
                {"d": dataset_id, "s": source_id, "n": path.name, "sz": path.stat().st_size,
                 "h": hashlib.sha256(path.read_bytes()).hexdigest(),
                 "snap": date_from_filename(path.name), "p": str(path)},
            ).scalar_one())
    for fid in file_ids:
        assert ingest_file(fid) == "ready"
    return dataset_id


def _drop_dataset(dataset_id: int) -> None:
    from sqlalchemy import text

    from app.db import transaction

    with transaction() as conn:
        conn.execute(text("DELETE FROM datasets WHERE id = :id"), {"id": dataset_id})


@pytest.fixture(scope="session")
def exec_dataset(samples_dir):
    dataset_id = _load_temp_dataset("exec_sales_report_*.xlsx", samples_dir)
    yield dataset_id
    _drop_dataset(dataset_id)


@pytest.fixture(scope="session")
def orders_dataset(samples_dir):
    dataset_id = _load_temp_dataset("orders_*.xlsx", samples_dir)
    yield dataset_id
    _drop_dataset(dataset_id)
