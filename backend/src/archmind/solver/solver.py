"""OR-Tools CP-SAT floor layout solver with bylaw enforcement, diversity, and conflict diagnosis."""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

from ortools.sat.python import cp_model

from archmind.models.building import Plot, Project, Requirements
from archmind.models.common import PlotSide, RoomType
from archmind.rules.engine import OPPOSITE_SIDE, evaluate_bylaws
from archmind.rules.loader import AREA_UNITS, LENGTH_UNITS
from archmind.rules.schemas import BylawRule, BylawRuleSet, RuleCheckType, RuleStatus
from archmind.solver.builder import PlacedRoom, build_model_from_solution
from archmind.solver.schemas import (
    ConflictDetail,
    GeneratedLayout,
    RoomSpec,
    SolveResponse,
    SolverConfig,
)
from archmind.solver.scoring import (
    DEFAULT_ADJACENCY_PAIRS,
    VASTU_ZONES,
    compute_score,
    should_enable_vastu,
)
from archmind.validation.validator import validate_building_model

# Conservative baseline minimum sizes (mm / mm^2) used when no verified bylaw rule exists.
BASELINE_ROOM_DEFAULTS: dict[RoomType, tuple[int, int]] = {
    RoomType.LIVING: (2600, 9_000_000),
    RoomType.DINING: (2200, 6_000_000),
    RoomType.KITCHEN: (1800, 4_500_000),
    RoomType.BEDROOM: (2400, 7_500_000),
    RoomType.MASTER_BEDROOM: (2600, 9_000_000),
    RoomType.BATHROOM: (1400, 2_400_000),
    RoomType.TOILET: (1200, 1_600_000),
    RoomType.FOYER: (1400, 2_200_000),
    RoomType.HALLWAY: (1200, 2_000_000),
    RoomType.CORRIDOR: (1200, 2_000_000),
    RoomType.STAIRCASE: (2000, 5_000_000),
    RoomType.UTILITY: (1400, 2_200_000),
    RoomType.BALCONY: (1200, 2_400_000),
    RoomType.PARKING: (2400, 10_000_000),
    RoomType.STUDY: (2000, 5_000_000),
    RoomType.STORAGE: (1200, 1_800_000),
    RoomType.PUJA: (1200, 1_800_000),
    RoomType.COURTYARD: (2000, 4_000_000),
    RoomType.OTHER: (1800, 4_000_000),
}

DAYLIGHT_TYPES = {
    RoomType.LIVING,
    RoomType.DINING,
    RoomType.BEDROOM,
    RoomType.MASTER_BEDROOM,
    RoomType.STUDY,
    RoomType.KITCHEN,
}


@dataclass
class VerifiedConstraints:
    """Extracted verified bylaw limits converted to integer mm / mm^2 / %."""

    setbacks_mm: dict[PlotSide, int]
    ground_coverage_pct: float | None = None
    ground_coverage_include_ext: bool = False
    far_max: float | None = None
    far_include_ext: bool = False
    building_height_max_mm: int | None = None
    min_room_area_mm2: dict[RoomType, int] | None = None
    min_room_width_mm: dict[RoomType, int] | None = None
    ventilation_ratio_pct: dict[RoomType, float] | None = None
    stair_width_min_mm: int = 1000
    stair_riser_max_mm: int = 175
    stair_tread_min_mm: int = 250
    parking_spaces_min: int = 0
    rule_ids: dict[str, str] | None = None


def _is_rule_verified(rule: BylawRule) -> bool:
    if not rule.verified or rule.value is None or rule.date_checked is None:
        return False
    low_src = rule.source_document.lower()
    low_clause = rule.clause.lower()
    for tok in ("unverified", "unspecified", "tbd", "placeholder", "unknown"):
        if tok in low_src or tok in low_clause:
            return False
    return True


