"""Deterministic interior design engine: auto-furniture, modular kitchen, ceiling, lighting & palettes."""

from __future__ import annotations

import math

from archmind.interior.schemas import (
    CeilingStyle,
    FalseCeilingSpec,
    InteriorDesignRequest,
    InteriorDesignResponse,
    KitchenLayout,
    LightFixture,
    PalettePreset,
    RoomInteriorPlan,
)
from archmind.models.building import BuildingModel, Floor, Furniture, Room
from archmind.models.common import FurnitureCategory, Point2D, RoomType
from archmind.validation import validate_building_model
from archmind.validation.geometry import (
    furniture_footprint,
    polygon_area_mm2,
    polygon_contains_polygon,
    polygons_overlap_positive_area,
    to_polygon,
)

PALETTES: list[PalettePreset] = [
    PalettePreset(
        key="warm_minimal",
        name="Warm Minimal",
        description="Cream lime plaster, honey oak timber & oatmeal linen.",
        wall_hex="#efeae1",
        floor_hex="#dac29e",
        accent_hex="#b45f2d",
        wood_hex="#8d633d",
        fabric_hex="#c9bfa9",
        ceiling_hex="#f7f4ee",
        wall_texture="lime_plaster",
        recommended_kelvin=3000,
    ),
    PalettePreset(
        key="courtyard_earth",
        name="Courtyard Earth",
        description="Terracotta accents, honed limestone & deep teak joinery.",
        wall_hex="#e8dfd1",
        floor_hex="#cfc5b4",
        accent_hex="#b45f2d",
        wood_hex="#6f4626",
        fabric_hex="#b5a692",
        ceiling_hex="#f4efe6",
        wall_texture="terracotta",
        recommended_kelvin=2700,
    ),
    PalettePreset(
        key="scandinavian_linen",
        name="Scandinavian Linen",
        description="Airy chalk white, pale ash flooring & soft woven linen.",
        wall_hex="#f5f3ee",
        floor_hex="#e6dfd0",
        accent_hex="#5d7267",
        wood_hex="#b0926e",
        fabric_hex="#d8d1c4",
        ceiling_hex="#fbfaf7",
        wall_texture="linen",
        recommended_kelvin=3500,
    ),
    PalettePreset(
        key="contemporary_sage",
        name="Contemporary Sage",
        description="Muted botanical sage walls, travertine stone & matte oak.",
        wall_hex="#dce4d7",
        floor_hex="#d8d2c6",
        accent_hex="#123c2d",
        wood_hex="#80654a",
        fabric_hex="#c3beb2",
        ceiling_hex="#f3f5f0",
        wall_texture="travertine",
        recommended_kelvin=3000,
    ),
    PalettePreset(
        key="classic_teak",
        name="Classic Teak",
        description="Rich fluted timber paneling, warm sandstone & bronze lighting.",
        wall_hex="#e6dccd",
        floor_hex="#c9ab82",
        accent_hex="#6e4321",
        wood_hex="#5c391d",
        fabric_hex="#a69784",
        ceiling_hex="#f1eadf",
        wall_texture="fluted_wood",
        recommended_kelvin=2700,
    ),
]

PALETTE_BY_KEY = {p.key: p for p in PALETTES}


def get_palette(key: str) -> PalettePreset:
    return PALETTE_BY_KEY.get(key, PALETTES[0])


def _bbox(room: Room) -> tuple[int, int, int, int]:
    xs = [p.x for p in room.polygon]
    ys = [p.y for p in room.polygon]
    return min(xs), min(ys), max(xs), max(ys)


def _try_add(
    room_poly,
    existing: list[tuple[Furniture, object]],
    cand: Furniture,
) -> bool:
    fp = furniture_footprint(cand.position, cand.width_mm, cand.depth_mm, cand.rotation_deg)
    if not polygon_contains_polygon(room_poly, fp):
        return False
    for _, other_fp in existing:
        if polygons_overlap_positive_area(fp, other_fp):  # type: ignore[arg-type]
            return False
    existing.append((cand, fp))
    return True


def _mk_furn(
    rid: str,
    tag: str,
    cat: FurnitureCategory,
    label: str,
    x: int,
    y: int,
    w: int,
    d: int,
    h: int,
    rot: float = 0.0,
) -> Furniture:
    return Furniture(
        id=f"{rid}_{tag}",
        room_id=rid,
        category=cat,
        label=label,
        position=Point2D(x=int(x), y=int(y)),
        width_mm=max(200, int(w)),
        depth_mm=max(200, int(d)),
        height_mm=max(100, int(h)),
        rotation_deg=rot,
    )


