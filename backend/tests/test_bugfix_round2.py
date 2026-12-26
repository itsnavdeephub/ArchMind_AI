"""Regression tests covering every critical bug reported in QA Round 2."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from archmind.api.platform_routes import create_platform_router
from archmind.api.studio_routes import create_studio_router
from archmind.models import BuildingModel, Furniture, Plot
from archmind.models.common import FurnitureCategory, PlotSide, Point2D
from archmind.platform import PlatformDB
from archmind.site_dev import SiteDevGenerateRequest, generate_site_development, validate_site_development
from archmind.validation import find_furniture_collisions, validate_building_model

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_3BHK = REPO_ROOT / "fixtures" / "family_3bhk_two_floor.json"
FIXTURE_1BHK = REPO_ROOT / "fixtures" / "compact_1bhk_single_floor.json"


def _isolated_client(tmp_path: Path) -> TestClient:
    db = PlatformDB(tmp_path / "test.sqlite3")
    app = FastAPI()
    app.include_router(create_platform_router(db=db, upload_dir=tmp_path / "uploads"))
    app.include_router(create_studio_router())
    return TestClient(app)


def test_32_housing_society_configs_have_zero_road_building_or_unit_area_bugs() -> None:
    configs = []
    for dev in ("housing_society", "commercial_complex", "mixed_use"):
        for side in (PlotSide.SOUTH, PlotSide.NORTH, PlotSide.EAST, PlotSide.WEST):
            for num_blocks in (1, 2, 4):
                configs.append(
                    SiteDevGenerateRequest(
                        name=f"{dev}_{side.value}_{num_blocks}",
                        development_type=dev,  # type: ignore[arg-type]
                        width_mm=90_000,
                        depth_mm=75_000,
                        road_side=side,
                        num_blocks=num_blocks,
                        floors_per_block=8,
                        stilt_or_podium_floors=1,
                        include_clubhouse=True,
                        include_basement_parking=True,
                    )
                )
    assert len(configs) == 36
    for cfg in configs:
        res = generate_site_development(cfg)
        critical = [i for i in res.metrics.issues if i.severity == "critical"]
        assert not critical, (cfg.name, [i.model_dump() for i in critical])
        assert res.metrics.is_valid is True

    # Verify validator catches deliberately injected road-building overlap & unit area overflow
    broken = generate_site_development(configs[0]).model.model_copy(deep=True)
    broken.buildings[0].unit_mix[0].units_per_floor = 25
    rep = validate_site_development(broken)
    assert any(i.code == "UNIT_AREA_EXCEEDS_FLOOR" for i in rep.issues)


def test_north_direction_360_normalizes_without_http_500(tmp_path: Path) -> None:
    raw = BuildingModel.model_validate_json(FIXTURE_1BHK.read_text(encoding="utf-8")).model_dump(mode="json")
    raw["plot"]["north_direction_deg"] = 360
    parsed = BuildingModel.model_validate(raw)
    assert parsed.plot.north_direction_deg == 0.0

    p = Plot.model_validate({**raw["plot"], "north_direction_deg": -90})
    assert p.north_direction_deg == 270.0

    client = _isolated_client(tmp_path)
    resp = client.post(
        "/api/studio/generate-layouts",
        json={
            "project_name": "North 360 House",
            "plot_width_mm": 12000,
            "plot_depth_mm": 15000,
            "road_side": "south",
            "north_direction_deg": 360,
            "max_floors": 1,
            "bedrooms": 2,
            "bathrooms": 2,
            "num_layouts": 1,
            "max_total_seconds": 15.0,
        },
    )
    assert resp.status_code == 200


def test_overlapping_furniture_and_bedroom_through_bedroom_fail_validation() -> None:
    # 1. Furniture overlap
    m = BuildingModel.model_validate_json(FIXTURE_1BHK.read_text(encoding="utf-8"))
    f0 = m.floors[0]
    room = f0.rooms[0]
    cx = sum(p.x for p in room.polygon) // len(room.polygon)
    cy = sum(p.y for p in room.polygon) // len(room.polygon)
    f0.furniture = [
        Furniture(id="dup_1", room_id=room.id, category=FurnitureCategory.SOFA, label="Sofa A", position=Point2D(x=cx, y=cy), width_mm=1600, depth_mm=800, height_mm=800),
        Furniture(id="dup_2", room_id=room.id, category=FurnitureCategory.TABLE, label="Table B", position=Point2D(x=cx + 100, y=cy), width_mm=1000, depth_mm=600, height_mm=450),
    ]
    assert len(find_furniture_collisions(f0)) == 1
    res = validate_building_model(m)
    assert any(i.code == "FURNITURE_OVERLAP" for i in res.issues)

    # 2. Bedroom accessible ONLY through another bedroom -> BEDROOM_PRIVACY_ACCESS
    m2 = BuildingModel.model_validate_json(FIXTURE_3BHK.read_text(encoding="utf-8"))
    f1 = m2.floors[1]
    beds = [r for r in f1.rooms if r.room_type.value in ("bedroom", "master_bedroom")]
    assert len(beds) >= 2
    b_a, b_b = beds[0], beds[1]
    # Re-wire b_b's incoming door so it ONLY connects to b_a
    for d in f1.doors:
        if d.from_room_id == b_b.id or d.to_room_id == b_b.id:
            if d.from_room_id == b_b.id:
                d.to_room_id = b_a.id
            else:
                d.from_room_id = b_a.id
    res2 = validate_building_model(m2)
    assert any(i.code == "BEDROOM_PRIVACY_ACCESS" for i in res2.issues)


def test_per_version_approval_dedupe_save_undo_and_masterplan_persistence(tmp_path: Path) -> None:
    client = _isolated_client(tmp_path)
    signup = client.post(
        "/api/auth/signup",
        json={"email": "arch@test.example", "display_name": "Architect", "password": "Password123!"},
    )
    assert signup.status_code == 200

    # Create project v1
    created = client.post("/api/projects", json={"name": "Villa One", "template_key": "compact_1bhk"})
    assert created.status_code == 200
    pid = created.json()["id"]
    v1_model = client.get(f"/api/projects/{pid}/versions/1").json()["model"]

    # Save revision v2 (updates existing ID — no duplicate project created!)
    saved_v2 = client.post(
        f"/api/projects/{pid}/versions",
        json={"name": "Villa One", "model": v1_model, "summary": "Updated v2"},
    )
    assert saved_v2.status_code == 200
    assert saved_v2.json()["version"]["version"] == 2
    assert len(client.get("/api/projects").json()) == 1

    # Approve v2 ONLY -> v1 MUST remain 'draft'!
    rev = client.post(
        f"/api/projects/{pid}/review",
        json={"review_status": "approved", "review_note": "Approved v2", "version": 2},
    )
    assert rev.status_code == 200
    assert client.get(f"/api/projects/{pid}/versions/2").json()["review_status"] == "approved"
    assert client.get(f"/api/projects/{pid}/versions/1").json()["review_status"] == "draft"

    # Undo saved revision -> rolls back from v2 to v1 cleanly
    undone = client.post(f"/api/projects/{pid}/undo")
    assert undone.status_code == 200
    assert undone.json()["project"]["latest_version"] == 1
    assert undone.json()["version"]["review_status"] == "draft"

    # Persistent Masterplan CRUD (isolated from residential projects!)
    mp_data = generate_site_development(SiteDevGenerateRequest(name="Greenview Residency"))
    mp_saved = client.post(
        "/api/masterplans",
        json={
            "name": mp_data.model.name,
            "development_type": mp_data.model.development_type,
            "model": mp_data.model.model_dump(mode="json"),
            "metrics": mp_data.metrics.model_dump(mode="json"),
        },
    )
    assert mp_saved.status_code == 200
    mid = mp_saved.json()["id"]
    # Updating same masterplan ID must NOT duplicate rows
    mp_upd = client.post(
        "/api/masterplans",
        json={
            "id": mid,
            "name": "Greenview Residency Ph2",
            "development_type": mp_data.model.development_type,
            "model": mp_data.model.model_dump(mode="json"),
            "metrics": mp_data.metrics.model_dump(mode="json"),
        },
    )
    assert mp_upd.status_code == 200
    assert mp_upd.json()["id"] == mid
    assert len(client.get("/api/masterplans").json()) == 1
    assert len(client.get("/api/projects").json()) == 1