def _extract_verified_constraints(plot: Plot, ruleset: BylawRuleSet | None) -> VerifiedConstraints:
    setbacks = {
        PlotSide.NORTH: plot.setbacks_mm.north_mm,
        PlotSide.SOUTH: plot.setbacks_mm.south_mm,
        PlotSide.EAST: plot.setbacks_mm.east_mm,
        PlotSide.WEST: plot.setbacks_mm.west_mm,
    }
    vc = VerifiedConstraints(
        setbacks_mm=setbacks,
        min_room_area_mm2={},
        min_room_width_mm={},
        ventilation_ratio_pct={},
        rule_ids={},
    )
    if ruleset is None:
        return vc

    front = plot.road_side
    rear = OPPOSITE_SIDE[front]
    sides = [s for s in (PlotSide.NORTH, PlotSide.SOUTH, PlotSide.EAST, PlotSide.WEST) if s not in (front, rear)]

    for rule in ruleset.rules:
        if not _is_rule_verified(rule) or rule.value is None:
            continue
        unit = rule.unit.strip().lower()
        check = rule.check
        if check == RuleCheckType.SETBACK_FRONT_MIN:
            val = int(math.ceil(float(rule.value) * LENGTH_UNITS[unit]))
            vc.setbacks_mm[front] = max(vc.setbacks_mm[front], val)
            vc.rule_ids["setback_front"] = rule.id
        elif check == RuleCheckType.SETBACK_REAR_MIN:
            val = int(math.ceil(float(rule.value) * LENGTH_UNITS[unit]))
            vc.setbacks_mm[rear] = max(vc.setbacks_mm[rear], val)
            vc.rule_ids["setback_rear"] = rule.id
        elif check == RuleCheckType.SETBACK_SIDE_MIN:
            val = int(math.ceil(float(rule.value) * LENGTH_UNITS[unit]))
            for s in sides:
                vc.setbacks_mm[s] = max(vc.setbacks_mm[s], val)
            vc.rule_ids["setback_side"] = rule.id
        elif check in (
            RuleCheckType.SETBACK_NORTH_MIN,
            RuleCheckType.SETBACK_SOUTH_MIN,
            RuleCheckType.SETBACK_EAST_MIN,
            RuleCheckType.SETBACK_WEST_MIN,
        ):
            side_map = {
                RuleCheckType.SETBACK_NORTH_MIN: PlotSide.NORTH,
                RuleCheckType.SETBACK_SOUTH_MIN: PlotSide.SOUTH,
                RuleCheckType.SETBACK_EAST_MIN: PlotSide.EAST,
                RuleCheckType.SETBACK_WEST_MIN: PlotSide.WEST,
            }
            s = side_map[check]
            val = int(math.ceil(float(rule.value) * LENGTH_UNITS[unit]))
            vc.setbacks_mm[s] = max(vc.setbacks_mm[s], val)
            vc.rule_ids[f"setback_{s.value}"] = rule.id
        elif check == RuleCheckType.GROUND_COVERAGE_MAX:
            val = float(rule.value)
            if vc.ground_coverage_pct is None or val < vc.ground_coverage_pct:
                vc.ground_coverage_pct = val
                vc.ground_coverage_include_ext = rule.include_exterior_spaces
                vc.rule_ids["ground_coverage"] = rule.id
        elif check == RuleCheckType.FAR_MAX:
            val = float(rule.value)
            if vc.far_max is None or val < vc.far_max:
                vc.far_max = val
                vc.far_include_ext = rule.include_exterior_spaces
                vc.rule_ids["far"] = rule.id
        elif check == RuleCheckType.BUILDING_HEIGHT_MAX:
            val = int(math.floor(float(rule.value) * LENGTH_UNITS[unit]))
            if vc.building_height_max_mm is None or val < vc.building_height_max_mm:
                vc.building_height_max_mm = val
                vc.rule_ids["height"] = rule.id
        elif check == RuleCheckType.MIN_ROOM_AREA:
            val = int(math.ceil(float(rule.value) * AREA_UNITS[unit]))
            for rt in rule.room_types:
                vc.min_room_area_mm2[rt] = max(vc.min_room_area_mm2.get(rt, 0), val)
        elif check == RuleCheckType.MIN_ROOM_WIDTH:
            val = int(math.ceil(float(rule.value) * LENGTH_UNITS[unit]))
            for rt in rule.room_types:
                vc.min_room_width_mm[rt] = max(vc.min_room_width_mm.get(rt, 0), val)
        elif check == RuleCheckType.VENTILATION_OPENING_RATIO_MIN:
            val = float(rule.value)
            for rt in rule.room_types:
                vc.ventilation_ratio_pct[rt] = max(vc.ventilation_ratio_pct.get(rt, 0.0), val)
        elif check == RuleCheckType.STAIR_WIDTH_MIN:
            vc.stair_width_min_mm = max(
                vc.stair_width_min_mm,
                int(math.ceil(float(rule.value) * LENGTH_UNITS[unit])),
            )
        elif check == RuleCheckType.STAIR_RISER_HEIGHT_MAX:
            vc.stair_riser_max_mm = min(
                vc.stair_riser_max_mm,
                max(100, int(math.floor(float(rule.value) * LENGTH_UNITS[unit]))),
            )
        elif check == RuleCheckType.STAIR_TREAD_DEPTH_MIN:
            vc.stair_tread_min_mm = max(
                vc.stair_tread_min_mm,
                int(math.ceil(float(rule.value) * LENGTH_UNITS[unit])),
            )
        elif check == RuleCheckType.PARKING_SPACES_MIN:
            vc.parking_spaces_min = max(vc.parking_spaces_min, int(math.ceil(float(rule.value))))

    return vc


def _effective_buildable_mm(plot: Plot, vc: VerifiedConstraints, config: SolverConfig) -> tuple[int, int, int, int]:
    """Return centerline-safe buildable box (min_x, min_y, max_x, max_y) in mm."""
    ext_half = config.exterior_wall_thickness_mm // 2
    min_x = vc.setbacks_mm[PlotSide.WEST]
    max_x = plot.width_mm - vc.setbacks_mm[PlotSide.EAST]
    min_y = vc.setbacks_mm[PlotSide.SOUTH]
    max_y = plot.depth_mm - vc.setbacks_mm[PlotSide.NORTH]

    if plot.buildable_polygon is not None:
        xs = [p.x for p in plot.buildable_polygon]
        ys = [p.y for p in plot.buildable_polygon]
        min_x = max(min_x, min(xs))
        max_x = min(max_x, max(xs))
        min_y = max(min_y, min(ys))
        max_y = min(max_y, max(ys))

    return (min_x + ext_half, min_y + ext_half, max_x - ext_half, max_y - ext_half)


def _snap_up(val: int, grid_mm: int) -> int:
    return math.ceil(val / grid_mm)


def _snap_down(val: int, grid_mm: int) -> int:
    return math.floor(val / grid_mm)


def _make_room_spec(
    rid: str,
    name: str,
    room_type: RoomType,
    floor_index: int,
    vc: VerifiedConstraints,
    avail_w: int,
    avail_d: int,
    is_entry: bool = False,
    is_stair: bool = False,
    extra_min_area: int = 0,
    extra_min_width: int = 0,
    needs_ext: bool = False,
    adj_prefs: list[RoomType] | None = None,
) -> RoomSpec:
    base_w, base_a = BASELINE_ROOM_DEFAULTS.get(room_type, (1800, 4_000_000))
    bylaw_w = (vc.min_room_width_mm or {}).get(room_type, 0)
    bylaw_a = (vc.min_room_area_mm2 or {}).get(room_type, 0)

    if is_stair:
        base_w = max(base_w, vc.stair_width_min_mm + 400)
        base_a = max(base_a, base_w * 2400)

    min_w = max(base_w, bylaw_w, extra_min_width)
    min_a = max(base_a, bylaw_a, extra_min_area)
    max_w = max(min_w, avail_w)
    target_a = max(min_a, int(min_a * 1.25))
    vent_pct = (vc.ventilation_ratio_pct or {}).get(room_type, 0.0)
    is_ext = room_type in (RoomType.PARKING, RoomType.BALCONY, RoomType.COURTYARD)

    return RoomSpec(
        id=rid,
        name=name,
        room_type=room_type,
        floor_index=floor_index,
        min_width_mm=min_w,
        max_width_mm=min(max_w, max(avail_w, avail_d)),
        min_area_mm2=min_a,
        target_area_mm2=target_a,
        is_exterior=is_ext,
        needs_exterior_wall=needs_ext or is_entry or (vent_pct > 0 and not is_ext),
        is_entry=is_entry,
        is_stair=is_stair,
        is_circulation=room_type in (RoomType.HALLWAY, RoomType.CORRIDOR, RoomType.FOYER),
        ventilation_ratio_pct=0.0 if is_ext else vent_pct,
        adjacent_preferences=adj_prefs or [],
    )


