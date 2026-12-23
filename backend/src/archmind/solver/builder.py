"""Deterministic materializer turning CP-SAT room rectangles into a valid BuildingModel."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone

from archmind.models.building import (
    BuildingModel,
    Door,
    Floor,
    ModelVersion,
    Plot,
    Project,
    Requirements,
    Room,
    Stair,
    Wall,
    Window,
)
from archmind.models.common import (
    DoorType,
    PlotSide,
    Point2D,
    ReviewStatus,
    RoomType,
    StairType,
    SwingDirection,
    WallKind,
    WindowType,
)
from archmind.solver.schemas import RoomSpec, SolverConfig


@dataclass(frozen=True)
class PlacedRoom:
    """Solved integer-mm axis-aligned centerline rectangle for one room."""

    spec: RoomSpec
    x0: int
    y0: int
    x1: int
    y1: int

    @property
    def width(self) -> int:
        return self.x1 - self.x0

    @property
    def depth(self) -> int:
        return self.y1 - self.y0

    @property
    def area(self) -> int:
        return self.width * self.depth


@dataclass(frozen=True)
class SharedSegment:
    """Collinear shared boundary segment between two rooms on the same floor."""

    a_id: str
    b_id: str
    orientation: str  # "h" or "v"
    coord: int  # y for horizontal, x for vertical
    start: int
    end: int

    @property
    def length(self) -> int:
        return self.end - self.start


def _rect_poly(x0: int, y0: int, x1: int, y1: int) -> list[Point2D]:
    return [
        Point2D(x=x0, y=y0),
        Point2D(x=x1, y=y0),
        Point2D(x=x1, y=y1),
        Point2D(x=x0, y=y1),
    ]


def compute_shared_segment(a: PlacedRoom, b: PlacedRoom) -> SharedSegment | None:
    """Return the exact shared horizontal or vertical edge segment between a and b, if any."""
    if a.y1 == b.y0 or b.y1 == a.y0:
        y = a.y1 if a.y1 == b.y0 else b.y1
        s = max(a.x0, b.x0)
        e = min(a.x1, b.x1)
        if e > s:
            return SharedSegment(a.spec.id, b.spec.id, "h", y, s, e)
    if a.x1 == b.x0 or b.x1 == a.x0:
        x = a.x1 if a.x1 == b.x0 else b.x1
        s = max(a.y0, b.y0)
        e = min(a.y1, b.y1)
        if e > s:
            return SharedSegment(a.spec.id, b.spec.id, "v", x, s, e)
    return None


def _subtract_intervals(
    base_start: int,
    base_end: int,
    cuts: list[tuple[int, int]],
) -> list[tuple[int, int]]:
    """Return remaining sub-intervals of [base_start, base_end] after removing cuts."""
    pieces = [(base_start, base_end)]
    for cs, ce in sorted(cuts):
        next_pieces: list[tuple[int, int]] = []
        for ps, pe in pieces:
            if ce <= ps or cs >= pe:
                next_pieces.append((ps, pe))
            else:
                if cs > ps:
                    next_pieces.append((ps, cs))
                if ce < pe:
                    next_pieces.append((ce, pe))
        pieces = next_pieces
    return [(s, e) for s, e in pieces if e > s]


def _exterior_segments(
    room: PlacedRoom,
    others: list[PlacedRoom],
) -> list[tuple[PlotSide, int, int, int]]:
    """Return exposed (side, fixed_coord, start, end) exterior segments for room."""
    segs: list[tuple[PlotSide, int, int, int]] = []

    # South edge (y = y0), North edge (y = y1)
    for side, y, is_south in ((PlotSide.SOUTH, room.y0, True), (PlotSide.NORTH, room.y1, False)):
        cuts = [
            (max(room.x0, o.x0), min(room.x1, o.x1))
            for o in others
            if (o.y1 == y if is_south else o.y0 == y) and min(room.x1, o.x1) > max(room.x0, o.x0)
        ]
        for s, e in _subtract_intervals(room.x0, room.x1, cuts):
            segs.append((side, y, s, e))

    # West edge (x = x0), East edge (x = x1)
    for side, x, is_west in ((PlotSide.WEST, room.x0, True), (PlotSide.EAST, room.x1, False)):
        cuts = [
            (max(room.y0, o.y0), min(room.y1, o.y1))
            for o in others
            if (o.x1 == x if is_west else o.x0 == x) and min(room.y1, o.y1) > max(room.y0, o.y0)
        ]
        for s, e in _subtract_intervals(room.y0, room.y1, cuts):
            segs.append((side, x, s, e))

    return segs


def _door_width_for_rooms(a: RoomType, b: RoomType) -> int:
    if a in (RoomType.BATHROOM, RoomType.TOILET) or b in (RoomType.BATHROOM, RoomType.TOILET):
        return 750
    if a == RoomType.PARKING or b == RoomType.PARKING:
        return 900
    return 850


def build_model_from_solution(
    project: Project,
    plot: Plot,
    requirements: Requirements,
    config: SolverConfig,
    placed_by_floor: dict[int, list[PlacedRoom]],
    door_edges_by_floor: dict[int, list[tuple[str, str]]],
    stair_max_riser_mm: int,
    stair_min_tread_mm: int,
    stair_min_width_mm: int,
    version_summary: str,
) -> BuildingModel:
    """Construct a complete, validator-clean BuildingModel from CP-SAT rectangles."""
    wall_height_mm = config.floor_to_floor_height_mm - config.slab_thickness_mm
    ceiling_height_mm = wall_height_mm
    floors: list[Floor] = []
    stairs: list[Stair] = []
    now = datetime.now(timezone.utc)

    for floor_index in sorted(placed_by_floor):
        placed = placed_by_floor[floor_index]
        by_id = {p.spec.id: p for p in placed}
        rooms: list[Room] = []
        walls: list[Wall] = []
        doors: list[Door] = []
        windows: list[Window] = []
        wall_counter = 0
        door_counter = 0
        win_counter = 0

        for p in placed:
            rooms.append(
                Room(
                    id=p.spec.id,
                    name=p.spec.name,
                    room_type=p.spec.room_type,
                    polygon=_rect_poly(p.x0, p.y0, p.x1, p.y1),
                    is_exterior=p.spec.is_exterior,
                )
            )

        # Build ONE interior wall per shared edge between room pairs.
        shared_walls: dict[tuple[str, str], tuple[Wall, SharedSegment]] = {}
        ids_sorted = sorted(by_id)
        for i, id_a in enumerate(ids_sorted):
            for id_b in ids_sorted[i + 1 :]:
                seg = compute_shared_segment(by_id[id_a], by_id[id_b])
                if seg is None:
                    continue
                wall_counter += 1
                wid = f"f{floor_index}_iw_{wall_counter}"
                if seg.orientation == "h":
                    start, end = Point2D(x=seg.start, y=seg.coord), Point2D(x=seg.end, y=seg.coord)
                else:
                    start, end = Point2D(x=seg.coord, y=seg.start), Point2D(x=seg.coord, y=seg.end)
                wall = Wall(
                    id=wid,
                    kind=WallKind.INTERIOR,
                    start=start,
                    end=end,
                    thickness_mm=config.interior_wall_thickness_mm,
                    height_mm=wall_height_mm,
                    room_ids=[id_a, id_b],
                )
                walls.append(wall)
                shared_walls[(id_a, id_b)] = (wall, seg)
                shared_walls[(id_b, id_a)] = (wall, seg)

        # Build ONE exterior wall per exposed outer segment of each room.
        room_ext_walls: dict[str, list[tuple[Wall, PlotSide, int]]] = {p.spec.id: [] for p in placed}
        for p in placed:
            others = [o for o in placed if o.spec.id != p.spec.id]
            for side, coord, s, e in _exterior_segments(p, others):
                wall_counter += 1
                wid = f"f{floor_index}_ew_{wall_counter}"
                if side in (PlotSide.SOUTH, PlotSide.NORTH):
                    start, end = Point2D(x=s, y=coord), Point2D(x=e, y=coord)
                else:
                    start, end = Point2D(x=coord, y=s), Point2D(x=coord, y=e)
                wall = Wall(
                    id=wid,
                    kind=WallKind.EXTERIOR,
                    start=start,
                    end=end,
                    thickness_mm=config.exterior_wall_thickness_mm,
                    height_mm=wall_height_mm,
                    is_load_bearing=True,
                    room_ids=[p.spec.id],
                )
                walls.append(wall)
                room_ext_walls[p.spec.id].append((wall, side, e - s))

        # Track occupied intervals on exterior walls so windows never collide with doors.
        used_intervals: dict[str, list[tuple[int, int]]] = {}

        # Ground-floor main entry door (prefer road_side wall of entry room, fallback longest wall).
        if floor_index == 0:
            entry = next((p for p in placed if p.spec.is_entry), placed[0])
            ext_candidates = room_ext_walls[entry.spec.id]
            road_candidates = [item for item in ext_candidates if item[1] == plot.road_side and item[2] >= 900]
            chosen_list = road_candidates or [item for item in ext_candidates if item[2] >= 900]
            if chosen_list:
                entry_wall, _, entry_len = max(chosen_list, key=lambda x: x[2])
                door_w = min(1000, entry_len - 100) if entry_len >= 1000 else min(900, entry_len)
                offset = max(0, (entry_len - door_w) // 2)
                door_counter += 1
                doors.append(
                    Door(
                        id=f"f0_d_{door_counter}",
                        wall_id=entry_wall.id,
                        door_type=DoorType.MAIN_ENTRY,
                        offset_mm=offset,
                        width_mm=door_w,
                        height_mm=min(2100, wall_height_mm),
                        swing=SwingDirection.INWARD_RIGHT,
                        from_room_id=None,
                        to_room_id=entry.spec.id,
                    )
                )
                used_intervals.setdefault(entry_wall.id, []).append((offset, offset + door_w))

            # Optional exterior gate door on parking rooms (doesn't hurt reachability).
            for p in placed:
                if p.spec.room_type != RoomType.PARKING or p.spec.id == entry.spec.id:
                    continue
                p_ext = [item for item in room_ext_walls[p.spec.id] if item[2] >= 1200]
                if p_ext:
                    road_p = [item for item in p_ext if item[1] == plot.road_side]
                    pk_wall, _, pk_len = max(road_p or p_ext, key=lambda x: x[2])
                    gate_w = min(2400, pk_len - 200) if pk_len >= 1400 else min(1200, pk_len)
                    offset = max(0, (pk_len - gate_w) // 2)
                    door_counter += 1
                    doors.append(
                        Door(
                            id=f"f0_d_{door_counter}",
                            wall_id=pk_wall.id,
                            door_type=DoorType.SLIDING,
                            offset_mm=offset,
                            width_mm=gate_w,
                            height_mm=min(2400, wall_height_mm),
                            swing=SwingDirection.SLIDING,
                            from_room_id=None,
                            to_room_id=p.spec.id,
                        )
                    )
                    used_intervals.setdefault(pk_wall.id, []).append((offset, offset + gate_w))

        # Interior doors for every spanning-tree edge chosen by CP-SAT.
        placed_door_pairs: set[tuple[str, str]] = set()
        for a_id, b_id in door_edges_by_floor.get(floor_index, []):
            pair_key = tuple(sorted((a_id, b_id)))
            if pair_key in placed_door_pairs or (a_id, b_id) not in shared_walls:
                continue
            wall, seg = shared_walls[(a_id, b_id)]
            ra, rb = by_id[a_id].spec.room_type, by_id[b_id].spec.room_type
            door_w = min(_door_width_for_rooms(ra, rb), max(600, seg.length - 100))
            if door_w > seg.length:
                door_w = seg.length
            offset = (seg.length - door_w) // 2
            door_counter += 1
            d_type = (
                DoorType.BATHROOM
                if (ra in (RoomType.BATHROOM, RoomType.TOILET) or rb in (RoomType.BATHROOM, RoomType.TOILET))
                else DoorType.BALCONY
                if (ra == RoomType.BALCONY or rb == RoomType.BALCONY)
                else DoorType.INTERIOR
            )
            doors.append(
                Door(
                    id=f"f{floor_index}_d_{door_counter}",
                    wall_id=wall.id,
                    door_type=d_type,
                    offset_mm=offset,
                    width_mm=door_w,
                    height_mm=min(2100, wall_height_mm),
                    swing=SwingDirection.SLIDING if d_type == DoorType.BALCONY else SwingDirection.INWARD_LEFT,
                    from_room_id=a_id,
                    to_room_id=b_id,
                )
            )
            placed_door_pairs.add(pair_key)

        # Windows / ventilators sized to meet each room's required ventilation ratio.
        for p in placed:
            if p.spec.is_exterior:
                continue
            ext_walls = room_ext_walls[p.spec.id]
            if not ext_walls:
                continue

            is_wet = p.spec.room_type in (RoomType.BATHROOM, RoomType.TOILET)
            sill_mm = 1600 if is_wet else 750
            win_h = min(wall_height_mm - sill_mm, 1100 if is_wet else 1500)
            if win_h < 400:
                sill_mm = max(0, wall_height_mm - 600)
                win_h = min(wall_height_mm - sill_mm, 600)

            target_area_mm2 = (
                int(math.ceil(p.area * p.spec.ventilation_ratio_pct / 100.0))
                if p.spec.ventilation_ratio_pct > 0
                else (600 * 600 if is_wet else 1200 * 1200)
            )
            area_placed = 0

            # Prefer widest free exterior segments first.
            ordered_ext = sorted(ext_walls, key=lambda x: -x[2])
            for wall, _, wlen in ordered_ext:
                if area_placed >= target_area_mm2 and p.spec.ventilation_ratio_pct > 0:
                    break
                if area_placed > 0 and p.spec.ventilation_ratio_pct == 0:
                    break
                free_spans = _subtract_intervals(0, wlen, used_intervals.get(wall.id, []))
                for fs, fe in sorted(free_spans, key=lambda sp: -(sp[1] - sp[0])):
                    span_len = fe - fs
                    usable = span_len - 100 if span_len >= 500 else span_len
                    if usable < 400:
                        continue
                    needed_mm2 = max(0, target_area_mm2 - area_placed)
                    needed_w = math.ceil(needed_mm2 / win_h) if needed_mm2 > 0 else 1000
                    # Round up to 50 mm nicely while fitting inside usable span.
                    win_w = min(usable, max(400, ((needed_w + 49) // 50) * 50))
                    # If target ratio still needs more height on this room's last free wall, expand up to sill>=600/0.
                    offset = fs + (span_len - win_w) // 2
                    if offset + win_w > wlen:
                        continue
                    win_counter += 1
                    windows.append(
                        Window(
                            id=f"f{floor_index}_win_{win_counter}",
                            wall_id=wall.id,
                            window_type=WindowType.VENTILATOR if is_wet else WindowType.SLIDING,
                            offset_mm=offset,
                            width_mm=win_w,
                            height_mm=win_h,
                            sill_height_mm=sill_mm,
                            room_id=p.spec.id,
                        )
                    )
                    used_intervals.setdefault(wall.id, []).append((offset, offset + win_w))
                    area_placed += win_w * win_h
                    if area_placed >= target_area_mm2:
                        break

        floors.append(
            Floor(
                id=f"floor_{floor_index}",
                index=floor_index,
                name="Ground Floor" if floor_index == 0 else "First Floor",
                elevation_mm=config.ground_elevation_mm + floor_index * config.floor_to_floor_height_mm,
                floor_to_floor_height_mm=config.floor_to_floor_height_mm,
                slab_thickness_mm=config.slab_thickness_mm,
                ceiling_height_mm=ceiling_height_mm,
                rooms=rooms,
                walls=walls,
                doors=doors,
                windows=windows,
                furniture=[],
            )
        )

    # Create vertically aligned Stair linking floor 0 and floor 1 staircase rooms.
    if 0 in placed_by_floor and 1 in placed_by_floor:
        s0 = next((p for p in placed_by_floor[0] if p.spec.is_stair), None)
        s1 = next((p for p in placed_by_floor[1] if p.spec.is_stair), None)
        if s0 is not None and s1 is not None:
            inset = 100
            fp_x0 = s0.x0 + inset if s0.width > 400 else s0.x0
            fp_y0 = s0.y0 + inset if s0.depth > 400 else s0.y0
            fp_x1 = s0.x1 - inset if s0.width > 400 else s0.x1
            fp_y1 = s0.y1 - inset if s0.depth > 400 else s0.y1
            riser_count = max(1, math.ceil(config.floor_to_floor_height_mm / stair_max_riser_mm))
            riser_height_mm = math.ceil(config.floor_to_floor_height_mm / riser_count)
            stairs.append(
                Stair(
                    id="stair_main",
                    name="Main Dog-Leg Staircase",
                    stair_type=StairType.DOG_LEG,
                    footprint=_rect_poly(fp_x0, fp_y0, fp_x1, fp_y1),
                    from_floor_index=0,
                    to_floor_index=1,
                    from_room_id=s0.spec.id,
                    to_room_id=s1.spec.id,
                    width_mm=stair_min_width_mm,
                    riser_count=riser_count,
                    riser_height_mm=riser_height_mm,
                    tread_depth_mm=stair_min_tread_mm,
                    landing_depth_mm=stair_min_width_mm,
                )
            )

    return BuildingModel(
        project=project.model_copy(update={"review_status": ReviewStatus.DRAFT, "updated_at": now}),
        plot=plot,
        requirements=requirements,
        floors=floors,
        stairs=stairs,
        versions=[
            ModelVersion(
                version=1,
                parent_version=None,
                created_at=now,
                author="archmind-ortools-solver",
                summary=version_summary,
                change_commands=["ortools_cp_sat_generate"],
            )
        ],
    )
