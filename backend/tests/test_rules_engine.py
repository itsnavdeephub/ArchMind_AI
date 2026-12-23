"""Unit tests for YAML bylaw loader and rules engine (pass, fail, and unverified per rule)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from archmind.models import BuildingModel, Point2D, RoomType, Wall, WallKind
from archmind.rules import (
    BylawRule,
    RuleCategory,
    RuleCheckType,
    RuleStatus,
    evaluate_bylaws,
    evaluate_rule,
    load_bylaws_yaml,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATE_YAML = REPO_ROOT / "data" / "bylaws" / "template_unverified.yaml"
SYNTHETIC_YAML = Path(__file__).resolve().parent / "fixtures" / "synthetic_bylaws_test.yaml"
FIXTURES_DIR = REPO_ROOT / "fixtures"


def _load_model(name: str = "family_3bhk_two_floor.json") -> BuildingModel:
    return BuildingModel.model_validate_json((FIXTURES_DIR / name).read_text(encoding="utf-8"))


def _rule(rule_id: str) -> BylawRule:
    ruleset = load_bylaws_yaml(SYNTHETIC_YAML)
    return next(r for r in ruleset.rules if r.id == rule_id)


def _rect(x0: int, y0: int, x1: int, y1: int) -> list[Point2D]:
    return [
        Point2D(x=x0, y=y0),
        Point2D(x=x1, y=y0),
        Point2D(x=x1, y=y1),
        Point2D(x=x0, y=y1),
    ]


# --- Template & Loader Tests ---

def test_template_yaml_loads_and_outputs_all_unverified() -> None:
    ruleset = load_bylaws_yaml(TEMPLATE_YAML)
    expected_categories = {c for c in RuleCategory}
    assert {r.category for r in ruleset.rules} == expected_categories

    model = _load_model()
    report = evaluate_bylaws(model, ruleset)
    assert report.summary.total == len(ruleset.rules)
    assert report.summary.passed == 0
    assert report.summary.failed == 0
    assert report.summary.unverified == len(ruleset.rules)
    assert all(res.status == RuleStatus.UNVERIFIED for res in report.results)
    assert all(res.source_document and res.clause for res in report.results)


def test_loader_rejects_invalid_yaml_configs(tmp_path: Path) -> None:
    # Non-mapping top level
    bad_top = tmp_path / "list.yaml"
    bad_top.write_text("- item1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="top-level mapping"):
        load_bylaws_yaml(bad_top)

    # Duplicate IDs
    dup = tmp_path / "dup.yaml"
    dup.write_text(
        """
jurisdiction: TEST
source_document: Spec
rules:
  - id: r1
    category: parking
    check: parking_spaces_min
    description: desc
    value: 1
    unit: spaces
    source_document: Spec
    clause: "1"
    date_checked: "2026-12-22"
    verified: true
  - id: r1
    category: far
    check: far_max
    description: desc
    value: 1.5
    unit: ratio
    source_document: Spec
    clause: "2"
    date_checked: "2026-12-22"
    verified: true
""",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Duplicate bylaw rule id"):
        load_bylaws_yaml(dup)

    # Unsupported unit
    bad_unit = tmp_path / "unit.yaml"
    bad_unit.write_text(
        """
jurisdiction: TEST
source_document: Spec
rules:
  - id: h1
    category: height
    check: building_height_max
    description: desc
    value: 10
    unit: liters
    source_document: Spec
    clause: "1"
    date_checked: "2026-12-22"
    verified: true
""",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="unsupported unit"):
        load_bylaws_yaml(bad_unit)

    # Room-scoped rule missing room_types
    missing_rt = tmp_path / "rt.yaml"
    missing_rt.write_text(
        """
jurisdiction: TEST
source_document: Spec
rules:
  - id: a1
    category: min_room_size
    check: min_room_area
    description: desc
    value: 9
    unit: m2
    source_document: Spec
    clause: "1"
    date_checked: "2026-12-22"
    verified: true