def _build_room_program(
    requirements: Requirements,
    vc: VerifiedConstraints,
    avail_w: int,
    avail_d: int,
) -> dict[int, list[RoomSpec]]:
    """Build floor-assigned RoomSpecs honoring bedrooms, bathrooms, parking, stairs, and room_program."""
    num_floors = requirements.max_floors
    specs_by_floor: dict[int, list[RoomSpec]] = {f: [] for f in range(num_floors)}

    user_reqs: dict[RoomType, list] = {}
    for req in requirements.room_program:
        user_reqs.setdefault(req.room_type, []).append(req)

    def req_overrides(rt: RoomType) -> tuple[int, int, bool, list[RoomType]]:
        items = user_reqs.get(rt, [])
        ma = max((i.min_area_mm2 or 0 for i in items), default=0)
        mw = max((i.min_width_mm or 0 for i in items), default=0)
        ext = any(i.needs_exterior_wall for i in items)
        adj = list(dict.fromkeys(a for i in items for a in i.adjacent_to))
        return ma, mw, ext, adj

    # Ground floor core rooms
    ma, mw, ext, adj = req_overrides(RoomType.LIVING)
    specs_by_floor[0].append(
        _make_room_spec(
            "f0_living", "Living Room", RoomType.LIVING, 0, vc, avail_w, avail_d,
            is_entry=True, extra_min_area=ma, extra_min_width=mw, needs_ext=True or ext, adj_prefs=adj,
        )
    )
    ma, mw, ext, adj = req_overrides(RoomType.KITCHEN)
    specs_by_floor[0].append(
        _make_room_spec(
            "f0_kitchen", "Kitchen", RoomType.KITCHEN, 0, vc, avail_w, avail_d,
            extra_min_area=ma, extra_min_width=mw, needs_ext=ext, adj_prefs=adj,
        )
    )
    if requirements.bedrooms >= 2 or RoomType.DINING in user_reqs:
        ma, mw, ext, adj = req_overrides(RoomType.DINING)
        specs_by_floor[0].append(
            _make_room_spec(
                "f0_dining", "Dining Area", RoomType.DINING, 0, vc, avail_w, avail_d,
                extra_min_area=ma, extra_min_width=mw, needs_ext=ext, adj_prefs=adj,
            )
        )

    # Staircase core aligned across both floors when max_floors == 2
    if num_floors == 2:
        for f in (0, 1):
            specs_by_floor[f].append(
                _make_room_spec(
                    f"f{f}_stair",
                    "Staircase Hall" if f == 0 else "Staircase Landing",
                    RoomType.STAIRCASE,
                    f,
                    vc,
                    avail_w,
                    avail_d,
                    is_entry=(f == 1),
                    is_stair=True,
                )
            )

    # Bedrooms split across floors
    total_beds = requirements.bedrooms
    if num_floors == 1:
        gf_beds, ff_beds = total_beds, 0
    else:
        gf_beds = 1 if (requirements.accessible_ground_floor or total_beds >= 2) and total_beds >= 1 else 0
        ff_beds = total_beds - gf_beds

    bed_counter = 0
    for f, count in ((0, gf_beds), (1, ff_beds)):
        if f not in specs_by_floor:
            continue
        for idx in range(count):
            bed_counter += 1
            is_master = bed_counter == total_beds and total_beds >= 2
            rt = RoomType.MASTER_BEDROOM if is_master else RoomType.BEDROOM
            ma, mw, ext, adj = req_overrides(rt)
            specs_by_floor[f].append(
                _make_room_spec(
                    f"f{f}_bed_{bed_counter}",
                    "Master Bedroom" if is_master else f"Bedroom {bed_counter}",
                    rt,
                    f,
                    vc,
                    avail_w,
                    avail_d,
                    extra_min_area=ma,
                    extra_min_width=mw,
                    needs_ext=True or ext,
                    adj_prefs=adj,
                )
            )

    # Bathrooms split across floors
    total_baths = requirements.bathrooms
    if num_floors == 1:
        gf_baths, ff_baths = total_baths, 0
    else:
        gf_baths = 1
        ff_baths = max(0, total_baths - 1)
    bath_counter = 0
    for f, count in ((0, gf_baths), (1, ff_baths)):
        if f not in specs_by_floor:
            continue
        for _ in range(count):
            bath_counter += 1
            ma, mw, ext, adj = req_overrides(RoomType.BATHROOM)
            specs_by_floor[f].append(
                _make_room_spec(
                    f"f{f}_bath_{bath_counter}",
                    f"Bathroom {bath_counter}",
                    RoomType.BATHROOM,
                    f,
                    vc,
                    avail_w,
                    avail_d,
                    extra_min_area=ma,
                    extra_min_width=mw,
                    needs_ext=ext,
                    adj_prefs=adj,
                )
            )

    # Parking spaces on ground floor (respecting max of user requirements and verified bylaw min)
    total_parking = max(requirements.parking_spaces, vc.parking_spaces_min)
    for idx in range(total_parking):
        ma, mw, ext, adj = req_overrides(RoomType.PARKING)
        specs_by_floor[0].append(
            _make_room_spec(
                f"f0_parking_{idx + 1}",
                f"Parking Bay {idx + 1}",
                RoomType.PARKING,
                0,
                vc,
                avail_w,
                avail_d,
                extra_min_area=ma,
                extra_min_width=mw,
                needs_ext=True,
                adj_prefs=adj,
            )
        )

    # Additional user-requested rooms from room_program (skip core types already placed)
    core_types = {
        RoomType.LIVING,
        RoomType.KITCHEN,
        RoomType.DINING,
        RoomType.BEDROOM,
        RoomType.MASTER_BEDROOM,
        RoomType.BATHROOM,
        RoomType.STAIRCASE,
        RoomType.PARKING,
    }
    extra_idx = 0
    for req in requirements.room_program:
        if req.room_type in core_types:
            continue
        target_f = req.preferred_floor if (req.preferred_floor is not None and req.preferred_floor in specs_by_floor) else 0
        for _ in range(req.count):
            extra_idx += 1
            specs_by_floor[target_f].append(
                _make_room_spec(
                    f"f{target_f}_{req.room_type.value}_{extra_idx}",
                    req.room_type.value.replace("_", " ").title(),
                    req.room_type,
                    target_f,
                    vc,
                    avail_w,
                    avail_d,
                    extra_min_area=req.min_area_mm2 or 0,
                    extra_min_width=req.min_width_mm or 0,
                    needs_ext=req.needs_exterior_wall,
                    adj_prefs=list(req.adjacent_to),
                )
            )

    return specs_by_floor


