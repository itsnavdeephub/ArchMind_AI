"""Semantic, geometric, and topological validator for BuildingModel."""

from __future__ import annotations

from collections import defaultdict, deque

from archmind.models.building import BuildingModel, Floor
from archmind.models.common import StrictBaseModel
from archmind.validation.geometry import (
    Polygon,
    check_simple_polygon,
    furniture_footprint,
    polygon_contains_polygon,
    polygons_overlap_positive_area,
    rect_polygon,
    to_polygon,
    wall_footprint,
    wall_length_sq,
)

EXTERIOR_NODE = "__EXTERIOR__"


class ValidationIssue(StrictBaseModel):
    """Single actionable validation failure with code, path, and clear message."""

    code: str
    message: str
    path: str
    element_ids: list[str] = []


class ValidationResult(StrictBaseModel):
    """Aggregate result returned by validate_building_model."""

    is_valid: bool
    issues: list[ValidationIssue]


class BuildingValidationError(ValueError):
    """Raised by assert_valid_building_model when a BuildingModel fails validation."""

    def __init__(self, result: ValidationResult) -> None:
        self.result = result
        lines = [f"Building model validation failed with {len(result.issues)} issue(s):"]
        for issue in result.issues:
            lines.append(f"  - [{issue.code}] ({issue.path}) {issue.message}")
        super().__init__("\n".join(lines))


def get_buildable_polygon(model: BuildingModel) -> tuple[Polygon | None, list[ValidationIssue]]:
    """Resolve the plot's buildable envelope polygon in exact rational mm coordinates."""
    issues: list[ValidationIssue] = []
    plot = model.plot
    plot_rect = rect_polygon(0, 0, plot.width_mm, plot.depth_mm)

    if plot.road_side in plot.secondary_road_sides:
        issues.append(
            ValidationIssue(
                code="INVALID_PLOT",
                path="plot.secondary_road_sides",
                message=(
                    f"Secondary road sides cannot repeat primary road side '{plot.road_side.value}'."
                ),
            )
        )
    if len(set(plot.secondary_road_sides)) != len(plot.secondary_road_sides):
        issues.append(
            ValidationIssue(
                code="INVALID_PLOT",
                path="plot.secondary_road_sides",
                message="Secondary road sides contain duplicate entries.",
            )
        )

    if plot.buildable_polygon is not None:
        custom = to_polygon(plot.buildable_polygon)
        reason = check_simple_polygon(custom)
        if reason is not None:
            issues.append(
                ValidationIssue(
                    code="INVALID_PLOT",
                    path="plot.buildable_polygon",
                    message=f"Explicit buildable polygon is invalid: {reason}.",
                )
            )
            return None, issues
        if not polygon_contains_polygon(plot_rect, custom):
            issues.append(
                ValidationIssue(
                    code="INVALID_PLOT",
                    path="plot.buildable_polygon",
                    message=(
                        f"Explicit buildable polygon extends outside plot bounds "
                        f"[0, 0]..[{plot.width_mm}, {plot.depth_mm}] mm."
                    ),
                )
            )
            return None, issues
        return custom, issues

    sb = plot.setbacks_mm
    min_x = sb.west_mm
    max_x = plot.width_mm - sb.east_mm
    min_y = sb.south_mm
    max_y = plot.depth_mm - sb.north_mm
    if min_x >= max_x or min_y >= max_y:
        issues.append(
            ValidationIssue(
                code="INVALID_PLOT",
                path="plot.setbacks_mm",
                message=(
                    f"Setbacks leave no buildable area on {plot.width_mm}x{plot.depth_mm} mm plot "
                    f"(x: [{min_x}, {max_x}] mm, y: [{min_y}, {max_y}] mm)."
                ),
            )
        )
        return None, issues

    return rect_polygon(min_x, min_y, max_x, max_y), issues


