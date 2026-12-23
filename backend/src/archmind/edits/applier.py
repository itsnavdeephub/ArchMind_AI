"""Deterministic application of typed EditCommand objects onto a BuildingModel copy."""

from __future__ import annotations

from dataclasses import dataclass

from archmind.edits.schemas import (
    AddWindowCommand,
    ChangeFloorHeightCommand,
    ChangeRoomTypeCommand,
    ChangeWallThicknessCommand,
    EditCommand,
    RemoveDoorCommand,
    RemoveWindowCommand,
    RenameRoomCommand,
    ResizeDoorCommand,
    ResizeRoomCommand,
    ResizeStairCommand,
    ResizeWindowCommand,
    SwapRoomsCommand,
    UpdateSetbacksCommand,
)
from archmind.models.building import BuildingModel, Door, Floor, Room, Wall, Window
from archmind.models.common import Point2D, SourceRef, VerificationStatus, WallKind
from archmind.validation.geometry import bbox, to_polygon, wall_length_sq
from archmind.validation.validator import get_buildable_polygon


@dataclass
class ApplyResult:
    status: str  # "ok" | "ambiguous" | "rejected"
    model: BuildingModel | None = None
    message: str = ""
    candidates: list[str] | None = None
    geometry_changes: list[str] | None = None


def _room_bbox(room: Room) -> tuple[int, int, int, int]:
    x0, y0, x1, y1 = bbox(to_polygon(room.polygon))
    return int(x0), int(y0), int(x1), int(y1)


def _find_rooms(
    model: BuildingModel,
    room_id: str | None,
    room_type,
    floor_index: int | None,
) -> list[tuple[Floor, Room]]:
    hits: list[tuple[Floor, Room]] = []
    for floor in model.floors:
        if floor_index is not None and floor.index != floor_index:
            continue
        for room in floor.rooms:
            if room_id is not None and room.id == room_id:
                hits.append((floor, room))
            elif room_id is None and room_type is not None and room.room_type == room_type:
                hits.append((floor, room))
    return hits


def _find_doors(model: BuildingModel, cmd: ResizeDoorCommand | RemoveDoorCommand) -> list[tuple[Floor, Door]]:
    hits: list[tuple[Floor, Door]] = []
    for floor in model.floors:
        if cmd.floor_index is not None and floor.index != cmd.floor_index:
            continue
        room_ids_by_type = {r.id for r in floor.rooms if cmd.room_type and r.room_type == cmd.room_type}
        for d in floor.doors:
            if cmd.door_id is not None:
                if d.id == cmd.door_id:
                    hits.append((floor, d))
            elif cmd.room_id is not None:
                if d.from_room_id == cmd.room_id or d.to_room_id == cmd.room_id:
                    hits.append((floor, d))
            elif cmd.room_type is not None:
                if d.from_room_id in room_ids_by_type or d.to_room_id in room_ids_by_type:
                    hits.append((floor, d))
    return hits


def _find_windows(model: BuildingModel, cmd: ResizeWindowCommand | RemoveWindowCommand) -> list[tuple[Floor, Window]]:
    hits: list[tuple[Floor, Window]] = []
    for floor in model.floors:
        if cmd.floor_index is not None and floor.index != cmd.floor_index:
            continue
        room_ids_by_type = {r.id for r in floor.rooms if cmd.room_type and r.room_type == cmd.room_type}
        for w in floor.windows:
            if cmd.window_id is not None:
                if w.id == cmd.window_id:
                    hits.append((floor, w))
            elif cmd.room_id is not None:
                if w.room_id == cmd.room_id:
                    hits.append((floor, w))
            elif cmd.room_type is not None:
                if w.room_id in room_ids_by_type:
                    hits.append((floor, w))
    return hits