def _check_static_conflicts(
    plot: Plot,
    requirements: Requirements,
    vc: VerifiedConstraints,
    specs_by_floor: dict[int, list[RoomSpec]],
    config: SolverConfig,
    avail_w: int,
    avail_d: int,
) -> list[ConflictDetail]:
    """Identify exact arithmetic/bylaw conflicts before or after CP-SAT returns INFEASIBLE."""
    conflicts: list[ConflictDetail] = []

    if avail_w <= 0 or avail_d <= 0:
        conflicts.append(
            ConflictDetail(
                constraint="setbacks",
                message=(
                    f"Setbacks and exterior wall thickness leave no buildable interior "
                    f"(width={avail_w} mm, depth={avail_d} mm on {plot.width_mm}x{plot.depth_mm} mm plot)."
                ),
            )
        )
        return conflicts

    if vc.building_height_max_mm is not None:
        needed_h = config.ground_elevation_mm + requirements.max_floors * config.floor_to_floor_height_mm
        if needed_h > vc.building_height_max_mm:
            conflicts.append(
                ConflictDetail(
                    constraint="building_height_max",
                    message=(
                        f"Requested {requirements.max_floors} floor(s) require {needed_h} mm height "
                        f"(including {config.ground_elevation_mm} mm ground elevation), exceeding "
                        f"bylaw limit {vc.building_height_max_mm} mm."
                    ),
                )
            )

    plot_area = plot.width_mm * plot.depth_mm
    buildable_area = avail_w * avail_d
    max_cov_area = (
        int(plot_area * vc.ground_coverage_pct / 100.0)
        if vc.ground_coverage_pct is not None
        else None
    )
    max_far_area = int(plot_area * vc.far_max) if vc.far_max is not None else None

    for f_idx, specs in sorted(specs_by_floor.items()):
        sum_all = sum(s.min_area_mm2 for s in specs)
        sum_cov = sum(
            s.min_area_mm2 for s in specs if (vc.ground_coverage_include_ext or not s.is_exterior)
        )
        if sum_all > buildable_area:
            conflicts.append(
                ConflictDetail(
                    constraint="buildable_area",
                    message=(
                        f"Floor {f_idx} minimum room areas sum to {sum_all / 1e6:.2f} m2, exceeding "
                        f"buildable envelope area {buildable_area / 1e6:.2f} m2."
                    ),
                )
            )
        if f_idx == 0 and max_cov_area is not None and sum_cov > max_cov_area:
            conflicts.append(
                ConflictDetail(
                    constraint="ground_coverage_max",
                    message=(
                        f"Floor 0 minimum room area ({sum_cov / 1e6:.2f} m2) exceeds "
                        f"ground_coverage_max {vc.ground_coverage_pct}% ({max_cov_area / 1e6:.2f} m2)."
                    ),
                )
            )
        for s in specs:
            if s.min_width_mm > min(avail_w, avail_d) and s.min_width_mm > max(avail_w, avail_d):
                conflicts.append(
                    ConflictDetail(
                        constraint="min_room_width",
                        message=(
                            f"Room '{s.id}' requires minimum width {s.min_width_mm} mm, exceeding "
                            f"buildable envelope {avail_w}x{avail_d} mm."
                        ),
                    )
                )
            elif s.min_width_mm > avail_w or s.min_width_mm > avail_d:
                conflicts.append(
                    ConflictDetail(
                        constraint="min_room_width",
                        message=(
                            f"Room '{s.id}' requires {s.min_width_mm} mm on both axes, which exceeds "
                            f"available buildable span {avail_w}x{avail_d} mm."
                        ),
                    )
                )

    if max_far_area is not None:
        total_far_need = sum(
            s.min_area_mm2
            for specs in specs_by_floor.values()
            for s in specs
            if (vc.far_include_ext or not s.is_exterior)
        )
        if total_far_need > max_far_area:
            conflicts.append(
                ConflictDetail(
                    constraint="far_max",
                    message=(
                        f"Minimum required floor area ({total_far_need / 1e6:.2f} m2) exceeds "
                        f"FAR limit {vc.far_max} ({max_far_area / 1e6:.2f} m2)."
                    ),
                )
            )

    if vc.parking_spaces_min > requirements.parking_spaces:
        pk_area = sum(
            s.min_area_mm2 for s in specs_by_floor[0] if s.room_type == RoomType.PARKING
        )
        if sum(s.min_area_mm2 for s in specs_by_floor[0]) > buildable_area:
            conflicts.append(
                ConflictDetail(
                    constraint="parking_spaces_min",
                    message=(
                        f"Bylaw requires {vc.parking_spaces_min} parking space(s) "
                        f"({pk_area / 1e6:.2f} m2), leaving insufficient space on floor 0."
                    ),
                )
            )

    return conflicts


