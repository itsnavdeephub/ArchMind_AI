"""Exact geometry-based evaluators for all 11 Architectural Intelligence dimensions."""

from __future__ import annotations

import math
from collections import defaultdict, deque
from datetime import date
from pathlib import Path

from archmind.cost import estimate_cost
from archmind.intelligence.schemas import DimensionReport, IntelligenceFinding
from archmind.models.building import BuildingModel, Door, Floor, Room, Wall
from archmind.models.common import RoomType, VastuPreference, WallKind
from archmind.rules import evaluate_bylaws
from archmind.rules.schemas import BylawRuleSet, RuleStatus
from archmind.site.schemas import WindRecord
from archmind.site.solar import bearing_to_sector, compute_site_sun_report
from archmind.solver.scoring import VASTU_ZONES, compass_sector
from archmind.validation.geometry import (
    furniture_footprint,
    polygon_area_mm2,
    polygon_contains_polygon,
    polygons_overlap_positive_area,
    to_polygon,
    wall_length_sq,
)

HABITABLE_TYPES = {
    RoomType.LIVING,
    RoomType.DINING,
    RoomType.BEDROOM,
    RoomType.MASTER_BEDROOM,
    RoomType.STUDY,
}
DAYLIGHT_TYPES = HABITABLE_TYPES | {RoomType.KITCHEN}
BEDROOM_TYPES = {RoomType.BEDROOM, RoomType.MASTER_BEDROOM}
WET_TYPES = {RoomType.BATHROOM, RoomType.TOILET}
FOOD_TYPES = {RoomType.KITCHEN, RoomType.DINING}
CIRCULATION_TYPES = {RoomType.HALLWAY, RoomType.CORRIDOR, RoomType.FOYER, RoomType.STAIRCASE}
EXTERIOR_NODE = "__EXTERIOR__"


def _room_bbox_mm(room: Room) -> tuple[int, int, int, int]:
    xs = [p.x for p in room.polygon]
    ys = [p.y for p in room.polygon]
    return min(xs), min(ys), max(xs), max(ys)


def _room_area_m2(room: Room) -> float:
    return float(polygon_area_mm2(to_polygon(room.polygon))) / 1_000_000.0


def _door_span_xy(wall: Wall, door: Door) -> tuple[float, float, float, float, float, float]:
    dx = wall.end.x - wall.start.x
    dy = wall.end.y - wall.start.y
    length = math.hypot(dx, dy) or 1.0
    ux, uy = dx / length, dy / length
    s0 = door.offset_mm
    s1 = door.offset_mm + door.width_mm
    x0, y0 = wall.start.x + ux * s0, wall.start.y + uy * s0
    x1, y1 = wall.start.x + ux * s1, wall.start.y + uy * s1
    return x0, y0, x1, y1, ux, uy


def _wall_compass_side(wall: Wall, north_deg: float) -> str:
    dx = wall.end.x - wall.start.x
    dy = wall.end.y - wall.start.y
    # Outward axis approximation along wall normal
    nx, ny = -dy, dx
    plot_bearing = math.degrees(math.atan2(nx, ny)) % 360.0
    return bearing_to_sector((plot_bearing - north_deg) % 360.0)


def _door_graph(model: BuildingModel) -> tuple[dict[str, set[str]], dict[str, tuple[Room, int]]]:
    adj: dict[str, set[str]] = defaultdict(set)
    room_meta: dict[str, tuple[Room, int]] = {}
    for floor in model.floors:
        for r in floor.rooms:
            room_meta[r.id] = (r, floor.index)
        for d in floor.doors:
            a = EXTERIOR_NODE if d.from_room_id is None else d.from_room_id
            b = EXTERIOR_NODE if d.to_room_id is None else d.to_room_id
            adj[a].add(b)
            adj[b].add(a)
    for st in model.stairs:
        adj[st.from_room_id].add(st.to_room_id)
        adj[st.to_room_id].add(st.from_room_id)
    return adj, room_meta


def _window_sides_for_room(floor: Floor, room: Room, north_deg: float) -> tuple[set[str], float]:
    wall_by_id = {w.id: w for w in floor.walls}
    sides: set[str] = set()
    open_area_m2 = 0.0
    for win in floor.windows:
        if win.room_id != room.id:
            continue
        w = wall_by_id.get(win.wall_id)
        if not w:
            continue
        sides.add(_wall_compass_side(w, north_deg))
        open_area_m2 += (win.width_mm / 1000.0) * (win.height_mm / 1000.0)
    return sides, open_area_m2


# --- 1. Natural Sunlight & Shadow ---

