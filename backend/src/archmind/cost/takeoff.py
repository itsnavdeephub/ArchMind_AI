"""Exact quantity takeoff calculator derived solely from BuildingModel (mm -> m, m2, m3, kg)."""

from __future__ import annotations

import math

from archmind.cost.schemas import QuantityItem, TakeoffAssumptions
from archmind.models.building import BuildingModel
from archmind.validation.geometry import polygon_area_mm2, to_polygon

MM_TO_M = 1e-3
MM2_TO_M2 = 1e-6


def _wall_length_m(wall) -> float:
    return math.hypot(wall.end.x - wall.start.x, wall.end.y - wall.start.y) * MM_TO_M


def calculate_quantities(
    model: BuildingModel,
    assumptions: TakeoffAssumptions | None = None,
) -> tuple[list[QuantityItem], list[str]]:
    """Compute all 8 concept-stage construction quantities and list every assumption."""
    cfg = assumptions or TakeoffAssumptions()
    sorted_floors = sorted(model.floors, key=lambda f: f.index)

    # 1. Floor and roof slab concrete
    floor_slab_vol_m3 = 0.0
    enclosed_area_all_floors_m2 = 0.0
    total_flooring_area_m2 = 0.0
    wall_gross_area_one_side_m2 = 0.0
    wall_gross_vol_m3 = 0.0
    opening_area_m2 = 0.0
    opening_vol_m3 = 0.0
    door_count = 0
    door_area_m2 = 0.0
    window_count = 0
    window_area_m2 = 0.0

    for floor in sorted_floors:
        enclosed_area_m2 = sum(
            polygon_area_mm2(to_polygon(r.polygon)) * MM2_TO_M2
            for r in floor.rooms
            if not r.is_exterior
        )
        all_room_area_m2 = sum(
            polygon_area_mm2(to_polygon(r.polygon)) * MM2_TO_M2
            for r in floor.rooms
        )
        enclosed_area_all_floors_m2 += enclosed_area_m2
        total_flooring_area_m2 += all_room_area_m2 if cfg.include_exterior_flooring else enclosed_area_m2
        floor_slab_vol_m3 += enclosed_area_m2 * (floor.slab_thickness_mm * MM_TO_M)

        wall_by_id = {w.id: w for w in floor.walls}
        for wall in floor.walls:
            w_len = _wall_length_m(wall)
            w_h = wall.height_mm * MM_TO_M
            w_t = wall.thickness_mm * MM_TO_M
            wall_gross_area_one_side_m2 += w_len * w_h
            wall_gross_vol_m3 += w_len * w_t * w_h

        for door in floor.doors:
            d_area = (door.width_mm * MM_TO_M) * (door.height_mm * MM_TO_M)
            door_count += 1
            door_area_m2 += d_area
            opening_area_m2 += d_area
            if door.wall_id in wall_by_id:
                opening_vol_m3 += d_area * (wall_by_id[door.wall_id].thickness_mm * MM_TO_M)

        for win in floor.windows:
            win_area = (win.width_mm * MM_TO_M) * (win.height_mm * MM_TO_M)
            window_count += 1
            window_area_m2 += win_area
            opening_area_m2 += win_area
            if win.wall_id in wall_by_id:
                opening_vol_m3 += win_area * (wall_by_id[win.wall_id].thickness_mm * MM_TO_M)

    top_floor = sorted_floors[-1]
    top_enclosed_m2 = sum(
        polygon_area_mm2(to_polygon(r.polygon)) * MM2_TO_M2
        for r in top_floor.rooms
        if not r.is_exterior
    )
    roof_slab_vol_m3 = (
        top_enclosed_m2 * (top_floor.slab_thickness_mm * MM_TO_M)
        if cfg.include_top_roof_slab
        else 0.0
    )

    stair_vol_m3 = 0.0
    for stair in model.stairs:
        st_area_m2 = polygon_area_mm2(to_polygon(stair.footprint)) * MM2_TO_M2
        avg_thick_m = (cfg.stair_waist_slab_thickness_mm + stair.riser_height_mm / 2.0) * MM_TO_M
        stair_vol_m3 += st_area_m2 * avg_thick_m

    base_slab_concrete_m3 = floor_slab_vol_m3 + roof_slab_vol_m3
    frame_allowance_m3 = base_slab_concrete_m3 * cfg.structural_frame_concrete_factor
    total_concrete_m3 = base_slab_concrete_m3 + stair_vol_m3 + frame_allowance_m3

    # 2. Steel by stated thumb rule
    steel_kg = total_concrete_m3 * cfg.steel_kg_per_m3_concrete

    # 3. Net masonry volume
    masonry_m3 = max(0.0, wall_gross_vol_m3 - opening_vol_m3)

    # 4. Plaster area (both wall faces minus openings + optional enclosed ceilings)
    net_wall_both_faces_m2 = max(0.0, 2.0 * (wall_gross_area_one_side_m2 - opening_area_m2))
    ceiling_plaster_m2 = enclosed_area_all_floors_m2 if cfg.include_ceiling_plaster else 0.0
    plaster_m2 = net_wall_both_faces_m2 + ceiling_plaster_m2

    # 5. Paint area (matching plastered walls + optional enclosed ceilings)
    ceiling_paint_m2 = enclosed_area_all_floors_m2 if cfg.include_ceiling_paint else 0.0
    paint_m2 = net_wall_both_faces_m2 + ceiling_paint_m2

    items = [
        QuantityItem(
            item_key="concrete",
            label="Reinforced Concrete (slabs, stairs & frame allowance)",
            quantity=round(total_concrete_m3, 4),
            unit="m3",
            formula_summary=(
                "floor_slabs + roof_slab + stairs + "
                f"{cfg.structural_frame_concrete_factor * 100:.0f}% frame/foundation thumb rule"
            ),
            details={
                "floor_slab_vol_m3": round(floor_slab_vol_m3, 4),
                "roof_slab_vol_m3": round(roof_slab_vol_m3, 4),
                "stair_vol_m3": round(stair_vol_m3, 4),
                "frame_allowance_m3": round(frame_allowance_m3, 4),
            },
        ),
        QuantityItem(
            item_key="steel",
            label="Reinforcement Steel (thumb rule)",
            quantity=round(steel_kg, 2),
            unit="kg",
            formula_summary=f"concrete_m3 * {cfg.steel_kg_per_m3_concrete:.1f} kg/m3 thumb rule",
            details={"kg_per_m3_concrete": cfg.steel_kg_per_m3_concrete},
        ),
        QuantityItem(
            item_key="masonry",
            label="Wall Masonry (net of openings)",
            quantity=round(masonry_m3, 4),
            unit="m3",
            formula_summary="sum(wall_len * thickness * height) - sum(opening_area * wall_thickness)",
            details={
                "gross_wall_vol_m3": round(wall_gross_vol_m3, 4),
                "opening_deduction_m3": round(opening_vol_m3, 4),
            },
        ),
        QuantityItem(
            item_key="plaster",
            label="Cement Plaster (both wall faces & ceilings)",
            quantity=round(plaster_m2, 4),
            unit="m2",
            formula_summary="2 * (wall_gross_area - opening_area) + enclosed_ceiling_area",
            details={
                "net_wall_both_faces_m2": round(net_wall_both_faces_m2, 4),
                "ceiling_plaster_m2": round(ceiling_plaster_m2, 4),
            },
        ),
        QuantityItem(
            item_key="flooring",
            label="Flooring",
            quantity=round(total_flooring_area_m2, 4),
            unit="m2",
            formula_summary="sum(room_polygon_area)" + (" (incl. exterior)" if cfg.include_exterior_flooring else " (enclosed rooms)"),
        ),
        QuantityItem(
            item_key="paint",
            label="Wall & Ceiling Paint",
            quantity=round(paint_m2, 4),
            unit="m2",
            formula_summary="net_wall_both_faces + enclosed_ceiling_area (finish coats per rate)",
        ),
        QuantityItem(
            item_key="doors",
            label="Doors (frames & shutters)",
            quantity=float(door_count),
            unit="count",
            formula_summary="count(floors[*].doors)",
            details={"total_area_m2": round(door_area_m2, 4)},
        ),
        QuantityItem(
            item_key="windows",
            label="Windows & Ventilators",
            quantity=float(window_count),
            unit="count",
            formula_summary="count(floors[*].windows)",
            details={"total_area_m2": round(window_area_m2, 4)},
        ),
    ]

    assumptions_list = [
        "All dimensions converted from canonical integer millimetres (mm) in BuildingModel.",
        f"Concrete includes floor slabs over enclosed rooms"
        + (" plus a top-floor roof slab" if cfg.include_top_roof_slab else " (excluding roof slab)")
        + f" plus {cfg.structural_frame_concrete_factor * 100:.0f}% thumb-rule allowance for footings, columns, and beams (replace with structural design).",
        f"Steel is estimated by concept-stage thumb rule at {cfg.steel_kg_per_m3_concrete:.1f} kg per m3 of concrete (replace with engineer bar-bending schedule).",
        f"Stair concrete uses footprint area * ({cfg.stair_waist_slab_thickness_mm} mm waist slab + riser_height/2).",
        "Masonry uses wall centerline length * thickness * height minus exact door and window opening volumes.",
        "Plaster and paint measure both wall faces net of door/window openings (jamb reveals excluded)"
        + (" plus enclosed ceiling areas." if cfg.include_ceiling_plaster else " (ceilings excluded)."),
        "Flooring sums "
        + ("all room polygons including open/exterior spaces." if cfg.include_exterior_flooring else "enclosed room polygons only (is_exterior=false)."),
        "Doors and windows are counted per opening unit; verify unit rate alignment with frame/shutter/glazing specs.",
        "Concept-stage estimate only — must be reviewed by a licensed engineer or quantity surveyor before tendering/construction.",
    ]
    return items, assumptions_list