def _build_cp_model(
    plot: Plot,
    requirements: Requirements,
    vc: VerifiedConstraints,
    specs_by_floor: dict[int, list[RoomSpec]],
    config: SolverConfig,
    grid_mm: int,
    avail_w: int,
    avail_d: int,
    enable_vastu: bool,
    previous_placements: list[dict[str, tuple[int, int]]],
    diversity_variant: int,
    enforce_ventilation: bool = True,
    enforce_coverage_far: bool = True,
    enforce_stair_align: bool = True,
) -> tuple[cp_model.CpModel, dict[str, tuple[cp_model.IntVar, ...]], dict[tuple[int, str, str], cp_model.BoolVar]]:
    """Construct the OR-Tools CP-SAT model and return variable handles."""
    m = cp_model.CpModel()
    w_g = _snap_down(avail_w, grid_mm)
    d_g = _snap_down(avail_d, grid_mm)
    min_door_g = max(1, _snap_up(config.min_door_wall_mm, grid_mm))
    plot_area_mm2 = plot.width_mm * plot.depth_mm

    room_vars: dict[str, tuple[cp_model.IntVar, cp_model.IntVar, cp_model.IntVar, cp_model.IntVar, cp_model.IntVar, cp_model.IntVar, cp_model.IntVar]] = {}
    parent_vars: dict[tuple[int, str, str], cp_model.BoolVar] = {}
    floor_env: dict[int, tuple[cp_model.IntVar, cp_model.IntVar, cp_model.IntVar, cp_model.IntVar]] = {}
    ext_flags: dict[str, dict[PlotSide, cp_model.BoolVar]] = {}
    obj_terms: list[cp_model.LinearExpr] = []

    pair_weights: dict[frozenset[RoomType], int] = {}
    for a, b, w in DEFAULT_ADJACENCY_PAIRS:
        pair_weights[frozenset((a, b))] = max(pair_weights.get(frozenset((a, b)), 0), w)
    for req in requirements.room_program:
        for other in req.adjacent_to:
            key = frozenset((req.room_type, other))
            pair_weights[key] = max(pair_weights.get(key, 0), 25)

    for f_idx in sorted(specs_by_floor):
        specs = specs_by_floor[f_idx]
        ivs_x = []
        ivs_y = []
        env_x0 = m.NewIntVar(0, w_g, f"f{f_idx}_env_x0")
        env_x1 = m.NewIntVar(0, w_g, f"f{f_idx}_env_x1")
        env_y0 = m.NewIntVar(0, d_g, f"f{f_idx}_env_y0")
        env_y1 = m.NewIntVar(0, d_g, f"f{f_idx}_env_y1")
        floor_env[f_idx] = (env_x0, env_x1, env_y0, env_y1)

        for s in specs:
            min_wg = max(1, _snap_up(s.min_width_mm, grid_mm))
            if min_wg > w_g or min_wg > d_g:
                m.AddBoolOr([])  # Immediately infeasible
                return m, room_vars, parent_vars

            x0 = m.NewIntVar(0, w_g - min_wg, f"{s.id}_x0")
            x1 = m.NewIntVar(min_wg, w_g, f"{s.id}_x1")
            y0 = m.NewIntVar(0, d_g - min_wg, f"{s.id}_y0")
            y1 = m.NewIntVar(min_wg, d_g, f"{s.id}_y1")
            rw = m.NewIntVar(min_wg, w_g, f"{s.id}_w")
            rd = m.NewIntVar(min_wg, d_g, f"{s.id}_d")
            area = m.NewIntVar(1, w_g * d_g, f"{s.id}_area")

            m.Add(x1 - x0 == rw)
            m.Add(y1 - y0 == rd)
            m.AddMultiplicationEquality(area, [rw, rd])

            min_ag = _snap_up(s.min_area_mm2, grid_mm * grid_mm)
            m.Add(area >= min_ag)

            # Bound room sizes so one room doesn't greedily swallow the entire plot.
            max_target_g = max(min_ag, _snap_up(int(s.min_area_mm2 * 3.0), grid_mm * grid_mm))
            m.Add(area <= min(w_g * d_g, max_target_g))

            # Mild aspect-ratio sanity when the plot itself is reasonably proportioned.
            if w_g <= 3 * d_g and d_g <= 3 * w_g:
                m.Add(rw <= 3 * rd)
                m.Add(rd <= 3 * rw)

            # Track tight floor bounding box for exact exterior exposure flags.
            m.Add(env_x0 <= x0)
            m.Add(env_x1 >= x1)
            m.Add(env_y0 <= y0)
            m.Add(env_y1 >= y1)

            ivs_x.append(m.NewIntervalVar(x0, rw, x1, f"{s.id}_ix"))
            ivs_y.append(m.NewIntervalVar(y0, rd, y1, f"{s.id}_iy"))
            room_vars[s.id] = (x0, y0, x1, y1, rw, rd, area)

            # Exterior exposure flags (True ONLY if room sits on the unblocked outer floor edge).
            fw = m.NewBoolVar(f"{s.id}_ext_w")
            fe = m.NewBoolVar(f"{s.id}_ext_e")
            fs = m.NewBoolVar(f"{s.id}_ext_s")
            fn = m.NewBoolVar(f"{s.id}_ext_n")
            m.Add(x0 == env_x0).OnlyEnforceIf(fw)
            m.Add(x1 == env_x1).OnlyEnforceIf(fe)
            m.Add(y0 == env_y0).OnlyEnforceIf(fs)
            m.Add(y1 == env_y1).OnlyEnforceIf(fn)
            ext_flags[s.id] = {
                PlotSide.WEST: fw,
                PlotSide.EAST: fe,
                PlotSide.SOUTH: fs,
                PlotSide.NORTH: fn,
            }

            if s.is_entry and f_idx == 0:
                m.Add(ext_flags[s.id][plot.road_side] == 1)
            elif s.room_type == RoomType.PARKING and f_idx == 0:
                m.Add(ext_flags[s.id][plot.road_side] == 1)
            elif s.needs_exterior_wall:
                m.AddBoolOr([fw, fe, fs, fn])

            # Hard ventilation constraint matching builder.py window sizing!
            if enforce_ventilation and s.ventilation_ratio_pct > 0 and not s.is_exterior:
                is_wet = s.room_type in (RoomType.BATHROOM, RoomType.TOILET)
                win_h_mm = 1100 if is_wet else 1500
                side_lens = []
                for side, flag in ext_flags[s.id].items():
                    span_var = rd if side in (PlotSide.WEST, PlotSide.EAST) else rw
                    eff = m.NewIntVar(0, max(w_g, d_g), f"{s.id}_vlen_{side.value}")
                    m.Add(eff == span_var).OnlyEnforceIf(flag)
                    m.Add(eff == 0).OnlyEnforceIf(flag.Not())
                    side_lens.append(eff)
                # Conservative 80% usable-wall factor + entry door reservation
                door_reserve_g = _snap_up(1200, grid_mm) if (s.is_entry and f_idx == 0) else 0
                pct_int = int(math.ceil(s.ventilation_ratio_pct))
                m.Add(
                    (sum(side_lens) - door_reserve_g) * win_h_mm * 80
                    >= pct_int * area * grid_mm
                )

            # Soft daylight objective
            if s.room_type in DAYLIGHT_TYPES and not s.is_exterior:
                has_sun = m.NewBoolVar(f"{s.id}_daylight")
                m.AddBoolOr([fw, fe, fs, fn]).OnlyEnforceIf(has_sun)
                m.Add(fw + fe + fs + fn == 0).OnlyEnforceIf(has_sun.Not())
                obj_terms.append(has_sun * 15)
                obj_terms.append(ext_flags[s.id][plot.road_side] * 4)

            # Optional Vastu soft objective based on quadrant relative to buildable center
            if enable_vastu and s.room_type in VASTU_ZONES:
                good_sectors, pts = VASTU_ZONES[s.room_type]
                north_deg = plot.north_direction_deg
                # Map plot compass half-spaces (using room center vs floor center W_g/2, D_g/2)
                cx2 = x0 + x1
                cy2 = y0 + y1
                want_n = any("N" in sec for sec in good_sectors)
                want_s = any("S" in sec for sec in good_sectors)
                want_e = any("E" in sec for sec in good_sectors)
                want_w = any("W" in sec for sec in good_sectors)
                if north_deg == 0.0:
                    if want_n and not want_s:
                        bn = m.NewBoolVar(f"{s.id}_vn")
                        m.Add(cy2 >= d_g).OnlyEnforceIf(bn)
                        obj_terms.append(bn * (pts // 2))
                    elif want_s and not want_n:
                        bs = m.NewBoolVar(f"{s.id}_vs")
                        m.Add(cy2 <= d_g).OnlyEnforceIf(bs)
                        obj_terms.append(bs * (pts // 2))
                    if want_e and not want_w:
                        be = m.NewBoolVar(f"{s.id}_ve")
                        m.Add(cx2 >= w_g).OnlyEnforceIf(be)
                        obj_terms.append(be * (pts // 2))
                    elif want_w and not want_e:
                        bw = m.NewBoolVar(f"{s.id}_vw")
                        m.Add(cx2 <= w_g).OnlyEnforceIf(bw)
                        obj_terms.append(bw * (pts // 2))

        m.AddNoOverlap2D(ivs_x, ivs_y)

        # Ground coverage cap on floor 0
        if enforce_coverage_far and f_idx == 0 and vc.ground_coverage_pct is not None:
            max_cov_g = _snap_down(
                int(plot_area_mm2 * vc.ground_coverage_pct / 100.0),
                grid_mm * grid_mm,
            )
            cov_vars = [
                room_vars[s.id][6]
                for s in specs
                if (vc.ground_coverage_include_ext or not s.is_exterior)
            ]
            if cov_vars:
                m.Add(sum(cov_vars) <= max_cov_g)

        # Shared-edge booleans & spanning-tree door-access hard constraints
        n = len(specs)
        share: dict[tuple[str, str], cp_model.BoolVar] = {}
        for i in range(n):
            for j in range(i + 1, n):
                sa, sb = specs[i], specs[j]
                xa0, ya0, xa1, ya1 = room_vars[sa.id][:4]
                xb0, yb0, xb1, yb1 = room_vars[sb.id][:4]

                te = m.NewBoolVar(f"f{f_idx}_te_{i}_{j}")
                tw = m.NewBoolVar(f"f{f_idx}_tw_{i}_{j}")
                tn = m.NewBoolVar(f"f{f_idx}_tn_{i}_{j}")
                ts = m.NewBoolVar(f"f{f_idx}_ts_{i}_{j}")

                m.Add(xa1 == xb0).OnlyEnforceIf(te)
                m.Add(ya1 - yb0 >= min_door_g).OnlyEnforceIf(te)
                m.Add(yb1 - ya0 >= min_door_g).OnlyEnforceIf(te)

                m.Add(xb1 == xa0).OnlyEnforceIf(tw)
                m.Add(ya1 - yb0 >= min_door_g).OnlyEnforceIf(tw)
                m.Add(yb1 - ya0 >= min_door_g).OnlyEnforceIf(tw)

                m.Add(ya1 == yb0).OnlyEnforceIf(tn)
                m.Add(xa1 - xb0 >= min_door_g).OnlyEnforceIf(tn)
                m.Add(xb1 - xa0 >= min_door_g).OnlyEnforceIf(tn)

                m.Add(yb1 == ya0).OnlyEnforceIf(ts)
                m.Add(xa1 - xb0 >= min_door_g).OnlyEnforceIf(ts)
                m.Add(xb1 - xa0 >= min_door_g).OnlyEnforceIf(ts)

                adj_b = m.NewBoolVar(f"f{f_idx}_adj_{i}_{j}")
                m.AddBoolOr([te, tw, tn, ts]).OnlyEnforceIf(adj_b)
                m.Add(te + tw + tn + ts == 0).OnlyEnforceIf(adj_b.Not())
                share[(sa.id, sb.id)] = adj_b
                share[(sb.id, sa.id)] = adj_b

                # Soft adjacency objective
                w_pair = pair_weights.get(frozenset((sa.room_type, sb.room_type)), 0)
                if w_pair > 0:
                    obj_terms.append(adj_b * w_pair)
                if {sa.room_type, sb.room_type} == {RoomType.BATHROOM, RoomType.KITCHEN}:
                    obj_terms.append(adj_b * -20)

        entry = next((s for s in specs if s.is_entry), specs[0])
        levels: dict[str, cp_model.IntVar] = {}
        for s in specs:
            if s.id == entry.id:
                lv = m.NewIntVar(0, 0, f"{s.id}_lvl")
            else:
                lv = m.NewIntVar(1, max(1, n - 1), f"{s.id}_lvl")
            levels[s.id] = lv

        for child in specs:
            if child.id == entry.id:
                continue
            incoming = []
            for par in specs:
                if par.id == child.id:
                    continue
                # Bathrooms and toilets are terminal private rooms — never route access through them!
                if par.room_type in (RoomType.BATHROOM, RoomType.TOILET):
                    continue
                # Bedrooms must have independent access — never route through one bedroom to reach another!
                if par.room_type in (RoomType.BEDROOM, RoomType.MASTER_BEDROOM) and child.room_type in (
                    RoomType.BEDROOM,
                    RoomType.MASTER_BEDROOM,
                ):
                    continue
                if {par.room_type, child.room_type} == {RoomType.BATHROOM, RoomType.KITCHEN}:
                    continue
                pv = m.NewBoolVar(f"f{f_idx}_par_{par.id}_{child.id}")
                m.AddImplication(pv, share[(par.id, child.id)])
                m.Add(levels[child.id] >= levels[par.id] + 1).OnlyEnforceIf(pv)
                incoming.append(pv)
                parent_vars[(f_idx, par.id, child.id)] = pv
            m.Add(sum(incoming) == 1)

        # Mild compactness objective so layouts form clean tight rectangular plans
        obj_terms.append((env_x1 - env_x0) * -1)
        obj_terms.append((env_y1 - env_y0) * -1)

    # Hard FAR cap across all floors
    if enforce_coverage_far and vc.far_max is not None:
        max_far_g = _snap_down(int(plot_area_mm2 * vc.far_max), grid_mm * grid_mm)
        far_vars = [
            room_vars[s.id][6]
            for specs in specs_by_floor.values()
            for s in specs
            if (vc.far_include_ext or not s.is_exterior)
        ]
        if far_vars:
            m.Add(sum(far_vars) <= max_far_g)

    # Hard vertical stair alignment between floor 0 and floor 1
    if enforce_stair_align and 0 in specs_by_floor and 1 in specs_by_floor:
        s0 = next((s for s in specs_by_floor[0] if s.is_stair), None)
        s1 = next((s for s in specs_by_floor[1] if s.is_stair), None)
        if s0 is not None and s1 is not None:
            for k in range(4):
                m.Add(room_vars[s0.id][k] == room_vars[s1.id][k])

    # Diversity cuts against every previously found layout
    shift_g = max(2, min(w_g, d_g) // 8)
    for prev_idx, prev in enumerate(previous_placements):
        moved_bools = []
        for rid, (px0, py0) in prev.items():
            if rid not in room_vars:
                continue
            cx0, cy0 = room_vars[rid][0], room_vars[rid][1]
            diff_x = m.NewIntVar(0, w_g, f"dx_{prev_idx}_{rid}")
            diff_y = m.NewIntVar(0, d_g, f"dy_{prev_idx}_{rid}")
            m.AddAbsEquality(diff_x, cx0 - px0)
            m.AddAbsEquality(diff_y, cy0 - py0)
            moved = m.NewBoolVar(f"moved_{prev_idx}_{rid}")
            m.Add(diff_x + diff_y >= shift_g).OnlyEnforceIf(moved)
            m.Add(diff_x + diff_y < shift_g).OnlyEnforceIf(moved.Not())
            moved_bools.append(moved)
        if moved_bools:
            min_moved = min(len(moved_bools), max(2, len(moved_bools) // 3))
            m.Add(sum(moved_bools) >= min_moved)

    # Encourage structural variety across layout 1, 2, 3 via gentle quadrant bias on primary room
    entry_spec = next((s for s in specs_by_floor[0] if s.is_entry), specs_by_floor[0][0])
    ex0, ey0, ex1, ey1 = room_vars[entry_spec.id][:4]
    if diversity_variant == 1:
        obj_terms.append(ex0 * -1)
    elif diversity_variant == 2:
        obj_terms.append(ex1)
    elif diversity_variant == 3:
        obj_terms.append(ey0 * -1)

    m.Maximize(sum(obj_terms))
    return m, room_vars, parent_vars


def _diagnose_cp_sat_infeasibility(
    plot: Plot,
    requirements: Requirements,
    vc: VerifiedConstraints,
    specs_by_floor: dict[int, list[RoomSpec]],
    config: SolverConfig,
    grid_mm: int,
    avail_w: int,
    avail_d: int,
    enable_vastu: bool,
) -> list[ConflictDetail]:
    """Probe single-group relaxations to pinpoint which constraint(s) make CP-SAT infeasible."""
    findings: list[ConflictDetail] = []
    probes = [
        ("ventilation", dict(enforce_ventilation=False, enforce_coverage_far=True, enforce_stair_align=True),
         "Required ventilation opening ratio cannot be satisfied alongside room packing on this plot."),
        ("ground_coverage_far", dict(enforce_ventilation=True, enforce_coverage_far=False, enforce_stair_align=True),
         "Ground coverage or FAR limit conflicts with minimum required room areas."),
        ("stair_alignment", dict(enforce_ventilation=True, enforce_coverage_far=True, enforce_stair_align=False),
         "Vertical stair alignment across floor 0 and floor 1 leaves no valid packing."),
    ]
    for name, flags, msg in probes:
        pm, _, _ = _build_cp_model(
            plot, requirements, vc, specs_by_floor, config, grid_mm, avail_w, avail_d,
            enable_vastu, [], 0, **flags,
        )
        ps = cp_model.CpSolver()
        ps.parameters.max_time_in_seconds = 3.0
        ps.parameters.random_seed = config.random_seed
        if ps.Solve(pm) in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            findings.append(ConflictDetail(constraint=name, message=msg))

    if not findings:
        findings.append(
            ConflictDetail(
                constraint="packing_or_door_access",
                message=(
                    f"Could not pack {sum(len(v) for v in specs_by_floor.values())} required rooms "
                    f"with non-overlap, door access, and bylaw limits inside {avail_w}x{avail_d} mm "
                    f"buildable interior (reduce room count/minimum sizes or enlarge plot)."
                ),
            )
        )
    return findings


def generate_layouts(
    project: Project,
    plot: Plot,
    requirements: Requirements,
    ruleset: BylawRuleSet | None = None,
    config: SolverConfig | None = None,
) -> SolveResponse:
    """Generate up to config.num_layouts distinct, bylaw-checked BuildingModel layouts."""
    t_start = time.monotonic()
    cfg = config or SolverConfig()
    vc = _extract_verified_constraints(plot, ruleset)
    bx0, by0, bx1, by1 = _effective_buildable_mm(plot, vc, cfg)
    avail_w = bx1 - bx0
    avail_d = by1 - by0
    enable_vastu = should_enable_vastu(requirements, cfg.enable_vastu)

    # Adapt grid step slightly on very large plots to keep CP-SAT variables fast.
    grid_mm = cfg.grid_mm
    if max(avail_w, avail_d) > 25_000 and grid_mm < 250:
        grid_mm = 250

    # Snap origin inward so all grid points lie strictly inside [bx0, bx1] x [by0, by1].
    origin_x = math.ceil(bx0 / grid_mm) * grid_mm
    origin_y = math.ceil(by0 / grid_mm) * grid_mm
    usable_w = max(0, (math.floor(bx1 / grid_mm) * grid_mm) - origin_x)
    usable_d = max(0, (math.floor(by1 / grid_mm) * grid_mm) - origin_y)

    specs_by_floor = _build_room_program(requirements, vc, usable_w, usable_d)
    static_conflicts = _check_static_conflicts(
        plot, requirements, vc, specs_by_floor, cfg, usable_w, usable_d
    )
    if static_conflicts:
        elapsed = int((time.monotonic() - t_start) * 1000)
        summary = "; ".join(c.message for c in static_conflicts)
        return SolveResponse(
            status="infeasible",
            layouts=[],
            conflicts=static_conflicts,
            explanation=f"No valid layout exists: {summary}",
            elapsed_ms=elapsed,
        )

    layouts: list[GeneratedLayout] = []
    previous_placements: list[dict[str, tuple[int, int]]] = []
    diversity_notes: list[ConflictDetail] = []
    rejected_attempts = 0
    rejection_log: list[str] = []
    max_total_attempts = cfg.num_layouts + cfg.num_layouts * cfg.max_validation_retries
    attempt = 0

    while len(layouts) < cfg.num_layouts and attempt < max_total_attempts:
        attempt += 1
        elapsed_s = time.monotonic() - t_start
        remaining_s = cfg.max_total_seconds - elapsed_s
        if remaining_s <= 0.5:
            diversity_notes.append(
                ConflictDetail(
                    constraint="time_limit",
                    message=f"Stopped after {len(layouts)} layout(s) to stay within {cfg.max_total_seconds:.0f}s budget.",
                )
            )
            break

        t_iter = time.monotonic()
        cp, room_vars, parent_vars = _build_cp_model(
            plot=plot,
            requirements=requirements,
            vc=vc,
            specs_by_floor=specs_by_floor,
            config=cfg,
            grid_mm=grid_mm,
            avail_w=usable_w,
            avail_d=usable_d,
            enable_vastu=enable_vastu,
            previous_placements=previous_placements,
            diversity_variant=attempt,
        )

        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = min(cfg.time_limit_per_layout_s, remaining_s)
        solver.parameters.num_search_workers = 4
        solver.parameters.random_seed = cfg.random_seed + attempt

        status = solver.Solve(cp)
        iter_ms = int((time.monotonic() - t_iter) * 1000)

        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            if not layouts and rejected_attempts == 0:
                conflicts = _diagnose_cp_sat_infeasibility(
                    plot, requirements, vc, specs_by_floor, cfg, grid_mm, usable_w, usable_d, enable_vastu
                )
                elapsed = int((time.monotonic() - t_start) * 1000)
                return SolveResponse(
                    status="infeasible",
                    layouts=[],
                    conflicts=conflicts,
                    explanation="No valid layout exists: " + "; ".join(c.message for c in conflicts),
                    elapsed_ms=elapsed,
                    rejected_attempts=rejected_attempts,
                    rejection_log=rejection_log,
                )
            diversity_notes.append(
                ConflictDetail(
                    constraint="validation_retry_exhausted" if not layouts else "diversity",
                    message=(
                        f"No valid layout passed architectural validation after {rejected_attempts} rejected attempt(s)."
                        if not layouts
                        else (
                            f"Found {len(layouts)} distinct valid layout(s); no additional layout met the "
                            f"minimum diversity separation within remaining constraints."
                        )
                    ),
                )
            )
            break

        # Extract integer-mm rectangles and spanning-tree door edges.
        placed_by_floor: dict[int, list[PlacedRoom]] = {}
        anchor_map: dict[str, tuple[int, int]] = {}
        for f_idx, specs in sorted(specs_by_floor.items()):
            placed_list: list[PlacedRoom] = []
            for s in specs:
                vx0, vy0, vx1, vy1 = room_vars[s.id][:4]
                gx0, gy0, gx1, gy1 = (
                    solver.Value(vx0),
                    solver.Value(vy0),
                    solver.Value(vx1),
                    solver.Value(vy1),
                )
                anchor_map[s.id] = (gx0, gy0)
                placed_list.append(
                    PlacedRoom(
                        spec=s,
                        x0=origin_x + gx0 * grid_mm,
                        y0=origin_y + gy0 * grid_mm,
                        x1=origin_x + gx1 * grid_mm,
                        y1=origin_y + gy1 * grid_mm,
                    )
                )
            placed_by_floor[f_idx] = placed_list

        door_edges_by_floor: dict[int, list[tuple[str, str]]] = {}
        for (f_idx, par_id, child_id), pv in parent_vars.items():
            if solver.Value(pv) == 1:
                door_edges_by_floor.setdefault(f_idx, []).append((par_id, child_id))

        model = build_model_from_solution(
            project=project,
            plot=plot,
            requirements=requirements,
            config=cfg,
            placed_by_floor=placed_by_floor,
            door_edges_by_floor=door_edges_by_floor,
            stair_max_riser_mm=vc.stair_riser_max_mm,
            stair_min_tread_mm=vc.stair_tread_min_mm,
            stair_min_width_mm=vc.stair_width_min_mm,
            version_summary=f"OR-Tools CP-SAT generated concept option {len(layouts) + 1}.",
        )
        val_result = validate_building_model(model)
        rule_report = evaluate_bylaws(model, ruleset) if ruleset is not None else None
        bylaw_fails = (
            [r for r in rule_report.results if r.status == RuleStatus.FAIL]
            if rule_report is not None
            else []
        )
        issue_msgs = [f"[{iss.code}] {iss.message}" for iss in val_result.issues] + [
            f"[BYLAW:{r.rule_id}] {r.message}" for r in bylaw_fails
        ]

        # Valid design? == No -> reject candidate, add no-good cut, and loop back to CP-SAT solver.
        if cfg.enforce_validation_loop and (not val_result.is_valid or bylaw_fails):
            rejected_attempts += 1
            rejection_log.append(
                f"Attempt {attempt} rejected ({len(issue_msgs)} issue(s)): " + "; ".join(issue_msgs[:3])
            )
            previous_placements.append(anchor_map)
            continue

        score = compute_score(
            placed_by_floor=placed_by_floor,
            plot=plot,
            requirements=requirements,
            enable_vastu=enable_vastu,
            min_door_wall_mm=cfg.min_door_wall_mm,
            door_edges_by_floor=door_edges_by_floor,
        )
        layouts.append(
            GeneratedLayout(
                index=len(layouts) + 1,
                building_model=model,
                score=score,
                rule_report=rule_report,
                validation_valid=val_result.is_valid and not bylaw_fails,
                validation_issues=issue_msgs,
                solve_time_ms=iter_ms,
            )
        )
        previous_placements.append(anchor_map)

    # Design scoring and ranking: sort valid designs descending by score, then daylight, then lower circulation %.
    layouts.sort(
        key=lambda lay: (
            1 if lay.validation_valid else 0,
            lay.score.total,
            lay.score.daylight,
            -lay.score.circulation_pct,
        ),
        reverse=True,
    )
    for rank_num, lay in enumerate(layouts, start=1):
        lay.rank = rank_num
        lay.index = rank_num

    elapsed = int((time.monotonic() - t_start) * 1000)
    if not layouts:
        conflicts = [
            ConflictDetail(constraint="architectural_validation", message=msg)
            for msg in rejection_log[:5]
        ] or diversity_notes
        return SolveResponse(
            status="infeasible",
            layouts=[],
            conflicts=conflicts,
            explanation=(
                f"No design passed architectural validation after {rejected_attempts} rejected attempt(s)."
            ),
            elapsed_ms=elapsed,
            rejected_attempts=rejected_attempts,
            rejection_log=rejection_log,
        )
    if len(layouts) == cfg.num_layouts:
        retry_note = f" ({rejected_attempts} invalid attempt(s) rejected & re-solved)" if rejected_attempts else ""
        return SolveResponse(
            status="solved",
            layouts=layouts,
            conflicts=[],
            explanation=(
                f"Generated and ranked {len(layouts)} valid layout(s) in {elapsed} ms{retry_note}."
            ),
            elapsed_ms=elapsed,
            rejected_attempts=rejected_attempts,
            rejection_log=rejection_log,
        )
    return SolveResponse(
        status="partial",
        layouts=layouts,
        conflicts=diversity_notes,
        explanation=(
            f"Generated and ranked {len(layouts)} of {cfg.num_layouts} requested valid layout(s): "
            + "; ".join(c.message for c in diversity_notes)
        ),
        elapsed_ms=elapsed,
        rejected_attempts=rejected_attempts,
        rejection_log=rejection_log,
    )
