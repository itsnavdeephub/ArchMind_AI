"""Soft scoring module for generated layouts (adjacency, daylight, circulation, optional Vastu)."""

from __future__ import annotations

import math

from archmind.models.building import Plot, Requirements
from archmind.models.common import PlotSide, RoomType, VastuPreference
from archmind.solver.builder import PlacedRoom, _exterior_segments, compute_shared_segment
from archmind.solver.schemas import ScoreBreakdown

# Desirable default adjacencies (symmetric).
DEFAULT_ADJACENCY_PAIRS: list[tuple[RoomType, RoomType, int]] = [
    (RoomType.LIVING, RoomType.DINING, 20),
    (RoomType.DINING, RoomType.KITCHEN, 20),
    (RoomType.LIVING, RoomType.KITCHEN, 12),
    (RoomType.LIVING, RoomType.FOYER, 15),
    (RoomType.KITCHEN, RoomType.UTILITY, 15),
    (RoomType.BEDROOM, RoomType.BATHROOM, 12),
    (RoomType.MASTER_BEDROOM, RoomType.BATHROOM, 18),
    (RoomType.MASTER_BEDROOM, RoomType.BALCONY, 15),
    (RoomType.STAIRCASE, RoomType.LIVING, 12),
    (RoomType.STAIRCASE, RoomType.DINING, 12),
    (RoomType.STAIRCASE, RoomType.HALLWAY, 12),
]

DAYLIGHT_ROOMS = {
    RoomType.LIVING,
    RoomType.DINING,
    RoomType.BEDROOM,
    RoomType.MASTER_BEDROOM,
    RoomType.STUDY,
    RoomType.KITCHEN,
}

# Ideal true-compass quadrants per Vastu tradition (used only when Vastu scoring is enabled).
VASTU_ZONES: dict[RoomType, tuple[set[str], int]] = {
    RoomType.PUJA: ({"NE"}, 20),
    RoomType.KITCHEN: ({"SE", "NW"}, 20),
    RoomType.MASTER_BEDROOM: ({"SW"}, 20),
    RoomType.LIVING: ({"N", "E", "NE"}, 15),
    RoomType.FOYER: ({"N", "E", "NE"}, 12),
    RoomType.STAIRCASE: ({"S", "W", "SW"}, 15),
    RoomType.BATHROOM: ({"NW", "W", "SE"}, 10),
    RoomType.TOILET: ({"NW", "W"}, 10),
    RoomType.BEDROOM: ({"W", "NW", "S", "SW"}, 10),
}


