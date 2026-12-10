"""The /api prefix and serving the built frontend from FastAPI (run.ps1 mode)."""
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app

client = TestClient(app)
built = (get_settings().frontend_path / "index.html").is_file() and get_settings().serve_frontend


def test_api_prefix_reaches_the_same_routes():
    plain = client.get("/datasets")
    prefixed = client.get("/api/datasets")
    assert plain.status_code == prefixed.status_code == 200
    assert plain.json() == prefixed.json()


def test_unknown_api_path_is_json_404_not_the_web_page():
    r = client.get("/api/does-not-exist")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/json")


@pytest.mark.skipif(not built, reason="frontend/dist not built")
def test_client_routes_fall_back_to_index_html():
    for path in ["/", "/chat", "/chat/5189b1fe-7639-4cbb-843d-4c15fb01641b", "/drive/13"]:
        r = client.get(path)
        assert r.status_code == 200, path
        assert r.headers["content-type"].startswith("text/html")
        assert '<div id="root">' in r.text


@pytest.mark.skipif(not built, reason="frontend/dist not built")
def test_no_path_traversal_out_of_dist():
    r = client.get("/..%2F..%2Fbackend%2F.env")
    assert "DB_PASSWORD" not in r.text
