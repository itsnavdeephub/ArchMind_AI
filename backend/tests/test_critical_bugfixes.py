"""Regression tests verifying all 13 critical bug fixes across backend modules."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from archmind.api.app import create_app
from archmind.api.platform_routes import create_platform_router
from archmind.api.site_routes import create_site_router
from archmind.api.studio_routes import create_studio_router
from archmind.models import BuildingModel
from archmind.platform import PlatformDB
from archmind.validation import validate_building_model
from fastapi import FastAPI

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_1BHK = REPO_ROOT / "fixtures" / "compact_1bhk_single_floor.json"
FIXTURE_3BHK = REPO_ROOT / "fixtures" / "family_3bhk_two_floor.json"


def _make_isolated_client(tmp_path: Path) -> TestClient:
    app = FastAPI()
    db = PlatformDB(tmp_path / "test.sqlite3")
    app.include_router(create_site_router(upload_dir=tmp_path / "site_uploads", db=db))
    app.include_router(create_platform_router(upload_dir=tmp_path / "proj_uploads", db=db))
    app.include_router(create_studio_router())
    return TestClient(app)


def test_invalid_model_export_blocked_with_422(tmp_path: Path) -> None:
    client = _make_isolated_client(tmp_path)
    bad = json.loads(FIXTURE_1BHK.read_text(encoding="utf-8"))
    # Remove all exterior doors so every room is unreachable (invalid model!)
    bad["floors"][0]["doors"] = []

    for endpoint in ("/api/studio/export/svg", "/api/studio/export/pdf", "/api/studio/export/dxf", "/api/studio/export/report.pdf"):
        resp = client.post(endpoint, json={"model": bad})
        assert resp.status_code == 422, f"{endpoint} should block invalid export, got {resp.status_code}"


def test_bedroom_accessible_only_through_bathroom_fails_privacy_validation() -> None:
    data = json.loads(FIXTURE_1BHK.read_text(encoding="utf-8"))
    # Reroute f0_bed1's only door so bedroom connects only through f0_bath1!
    for d in data["floors"][0]["doors"]:
        if "f0_bed1" in (d.get("from_room_id"), d.get("to_room_id")):
            d["from_room_id"] = "f0_bath1"
            d["to_room_id"] = "f0_bed1"
    model = BuildingModel.model_validate(data)
    res = validate_building_model(model)
    codes = {i.code for i in res.issues}
    assert "ROOM_PRIVACY_ACCESS" in codes


def test_generated_layouts_use_building_model_and_never_route_through_bath(tmp_path: Path) -> None:
    client = _make_isolated_client(tmp_path)
    resp = client.post(
        "/api/studio/generate-layouts",
        json={
            "project_name": "ਮੇਰਾ ਸੁੰਦਰ ਘਰ",  # Punjabi Unicode project name!
            "plot_width_mm": 12000,
            "plot_depth_mm": 15000,
            "road_side": "south",
            "max_floors": 1,
            "bedrooms": 2,
            "bathrooms": 2,
            "family_size": 4,
            "parking_spaces": 1,
            "num_layouts": 2,
            "max_total_seconds": 15.0,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["layouts"], "Expected at least 1 generated layout"
    first = body["layouts"][0]
    assert "building_model" in first and "model" not in first
    bm = first["building_model"]
    assert bm["project"]["name"] == "ਮੇਰਾ ਸੁੰਦਰ ਘਰ"
    assert bm["project"]["id"].startswith("project_")  # Safe ASCII internal Identifier!

    # Export generated Punjabi-named model succeeds without UnicodeEncodeError!
    pdf_resp = client.post("/api/studio/export/pdf", json={"model": bm})
    assert pdf_resp.status_code == 200
    assert pdf_resp.content.startswith(b"%PDF")

    # Generated model must pass privacy access validation (no bedroom via bathroom)
    val = validate_building_model(BuildingModel.model_validate(bm))
    assert not any(i.code == "ROOM_PRIVACY_ACCESS" for i in val.issues)


def test_edit_resets_architect_approval_and_brief_persists(tmp_path: Path) -> None:
    client = _make_isolated_client(tmp_path)
    signup = client.post(
        "/api/auth/signup",
        json={"email": "owner@example.com", "display_name": "Owner", "password": "Password123!"},
    )
    tok = signup.json()["token"]
    headers = {"Authorization": f"Bearer {tok}"}

    created = client.post(
        "/api/projects",
        headers=headers,
        json={
            "name": "ਲੁਧਿਆਣਾ ਹਾਊਸ",
            "template_key": "family_3bhk",
            "brief": {"notes": "Keep parents bedroom on ground floor.", "styleKey": "warm-modern"},
        },
    )
    assert created.status_code == 200
    pid = created.json()["id"]
    assert created.json()["brief"]["notes"] == "Keep parents bedroom on ground floor."

    # Approve project
    rev = client.post(
        f"/api/projects/{pid}/review",
        headers=headers,
        json={"review_status": "approved", "review_note": "Approved v1"},
    )
    assert rev.status_code == 200
    assert rev.json()["project"]["review_status"] == "approved"

    # Apply valid edit -> creates v2 and MUST reset approval back to draft!
    ed = client.post(
        f"/api/projects/{pid}/versions/edit",
        headers=headers,
        json={"edit_text": "rename living room to Family Lounge"},
    )
    assert ed.status_code == 200
    assert ed.json()["saved_version"] == 2

    fetched = client.get(f"/api/projects/{pid}", headers=headers)
    assert fetched.status_code == 200
    proj = fetched.json()["project"]
    assert proj["review_status"] == "draft"
    assert proj["review_note"] is None
    assert proj["brief"]["notes"] == "Keep parents bedroom on ground floor."


def test_geocode_endpoint_returns_real_coordinates_and_handles_missing(tmp_path: Path) -> None:
    client = _make_isolated_client(tmp_path)

    class _FakeResp:
        def __init__(self, payload: str) -> None:
            self._data = payload.encode("utf-8")

        def read(self) -> bytes:
            return self._data

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    fake_amritsar = json.dumps([
        {"display_name": "Amritsar, Punjab, India", "lat": "31.6340", "lon": "74.8723"}
    ])
    with patch("archmind.api.site_routes.urllib.request.urlopen", return_value=_FakeResp(fake_amritsar)):
        r = client.get("/api/site/geocode?q=Amritsar")
        assert r.status_code == 200
        assert abs(r.json()["latitude_deg"] - 31.634) < 0.001
        assert abs(r.json()["longitude_deg"] - 74.8723) < 0.001

    with patch("archmind.api.site_routes.urllib.request.urlopen", return_value=_FakeResp("[]")):
        r_miss = client.get("/api/site/geocode?q=NoSuchPlaceXYZ123")
        assert r_miss.status_code == 404