def compass_sector(
    cx: float,
    cy: float,
    ref_x: float,
    ref_y: float,
    north_direction_deg: float,
) -> str:
    """Return 8-point true compass sector ('N','NE','E','SE','S','SW','W','NW') relative to center."""
    dx = cx - ref_x
    dy = cy - ref_y
    if dx == 0 and dy == 0:
        return "C"
    # Angle clockwise from plot +Y axis: atan2(dx, dy)
    plot_bearing = (math.degrees(math.atan2(dx, dy))) % 360.0
    # True bearing relative to true North (north_direction_deg clockwise from +Y)
    true_bearing = (plot_bearing - north_direction_deg) % 360.0
    sectors = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
    idx = int(((true_bearing + 22.5) % 360.0) // 45.0)
    return sectors[idx]


def should_enable_vastu(requirements: Requirements, explicit_flag: bool) -> bool:
    """Determine whether optional Vastu scoring should be active."""
    return explicit_flag or requirements.vastu_preference in (
        VastuPreference.STRICT,
        VastuPreference.MODERATE,
    )


def compute_score(
    placed_by_floor: dict[int, list[PlacedRoom]],
    plot: Plot,
    requirements: Requirements,
    enable_vastu: bool,
    min_door_wall_mm: int = 1000,
    door_edges_by_floor: dict[int, list[tuple[str, str]]] | None = None,
) -> ScoreBreakdown:
    """Compute transparent soft score breakdown from solved room rectangles."""
    details: list[str] = []

    # 1. Adjacency score
    pair_weights: dict[frozenset[RoomType], int] = {}
    for a, b, w in DEFAULT_ADJACENCY_PAIRS:
        pair_weights[frozenset((a, b))] = max(pair_weights.get(frozenset((a, b)), 0), w)
    for req in requirements.room_program:
        for other in req.adjacent_to:
            key = frozenset((req.room_type, other))
            pair_weights[key] = max(pair_weights.get(key, 0), 25)

    adj_score = 0
    adj_max = 0
    for floor_index in sorted(placed_by_floor):
        rooms = placed_by_floor[floor_index]
        for i in range(len(rooms)):
            for j in range(i + 1, len(rooms)):
                ra, rb = rooms[i], rooms[j]
                key = frozenset((ra.spec.room_type, rb.spec.room_type))
                weight = pair_weights.get(key, 0)
                seg = compute_shared_segment(ra, rb)
                is_adj = seg is not None and seg.length >= min_door_wall_mm

                if weight > 0:
                    adj_max += weight
                    if is_adj:
                        adj_score += weight
                        details.append(f"f{floor_index}: {ra.spec.id} <-> {rb.spec.id} adjacent (+{weight})")

                # Penalize bathroom opening directly onto kitchen
                if is_adj and {ra.spec.room_type, rb.spec.room_type} == {
                    RoomType.BATHROOM,
                    RoomType.KITCHEN,
                }:
                    adj_score -= 20
                    details.append(f"f{floor_index}: {ra.spec.id} touches kitchen (-20)")

    # 2. Daylight score
    daylight_score = 0
    daylight_max = 0
    for floor_index in sorted(placed_by_floor):
        rooms = placed_by_floor[floor_index]
        for r in rooms:
            if r.spec.room_type not in DAYLIGHT_ROOMS or r.spec.is_exterior:
                continue
            daylight_max += 15
            others = [o for o in rooms if o.spec.id != r.spec.id]
            ext = _exterior_segments(r, others)
            good_ext = [seg for seg in ext if (seg[3] - seg[2]) >= 1000]
            if good_ext:
                pts = 15 if any(s[0] in (plot.road_side, PlotSide.SOUTH, PlotSide.EAST) for s in good_ext) else 10
                daylight_score += pts
                details.append(f"f{floor_index}: {r.spec.id} daylight exterior (+{pts})")

    # 3. Livability-aware circulation & privacy score (max 30)
    total_area = 0
    circ_area = 0
    room_by_id: dict[str, PlacedRoom] = {}
    has_bedroom = False
    for rooms in placed_by_floor.values():
        for r in rooms:
            room_by_id[r.spec.id] = r
            if r.spec.is_exterior:
                continue
            total_area += r.area
            if r.spec.is_circulation:
                circ_area += r.area
            if r.spec.room_type in (RoomType.BEDROOM, RoomType.MASTER_BEDROOM):
                has_bedroom = True

    circ_pct = round((circ_area / total_area) * 100.0, 2) if total_area > 0 else 0.0
    # Real residential circulation sweet spot is ~8–16%. Zero dedicated circulation with
    # bedrooms causes awkward walk-through rooms, while >20% wastes buildable floor area.
    if circ_pct < 8.0:
        if has_bedroom and total_area > 45_000_000:
            circ_score = int(round(14 + (circ_pct / 8.0) * 12))  # 14..26 instead of false 30/30
        else:
            circ_score = int(round(22 + (circ_pct / 8.0) * 8))
    elif circ_pct <= 16.0:
        circ_score = 30
    else:
        circ_score = max(4, int(round(30 - (circ_pct - 16.0) * 1.6)))

    # Penalize broken privacy / circulation topology in actual door graph!
    if door_edges_by_floor:
        bath_parent_count = 0
        walkthrough_bed_count = 0
        bath_to_food_count = 0
        for f_idx, edges in door_edges_by_floor.items():
            for par_id, child_id in edges:
                par = room_by_id.get(par_id)
                child = room_by_id.get(child_id)
                if not par or not child:
                    continue
                if par.spec.room_type in (RoomType.BATHROOM, RoomType.TOILET):
                    bath_parent_count += 1
                    details.append(
                        f"CRITICAL f{f_idx}: '{child.spec.id}' accessed through bathroom '{par.spec.id}' (-30)"
                    )
                if (
                    par.spec.room_type in (RoomType.BEDROOM, RoomType.MASTER_BEDROOM)
                    and child.spec.room_type in (RoomType.BEDROOM, RoomType.MASTER_BEDROOM, RoomType.LIVING, RoomType.DINING, RoomType.KITCHEN)
                ):
                    walkthrough_bed_count += 1
                    details.append(
                        f"f{f_idx}: walk-through bedroom '{par.spec.id}' -> '{child.spec.id}' (-10)"
                    )
                if {par.spec.room_type, child.spec.room_type} in (
                    {RoomType.BATHROOM, RoomType.KITCHEN},
                    {RoomType.TOILET, RoomType.KITCHEN},
                    {RoomType.TOILET, RoomType.DINING},
                ):
                    bath_to_food_count += 1
                    details.append(f"f{f_idx}: bathroom/toilet opens to kitchen/dining (-10)")

        if bath_parent_count > 0:
            circ_score = 0
        else:
            circ_score = max(0, circ_score - walkthrough_bed_count * 10 - bath_to_food_count * 10)

    circ_score = max(0, min(30, circ_score))
    details.append(f"circulation share {circ_pct}% (+{circ_score}/30)")

    # 4. Optional Vastu score
    vastu_score: int | None = None
    vastu_max: int | None = None
    if enable_vastu:
        vastu_score = 0
        vastu_max = 0
        all_rooms = [r for rooms in placed_by_floor.values() for r in rooms]
        cx_all = (min(r.x0 for r in all_rooms) + max(r.x1 for r in all_rooms)) / 2.0
        cy_all = (min(r.y0 for r in all_rooms) + max(r.y1 for r in all_rooms)) / 2.0
        for r in all_rooms:
            rule = VASTU_ZONES.get(r.spec.room_type)
            if rule is None:
                continue
            good_sectors, pts = rule
            vastu_max += pts
            sector = compass_sector(
                (r.x0 + r.x1) / 2.0,
                (r.y0 + r.y1) / 2.0,
                cx_all,
                cy_all,
                plot.north_direction_deg,
            )
            if sector in good_sectors:
                vastu_score += pts
                details.append(f"vastu: {r.spec.id} in {sector} (+{pts})")
            elif r.spec.room_type in (RoomType.BATHROOM, RoomType.TOILET) and sector == "NE":
                vastu_score -= 10
                details.append(f"vastu: {r.spec.id} in NE discouraged (-10)")

    total = adj_score + daylight_score + circ_score + (vastu_score or 0)
    return ScoreBreakdown(
        adjacency=adj_score,
        adjacency_max=adj_max,
        daylight=daylight_score,
        daylight_max=daylight_max,
        circulation=circ_score,
        circulation_pct=circ_pct,
        vastu=vastu_score,
        vastu_max=vastu_max,
        total=total,
        details=details,
    )