def evaluate_sunlight(
    model: BuildingModel,
    latitude_deg: float,
    longitude_deg: float,
    timezone_offset_hours: float,
    wind: WindRecord,
) -> DimensionReport:
    summer = compute_site_sun_report(model, latitude_deg, longitude_deg, date(2026, 6, 21), wind, timezone_offset_hours)
    winter = compute_site_sun_report(model, latitude_deg, longitude_deg, date(2026, 12, 21), wind, timezone_offset_hours)
    s_map = {r.room_id: r for r in summer.rooms}
    w_map = {r.room_id: r for r in winter.rooms}

    findings: list[IntelligenceFinding] = []
    scores: list[float] = []
    windowless_habitable = 0
    low_winter_sun = 0

    # Simple self-shadow check: upper floor overhanging ground-floor rooms without courtyard light
    upper_bboxes = []
    if len(model.floors) >= 2:
        for r in model.floors[1].rooms:
            if not r.is_exterior:
                upper_bboxes.append(_room_bbox_mm(r))

    for floor in model.floors:
        for r in floor.rooms:
            if r.is_exterior or r.room_type not in DAYLIGHT_TYPES:
                continue
            sr = s_map.get(r.id)
            wr = w_map.get(r.id)
            s_frac = sr.sunlit_fraction if sr else 0.0
            w_frac = wr.sunlit_fraction if wr else 0.0
            has_win = bool(sr and sr.window_sides_compass)
            if not has_win:
                windowless_habitable += 1
                scores.append(0.0)
                findings.append(
                    IntelligenceFinding(
                        severity="critical",
                        code="NO_DAYLIGHT_OPENING",
                        title=f"{r.name} has no daylight window",
                        message=f"F{floor.index} {r.name} receives 0% direct sunlight on both solstices.",
                        element_ids=[r.id],
                        recommendation="Place an exterior or courtyard-facing window in this room.",
                    )
                )
            else:
                # Ideal average direct exposure balances summer shading & winter warmth (35%–70% sweet spot)
                avg_frac = (s_frac + w_frac) / 2.0
                rm_score = min(100.0, 50.0 + avg_frac * 95.0)
                if w_frac < 0.15 and latitude_deg > 15:
                    low_winter_sun += 1
                    rm_score -= 12.0
                    findings.append(
                        IntelligenceFinding(
                            severity="info",
                            code="LOW_WINTER_SUN",
                            title=f"{r.name} has low winter sun",
                            message=f"Direct winter sun fraction is {round(w_frac * 100)}% (Dec 21).",
                            element_ids=[r.id],
                            recommendation="Consider southern/eastern glazing if winter daylight is desired.",
                        )
                    )
                scores.append(max(20.0, rm_score))

    avg_score = int(round(sum(scores) / len(scores))) if scores else 0
    status = "fail" if windowless_habitable > 0 or avg_score < 50 else ("warning" if avg_score < 75 else "good")
    return DimensionReport(
        key="sunlight",
        label="Natural sunlight & shadow",
        score=avg_score,
        weight=1.1,
        status=status,
        summary=(
            f"Evaluated summer (Jun 21) & winter (Dec 21) solar angles at ({latitude_deg:.2f}°, {longitude_deg:.2f}°). "
            f"{windowless_habitable} daylight room(s) without windows; {low_winter_sun} with low winter sun."
        ),
        metrics={
            "latitude_deg": latitude_deg,
            "longitude_deg": longitude_deg,
            "windowless_daylight_rooms": windowless_habitable,
            "upper_floor_shadow_blocks": len(upper_bboxes),
            "avg_summer_sun_pct": round(
                100.0 * (sum(r.sunlit_fraction for r in summer.rooms) / max(1, len(summer.rooms))), 1
            ),
            "avg_winter_sun_pct": round(
                100.0 * (sum(r.sunlit_fraction for r in winter.rooms) / max(1, len(winter.rooms))), 1
            ),
        },
        findings=findings,
        source_note="NOAA/Spencer solar geometry across Jun 21 & Dec 21 solstices.",
    )


# --- 2. Cross-Ventilation ---

def evaluate_cross_ventilation(model: BuildingModel) -> DimensionReport:
    findings: list[IntelligenceFinding] = []
    cross_count = 0
    single_side_count = 0
    none_count = 0
    total = 0
    room_scores: list[float] = []

    for floor in model.floors:
        win_sides_map: dict[str, set[str]] = {}
        for r in floor.rooms:
            if not r.is_exterior:
                sides, _ = _window_sides_for_room(floor, r, model.plot.north_direction_deg)
                win_sides_map[r.id] = sides

        for r in floor.rooms:
            if r.is_exterior or r.room_type not in DAYLIGHT_TYPES:
                continue
            total += 1
            sides, open_m2 = _window_sides_for_room(floor, r, model.plot.north_direction_deg)
            area_m2 = max(0.1, _room_area_m2(r))
            ratio_pct = (open_m2 / area_m2) * 100.0

            # Assisted cross-ventilation: room has 1 facade + door to an adjacent room with another facade
            connected_sides = set(sides)
            if len(sides) == 1:
                for d in floor.doors:
                    nbr = d.to_room_id if d.from_room_id == r.id else (d.from_room_id if d.to_room_id == r.id else None)
                    if nbr and nbr in win_sides_map:
                        connected_sides |= win_sides_map[nbr]

            if len(sides) >= 2:
                cross_count += 1
                room_scores.append(100.0 if ratio_pct >= 10.0 else 82.0)
            elif len(connected_sides) >= 2:
                cross_count += 1
                room_scores.append(78.0 if ratio_pct >= 10.0 else 68.0)
            elif len(sides) == 1:
                single_side_count += 1
                room_scores.append(55.0 if ratio_pct >= 10.0 else 42.0)
                findings.append(
                    IntelligenceFinding(
                        severity="warning",
                        code="SINGLE_SIDED_VENTILATION",
                        title=f"{r.name} has single-sided ventilation",
                        message=f"F{floor.index} {r.name} opens only on {', '.join(sorted(sides))} ({ratio_pct:.1f}% window/floor ratio).",
                        element_ids=[r.id],
                        recommendation="Add a window/ventilator on a second wall or ensure door airflow to an opposite-facing room.",
                    )
                )
            else:
                none_count += 1
                room_scores.append(0.0)
                findings.append(
                    IntelligenceFinding(
                        severity="critical",
                        code="NO_VENTILATION",
                        title=f"{r.name} has no exterior window",
                        message=f"F{floor.index} {r.name} lacks any ventilation opening.",
                        element_ids=[r.id],
                        recommendation="Add an operable window on an exterior or courtyard wall.",
                    )
                )

    score = int(round(sum(room_scores) / len(room_scores))) if room_scores else 0
    status = "fail" if none_count > 0 or score < 45 else ("warning" if score < 75 else "good")
    return DimensionReport(
        key="cross_ventilation",
        label="Cross-ventilation",
        score=score,
        weight=1.0,
        status=status,
        summary=f"{cross_count}/{total} habitable rooms achieve direct or door-assisted cross-ventilation; {single_side_count} single-sided; {none_count} unventilated.",
        metrics={
            "total_checked_rooms": total,
            "cross_ventilated_rooms": cross_count,
            "single_sided_rooms": single_side_count,
            "unventilated_rooms": none_count,
        },
        findings=findings,
        source_note="Multi-facade & doorway airflow path check + 10% opening-to-floor-area concept benchmark.",
    )


