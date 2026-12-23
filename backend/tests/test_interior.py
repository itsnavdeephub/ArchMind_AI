"""Tests for the Advanced Interior Designer engine and FastAPI endpoints."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from archmind.api.app import create_app
from archmind.interior import InteriorDesignRequest, PALETTES, design_interior
from archmind.models import BuildingModel
from archmind.validation import validate_building_model

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_3BHK = REPO_ROOT / "fixtures" / "family_3bhk_two_floor.json"


def _load_3bhk() -> BuildingModel:
    return BuildingModel.model_validate_json(FIXTURE_3BHK.read_text(encoding="utf-8"))


def test_full_home_interior_auto_furnish_ceiling_and_lighting() -> None:
    model = _load_3bhk()
    resp = design_interior(
        InteriorDesignRequest(
            model=model,
            palette_key="contemporary_sage",
            ceiling_style="cove_perimeter",
            kitchen_layout="u_shape",
            auto_furnish=True,
        )
    )
    assert resp.validation_valid is True
    assert validate_building_model(resp.model).is_valid is True
    assert resp.palette.key == "contemporary_sage"
    assert len(resp.room_plans) >= 6
    # Verify lighting & false ceiling generated for rooms
    assert all(len(rp.lights) >= 1 for rp in resp.room_plans)
    assert all(rp.ceiling.drop_mm == 140 for rp in resp.room_plans)
    # Verify kitchen work triangle note
    kit_plans = [rp for rp in resp.room_plans if rp.kitchen_layout == "u_shape"]
    assert kit_plans and kit_plans[0].kitchen_work_triangle_note is not None


def test_room_specific_redesign_preserves_other_rooms() -> None:
    model = _load_3bhk()
    kitchen_id = next(r.id for r in model.floors[0].rooms if r.room_type.value == "kitchen")
    # Record non-kitchen furniture before redesign
    other_before = [
        f.model_dump()
        for f in model.floors[0].furniture
        if f.room_id != kitchen_id
    ]
    resp = design_interior(
        InteriorDesignRequest(
            model=model,
            target_room_id=kitchen_id,
            kitchen_layout="parallel",
            ceiling_style="timber_baffle",
            palette_key="classic_teak",
        )
    )
    assert len(resp.room_plans) == 1
    assert resp.room_plans[0].room_id == kitchen_id
    assert resp.room_plans[0].ceiling.style == "timber_baffle"
    other_after = [
        f.model_dump()
        for f in resp.model.floors[0].furniture
        if f.room_id != kitchen_id
    ]
    assert other_after == other_before


def test_interior_api_palettes_and_design_endpoints() -> None:
    client = TestClient(create_app())
    pal_resp = client.get("/api/studio/interior/palettes")
    assert pal_resp.status_code == 200
    assert len(pal_resp.json()["palettes"]) == len(PALETTES)

    model_json = json.loads(FIXTURE_3BHK.read_text(encoding="utf-8"))
    des_resp = client.post(
        "/api/studio/interior/design",
        json={
            "model": model_json,
            "palette_key": "scandinavian_linen",
            "wall_texture": "linen",
            "ceiling_style": "tray",
            "kitchen_layout": "l_shape",
            "auto_furnish": True,
        },
    )
    assert des_resp.status_code == 200
    body = des_resp.json()
    assert body["validation_valid"] is True
    assert body["palette"]["key"] == "scandinavian_linen"
    assert len(body["room_plans"]) >= 6
