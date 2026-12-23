"""Tests for the 11-dimension Architectural Intelligence Engine and livability-aware scoring."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from archmind.api.app import create_app
from archmind.intelligence import evaluate_architecture
from archmind.models import BuildingModel, Plot, Requirements
from archmind.models.common import PlotSide, RoomType
from archmind.rules import load_bylaws_yaml
from archmind.site import load_wind_json
from archmind.solver.builder import PlacedRoom
from archmind.solver.schemas import RoomSpec
from archmind.solver.scoring import compute_score

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_1BHK = REPO_ROOT / "fixtures" / "compact_1bhk_single_floor.json"
FIXTURE_3BHK = REPO_ROOT / "fixtures" / "family_3bhk_two_floor.json"
TEMPLATE_BYLAWS = REPO_ROOT / "data" / "bylaws" / "template_unverified.yaml"
TEMPLATE_RATES = REPO_ROOT / "data" / "costs" / "rates_template_unverified.csv"
TEMPLATE_WIND = REPO_ROOT / "data" / "weather" / "wind_template_unverified.json"
SYNTH_BYLAWS = REPO_ROOT / "backend" / "tests" / "fixtures" / "synthetic_bylaws_test.yaml"
SYNTH_RATES = REPO_ROOT / "backend" / "tests" / "fixtures" / "synthetic_rates_test.csv"

EXPECTED_KEYS = {
    "sunlight",
    "cross_ventilation",
    "bedroom_privacy",
    "furniture_clearance",
    "door_conflicts",
    "staircase",
    "accessibility",
    "vastu",
    "regulations",
    "space_utilisation",
    "budget",
}


def test_all_eleven_dimensions_evaluated_honestly_on_templates() -> None:
    model = BuildingModel.model_validate_json(FIXTURE_3BHK.read_text(encoding="utf-8"))
    report = evaluate_architecture(
        model=model,
        ruleset=load_bylaws_yaml(TEMPLATE_BYLAWS),
        rates_csv_path=TEMPLATE_RATES,
        wind=load_wind_json(TEMPLATE_WIND),
        latitude_deg=30.901,
        longitude_deg=75.8573,
    )
    keys = {d.key for d in report.dimensions}
    assert keys == EXPECTED_KEYS
    assert report.overall_score is not None and 0 <= report.overall_score <= 100
    by_key = {d.key: d for d in report.dimensions}
    # Template bylaws & template rates MUST stay unverified — never fake 100!
    assert by_key["regulations"].status == "unverified"
    assert by_key["regulations"].score is None
    assert by_key["budget"].status == "unverified"
    assert by_key["budget"].score is None


def test_verified_bylaws_and_rates_score_numeric() -> None:
    model = BuildingModel.model_validate_json(FIXTURE_1BHK.read_text(encoding="utf-8"))
    report = evaluate_architecture(
        model=model,
        ruleset=load_bylaws_yaml(SYNTH_BYLAWS),
        rates_csv_path=SYNTH_RATES,
        wind=load_wind_json(TEMPLATE_WIND),
        budget_limit_override=900_000.0,
    )
    by_key = {d.key: d for d in report.dimensions}
    assert by_key["regulations"].score is not None
    assert by_key["budget"].score is not None
    assert by_key["budget"].status == "good"
    assert by_key["staircase"].status == "not_applicable"


def test_bedroom_through_bathroom_crashes_privacy_and_overall_score() -> None:
    raw = json.loads(FIXTURE_1BHK.read_text(encoding="utf-8"))
    for d in raw["floors"][0]["doors"]:
        if "f0_bed1" in (d.get("from_room_id"), d.get("to_room_id")):
            d["from_room_id"] = "f0_bath1"
            d["to_room_id"] = "f0_bed1"
    bad_model = BuildingModel.model_validate(raw)
    report = evaluate_architecture(
        model=bad_model,
        ruleset=load_bylaws_yaml(TEMPLATE_BYLAWS),
        rates_csv_path=TEMPLATE_RATES,
        wind=load_wind_json(TEMPLATE_WIND),
    )
    by_key = {d.key: d for d in report.dimensions}
    assert by_key["bedroom_privacy"].score == 0
    assert by_key["bedroom_privacy"].status == "fail"
    assert report.overall_score is not None and report.overall_score <= 49
    assert any("bathroom" in msg.lower() for msg in report.critical_issues)


def test_solver_circulation_score_no_longer_awards_30_of_30_for_broken_privacy() -> None:
    def _spec(rid: str, rtype: RoomType, circ: bool = False) -> RoomSpec:
        return RoomSpec(
            id=rid, name=rid, room_type=rtype, floor_index=0,
            min_width_mm=2000, max_width_mm=6000, min_area_mm2=4_000_000,
            target_area_mm2=12_000_000, is_circulation=circ,
        )

    placed = {
        0: [
            PlacedRoom(_spec("liv", RoomType.LIVING), 0, 0, 5000, 4000),
            PlacedRoom(_spec("bath", RoomType.BATHROOM), 5000, 0, 7000, 3000),
            PlacedRoom(_spec("bed", RoomType.BEDROOM), 5000, 3000, 9000, 7000),
        ]
    }
    plot = Plot(
        width_mm=12000, depth_mm=12000, road_side=PlotSide.SOUTH, north_direction_deg=0.0,
        setbacks_mm={"north_mm": 1000, "south_mm": 1000, "east_mm": 1000, "west_mm": 1000,
                     "source_ref": {"status": "UNVERIFIED", "source": "test"}},
    )
    reqs = Requirements(family_size=2, max_floors=1, bedrooms=1, bathrooms=1)

    # Zero circulation with bedroom -> MUST NOT get 30/30!
    no_edges = compute_score(placed, plot, reqs, enable_vastu=False)
    assert no_edges.circulation < 30

    # Bedroom accessed through bathroom -> MUST score 0/30!
    bad_edges = compute_score(
        placed, plot, reqs, enable_vastu=False,
        door_edges_by_floor={0: [("liv", "bath"), ("bath", "bed")]},
    )
    assert bad_edges.circulation == 0
    assert any("through bathroom" in d for d in bad_edges.details)


def test_evaluate_api_endpoint_returns_11_dimensions() -> None:
    client = TestClient(create_app())
    model = json.loads(FIXTURE_3BHK.read_text(encoding="utf-8"))
    resp = client.post(
        "/api/studio/evaluate",
        json={"model": model, "latitude_deg": 31.634, "longitude_deg": 74.8723},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["dimensions"]) == 11
    assert {d["key"] for d in body["dimensions"]} == EXPECTED_KEYS