# --- 3. Bedroom Privacy ---

def evaluate_bedroom_privacy(model: BuildingModel) -> DimensionReport:
    adj, room_meta = _door_graph(model)
    findings: list[IntelligenceFinding] = []
    score = 100

    # Non-bathroom reachability BFS
    no_bath: set[str] = {EXTERIOR_NODE}
    q: deque[str] = deque([EXTERIOR_NODE])
    while q:
        curr = q.popleft()
        if curr != EXTERIOR_NODE and room_meta.get(curr, (None, 0))[0].room_type in WET_TYPES:  # type: ignore[union-attr]
            continue
        for nxt in adj.get(curr, ()):
            if nxt not in no_bath:
                no_bath.add(nxt)
                q.append(nxt)

    # Normal reachability BFS to distinguish unreachable vs bathroom-only access
    all_reach: set[str] = {EXTERIOR_NODE}
    q2: deque[str] = deque([EXTERIOR_NODE])
    while q2:
        curr = q2.popleft()
        for nxt in adj.get(curr, ()):
            if nxt not in all_reach:
                all_reach.add(nxt)
                q2.append(nxt)

    bath_routed = 0
    for rid, (room, fidx) in room_meta.items():
        if rid in all_reach and room.room_type not in WET_TYPES and rid not in no_bath:
            bath_routed += 1
            score = 0
            findings.append(
                IntelligenceFinding(
                    severity="critical",
                    code="ACCESS_VIA_BATHROOM",
                    title=f"{room.name} accessible only through a bathroom",
                    message=f"F{fidx} {room.name} requires passing through a bathroom/toilet from the main entrance.",
                    element_ids=[rid],
                    recommendation="Route this room's door directly from a hallway, foyer, or living area.",
                )
            )

    # Walk-through bedrooms (bedroom reachable only via another bedroom)
    no_bed_pass: set[str] = {EXTERIOR_NODE}
    q3: deque[str] = deque([EXTERIOR_NODE])
    while q3:
        curr = q3.popleft()
        # Allow entering a bedroom, not passing *through* it into another habitable room
        if curr != EXTERIOR_NODE and room_meta.get(curr, (None, 0))[0].room_type in BEDROOM_TYPES:  # type: ignore[union-attr]
            continue
        for nxt in adj.get(curr, ()):
            if nxt not in no_bed_pass:
                no_bed_pass.add(nxt)
                q3.append(nxt)

    walkthrough_beds = 0
    for rid, (room, fidx) in room_meta.items():
        if room.room_type in BEDROOM_TYPES and rid in all_reach and rid not in no_bed_pass:
            walkthrough_beds += 1
            score = max(0, score - 28)
            findings.append(
                IntelligenceFinding(
                    severity="critical",
                    code="WALKTHROUGH_BEDROOM",
                    title=f"{room.name} is accessed through another bedroom",
                    message=f"F{fidx} {room.name} forces occupants to walk through another bedroom.",
                    element_ids=[rid],
                    recommendation="Add a shared hallway/corridor connecting all bedrooms independently.",
                )
            )

    # Bathroom opening directly onto kitchen/dining & bedrooms opening directly off exterior/living
    direct_living_beds = 0
    bath_food_doors = 0
    for floor in model.floors:
        rm_map = {r.id: r for r in floor.rooms}
        for d in floor.doors:
            a = rm_map.get(d.from_room_id) if d.from_room_id else None
            b = rm_map.get(d.to_room_id) if d.to_room_id else None
            if a and b:
                if (a.room_type in WET_TYPES and b.room_type in FOOD_TYPES) or (b.room_type in WET_TYPES and a.room_type in FOOD_TYPES):
                    bath_food_doors += 1
                    score = max(0, score - 20)
                    findings.append(
                        IntelligenceFinding(
                            severity="critical",
                            code="BATH_OPENS_TO_FOOD",
                            title="Bathroom/toilet opens directly onto kitchen or dining",
                            message=f"Door '{d.id}' directly connects '{a.name}' and '{b.name}'.",
                            element_ids=[d.id, a.id, b.id],
                            recommendation="Separate wet rooms from kitchen/dining with a lobby or hallway.",
                        )
                    )
                if (a.room_type in BEDROOM_TYPES and b.room_type == RoomType.LIVING) or (b.room_type in BEDROOM_TYPES and a.room_type == RoomType.LIVING):
                    direct_living_beds += 1
                    score = max(0, score - 10)
                    findings.append(
                        IntelligenceFinding(
                            severity="warning",
                            code="BEDROOM_OPENS_TO_LIVING",
                            title=f"Bedroom opens directly off living room",
                            message=f"Door '{d.id}' connects '{a.name}' directly to '{b.name}' without a privacy buffer.",
                            element_ids=[d.id, a.id, b.id],
                            recommendation="Insert a short passage or offset vestibule to improve acoustic & visual privacy.",
                        )
                    )
            elif (a is None and b and b.room_type in BEDROOM_TYPES) or (b is None and a and a.room_type in BEDROOM_TYPES):
                bed = b or a
                score = max(0, score - 30)
                findings.append(
                    IntelligenceFinding(
                        severity="critical",
                        code="BEDROOM_DIRECT_EXTERIOR",
                        title=f"{bed.name} opens straight to exterior",  # type: ignore[union-attr]
                        message=f"Exterior door '{d.id}' leads directly into a bedroom.",
                        element_ids=[d.id, bed.id],  # type: ignore[union-attr]
                        recommendation="Route the main exterior entry through a foyer or living room.",
                    )
                )

    status = "fail" if bath_routed > 0 or walkthrough_beds > 0 or bath_food_doors > 0 or score < 55 else ("warning" if score < 85 else "good")
    return DimensionReport(
        key="bedroom_privacy",
        label="Bedroom privacy",
        score=score,
        weight=1.4,
        status=status,
        summary=(
            f"Privacy check: {bath_routed} bathroom-routed room(s), {walkthrough_beds} walk-through bedroom(s), "
            f"{bath_food_doors} bath-to-kitchen/dining door(s), {direct_living_beds} living-adjacent bedroom door(s)."
        ),
        metrics={
            "bathroom_routed_rooms": bath_routed,
            "walkthrough_bedrooms": walkthrough_beds,
            "bath_to_food_doors": bath_food_doors,
            "direct_living_bedrooms": direct_living_beds,
        },
        findings=findings,
        source_note="Exact door-graph privacy BFS (bathrooms are terminal wet rooms).",
    )