def _check_versions(model: BuildingModel, issues: list[ValidationIssue]) -> None:
    seen_versions: set[int] = set()
    prev_version = 0
    for idx, ver in enumerate(model.versions):
        path = f"versions[{idx}]"
        if idx == 0 and ver.version != 1:
            issues.append(
                ValidationIssue(
                    code="INVALID_VERSION",
                    path=path,
                    message=f"First model version must be 1, got {ver.version}.",
                )
            )
        if ver.version in seen_versions:
            issues.append(
                ValidationIssue(
                    code="INVALID_VERSION",
                    path=path,
                    message=f"Duplicate version number {ver.version}.",
                )
            )
        elif ver.version <= prev_version:
            issues.append(
                ValidationIssue(
                    code="INVALID_VERSION",
                    path=path,
                    message=(
                        f"Version numbers must be strictly ascending: "
                        f"version {ver.version} follows {prev_version}."
                    ),
                )
            )
        if ver.parent_version is not None:
            if ver.parent_version not in seen_versions:
                issues.append(
                    ValidationIssue(
                        code="INVALID_VERSION",
                        path=path,
                        message=(
                            f"Version {ver.version} references unknown or later parent_version "
                            f"{ver.parent_version}."
                        ),
                    )
                )
        seen_versions.add(ver.version)
        prev_version = ver.version


def _check_unique_ids(model: BuildingModel, issues: list[ValidationIssue]) -> None:
    seen: dict[str, str] = {}

    def register(elem_id: str, path: str, label: str) -> None:
        if elem_id in seen:
            issues.append(
                ValidationIssue(
                    code="DUPLICATE_ID",
                    path=path,
                    element_ids=[elem_id],
                    message=f"Duplicate {label} ID '{elem_id}' (already used at {seen[elem_id]}).",
                )
            )
        else:
            seen[elem_id] = path

    for f_idx, floor in enumerate(model.floors):
        register(floor.id, f"floors[{f_idx}]", "floor")
        for r_idx, room in enumerate(floor.rooms):
            register(room.id, f"floors[{f_idx}].rooms[{r_idx}]", "room")
        for w_idx, wall in enumerate(floor.walls):
            register(wall.id, f"floors[{f_idx}].walls[{w_idx}]", "wall")
        for d_idx, door in enumerate(floor.doors):
            register(door.id, f"floors[{f_idx}].doors[{d_idx}]", "door")
        for win_idx, window in enumerate(floor.windows):
            register(window.id, f"floors[{f_idx}].windows[{win_idx}]", "window")
        for fu_idx, furn in enumerate(floor.furniture):
            register(furn.id, f"floors[{f_idx}].furniture[{fu_idx}]", "furniture")
    for s_idx, stair in enumerate(model.stairs):
        register(stair.id, f"stairs[{s_idx}]", "stair")


def _check_floors_meta(model: BuildingModel, issues: list[ValidationIssue]) -> dict[int, Floor]:
    if len(model.floors) > model.requirements.max_floors:
        issues.append(
            ValidationIssue(
                code="MAX_FLOORS_EXCEEDED",
                path="floors",
                message=(
                    f"Model defines {len(model.floors)} floor(s), exceeding "
                    f"requirements.max_floors ({model.requirements.max_floors})."
                ),
            )
        )

    floors_by_index: dict[int, Floor] = {}
    for f_idx, floor in enumerate(model.floors):
        if floor.index in floors_by_index:
            issues.append(
                ValidationIssue(
                    code="DUPLICATE_FLOOR_INDEX",
                    path=f"floors[{f_idx}]",
                    element_ids=[floor.id],
                    message=f"Duplicate floor index {floor.index} on floor '{floor.id}'.",
                )
            )
        else:
            floors_by_index[floor.index] = floor

    expected = list(range(len(floors_by_index)))
    actual = sorted(floors_by_index)
    if actual != expected:
        issues.append(
            ValidationIssue(
                code="INVALID_FLOOR_SEQUENCE",
                path="floors",
                message=(
                    f"Floor indices must be contiguous starting at 0 (expected {expected}, got {actual})."
                ),
            )
        )

    return floors_by_index


