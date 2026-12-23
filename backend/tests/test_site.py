"""Tests for site location, summer/winter solar positions, per-room sun, wind, and photo uploads."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from archmind.api.app import create_app
from archmind.models import BuildingModel, VerificationStatus
from archmind.site import (
    LEGAL_BOUNDARY_NOTICE,
    SiteLocation,
    SitePhotoStore,
    compute_site_sun_report,
    compute_sun_position,
    load_wind_json,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
WIND_TEMPLATE = REPO_ROOT / "data" / "weather" / "wind_template_unverified.json"
FIXTURE_1BHK = REPO_ROOT / "fixtures" / "compact_1bhk_single_floor.json"

# Minimal valid 1x1 PNG bytes
TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _load_1bhk() -> BuildingModel:
    return BuildingModel.model_validate_json(FIXTURE_1BHK.read_text(encoding="utf-8"))


def test_northern_hemisphere_summer_and_winter_sun_directions() -> None:
    # London (51.5074 N, -0.1278 W, UTC+0)
    summer_noon = compute_sun_position(51.5074, -0.1278, date(2026, 6, 21), 12.0, 0.0)
    winter_noon = compute_sun_position(51.5074, -0.1278, date(2026, 12, 21), 12.0, 0.0)

    # Solar noon is due South (~180 deg), and summer noon is dramatically higher than winter noon.
    assert abs(summer_noon.azimuth_deg - 180.0) < 5.0
    assert abs(winter_noon.azimuth_deg - 180.0) < 5.0
    assert summer_noon.altitude_deg == pytest.approx(61.9, abs=1.5)
    assert winter_noon.altitude_deg == pytest.approx(15.1, abs=1.5)
    assert summer_noon.altitude_deg > winter_noon.altitude_deg + 40.0

    # Sunrise direction: NE in NH summer (< 85 deg), SE in NH winter (> 95 deg).
    summer_am = compute_sun_position(51.5074, -0.1278, date(2026, 6, 21), 5.0, 0.0)
    winter_am = compute_sun_position(51.5074, -0.1278, date(2026, 12, 21), 9.0, 0.0)
    assert summer_am.is_above_horizon and 40.0 < summer_am.azimuth_deg < 85.0
    assert winter_am.is_above_horizon and 120.0 < winter_am.azimuth_deg < 160.0

    # Sunset direction: NW in NH summer (> 275 deg), SW in NH winter (< 240 deg).
    summer_pm = compute_sun_position(51.5074, -0.1278, date(2026, 6, 21), 19.0, 0.0)
    winter_pm = compute_sun_position(51.5074, -0.1278, date(2026, 12, 21), 15.0, 0.0)
    assert summer_pm.is_above_horizon and 275.0 < summer_pm.azimuth_deg < 320.0
    assert winter_pm.is_above_horizon and 200.0 < winter_pm.azimuth_deg < 245.0


def test_southern_hemisphere_summer_and_winter_sun_directions() -> None:
    # Sydney (-33.8688 S, 151.2093 E, UTC+10): noon sun is due NORTH (~0 / 360 deg).
    dec_summer = compute_sun_position(-33.8688, 151.2093, date(2026, 12, 21), 12.0, 10.0)
    jun_winter = compute_sun_position(-33.8688, 151.2093, date(2026, 6, 21), 12.0, 10.0)

    def dist_to_north(az: float) -> float:
        return min(az, 360.0 - az)

    assert dist_to_north(dec_summer.azimuth_deg) < 10.0
    assert dist_to_north(jun_winter.azimuth_deg) < 10.0
    assert dec_summer.altitude_deg > jun_winter.altitude_deg + 40.0


def test_per_room_sun_exposure_differs_between_summer_and_winter() -> None:
    model = _load_1bhk()  # north_direction_deg = 0.0 (south living, north bed1)
    wind = load_wind_json(WIND_TEMPLATE)

    summer = compute_site_sun_report(model, 51.5074, -0.1278, date(2026, 6, 21), wind, 0.0)
    winter = compute_site_sun_report(model, 51.5074, -0.1278, date(2026, 12, 21), wind, 0.0)

    s_rooms = {r.room_id: r for r in summer.rooms}
    w_rooms = {r.room_id: r for r in winter.rooms}

    # South-facing living room sees sun on both solstices; winter sun stays strictly south all day!
    assert w_rooms["f0_living"].sunlit_fraction > 0.7
    assert s_rooms["f0_living"].sunlit_fraction > 0.4

    # North-facing bedroom sees direct sun in summer morning/evening, none in winter!
    assert s_rooms["f0_bed1"].sunlit_samples > 0
    assert w_rooms["f0_bed1"].sunlit_samples == 0

    # Windowless hallway receives zero direct sun.
    assert s_rooms["f0_hall"].sunlit_fraction == 0.0
    assert s_rooms["f0_hall"].window_sides_compass == []

    # Notice enforced.
    assert summer.map_is_legal_boundary is False
    assert "NOT legal plot boundaries" in summer.legal_boundary_notice


def test_wind_loader_template_and_verification_guards(tmp_path: Path) -> None:
    tpl = load_wind_json(WIND_TEMPLATE)
    assert tpl.status == VerificationStatus.UNVERIFIED
    assert tpl.prevailing_from_deg is None

    bad = tmp_path / "bad_wind.json"
    bad.write_text(
        json.dumps(
            {
                "source": "UNVERIFIED",
                "license": "UNSPECIFIED",
                "status": "VERIFIED",
                "prevailing_from_deg": 240.0,
                "effective_date": "2026-12-22",
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="VERIFIED wind record"):
        load_wind_json(bad)

    good = tmp_path / "good_wind.json"
    good.write_text(
        json.dumps(
            {
                "source": "Synthetic Test Weather File (NOT real station data)",
                "license": "CC-BY-4.0 (test fixture)",
                "effective_date": "2026-12-22",
                "status": "VERIFIED",
                "prevailing_from_deg": 225.0,
                "avg_speed_ms": 3.4,
            }
        ),
        encoding="utf-8",
    )
    rec = load_wind_json(good)
    assert rec.status == VerificationStatus.VERIFIED
    assert rec.prevailing_sector == "SW"


def test_site_photo_store_validation_and_api_endpoints(tmp_path: Path) -> None:
    store = SitePhotoStore(tmp_path / "uploads")
    saved = store.save_photo("../../evil.png", "image/png", TINY_PNG, caption="East frontage")
    assert saved.filename == "evil.png"
    assert saved.size_bytes == len(TINY_PNG)
    assert store.get_photo(saved.id) is not None

    with pytest.raises(ValueError, match="Unsupported photo content_type"):
        store.save_photo("a.html", "text/html", b"<html></html>")
    with pytest.raises(ValueError, match="do not match"):
        store.save_photo("fake.png", "image/png", b"not a real png")

    # FastAPI endpoint integration check (isolated DB + uploads dir so reruns are clean)
    from fastapi import FastAPI
    from archmind.api.platform_routes import create_platform_router
    from archmind.api.site_routes import create_site_router
    from archmind.platform import PlatformDB

    isolated_app = FastAPI()
    isolated_db = PlatformDB(tmp_path / "site_test.sqlite3")
    isolated_app.include_router(create_site_router(upload_dir=tmp_path / "api_site_uploads", db=isolated_db))
    isolated_app.include_router(create_platform_router(upload_dir=tmp_path / "api_proj_uploads", db=isolated_db))
    client = TestClient(isolated_app)
    notice = client.get("/api/site/notice").json()
    assert notice["map_is_legal_boundary"] is False
    assert notice["notice"] == LEGAL_BOUNDARY_NOTICE

    wind = client.get("/api/site/wind").json()
    assert wind["status"] == "UNVERIFIED"

    sun_resp = client.post(
        "/api/site/sun-path",
        json={
            "model": _load_1bhk().model_dump(mode="json"),
            "latitude_deg": 28.6139,
            "longitude_deg": 77.2090,
            "timezone_offset_hours": 5.5,
            "target_date": "2026-06-21",
        },
    )
    assert sun_resp.status_code == 200
    assert sun_resp.json()["map_is_legal_boundary"] is False
    assert len(sun_resp.json()["samples"]) > 20

    # Unauthenticated photo upload must be rejected (401)
    unauth = client.post(
        "/api/site/photos",
        files={"file": ("site.png", TINY_PNG, "image/png")},
    )
    assert unauth.status_code == 401

    # Authenticate user A and upload a private site photo
    signup_a = client.post(
        "/api/auth/signup",
        json={"email": "site_a@example.com", "display_name": "User A", "password": "Password123!"},
    )
    assert signup_a.status_code == 200
    tok_a = signup_a.json()["token"]
    up = client.post(
        "/api/site/photos",
        headers={"Authorization": f"Bearer {tok_a}"},
        files={"file": ("site.png", TINY_PNG, "image/png")},
        data={"caption": "Road view"},
    )
    assert up.status_code == 200
    pid = up.json()["id"]
    dl = client.get(f"/api/site/photos/{pid}", headers={"Authorization": f"Bearer {tok_a}"})
    assert dl.status_code == 200 and dl.content == TINY_PNG

    # User B must NOT see or download User A's photo
    signup_b = client.post(
        "/api/auth/signup",
        json={"email": "site_b@example.com", "display_name": "User B", "password": "Password123!"},
    )
    tok_b = signup_b.json()["token"]
    assert client.get(f"/api/site/photos/{pid}", headers={"Authorization": f"Bearer {tok_b}"}).status_code == 404
    assert client.get("/api/site/photos", headers={"Authorization": f"Bearer {tok_b}"}).json() == []

    loc = SiteLocation(latitude_deg=28.6, longitude_deg=77.2)
    assert loc.map_is_legal_boundary is False