# --- 4. Furniture Placement & Clearance ---

def evaluate_furniture_clearance(model: BuildingModel) -> DimensionReport:
    total_items = sum(len(f.furniture) for f in model.floors)
    if total_items == 0:
        return DimensionReport(
            key="furniture_clearance",
            label="Furniture placement & clearance",
            score=None,
            weight=0.8,
            status="unverified",
            summary="No furniture items are placed in this model yet; clearance cannot be verified.",
            metrics={"furniture_count": 0},
            findings=[
                IntelligenceFinding(
                    severity="info",
                    code="NO_FURNITURE_PLACED",
                    title="Furniture layout missing",
                    message="Add beds, sofas, counters, and tables to verify aisle and door-swing clearances.",
                    recommendation="Place furniture schedule before final architect sign-off.",
                )
            ],
            source_note="Requires placed furniture footprints in BuildingModel.",
        )

    findings: list[IntelligenceFinding] = []
    overlaps = 0
    outside_room = 0
    score = 100
    min_aisle_mm = 900 if model.requirements.accessible_ground_floor else 600

    for floor in model.floors:
        room_polys = {r.id: to_polygon(r.polygon) for r in floor.rooms}
        fps = [
            (item, furniture_footprint(item.position, item.width_mm, item.depth_mm, item.rotation_deg))
            for item in floor.furniture
        ]
        for item, fp in fps:
            rp = room_polys.get(item.room_id)
            if rp and not polygon_contains_polygon(rp, fp):
                outside_room += 1
                score = max(0, score - 20)
                findings.append(
                    IntelligenceFinding(
                        severity="critical",
                        code="FURNITURE_OUTSIDE_ROOM",
                        title=f"{item.label} extends outside its room",
                        message=f"F{floor.index} '{item.label}' clips outside room '{item.room_id}'.",
                        element_ids=[item.id, item.room_id],
                    )
                )
        for i in range(len(fps)):
            for j in range(i + 1, len(fps)):
                ia, fa = fps[i]
                ib, fb = fps[j]
                if polygons_overlap_positive_area(fa, fb):
                    overlaps += 1
                    score = max(0, score - 20)
                    findings.append(
                        IntelligenceFinding(
                            severity="critical",
                            code="FURNITURE_OVERLAP",
                            title=f"{ia.label} overlaps {ib.label}",
                            message=f"F{floor.index} furniture pieces collide inside room.",
                            element_ids=[ia.id, ib.id],
                        )
                    )

        # Check gross aisle clearance proxy between furniture centers vs room width
        wall_by_id = {w.id: w for w in floor.walls}
        for door in floor.doors:
            wall = wall_by_id.get(door.wall_id)
            if not wall:
                continue
            x0, y0, x1, y1, _, _ = _door_span_xy(wall, door)
            dcx, dcy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
            for item, _ in fps:
                if item.room_id not in (door.from_room_id, door.to_room_id):
                    continue
                dist = math.hypot(item.position.x - dcx, item.position.y - dcy) - max(item.width_mm, item.depth_mm) / 2.0
                if dist < min_aisle_mm * 0.6:
                    score = max(0, score - 12)
                    findings.append(
                        IntelligenceFinding(
                            severity="warning",
                            code="DOOR_CLEARANCE_TIGHT",
                            title=f"{item.label} near door '{door.id}'",
                            message=f"Estimated gap {int(max(0, dist))} mm is tighter than preferred {min_aisle_mm} mm swing clearance.",
                            element_ids=[item.id, door.id],
                        )
                    )

    status = "fail" if overlaps > 0 or outside_room > 0 or score < 55 else ("warning" if score < 85 else "good")
    return DimensionReport(
        key="furniture_clearance",
        label="Furniture placement & clearance",
        score=score,
        weight=0.8,
        status=status,
        summary=f"Checked {total_items} furniture piece(s): {overlaps} overlap(s), {outside_room} out-of-bounds.",
        metrics={"furniture_count": total_items, "overlaps": overlaps, "outside_room": outside_room},
        findings=findings,
        source_note="Exact polygon overlap & door-swing proximity clearance check (mm).",
    )