def _move_vertical_line_on_floor(floor: Floor, old_x: int, delta: int, room: Room) -> None:
    """Shift vertical split line old_x by delta across rooms/walls sharing that exact edge band."""
    new_x = old_x + delta
    _, ry0, _, ry1 = _room_bbox(room)
    for r in floor.rooms:
        rx0, y0, rx1, y1 = _room_bbox(r)
        if min(ry1, y1) <= max(ry0, y0):
            continue
        if rx0 == old_x or rx1 == old_x:
            r.polygon = [
                Point2D(x=new_x if pt.x == old_x else pt.x, y=pt.y)
                for pt in r.polygon
            ]
    for w in floor.walls:
        # Move vertical walls sitting at old_x within overlapping Y band
        if w.start.x == old_x and w.end.x == old_x:
            wy0, wy1 = min(w.start.y, w.end.y), max(w.start.y, w.end.y)
            if min(ry1, wy1) > max(ry0, wy0):
                w.start = Point2D(x=new_x, y=w.start.y)
                w.end = Point2D(x=new_x, y=w.end.y)
        # Adjust horizontal wall endpoints that terminate on old_x within overlapping Y band
        elif w.start.y == w.end.y and ry0 <= w.start.y <= ry1:
            if w.start.x == old_x:
                w.start = Point2D(x=new_x, y=w.start.y)
            if w.end.x == old_x:
                w.end = Point2D(x=new_x, y=w.end.y)
    # Shift furniture gently inside resized room if needed is NOT done silently;
    # validator catches furniture outside room cleanly!


def _move_horizontal_line_on_floor(floor: Floor, old_y: int, delta: int, room: Room) -> None:
    new_y = old_y + delta
    rx0, _, rx1, _ = _room_bbox(room)
    for r in floor.rooms:
        x0, ry0, x1, ry1 = _room_bbox(r)
        if min(rx1, x1) <= max(rx0, x0):
            continue
        if ry0 == old_y or ry1 == old_y:
            r.polygon = [
                Point2D(x=pt.x, y=new_y if pt.y == old_y else pt.y)
                for pt in r.polygon
            ]
    for w in floor.walls:
        if w.start.y == old_y and w.end.y == old_y:
            wx0, wx1 = min(w.start.x, w.end.x), max(w.start.x, w.end.x)
            if min(rx1, wx1) > max(rx0, wx0):
                w.start = Point2D(x=w.start.x, y=new_y)
                w.end = Point2D(x=w.end.x, y=new_y)
        elif w.start.x == w.end.x and rx0 <= w.start.x <= rx1:
            if w.start.y == old_y:
                w.start = Point2D(x=w.start.x, y=new_y)
            if w.end.y == old_y:
                w.end = Point2D(x=w.end.x, y=new_y)


def _subtract_intervals(base_end: int, cuts: list[tuple[int, int]]) -> list[tuple[int, int]]:
    pieces = [(0, base_end)]
    for cs, ce in sorted(cuts):
        nxt: list[tuple[int, int]] = []
        for ps, pe in pieces:
            if ce <= ps or cs >= pe:
                nxt.append((ps, pe))
            else:
                if cs > ps:
                    nxt.append((ps, cs))
                if ce < pe:
                    nxt.append((ce, pe))
        pieces = nxt
    return [(s, e) for s, e in pieces if e > s]