def auto_furnish_room(
    room: Room,
    kitchen_layout: KitchenLayout = "l_shape",
) -> tuple[list[Furniture], str | None]:
    """Generate collision-free, strictly inscribed Furniture records inside room polygon."""
    if room.is_exterior:
        return [], None

    x0, y0, x1, y1 = _bbox(room)
    w, d = x1 - x0, y1 - y0
    if w < 1000 or d < 1000:
        return [], None
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    rpoly = to_polygon(room.polygon)
    placed: list[tuple[Furniture, object]] = []
    margin = 160
    kitchen_note: str | None = None

    rt = room.room_type
    if rt == RoomType.LIVING:
        sofa_w = min(2200, max(1400, w - 1000))
        _try_add(rpoly, placed, _mk_furn(room.id, "sofa", FurnitureCategory.SOFA, "Modular sofa", cx, y0 + margin + 450, sofa_w, 850, 800))
        _try_add(rpoly, placed, _mk_furn(room.id, "table", FurnitureCategory.TABLE, "Coffee table", cx, y0 + margin + 1350, min(1100, sofa_w - 400), 600, 420))
        _try_add(rpoly, placed, _mk_furn(room.id, "media", FurnitureCategory.STORAGE, "Media console", cx, y1 - margin - 220, min(1800, w - 800), 380, 500))
        if w >= 3600:
            _try_add(rpoly, placed, _mk_furn(room.id, "armchair", FurnitureCategory.CHAIR, "Accent armchair", x0 + margin + 420, cy, 700, 700, 780))

    elif rt == RoomType.DINING:
        tbl_w = min(1600, max(900, w - 1200))
        tbl_d = min(900, max(750, d - 1200))
        _try_add(rpoly, placed, _mk_furn(room.id, "dining_tbl", FurnitureCategory.TABLE, "Dining table", cx, cy, tbl_w, tbl_d, 760))
        if d >= 2600:
            _try_add(rpoly, placed, _mk_furn(room.id, "ch1", FurnitureCategory.CHAIR, "Dining chair", cx - tbl_w // 4, cy - tbl_d // 2 - 260, 450, 420, 850))
            _try_add(rpoly, placed, _mk_furn(room.id, "ch2", FurnitureCategory.CHAIR, "Dining chair", cx + tbl_w // 4, cy - tbl_d // 2 - 260, 450, 420, 850))
            _try_add(rpoly, placed, _mk_furn(room.id, "ch3", FurnitureCategory.CHAIR, "Dining chair", cx - tbl_w // 4, cy + tbl_d // 2 + 260, 450, 420, 850))
            _try_add(rpoly, placed, _mk_furn(room.id, "ch4", FurnitureCategory.CHAIR, "Dining chair", cx + tbl_w // 4, cy + tbl_d // 2 + 260, 450, 420, 850))

    elif rt == RoomType.KITCHEN:
        c_depth = 600
        m = 80
        # North primary run (sink + prep)
        north_w = max(1200, w - 2 * m)
        _try_add(rpoly, placed, _mk_furn(room.id, "ctr_n", FurnitureCategory.KITCHEN_COUNTER, "Modular base counter (North)", cx, y1 - m - c_depth // 2, north_w, c_depth, 860))
        _try_add(rpoly, placed, _mk_furn(room.id, "sink", FurnitureCategory.SINK, "Undermount sink", x0 + m + min(650, north_w // 3), y1 - m - c_depth // 2, 560, 440, 220))
        if kitchen_layout in ("l_shape", "u_shape") and d >= 2000:
            side_d = max(800, d - c_depth - 2 * m - 250)
            _try_add(rpoly, placed, _mk_furn(room.id, "ctr_e", FurnitureCategory.KITCHEN_COUNTER, "Cooktop wing (East)", x1 - m - c_depth // 2, y1 - m - c_depth - side_d // 2 - 10, c_depth, side_d, 860))
        if kitchen_layout == "u_shape" and w >= 2400 and d >= 2200:
            side_d = max(800, d - c_depth - 2 * m - 250)
            _try_add(rpoly, placed, _mk_furn(room.id, "ctr_w", FurnitureCategory.KITCHEN_COUNTER, "Prep wing (West)", x0 + m + c_depth // 2, y1 - m - c_depth - side_d // 2 - 10, c_depth, side_d, 860))
        if kitchen_layout == "parallel" and d >= 2400:
            _try_add(rpoly, placed, _mk_furn(room.id, "ctr_s", FurnitureCategory.KITCHEN_COUNTER, "Opposite galley run (South)", cx, y0 + m + c_depth // 2, north_w, c_depth, 860))
        _try_add(rpoly, placed, _mk_furn(room.id, "fridge", FurnitureCategory.APPLIANCE, "Refrigerator", x0 + m + 360, y0 + m + 360, 680, 680, 1780))
        kitchen_note = f"{kitchen_layout.replace('_', '-').upper()} modular kitchen with north sink run & appliance bay (aisle >= {max(600, d - 2 * c_depth)} mm)."

    elif rt in (RoomType.BEDROOM, RoomType.MASTER_BEDROOM):
        is_master = rt == RoomType.MASTER_BEDROOM
        bed_w = 1800 if (is_master and w >= 3000) else min(1550, max(1000, w - 900))
        bed_d = min(2000, max(1800, d - 900))
        _try_add(rpoly, placed, _mk_furn(room.id, "bed", FurnitureCategory.BED, "King bed" if is_master else "Queen bed", cx, y1 - margin - bed_d // 2, bed_w, bed_d, 550))
        _try_add(rpoly, placed, _mk_furn(room.id, "wardrobe", FurnitureCategory.WARDROBE, "Built-in wardrobe", x0 + margin + 300, y0 + margin + min(800, (d - 600) // 2), 580, min(1600, max(900, d - 1200)), 2100))
        if w >= 3000:
            _try_add(rpoly, placed, _mk_furn(room.id, "nightstand", FurnitureCategory.STORAGE, "Bedside table", cx + bed_w // 2 + 280, y1 - margin - 260, 420, 400, 500))

    elif rt == RoomType.STUDY:
        _try_add(rpoly, placed, _mk_furn(room.id, "desk", FurnitureCategory.DESK, "Work desk", cx, y1 - margin - 320, min(1400, w - 600), 600, 750))
        _try_add(rpoly, placed, _mk_furn(room.id, "chair", FurnitureCategory.CHAIR, "Task chair", cx, y1 - margin - 920, 520, 520, 900))
        _try_add(rpoly, placed, _mk_furn(room.id, "shelf", FurnitureCategory.STORAGE, "Bookcase", x0 + margin + 200, cy, 350, min(1200, d - 800), 1900))

    elif rt in (RoomType.BATHROOM, RoomType.TOILET):
        _try_add(rpoly, placed, _mk_furn(room.id, "wc", FurnitureCategory.TOILET, "WC", x0 + 360, y1 - 420, 400, 620, 760))
        _try_add(rpoly, placed, _mk_furn(room.id, "basin", FurnitureCategory.SINK, "Vanity basin", x1 - 360, y1 - 340, 520, 420, 820))
        if rt == RoomType.BATHROOM and d >= 1800:
            _try_add(rpoly, placed, _mk_furn(room.id, "shower", FurnitureCategory.SHOWER, "Walk-in shower", x0 + 480, y0 + 480, 800, 800, 2100))

    elif rt == RoomType.PUJA:
        _try_add(rpoly, placed, _mk_furn(room.id, "altar", FurnitureCategory.STORAGE, "Puja mandir unit", cx, y1 - 280, min(900, w - 300), 380, 1200))

    return [item for item, _ in placed], kitchen_note


def design_false_ceiling(room: Room, floor: Floor, style: CeilingStyle, kelvin: int) -> FalseCeilingSpec:
    drop_map: dict[CeilingStyle, tuple[int, str, str]] = {
        "flat": (0, "Painted RCC slab", "Clean minimal soffit with recessed downlights."),
        "cove_perimeter": (140, "12.5 mm Gypsum board on GI channels", "Perimeter LED cove trough around recessed central field."),
        "tray": (160, "Dual-tier POP / Gypsum board", "Framed tray recess highlighting central seating or bed zone."),
        "timber_baffle": (180, "Acoustic timber slats over matte backing", "Warm linear wood ceiling rhythm with hidden strip uplights."),
    }
    drop_mm, mat, note = drop_map[style]
    clear_h = room.ceiling_height_mm or floor.ceiling_height_mm
    return FalseCeilingSpec(
        room_id=room.id,
        style=style,
        drop_mm=drop_mm,
        finished_height_mm=max(2400, clear_h - drop_mm),
        material=mat,
        cove_kelvin=kelvin if style in ("cove_perimeter", "tray") else None,
        notes=note,
    )


def place_lighting_fixtures(
    room: Room,
    floor: Floor,
    ceiling: FalseCeilingSpec,
    kelvin: int,
) -> list[LightFixture]:
    if room.is_exterior:
        return []
    x0, y0, x1, y1 = _bbox(room)
    w, d = x1 - x0, y1 - y0
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    area_m2 = max(1.0, polygon_area_mm2(to_polygon(room.polygon)) / 1_000_000.0)
    z_mount = floor.elevation_mm + ceiling.finished_height_mm
    fixtures: list[LightFixture] = []

    # 2x2 or 1x2 downlight grid scaled to room dimensions
    cols = 2 if w >= 2400 else 1
    rows = 2 if d >= 2400 else 1
    idx = 1
    for r in range(rows):
        for c in range(cols):
            px = int(x0 + (w * (c + 0.5)) / cols)
            py = int(y0 + (d * (r + 0.5)) / rows)
            fixtures.append(
                LightFixture(
                    id=f"{room.id}_dl{idx}",
                    room_id=room.id,
                    kind="downlight",
                    position=Point2D(x=px, y=py),
                    mount_z_mm=z_mount,
                    kelvin=kelvin,
                    lumens=int(round((area_m2 * 150) / (rows * cols))),
                )
            )
            idx += 1

    # Feature pendant for social / culinary focal spaces
    if room.room_type in (RoomType.LIVING, RoomType.DINING, RoomType.KITCHEN):
        fixtures.append(
            LightFixture(
                id=f"{room.id}_pend",
                room_id=room.id,
                kind="pendant",
                position=Point2D(x=cx, y=cy),
                mount_z_mm=z_mount - 650,
                kelvin=max(2700, kelvin - 300),
                lumens=900,
            )
        )

    if ceiling.style in ("cove_perimeter", "tray"):
        fixtures.append(
            LightFixture(
                id=f"{room.id}_cove",
                room_id=room.id,
                kind="cove_strip",
                position=Point2D(x=cx, y=cy),
                mount_z_mm=z_mount + max(40, ceiling.drop_mm // 2),
                kelvin=ceiling.cove_kelvin or kelvin,
                lumens=int(round(area_m2 * 90)),
            )
        )

    if room.room_type in (RoomType.BEDROOM, RoomType.MASTER_BEDROOM, RoomType.LIVING):
        fixtures.append(
            LightFixture(
                id=f"{room.id}_sconce",
                room_id=room.id,
                kind="wall_sconce",
                position=Point2D(x=x0 + 180, y=cy),
                mount_z_mm=floor.elevation_mm + 1650,
                kelvin=2700,
                lumens=380,
            )
        )

    return fixtures


def design_interior(req: InteriorDesignRequest) -> InteriorDesignResponse:
    """Apply interior design (auto-furniture, modular kitchen, false ceiling, lights, palette)."""
    palette = get_palette(req.palette_key)
    texture = req.wall_texture or palette.wall_texture
    warnings: list[str] = []
    room_plans: list[RoomInteriorPlan] = []
    updated_floors: list[Floor] = []

    for floor in req.model.floors:
        new_furniture = list(floor.furniture)
        for room in floor.rooms:
            if room.is_exterior:
                continue
            targeted = req.target_room_id is None or req.target_room_id == room.id
            kitchen_note: str | None = None

            if targeted and req.auto_furnish:
                # Replace ONLY targeted room's furniture (room-specific redesign!).
                new_furniture = [f for f in new_furniture if f.room_id != room.id]
                gen_items, kitchen_note = auto_furnish_room(room, kitchen_layout=req.kitchen_layout)
                new_furniture.extend(gen_items)
                if not gen_items and room.room_type not in (RoomType.HALLWAY, RoomType.CORRIDOR, RoomType.FOYER, RoomType.STAIRCASE, RoomType.UTILITY):
                    warnings.append(f"Room '{room.name}' was too tight for default furniture preset.")

            ceiling = design_false_ceiling(room, floor, req.ceiling_style, palette.recommended_kelvin)
            lights = place_lighting_fixtures(room, floor, ceiling, palette.recommended_kelvin)
            count_for_room = sum(1 for f in new_furniture if f.room_id == room.id)

            if targeted:
                room_plans.append(
                    RoomInteriorPlan(
                        room_id=room.id,
                        room_name=room.name,
                        floor_index=floor.index,
                        palette_key=palette.key,
                        wall_texture=texture,
                        kitchen_layout=req.kitchen_layout if room.room_type == RoomType.KITCHEN else None,
                        kitchen_work_triangle_note=kitchen_note,
                        ceiling=ceiling,
                        lights=lights,
                        furniture_count=count_for_room,
                    )
                )

        updated_floors.append(floor.model_copy(update={"furniture": new_furniture}))

    updated_model = req.model.model_copy(update={"floors": updated_floors})
    val = validate_building_model(updated_model)
    if not val.is_valid:
        for iss in val.issues[:5]:
            warnings.append(f"[{iss.code}] {iss.message}")

    return InteriorDesignResponse(
        model=updated_model,
        palette=palette,
        room_plans=room_plans,
        validation_valid=val.is_valid,
        warnings=warnings,
    )