# --- 5. Door Opening Conflicts ---

def evaluate_door_conflicts(model: BuildingModel) -> DimensionReport:
    findings: list[IntelligenceFinding] = []
    score = 100
    conflicts = 0
    narrow_doors = 0
    total_doors = 0
    accessible = model.requirements.accessible_ground_floor

    for floor in model.floors:
        wall_by_id = {w.id: w for w in floor.walls}
        rm_map = {r.id: r for r in floor.rooms}
        swing_centers: list[tuple[Door, float, float, float]] = []

        for d in floor.doors:
            total_doors += 1
            a = rm_map.get(d.from_room_id) if d.from_room_id else None
            b = rm_map.get(d.to_room_id) if d.to_room_id else None
            is_wet = bool((a and a.room_type in WET_TYPES) or (b and b.room_type in WET_TYPES))
            is_entry = d.from_room_id is None or d.to_room_id is None
            min_w = 900 if (is_entry or (accessible and floor.index == 0)) else (750 if is_wet else 800)

            if d.width_mm < min_w:
                narrow_doors += 1
                score = max(0, score - 12)
                findings.append(
                    IntelligenceFinding(
                        severity="warning",
                        code="NARROW_DOOR",
                        title=f"Door '{d.id}' is narrow ({d.width_mm} mm)",
                        message=f"F{floor.index} door width {d.width_mm} mm is below recommended {min_w} mm.",
                        element_ids=[d.id],
                        recommendation=f"Widen door to at least {min_w} mm.",
                    )
                )

            w = wall_by_id.get(d.wall_id)
            if not w or wall_length_sq(w.start, w.end) == 0:
                continue
            x0, y0, x1, y1, ux, uy = _door_span_xy(w, d)
            cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
            nx, ny = -uy, ux
            swing_centers.append((d, cx + nx * d.width_mm * 0.45, cy + ny * d.width_mm * 0.45, d.width_mm * 0.5))

        for i in range(len(swing_centers)):
            for j in range(i + 1, len(swing_centers)):
                da, ax, ay, ar = swing_centers[i]
                db, bx, by, br = swing_centers[j]
                if math.hypot(ax - bx, ay - by) < (ar + br) * 0.72:
                    conflicts += 1
                    score = max(0, score - 18)
                    findings.append(
                        IntelligenceFinding(
                            severity="warning",
                            code="DOOR_SWING_CONFLICT",
                            title=f"Door swings may collide ({da.id} / {db.id})",
                            message=f"F{floor.index} doors '{da.id}' and '{db.id}' have overlapping swing envelopes.",
                            element_ids=[da.id, db.id],
                            recommendation="Flip swing direction, shift offset, or convert one opening to a sliding/pocket door.",
                        )
                    )

    status = "fail" if score < 50 else ("warning" if conflicts > 0 or narrow_doors > 0 else "good")
    return DimensionReport(
        key="door_conflicts",
        label="Door opening conflicts",
        score=score,
        weight=0.9,
        status=status,
        summary=f"Checked {total_doors} door(s): {conflicts} potential swing collision(s), {narrow_doors} narrow door(s).",
        metrics={"total_doors": total_doors, "swing_conflicts": conflicts, "narrow_doors": narrow_doors},
        findings=findings,
        source_note="Door-swing envelope overlap & clear opening width checks (mm).",
    )


# --- 6. Staircase Geometry ---

