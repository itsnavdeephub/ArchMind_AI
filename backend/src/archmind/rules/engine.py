"""Bylaw rules engine evaluating BuildingModel geometry against YAML rules."""

from __future__ import annotations

from fractions import Fraction

from archmind.models.building import BuildingModel, Floor, Room
from archmind.models.common import PlotSide, RoomType, WallKind
from archmind.rules.loader import AREA_UNITS, LENGTH_UNITS, validate_ruleset
from archmind.rules.schemas import (
    BylawRule,
    BylawRuleSet,
    RuleCheckType,
    RuleEvaluationReport,
    RuleResult,
    RuleStatus,
    RuleSummary,
)
from archmind.validation.geometry import bbox, polygon_area_mm2, to_polygon, wall_footprint, wall_length_sq

OPPOSITE_SIDE: dict[PlotSide, PlotSide] = {
    PlotSide.NORTH: PlotSide.SOUTH,
    PlotSide.SOUTH: PlotSide.NORTH,
    PlotSide.EAST: PlotSide.WEST,
    PlotSide.WEST: PlotSide.EAST,
}

PLACEHOLDER_TOKENS = ("unverified", "unspecified", "tbd", "placeholder", "unknown")


def _is_placeholder(text: str) -> bool:
    low = text.strip().lower()
    return not low or any(tok in low for tok in PLACEHOLDER_TOKENS)


def _to_mm(value: float | int, unit: str) -> float:
    return float(value) * LENGTH_UNITS[unit.strip().lower()]


def _from_mm(value_mm: float, unit: str) -> float:
    return round(value_mm / LENGTH_UNITS[unit.strip().lower()], 2)


def _to_mm2(value: float | int, unit: str) -> float:
    return float(value) * AREA_UNITS[unit.strip().lower()]


def _from_mm2(value_mm2: float, unit: str) -> float:
    return round(value_mm2 / AREA_UNITS[unit.strip().lower()], 2)


def _result(
    rule: BylawRule,
    status: RuleStatus,
    message: str,
    measured_value: float | int | None = None,
    element_ids: list[str] | None = None,
) -> RuleResult:
    return RuleResult(
        rule_id=rule.id,
        category=rule.category,
        check=rule.check,
        status=status,
        value=rule.value,
        unit=rule.unit,
        measured_value=measured_value,
        source_document=rule.source_document,
        clause=rule.clause,
        date_checked=rule.date_checked,
        message=message,
        element_ids=element_ids or [],
    )


def _check_provenance_ready(rule: BylawRule) -> str | None:
    """Return reason why rule must be output as 'unverified', or None if verifiable."""
    if not rule.verified:
        return "Rule is marked verified=false in the bylaw file."
    if rule.value is None:
        return "Rule threshold value is null/missing."
    if rule.date_checked is None:
        return "Rule is missing date_checked."
    if _is_placeholder(rule.source_document):
        return "Rule source_document is an unverified placeholder."
    if _is_placeholder(rule.clause):
        return "Rule clause is unspecified/placeholder."
    return None


def _built_envelope(model: BuildingModel) -> tuple[Fraction, Fraction, Fraction, Fraction] | None:
    """Return (min_x, min_y, max_x, max_y) in mm across rooms, non-boundary walls, and stairs."""
    xs: list[Fraction] = []
    ys: list[Fraction] = []

    for floor in model.floors:
        for room in floor.rooms:
            rx0, ry0, rx1, ry1 = bbox(to_polygon(room.polygon))
            xs.extend([rx0, rx1])
            ys.extend([ry0, ry1])
        for wall in floor.walls:
            if wall.kind == WallKind.BOUNDARY or wall_length_sq(wall.start, wall.end) == 0:
                continue
            wx0, wy0, wx1, wy1 = bbox(wall_footprint(wall.start, wall.end, wall.thickness_mm))
            xs.extend([wx0, wx1])
            ys.extend([wy0, wy1])

    for stair in model.stairs:
        sx0, sy0, sx1, sy1 = bbox(to_polygon(stair.footprint))
        xs.extend([sx0, sx1])
        ys.extend([sy0, sy1])

    if not xs:
        return None
    return (min(xs), min(ys), max(xs), max(ys))


