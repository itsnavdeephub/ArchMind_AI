"""Tests for site-level housing society & commercial building masterplan engine and API."""

from __future__ import annotations

from fastapi.testclient import TestClient

from archmind.api.app import create_app
from archmind.models.common import Point2D
from archmind.site_dev import SiteDevGenerateRequest, generate_site_development, validate_site_development


def test_housing_society_masterplan_contains_all_required_systems() -> None:
    resp = generate_site_development(
        SiteDevGenerateRequest(
            name="Greenview Residency",
            development_type="housing_society",
            width_mm=90_000,
            depth_mm=75_000,
            num_blocks=4,
            floors_per_block=8,
            stilt_or_podium_floors=1,
            include_clubhouse=True,
            include_basement_parking=True,
        )
    )
    m = resp.model
    met = resp.metrics
    assert met.is_valid is True, [i.model_dump() for i in met.issues]
    assert len([b for b in m.buildings if b.kind == "apartment_block"]) == 4
    assert any(b.kind == "amenity_clubhouse" for b in m.buildings)
    assert len(m.roads) >= 2
    assert len(m.open_spaces) >= 1
    assert len(m.parking_zones) >= 3  # surface + stilt + basement
    assert len(m.amenities) >= 3
    assert m.emergency_access.min_width_mm >= 6000
    assert len(m.emergency_access.hydrant_positions_mm) == 4
    assert met.total_lifts >= 8
    assert met.total_shared_stairs >= 8
    assert met.water_demand_kld > 0
    assert met.sewage_load_kld > 0
    assert all(b.height_mm > 20_000 for b in m.buildings if b.kind == "apartment_block")
    assert any("UNVERIFIED" in d for d in met.disclaimers)
    networks = {p.network for p in m.utilities.pipes}
    assert networks == {"water_supply", "sewerage", "stormwater_drainage"}


def test_commercial_complex_and_validator_catches_overlap_and_missing_lift() -> None:
    comm = generate_site_development(
        SiteDevGenerateRequest(
            name="Skyline Business Park",
            development_type="commercial_complex",
            width_mm=100_000,
            depth_mm=80_000,
            num_blocks=3,
            floors_per_block=12,
            stilt_or_podium_floors=2,
        )
    )
    assert comm.metrics.is_valid is True
    assert comm.metrics.far_fsi > 1.0
    assert all(b.vertical_core.fire_lift_included for b in comm.model.buildings if b.kind == "commercial_block")

    # Deliberately break a model: overlap two buildings + remove lift on tall tower
    broken = comm.model.model_copy(deep=True)
    broken.buildings[1].footprint_mm = list(broken.buildings[0].footprint_mm)
    broken.buildings[0].vertical_core.lift_count = 0
    report = validate_site_development(broken)
    assert report.is_valid is False
    codes = {i.code for i in report.issues}
    assert "BUILDING_OVERLAP" in codes
    assert "MISSING_LIFT" in codes


def test_site_dev_api_generate_and_validate_endpoints() -> None:
    app = create_app()
    client = TestClient(app)

    gen = client.post(
        "/api/studio/site-dev/generate",
        json={
            "name": "Harmony Enclave",
            "development_type": "mixed_use",
            "width_mm": 85_000,
            "depth_mm": 70_000,
            "num_blocks": 3,
            "floors_per_block": 7,
            "stilt_or_podium_floors": 1,
        },
    )
    assert gen.status_code == 200
    payload = gen.json()
    assert payload["metrics"]["is_valid"] is True
    assert len(payload["model"]["buildings"]) >= 3

    val = client.post("/api/studio/site-dev/validate", json=payload["model"])
    assert val.status_code == 200
    assert val.json()["is_valid"] is True
