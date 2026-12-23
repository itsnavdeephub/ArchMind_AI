"""Structured version-to-version comparison across geometry, rules, and costs."""

from __future__ import annotations

from typing import Any

from archmind.models.building import BuildingModel
from archmind.validation.geometry import bbox, polygon_area_mm2, to_polygon


def _room_map(model: BuildingModel) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for floor in model.floors:
        for room in floor.rooms:
            fpoly = to_polygon(room.polygon)
            x0, y0, x1, y1 = bbox(fpoly)
            out[room.id] = {
                "id": room.id,
                "name": room.name,
                "room_type": room.room_type.value,
                "floor_index": floor.index,
                "width_mm": int(x1 - x0),
                "depth_mm": int(y1 - y0),
                "area_m2": round(polygon_area_mm2(fpoly) / 1_000_000.0, 2),
            }
    return out


def compare_versions(v_from: dict[str, Any], v_to: dict[str, Any]) -> dict[str, Any]:
    """Compare two stored project version dicts and return exact diffs."""
    m_old = BuildingModel.model_validate(v_from["model"])
    m_new = BuildingModel.model_validate(v_to["model"])

    old_rooms = _room_map(m_old)
    new_rooms = _room_map(m_new)
    room_changes: list[dict[str, Any]] = []
    for rid in sorted(set(old_rooms) | set(new_rooms)):
        if rid not in old_rooms:
            room_changes.append({"room_id": rid, "change": "added", "after": new_rooms[rid]})
        elif rid not in new_rooms:
            room_changes.append({"room_id": rid, "change": "removed", "before": old_rooms[rid]})
        elif old_rooms[rid] != new_rooms[rid]:
            room_changes.append(
                {
                    "room_id": rid,
                    "change": "modified",
                    "before": old_rooms[rid],
                    "after": new_rooms[rid],
                    "area_delta_m2": round(new_rooms[rid]["area_m2"] - old_rooms[rid]["area_m2"], 2),
                }
            )

    opening_deltas = {
        "doors_delta": sum(len(f.doors) for f in m_new.floors) - sum(len(f.doors) for f in m_old.floors),
        "windows_delta": sum(len(f.windows) for f in m_new.floors) - sum(len(f.windows) for f in m_old.floors),
    }

    rule_changes: list[dict[str, Any]] = []
    if v_from.get("rule_report") and v_to.get("rule_report"):
        old_r = {r["rule_id"]: r for r in v_from["rule_report"]["results"]}
        for nr in v_to["rule_report"]["results"]:
            or_ = old_r.get(nr["rule_id"])
            if or_ and (or_["status"] != nr["status"] or or_["measured_value"] != nr["measured_value"]):
                rule_changes.append(
                    {
                        "rule_id": nr["rule_id"],
                        "old_status": or_["status"],
                        "new_status": nr["status"],
                        "old_measured": or_["measured_value"],
                        "new_measured": nr["measured_value"],
                    }
                )

    cost_changes: list[dict[str, Any]] = []
    total_delta: dict[str, float | None] = {"low": None, "expected": None, "high": None}
    c_old = v_from.get("cost_estimate")
    c_new = v_to.get("cost_estimate")
    if c_old and c_new:
        old_i = {i["item_key"]: i for i in c_old["items"]}
        for ni in c_new["items"]:
            oi = old_i.get(ni["item_key"])
            if oi and (abs(ni["quantity"] - oi["quantity"]) > 1e-6 or ni["cost_expected"] != oi["cost_expected"]):
                cost_changes.append(
                    {
                        "item_key": ni["item_key"],
                        "unit": ni["unit"],
                        "old_qty": oi["quantity"],
                        "new_qty": ni["quantity"],
                        "qty_delta": round(ni["quantity"] - oi["quantity"], 4),
                        "old_expected": oi["cost_expected"],
                        "new_expected": ni["cost_expected"],
                    }
                )
        for k in ("low", "expected", "high"):
            ok = c_old.get(f"total_{k}")
            nk = c_new.get(f"total_{k}")
            if ok is not None and nk is not None:
                total_delta[k] = round(nk - ok, 2)

    return {
        "from_version": v_from["version"],
        "to_version": v_to["version"],
        "room_changes": room_changes,
        "opening_deltas": opening_deltas,
        "rule_changes": rule_changes,
        "cost_changes": cost_changes,
        "total_cost_delta": total_delta,
    }