def apply_command_to_model(model: BuildingModel, cmd: EditCommand) -> ApplyResult:
    """Apply one typed EditCommand to a deep copy of model (does not run hard rule gating yet)."""
    candidate = model.model_copy(deep=True)
    changes: list[str] = []

    if isinstance(cmd, ResizeRoomCommand):
        hits = _find_rooms(candidate, cmd.room_id, cmd.room_type, cmd.floor_index)
        if not hits:
            return ApplyResult(status="rejected", message="No matching room found to resize.")
        if len(hits) > 1:
            cands = [f"{r.id} ({r.name}, floor {f.index})" for f, r in hits]
            return ApplyResult(
                status="ambiguous",
                candidates=cands,
                message=f"Multiple rooms match ({', '.join(cands)}). Which one should I resize?",
            )
        floor, room = hits[0]
        x0, y0, x1, y1 = _room_bbox(room)
        cur_span = (x1 - x0) if cmd.axis == "width" else (y1 - y0)
        delta = (cmd.target_mm - cur_span) if cmd.target_mm is not None else (cmd.delta_mm or 0)
        if delta == 0:
            return ApplyResult(status="rejected", message=f"Room '{room.id}' already has {cmd.axis} {cur_span} mm.")
        if cur_span + delta <= 0:
            return ApplyResult(
                status="rejected",
                message=f"Cannot shrink room '{room.id}' {cmd.axis} ({cur_span} mm) by {delta} mm (would be <= 0 mm).",
            )

        # Pick direction: explicit if requested, else prefer interior/available buildable edge.
        chosen_dir = cmd.direction
        if chosen_dir == "auto":
            bpoly, _ = get_buildable_polygon(candidate)
            if bpoly:
                bx0 = min(int(p[0]) for p in bpoly)
                by0 = min(int(p[1]) for p in bpoly)
                bx1 = max(int(p[0]) for p in bpoly)
                by1 = max(int(p[1]) for p in bpoly)
            else:
                bx0, by0, bx1, by1 = 0, 0, candidate.plot.width_mm, candidate.plot.depth_mm

            if cmd.axis == "width":
                ext_half = 100
                can_east = (x1 + delta) <= (bx1 - ext_half)
                can_west = (x0 - delta) >= (bx0 + ext_half)
                chosen_dir = "east" if (can_east and not (x1 == bx1 - ext_half and delta > 0)) else ("west" if can_west else "east")
            else:
                ext_half = 100
                can_north = (y1 + delta) <= (by1 - ext_half)
                can_south = (y0 - delta) >= (by0 + ext_half)
                chosen_dir = "north" if (can_north and not (y1 == by1 - ext_half and delta > 0)) else ("south" if can_south else "north")

        if cmd.axis == "width":
            if chosen_dir == "east":
                _move_vertical_line_on_floor(floor, x1, +delta, room)
            else:
                _move_vertical_line_on_floor(floor, x0, -delta, room)
        else:
            if chosen_dir == "north":
                _move_horizontal_line_on_floor(floor, y1, +delta, room)
            else:
                _move_horizontal_line_on_floor(floor, y0, -delta, room)

        nx0, ny0, nx1, ny1 = _room_bbox(room)
        new_span = (nx1 - nx0) if cmd.axis == "width" else (ny1 - ny0)
        changes.append(
            f"Resized room '{room.id}' ({room.name}) {cmd.axis} from {cur_span} mm to {new_span} mm (shifted {chosen_dir} edge)."
        )
        return ApplyResult(status="ok", model=candidate, geometry_changes=changes, message=changes[0])

    if isinstance(cmd, RenameRoomCommand):
        hits = _find_rooms(candidate, cmd.room_id, cmd.room_type, cmd.floor_index)
        if not hits:
            return ApplyResult(status="rejected", message="No matching room found to rename.")
        if len(hits) > 1:
            cands = [f"{r.id} ({r.name}, floor {f.index})" for f, r in hits]
            return ApplyResult(
                status="ambiguous",
                candidates=cands,
                message=f"Multiple rooms match ({', '.join(cands)}). Which one should I rename?",
            )
        _, room = hits[0]
        old = room.name
        room.name = cmd.new_name
        changes.append(f"Renamed room '{room.id}' from '{old}' to '{cmd.new_name}'.")
        return ApplyResult(status="ok", model=candidate, geometry_changes=changes, message=changes[0])

    if isinstance(cmd, ChangeRoomTypeCommand):
        hits = _find_rooms(candidate, cmd.room_id, cmd.room_type, cmd.floor_index)
        if not hits:
            return ApplyResult(status="rejected", message="No matching room found to convert.")
        if len(hits) > 1:
            cands = [f"{r.id} ({r.name}, floor {f.index})" for f, r in hits]
            return ApplyResult(
                status="ambiguous",
                candidates=cands,
                message=f"Multiple rooms match ({', '.join(cands)}). Which one should I change?",
            )
        _, room = hits[0]
        old_t = room.room_type.value
        room.room_type = cmd.new_room_type
        changes.append(f"Changed room '{room.id}' type from '{old_t}' to '{cmd.new_room_type.value}'.")
        return ApplyResult(status="ok", model=candidate, geometry_changes=changes, message=changes[0])

    if isinstance(cmd, SwapRoomsCommand):
        hits_a = _find_rooms(candidate, cmd.room_a_id, cmd.room_a_type, cmd.floor_index)
        hits_b = _find_rooms(candidate, cmd.room_b_id, cmd.room_b_type, cmd.floor_index)
        if not hits_a or not hits_b:
            return ApplyResult(status="rejected", message="Could not find both rooms to swap.")
        if len(hits_a) > 1 or len(hits_b) > 1:
            cands = [f"{r.id} ({r.name}, floor {f.index})" for f, r in (hits_a + hits_b)]
            return ApplyResult(
                status="ambiguous",
                candidates=list(dict.fromkeys(cands)),
                message="Multiple rooms match the swap target. Please specify room IDs or floor.",
            )
        _, ra = hits_a[0]
        _, rb = hits_b[0]
        if ra.id == rb.id:
            return ApplyResult(status="rejected", message="Cannot swap a room with itself.")
        ra.name, rb.name = rb.name, ra.name
        ra.room_type, rb.room_type = rb.room_type, ra.room_type
        changes.append(f"Swapped room labels/types between '{ra.id}' and '{rb.id}'.")
        return ApplyResult(status="ok", model=candidate, geometry_changes=changes, message=changes[0])

    if isinstance(cmd, ResizeDoorCommand):
        hits = _find_doors(candidate, cmd)
        if not hits:
            return ApplyResult(status="rejected", message="No matching door found to resize.")
        if len(hits) > 1:
            cands = [f"{d.id} (floor {f.index}, {d.from_room_id or 'exterior'}->{d.to_room_id or 'exterior'})" for f, d in hits]
            return ApplyResult(
                status="ambiguous",
                candidates=cands,
                message=f"Multiple doors match ({', '.join(cands)}). Which door should I resize?",
            )
        _, door = hits[0]
        old_w, old_h = door.width_mm, door.height_mm
        new_w = cmd.width_mm if cmd.width_mm is not None else old_w + (cmd.delta_width_mm or 0)
        new_h = cmd.height_mm if cmd.height_mm is not None else old_h + (cmd.delta_height_mm or 0)
        if new_w <= 0 or new_h <= 0:
            return ApplyResult(status="rejected", message=f"Door dimensions must stay positive (got {new_w}x{new_h} mm).")
        door.width_mm = new_w
        door.height_mm = new_h
        changes.append(f"Resized door '{door.id}' from {old_w}x{old_h} mm to {new_w}x{new_h} mm.")
        return ApplyResult(status="ok", model=candidate, geometry_changes=changes, message=changes[0])

    if isinstance(cmd, RemoveDoorCommand):
        hits = _find_doors(candidate, cmd)
        if not hits:
            return ApplyResult(status="rejected", message="No matching door found to remove.")
        if len(hits) > 1:
            cands = [f"{d.id} (floor {f.index}, {d.from_room_id or 'exterior'}->{d.to_room_id or 'exterior'})" for f, d in hits]
            return ApplyResult(
                status="ambiguous",
                candidates=cands,
                message=f"Multiple doors match ({', '.join(cands)}). Which door should I remove?",
            )
        floor, door = hits[0]
        floor.doors = [d for d in floor.doors if d.id != door.id]
        changes.append(f"Removed door '{door.id}' from floor {floor.index}.")
        return ApplyResult(status="ok", model=candidate, geometry_changes=changes, message=changes[0])

    if isinstance(cmd, ResizeWindowCommand):
        hits = _find_windows(candidate, cmd)
        if not hits:
            return ApplyResult(status="rejected", message="No matching window found to resize.")
        if len(hits) > 1:
            cands = [f"{w.id} (floor {f.index}, room {w.room_id})" for f, w in hits]
            return ApplyResult(
                status="ambiguous",
                candidates=cands,
                message=f"Multiple windows match ({', '.join(cands)}). Which window should I resize?",
            )
        _, win = hits[0]
        old_w, old_h, old_sill = win.width_mm, win.height_mm, win.sill_height_mm
        new_w = cmd.width_mm if cmd.width_mm is not None else old_w + (cmd.delta_width_mm or 0)
        new_h = cmd.height_mm if cmd.height_mm is not None else old_h + (cmd.delta_height_mm or 0)
        new_sill = cmd.sill_height_mm if cmd.sill_height_mm is not None else old_sill
        if new_w <= 0 or new_h <= 0 or new_sill < 0:
            return ApplyResult(status="rejected", message=f"Invalid window dimensions ({new_w}x{new_h} mm, sill {new_sill} mm).")
        win.width_mm = new_w
        win.height_mm = new_h
        win.sill_height_mm = new_sill
        changes.append(f"Updated window '{win.id}' from {old_w}x{old_h} mm (sill {old_sill}) to {new_w}x{new_h} mm (sill {new_sill}).")
        return ApplyResult(status="ok", model=candidate, geometry_changes=changes, message=changes[0])

    if isinstance(cmd, RemoveWindowCommand):
        hits = _find_windows(candidate, cmd)
        if not hits:
            return ApplyResult(status="rejected", message="No matching window found to remove.")
        if len(hits) > 1:
            cands = [f"{w.id} (floor {f.index}, room {w.room_id})" for f, w in hits]
            return ApplyResult(
                status="ambiguous",
                candidates=cands,
                message=f"Multiple windows match ({', '.join(cands)}). Which window should I remove?",
            )
        floor, win = hits[0]
        floor.windows = [w for w in floor.windows if w.id != win.id]
        changes.append(f"Removed window '{win.id}' from room '{win.room_id}' (floor {floor.index}).")
        return ApplyResult(status="ok", model=candidate, geometry_changes=changes, message=changes[0])

    if isinstance(cmd, AddWindowCommand):
        hits = _find_rooms(candidate, cmd.room_id, cmd.room_type, cmd.floor_index)
        if not hits:
            return ApplyResult(status="rejected", message="No matching room found for new window.")
        if len(hits) > 1:
            cands = [f"{r.id} ({r.name}, floor {f.index})" for f, r in hits]
            return ApplyResult(
                status="ambiguous",
                candidates=cands,
                message=f"Multiple rooms match ({', '.join(cands)}). Which room should receive the window?",
            )
        floor, room = hits[0]
        existing_ids = {w.id for f in candidate.floors for w in f.windows}
        ext_walls = [w for w in floor.walls if w.kind == WallKind.EXTERIOR and room.id in w.room_ids]
        for wall in ext_walls:
            w_len = int(round(wall_length_sq(wall.start, wall.end) ** 0.5))
            # Restrict placement to segment along wall actually touching room bbox.
            rx0, ry0, rx1, ry1 = _room_bbox(room)
            if wall.start.y == wall.end.y:
                lo = max(0, rx0 - min(wall.start.x, wall.end.x))
                hi = min(w_len, rx1 - min(wall.start.x, wall.end.x))
                if wall.start.x > wall.end.x:
                    lo, hi = w_len - hi, w_len - lo
            else:
                lo = max(0, ry0 - min(wall.start.y, wall.end.y))
                hi = min(w_len, ry1 - min(wall.start.y, wall.end.y))
                if wall.start.y > wall.end.y:
                    lo, hi = w_len - hi, w_len - lo
            used = [
                (d.offset_mm, d.offset_mm + d.width_mm) for d in floor.doors if d.wall_id == wall.id
            ] + [
                (w.offset_mm, w.offset_mm + w.width_mm) for w in floor.windows if w.wall_id == wall.id
            ]
            for fs, fe in _subtract_intervals(w_len, used):
                s = max(fs, lo)
                e = min(fe, hi)
                if e - s >= cmd.width_mm and cmd.sill_height_mm + cmd.height_mm <= wall.height_mm:
                    idx = len(floor.windows) + 1
                    new_id = f"f{floor.index}_win_added_{idx}"
                    while new_id in existing_ids:
                        idx += 1
                        new_id = f"f{floor.index}_win_added_{idx}"
                    offset = s + (e - s - cmd.width_mm) // 2
                    floor.windows.append(
                        Window(
                            id=new_id,
                            wall_id=wall.id,
                            window_type=cmd.window_type,
                            offset_mm=offset,
                            width_mm=cmd.width_mm,
                            height_mm=cmd.height_mm,
                            sill_height_mm=cmd.sill_height_mm,
                            room_id=room.id,
                        )
                    )
                    changes.append(
                        f"Added window '{new_id}' ({cmd.width_mm}x{cmd.height_mm} mm) to room '{room.id}' on wall '{wall.id}'."
                    )
                    return ApplyResult(status="ok", model=candidate, geometry_changes=changes, message=changes[0])
        return ApplyResult(
            status="rejected",
            message=f"No free exterior wall span on room '{room.id}' can fit a {cmd.width_mm}x{cmd.height_mm} mm window.",
        )

    if isinstance(cmd, ChangeWallThicknessCommand):
        matched_walls: list[Wall] = []
        for floor in candidate.floors:
            if cmd.floor_index is not None and floor.index != cmd.floor_index:
                continue
            for wall in floor.walls:
                if cmd.wall_id is not None and wall.id == cmd.wall_id:
                    matched_walls.append(wall)
                elif cmd.wall_id is None and cmd.wall_kind is not None and wall.kind == cmd.wall_kind:
                    matched_walls.append(wall)
        if not matched_walls:
            return ApplyResult(status="rejected", message="No matching wall(s) found.")
        for wall in matched_walls:
            wall.thickness_mm = cmd.thickness_mm
        changes.append(f"Updated thickness of {len(matched_walls)} wall(s) to {cmd.thickness_mm} mm.")
        return ApplyResult(status="ok", model=candidate, geometry_changes=changes, message=changes[0])

    if isinstance(cmd, ChangeFloorHeightCommand):
        targets = [
            f for f in sorted(candidate.floors, key=lambda fl: fl.index)
            if cmd.floor_index is None or f.index == cmd.floor_index
        ]
        if not targets:
            return ApplyResult(status="rejected", message=f"Floor {cmd.floor_index} not found.")
        for f in targets:
            old_h = f.floor_to_floor_height_mm
            new_h = cmd.floor_to_floor_height_mm if cmd.floor_to_floor_height_mm is not None else old_h + (cmd.delta_mm or 0)
            if new_h <= f.slab_thickness_mm:
                return ApplyResult(
                    status="rejected",
                    message=f"Floor height ({new_h} mm) must exceed slab thickness ({f.slab_thickness_mm} mm).",
                )
            delta_h = new_h - old_h
            f.floor_to_floor_height_mm = new_h
            f.ceiling_height_mm = new_h - f.slab_thickness_mm
            for w in f.walls:
                if w.kind != WallKind.PARAPET:
                    w.height_mm = new_h - f.slab_thickness_mm
            for upper in candidate.floors:
                if upper.index > f.index:
                    upper.elevation_mm += delta_h
            changes.append(f"Changed floor {f.index} height from {old_h} mm to {new_h} mm.")
        return ApplyResult(status="ok", model=candidate, geometry_changes=changes, message="; ".join(changes))

    if isinstance(cmd, ResizeStairCommand):
        if not candidate.stairs:
            return ApplyResult(status="rejected", message="Building model has no stairs to modify.")
        st = (
            next((s for s in candidate.stairs if s.id == cmd.stair_id), None)
            if cmd.stair_id
            else candidate.stairs[0]
        )
        if st is None:
            return ApplyResult(status="rejected", message=f"Stair '{cmd.stair_id}' not found.")
        if cmd.width_mm is not None:
            st.width_mm = cmd.width_mm
            changes.append(f"Set stair '{st.id}' width to {cmd.width_mm} mm.")
        if cmd.riser_height_mm is not None:
            st.riser_height_mm = cmd.riser_height_mm
            changes.append(f"Set stair '{st.id}' riser height to {cmd.riser_height_mm} mm.")
        if cmd.tread_depth_mm is not None:
            st.tread_depth_mm = cmd.tread_depth_mm
            changes.append(f"Set stair '{st.id}' tread depth to {cmd.tread_depth_mm} mm.")
        return ApplyResult(status="ok", model=candidate, geometry_changes=changes, message="; ".join(changes))

    if isinstance(cmd, UpdateSetbacksCommand):
        sb = candidate.plot.setbacks_mm
        for side in ("north", "south", "east", "west"):
            val = getattr(cmd, f"{side}_mm")
            if val is not None:
                old = getattr(sb, f"{side}_mm")
                setattr(sb, f"{side}_mm", val)
                changes.append(f"Updated {side} setback from {old} mm to {val} mm.")
        sb.source_ref = SourceRef(
            status=VerificationStatus.UNVERIFIED,
            source="User edit command override (unverified against city bylaws)",
        )
        return ApplyResult(status="ok", model=candidate, geometry_changes=changes, message="; ".join(changes))

    return ApplyResult(status="rejected", message=f"Unsupported command action '{cmd.action}'.")