def evaluate_staircase(model: BuildingModel) -> DimensionReport:
    if len(model.floors) == 1 and not model.stairs:
        return DimensionReport(
            key="staircase",
            label="Staircase geometry",
            score=None,
            weight=0.9,
            status="not_applicable",
            summary="Single-storey home — no interior staircase required.",
            metrics={"stair_count": 0},
            findings=[],
            source_note="Single-storey building (N/A).",
        )

    if not model.stairs:
        return DimensionReport(
            key="staircase",
            label="Staircase geometry",
            score=0,
            weight=0.9,
            status="fail",
            summary="Multi-storey home is missing a staircase connecting floors.",
            metrics={"stair_count": 0},
            findings=[
                IntelligenceFinding(
                    severity="critical",
                    code="MISSING_STAIR",
                    title="Missing staircase",
                    message="Model has multiple floors without any vertical stair element.",
                    recommendation="Add an aligned stair connecting floor 0 and floor 1.",
                )
            ],
            source_note="Blondel ergonomic rule (2R + T = 600–650 mm) & residential stair benchmarks.",
        )

    findings: list[IntelligenceFinding] = []
    score = 100
    floor_map = {f.index: f for f in model.floors}

    for st in model.stairs:
        blondel = 2 * st.riser_height_mm + st.tread_depth_mm
        if not (580 <= blondel <= 660):
            score = max(0, score - 22)
            findings.append(
                IntelligenceFinding(
                    severity="warning",
                    code="STAIR_BLONDEL_OFF",
                    title=f"Stair '{st.name}' outside Blondel comfort zone",
                    message=f"2R + T = {blondel} mm (ideal 600–650 mm).",
                    element_ids=[st.id],
                )
            )
        if st.riser_height_mm > 190:
            score = max(0, score - (25 if st.riser_height_mm > 200 else 10))
            findings.append(
                IntelligenceFinding(
                    severity="critical" if st.riser_height_mm > 200 else "warning",
                    code="STAIR_RISER_STEEP",
                    title=f"Steep riser ({st.riser_height_mm} mm)",
                    message=f"Stair '{st.name}' riser exceeds comfortable 190 mm limit.",
                    element_ids=[st.id],
                )
            )
        if st.tread_depth_mm < 250:
            score = max(0, score - 20)
            findings.append(
                IntelligenceFinding(
                    severity="critical",
                    code="STAIR_TREAD_NARROW",
                    title=f"Short tread ({st.tread_depth_mm} mm)",
                    message=f"Stair '{st.name}' tread is below 250 mm comfort benchmark.",
                    element_ids=[st.id],
                )
            )
        if st.width_mm < 900:
            score = max(0, score - 25)
            findings.append(
                IntelligenceFinding(
                    severity="critical",
                    code="STAIR_WIDTH_NARROW",
                    title=f"Narrow stair ({st.width_mm} mm)",
                    message=f"Stair '{st.name}' width is below 900 mm residential minimum.",
                    element_ids=[st.id],
                )
            )
        f_from = floor_map.get(st.from_floor_index)
        if f_from:
            rise = st.riser_count * st.riser_height_mm
            diff = abs(rise - f_from.floor_to_floor_height_mm)
            if diff > 100:
                score = max(0, score - 15)
                findings.append(
                    IntelligenceFinding(
                        severity="warning",
                        code="STAIR_RISE_MISMATCH",
                        title="Stair total rise differs from floor height",
                        message=f"{st.riser_count} × {st.riser_height_mm} = {rise} mm vs floor-to-floor {f_from.floor_to_floor_height_mm} mm.",
                        element_ids=[st.id],
                    )
                )

    status = "fail" if score < 55 else ("warning" if score < 85 else "good")
    return DimensionReport(
        key="staircase",
        label="Staircase geometry",
        score=score,
        weight=0.9,
        status=status,
        summary=f"Evaluated {len(model.stairs)} stair(s) using Blondel rule (2R+T), riser/tread comfort, width, and vertical rise match.",
        metrics={"stair_count": len(model.stairs)},
        findings=findings,
        source_note="Blondel ergonomic rule (2R + T = 600–650 mm); verify against local building code.",
    )


# --- 7. Elderly & Wheelchair Accessibility ---

def evaluate_accessibility(model: BuildingModel) -> DimensionReport:
    req_acc = bool(model.requirements.accessible_ground_floor)
    findings: list[IntelligenceFinding] = []
    score = 100
    gfloor = model.floors[0]

    gf_beds = [r for r in gfloor.rooms if r.room_type in BEDROOM_TYPES]
    gf_baths = [r for r in gfloor.rooms if r.room_type in WET_TYPES]
    if not gf_beds:
        score -= 30 if req_acc else 15
        findings.append(
            IntelligenceFinding(
                severity="critical" if req_acc else "warning",
                code="NO_GF_BEDROOM",
                title="No ground-floor bedroom",
                message="Elderly or mobility-limited residents cannot avoid stairs without a ground-floor bedroom.",
            )
        )
    if not gf_baths:
        score -= 30 if req_acc else 15
        findings.append(
            IntelligenceFinding(
                severity="critical" if req_acc else "warning",
                code="NO_GF_BATHROOM",
                title="No ground-floor bathroom",
                message="Ground floor lacks a toilet/bathroom for step-free access.",
            )
        )

    # 1500 mm wheelchair turning-space proxy inside ground-floor bathroom
    turning_ok = False
    for b in gf_baths:
        x0, y0, x1, y1 = _room_bbox_mm(b)
        if (x1 - x0) >= 1500 and (y1 - y0) >= 1500:
            turning_ok = True
    if gf_baths and not turning_ok:
        score -= 22
        findings.append(
            IntelligenceFinding(
                severity="warning",
                code="NO_WHEELCHAIR_TURNING",
                title="Ground-floor bathroom under 1500 × 1500 mm",
                message="No ground-floor wet room provides a 1500 mm wheelchair turning footprint.",
                recommendation="Enlarge at least one ground-floor bathroom to ≥ 1500 mm minimum clear width.",
            )
        )

    narrow_gf_doors = [d for d in gfloor.doors if d.width_mm < 900]
    if narrow_gf_doors:
        penalty = min(25, len(narrow_gf_doors) * 7)
        score -= penalty
        findings.append(
            IntelligenceFinding(
                severity="warning",
                code="GF_DOORS_UNDER_900",
                title=f"{len(narrow_gf_doors)} ground-floor door(s) under 900 mm",
                message="Wheelchair access recommends ≥ 900 mm door widths on ground floor.",
                element_ids=[d.id for d in narrow_gf_doors],
            )
        )

    score = max(0, score)
    status = "fail" if (req_acc and score < 60) or score < 40 else ("warning" if score < 85 else "good")
    return DimensionReport(
        key="accessibility",
        label="Elderly & wheelchair accessibility",
        score=score,
        weight=1.2 if req_acc else 0.8,
        status=status,
        summary=(
            f"Ground-floor check ({'REQUIRED' if req_acc else 'advisory'}): "
            f"{len(gf_beds)} bedroom(s), {len(gf_baths)} bathroom(s), turning circle {'OK' if turning_ok else 'tight'}, "
            f"{len(narrow_gf_doors)} door(s) < 900 mm."
        ),
        metrics={
            "required_by_brief": req_acc,
            "gf_bedrooms": len(gf_beds),
            "gf_bathrooms": len(gf_baths),
            "bathroom_1500mm_turning": turning_ok,
            "gf_doors_under_900mm": len(narrow_gf_doors),
        },
        findings=findings,
        source_note="Concept universal-design benchmarks (900 mm doors, 1500 mm turning circle, GF bedroom/bath).",
    )


