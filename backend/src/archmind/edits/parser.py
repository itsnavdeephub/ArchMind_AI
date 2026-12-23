"""Natural-language to typed EditCommand parser (never emits raw geometry)."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import Protocol

from pydantic import TypeAdapter

from archmind.edits.schemas import (
    AddWindowCommand,
    AmbiguousEdit,
    ChangeFloorHeightCommand,
    ChangeRoomTypeCommand,
    ChangeWallThicknessCommand,
    Direction,
    EditCommand,
    ParseResult,
    RemoveDoorCommand,
    RemoveWindowCommand,
    RenameRoomCommand,
    ResizeDoorCommand,
    ResizeRoomCommand,
    ResizeStairCommand,
    ResizeWindowCommand,
    SwapRoomsCommand,
    UndoCommand,
    UpdateSetbacksCommand,
)
from archmind.models.common import RoomType, WallKind, WindowType

_EDIT_CMD_ADAPTER = TypeAdapter(EditCommand)

UNIT_TO_MM: dict[str, float] = {
    "mm": 1.0,
    "millimeter": 1.0,
    "millimeters": 1.0,
    "millimetre": 1.0,
    "millimetres": 1.0,
    "cm": 10.0,
    "centimeter": 10.0,
    "centimeters": 10.0,
    "m": 1000.0,
    "meter": 1000.0,
    "meters": 1000.0,
    "metre": 1000.0,
    "metres": 1000.0,
    "ft": 304.8,
    "foot": 304.8,
    "feet": 304.8,
    "'": 304.8,
    "in": 25.4,
    "inch": 25.4,
    "inches": 25.4,
    '"': 25.4,
    "yd": 914.4,
    "yard": 914.4,
    "yards": 914.4,
}

ROOM_ALIASES: list[tuple[str, RoomType]] = [
    ("master bedroom", RoomType.MASTER_BEDROOM),
    ("living room", RoomType.LIVING),
    ("living", RoomType.LIVING),
    ("lounge", RoomType.LIVING),
    ("dining", RoomType.DINING),
    ("kitchen", RoomType.KITCHEN),
    ("bedroom", RoomType.BEDROOM),
    ("bathroom", RoomType.BATHROOM),
    ("bath", RoomType.BATHROOM),
    ("toilet", RoomType.TOILET),
    ("foyer", RoomType.FOYER),
    ("corridor", RoomType.CORRIDOR),
    ("hallway", RoomType.HALLWAY),
    ("hall", RoomType.HALLWAY),
    ("staircase", RoomType.STAIRCASE),
    ("utility", RoomType.UTILITY),
    ("balcony", RoomType.BALCONY),
    ("parking", RoomType.PARKING),
    ("study", RoomType.STUDY),
    ("storage", RoomType.STORAGE),
    ("store", RoomType.STORAGE),
    ("puja", RoomType.PUJA),
    ("pooja", RoomType.PUJA),
    ("courtyard", RoomType.COURTYARD),
]

_UNIT_PAT = r"(mm|millimet(?:er|re)s?|cm|centimeters?|m|met(?:er|re)s?|ft|feet|foot|'|in|inch(?:es)?|\"|yd|yards?)"
_LEN_RE = re.compile(rf"(\d+(?:\.\d+)?)\s*{_UNIT_PAT}(?![A-Za-z])", re.IGNORECASE)
_ID_RE = re.compile(r"\b([a-z][a-z0-9]*(?:_[a-z0-9]+)+)\b", re.IGNORECASE)


def _to_mm(num_str: str, unit: str) -> int:
    return int(round(float(num_str) * UNIT_TO_MM[unit.lower()]))


def _extract_floor_index(low: str) -> int | None:
    if re.search(r"\b(ground floor|floor 0|gf|downstairs)\b", low):
        return 0
    if re.search(r"\b(first floor|upper floor|floor 1|ff|upstairs)\b", low):
        return 1
    return None


def _extract_direction(low: str) -> Direction:
    m = re.search(r"\b(?:to the |toward(?:s)? the |on the |going )(east|west|north|south)\b", low)
    if m:
        return m.group(1)  # type: ignore[return-value]
    return "auto"


def _find_rooms_mentioned(low: str) -> list[tuple[int, RoomType]]:
    hits: list[tuple[int, int, RoomType]] = []
    for alias, rtype in ROOM_ALIASES:
        for m in re.finditer(rf"\b{re.escape(alias)}\b", low):
            span = (m.start(), m.end())
            if any(h[0] <= span[0] and span[1] <= h[1] for h in hits):
                continue
            hits.append((span[0], span[1], rtype))
    hits.sort(key=lambda x: x[0])
    return [(h[0], h[2]) for h in hits]


def _extract_explicit_id(text: str, prefixes: tuple[str, ...] = ()) -> str | None:
    for m in _ID_RE.finditer(text):
        cand = m.group(1)
        if not prefixes or any(p in cand.lower() for p in prefixes):
            return cand
    return None


def _extract_length_mm(text: str) -> int | None:
    m = _LEN_RE.search(text)
    if not m:
        return None
    return _to_mm(m.group(1), m.group(2))


def _ambig(reason: str, question: str) -> ParseResult:
    return ParseResult(
        status="ambiguous",
        ambiguity=AmbiguousEdit(reason=reason, question=question),
        message=question,
    )


class EditParser(Protocol):
    """Protocol implemented by rule-based and LLM-backed edit command parsers."""

    def parse(self, text: str) -> ParseResult:
        ...


class RuleBasedEditParser:
    """Deterministic parser converting natural-language edit requests into typed EditCommand."""

    def parse(self, text: str) -> ParseResult:
        raw = text.strip()
        if not raw:
            return _ambig("empty_request", "What change would you like to make to the design?")
        low = raw.lower()
        floor_idx = _extract_floor_index(low)

        # 1. Undo / revert
        if re.search(r"\b(undo|revert|roll\s*back|go back)\b", low):
            return ParseResult(
                status="parsed",
                command=UndoCommand(),
                message="Parsed undo command.",
            )

        # 2. Setbacks
        sb_match = re.search(r"\b(north|south|east|west)\s+setback\b", low)
        if sb_match or "setback" in low:
            val_mm = _extract_length_mm(raw)
            if not sb_match or val_mm is None:
                return _ambig(
                    "ambiguous_setback",
                    "Which setback side (north, south, east, or west) and what value with units should I set?",
                )
            side = sb_match.group(1)
            return ParseResult(
                status="parsed",
                command=UpdateSetbacksCommand(**{f"{side}_mm": val_mm}),
                message=f"Update {side} setback to {val_mm} mm.",
            )

        # 3. Rename room
        ren_match = re.search(r"\brename\s+(?:the\s+)?(.+?)\s+to\s+(.+)$", raw, re.IGNORECASE)
        if ren_match:
            target_txt = ren_match.group(1).strip()
            new_name = ren_match.group(2).strip().rstrip(".")
            rid = _extract_explicit_id(target_txt)
            rt_hits = _find_rooms_mentioned(target_txt.lower())
            if not rid and not rt_hits:
                return _ambig("missing_room", f"Which room would you like to rename to '{new_name}'?")
            return ParseResult(
                status="parsed",
                command=RenameRoomCommand(
                    room_id=rid,
                    room_type=None if rid else rt_hits[0][1],
                    floor_index=floor_idx,
                    new_name=new_name,
                ),
                message=f"Rename room to '{new_name}'.",
            )

        # 4. Swap rooms
        if re.search(r"\bswap\b", low):
            ids = [m.group(1) for m in _ID_RE.finditer(raw)]
            if len(ids) >= 2:
                return ParseResult(
                    status="parsed",
                    command=SwapRoomsCommand(room_a_id=ids[0], room_b_id=ids[1], floor_index=floor_idx),
                    message=f"Swap rooms '{ids[0]}' and '{ids[1]}'.",
                )
            rt_hits = _find_rooms_mentioned(low)
            if len(rt_hits) >= 2:
                return ParseResult(
                    status="parsed",
                    command=SwapRoomsCommand(
                        room_a_type=rt_hits[0][1],
                        room_b_type=rt_hits[1][1],
                        floor_index=floor_idx,
                    ),
                    message=f"Swap {rt_hits[0][1].value} and {rt_hits[1][1].value}.",
                )
            return _ambig(
                "ambiguous_swap",
                "Which two rooms should I swap (please name both rooms or IDs)?",
            )

        # 5. Stair edits
        if re.search(r"\bstair(?:case)?\b", low):
            sid = _extract_explicit_id(raw, ("stair",))
            val_mm = _extract_length_mm(raw)
            if val_mm is None:
                return _ambig(
                    "missing_stair_dimension",
                    "What stair dimension (width, riser height, or tread depth) and value with units should I set?",
                )
            if "riser" in low:
                return ParseResult(
                    status="parsed",
                    command=ResizeStairCommand(stair_id=sid, riser_height_mm=val_mm),
                    message=f"Set stair riser height to {val_mm} mm.",
                )
            if "tread" in low:
                return ParseResult(
                    status="parsed",
                    command=ResizeStairCommand(stair_id=sid, tread_depth_mm=val_mm),
                    message=f"Set stair tread depth to {val_mm} mm.",
                )
            if "width" in low or "wide" in low or "narrow" in low:
                return ParseResult(
                    status="parsed",
                    command=ResizeStairCommand(stair_id=sid, width_mm=val_mm),
                    message=f"Set stair width to {val_mm} mm.",
                )
            return _ambig(
                "ambiguous_stair_field",
                "Should I update the stair width, riser height, or tread depth?",
            )

        # 6. Wall thickness edits
        if re.search(r"\bwalls?\b", low) and not re.search(r"\b(door|window)\b", low):
            val_mm = _extract_length_mm(raw)
            if val_mm is None:
                return _ambig(
                    "ambiguous_wall_edit",
                    "Which wall(s) and what thickness in mm/cm/inches should I apply?",
                )
            wid = _extract_explicit_id(raw, ("_w", "wall"))
            kind: WallKind | None = None
            if "exterior" in low or "outer" in low:
                kind = WallKind.EXTERIOR
            elif "interior" in low or "partition" in low or "inner" in low:
                kind = WallKind.INTERIOR
            elif "parapet" in low:
                kind = WallKind.PARAPET
            if not wid and not kind:
                return _ambig(
                    "ambiguous_wall_target",
                    "Should I change exterior walls, interior walls, or a specific wall ID?",
                )
            return ParseResult(
                status="parsed",
                command=ChangeWallThicknessCommand(
                    wall_id=wid,
                    wall_kind=kind,
                    floor_index=floor_idx,
                    thickness_mm=val_mm,
                ),
                message=f"Change wall thickness to {val_mm} mm.",
            )

        # 7. Floor / ceiling height
        if re.search(r"\b(floor height|ceiling height|floor-to-floor|storey height|story height)\b", low):
            val_mm = _extract_length_mm(raw)
            if val_mm is None:
                return _ambig(
                    "missing_height",
                    "What floor/ceiling height (or change amount with units) should I apply?",
                )
            if re.search(r"\b(increase|raise|taller|by)\b", low) and not re.search(r"\b(to|set)\b", low):
                return ParseResult(
                    status="parsed",
                    command=ChangeFloorHeightCommand(floor_index=floor_idx, delta_mm=val_mm),
                    message=f"Increase floor height by {val_mm} mm.",
                )
            if re.search(r"\b(decrease|lower|reduce|shorter)\b", low) and not re.search(r"\bto\b", low):
                return ParseResult(
                    status="parsed",
                    command=ChangeFloorHeightCommand(floor_index=floor_idx, delta_mm=-val_mm),
                    message=f"Decrease floor height by {val_mm} mm.",
                )
            return ParseResult(
                status="parsed",
                command=ChangeFloorHeightCommand(floor_index=floor_idx, floor_to_floor_height_mm=val_mm),
                message=f"Set floor height to {val_mm} mm.",
            )

        # 8. Add / remove / resize windows
        if re.search(r"\b(window|windows|ventilator)\b", low):
            win_id = _extract_explicit_id(raw, ("win",))
            rt_hits = _find_rooms_mentioned(low)
            room_id = _extract_explicit_id(raw) if not win_id else None
            if room_id and ("win" in room_id.lower()):
                room_id = None
            room_type = rt_hits[0][1] if rt_hits else None

            if re.search(r"\b(add|install|put|new)\b", low):
                if not room_id and not room_type:
                    return _ambig("missing_room", "Which room should I add the window to?")
                dim_pair = re.search(
                    rf"(\d+(?:\.\d+)?)\s*{_UNIT_PAT}?\s*(?:x|×|by)\s*(\d+(?:\.\d+)?)\s*{_UNIT_PAT}",
                    raw,
                    re.IGNORECASE,
                )
                if dim_pair:
                    u1 = dim_pair.group(2) or dim_pair.group(4)
                    u2 = dim_pair.group(4)
                    w_mm = _to_mm(dim_pair.group(1), u1)
                    h_mm = _to_mm(dim_pair.group(3), u2)
                else:
                    w_mm = 600 if "ventilator" in low else 1200
                    h_mm = 600 if "ventilator" in low else 1200
                wtype = WindowType.VENTILATOR if "ventilator" in low else WindowType.SLIDING
                sill = 1800 if wtype == WindowType.VENTILATOR else 900
                return ParseResult(
                    status="parsed",
                    command=AddWindowCommand(
                        room_id=room_id,
                        room_type=None if room_id else room_type,
                        floor_index=floor_idx,
                        width_mm=w_mm,
                        height_mm=h_mm,
                        sill_height_mm=sill,
                        window_type=wtype,
                    ),
                    message=f"Add {w_mm}x{h_mm} mm window.",
                )

            if re.search(r"\b(remove|delete|drop)\b", low):
                if not win_id and not room_id and not room_type:
                    return _ambig("missing_window", "Which window ID or room's window should I remove?")
                return ParseResult(
                    status="parsed",
                    command=RemoveWindowCommand(
                        window_id=win_id,
                        room_id=room_id,
                        room_type=None if room_id else room_type,
                        floor_index=floor_idx,
                    ),
                    message="Remove window.",
                )

            # Resize window
            val_mm = _extract_length_mm(raw)
            if val_mm is None:
                return _ambig(
                    "ambiguous_window_size",
                    "What new width, height, or sill height (with units) should I set for the window?",
                )
            if not win_id and not room_id and not room_type:
                return _ambig("missing_window", "Which window (ID or room) should I resize?")

            is_inc = bool(re.search(r"\b(wider|widen|taller|bigger|larger|increase|expand)\b", low)) and not bool(
                re.search(r"\bto\b", low)
            )
            is_dec = bool(re.search(r"\b(narrower|narrow|shorter|smaller|shrink|reduce|decrease)\b", low)) and not bool(
                re.search(r"\bto\b", low)
            )
            if "sill" in low:
                return ParseResult(
                    status="parsed",
                    command=ResizeWindowCommand(
                        window_id=win_id, room_id=room_id, room_type=None if room_id else room_type,
                        floor_index=floor_idx, sill_height_mm=val_mm,
                    ),
                    message=f"Set window sill height to {val_mm} mm.",
                )
            if "tall" in low or "height" in low or "short" in low:
                if is_inc or is_dec:
                    return ParseResult(
                        status="parsed",
                        command=ResizeWindowCommand(
                            window_id=win_id, room_id=room_id, room_type=None if room_id else room_type,
                            floor_index=floor_idx, delta_height_mm=val_mm if is_inc else -val_mm,
                        ),
                        message=f"Adjust window height by {val_mm if is_inc else -val_mm} mm.",
                    )
                return ParseResult(
                    status="parsed",
                    command=ResizeWindowCommand(
                        window_id=win_id, room_id=room_id, room_type=None if room_id else room_type,
                        floor_index=floor_idx, height_mm=val_mm,
                    ),
                    message=f"Set window height to {val_mm} mm.",
                )
            if is_inc or is_dec:
                return ParseResult(
                    status="parsed",
                    command=ResizeWindowCommand(
                        window_id=win_id, room_id=room_id, room_type=None if room_id else room_type,
                        floor_index=floor_idx, delta_width_mm=val_mm if is_inc else -val_mm,
                    ),
                    message=f"Adjust window width by {val_mm if is_inc else -val_mm} mm.",
                )
            return ParseResult(
                status="parsed",
                command=ResizeWindowCommand(
                    window_id=win_id, room_id=room_id, room_type=None if room_id else room_type,
                    floor_index=floor_idx, width_mm=val_mm,
                ),
                message=f"Set window width to {val_mm} mm.",
            )

        # 9. Remove / resize doors
        if re.search(r"\bdoors?\b", low):
            door_id = _extract_explicit_id(raw, ("_d_", "door"))
            rt_hits = _find_rooms_mentioned(low)
            room_id = _extract_explicit_id(raw) if not door_id else None
            room_type = rt_hits[0][1] if rt_hits else None

            if re.search(r"\b(remove|delete|close up|drop)\b", low):
                if not door_id and not room_id and not room_type:
                    return _ambig("missing_door", "Which door ID or room's door should I remove?")
                return ParseResult(
                    status="parsed",
                    command=RemoveDoorCommand(
                        door_id=door_id,
                        room_id=room_id,
                        room_type=None if room_id else room_type,
                        floor_index=floor_idx,
                    ),
                    message="Remove door.",
                )

            val_mm = _extract_length_mm(raw)
            if val_mm is None:
                return _ambig("ambiguous_door_size", "What door width or height (with units) should I apply?")
            if not door_id and not room_id and not room_type:
                return _ambig("missing_door", "Which door (ID or room) should I resize?")

            is_inc = bool(re.search(r"\b(wider|widen|taller|increase|expand)\b", low)) and not bool(
                re.search(r"\bto\b", low)
            )
            is_dec = bool(re.search(r"\b(narrower|narrow|shorter|shrink|reduce|decrease)\b", low)) and not bool(
                re.search(r"\bto\b", low)
            )
            if "height" in low or "tall" in low:
                return ParseResult(
                    status="parsed",
                    command=ResizeDoorCommand(
                        door_id=door_id,
                        room_id=room_id,
                        room_type=None if room_id else room_type,
                        floor_index=floor_idx,
                        delta_height_mm=(val_mm if is_inc else -val_mm) if (is_inc or is_dec) else None,
                        height_mm=None if (is_inc or is_dec) else val_mm,
                    ),
                    message="Resize door height.",
                )
            return ParseResult(
                status="parsed",
                command=ResizeDoorCommand(
                    door_id=door_id,
                    room_id=room_id,
                    room_type=None if room_id else room_type,
                    floor_index=floor_idx,
                    delta_width_mm=(val_mm if is_inc else -val_mm) if (is_inc or is_dec) else None,
                    width_mm=None if (is_inc or is_dec) else val_mm,
                ),
                message="Resize door width.",
            )

        # 10. Change room type ("turn/convert/change the study into a bedroom")
        conv = re.search(r"\b(?:turn|convert|change)\s+(?:the\s+)?(.+?)\s+(?:into|to)\s+(?:a|an|the)?\s*(.+)$", raw, re.IGNORECASE)
        if conv and not _extract_length_mm(raw):
            src_txt = conv.group(1).lower()
            dst_txt = conv.group(2).lower()
            src_id = _extract_explicit_id(conv.group(1))
            src_rt = _find_rooms_mentioned(src_txt)
            dst_rt = _find_rooms_mentioned(dst_txt)
            if (src_id or src_rt) and dst_rt:
                return ParseResult(
                    status="parsed",
                    command=ChangeRoomTypeCommand(
                        room_id=src_id,
                        room_type=None if src_id else src_rt[0][1],
                        floor_index=floor_idx,
                        new_room_type=dst_rt[0][1],
                    ),
                    message=f"Convert room type to {dst_rt[0][1].value}.",
                )

        # 11. Resize room ("make the kitchen 2 feet wider", "shrink living depth by 500 mm", "set bedroom width to 4m")
        rt_hits = _find_rooms_mentioned(low)
        rid = _extract_explicit_id(raw)
        is_resize_verb = bool(
            re.search(
                r"\b(make|widen|narrow|extend|expand|enlarge|shrink|reduce|resize|set|increase|decrease|bigger|smaller|wider|narrower|deeper|longer|shorter)\b",
                low,
            )
        )
        if is_resize_verb and (rt_hits or rid or re.search(r"\broom\b", low)):
            if not rt_hits and not rid:
                return _ambig("missing_room", "Which room would you like to resize?")
            val_mm = _extract_length_mm(raw)
            is_depth = bool(re.search(r"\b(depth|deeper|long|longer|length|shorter)\b", low))
            is_width = bool(re.search(r"\b(width|wide|wider|narrow|narrower)\b", low))
            if not is_depth and not is_width:
                return _ambig(
                    "ambiguous_axis",
                    "Should I change the room's width (east-west) or depth (north-south), and by how much?",
                )
            if val_mm is None:
                return _ambig(
                    "missing_amount",
                    f"By how much (with units, e.g. 2 feet or 500 mm) should I adjust the room's {'width' if is_width else 'depth'}?",
                )
            axis = "width" if is_width else "depth"
            is_target = bool(re.search(r"\bto\s+\d", low)) and not bool(
                re.search(r"\b(by|wider|narrower|deeper|longer|shorter)\b", low)
            )
            is_shrink = bool(re.search(r"\b(narrow|narrower|shrink|reduce|decrease|shorter|smaller)\b", low))
            direction = _extract_direction(low)
            return ParseResult(
                status="parsed",
                command=ResizeRoomCommand(
                    room_id=rid,
                    room_type=None if rid else rt_hits[0][1],
                    floor_index=floor_idx,
                    axis=axis,  # type: ignore[arg-type]
                    delta_mm=None if is_target else (-val_mm if is_shrink else val_mm),
                    target_mm=val_mm if is_target else None,
                    direction=direction,
                ),
                message=f"Resize room {axis}.",
            )

        return ParseResult(
            status="unsupported",
            message=(
                f"Could not map '{raw}' to a supported edit command. "
                "Supported edits include resizing/renaming/converting/swapping rooms, resizing/removing doors, "
                "adding/resizing/removing windows, wall thickness, floor height, stair dimensions, setbacks, and undo."
            ),
        )


class OpenAICompatibleEditParser:
    """Optional LLM adapter emitting strictly validated EditCommand JSON (never raw geometry)."""

    def __init__(self, api_key: str, model: str, base_url: str = "https://api.openai.com/v1") -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")

    def parse(self, text: str) -> ParseResult:
        schema = ParseResult.model_json_schema()
        body = {
            "model": self.model,
            "temperature": 0,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Convert the user's building edit request into a ParseResult JSON containing "
                        "a typed EditCommand (never emit raw room polygons, wall coordinates, or geometry). "
                        "Convert all lengths to integer millimetres (mm). Set status='ambiguous' if unclear."
                    ),
                },
                {"role": "user", "content": text},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "ParseResult", "strict": False, "schema": schema},
            },
        }
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.URLError as exc:
            raise RuntimeError(f"LLM edit parser request failed: {exc}") from exc

        content = payload["choices"][0]["message"]["content"]
        return ParseResult.model_validate_json(content)


def validate_edit_command_payload(payload: dict) -> EditCommand:
    """Validate an untrusted dict as a typed EditCommand (rejects raw geometry keys)."""
    return _EDIT_CMD_ADAPTER.validate_python(payload)