""",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="at least one room_type"):
        load_bylaws_yaml(missing_rt)


def test_provenance_gaps_force_unverified() -> None:
    model = _load_model()
    base = _rule("parking_spaces_min")

    for patch in (
        {"verified": False},
        {"value": None},
        {"date_checked": None},
        {"source_document": "UNVERIFIED placeholder"},
        {"clause": "TBD"},
    ):
        res = evaluate_rule(base.model_copy(update=patch), model)
        assert res.status == RuleStatus.UNVERIFIED


# --- Every single rule check: PASS and FAIL tests ---

def test_setback_front_min_pass_and_fail() -> None:
    # family_3bhk has road_side=east, outer east wall face at x=9500 on 12000 plot -> 2500 mm
    model = _load_model()
    rule = _rule("setback_front_min")
    res_pass = evaluate_rule(rule, model)
    assert res_pass.status == RuleStatus.PASS
    assert res_pass.measured_value == pytest.approx(2500.0)

    # Fail when threshold raised above 2500 mm
    res_fail = evaluate_rule(rule.model_copy(update={"value": 3000}), model)
    assert res_fail.status == RuleStatus.FAIL
    assert "east" in res_fail.element_ids


def test_setback_rear_min_pass_and_fail() -> None:
    # Rear is west: outer west wall face at x=1500 mm
    model = _load_model()
    rule = _rule("setback_rear_min")
    assert evaluate_rule(rule, model).status == RuleStatus.PASS
    res_fail = evaluate_rule(rule.model_copy(update={"value": 2000}), model)
    assert res_fail.status == RuleStatus.FAIL
    assert "west" in res_fail.element_ids


def test_setback_side_min_pass_and_fail() -> None:
    # Sides are north (1500 mm) and south (1500 mm)
    model = _load_model()
    rule = _rule("setback_side_min")
    assert evaluate_rule(rule, model).status == RuleStatus.PASS
    res_fail = evaluate_rule(rule.model_copy(update={"value": 1800}), model)
    assert res_fail.status == RuleStatus.FAIL
    assert set(res_fail.element_ids) == {"north", "south"}


def test_directional_setbacks_pass_and_fail_and_boundary_wall_ignored() -> None:
    model = _load_model()
    # Add a plot-edge BOUNDARY wall; must NOT affect building setbacks.
    model.floors[0].walls.append(
        Wall(
            id="g_compound_w",
            kind=WallKind.BOUNDARY,
            start=Point2D(x=100, y=100),
            end=Point2D(x=100, y=14900),
            thickness_mm=200,
            height_mm=1800,
        )
    )
    for rid, too_strict in (
        ("setback_north_min", 1600),
        ("setback_south_min", 1600),
        ("setback_east_min", 2600),
        ("setback_west_min", 1600),
    ):
        rule = _rule(rid)
        assert evaluate_rule(rule, model).status == RuleStatus.PASS
        assert evaluate_rule(rule.model_copy(update={"value": too_strict}), model).status == RuleStatus.FAIL


def test_ground_coverage_max_pass_and_fail() -> None:
    model = _load_model()
    rule = _rule("ground_coverage_max")
    # Plot = 180 m2; enclosed GF = 7800*11800 - 4200*3600 = 92.04 - 15.12 = 76.92 m2 -> 42.73%
    res_pass = evaluate_rule(rule, model)
    assert res_pass.status == RuleStatus.PASS
    assert res_pass.measured_value == pytest.approx(42.73, abs=0.05)

    res_fail = evaluate_rule(rule.model_copy(update={"value": 40}), model)
    assert res_fail.status == RuleStatus.FAIL

    # With exterior parking included: 92.04 / 180 = 51.13% -> fails limit 50%
    res_ext_fail = evaluate_rule(
        rule.model_copy(update={"value": 50, "include_exterior_spaces": True}),
        model,
    )
    assert res_ext_fail.status == RuleStatus.FAIL


def test_far_max_pass_and_fail() -> None:
    model = _load_model()
    rule = _rule("far_max")
    # Enclosed GF (76.92) + Enclosed FF (78.0 - 13.68 = 64.32) = 141.24 / 180 = 0.785
    res_pass = evaluate_rule(rule, model)
    assert res_pass.status == RuleStatus.PASS
    assert res_pass.measured_value == pytest.approx(0.785, abs=0.01)

    res_fail = evaluate_rule(rule.model_copy(update={"value": 0.7}), model)
    assert res_fail.status == RuleStatus.FAIL


def test_building_height_max_pass_and_fail() -> None:
    model = _load_model()
    rule = _rule("building_height_max")
    # Floor 1 elevation 3650 + floor_to_floor 3200 = 6850 mm = 6.85 m
    res_pass = evaluate_rule(rule, model)
    assert res_pass.status == RuleStatus.PASS
    assert res_pass.measured_value == pytest.approx(6.85)

    res_fail = evaluate_rule(rule.model_copy(update={"value": 6.5}), model)
    assert res_fail.status == RuleStatus.FAIL


def test_min_room_area_pass_and_fail_and_unit_conversion() -> None:
    model = _load_model()
    rule = _rule("min_area_habitable")
    res_pass = evaluate_rule(rule, model)
    assert res_pass.status == RuleStatus.PASS

    # Fail when bedroom shrunk below 9.0 m2 (2000 x 3000 = 6 m2)
    model.floors[0].rooms[0].polygon = _rect(1600, 1600, 3600, 4600)
    res_fail = evaluate_rule(rule, model)
    assert res_fail.status == RuleStatus.FAIL
    assert "g_bed1" in res_fail.element_ids

    # Missing room type returns unverified
    missing_res = evaluate_rule(
        rule.model_copy(update={"room_types": [RoomType.COURTYARD]}),
        model,
    )
    assert missing_res.status == RuleStatus.UNVERIFIED


def test_min_room_width_pass_and_fail() -> None:
    model = _load_model()
    rule = _rule("min_width_habitable")
    assert evaluate_rule(rule, model).status == RuleStatus.PASS

    # Narrow guest bedroom width to 2000 mm
    model.floors[0].rooms[0].polygon = _rect(1600, 1600, 3600, 5200)
    res_fail = evaluate_rule(rule, model)
    assert res_fail.status == RuleStatus.FAIL
    assert "g_bed1" in res_fail.element_ids


def test_ventilation_opening_ratio_pass_and_fail() -> None:
    model = _load_model("compact_1bhk_single_floor.json")
    rule = _rule("ventilation_opening_ratio_min")
    # Default windows in compact_1bhk are <10% for some rooms (e.g., bath1 0.3 / 8.68 = 3.46%)
    res_fail = evaluate_rule(rule, model)
    assert res_fail.status == RuleStatus.FAIL
    assert "f0_bath1" in res_fail.element_ids

    # Lower threshold to 3% -> passes across all enclosed rooms (lowest is bath1 ~3.46%)
    res_pass = evaluate_rule(rule.model_copy(update={"value": 3.0}), model)
    assert res_pass.status == RuleStatus.PASS


def test_stair_width_riser_and_tread_pass_fail_and_single_floor_unverified() -> None:
    single = _load_model("compact_1bhk_single_floor.json")
    for rid in ("stair_width_min", "stair_riser_height_max", "stair_tread_depth_min"):
        assert evaluate_rule(_rule(rid), single).status == RuleStatus.UNVERIFIED

    two_floor = _load_model()  # stair_main: width=1000, riser=160, tread=250
    w_rule = _rule("stair_width_min")
    assert evaluate_rule(w_rule, two_floor).status == RuleStatus.PASS
    two_floor.stairs[0].width_mm = 750
    assert evaluate_rule(w_rule, two_floor).status == RuleStatus.FAIL

    r_rule = _rule("stair_riser_height_max")
    assert evaluate_rule(r_rule, two_floor).status == RuleStatus.PASS
    two_floor.stairs[0].riser_height_mm = 210
    assert evaluate_rule(r_rule, two_floor).status == RuleStatus.FAIL

    t_rule = _rule("stair_tread_depth_min")
    assert evaluate_rule(t_rule, two_floor).status == RuleStatus.PASS
    two_floor.stairs[0].tread_depth_mm = 200
    assert evaluate_rule(t_rule, two_floor).status == RuleStatus.FAIL


def test_parking_spaces_min_pass_and_fail() -> None:
    rule = _rule("parking_spaces_min")
    with_parking = _load_model("family_3bhk_two_floor.json")
    assert evaluate_rule(rule, with_parking).status == RuleStatus.PASS

    no_parking = _load_model("compact_1bhk_single_floor.json")
    res_fail = evaluate_rule(rule, no_parking)
    assert res_fail.status == RuleStatus.FAIL
    assert res_fail.measured_value == 0


def test_full_report_counts_match_results() -> None:
    model = _load_model("family_3bhk_two_floor.json")
    ruleset = load_bylaws_yaml(SYNTHETIC_YAML)
    report = evaluate_bylaws(model, ruleset)
    assert report.summary.total == 17
    assert (
        report.summary.passed + report.summary.failed + report.summary.unverified
        == report.summary.total
    )
    assert all(r.clause and r.source_document and r.date_checked == date(2026, 12, 22) for r in report.results)
    assert {r.check for r in report.results} == {c for c in RuleCheckType}