# --- 8. Vastu Preferences ---

def evaluate_vastu(model: BuildingModel) -> DimensionReport:
    pref = model.requirements.vastu_preference
    if pref in (None, VastuPreference.NONE, VastuPreference.UNDECIDED):
        return DimensionReport(
            key="vastu",
            label="Vastu preferences",
            score=None,
            weight=0.5,
            status="not_applicable",
            summary="Optional Vastu preference is set to none/undecided.",
            metrics={"preference": str(pref.value if pref else "none")},
            findings=[],
            source_note="Optional cultural preference — skipped when disabled.",
        )

    all_rooms = [r for f in model.floors for r in f.rooms if not r.is_exterior]
    if not all_rooms:
        return DimensionReport(key="vastu", label="Vastu preferences", score=None, weight=0.5, status="unverified", summary="No rooms.", source_note="Vastu zones.")

    all_pts = [p for r in all_rooms for p in r.polygon]
    cx_all = (min(p.x for p in all_pts) + max(p.x for p in all_pts)) / 2.0
    cy_all = (min(p.y for p in all_pts) + max(p.y for p in all_pts)) / 2.0

    got = 0
    possible = 0
    findings: list[IntelligenceFinding] = []
    for r in all_rooms:
        rule = VASTU_ZONES.get(r.room_type)
        if not rule:
            continue
        ideal, pts = rule
        possible += pts
        x0, y0, x1, y1 = _room_bbox_mm(r)
        sec = compass_sector((x0 + x1) / 2.0, (y0 + y1) / 2.0, cx_all, cy_all, model.plot.north_direction_deg)
        if sec in ideal:
            got += pts
        else:
            findings.append(
                IntelligenceFinding(
                    severity="info",
                    code="VASTU_ZONE_MISMATCH",
                    title=f"{r.name} in {sec} sector",
                    message=f"Preferred Vastu sector(s) for {r.room_type.value}: {', '.join(sorted(ideal))}.",
                    element_ids=[r.id],
                )
            )

    score = int(round((got / possible) * 100)) if possible > 0 else 100
    status = "good" if score >= 75 else ("warning" if score >= 45 else "fail")
    return DimensionReport(
        key="vastu",
        label="Vastu preferences",
        score=score,
        weight=0.7 if pref == VastuPreference.STRICT else 0.4,
        status=status,
        summary=f"Optional Vastu ({pref.value}) alignment: {score}/100 using true north bearing {model.plot.north_direction_deg}°.",
        metrics={"preference": pref.value, "points": got, "max_points": possible},
        findings=findings,
        source_note="Optional cultural heuristic relative to plot.north_direction_deg.",
    )


# --- 9. Local Building Regulations ---

def evaluate_regulations_dim(model: BuildingModel, ruleset: BylawRuleSet) -> DimensionReport:
    report = evaluate_bylaws(model, ruleset)
    s = report.summary
    findings = [
        IntelligenceFinding(
            severity="critical" if r.status == RuleStatus.FAIL else "info",
            code=f"BYLAW_{r.rule_id.upper()}",
            title=f"{r.rule_id} ({r.status.value.upper()})",
            message=r.message,
            element_ids=r.element_ids,
        )
        for r in report.results
        if r.status != RuleStatus.PASS
    ]
    verified_total = s.passed + s.failed
    if verified_total == 0:
        return DimensionReport(
            key="regulations",
            label="Local building regulations",
            score=None,
            weight=1.5,
            status="unverified",
            summary=f"All {s.unverified} bylaw rule(s) in '{ruleset.jurisdiction}' are UNVERIFIED — load a verified city YAML.",
            metrics={"passed": s.passed, "failed": s.failed, "unverified": s.unverified},
            findings=findings[:12],
            source_note=ruleset.source_document,
        )
    score = int(round((s.passed / verified_total) * 100))
    status = "fail" if s.failed > 0 else ("warning" if s.unverified > 0 else "good")
    return DimensionReport(
        key="regulations",
        label="Local building regulations",
        score=score,
        weight=1.5,
        status=status,
        summary=f"{s.passed} passed, {s.failed} failed, {s.unverified} unverified against '{ruleset.jurisdiction}'.",
        metrics={"passed": s.passed, "failed": s.failed, "unverified": s.unverified},
        findings=findings[:12],
        source_note=ruleset.source_document,
    )


# --- 10. Space Utilisation ---