def validate_building_model(model: BuildingModel) -> ValidationResult:
    """Validate geometry, buildable bounds, references, openings, stairs, and door reachability."""
    issues: list[ValidationIssue] = []

    buildable, plot_issues = get_buildable_polygon(model)
    issues.extend(plot_issues)

    _check_versions(model, issues)
    _check_unique_ids(model, issues)
    floors_by_index = _check_floors_meta(model, issues)

    room_polygons: dict[str, Polygon] = {}
    room_floor_index: dict[str, int] = {}
    room_meta: dict[str, tuple[str, int, str]] = {}  # id -> (name, floor_index, room_type)

    # Graph for reachability across all floors (doors + stairs).
    adjacency: dict[str, set[str]] = defaultdict(set)

    for f_idx, floor in enumerate(model.floors):
        floor_path = f"floors[{f_idx}]"
        floor_rooms: dict[str, Polygon] = {}
        floor_room_ids: set[str] = set()

        # 1. Rooms: simplicity, buildable-area containment, pairwise non-overlap.
        valid_room_list: list[tuple[int, str, str, Polygon]] = []
        for r_idx, room in enumerate(floor.rooms):
            r_path = f"{floor_path}.rooms[{r_idx}]"
            floor_room_ids.add(room.id)
            room_floor_index[room.id] = floor.index
            room_meta[room.id] = (room.name, floor.index, room.room_type.value)

            poly = to_polygon(room.polygon)
            reason = check_simple_polygon(poly)
            if reason is not None:
                issues.append(
                    ValidationIssue(
                        code="INVALID_POLYGON",
                        path=r_path,
                        element_ids=[room.id],
                        message=f"Room '{room.id}' ({room.name}) on floor {floor.index} {reason}.",
                    )
                )
                continue

            floor_rooms[room.id] = poly
            room_polygons[room.id] = poly
            valid_room_list.append((r_idx, room.id, room.name, poly))

            if buildable is not None and not polygon_contains_polygon(buildable, poly):
                issues.append(
                    ValidationIssue(
                        code="OUTSIDE_BUILDABLE_AREA",
                        path=r_path,
                        element_ids=[room.id],
                        message=(
                            f"Room '{room.id}' ({room.name}) on floor {floor.index} extends "
                            f"outside the buildable area."
                        ),
                    )
                )

        for i in range(len(valid_room_list)):
            _, id_a, name_a, poly_a = valid_room_list[i]
            for j in range(i + 1, len(valid_room_list)):
                r_idx_b, id_b, name_b, poly_b = valid_room_list[j]
                if polygons_overlap_positive_area(poly_a, poly_b):
                    issues.append(
                        ValidationIssue(
                            code="ROOM_OVERLAP",
                            path=f"{floor_path}.rooms[{r_idx_b}]",
                            element_ids=[id_a, id_b],
                            message=(
                                f"Room '{id_a}' ({name_a}) and room '{id_b}' ({name_b}) "
                                f"on floor {floor.index} overlap."
                            ),
                        )
                    )

        # 2. Walls: positive length, valid room_ids, thickened footprint inside buildable area.
        wall_by_id = {}
        wall_openings: dict[str, list[tuple[int, int, str, str]]] = defaultdict(list)

        for w_idx, wall in enumerate(floor.walls):
            w_path = f"{floor_path}.walls[{w_idx}]"
            wall_by_id[wall.id] = wall

            for rid in wall.room_ids:
                if rid not in floor_room_ids:
                    issues.append(
                        ValidationIssue(
                            code="INVALID_REFERENCE",
                            path=w_path,
                            element_ids=[wall.id, rid],
                            message=(
                                f"Wall '{wall.id}' on floor {floor.index} references "
                                f"unknown room '{rid}'."
                            ),
                        )
                    )

            if wall_length_sq(wall.start, wall.end) == 0:
                issues.append(
                    ValidationIssue(
                        code="INVALID_WALL",
                        path=w_path,
                        element_ids=[wall.id],
                        message=f"Wall '{wall.id}' on floor {floor.index} has zero length.",
                    )
                )
                continue

            if buildable is not None:
                footprint = wall_footprint(wall.start, wall.end, wall.thickness_mm)
                if not polygon_contains_polygon(buildable, footprint):
                    issues.append(
                        ValidationIssue(
                            code="OUTSIDE_BUILDABLE_AREA",
                            path=w_path,
                            element_ids=[wall.id],
                            message=(
                                f"Wall '{wall.id}' (thickness {wall.thickness_mm} mm) on floor "
                                f"{floor.index} extends outside the buildable area."
                            ),
                        )
                    )

        # 3. Doors: wall/room references, bounds on wall, reachability edges.
        for d_idx, door in enumerate(floor.doors):
            d_path = f"{floor_path}.doors[{d_idx}]"
            wall = wall_by_id.get(door.wall_id)
            if wall is None:
                issues.append(
                    ValidationIssue(
                        code="INVALID_REFERENCE",
                        path=d_path,
                        element_ids=[door.id, door.wall_id],
                        message=(
                            f"Door '{door.id}' on floor {floor.index} references "
                            f"unknown wall '{door.wall_id}'."
                        ),
                    )
                )
            else:
                len_sq = wall_length_sq(wall.start, wall.end)
                if len_sq > 0:
                    end_offset = door.offset_mm + door.width_mm
                    if end_offset * end_offset > len_sq:
                        issues.append(
                            ValidationIssue(
                                code="OPENING_OUT_OF_WALL",
                                path=d_path,
                                element_ids=[door.id, wall.id],
                                message=(
                                    f"Door '{door.id}' (offset {door.offset_mm} mm + width "
                                    f"{door.width_mm} mm = {end_offset} mm) extends beyond wall "
                                    f"'{wall.id}' on floor {floor.index}."
                                ),
                            )
                        )
                    if door.height_mm > wall.height_mm:
                        issues.append(
                            ValidationIssue(
                                code="OPENING_OUT_OF_WALL",
                                path=d_path,
                                element_ids=[door.id, wall.id],
                                message=(
                                    f"Door '{door.id}' height ({door.height_mm} mm) exceeds "
                                    f"wall '{wall.id}' height ({wall.height_mm} mm) on floor "
                                    f"{floor.index}."
                                ),
                            )
                        )
                    wall_openings[wall.id].append(
                        (door.offset_mm, end_offset, door.id, "door")
                    )

            a_id, b_id = door.from_room_id, door.to_room_id
            if a_id is None and b_id is None:
                issues.append(
                    ValidationIssue(
                        code="INVALID_DOOR",
                        path=d_path,
                        element_ids=[door.id],
                        message=(
                            f"Door '{door.id}' on floor {floor.index} has null on both sides "
                            f"(must connect at least one room)."
                        ),
                    )
                )
                continue
            if a_id == b_id:
                issues.append(
                    ValidationIssue(
                        code="INVALID_DOOR",
                        path=d_path,
                        element_ids=[door.id, str(a_id)],
                        message=(
                            f"Door '{door.id}' on floor {floor.index} connects room "
                            f"'{a_id}' to itself."
                        ),
                    )
                )
                continue

            valid_endpoints = True
            for rid in (a_id, b_id):
                if rid is not None and rid not in floor_room_ids:
                    valid_endpoints = False
                    issues.append(
                        ValidationIssue(
                            code="INVALID_REFERENCE",
                            path=d_path,
                            element_ids=[door.id, rid],
                            message=(
                                f"Door '{door.id}' on floor {floor.index} references "
                                f"unknown room '{rid}'."
                            ),
                        )
                    )
            if not valid_endpoints:
                continue

            if (a_id is None or b_id is None) and floor.index > 0:
                issues.append(
                    ValidationIssue(
                        code="INVALID_DOOR",
                        path=d_path,
                        element_ids=[door.id],
                        message=(
                            f"Door '{door.id}' on floor {floor.index} connects to exterior "
                            f"(null room ID); upper-floor doors must connect two rooms."
                        ),
                    )
                )
                continue

            node_a = EXTERIOR_NODE if a_id is None else a_id
            node_b = EXTERIOR_NODE if b_id is None else b_id
            adjacency[node_a].add(node_b)
            adjacency[node_b].add(node_a)

        # 4. Windows: wall/room references and bounds on wall.
        for win_idx, window in enumerate(floor.windows):
            win_path = f"{floor_path}.windows[{win_idx}]"
            if window.room_id not in floor_room_ids:
                issues.append(
                    ValidationIssue(
                        code="INVALID_REFERENCE",
                        path=win_path,
                        element_ids=[window.id, window.room_id],
                        message=(
                            f"Window '{window.id}' on floor {floor.index} references "
                            f"unknown room '{window.room_id}'."
                        ),
                    )
                )
            wall = wall_by_id.get(window.wall_id)
            if wall is None:
                issues.append(
                    ValidationIssue(
                        code="INVALID_REFERENCE",
                        path=win_path,
                        element_ids=[window.id, window.wall_id],
                        message=(
                            f"Window '{window.id}' on floor {floor.index} references "
                            f"unknown wall '{window.wall_id}'."
                        ),
                    )
                )
                continue

            len_sq = wall_length_sq(wall.start, wall.end)
            if len_sq > 0:
                end_offset = window.offset_mm + window.width_mm
                if end_offset * end_offset > len_sq:
                    issues.append(
                        ValidationIssue(
                            code="OPENING_OUT_OF_WALL",
                            path=win_path,
                            element_ids=[window.id, wall.id],
                            message=(
                                f"Window '{window.id}' (offset {window.offset_mm} mm + width "
                                f"{window.width_mm} mm = {end_offset} mm) extends beyond wall "
                                f"'{wall.id}' on floor {floor.index}."
                            ),
                        )
                    )
                if window.sill_height_mm + window.height_mm > wall.height_mm:
                    issues.append(
                        ValidationIssue(
                            code="OPENING_OUT_OF_WALL",
                            path=win_path,
                            element_ids=[window.id, wall.id],
                            message=(
                                f"Window '{window.id}' (sill {window.sill_height_mm} mm + height "
                                f"{window.height_mm} mm) exceeds wall '{wall.id}' height "
                                f"({wall.height_mm} mm) on floor {floor.index}."
                            ),
                        )
                    )
                wall_openings[wall.id].append(
                    (window.offset_mm, end_offset, window.id, "window")
                )

        # 5. Opening overlaps on each wall.
        for wall_id, intervals in wall_openings.items():
            intervals.sort(key=lambda item: (item[0], item[1]))
            for i in range(len(intervals) - 1):
                s1, e1, id1, kind1 = intervals[i]
                s2, e2, id2, kind2 = intervals[i + 1]
                if s2 < e1:
                    issues.append(
                        ValidationIssue(
                            code="OPENING_OVERLAP",
                            path=floor_path,
                            element_ids=[wall_id, id1, id2],
                            message=(
                                f"Overlapping openings on wall '{wall_id}' (floor {floor.index}): "
                                f"{kind1} '{id1}' [{s1}, {e1}] mm overlaps {kind2} '{id2}' "
                                f"[{s2}, {e2}] mm."
                            ),
                        )
                    )

        # 6. Furniture: valid room_id, inside buildable area, inside assigned room polygon.
        for fu_idx, furn in enumerate(floor.furniture):
            fu_path = f"{floor_path}.furniture[{fu_idx}]"
            fp = furniture_footprint(
                furn.position,
                furn.width_mm,
                furn.depth_mm,
                furn.rotation_deg,
            )
            if buildable is not None and not polygon_contains_polygon(buildable, fp):
                issues.append(
                    ValidationIssue(
                        code="OUTSIDE_BUILDABLE_AREA",
                        path=fu_path,
                        element_ids=[furn.id],
                        message=(
                            f"Furniture '{furn.id}' ({furn.label}) on floor {floor.index} "
                            f"extends outside the buildable area."
                        ),
                    )
                )
            if furn.room_id not in floor_room_ids:
                issues.append(
                    ValidationIssue(
                        code="INVALID_REFERENCE",
                        path=fu_path,
                        element_ids=[furn.id, furn.room_id],
                        message=(
                            f"Furniture '{furn.id}' ({furn.label}) on floor {floor.index} "
                            f"references unknown room '{furn.room_id}'."
                        ),
                    )
                )
            elif furn.room_id in floor_rooms and not polygon_contains_polygon(
                floor_rooms[furn.room_id], fp
            ):
                issues.append(
                    ValidationIssue(
                        code="FURNITURE_OUTSIDE_ROOM",
                        path=fu_path,
                        element_ids=[furn.id, furn.room_id],
                        message=(
                            f"Furniture '{furn.id}' ({furn.label}) on floor {floor.index} "
                            f"extends outside its room '{furn.room_id}'."
                        ),
                    )
                )

    # 7. Stairs: valid floor pair, room references, simple footprint, buildable + room containment.
    for s_idx, stair in enumerate(model.stairs):
        s_path = f"stairs[{s_idx}]"
        if stair.from_floor_index >= stair.to_floor_index:
            issues.append(
                ValidationIssue(
                    code="INVALID_STAIR",
                    path=s_path,
                    element_ids=[stair.id],
                    message=(
                        f"Stair '{stair.id}' must connect upward "
                        f"(from_floor_index {stair.from_floor_index} < "
                        f"to_floor_index {stair.to_floor_index})."
                    ),
                )
            )

        from_floor = floors_by_index.get(stair.from_floor_index)
        to_floor = floors_by_index.get(stair.to_floor_index)
        if from_floor is None:
            issues.append(
                ValidationIssue(
                    code="INVALID_REFERENCE",
                    path=s_path,
                    element_ids=[stair.id],
                    message=(
                        f"Stair '{stair.id}' references missing from_floor_index "
                        f"{stair.from_floor_index}."
                    ),
                )
            )
        if to_floor is None:
            issues.append(
                ValidationIssue(
                    code="INVALID_REFERENCE",
                    path=s_path,
                    element_ids=[stair.id],
                    message=(
                        f"Stair '{stair.id}' references missing to_floor_index "
                        f"{stair.to_floor_index}."
                    ),
                )
            )

        fp = to_polygon(stair.footprint)
        reason = check_simple_polygon(fp)
        valid_fp = reason is None
        if not valid_fp:
            issues.append(
                ValidationIssue(
                    code="INVALID_POLYGON",
                    path=s_path,
                    element_ids=[stair.id],
                    message=f"Stair '{stair.id}' footprint {reason}.",
                )
            )
        elif buildable is not None and not polygon_contains_polygon(buildable, fp):
            issues.append(
                ValidationIssue(
                    code="OUTSIDE_BUILDABLE_AREA",
                    path=s_path,
                    element_ids=[stair.id],
                    message=f"Stair '{stair.id}' footprint extends outside the buildable area.",
                )
            )

        from_ok = room_floor_index.get(stair.from_room_id) == stair.from_floor_index
        to_ok = room_floor_index.get(stair.to_room_id) == stair.to_floor_index
        if from_floor is not None and not from_ok:
            issues.append(
                ValidationIssue(
                    code="INVALID_REFERENCE",
                    path=s_path,
                    element_ids=[stair.id, stair.from_room_id],
                    message=(
                        f"Stair '{stair.id}' from_room_id '{stair.from_room_id}' does not exist "
                        f"on floor {stair.from_floor_index}."
                    ),
                )
            )
        elif valid_fp and stair.from_room_id in room_polygons:
            if not polygon_contains_polygon(room_polygons[stair.from_room_id], fp):
                issues.append(
                    ValidationIssue(
                        code="STAIR_OUTSIDE_ROOM",
                        path=s_path,
                        element_ids=[stair.id, stair.from_room_id],
                        message=(
                            f"Stair '{stair.id}' footprint extends outside from_room "
                            f"'{stair.from_room_id}' on floor {stair.from_floor_index}."
                        ),
                    )
                )

        if to_floor is not None and not to_ok:
            issues.append(
                ValidationIssue(
                    code="INVALID_REFERENCE",
                    path=s_path,
                    element_ids=[stair.id, stair.to_room_id],
                    message=(
                        f"Stair '{stair.id}' to_room_id '{stair.to_room_id}' does not exist "
                        f"on floor {stair.to_floor_index}."
                    ),
                )
            )
        elif valid_fp and stair.to_room_id in room_polygons:
            if not polygon_contains_polygon(room_polygons[stair.to_room_id], fp):
                issues.append(
                    ValidationIssue(
                        code="STAIR_OUTSIDE_ROOM",
                        path=s_path,
                        element_ids=[stair.id, stair.to_room_id],
                        message=(
                            f"Stair '{stair.id}' footprint extends outside to_room "
                            f"'{stair.to_room_id}' on floor {stair.to_floor_index}."
                        ),
                    )
                )

        if from_ok and to_ok:
            adjacency[stair.from_room_id].add(stair.to_room_id)
            adjacency[stair.to_room_id].add(stair.from_room_id)

    # 8. Reachability by door (and stairs between floors) starting from exterior on floor 0.
    if EXTERIOR_NODE not in adjacency:
        issues.append(
            ValidationIssue(
                code="NO_EXTERIOR_ENTRY",
                path="floors[0].doors",
                message=(
                    "No exterior entry door found on ground floor (index 0); "
                    "no room is reachable from outside."
                ),
            )
        )

    visited: set[str] = {EXTERIOR_NODE}
    queue: deque[str] = deque([EXTERIOR_NODE])
    while queue:
        curr = queue.popleft()
        for nxt in adjacency.get(curr, ()):
            if nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)

    for room_id, (name, floor_idx, room_type) in room_meta.items():
        if room_id not in visited:
            issues.append(
                ValidationIssue(
                    code="ROOM_UNREACHABLE",
                    path=f"floors[{floor_idx}].rooms",
                    element_ids=[room_id],
                    message=(
                        f"Room '{room_id}' ({name}, type '{room_type}') on floor {floor_idx} "
                        f"is not reachable by any door from the exterior."
                    ),
                )
            )

    # 9. Privacy access check:
    #    - Non-wet rooms must not depend on walking through a bathroom/toilet.
    #    - Sleeping rooms (bedroom/master_bedroom) must not require walking through ANOTHER bedroom!
    PRIVATE_WET_TYPES = {"bathroom", "toilet"}
    BEDROOM_TYPES = {"bedroom", "master_bedroom"}
    non_bath_visited: set[str] = {EXTERIOR_NODE}
    q_priv: deque[str] = deque([EXTERIOR_NODE])
    while q_priv:
        curr = q_priv.popleft()
        if curr != EXTERIOR_NODE and room_meta.get(curr, ("", 0, ""))[2] in PRIVATE_WET_TYPES:
            continue
        for nxt in adjacency.get(curr, ()):
            if nxt not in non_bath_visited:
                non_bath_visited.add(nxt)
                q_priv.append(nxt)

    for room_id, (name, floor_idx, room_type) in room_meta.items():
        if room_id in visited and room_type not in PRIVATE_WET_TYPES and room_id not in non_bath_visited:
            issues.append(
                ValidationIssue(
                    code="ROOM_PRIVACY_ACCESS",
                    path=f"floors[{floor_idx}].rooms",
                    element_ids=[room_id],
                    message=(
                        f"Room '{room_id}' ({name}, type '{room_type}') on floor {floor_idx} "
                        f"is only accessible through a bathroom/toilet, violating room privacy."
                    ),
                )
            )

    # Independent bedroom access: BFS blocking transit through bathroom/toilet OR bedroom/master_bedroom
    # (allows reaching each bedroom's own entry, forbids routing into a *different* bedroom behind it).
    bed_free_visited: set[str] = {EXTERIOR_NODE}
    q_bed: deque[str] = deque([EXTERIOR_NODE])
    while q_bed:
        curr = q_bed.popleft()
        curr_type = room_meta.get(curr, ("", 0, ""))[2] if curr != EXTERIOR_NODE else ""
        if curr_type in PRIVATE_WET_TYPES or curr_type in BEDROOM_TYPES:
            continue
        for nxt in adjacency.get(curr, ()):
            if nxt not in bed_free_visited:
                bed_free_visited.add(nxt)
                q_bed.append(nxt)

    for room_id, (name, floor_idx, room_type) in room_meta.items():
        if room_id in visited and room_type in BEDROOM_TYPES and room_id not in bed_free_visited:
            issues.append(
                ValidationIssue(
                    code="BEDROOM_PRIVACY_ACCESS",
                    path=f"floors[{floor_idx}].rooms",
                    element_ids=[room_id],
                    message=(
                        f"Bedroom '{room_id}' ({name}) on floor {floor_idx} requires walking through "
                        f"another bedroom/bathroom instead of independent circulation access."
                    ),
                )
            )

    # 10. Shared furniture collision detection (no overlapping furniture footprints on same floor).
    for floor in model.floors:
        for fa_id, fb_id, label_a, label_b in find_furniture_collisions(floor):
            issues.append(
                ValidationIssue(
                    code="FURNITURE_OVERLAP",
                    path=f"floors[{floor.index}].furniture",
                    element_ids=[fa_id, fb_id],
                    message=f"Furniture '{label_a}' ({fa_id}) overlaps '{label_b}' ({fb_id}) on floor {floor.index}.",
                )
            )

    return ValidationResult(is_valid=len(issues) == 0, issues=issues)


def find_furniture_collisions(floor: Floor) -> list[tuple[str, str, str, str]]:
    """Shared exact rational polygon collision detector for furniture items on a floor."""
    hits: list[tuple[str, str, str, str]] = []
    items = floor.furniture or []
    fps = [
        (fu, furniture_footprint(fu.position, fu.width_mm, fu.depth_mm, fu.rotation_deg))
        for fu in items
    ]
    for i in range(len(fps)):
        fa, fpa = fps[i]
        for j in range(i + 1, len(fps)):
            fb, fpb = fps[j]
            if polygons_overlap_positive_area(fpa, fpb):
                hits.append((fa.id, fb.id, fa.label, fb.label))
    return hits


def assert_valid_building_model(model: BuildingModel) -> None:
    """Validate model and raise BuildingValidationError with all issues if invalid."""
    result = validate_building_model(model)
    if not result.is_valid:
        raise BuildingValidationError(result)
