"""Shared exact-mm 2D drawing projection consumed by SVG, PDF, and DXF exporters.

Every coordinate, opening cut, dimension, north arrow vector, and scale bar
length is derived solely from the canonical BuildingModel in millimetres (mm).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from archmind.models.building import BuildingModel, Door, Floor, Room, Stair, Wall, Window
from archmind.models.common import PlotSide, SwingDirection, WallKind
from archmind.validation.geometry import (
    bbox,
    furniture_footprint,
    interior_point,
    point_in_polygon,
    polygon_area_mm2,
    to_polygon,
    wall_footprint,
    wall_length_sq,
)
from archmind.validation.validator import get_buildable_polygon

STANDARD_SCALES = (50, 75, 100, 125, 150, 200, 250, 500)


@dataclass(frozen=True)
class Pt:
    x: float
    y: float


@dataclass(frozen=True)
class Segment2D:
    a: Pt
    b: Pt


@dataclass(frozen=True)
class Arc2D:
    cx: float
    cy: float
    radius: float
    start_deg: float  # CCW from +X in model coordinates
    end_deg: float    # CCW from +X in model coordinates (end_deg >= start_deg)


@dataclass(frozen=True)
class WallDraw:
    id: str
    kind: WallKind
    thickness_mm: int
    solid_polygons: list[list[Pt]]


@dataclass(frozen=True)
class DoorDraw:
    id: str
    hinge: Pt
    leaf_end: Pt
    second_leaf_hinge: Pt | None
    second_leaf_end: Pt | None
    arcs: list[Arc2D]
    sliding_bars: list[Segment2D]
    width_mm: int


@dataclass(frozen=True)
class WindowDraw:
    id: str
    frame_poly: list[Pt]
    glazing_lines: list[Segment2D]
    width_mm: int
    height_mm: int


@dataclass(frozen=True)
class StairDraw:
    id: str
    name: str
    footprint: list[Pt]
    tread_lines: list[Segment2D]
    arrow_start: Pt
    arrow_end: Pt
    label_pos: Pt


@dataclass(frozen=True)
class RoomDraw:
    id: str
    name: str
    room_type: str
    polygon: list[Pt]
    is_exterior: bool
    label_pos: Pt
    width_mm: int
    depth_mm: int
    area_m2: float
    is_rectangular: bool


@dataclass(frozen=True)
class FurnitureDraw:
    id: str
    label: str
    polygon: list[Pt]
    center: Pt


@dataclass(frozen=True)
class DimensionLine:
    id: str
    p1: Pt
    p2: Pt
    dim_p1: Pt
    dim_p2: Pt
    value_mm: int
    label: str
    orientation: str  # "h" or "v"


@dataclass(frozen=True)
class FloorProjection:
    floor_index: int
    floor_name: str
    elevation_mm: int
    plot_width_mm: int
    plot_depth_mm: int
    road_side: PlotSide
    secondary_road_sides: list[PlotSide]
    north_direction_deg: float
    setback_is_unverified: bool
    buildable_polygon: list[Pt] | None
    rooms: list[RoomDraw]
    walls: list[WallDraw]
    doors: list[DoorDraw]
    windows: list[WindowDraw]
    stairs: list[StairDraw]
    furniture: list[FurnitureDraw]
    dimensions: list[DimensionLine]
    scale_denom: int
    scale_bar_mm: int


def _subtract_intervals(base_end: float, cuts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    pieces = [(0.0, base_end)]
    for cs, ce in sorted(cuts):
        next_pieces: list[tuple[float, float]] = []
        for ps, pe in pieces:
            if ce <= ps or cs >= pe:
                next_pieces.append((ps, pe))
            else:
                if cs > ps:
                    next_pieces.append((ps, cs))
                if ce < pe:
                    next_pieces.append((ce, pe))
        pieces = next_pieces
    return [(s, e) for s, e in pieces if (e - s) > 1e-6]


def _wall_basis(wall: Wall) -> tuple[float, float, float, float, float]:
    """Return (length, ux, uy, nx, ny) where u is along wall and n is left normal."""
    dx = wall.end.x - wall.start.x
    dy = wall.end.y - wall.start.y
    length = math.hypot(dx, dy)
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    return length, ux, uy, nx, ny


def _pt_along(wall: Wall, ux: float, uy: float, nx: float, ny: float, s: float, t: float) -> Pt:
    return Pt(wall.start.x + ux * s + nx * t, wall.start.y + uy * s + ny * t)


def _strip_poly(wall: Wall, ux: float, uy: float, nx: float, ny: float, s0: float, s1: float, half_t: float) -> list[Pt]:
    return [
        _pt_along(wall, ux, uy, nx, ny, s0, -half_t),
        _pt_along(wall, ux, uy, nx, ny, s1, -half_t),
        _pt_along(wall, ux, uy, nx, ny, s1, half_t),
        _pt_along(wall, ux, uy, nx, ny, s0, half_t),
    ]


def _room_label_point(room: Room) -> Pt:
    fpoly = to_polygon(room.polygon)
    # Try simple vertex average first; fall back to guaranteed interior ear point for concave rooms.
    cx = sum(p[0] for p in fpoly) / len(fpoly)
    cy = sum(p[1] for p in fpoly) / len(fpoly)
    if point_in_polygon((cx, cy), fpoly) == "inside":
        return Pt(float(cx), float(cy))
    ip = interior_point(fpoly)
    return Pt(float(ip[0]), float(ip[1]))


def _is_axis_aligned_rect(room: Room) -> bool:
    if len(room.polygon) != 4:
        return False
    xs = sorted({p.x for p in room.polygon})
    ys = sorted({p.y for p in room.polygon})
    return len(xs) == 2 and len(ys) == 2


def _make_door_draw(door: Door, wall: Wall) -> DoorDraw:
    _, ux, uy, nx, ny = _wall_basis(wall)
    s0 = float(door.offset_mm)
    s1 = float(door.offset_mm + door.width_mm)
    w = float(door.width_mm)
    half_t = wall.thickness_mm / 2.0
    ang_u = math.degrees(math.atan2(uy, ux))

    if door.swing == SwingDirection.SLIDING:
        b1 = Segment2D(
            _pt_along(wall, ux, uy, nx, ny, s0, -half_t * 0.25),
            _pt_along(wall, ux, uy, nx, ny, s0 + w * 0.55, -half_t * 0.25),
        )
        b2 = Segment2D(
            _pt_along(wall, ux, uy, nx, ny, s0 + w * 0.45, half_t * 0.25),
            _pt_along(wall, ux, uy, nx, ny, s1, half_t * 0.25),
        )
        hinge = _pt_along(wall, ux, uy, nx, ny, s0, 0.0)
        return DoorDraw(door.id, hinge, _pt_along(wall, ux, uy, nx, ny, s1, 0.0), None, None, [], [b1, b2], door.width_mm)

    if door.swing == SwingDirection.NONE:
        return DoorDraw(
            door.id,
            _pt_along(wall, ux, uy, nx, ny, s0, 0.0),
            _pt_along(wall, ux, uy, nx, ny, s1, 0.0),
            None,
            None,
            [],
            [],
            door.width_mm,
        )

    # Determine hinge side and normal opening side.
    if door.swing in (SwingDirection.INWARD_LEFT, SwingDirection.OUTWARD_LEFT):
        hinge_s, dir_sign = s0, 1.0
    else:
        hinge_s, dir_sign = s1, -1.0
    norm_sign = 1.0 if door.swing in (SwingDirection.INWARD_LEFT, SwingDirection.INWARD_RIGHT) else -1.0

    if door.door_type.value == "double":
        lw = w / 2.0
        h1 = _pt_along(wall, ux, uy, nx, ny, s0, 0.0)
        e1 = _pt_along(wall, ux, uy, nx, ny, s0, norm_sign * lw)
        h2 = _pt_along(wall, ux, uy, nx, ny, s1, 0.0)
        e2 = _pt_along(wall, ux, uy, nx, ny, s1, norm_sign * lw)
        arc1 = Arc2D(h1.x, h1.y, lw, ang_u, ang_u + 90.0) if norm_sign > 0 else Arc2D(h1.x, h1.y, lw, ang_u - 90.0, ang_u)
        arc2 = Arc2D(h2.x, h2.y, lw, ang_u + 90.0, ang_u + 180.0) if norm_sign > 0 else Arc2D(h2.x, h2.y, lw, ang_u + 180.0, ang_u + 270.0)
        return DoorDraw(door.id, h1, e1, h2, e2, [arc1, arc2], [], door.width_mm)

    hinge = _pt_along(wall, ux, uy, nx, ny, hinge_s, 0.0)
    leaf_end = _pt_along(wall, ux, uy, nx, ny, hinge_s, norm_sign * w)
    # Closed leaf direction angle vs open leaf direction angle.
    a_closed = ang_u if dir_sign > 0 else (ang_u + 180.0)
    a_open = ang_u + 90.0 if norm_sign > 0 else (ang_u - 90.0)
    diff = (a_open - a_closed) % 360.0
    if diff <= 180.0:
        arc = Arc2D(hinge.x, hinge.y, w, a_closed % 360.0, (a_closed % 360.0) + diff)
    else:
        sweep = 360.0 - diff
        arc = Arc2D(hinge.x, hinge.y, w, a_open % 360.0, (a_open % 360.0) + sweep)
    return DoorDraw(door.id, hinge, leaf_end, None, None, [arc], [], door.width_mm)


def _make_window_draw(win: Window, wall: Wall) -> WindowDraw:
    _, ux, uy, nx, ny = _wall_basis(wall)
    s0 = float(win.offset_mm)
    s1 = float(win.offset_mm + win.width_mm)
    half_t = wall.thickness_mm / 2.0
    frame = _strip_poly(wall, ux, uy, nx, ny, s0, s1, half_t)
    g1 = Segment2D(_pt_along(wall, ux, uy, nx, ny, s0, -half_t * 0.25), _pt_along(wall, ux, uy, nx, ny, s1, -half_t * 0.25))
    g2 = Segment2D(_pt_along(wall, ux, uy, nx, ny, s0, half_t * 0.25), _pt_along(wall, ux, uy, nx, ny, s1, half_t * 0.25))
    return WindowDraw(win.id, frame, [g1, g2], win.width_mm, win.height_mm)


def _make_stair_draw(stair: Stair) -> StairDraw:
    fpoly = to_polygon(stair.footprint)
    x0, y0, x1, y1 = (float(v) for v in bbox(fpoly))
    w, d = x1 - x0, y1 - y0
    pts = [Pt(float(p.x), float(p.y)) for p in stair.footprint]
    tread_lines: list[Segment2D] = []
    steps = max(4, min(stair.riser_count, 24))
    if w >= d:
        # Treads run vertically, arrow goes left -> right
        for i in range(1, steps):
            tx = x0 + (w * i) / steps
            tread_lines.append(Segment2D(Pt(tx, y0), Pt(tx, y1)))
        a_start = Pt(x0 + w * 0.15, (y0 + y1) / 2.0)
        a_end = Pt(x0 + w * 0.85, (y0 + y1) / 2.0)
    else:
        for i in range(1, steps):
            ty = y0 + (d * i) / steps
            tread_lines.append(Segment2D(Pt(x0, ty), Pt(x1, ty)))
        a_start = Pt((x0 + x1) / 2.0, y0 + d * 0.15)
        a_end = Pt((x0 + x1) / 2.0, y0 + d * 0.85)
    return StairDraw(stair.id, stair.name, pts, tread_lines, a_start, a_end, Pt((x0 + x1) / 2.0, (y0 + y1) / 2.0))


def choose_scale(plot_width_mm: int, plot_depth_mm: int, usable_paper_w_mm: float = 290.0, usable_paper_h_mm: float = 215.0) -> int:
    """Pick the largest readable standard metric architectural scale (smallest denominator) that fits."""
    # Reserve space around the plot for dimension chains and road label.
    req_w = plot_width_mm + 4000
    req_h = plot_depth_mm + 4000
    for denom in STANDARD_SCALES:
        if req_w / denom <= usable_paper_w_mm and req_h / denom <= usable_paper_h_mm:
            return denom
    return STANDARD_SCALES[-1]


def choose_scale_bar_mm(plot_width_mm: int) -> int:
    """Return a clean round scale-bar total length in mm (~25-45% of plot width)."""
    for candidate in (2000, 3000, 4000, 5000, 10000):
        if candidate >= plot_width_mm * 0.25:
            return candidate
    return 10000


def build_floor_projection(
    model: BuildingModel,
    floor_index: int = 0,
    scale_denom: int | None = None,
) -> FloorProjection:
    """Project one floor of BuildingModel into exact-mm drawing primitives."""
    floor: Floor | None = next((f for f in model.floors if f.index == floor_index), None)
    if floor is None:
        raise ValueError(f"Floor index {floor_index} not found in model '{model.project.id}'.")

    plot = model.plot
    buildable_raw, _ = get_buildable_polygon(model)
    buildable_pts = [Pt(float(p[0]), float(p[1])) for p in buildable_raw] if buildable_raw else None

    rooms_draw: list[RoomDraw] = []
    for r in floor.rooms:
        fpoly = to_polygon(r.polygon)
        rx0, ry0, rx1, ry1 = bbox(fpoly)
        rooms_draw.append(
            RoomDraw(
                id=r.id,
                name=r.name,
                room_type=r.room_type.value,
                polygon=[Pt(float(p.x), float(p.y)) for p in r.polygon],
                is_exterior=r.is_exterior,
                label_pos=_room_label_point(r),
                width_mm=int(rx1 - rx0),
                depth_mm=int(ry1 - ry0),
                area_m2=round(polygon_area_mm2(fpoly) / 1_000_000.0, 2),
                is_rectangular=_is_axis_aligned_rect(r),
            )
        )

    wall_by_id = {w.id: w for w in floor.walls}
    openings_by_wall: dict[str, list[tuple[float, float]]] = {}
    for d in floor.doors:
        openings_by_wall.setdefault(d.wall_id, []).append((float(d.offset_mm), float(d.offset_mm + d.width_mm)))
    for win in floor.windows:
        openings_by_wall.setdefault(win.wall_id, []).append((float(win.offset_mm), float(win.offset_mm + win.width_mm)))

    walls_draw: list[WallDraw] = []
    for w in floor.walls:
        if wall_length_sq(w.start, w.end) == 0:
            continue
        length, ux, uy, nx, ny = _wall_basis(w)
        half_t = w.thickness_mm / 2.0
        solids = [
            _strip_poly(w, ux, uy, nx, ny, s0, s1, half_t)
            for s0, s1 in _subtract_intervals(length, openings_by_wall.get(w.id, []))
        ]
        walls_draw.append(WallDraw(w.id, w.kind, w.thickness_mm, solids))

    doors_draw = [_make_door_draw(d, wall_by_id[d.wall_id]) for d in floor.doors if d.wall_id in wall_by_id]
    windows_draw = [_make_window_draw(win, wall_by_id[win.wall_id]) for win in floor.windows if win.wall_id in wall_by_id]

    stairs_draw = [
        _make_stair_draw(st)
        for st in model.stairs
        if floor_index in (st.from_floor_index, st.to_floor_index)
    ]

    furniture_draw: list[FurnitureDraw] = []
    for fu in floor.furniture:
        fp = furniture_footprint(fu.position, fu.width_mm, fu.depth_mm, fu.rotation_deg)
        furniture_draw.append(
            FurnitureDraw(
                fu.id,
                fu.label,
                [Pt(float(p[0]), float(p[1])) for p in fp],
                Pt(float(fu.position.x), float(fu.position.y)),
            )
        )

    # Exact model-space dimension lines: plot width, plot depth, and actual building setbacks.
    dims: list[DimensionLine] = [
        DimensionLine(
            "dim_plot_width",
            Pt(0, 0),
            Pt(plot.width_mm, 0),
            Pt(0, -1200),
            Pt(plot.width_mm, -1200),
            plot.width_mm,
            f"{plot.width_mm} mm",
            "h",
        ),
        DimensionLine(
            "dim_plot_depth",
            Pt(0, 0),
            Pt(0, plot.depth_mm),
            Pt(-1200, 0),
            Pt(-1200, plot.depth_mm),
            plot.depth_mm,
            f"{plot.depth_mm} mm",
            "v",
        ),
    ]

    # Built envelope setbacks measured directly from wall/room/stair outer faces on this floor.
    env_xs: list[float] = []
    env_ys: list[float] = []
    for r in floor.rooms:
        rx0, ry0, rx1, ry1 = bbox(to_polygon(r.polygon))
        env_xs.extend([float(rx0), float(rx1)])
        env_ys.extend([float(ry0), float(ry1)])
    for w in floor.walls:
        if w.kind == WallKind.BOUNDARY or wall_length_sq(w.start, w.end) == 0:
            continue
        wx0, wy0, wx1, wy1 = bbox(wall_footprint(w.start, w.end, w.thickness_mm))
        env_xs.extend([float(wx0), float(wx1)])
        env_ys.extend([float(wy0), float(wy1)])
    if env_xs:
        bx0, bx1, by0, by1 = min(env_xs), max(env_xs), min(env_ys), max(env_ys)
        mid_x, mid_y = (bx0 + bx1) / 2.0, (by0 + by1) / 2.0
        for did, p1, p2, val, orient in (
            ("dim_setback_south", Pt(mid_x, 0), Pt(mid_x, by0), int(round(by0)), "v"),
            ("dim_setback_north", Pt(mid_x, by1), Pt(mid_x, plot.depth_mm), int(round(plot.depth_mm - by1)), "v"),
            ("dim_setback_west", Pt(0, mid_y), Pt(bx0, mid_y), int(round(bx0)), "h"),
            ("dim_setback_east", Pt(bx1, mid_y), Pt(plot.width_mm, mid_y), int(round(plot.width_mm - bx1)), "h"),
        ):
            if val > 0:
                dims.append(DimensionLine(did, p1, p2, p1, p2, val, f"{val} mm", orient))

    chosen_scale = scale_denom or choose_scale(plot.width_mm, plot.depth_mm)
    return FloorProjection(
        floor_index=floor.index,
        floor_name=floor.name,
        elevation_mm=floor.elevation_mm,
        plot_width_mm=plot.width_mm,
        plot_depth_mm=plot.depth_mm,
        road_side=plot.road_side,
        secondary_road_sides=list(plot.secondary_road_sides),
        north_direction_deg=plot.north_direction_deg,
        setback_is_unverified=plot.setbacks_mm.source_ref.status.value == "UNVERIFIED",
        buildable_polygon=buildable_pts,
        rooms=rooms_draw,
        walls=walls_draw,
        doors=doors_draw,
        windows=windows_draw,
        stairs=stairs_draw,
        furniture=furniture_draw,
        dimensions=dims,
        scale_denom=chosen_scale,
        scale_bar_mm=choose_scale_bar_mm(plot.width_mm),
    )


def north_arrow_tip_vector(north_direction_deg: float) -> tuple[float, float]:
    """Return unit vector (dx, dy) in model space pointing toward true North."""
    rad = math.radians(north_direction_deg)
    # 0 deg = +Y, increasing clockwise (+X at 90 deg)
    return (math.sin(rad), math.cos(rad))
