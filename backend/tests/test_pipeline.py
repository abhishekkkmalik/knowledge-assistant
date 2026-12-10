"""Round trip through Postgres: insert a file row, ingest it, check the stored data.

Uses a throw-away dataset that is deleted afterwards (cascade removes files/sheets/rows).
"""

import hashlib
import uuid

import pytest
from sqlalchemy import text

from app.db import transaction
from app.ingestion.pipeline import ingest_file


@pytest.fixture
def temp_dataset():
    name = f"pytest-{uuid.uuid4().hex[:8]}"
    with transaction() as conn:
        dataset_id = conn.execute(
            text("INSERT INTO datasets (name, slug) VALUES (:n, :n) RETURNING id"), {"n": name}
        ).scalar_one()
    yield dataset_id
    with transaction() as conn:
        conn.execute(text("DELETE FROM datasets WHERE id = :id"), {"id": dataset_id})


def _insert_file(dataset_id: int, path, snapshot: str) -> int:
    with transaction() as conn:
        source_id = conn.execute(text("SELECT id FROM sources WHERE type = 'manual_upload'")).scalar_one()
        return conn.execute(
            text(
                """
                INSERT INTO files (scope, dataset_id, source_id, original_name, file_type, size_bytes,
                                   sha256, snapshot_date, storage_path)
                VALUES ('drive', :d, :s, :name, 'xlsx', :size, :sha, :snap, :path)
                RETURNING id
                """
            ),
            {
                "d": dataset_id,
                "s": source_id,
                "name": path.name,
                "size": path.stat().st_size,
                "sha": hashlib.sha256(path.read_bytes()).hexdigest(),
                "snap": snapshot,
                "path": str(path),  # absolute path to the sample; real uploads use data/files
            },
        ).scalar_one()


def test_ingest_sample_into_postgres(temp_dataset, samples_dir, answer_key):
    path = samples_dir / "exec_sales_report_2026-12-08.xlsx"
    file_id = _insert_file(temp_dataset, path, "2026-12-08")

    assert ingest_file(file_id) == "ready"
    assert ingest_file(file_id) == "ready"  # re-running replaces, never duplicates

    with transaction() as conn:
        f = conn.execute(text("SELECT status, warnings FROM files WHERE id = :id"), {"id": file_id}).mappings().one()
        sheets = conn.execute(
            text("SELECT sheet_name, table_name, row_count FROM sheets WHERE file_id = :id ORDER BY sheet_index"),
            {"id": file_id},
        ).mappings().all()
        emea = conn.execute(
            text(
                """
                SELECT (r.data->>'revenue_usd')::numeric
                FROM sheet_rows r JOIN sheets s ON s.id = r.sheet_id
                WHERE s.file_id = :id AND s.table_name = 'regional_sales' AND r.data->>'region' = 'EMEA'
                """
            ),
            {"id": file_id},
        ).scalar_one()
        stored_rows = conn.execute(
            text("SELECT count(*) FROM sheet_rows r JOIN sheets s ON s.id = r.sheet_id WHERE s.file_id = :id"),
            {"id": file_id},
        ).scalar_one()

    assert f["status"] == "ready"
    assert any("Lookup" in w for w in f["warnings"])
    assert [(s["sheet_name"], s["row_count"]) for s in sheets] == [("Summary", 4), ("Regional Sales", 4), ("Pipeline", 40)]
    assert stored_rows == 48
    assert float(emea) == answer_key["q4_revenue_by_region_per_snapshot"]["2026-12-08"]["EMEA"]


def test_unsupported_type_marked_failed(temp_dataset, samples_dir):
    file_id = _insert_file(temp_dataset, samples_dir / "answer_key.json", "2026-12-09")
    with transaction() as conn:
        conn.execute(text("UPDATE files SET file_type = 'png' WHERE id = :id"), {"id": file_id})
    assert ingest_file(file_id) == "failed"