def _actual_setbacks_mm(model: BuildingModel) -> dict[PlotSide, float] | None:
    env = _built_envelope(model)
    if env is None:
        return None
    min_x, min_y, max_x, max_y = env
    return {
        PlotSide.WEST: float(min_x),
        PlotSide.SOUTH: float(min_y),
        PlotSide.EAST: float(Fraction(model.plot.width_mm) - max_x),
        PlotSide.NORTH: float(Fraction(model.plot.depth_mm) - max_y),
    }


def _floor_built_area_mm2(floor: Floor, include_exterior: bool) -> float:
    total = 0.0
    for room in floor.rooms:
        if room.is_exterior and not include_exterior:
            continue
        total += polygon_area_mm2(to_polygon(room.polygon))
    return total


def _matching_rooms(model: BuildingModel, room_types: list[RoomType]) -> list[tuple[Floor, Room]]:
    target = set(room_types)
    matches: list[tuple[Floor, Room]] = []
    for floor in model.floors:
        for room in floor.rooms:
            if room.room_type in target:
                matches.append((floor, room))
    return matches


def _eval_setback(rule: BylawRule, model: BuildingModel, sides: list[PlotSide], label: str) -> RuleResult:
    assert rule.value is not None
    setbacks = _actual_setbacks_mm(model)
    if setbacks is None:
        return _result(rule, RuleStatus.UNVERIFIED, "No building envelope geometry found to measure setbacks.")

    required_mm = _to_mm(rule.value, rule.unit)
    min_actual_mm = min(setbacks[s] for s in sides)
    measured_display = _from_mm(min_actual_mm, rule.unit)
    failing = [s for s in sides if setbacks[s] < required_mm]

    if failing:
        details = ", ".join(f"{s.value}={_from_mm(setbacks[s], rule.unit)} {rule.unit}" for s in failing)
        return _result(
            rule,
            RuleStatus.FAIL,
            f"{label} setback below minimum {rule.value} {rule.unit}: {details}.",
            measured_value=measured_display,
            element_ids=[s.value for s in failing],
        )

    details = ", ".join(f"{s.value}={_from_mm(setbacks[s], rule.unit)} {rule.unit}" for s in sides)
    return _result(
        rule,
        RuleStatus.PASS,
        f"{label} setback meets minimum {rule.value} {rule.unit} ({details}).",
        measured_value=measured_display,
    )


def _eval_ground_coverage(rule: BylawRule, model: BuildingModel) -> RuleResult:
    assert rule.value is not None
    ground_floor = next((f for f in model.floors if f.index == 0), None)
    if ground_floor is None:
        return _result(rule, RuleStatus.UNVERIFIED, "Ground floor (index 0) is missing from model.")

    plot_area_mm2 = model.plot.width_mm * model.plot.depth_mm
    built_mm2 = _floor_built_area_mm2(ground_floor, rule.include_exterior_spaces)
    coverage_pct = round((built_mm2 / plot_area_mm2) * 100.0, 2)
    scope = "including exterior rooms" if rule.include_exterior_spaces else "enclosed rooms only"

    if coverage_pct > float(rule.value):
        return _result(
            rule,
            RuleStatus.FAIL,
            f"Ground coverage {coverage_pct}% exceeds limit {rule.value}% ({scope}).",
            measured_value=coverage_pct,
        )
    return _result(
        rule,
        RuleStatus.PASS,
        f"Ground coverage {coverage_pct}% is within limit {rule.value}% ({scope}).",
        measured_value=coverage_pct,
    )


def _eval_far(rule: BylawRule, model: BuildingModel) -> RuleResult:
    assert rule.value is not None
    plot_area_mm2 = model.plot.width_mm * model.plot.depth_mm
    total_area_mm2 = sum(_floor_built_area_mm2(f, rule.include_exterior_spaces) for f in model.floors)
    far = round(total_area_mm2 / plot_area_mm2, 3)
    scope = "including exterior rooms" if rule.include_exterior_spaces else "enclosed rooms only"

    if far > float(rule.value):
        return _result(
            rule,
            RuleStatus.FAIL,
            f"Floor area ratio {far} exceeds limit {rule.value} ({scope}).",
            measured_value=far,
        )
    return _result(
        rule,
        RuleStatus.PASS,
        f"Floor area ratio {far} is within limit {rule.value} ({scope}).",
        measured_value=far,
    )


