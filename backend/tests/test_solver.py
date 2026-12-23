"""Unit tests for scoring, builder helpers, and 20-plot OR-Tools CP-SAT suite."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from archmind.models import (
    Plot,
    PlotSide,
    Project,
    Requirements,
    RoomRequirement,
    RoomType,
    Setbacks,
    SourceRef,
    VastuPreference,
    VerificationStatus,
)
from archmind.rules import BylawRuleSet, RuleStatus, load_bylaws_yaml
from archmind.solver import SolverConfig, generate_layouts
from archmind.solver.builder import PlacedRoom, _subtract_intervals, compute_shared_segment
from archmind.solver.schemas import RoomSpec
from archmind.solver.scoring import compass_sector
from archmind.validation import validate_building_model

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATE_YAML = REPO_ROOT / "data" / "bylaws" / "template_unverified.yaml"
SYNTHETIC_YAML = Path(__file__).resolve().parent / "fixtures" / "synthetic_bylaws_test.yaml"
TS = datetime(2026, 12, 22, 12, 0, 0, tzinfo=timezone.utc)


def _proj(pid: str) -> Project:
    return Project(id=pid, name=pid, created_at=TS, updated_at=TS)


def _sb(n: int = 1500, s: int = 1500, e: int = 1000, w: int = 1000) -> Setbacks:
    return Setbacks(
        north_mm=n,
        south_mm=s,
        east_mm=e,
        west_mm=w,
        source_ref=SourceRef(
            status=VerificationStatus.UNVERIFIED,
            source="Synthetic solver test setback",
        ),
    )


def _plot(
    w: int,
    d: int,
    road: PlotSide = PlotSide.SOUTH,
    secondary: list[PlotSide] | None = None,
    north_deg: float = 0.0,
    setbacks: Setbacks | None = None,
) -> Plot:
    return Plot(
        width_mm=w,
        depth_mm=d,
        road_side=road,
        secondary_road_sides=secondary or [],
        north_direction_deg=north_deg,
        setbacks_mm=setbacks or _sb(
            n=2000 if road == PlotSide.NORTH else 1500,
            s=2000 if road == PlotSide.SOUTH else 1500,
            e=2000 if road == PlotSide.EAST else 1000,
            w=2000 if road == PlotSide.WEST else 1000,
        ),
    )


def _req(
    floors: int = 1,
    beds: int = 2,
    baths: int = 1,
    parking: int = 0,
    accessible: bool = False,
    vastu: VastuPreference = VastuPreference.NONE,
    extras: list[RoomRequirement] | None = None,
) -> Requirements:
    return Requirements(
        family_size=max(2, beds + 1),
        max_floors=floors,
        bedrooms=beds,
        bathrooms=baths,
        parking_spaces=parking,
        accessible_ground_floor=accessible,
        vastu_preference=vastu,
        room_program=extras or [],
    )


def _synthetic_no_parking(base: BylawRuleSet) -> BylawRuleSet:
    return base.model_copy(
        update={
            "rules": [
                r.model_copy(update={"value": 0}) if r.id == "parking_spaces_min" else r
                for r in base.rules
            ]
        }
    )


def _synthetic_tight_bylaw(
    base: BylawRuleSet,
    *,
    height_m: float | None = None,
    cov_pct: float | None = None,
    far_max: float | None = None,
    parking_min: int | None = None,
) -> BylawRuleSet:
    rules = []
    for r in base.rules:
        if r.id == "building_height_max" and height_m is not None:
            rules.append(r.model_copy(update={"value": height_m}))
        elif r.id == "ground_coverage_max" and cov_pct is not None:
            rules.append(r.model_copy(update={"value": cov_pct}))
        elif r.id == "far_max" and far_max is not None:
            rules.append(r.model_copy(update={"value": far_max}))
        elif r.id == "parking_spaces_min" and parking_min is not None:
            rules.append(r.model_copy(update={"value": parking_min}))
        else:
            rules.append(r)
    return base.model_copy(update={"rules": rules})


def _placement_signature(layout) -> tuple:
    coords = []
    for f in layout.building_model.floors:
        for r in sorted(f.rooms, key=lambda rm: rm.id):
            xs = [p.x for p in r.polygon]
            ys = [p.y for p in r.polygon]
            coords.append((r.id, min(xs), min(ys), max(xs), max(ys)))
    return tuple(coords)


# --- Unit tests for scoring & builder helpers ---

def test_compass_sector_respects_north_bearing() -> None:
    assert compass_sector(0, 10, 0, 0, 0.0) == "N"
    assert compass_sector(10, 10, 0, 0, 0.0) == "NE"
    assert compass_sector(10, 0, 0, 0, 90.0) == "N"
    assert compass_sector(0, -10, 0, 0, 180.0) == "N"
    assert compass_sector(-10, 0, 0, 0, 270.0) == "N"


def test_builder_helpers_shared_segment_and_intervals() -> None:
    spec_a = RoomSpec(
        id="a", name="A", room_type=RoomType.LIVING, floor_index=0,
        min_width_mm=2000, max_width_mm=5000, min_area_mm2=6_000_000, target_area_mm2=8_000_000,
    )
    spec_b = spec_a.model_copy(update={"id": "b", "name": "B"})
    ra = PlacedRoom(spec_a, 0, 0, 3000, 3000)
    rb = PlacedRoom(spec_b, 3000, 500, 6000, 3000)
    seg = compute_shared_segment(ra, rb)
    assert seg is not None and seg.orientation == "v" and seg.length == 2500

    assert _subtract_intervals(0, 4000, [(1000, 2000)]) == [(0, 1000), (2000, 4000)]


# --- 20-Plot CP-SAT Solver Test Suite ---

def _build_twenty_cases() -> list[tuple[str, Plot, Requirements, BylawRuleSet, str]]:
    base = load_bylaws_yaml(SYNTHETIC_YAML)
    no_park = _synthetic_no_parking(base)
    template = load_bylaws_yaml(TEMPLATE_YAML)

    return [
        # 16 feasible diverse plots
        ("p01_1bhk_south", _plot(10000, 12000, PlotSide.SOUTH), _req(1, 1, 1, 0), no_park, "feasible"),
        ("p02_1bhk_north", _plot(10000, 12000, PlotSide.NORTH), _req(1, 1, 1, 0), no_park, "feasible"),
        ("p03_1bhk_east", _plot(10000, 12000, PlotSide.EAST), _req(1, 1, 1, 0), no_park, "feasible"),
        ("p04_narrow_south", _plot(8000, 15000, PlotSide.SOUTH), _req(1, 1, 1, 0), no_park, "feasible"),
        ("p05_wide_north", _plot(15000, 10000, PlotSide.NORTH), _req(1, 2, 1, 0), no_park, "feasible"),
        ("p06_2bhk_west_study", _plot(12000, 14000, PlotSide.WEST), _req(1, 2, 2, 0, extras=[RoomRequirement(room_type=RoomType.STUDY)]), no_park, "feasible"),
        ("p07_2bhk_2floor_east", _plot(11000, 13000, PlotSide.EAST), _req(2, 2, 2, 1), base, "feasible"),
        ("p08_3bhk_2floor_south", _plot(13000, 15000, PlotSide.SOUTH), _req(2, 3, 2, 1, extras=[RoomRequirement(room_type=RoomType.PUJA)]), base, "feasible"),
        ("p09_3bhk_vastu_on", _plot(13000, 15000, PlotSide.EAST, north_deg=0.0), _req(2, 3, 2, 1, vastu=VastuPreference.MODERATE, extras=[RoomRequirement(room_type=RoomType.PUJA)]), base, "feasible_vastu"),
        ("p10_3bhk_vastu_off", _plot(13000, 15000, PlotSide.SOUTH), _req(2, 3, 2, 1, vastu=VastuPreference.NONE), base, "feasible_no_vastu"),
        ("p11_corner_2floor", _plot(12000, 14000, PlotSide.NORTH, secondary=[PlotSide.WEST], north_deg=90.0), _req(2, 2, 2, 1), base, "feasible"),
        ("p12_large_4bhk_2floor", _plot(16000, 18000, PlotSide.SOUTH), _req(2, 4, 3, 2, extras=[RoomRequirement(room_type=RoomType.STUDY), RoomRequirement(room_type=RoomType.UTILITY)]), base, "feasible"),
        ("p13_strict_cov_far", _plot(12000, 14000, PlotSide.SOUTH), _req(2, 2, 2, 1), _synthetic_tight_bylaw(base, cov_pct=55, far_max=1.2), "feasible"),
        ("p14_imperial_30x40ft", _plot(9144, 12192, PlotSide.SOUTH), _req(2, 2, 2, 1), base, "feasible"),
        ("p15_accessible_2floor", _plot(12000, 14000, PlotSide.EAST), _req(2, 3, 2, 1, accessible=True), base, "feasible_accessible"),
        ("p16_template_unverified", _plot(11000, 14000, PlotSide.SOUTH), _req(2, 2, 2, 1), template, "feasible_unverified"),
        # 4 deliberately infeasible plots with exact conflict diagnosis
        ("p17_infeasible_setbacks", _plot(6000, 6000, setbacks=_sb(3500, 3500, 3500, 3500)), _req(1, 1, 1, 0), no_park, "infeasible:setbacks"),
        ("p18_infeasible_height", _plot(12000, 14000), _req(2, 2, 2, 1), _synthetic_tight_bylaw(base, height_m=5.0), "infeasible:building_height_max"),
        ("p19_infeasible_cov_far", _plot(9000, 10000), _req(1, 3, 2, 1), _synthetic_tight_bylaw(base, cov_pct=25, far_max=0.4), "infeasible:ground_coverage_max"),
        ("p20_infeasible_narrow_width", _plot(4800, 14000, setbacks=_sb(1500, 1500, 1200, 1200)), _req(1, 1, 1, 0), no_park, "infeasible:min_room_width"),
    ]


@pytest.mark.parametrize(
    "case_id,plot,req,ruleset,expectation",
    _build_twenty_cases(),
    ids=[c[0] for c in _build_twenty_cases()],
)
def test_twenty_plots_solve_or_explain_within_60s(
    case_id: str,
    plot: Plot,
    req: Requirements,
    ruleset: BylawRuleSet,
    expectation: str,
) -> None:
    t0 = time.monotonic()
    resp = generate_layouts(
        project=_proj(case_id),
        plot=plot,
        requirements=req,
        ruleset=ruleset,
        config=SolverConfig(num_layouts=3, grid_mm=200, time_limit_per_layout_s=10.0, max_total_seconds=50.0),
    )
    elapsed_s = time.monotonic() - t0
    assert elapsed_s < 60.0, f"{case_id} took {elapsed_s:.2f}s (>= 60s limit)"

    if expectation.startswith("infeasible:"):
        expected_constraint = expectation.split(":", 1)[1]
        assert resp.status == "infeasible", f"{case_id}: expected infeasible, got {resp.status}"
        assert resp.layouts == []
        assert resp.conflicts
        assert any(c.constraint == expected_constraint for c in resp.conflicts), (
            f"{case_id}: expected conflict '{expected_constraint}', got {resp.conflicts}"
        )
        assert resp.explanation
        return

    assert resp.status in ("solved", "partial"), f"{case_id}: unexpected {resp.status}: {resp.explanation}"
    assert len(resp.layouts) >= 1

    # Verify diversity across returned layouts.
    sigs = [_placement_signature(lay) for lay in resp.layouts]
    assert len(set(sigs)) == len(sigs), f"{case_id}: returned duplicate layouts!"

    for lay in resp.layouts:
        val = validate_building_model(lay.building_model)
        assert val.is_valid, f"{case_id} layout {lay.index} invalid: {val.issues}"
        assert lay.validation_valid is True
        assert lay.rule_report is not None
        assert lay.rule_report.summary.failed == 0, (
            f"{case_id} layout {lay.index} failed bylaws: "
            f"{[r for r in lay.rule_report.results if r.status == RuleStatus.FAIL]}"
        )

        # Verify stair alignment across floors for 2-floor layouts.
        if req.max_floors == 2:
            assert len(lay.building_model.stairs) == 1
            st = lay.building_model.stairs[0]
            assert st.from_floor_index == 0 and st.to_floor_index == 1

        if expectation == "feasible_vastu":
            assert lay.score.vastu is not None
        elif expectation == "feasible_no_vastu":
            assert lay.score.vastu is None
        elif expectation == "feasible_accessible":
            gf_types = {r.room_type for r in lay.building_model.floors[0].rooms}
            assert {RoomType.BEDROOM, RoomType.MASTER_BEDROOM} & gf_types
            assert RoomType.BATHROOM in gf_types
        elif expectation == "feasible_unverified":
            assert lay.rule_report.summary.unverified == lay.rule_report.summary.total
