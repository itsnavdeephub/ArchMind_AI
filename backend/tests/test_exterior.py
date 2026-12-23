"""Tests for D. Advanced Exterior Designer engine, API endpoints, and 5-view facade renders."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from archmind.api.app import create_app
from archmind.exterior import EXTERIOR_MATERIALS, FACADE_STYLES, ExteriorDesignRequest, design_exterior
from archmind.models import BuildingModel

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_3BHK = REPO_ROOT / "fixtures" / "family_3bhk_two_floor.json"
FIXTURE_1BHK = REPO_ROOT / "fixtures" / "compact_1bhk_single_floor.json"


def _load(path: Path) -> dict:
    return BuildingModel.model_validate_json(path.read_text(encoding="utf-8")).model_dump(mode="json")


def test_all_five_facade_styles_and_six_materials_work() -> None:
    model_dict = _load(FIXTURE_3BHK)
    assert len(FACADE_STYLES) == 5
    assert len(EXTERIOR_MATERIALS) == 6
    keys = {s.key for s in FACADE_STYLES}
    assert keys == {"modern", "traditional", "luxury", "minimalist", "indian_contemporary"}

    for s in FACADE_STYLES:
        plan = design_exterior(ExteriorDesignRequest(model=model_dict, facade_style=s.key))
        assert plan.facade_style.key == s.key
        assert len(plan.material_alternatives) == 6
        assert plan.boundary_wall.bylaw_status.value == "UNVERIFIED"
        assert len(plan.exterior_lights) >= 4
        assert "ILLUSTRATIVE" in " ".join(plan.disclaimers)

    indian = design_exterior(
        ExteriorDesignRequest(model=model_dict, facade_style="indian_contemporary")
    )
    kinds = {e.kind for e in indian.facade_elements}
    assert "jali_screen" in kinds
    assert "chajja_overhang" in kinds


def test_boundary_gate_matches_road_side_and_trees_avoid_building() -> None:
    # 3BHK has EAST road frontage
    east_model = BuildingModel.model_validate(_load(FIXTURE_3BHK))
    east_plan = design_exterior(
        ExteriorDesignRequest(
            model=east_model.model_dump(mode="json"),
            facade_style="luxury",
            carport_canopy=True,
            parking_surface="granite_strip",
        )
    )
    assert east_plan.boundary_wall.road_side.value == "east"
    assert east_plan.boundary_wall.gate_start_mm.x == east_model.plot.width_mm
    assert east_plan.boundary_wall.gate_end_mm.x == east_model.plot.width_mm
    assert east_plan.parking_and_driveway.carport_canopy is True

    # 1BHK has SOUTH road frontage
    south_model = BuildingModel.model_validate(_load(FIXTURE_1BHK))
    south_plan = design_exterior(
        ExteriorDesignRequest(model=south_model.model_dump(mode="json"), facade_style="minimalist")
    )
    assert south_plan.boundary_wall.road_side.value == "south"
    assert south_plan.boundary_wall.gate_start_mm.y == 0

    # Verify placed trees do not sit strictly inside any ground-floor built room
    gf = min(south_model.floors, key=lambda f: f.index)
    rects = [
        (min(p.x for p in r.polygon), min(p.y for p in r.polygon), max(p.x for p in r.polygon), max(p.y for p in r.polygon))
        for r in gf.rooms
        if not r.is_exterior
    ]
    for tree in south_plan.landscaping.trees:
        tx, ty = tree.position_mm.x, tree.position_mm.y
        for x0, y0, x1, y1 in rects:
            assert not (x0 < tx < x1 and y0 < ty < y1), f"Tree {tree.id} overlaps building room!"


def test_exterior_api_and_stylized_render_views_lock_geometry() -> None:
    app = create_app()
    client = TestClient(app)

    styles_resp = client.get("/api/studio/exterior/styles")
    assert styles_resp.status_code == 200
    body = styles_resp.json()
    assert len(body["styles"]) == 5
    assert len(body["materials"]) == 6
    assert isinstance(body["controlnet_configured"], bool)

    model_dict = _load(FIXTURE_1BHK)
    design_resp = client.post(
        "/api/studio/exterior/design",
        json={
            "model": model_dict,
            "facade_style": "indian_contemporary",
            "material_key": "sandstone",
            "boundary_wall_height_mm": 1950,
            "gate_type": "timber_louvre",
            "landscape_preset": "lush_courtyard",
            "balcony_railing": "terracotta_jali",
            "terrace_feature": "pergola_garden",
            "parking_surface": "permeable_grass",
            "carport_canopy": True,
            "lighting_mode": "night",
        },
    )
    assert design_resp.status_code == 200
    plan = design_resp.json()
    assert plan["active_material"]["key"] == "sandstone"
    assert plan["boundary_wall"]["height_mm"] == 1950
    assert plan["parking_and_driveway"]["surface"] == "permeable_grass"
    assert "blue-hour dusk" in plan["render_prompt"]

    # Photorealistic / depth+edge render endpoint across new style + lighting modes
    for style_name, lmode in (
        ("indian contemporary", "golden"),
        ("luxury", "night"),
        ("traditional", "day"),
    ):
        rr = client.post(
            "/api/studio/render-views",
            json={
                "model": model_dict,
                "style": style_name,
                "material_key": "sandstone",
                "lighting_mode": lmode,
                "width_px": 240,
                "height_px": 160,
            },
        )
        assert rr.status_code == 200
        rdata = rr.json()
        assert len(rdata["views"]) == 5
        assert rdata["all_views_aligned"] is True, (style_name, lmode, [v["alignment"] for v in rdata["views"]])
        assert all(v["is_illustrative"] is True for v in rdata["views"])
        assert "adapter_explanation" in rdata