def _eval_height(rule: BylawRule, model: BuildingModel) -> RuleResult:
    assert rule.value is not None
    max_height_mm = max(
        floor.elevation_mm + max([floor.floor_to_floor_height_mm, *(w.height_mm for w in floor.walls)])
        for floor in model.floors
    )
    limit_mm = _to_mm(rule.value, rule.unit)
    measured_display = _from_mm(float(max_height_mm), rule.unit)

    if max_height_mm > limit_mm:
        return _result(
            rule,
            RuleStatus.FAIL,
            f"Building height {measured_display} {rule.unit} exceeds limit {rule.value} {rule.unit}.",
            measured_value=measured_display,
        )
    return _result(
        rule,
        RuleStatus.PASS,
        f"Building height {measured_display} {rule.unit} is within limit {rule.value} {rule.unit}.",
        measured_value=measured_display,
    )


def _eval_min_room_area(rule: BylawRule, model: BuildingModel) -> RuleResult:
    assert rule.value is not None
    matches = _matching_rooms(model, rule.room_types)
    if not matches:
        types = ", ".join(rt.value for rt in rule.room_types)
        return _result(
            rule,
            RuleStatus.UNVERIFIED,
            f"No rooms of type [{types}] present to evaluate.",
        )

    required_mm2 = _to_mm2(rule.value, rule.unit)
    measured: list[tuple[str, float]] = [
        (room.id, polygon_area_mm2(to_polygon(room.polygon))) for _, room in matches
    ]
    min_area_mm2 = min(area for _, area in measured)
    measured_display = _from_mm2(min_area_mm2, rule.unit)
    failing = [(rid, area) for rid, area in measured if area < required_mm2]

    if failing:
        detail = ", ".join(f"{rid}={_from_mm2(a, rule.unit)} {rule.unit}" for rid, a in failing)
        return _result(
            rule,
            RuleStatus.FAIL,
            f"Room area below minimum {rule.value} {rule.unit}: {detail}.",
            measured_value=measured_display,
            element_ids=[rid for rid, _ in failing],
        )
    return _result(
        rule,
        RuleStatus.PASS,
        f"All {len(matches)} matching room(s) meet minimum area {rule.value} {rule.unit} (smallest: {measured_display} {rule.unit}).",
        measured_value=measured_display,
    )


def _eval_min_room_width(rule: BylawRule, model: BuildingModel) -> RuleResult:
    assert rule.value is not None
    matches = _matching_rooms(model, rule.room_types)
    if not matches:
        types = ", ".join(rt.value for rt in rule.room_types)
        return _result(
            rule,
            RuleStatus.UNVERIFIED,
            f"No rooms of type [{types}] present to evaluate.",
        )

    required_mm = _to_mm(rule.value, rule.unit)
    measured: list[tuple[str, float]] = []
    for _, room in matches:
        x0, y0, x1, y1 = bbox(to_polygon(room.polygon))
        min_side = float(min(x1 - x0, y1 - y0))
        measured.append((room.id, min_side))

    min_width_mm = min(w for _, w in measured)
    measured_display = _from_mm(min_width_mm, rule.unit)
    failing = [(rid, w) for rid, w in measured if w < required_mm]

    if failing:
        detail = ", ".join(f"{rid}={_from_mm(w, rule.unit)} {rule.unit}" for rid, w in failing)
        return _result(
            rule,
            RuleStatus.FAIL,
            f"Room bounding-box minimum width below {rule.value} {rule.unit}: {detail}.",
            measured_value=measured_display,
            element_ids=[rid for rid, _ in failing],
        )
    return _result(
        rule,
        RuleStatus.PASS,
        f"All {len(matches)} matching room(s) meet minimum bounding-box width {rule.value} {rule.unit} (narrowest: {measured_display} {rule.unit}).",
        measured_value=measured_display,
    )


