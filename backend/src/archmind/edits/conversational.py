"""Multi-constraint conversational edit proposal engine.

Parses multi-clause requests such as:
    "Increase the master bedroom by 20%, move the kitchen towards the southeast,
     keep the staircase unchanged and maintain my ₹45 lakh budget."

Key guarantees:
- Strictly deterministic: never lets an LLM invent raw geometry.
- Identifies direct contradictions, lock collisions, envelope limits, bylaw failures,
  and budget overruns before anything is applied.
- Preserves locked rooms and staircase geometry (verified byte-for-byte on polygons & stairs).
- Computes authoritative before/after cost & quantity differences using the CSV rate file
  so the user reviews the full cost delta BEFORE accepting changes.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import Field

from archmind.cost.estimator import estimate_cost
from archmind.cost.schemas import CostEstimate
from archmind.edits.applier import (
    _move_horizontal_line_on_floor,
    _move_vertical_line_on_floor,
    _room_bbox,
    apply_command_to_model,
)
from archmind.edits.parser import (
    ROOM_ALIASES,
    RuleBasedEditParser,
    _extract_floor_index,
    _find_rooms_mentioned,
)
from archmind.edits.schemas import ChangeDiff, CostDelta, RuleDelta
from archmind.edits.session import VersionSnapshot, _compute_diff, _is_rule_worse
from archmind.models.building import BuildingModel, Floor, ModelVersion, Room, Stair
from archmind.models.common import Point2D, RoomType, StrictBaseModel
from archmind.rules.engine import evaluate_bylaws
from archmind.rules.schemas import BylawRuleSet, RuleEvaluationReport
from archmind.validation.validator import ValidationResult, get_buildable_polygon, validate_building_model

CompassDir = Literal[
    "north",
    "south",
    "east",
    "west",
    "northeast",
    "northwest",
    "southeast",
    "southwest",
]


class ClauseIntent(StrictBaseModel):
    raw_clause: str
    kind: Literal["scale_area", "resize_linear", "move_direction", "lock_room", "budget_cap", "unsupported"]
    room_type: RoomType | None = None
    room_id: str | None = None
    floor_index: int | None = None
    percent_change: float | None = None
    target_direction: CompassDir | None = None
    budget_limit_inr: float | None = None
    summary: str


class ConflictItem(StrictBaseModel):
    code: str
    severity: Literal["critical", "warning", "info"]
    message: str
    resolution_hint: str | None = None


class EditProposalRequest(StrictBaseModel):
    model: BuildingModel
    message: str = Field(min_length=1, max_length=2000)
    locked_room_ids: list[str] = Field(default_factory=list)
    budget_limit_inr: float | None = Field(default=None, gt=0.0)
    rates_csv_text: str | None = None


class EditProposalResponse(StrictBaseModel):
    proposal_id: str
    status: Literal["ready", "ready_with_conflicts", "blocked", "ambiguous", "unsupported"]
    original_message: str
    parsed_clauses: list[ClauseIntent]
    locked_room_ids: list[str]
    staircase_locked: bool = False
    preserved_locked_rooms: list[str]
    conflicts: list[ConflictItem]
    geometry_changes: list[str]
    rule_changes: list[RuleDelta]
    cost_before: CostEstimate | None = None
    cost_after: CostEstimate | None = None
    cost_diff: ChangeDiff | None = None
    budget_limit_inr: float | None = None
    budget_status: Literal["within_budget", "exceeds_budget", "unverified", "not_set"] = "not_set"
    budget_delta_inr: float | None = None
    proposed_model: BuildingModel | None = None
    can_accept: bool
    summary: str


class AcceptProposalRequest(StrictBaseModel):
    proposed_model: BuildingModel
    summary: str = Field(min_length=1, max_length=500)
    original_message: str | None = None


_CLAUSE_SPLIT_RE = re.compile(
    r"(?:,|;|\n|\b(?:and|while|but|also)\b(?=\s*(?:please\s+)?(?:increase|enlarge|expand|grow|make|reduce|shrink|decrease|move|shift|relocate|place|put|keep|lock|freeze|preserve|don'?t|do\s+not|maintain|stay|limit|cap|within|under|swap|add|remove|resize|widen|narrow|extend|shorten)\b))",
    re.IGNORECASE,
)

_PERCENT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|percent|per\s*cent)", re.IGNORECASE)
_BUDGET_LAKH_RE = re.compile(r"(?:₹|rs\.?|inr)?\s*(\d+(?:\.\d+)?)\s*(?:lakh|lakhs|lac|lacs|l)\b", re.IGNORECASE)
_BUDGET_CRORE_RE = re.compile(r"(?:₹|rs\.?|inr)?\s*(\d+(?:\.\d+)?)\s*(?:crore|crores|cr)\b", re.IGNORECASE)
_BUDGET_RAW_RE = re.compile(r"(?:₹|rs\.?|inr)\s*(\d[\d,]{4,})", re.IGNORECASE)

_DIR_MAP: dict[str, CompassDir] = {
    "north-east": "northeast",
    "north east": "northeast",
    "northeast": "northeast",
    "ne": "northeast",
    "north-west": "northwest",
    "north west": "northwest",
    "northwest": "northwest",
    "nw": "northwest",
    "south-east": "southeast",
    "south east": "southeast",
    "southeast": "southeast",
    "se": "southeast",
    "south-west": "southwest",
    "south west": "southwest",
    "southwest": "southwest",
    "sw": "southwest",
    "north": "north",
    "south": "south",
    "east": "east",
    "west": "west",
}
_DIR_RE = re.compile(
    r"\b(north[-\s]?east|north[-\s]?west|south[-\s]?east|south[-\s]?west|northeast|northwest|southeast|southwest|north|south|east|west)\b",
    re.IGNORECASE,
)


def _format_inr(amount: float) -> str:
    if abs(amount) >= 100_000:
        return f"₹{amount / 100_000:.2f} lakh"
    return f"₹{amount:,.0f}"


def _extract_budget_inr(clause: str) -> float | None:
    m_cr = _BUDGET_CRORE_RE.search(clause)
    if m_cr:
        return float(m_cr.group(1)) * 10_000_000.0
    m_lk = _BUDGET_LAKH_RE.search(clause)
    if m_lk:
        return float(m_lk.group(1)) * 100_000.0
    m_raw = _BUDGET_RAW_RE.search(clause)
    if m_raw:
        return float(m_raw.group(1).replace(",", ""))
    return None


def _split_clauses(message: str) -> list[str]:
    parts = [p.strip(" .") for p in _CLAUSE_SPLIT_RE.split(message.strip())]
    return [p for p in parts if p]


def _parse_clause(raw: str) -> ClauseIntent:
    low = raw.lower()
    floor_idx = _extract_floor_index(low)
    rooms = _find_rooms_mentioned(low)
    rtype = rooms[0][1] if rooms else None

    # 1. Budget cap constraint
    if any(k in low for k in ("budget", "₹", "lakh", "crore", "rs.", "inr", "cost under", "within rs", "spend")):
        val = _extract_budget_inr(raw)
        if val is not None:
            return ClauseIntent(
                raw_clause=raw,
                kind="budget_cap",
                budget_limit_inr=val,
                summary=f"Maintain budget cap ≤ {_format_inr(val)}",
            )

    # 2. Lock / keep unchanged constraint
    if any(k in low for k in ("unchanged", "don't change", "do not change", "dont change", "keep ", "lock ", "freeze ", "preserve ", "untouched", "fixed")):
        if rtype is not None or "stair" in low:
            target_rt = RoomType.STAIRCASE if "stair" in low else rtype
            return ClauseIntent(
                raw_clause=raw,
                kind="lock_room",
                room_type=target_rt,
                floor_index=floor_idx,
                summary=f"Keep {(target_rt.value if target_rt else 'room').replace('_', ' ')} unchanged (locked)",
            )

    # 3. Area percentage scaling ("increase master bedroom by 20%")
    pct_match = _PERCENT_RE.search(low)
    if pct_match and rtype is not None:
        pct = float(pct_match.group(1))
        if any(k in low for k in ("reduce", "decrease", "shrink", "smaller", "cut")):
            pct = -pct
        return ClauseIntent(
            raw_clause=raw,
            kind="scale_area",
            room_type=rtype,
            floor_index=floor_idx,
            percent_change=pct,
            summary=f"{'Increase' if pct >= 0 else 'Decrease'} {rtype.value.replace('_', ' ')} area by {abs(pct):g}%",
        )

    # 4. Move / relocate towards a compass direction ("move the kitchen towards the southeast")
    if any(k in low for k in ("move", "shift", "relocate", "place", "put")):
        dm = _DIR_RE.search(low)
        if dm and rtype is not None:
            dkey = _DIR_MAP[dm.group(1).lower()]
            return ClauseIntent(
                raw_clause=raw,
                kind="move_direction",
                room_type=rtype,
                floor_index=floor_idx,
                target_direction=dkey,
                summary=f"Move {rtype.value.replace('_', ' ')} towards the {dkey}",
            )

    # 5. Fallback to single-command RuleBasedEditParser for linear resizes, doors, windows, walls, etc.
    single = RuleBasedEditParser().parse(raw)
    if single.status == "parsed" and single.command is not None:
        return ClauseIntent(
            raw_clause=raw,
            kind="resize_linear",
            room_type=getattr(single.command, "room_type", rtype),
            floor_index=getattr(single.command, "floor_index", floor_idx),
            summary=single.message,
        )

    return ClauseIntent(
        raw_clause=raw,
        kind="unsupported",
        room_type=rtype,
        floor_index=floor_idx,
        summary=f"Unrecognized constraint: '{raw}'",
    )


def _clamp_openings_to_walls(floor: Floor) -> None:
    """Keep door and window offsets safely inside updated wall spans after resizing."""
    wall_len = {}
    for w in floor.walls:
        wall_len[w.id] = int(round(math.hypot(w.end.x - w.start.x, w.end.y - w.start.y)))
    for d in floor.doors:
        L = wall_len.get(d.wall_id)
        if L is not None and d.offset_mm + d.width_mm > L:
            d.offset_mm = max(0, L - d.width_mm)
    for win in floor.windows:
        L = wall_len.get(win.wall_id)
        if L is not None and win.offset_mm + win.width_mm > L:
            win.offset_mm = max(0, L - win.width_mm)


def _clamp_furniture_into_rooms(floor: Floor) -> None:
    """Nudge furniture centers gently inside resized rooms if an outer wall shifted inward."""
    room_map = {r.id: r for r in floor.rooms}
    for fu in floor.furniture:
        r = room_map.get(fu.room_id)
        if r is None:
            continue
        x0, y0, x1, y1 = _room_bbox(r)
        hw = fu.width_mm // 2
        hd = fu.depth_mm // 2
        if fu.rotation_deg % 180 == 90:
            hw, hd = hd, hw
        cx = min(max(fu.position.x, x0 + hw + 20), max(x0 + hw + 20, x1 - hw - 20))
        cy = min(max(fu.position.y, y0 + hd + 20), max(y0 + hd + 20, y1 - hd - 20))
        if (x1 - x0) >= 2 * hw + 40 and (y1 - y0) >= 2 * hd + 40:
            fu.position = Point2D(x=cx, y=cy)


def _snapshot_room_polys(model: BuildingModel, room_ids: set[str]) -> dict[str, list[tuple[int, int]]]:
    snap: dict[str, list[tuple[int, int]]] = {}
    for f in model.floors:
        for r in f.rooms:
            if r.id in room_ids:
                snap[r.id] = [(p.x, p.y) for p in r.polygon]
    return snap


def _snapshot_stairs(model: BuildingModel) -> list[tuple[str, int, int, int, int, list[tuple[int, int]]]]:
    return [
        (s.id, s.width_mm, s.riser_count, s.riser_height_mm, s.tread_depth_mm, [(p.x, p.y) for p in s.footprint])
        for s in model.stairs
    ]


def _locks_preserved(
    model: BuildingModel,
    room_snap: dict[str, list[tuple[int, int]]],
    stair_snap: list[tuple[str, int, int, int, int, list[tuple[int, int]]]],
    staircase_locked: bool,
) -> tuple[bool, list[str]]:
    curr_rooms = _snapshot_room_polys(model, set(room_snap.keys()))
    violated: list[str] = []
    for rid, poly in room_snap.items():
        if curr_rooms.get(rid) != poly:
            violated.append(rid)
    if staircase_locked and _snapshot_stairs(model) != stair_snap:
        violated.append("stairs")
    return len(violated) == 0, violated


def _target_corner(dir_key: CompassDir, bx0: int, by0: int, bx1: int, by1: int) -> tuple[float, float]:
    mx = (bx0 + bx1) / 2.0
    my = (by0 + by1) / 2.0
    return {
        "north": (mx, float(by1)),
        "south": (mx, float(by0)),
        "east": (float(bx1), my),
        "west": (float(bx0), my),
        "northeast": (float(bx1), float(by1)),
        "northwest": (float(bx0), float(by1)),
        "southeast": (float(bx1), float(by0)),
        "southwest": (float(bx0), float(by0)),
    }[dir_key]


def _find_best_room_for_intent(
    model: BuildingModel,
    room_type: RoomType,
    floor_index: int | None,
) -> tuple[Floor, Room] | None:
    hits: list[tuple[Floor, Room]] = []
    for f in sorted(model.floors, key=lambda fl: fl.index):
        if floor_index is not None and f.index != floor_index:
            continue
        for r in f.rooms:
            if r.room_type == room_type:
                hits.append((f, r))
    if hits:
        return hits[0]
    # Fallback: master_bedroom requested on a home with regular bedroom
    if room_type == RoomType.MASTER_BEDROOM:
        for f in sorted(model.floors, key=lambda fl: fl.index):
            if floor_index is not None and f.index != floor_index:
                continue
            beds = [r for r in f.rooms if r.room_type == RoomType.BEDROOM]
            if beds:
                largest = max(beds, key=lambda rr: (_room_bbox(rr)[2] - _room_bbox(rr)[0]) * (_room_bbox(rr)[3] - _room_bbox(rr)[1]))
                return (f, largest)
    return None


def _try_scale_room(
    base_model: BuildingModel,
    room_id: str,
    floor_index: int,
    pct_change: float,
    locked_room_snap: dict[str, list[tuple[int, int]]],
    stair_snap: list[tuple[str, int, int, int, int, list[tuple[int, int]]]],
    staircase_locked: bool,
) -> tuple[BuildingModel, float, str | None]:
    """Scale room area trying multiple edge shifts (and partial fractions) while keeping locks intact."""
    orig_floor = next(f for f in base_model.floors if f.index == floor_index)
    orig_room = next(r for r in orig_floor.rooms if r.id == room_id)
    ox0, oy0, ox1, oy1 = _room_bbox(orig_room)
    ow = max(1, ox1 - ox0)
    od = max(1, oy1 - oy0)
    orig_area = ow * od
    target_factor = max(0.5, 1.0 + pct_change / 100.0)
    target_area = orig_area * target_factor

    # Test full requested % first, then step down to partial feasible sizes if blocked
    scales = [1.0, 0.75, 0.5, 0.35] if pct_change > 0 else [1.0, 0.75, 0.5]
    best_model: BuildingModel | None = None
    best_pct = 0.0
    best_note: str | None = None

    for s in scales:
        eff_factor = 1.0 + (pct_change * s) / 100.0
        dw_total = int(round((ow * (eff_factor - 1.0)) / 100.0) * 100)
        dd_total = int(round((od * (eff_factor - 1.0)) / 100.0) * 100)
        half_w = int(round((ow * (math.sqrt(max(0.25, eff_factor)) - 1.0)) / 100.0) * 100)
        half_d = int(round((od * (math.sqrt(max(0.25, eff_factor)) - 1.0)) / 100.0) * 100)

        strategies: list[tuple[str, list[tuple[str, int]]]] = [
            ("east wall", [("east", dw_total)]),
            ("west wall", [("west", dw_total)]),
            ("north wall", [("north", dd_total)]),
            ("south wall", [("south", dd_total)]),
            ("east + north walls", [("east", half_w), ("north", half_d)]),
            ("west + north walls", [("west", half_w), ("north", half_d)]),
            ("east + south walls", [("east", half_w), ("south", half_d)]),
            ("west + south walls", [("west", half_w), ("south", half_d)]),
        ]

        for label, moves in strategies:
            if all(d == 0 for _, d in moves):
                continue
            cand = base_model.model_copy(deep=True)
            cf = next(f for f in cand.floors if f.index == floor_index)
            cr = next(r for r in cf.rooms if r.id == room_id)
            for edge, delta in moves:
                if delta == 0:
                    continue
                x0, y0, x1, y1 = _room_bbox(cr)
                if edge == "east":
                    _move_vertical_line_on_floor(cf, x1, delta, cr)
                elif edge == "west":
                    _move_vertical_line_on_floor(cf, x0, -delta, cr)
                elif edge == "north":
                    _move_horizontal_line_on_floor(cf, y1, delta, cr)
                elif edge == "south":
                    _move_horizontal_line_on_floor(cf, y0, -delta, cr)
            _clamp_openings_to_walls(cf)
            _clamp_furniture_into_rooms(cf)

            ok_locks, _ = _locks_preserved(cand, locked_room_snap, stair_snap, staircase_locked)
            if not ok_locks:
                continue
            val = validate_building_model(cand)
            if not val.is_valid:
                continue
            nx0, ny0, nx1, ny1 = _room_bbox(cr)
            achieved_pct = round((((nx1 - nx0) * (ny1 - ny0)) / orig_area - 1.0) * 100.0, 1)
            if (pct_change > 0 and achieved_pct > best_pct + 0.5) or (
                pct_change < 0 and (best_model is None or abs(achieved_pct - pct_change) < abs(best_pct - pct_change))
            ):
                best_model = cand
                best_pct = achieved_pct
                best_note = (
                    f"Resized '{orig_room.name}' ({orig_room.id}) from "
                    f"{orig_area / 1e6:.2f} m² to {((nx1 - nx0) * (ny1 - ny0)) / 1e6:.2f} m² "
                    f"({achieved_pct:+.1f}% vs {pct_change:+.0f}% requested) by shifting {label}."
                )
        if best_model is not None and abs(best_pct - pct_change) <= 3.5:
            break

    if best_model is None:
        return base_model, 0.0, None
    return best_model, best_pct, best_note


def _try_move_direction(
    base_model: BuildingModel,
    room_id: str,
    floor_index: int,
    direction: CompassDir,
    locked_room_ids: set[str],
    locked_room_snap: dict[str, list[tuple[int, int]]],
    stair_snap: list[tuple[str, int, int, int, int, list[tuple[int, int]]]],
    staircase_locked: bool,
) -> tuple[BuildingModel, bool, str]:
    """Relocate a room toward the requested compass corner by swapping with the best unlocked zone."""
    floor = next(f for f in base_model.floors if f.index == floor_index)
    target = next(r for r in floor.rooms if r.id == room_id)
    bp, _ = get_buildable_polygon(base_model)
    if bp:
        xs = [int(p[0]) for p in bp]
        ys = [int(p[1]) for p in bp]
        bx0, by0, bx1, by1 = min(xs), min(ys), max(xs), max(ys)
    else:
        bx0, by0, bx1, by1 = 0, 0, base_model.plot.width_mm, base_model.plot.depth_mm
    tx, ty = _target_corner(direction, bx0, by0, bx1, by1)

    def dist(r: Room) -> float:
        x0, y0, x1, y1 = _room_bbox(r)
        return math.hypot((x0 + x1) / 2.0 - tx, (y0 + y1) / 2.0 - ty)

    cur_dist = dist(target)
    disallowed_types = {RoomType.STAIRCASE, RoomType.BATHROOM, RoomType.TOILET, RoomType.BALCONY, RoomType.PARKING, RoomType.CORRIDOR, RoomType.HALLWAY}
    candidates = [
        r for r in floor.rooms
        if r.id != target.id
        and r.id not in locked_room_ids
        and not r.is_exterior
        and r.room_type not in disallowed_types
        and dist(r) < cur_dist - 400.0
    ]
    candidates.sort(key=dist)

    if not candidates:
        locked_closer = [
            r for r in floor.rooms
            if r.id != target.id and (r.id in locked_room_ids or r.room_type == RoomType.STAIRCASE) and dist(r) < cur_dist - 400.0
        ]
        if locked_closer:
            names = ", ".join(r.name for r in locked_closer[:2])
            return (
                base_model,
                False,
                f"Cannot move '{target.name}' further {direction} because locked space ({names}) occupies that corner.",
            )
        return (
            base_model,
            False,
            f"'{target.name}' is already positioned as close to the {direction} as possible among unlocked interior rooms.",
        )

    for swap_r in candidates:
        cand = base_model.model_copy(deep=True)
        cf = next(f for f in cand.floors if f.index == floor_index)
        ra = next(r for r in cf.rooms if r.id == target.id)
        rb = next(r for r in cf.rooms if r.id == swap_r.id)
        ra_old_name, rb_old_name = ra.name, rb.name
        ra.name, rb.name = rb.name, ra.name
        ra.room_type, rb.room_type = rb.room_type, ra.room_type
        # Clear loose furniture in the two swapped zones so a bed does not remain inside a kitchen zone
        cf.furniture = [fu for fu in cf.furniture if fu.room_id not in (ra.id, rb.id)]
        ok_locks, _ = _locks_preserved(cand, locked_room_snap, stair_snap, staircase_locked)
        if not ok_locks:
            continue
        if validate_building_model(cand).is_valid:
            return (
                cand,
                True,
                f"Swapped '{ra_old_name}' ({ra.id}) with '{rb_old_name}' ({rb.id}) to place {ra_old_name} closer to the {direction} corner (cleared swapped-zone furniture for re-furnishing).",
            )

    return (
        base_model,
        False,
        f"No valid unlocked room swap moves '{target.name}' closer to the {direction} without breaking door/privacy rules.",
    )


def propose_conversational_edit(
    req: EditProposalRequest,
    ruleset: BylawRuleSet | None = None,
    rates_csv_path: str | Path | None = None,
) -> EditProposalResponse:
    """Parse multi-constraint conversational edits, detect conflicts, preserve locks, and preview cost delta."""
    base_model = req.model.model_copy(deep=True)
    clauses = [_parse_clause(c) for c in _split_clauses(req.message)]
    if not clauses:
        return EditProposalResponse(
            proposal_id=f"prop_{uuid4().hex[:8]}",
            status="unsupported",
            original_message=req.message,
            parsed_clauses=[],
            locked_room_ids=list(req.locked_room_ids),
            preserved_locked_rooms=[],
            conflicts=[ConflictItem(code="EMPTY_MESSAGE", severity="critical", message="No edit instruction found.")],
            geometry_changes=[],
            rule_changes=[],
            budget_limit_inr=req.budget_limit_inr,
            can_accept=False,
            summary="No actionable clauses detected.",
        )

    conflicts: list[ConflictItem] = []
    geometry_changes: list[str] = []

    # 1. Resolve locked rooms & staircase lock
    locked_room_ids: set[str] = set(req.locked_room_ids)
    staircase_locked = False
    for c in clauses:
        if c.kind == "lock_room":
            if c.room_type == RoomType.STAIRCASE:
                staircase_locked = True
                for f in base_model.floors:
                    for r in f.rooms:
                        if r.room_type == RoomType.STAIRCASE:
                            locked_room_ids.add(r.id)
            elif c.room_type is not None:
                hit = _find_best_room_for_intent(base_model, c.room_type, c.floor_index)
                if hit is not None:
                    locked_room_ids.add(hit[1].id)

    # Check direct clause contradictions before mutating
    budget_limit = req.budget_limit_inr
    for c in clauses:
        if c.kind == "budget_cap" and c.budget_limit_inr is not None:
            if budget_limit is not None and abs(budget_limit - c.budget_limit_inr) > 1000:
                conflicts.append(
                    ConflictItem(
                        code="CONFLICTING_BUDGET",
                        severity="warning",
                        message=f"Multiple budget caps mentioned ({_format_inr(budget_limit)} vs {_format_inr(c.budget_limit_inr)}); using the stricter cap.",
                        resolution_hint="State one budget cap to avoid ambiguity.",
                    )
                )
                budget_limit = min(budget_limit, c.budget_limit_inr)
            else:
                budget_limit = c.budget_limit_inr

    scale_signs: dict[RoomType, set[int]] = {}
    move_dirs: dict[RoomType, set[CompassDir]] = {}
    for c in clauses:
        if c.kind in ("scale_area", "move_direction", "resize_linear") and c.room_type is not None:
            hit = _find_best_room_for_intent(base_model, c.room_type, c.floor_index)
            if hit is not None and hit[1].id in locked_room_ids:
                conflicts.append(
                    ConflictItem(
                        code="LOCKED_ROOM_CONFLICT",
                        severity="critical",
                        message=f"Conflict: '{hit[1].name}' is locked/unchanged, yet the request also asks to modify it ({c.raw_clause}).",
                        resolution_hint=f"Unlock '{hit[1].name}' or remove the contradictory instruction.",
                    )
                )
        if c.kind == "scale_area" and c.room_type is not None and c.percent_change:
            scale_signs.setdefault(c.room_type, set()).add(1 if c.percent_change > 0 else -1)
        if c.kind == "move_direction" and c.room_type is not None and c.target_direction:
            move_dirs.setdefault(c.room_type, set()).add(c.target_direction)

    for rt, signs in scale_signs.items():
        if len(signs) > 1:
            conflicts.append(
                ConflictItem(
                    code="CONTRADICTORY_RESIZE",
                    severity="critical",
                    message=f"Contradictory resize instructions for {rt.value.replace('_', ' ')} (both increase and decrease requested).",
                )
            )
    for rt, dirs in move_dirs.items():
        if len(dirs) > 1:
            conflicts.append(
                ConflictItem(
                    code="CONTRADICTORY_DIRECTION",
                    severity="critical",
                    message=f"Contradictory target directions for {rt.value.replace('_', ' ')}: {', '.join(sorted(dirs))}.",
                )
            )

    locked_room_snap = _snapshot_room_polys(base_model, locked_room_ids)
    stair_snap = _snapshot_stairs(base_model)

    # 2. Compute baseline validation, rules, and authoritative CSV cost
    base_val = validate_building_model(base_model)
    base_rules = evaluate_bylaws(base_model, ruleset) if ruleset is not None else None
    base_cost = estimate_cost(base_model, rates_csv_path) if rates_csv_path is not None else None

    if base_model.plot.north_direction_deg % 360 != 0 and any(c.kind == "move_direction" for c in clauses):
        conflicts.append(
            ConflictItem(
                code="PLOT_ORIENTATION_NOTE",
                severity="info",
                message=f"Directions evaluated in plot-local NSEW frame (north_direction_deg={base_model.plot.north_direction_deg}°). Verify compass rotation against surveyed north arrow.",
            )
        )

    # 3. Apply each geometry clause sequentially while strictly preserving locks
    candidate = base_model.model_copy(deep=True)
    for c in clauses:
        if c.kind == "unsupported":
            conflicts.append(
                ConflictItem(
                    code="UNSUPPORTED_CLAUSE",
                    severity="warning",
                    message=c.summary,
                    resolution_hint="Rephrase with a room name, % or mm/ft dimension, compass direction, lock, or budget cap.",
                )
            )
            continue
        if c.kind in ("lock_room", "budget_cap"):
            continue
        if c.kind == "scale_area" and c.room_type is not None and c.percent_change is not None:
            hit = _find_best_room_for_intent(candidate, c.room_type, c.floor_index)
            if hit is None:
                conflicts.append(
                    ConflictItem(
                        code="ROOM_NOT_FOUND",
                        severity="warning",
                        message=f"No {c.room_type.value.replace('_', ' ')} found to resize.",
                    )
                )
                continue
            fl, rm = hit
            if rm.id in locked_room_ids:
                continue
            next_cand, achieved_pct, note = _try_scale_room(
                candidate, rm.id, fl.index, c.percent_change, locked_room_snap, stair_snap, staircase_locked
            )
            if note is None:
                conflicts.append(
                    ConflictItem(
                        code="BUILD_ENVELOPE_OR_LOCK_BLOCK",
                        severity="warning",
                        message=f"Could not resize '{rm.name}' by {c.percent_change:+.0f}% without violating setbacks, overlaps, or locked spaces.",
                        resolution_hint="Try a smaller percentage, reduce an adjacent room first, or relax a lock.",
                    )
                )
            else:
                candidate = next_cand
                geometry_changes.append(note)
                if abs(achieved_pct - c.percent_change) > 3.5:
                    conflicts.append(
                        ConflictItem(
                            code="PARTIAL_SCALE",
                            severity="warning",
                            message=f"'{rm.name}' could only be scaled {achieved_pct:+.1f}% (requested {c.percent_change:+.0f}%) while keeping locked rooms and setbacks intact.",
                            resolution_hint="Relax setback/lock or swap room with a larger zone to achieve full requested increase.",
                        )
                    )
        elif c.kind == "move_direction" and c.room_type is not None and c.target_direction is not None:
            hit = _find_best_room_for_intent(candidate, c.room_type, c.floor_index)
            if hit is None:
                conflicts.append(
                    ConflictItem(
                        code="ROOM_NOT_FOUND",
                        severity="warning",
                        message=f"No {c.room_type.value.replace('_', ' ')} found to move.",
                    )
                )
                continue
            fl, rm = hit
            if rm.id in locked_room_ids:
                continue
            next_cand, moved, msg = _try_move_direction(
                candidate, rm.id, fl.index, c.target_direction, locked_room_ids, locked_room_snap, stair_snap, staircase_locked
            )
            if moved:
                candidate = next_cand
                geometry_changes.append(msg)
            else:
                conflicts.append(
                    ConflictItem(
                        code="DIRECTIONAL_MOVE_CONFLICT",
                        severity="warning",
                        message=msg,
                        resolution_hint="Unlock the obstructing corner room or regenerate full layout with CP-SAT solver.",
                    )
                )
        elif c.kind == "resize_linear":
            parsed = RuleBasedEditParser().parse(c.raw_clause)
            if parsed.status == "parsed" and parsed.command is not None:
                applied = apply_command_to_model(candidate, parsed.command)
                if applied.status == "ok" and applied.model is not None:
                    ok_l, violated = _locks_preserved(applied.model, locked_room_snap, stair_snap, staircase_locked)
                    if not ok_l:
                        conflicts.append(
                            ConflictItem(
                                code="LOCKED_ROOM_CONFLICT",
                                severity="critical",
                                message=f"Skipped '{c.raw_clause}' because it would alter locked space(s): {', '.join(violated)}.",
                            )
                        )
                    elif not validate_building_model(applied.model).is_valid:
                        conflicts.append(
                            ConflictItem(
                                code="VALIDATION_ISSUE",
                                severity="warning",
                                message=f"Skipped '{c.raw_clause}' because it breaks geometry or reachability validation.",
                            )
                        )
                    else:
                        candidate = applied.model
                        geometry_changes.extend(applied.geometry_changes or [applied.message])
                else:
                    conflicts.append(ConflictItem(code="EDIT_SKIPPED", severity="warning", message=applied.message))

    # 4. Final lock verification, bylaw check, and authoritative cost comparison
    ok_locks, violated_locks = _locks_preserved(candidate, locked_room_snap, stair_snap, staircase_locked)
    preserved_names = sorted(
        [rid for rid in locked_room_ids if rid not in violated_locks]
        + (["staircase_geometry"] if staircase_locked and "stairs" not in violated_locks else [])
    )
    if not ok_locks:
        conflicts.append(
            ConflictItem(
                code="LOCKED_ROOM_MODIFIED",
                severity="critical",
                message=f"Safety check caught modified locked element(s): {', '.join(violated_locks)}.",
            )
        )

    final_val = validate_building_model(candidate)
    final_rules = evaluate_bylaws(candidate, ruleset) if ruleset is not None else None
    final_cost = estimate_cost(candidate, rates_csv_path) if rates_csv_path is not None else None

    if not final_val.is_valid:
        for iss in final_val.issues:
            conflicts.append(ConflictItem(code=iss.code, severity="critical", message=iss.message))

    if base_rules is not None and final_rules is not None:
        old_map = {r.rule_id: r for r in base_rules.results}
        for new_r in final_rules.results:
            old_r = old_map.get(new_r.rule_id)
            if old_r and _is_rule_worse(old_r, new_r):
                conflicts.append(
                    ConflictItem(
                        code=f"BYLAW_{new_r.rule_id}",
                        severity="critical",
                        message=f"Breaks bylaw rule {new_r.rule_id}: {new_r.message}",
                        resolution_hint="Reduce building footprint or adjust room sizes.",
                    )
                )

    prev_snap = VersionSnapshot(
        version=max(v.version for v in base_model.versions),
        model=base_model,
        validation=base_val,
        rule_report=base_rules,
        cost_estimate=base_cost,
        summary="Baseline",
    )
    diff = _compute_diff(prev_snap, final_val, final_rules, final_cost, geometry_changes)

    # Budget evaluation (honest about UNVERIFIED template rates!)
    budget_status: Literal["within_budget", "exceeds_budget", "unverified", "not_set"] = "not_set"
    budget_delta: float | None = None
    if budget_limit is not None:
        if final_cost is None or final_cost.total_expected is None:
            budget_status = "unverified"
            conflicts.append(
                ConflictItem(
                    code="UNVERIFIED_BUDGET",
                    severity="warning",
                    message=f"Cannot verify {_format_inr(budget_limit)} budget cap because rate data is missing.",
                    resolution_hint="Upload a local rates CSV in the Costs tab.",
                )
            )
        else:
            budget_delta = round(final_cost.total_expected - budget_limit, 2)
            rate_note = " (computed from UNVERIFIED template rates — upload local quotes to verify)" if final_cost.has_unverified_rates else ""
            if final_cost.total_expected > budget_limit:
                budget_status = "exceeds_budget"
                conflicts.append(
                    ConflictItem(
                        code="BUDGET_EXCEEDED",
                        severity="warning",
                        message=(
                            f"Estimated cost ({_format_inr(final_cost.total_expected)}) exceeds your "
                            f"{_format_inr(budget_limit)} budget by {_format_inr(budget_delta)}{rate_note}."
                        ),
                        resolution_hint="Reduce built-up area, switch finishes/specifications, or raise budget cap.",
                    )
                )
            else:
                budget_status = "unverified" if final_cost.has_unverified_rates else "within_budget"
                if final_cost.has_unverified_rates:
                    conflicts.append(
                        ConflictItem(
                            code="UNVERIFIED_BUDGET",
                            severity="info",
                            message=(
                                f"Estimated cost ({_format_inr(final_cost.total_expected)}) is within "
                                f"{_format_inr(budget_limit)}{rate_note}."
                            ),
                        )
                    )

    has_critical = any(cf.severity == "critical" for cf in conflicts)
    has_warnings = any(cf.severity == "warning" for cf in conflicts)
    if not geometry_changes:
        status: Literal["ready", "ready_with_conflicts", "blocked", "ambiguous", "unsupported"] = "blocked"
        can_accept = False
    elif has_critical:
        status = "blocked"
        can_accept = False
    elif has_warnings:
        status = "ready_with_conflicts"
        can_accept = True
    else:
        status = "ready"
        can_accept = True

    cost_msg = ""
    if diff.total_expected_delta is not None:
        sign = "+" if diff.total_expected_delta >= 0 else ""
        cost_msg = f" Estimated cost delta: {sign}{_format_inr(diff.total_expected_delta)}."

    summary = (
        f"{len(geometry_changes)} change(s) proposed, {len(preserved_names)} locked item(s) preserved, "
        f"{len(conflicts)} conflict/note(s).{cost_msg}"
    )

    # Stamp preview version metadata only after acceptance (keep proposed_model ready to apply).
    return EditProposalResponse(
        proposal_id=f"prop_{uuid4().hex[:8]}",
        status=status,
        original_message=req.message,
        parsed_clauses=clauses,
        locked_room_ids=sorted(locked_room_ids),
        staircase_locked=staircase_locked,
        preserved_locked_rooms=preserved_names,
        conflicts=conflicts,
        geometry_changes=geometry_changes,
        rule_changes=diff.rule_changes,
        cost_before=base_cost,
        cost_after=final_cost,
        cost_diff=diff,
        budget_limit_inr=budget_limit,
        budget_status=budget_status,
        budget_delta_inr=budget_delta,
        proposed_model=candidate if geometry_changes else None,
        can_accept=can_accept,
        summary=summary,
    )


def accept_edit_proposal(req: AcceptProposalRequest) -> BuildingModel:
    """Validate and stamp a new ModelVersion when the user explicitly accepts a preview proposal."""
    candidate = req.proposed_model.model_copy(deep=True)
    val = validate_building_model(candidate)
    if not val.is_valid:
        msgs = "; ".join(f"[{i.code}] {i.message}" for i in val.issues)
        raise ValueError(f"Cannot accept invalid design: {msgs}")
    prev_ver = max((v.version for v in candidate.versions), default=0)
    candidate.versions.append(
        ModelVersion(
            version=prev_ver + 1,
            parent_version=prev_ver or None,
            created_at=datetime.now(timezone.utc),
            author="archmind-conversational-edit",
            summary=req.summary,
            change_commands=[req.original_message] if req.original_message else [req.summary],
        )
    )
    return candidate
