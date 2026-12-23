"""API integration tests for FastAPI chat and summary endpoints."""

from __future__ import annotations

from fastapi.testclient import TestClient

from archmind.api.app import create_app


def _client() -> TestClient:
    return TestClient(create_app())


def test_health_and_schema_endpoints() -> None:
    client = _client()
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    schema = client.get("/api/chat/schema")
    assert schema.status_code == 200
    body = schema.json()
    assert "intake_draft" in body and "requirements" in body


def test_session_lifecycle_404_and_409_guards() -> None:
    client = _client()
    assert client.get("/api/chat/sessions/missing").status_code == 404
    assert client.post("/api/chat", json={"session_id": "missing", "message": "hi"}).status_code == 404

    created = client.post("/api/chat/sessions")
    assert created.status_code == 200
    sid = created.json()["session_id"]

    # Requirements endpoint returns 409 before core fields are complete.
    req_resp = client.get(f"/api/chat/sessions/{sid}/requirements")
    assert req_resp.status_code == 409

    fetched = client.get(f"/api/chat/sessions/{sid}")
    assert fetched.status_code == 200
    assert fetched.json()["session_id"] == sid


def test_post_chat_creates_session_when_omitted_and_rejects_extra_keys() -> None:
    client = _client()
    bad = client.post("/api/chat", json={"message": "hi", "polygon": []})
    assert bad.status_code == 422

    resp = client.post("/api/chat", json={"message": "9x12 m south facing plot"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["state"]["draft"]["plot_width_mm"] == 9000
    assert data["state"]["draft"]["plot_depth_mm"] == 12000
    assert data["state"]["draft"]["road_side"] == "south"