def _eval_ventilation(rule: BylawRule, model: BuildingModel) -> RuleResult:
    assert rule.value is not None
    matches = [(f, r) for f, r in _matching_rooms(model, rule.room_types) if not r.is_exterior]
    if not matches:
        types = ", ".join(rt.value for rt in rule.room_types)
        return _result(
            rule,
            RuleStatus.UNVERIFIED,
            f"No enclosed rooms of type [{types}] present to evaluate ventilation.",
        )

    ratios: list[tuple[str, float]] = []
    for floor, room in matches:
        room_area_mm2 = polygon_area_mm2(to_polygon(room.polygon))
        win_area_mm2 = sum(
            win.width_mm * win.height_mm for win in floor.windows if win.room_id == room.id
        )
        pct = round((win_area_mm2 / room_area_mm2) * 100.0, 2) if room_area_mm2 > 0 else 0.0
        ratios.append((room.id, pct))

    min_pct = min(pct for _, pct in ratios)
    failing = [(rid, pct) for rid, pct in ratios if pct < float(rule.value)]
    if failing:
        detail = ", ".join(f"{rid}={pct}%" for rid, pct in failing)
        return _result(
            rule,
            RuleStatus.FAIL,
            f"Window opening ratio below minimum {rule.value}%: {detail}.",
            measured_value=min_pct,
            element_ids=[rid for rid, _ in failing],
        )
    return _result(
        rule,
        RuleStatus.PASS,
        f"All {len(matches)} enclosed matching room(s) meet minimum ventilation opening ratio {rule.value}% (lowest: {min_pct}%).",
        measured_value=min_pct,
    )


def _eval_stair(rule: BylawRule, model: BuildingModel) -> RuleResult:
    assert rule.value is not None
    if not model.stairs:
        return _result(
            rule,
            RuleStatus.UNVERIFIED,
            "No stairs present in building model; stair rule not evaluated.",
        )

    limit_mm = _to_mm(rule.value, rule.unit)
    failing: list[str] = []
    measured_values: list[float] = []

    for stair in model.stairs:
        if rule.check == RuleCheckType.STAIR_WIDTH_MIN:
            val = float(stair.width_mm)
            measured_values.append(val)
            if val < limit_mm:
                failing.append(f"{stair.id}={_from_mm(val, rule.unit)} {rule.unit}")
        elif rule.check == RuleCheckType.STAIR_RISER_HEIGHT_MAX:
            val = float(stair.riser_height_mm)
            measured_values.append(val)
            if val > limit_mm:
                failing.append(f"{stair.id}={_from_mm(val, rule.unit)} {rule.unit}")
        elif rule.check == RuleCheckType.STAIR_TREAD_DEPTH_MIN:
            val = float(stair.tread_depth_mm)
            measured_values.append(val)
            if val < limit_mm:
                failing.append(f"{stair.id}={_from_mm(val, rule.unit)} {rule.unit}")

    worst_mm = (
        max(measured_values)
        if rule.check == RuleCheckType.STAIR_RISER_HEIGHT_MAX
        else min(measured_values)
    )
    measured_display = _from_mm(worst_mm, rule.unit)

    if failing:
        fail_ids = [item.split("=", 1)[0] for item in failing]
        return _result(
            rule,
            RuleStatus.FAIL,
            f"Stair rule '{rule.check.value}' failed limit {rule.value} {rule.unit}: {', '.join(failing)}.",
            measured_value=measured_display,
            element_ids=fail_ids,
        )
    return _result(
        rule,
        RuleStatus.PASS,
        f"All {len(model.stairs)} stair(s) meet '{rule.check.value}' limit {rule.value} {rule.unit} (worst: {measured_display} {rule.unit}).",
        measured_value=measured_display,
    )


