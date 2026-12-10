"""API tests: create datasets, upload all sample files, inspect, preview, delete.

Every dataset created here is deleted at the end (which also removes stored originals).
"""

import uuid
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.utils import date_from_filename

client = TestClient(app)


@pytest.fixture
def make_dataset():
    created = []

    def _make(prefix: str) -> dict:
        resp = client.post("/datasets", json={"name": f"{prefix} {uuid.uuid4().hex[:6]}"})
        assert resp.status_code == 201, resp.text
        created.append(resp.json()["id"])
        return resp.json()

    yield _make
    for dataset_id in created:
        client.delete(f"/datasets/{dataset_id}")


def _upload(dataset_id: int, paths, **form):
    files = [("files", (p.name, p.read_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")) for p in paths]
    return client.post(f"/datasets/{dataset_id}/files", files=files, data={k: str(v) for k, v in form.items()})


@pytest.mark.parametrize(
    "name,expected",
    [
        ("exec_sales_report_2026-12-09.xlsx", date(2026, 12, 9)),
        ("orders_20261208.xlsx", date(2026, 12, 8)),
        ("report 09-12-2026.xlsx", date(2026, 12, 9)),
        ("report_2026_12_31.xlsx", date(2026, 12, 31)),
        ("report.xlsx", None),
        ("report_2026-13-40.xlsx", None),
    ],
)
def test_date_from_filename(name, expected):
    assert date_from_filename(name) == expected


def test_health_reports_db():
    body = client.get("/health").json()
    assert body["checks"]["database"]["ok"] is True


def test_upload_all_samples(make_dataset, samples_dir, answer_key):
    exec_ds = make_dataset("Exec Sales Report")
    orders_ds = make_dataset("Daily Orders")

    exec_paths = sorted(samples_dir.glob("exec_sales_report_*.xlsx"))
    order_paths = sorted(samples_dir.glob("orders_*.xlsx"))
    r1 = _upload(exec_ds["id"], exec_paths)
    r2 = _upload(orders_ds["id"], order_paths)
    assert r1.status_code == 202 and r2.status_code == 202
    assert [r["status"] for r in r1.json() + r2.json()] == ["processing"] * 5
    assert [r["snapshot_date"] for r in r1.json()] == ["2026-12-07", "2026-12-08", "2026-12-09"]

    # TestClient runs background tasks before returning, so parsing is finished here.
    exec_files = client.get(f"/datasets/{exec_ds['id']}/files").json()
    assert [f["status"] for f in exec_files] == ["ready"] * 3
    assert exec_files[0]["snapshot_date"] == "2026-12-09"   # newest first
    day9 = exec_files[0]
    assert [s["sheet_name"] for s in day9["sheets"]] == ["Summary", "Regional Sales", "Pipeline"]
    assert any("Notes" in w for w in day9["warnings"])

    order_files = client.get(f"/datasets/{orders_ds['id']}/files").json()
    assert sum(f["sheets"][0]["row_count"] for f in order_files) == answer_key["q6_daily_orders_all_days"]["orders"]

    ds = client.get(f"/datasets/{exec_ds['id']}").json()
    assert ds["file_count"] == 3 and ds["latest_snapshot"] == "2026-12-09"

    # Preview by sheet name and by table name.
    p = client.get(f"/files/{day9['id']}/preview", params={"sheet": "Regional Sales"}).json()
    assert p["row_count"] == 4
    assert {c["key"] for c in p["columns"]} >= {"deals_closed", "forecast_usd"}
    apac = next(r for r in p["rows"] if r["region"] == "APAC")
    assert apac["forecast_usd"] == answer_key["q8_apac_forecast"]["value"]
    assert client.get(f"/files/{day9['id']}/preview", params={"sheet": "pipeline", "limit": 5}).json()["rows"].__len__() == 5
    assert client.get(f"/files/{day9['id']}/preview", params={"sheet": "Nope"}).status_code == 404


def test_duplicate_upload_is_skipped(make_dataset, samples_dir):
    ds = make_dataset("Dup test")
    path = samples_dir / "orders_2026-12-08.xlsx"
    assert _upload(ds["id"], [path]).json()[0]["status"] == "processing"
    second = _upload(ds["id"], [path]).json()[0]
    assert second["status"] == "skipped_duplicate"
    assert _upload(ds["id"], [path], allow_duplicate=True).json()[0]["status"] == "processing"
    assert len(client.get(f"/datasets/{ds['id']}/files").json()) == 2


def test_snapshot_date_override(make_dataset, samples_dir):
    ds = make_dataset("Override test")
    r = _upload(ds["id"], [samples_dir / "orders_2026-12-08.xlsx"], snapshot_date="2026-11-30").json()[0]
    assert r["snapshot_date"] == "2026-11-30"


def test_non_excel_rejected(make_dataset, samples_dir):
    ds = make_dataset("Reject test")
    resp = client.post(
        f"/datasets/{ds['id']}/files",
        files=[("files", ("notes.pdf", b"%PDF-1.4 fake", "application/pdf"))],
    )
    assert resp.json()[0]["status"] == "rejected"


def test_delete_file_removes_data_and_original(make_dataset, samples_dir):
    ds = make_dataset("Delete test")
    file_id = _upload(ds["id"], [samples_dir / "orders_2026-12-09.xlsx"]).json()[0]["file_id"]
    stored = list(get_settings().data_path.glob("*.xlsx"))
    assert stored, "original should be stored on disk"
    before = {p.name for p in stored}

    assert client.delete(f"/files/{file_id}").status_code == 204
    assert client.get(f"/files/{file_id}").status_code == 404
    assert client.get(f"/files/{file_id}/preview").status_code == 404
    after = {p.name for p in get_settings().data_path.glob("*.xlsx")}
    assert len(before - after) == 1


def test_duplicate_dataset_name_conflict(make_dataset):
    ds = make_dataset("Conflict test")
    assert client.post("/datasets", json={"name": ds["name"]}).status_code == 409


def test_unknown_dataset_404():
    assert client.get("/datasets/999999999/files").status_code == 404