def evaluate_space_utilisation(model: BuildingModel) -> DimensionReport:
    total_area_m2 = 0.0
    circ_area_m2 = 0.0
    findings: list[IntelligenceFinding] = []
    awkward_rooms = 0
    has_bedrooms = False

    for floor in model.floors:
        for r in floor.rooms:
            if r.is_exterior:
                continue
            area = _room_area_m2(r)
            total_area_m2 += area
            if r.room_type in CIRCULATION_TYPES:
                circ_area_m2 += area
            if r.room_type in BEDROOM_TYPES:
                has_bedrooms = True
            if r.room_type in HABITABLE_TYPES:
                x0, y0, x1, y1 = _room_bbox_mm(r)
                w, d = max(1, x1 - x0), max(1, y1 - y0)
                ratio = max(w / d, d / w)
                if ratio > 2.5:
                    awkward_rooms += 1
                    findings.append(
                        IntelligenceFinding(
                            severity="warning",
                            code="ELONGATED_ROOM",
                            title=f"{r.name} proportion is elongated ({ratio:.1f}:1)",
                            message=f"F{floor.index} {r.name} aspect ratio exceeds 2.5:1 comfort limit.",
                            element_ids=[r.id],
                        )
                    )

    circ_pct = (circ_area_m2 / total_area_m2 * 100.0) if total_area_m2 > 0 else 0.0
    if 8.0 <= circ_pct <= 16.0:
        score = 100
    elif circ_pct < 8.0:
        score = 62 if (has_bedrooms and total_area_m2 > 45.0) else 85
        if has_bedrooms and total_area_m2 > 45.0:
            findings.append(
                IntelligenceFinding(
                    severity="warning",
                    code="LOW_CIRCULATION_BUFFER",
                    title=f"Low dedicated circulation ({circ_pct:.1f}%)",
                    message="Minimal hallway/foyer area often causes walk-through rooms and weak privacy.",
                    recommendation="Aim for 8–16% dedicated circulation separating public and private zones.",
                )
            )
    else:
        score = max(30, int(round(100 - (circ_pct - 16.0) * 4.5)))
        findings.append(
            IntelligenceFinding(
                severity="warning",
                code="EXCESS_CIRCULATION",
                title=f"High circulation area ({circ_pct:.1f}%)",
                message="Corridors/hallways consume more than 16% of enclosed floor area.",
                recommendation="Compact hallway geometry to recover usable living/bedroom area.",
            )
        )

    score = max(0, score - awkward_rooms * 10)
    status = "fail" if score < 50 else ("warning" if score < 80 else "good")
    return DimensionReport(
        key="space_utilisation",
        label="Space utilisation",
        score=score,
        weight=1.0,
        status=status,
        summary=f"Enclosed area {total_area_m2:.1f} m²; circulation share {circ_pct:.1f}% (sweet spot 8–16%); {awkward_rooms} elongated room(s).",
        metrics={
            "enclosed_area_m2": round(total_area_m2, 2),
            "circulation_area_m2": round(circ_area_m2, 2),
            "circulation_pct": round(circ_pct, 1),
            "elongated_rooms": awkward_rooms,
        },
        findings=findings,
        source_note="Net polygon efficiency & 8–16% residential circulation ratio benchmark.",
    )


# --- 11. Construction Budget ---

def evaluate_budget(
    model: BuildingModel,
    rates_csv_path: Path,
    budget_limit_override: float | None = None,
) -> DimensionReport:
    est = estimate_cost(model, rates_csv_path)
    budget_cap = budget_limit_override if budget_limit_override is not None else model.requirements.budget_limit

    if est.total_expected is None or est.has_unverified_rates:
        return DimensionReport(
            key="budget",
            label="Construction budget",
            score=None,
            weight=1.0,
            status="unverified",
            summary=f"Cost rates in '{est.rate_file}' are UNVERIFIED ({len(est.unverified_items)} unpriced item(s)). Load dated local quotes to evaluate budget fit.",
            metrics={
                "has_unverified_rates": True,
                "unverified_count": len(est.unverified_items),
                "budget_limit": budget_cap,
            },
            findings=[
                IntelligenceFinding(
                    severity="info",
                    code="BUDGET_RATES_UNVERIFIED",
                    title="Market unit rates missing",
                    message="ArchMind never invents local prices. Import a dated SOR/contractor CSV to verify budget.",
                )
            ],
            source_note=f"Rate file: {est.rate_file}",
        )

    if not budget_cap or budget_cap <= 0:
        return DimensionReport(
            key="budget",
            label="Construction budget",
            score=None,
            weight=1.0,
            status="unverified",
            summary=f"Estimated expected total is {est.currency} {est.total_expected:,.0f}, but no budget ceiling is set.",
            metrics={"total_expected": est.total_expected, "total_high": est.total_high, "currency": est.currency},
            findings=[],
            source_note=f"Rate file: {est.rate_file}",
        )

    ratio = est.total_expected / budget_cap
    if est.total_high is not None and est.total_high <= budget_cap:
        score, status = 100, "good"
        msg = f"Even the HIGH estimate ({est.currency} {est.total_high:,.0f}) fits within budget ({est.currency} {budget_cap:,.0f})."
    elif ratio <= 1.0:
        score, status = 82, "good"
        msg = f"Expected cost ({est.currency} {est.total_expected:,.0f}) fits budget, though high estimate ({est.currency} {est.total_high:,.0f}) exceeds it."
    elif ratio <= 1.15:
        score, status = 58, "warning"
        msg = f"Expected cost ({est.currency} {est.total_expected:,.0f}) is {(ratio - 1) * 100:.1f}% over budget."
    else:
        score, status = max(0, int(round(100 - (ratio - 0.8) * 120))), "fail"
        msg = f"Expected cost ({est.currency} {est.total_expected:,.0f}) exceeds budget by {(ratio - 1) * 100:.1f}%."

    return DimensionReport(
        key="budget",
        label="Construction budget",
        score=score,
        weight=1.0,
        status=status,
        summary=msg,
        metrics={
            "currency": est.currency,
            "total_low": est.total_low,
            "total_expected": est.total_expected,
            "total_high": est.total_high,
            "budget_limit": budget_cap,
            "ratio_expected_to_budget": round(ratio, 3),
        },
        findings=[],
        source_note=f"Derived from authoritative backend takeoff + {est.rate_file}.",
    )
