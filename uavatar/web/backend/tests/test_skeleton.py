import os

from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import create_app


def client():
    get_settings.cache_clear()
    return TestClient(create_app())


def test_live_and_request_id():
    r = client().get("/api/v1/health/live")
    assert r.status_code == 200 and r.json() == {"status": "ok"}
    assert r.headers["X-Request-ID"].startswith("req_")
    assert r.headers["X-Content-Type-Options"] == "nosniff"


def test_unknown_route_is_problem_json():
    r = client().get("/api/v1/nope")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/problem+json")
    body = r.json()
    assert body["code"] == "RESOURCE_NOT_FOUND" and body["request_id"] == r.headers["X-Request-ID"]


def test_ready_reports_real_database():
    r = client().get("/api/v1/health/ready")
    if os.environ.get("UAVATAR_DATABASE_URL"):
        assert r.status_code == 200 and r.json()["database"] is True
    else:
        assert r.status_code == 503 and r.json() == {"status": "degraded", "database": False}


def test_ready_never_leaks_connection_details(monkeypatch):
    monkeypatch.setenv("UAVATAR_DATABASE_URL", "postgresql+psycopg://bad:secret@127.0.0.1:1/x")
    from app.db import session
    session.get_engine.cache_clear()
    r = client().get("/api/v1/health/ready")
    assert r.status_code == 503 and "secret" not in r.text
    session.get_engine.cache_clear()


def test_openapi_is_3_1():
    assert client().get("/api/v1/openapi.json").json()["openapi"].startswith("3.1")