def _eval_parking(rule: BylawRule, model: BuildingModel) -> RuleResult:
    assert rule.value is not None
    parking_rooms = [
        room.id
        for floor in model.floors
        for room in floor.rooms
        if room.room_type == RoomType.PARKING
    ]
    vehicle_items = [
        furn.id
        for floor in model.floors
        for furn in floor.furniture
        if furn.category.value == "vehicle"
    ]
    provided = max(len(parking_rooms), len(vehicle_items))
    required = float(rule.value)

    if provided < required:
        return _result(
            rule,
            RuleStatus.FAIL,
            f"Provided parking spaces ({provided}) below minimum {rule.value} (counted max of parking rooms={len(parking_rooms)}, vehicle fixtures={len(vehicle_items)}).",
            measured_value=provided,
            element_ids=parking_rooms or vehicle_items,
        )
    return _result(
        rule,
        RuleStatus.PASS,
        f"Provided parking spaces ({provided}) meet minimum {rule.value} (parking rooms={len(parking_rooms)}, vehicle fixtures={len(vehicle_items)}).",
        measured_value=provided,
        element_ids=parking_rooms or vehicle_items,
    )


def evaluate_rule(rule: BylawRule, model: BuildingModel) -> RuleResult:
    """Evaluate a single BylawRule against a canonical BuildingModel."""
    unverified_reason = _check_provenance_ready(rule)
    if unverified_reason is not None:
        return _result(rule, RuleStatus.UNVERIFIED, unverified_reason)

    front = model.plot.road_side
    rear = OPPOSITE_SIDE[front]
    sides = [s for s in (PlotSide.NORTH, PlotSide.SOUTH, PlotSide.EAST, PlotSide.WEST) if s not in (front, rear)]

    dispatch = {
        RuleCheckType.SETBACK_FRONT_MIN: lambda: _eval_setback(rule, model, [front], f"Front ({front.value})"),
        RuleCheckType.SETBACK_REAR_MIN: lambda: _eval_setback(rule, model, [rear], f"Rear ({rear.value})"),
        RuleCheckType.SETBACK_SIDE_MIN: lambda: _eval_setback(rule, model, sides, "Side"),
        RuleCheckType.SETBACK_NORTH_MIN: lambda: _eval_setback(rule, model, [PlotSide.NORTH], "North"),
        RuleCheckType.SETBACK_SOUTH_MIN: lambda: _eval_setback(rule, model, [PlotSide.SOUTH], "South"),
        RuleCheckType.SETBACK_EAST_MIN: lambda: _eval_setback(rule, model, [PlotSide.EAST], "East"),
        RuleCheckType.SETBACK_WEST_MIN: lambda: _eval_setback(rule, model, [PlotSide.WEST], "West"),
        RuleCheckType.GROUND_COVERAGE_MAX: lambda: _eval_ground_coverage(rule, model),
        RuleCheckType.FAR_MAX: lambda: _eval_far(rule, model),
        RuleCheckType.BUILDING_HEIGHT_MAX: lambda: _eval_height(rule, model),
        RuleCheckType.MIN_ROOM_AREA: lambda: _eval_min_room_area(rule, model),
        RuleCheckType.MIN_ROOM_WIDTH: lambda: _eval_min_room_width(rule, model),
        RuleCheckType.VENTILATION_OPENING_RATIO_MIN: lambda: _eval_ventilation(rule, model),
        RuleCheckType.STAIR_WIDTH_MIN: lambda: _eval_stair(rule, model),
        RuleCheckType.STAIR_RISER_HEIGHT_MAX: lambda: _eval_stair(rule, model),
        RuleCheckType.STAIR_TREAD_DEPTH_MIN: lambda: _eval_stair(rule, model),
        RuleCheckType.PARKING_SPACES_MIN: lambda: _eval_parking(rule, model),
    }
    return dispatch[rule.check]()


def evaluate_bylaws(model: BuildingModel, ruleset: BylawRuleSet) -> RuleEvaluationReport:
    """Evaluate every rule in ruleset against model and return a structured report."""
    validate_ruleset(ruleset)
    results = [evaluate_rule(rule, model) for rule in ruleset.rules]
    passed = sum(1 for r in results if r.status == RuleStatus.PASS)
    failed = sum(1 for r in results if r.status == RuleStatus.FAIL)
    unverified = sum(1 for r in results if r.status == RuleStatus.UNVERIFIED)
    return RuleEvaluationReport(
        jurisdiction=ruleset.jurisdiction,
        model_project_id=model.project.id,
        summary=RuleSummary(
            total=len(results),
            passed=passed,
            failed=failed,
            unverified=unverified,
        ),
        results=results,
    )
