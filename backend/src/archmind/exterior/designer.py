"""Deterministic exterior architectural design engine derived from the canonical BuildingModel.

Every dimension is computed in integer millimetres (mm) inside the plot-local frame:
origin (0, 0) at south-west, +X east, +Y north, +Z up.
Compound wall heights, curb cuts, and landscape/material assumptions carry UNVERIFIED
disclaimers pending local municipal bylaws and vendor quotes.
"""

from __future__ import annotations

from archmind.exterior.schemas import (
    BalconyRailingStyle,
    BalconyTerraceSpec,
    BoundarySegment,
    BoundaryWallSpec,
    ExteriorDesignPlan,
    ExteriorDesignRequest,
    ExteriorLightFixture,
    ExteriorMaterialKey,
    FacadeElement,
    FacadeMaterialPreset,
    FacadeStyleKey,
    FacadeStylePreset,
    GardenZone,
    GateType,
    LandscapePreset,
    LandscapingSpec,
    ParkingBaySpec,
    ParkingDrivewaySpec,
    ParkingSurface,
    TerraceFeatureStyle,
    TreePlacement,
)
from archmind.models.building import BuildingModel, Floor
from archmind.models.common import PlotSide, Point2D, VerificationStatus

EXTERIOR_MATERIALS: list[FacadeMaterialPreset] = [
    FacadeMaterialPreset(
        key="limestone",
        name="Honed Limestone",
        description="Warm buff limestone cladding with natural travertine plinth and teak soffits.",
        wall_hex="#e9e1d2",
        plinth_hex="#cfc4b2",
        parapet_hex="#dcd3c3",
        accent_hex="#b45f2d",
        wood_hex="#7c4f28",
        roof_hex="#c6beb0",
        metal_hex="#2d3338",
        roughness=0.82,
    ),
    FacadeMaterialPreset(
        key="brick",
        name="Exposed Brick",
        description="Kiln-fired terracotta wire-cut brick paired with lime mortar and dark steel frames.",
        wall_hex="#b96846",
        plinth_hex="#68625c",
        parapet_hex="#c6805f",
        accent_hex="#8f4528",
        wood_hex="#6e4321",
        roof_hex="#a66447",
        metal_hex="#25292e",
        roughness=0.90,
    ),
    FacadeMaterialPreset(
        key="teak",
        name="Teak & Cream Plaster",
        description="Warm mineral plaster volumes accented with vertical seasoned teak slats.",
        wall_hex="#efe7d8",
        plinth_hex="#a69783",
        parapet_hex="#8a5b32",
        accent_hex="#7b4c24",
        wood_hex="#7b4c24",
        roof_hex="#bdb2a0",
        metal_hex="#2e2d2c",
        roughness=0.78,
    ),
    FacadeMaterialPreset(
        key="basalt",
        name="Basalt & Concrete",
        description="Architectural charcoal basalt stone, board-formed concrete and bronze trims.",
        wall_hex="#666d74",
        plinth_hex="#43494f",
        parapet_hex="#4e555d",
        accent_hex="#a47c4f",
        wood_hex="#6c4d31",
        roof_hex="#555b62",
        metal_hex="#1f2328",
        roughness=0.85,
    ),
    FacadeMaterialPreset(
        key="sandstone",
        name="Agra Sandstone",
        description="Hand-dressed warm rose-ochre sandstone ideal for traditional & heritage facades.",
        wall_hex="#d8b288",
        plinth_hex="#9e7f61",
        parapet_hex="#c49b72",
        accent_hex="#8f472e",
        wood_hex="#5f3b1f",
        roof_hex="#b6875c",
        metal_hex="#332e2b",
        roughness=0.86,
    ),
    FacadeMaterialPreset(
        key="lime_plaster",
        name="Chalk Lime Plaster",
        description="Breathable off-white mineral lime render suited to minimalist & courtyard homes.",
        wall_hex="#f3f0e8",
        plinth_hex="#c9c4ba",
        parapet_hex="#e6e2da",
        accent_hex="#5a6b5c",
        wood_hex="#997652",
        roof_hex="#d4d0c7",
        metal_hex="#3a3d40",
        roughness=0.88,
    ),
]

FACADE_STYLES: list[FacadeStylePreset] = [
    FacadeStylePreset(
        key="indian_contemporary",
        name="Indian Contemporary",
        region_note="Tropical & North/South India climate-responsive",
        description="Deep chajja sunshades, terracotta jali privacy screens, veranda plinth & warm teak louvers.",
        default_material="limestone",
        default_gate="timber_louvre",
        default_railing="terracotta_jali",
        default_terrace="pergola_garden",
        default_landscape="lush_courtyard",
        has_jali_screens=True,
        has_chajja_overhangs=True,
        has_timber_louvers=True,
        has_stone_banding=True,
        recommended_kelvin=2700,
    ),
    FacadeStylePreset(
        key="modern",
        name="Modern",
        region_note="Contemporary urban residential",
        description="Bold cantilevered floor slabs, dark steel window fins, horizontal wood soffits & crisp glazing.",
        default_material="basalt",
        default_gate="sliding_slat",
        default_railing="glass",
        default_terrace="lounge_deck",
        default_landscape="tropical_minimal",
        has_timber_louvers=True,
        has_stone_banding=True,
        recommended_kelvin=3000,
    ),
    FacadeStylePreset(
        key="traditional",
        name="Traditional",
        region_note="Classic courtyard & heritage detailing",
        description="Projected sloped eaves, rhythmic corner pilasters, sandstone bands & ornate metalwork.",
        default_material="sandstone",
        default_gate="ornate_iron",
        default_railing="masonry_parapet",
        default_terrace="planter_parapet",
        default_landscape="lawn_hedge",
        has_chajja_overhangs=True,
        has_pitched_eaves=True,
        has_stone_banding=True,
        recommended_kelvin=2700,
    ),
    FacadeStylePreset(
        key="luxury",
        name="Luxury",
        region_note="Signature double-height villa expression",
        description="Grand travertine framing piers, bronze accent bands, layered planters & theatrical dusk lighting.",
        default_material="teak",
        default_gate="double_swing",
        default_railing="glass",
        default_terrace="pergola_garden",
        default_landscape="lush_courtyard",
        has_timber_louvers=True,
        has_stone_banding=True,
        recommended_kelvin=2700,
    ),
    FacadeStylePreset(
        key="minimalist",
        name="Minimalist",
        region_note="Quiet sculptural massing",
        description="Pure lime-plaster planes, recessed shadow gaps, frameless glass railings & calm gravel garden.",
        default_material="lime_plaster",
        default_gate="sliding_slat",
        default_railing="glass",
        default_terrace="solar_minimal",
        default_landscape="zen_gravel",
        recommended_kelvin=3000,
    ),
]

SURFACE_HEX: dict[ParkingSurface, str] = {
    "cobble_paver": "#8b8378",
    "concrete_grid": "#9fa3a6",
    "permeable_grass": "#6d8560",
    "granite_strip": "#5e6266",
}

LANDSCAPE_PALETTES: dict[LandscapePreset, tuple[str, str, list[str]]] = {
    "lush_courtyard": ("#6b8e58", "#8f7a5f", ["Neem / Frangipani shade tree", "Bougainvillea", "Areca palm", "Vetiver grass"]),
    "tropical_minimal": ("#5c7c4e", "#b8b0a2", ["Plumeria (Champa)", "Bird of paradise", "Ficus panda", "Ornamental grasses"]),
    "zen_gravel": ("#c9c2b4", "#707864", ["Sculpted olive / bamboo", "Mondo grass", "River pebble swale", "Agave"]),
    "lawn_hedge": ("#729855", "#8a7054", ["Ashoka hedge", "Mango / Jamun accent", "Ixora border", "Bermuda / Zoysia lawn"]),
}

Rect = tuple[int, int, int, int]


def _rect_of_points(pts: list[Point2D]) -> Rect:
    xs = [p.x for p in pts]
    ys = [p.y for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def _inside_any(x: int, y: int, rects: list[Rect], pad: int = 0) -> bool:
    return any((r[0] - pad) <= x <= (r[2] + pad) and (r[1] - pad) <= y <= (r[3] + pad) for r in rects)


def _rect_poly(x0: int, y0: int, x1: int, y1: int) -> list[Point2D]:
    return [Point2D(x=x0, y=y0), Point2D(x=x1, y=y0), Point2D(x=x1, y=y1), Point2D(x=x0, y=y1)]


def _env_union(rects: list[Rect], fallback_w: int, fallback_d: int) -> Rect:
    if not rects:
        return (int(fallback_w * 0.15), int(fallback_d * 0.15), int(fallback_w * 0.85), int(fallback_d * 0.85))
    return (
        min(r[0] for r in rects),
        min(r[1] for r in rects),
        max(r[2] for r in rects),
        max(r[3] for r in rects),
    )


def _build_driveway_and_parking(
    model: BuildingModel,
    env: Rect,
    surface: ParkingSurface,
    carport_canopy: bool,
) -> tuple[ParkingDrivewaySpec, Rect, int, int]:
    """Compute road-side driveway apron & bays in integer mm. Returns (spec, rect, gate_start, gate_end)."""
    w = model.plot.width_mm
    d = model.plot.depth_mm
    road = model.plot.road_side
    spaces = max(1, min(2, model.requirements.parking_spaces or 1))
    bay_w = 2500
    bay_d = 5000
    gate_w = min(w - 1600, max(3200, spaces * 2600)) if road in (PlotSide.NORTH, PlotSide.SOUTH) else min(d - 1600, max(3200, spaces * 2600))
    gate_w = max(2400, min(5600, gate_w))

    bays: list[ParkingBaySpec] = []
    if road == PlotSide.SOUTH:
        x1 = w - 400
        x0 = max(400, x1 - gate_w)
        y0 = 0
        y1 = min(d, max(2600, env[1] + 200))
        drv_rect = (x0, y0, x1, y1)
        bay_depth_eff = max(4500, min(bay_d, y1)) if y1 >= 4500 else 4500
        bays.append(
            ParkingBaySpec(
                id="bay_1",
                center_mm=Point2D(x=(x0 + x1) // 2, y=max(bay_depth_eff // 2, y1 // 2)),
                width_mm=max(2300, min(bay_w, x1 - x0)),
                depth_mm=bay_depth_eff,
                orientation="along_y",
            )
        )
        g0, g1 = x0, x1
    elif road == PlotSide.NORTH:
        x1 = w - 400
        x0 = max(400, x1 - gate_w)
        y1 = d
        y0 = max(0, min(d - 2600, env[3] - 200))
        drv_rect = (x0, y0, x1, y1)
        bay_depth_eff = max(4500, min(bay_d, y1 - y0)) if (y1 - y0) >= 4500 else 4500
        bays.append(
            ParkingBaySpec(
                id="bay_1",
                center_mm=Point2D(x=(x0 + x1) // 2, y=min(d - bay_depth_eff // 2, (y0 + y1) // 2)),
                width_mm=max(2300, min(bay_w, x1 - x0)),
                depth_mm=bay_depth_eff,
                orientation="along_y",
            )
        )
        g0, g1 = x0, x1
    elif road == PlotSide.EAST:
        y0 = 400
        y1 = min(d - 400, y0 + gate_w)
        x1 = w
        x0 = max(0, min(w - 2600, env[2] - 200))
        drv_rect = (x0, y0, x1, y1)
        bay_depth_eff = max(4500, min(bay_d, x1 - x0)) if (x1 - x0) >= 4500 else 4500
        bays.append(
            ParkingBaySpec(
                id="bay_1",
                center_mm=Point2D(x=min(w - bay_depth_eff // 2, (x0 + x1) // 2), y=(y0 + y1) // 2),
                width_mm=max(2300, min(bay_w, y1 - y0)),
                depth_mm=bay_depth_eff,
                orientation="along_x",
            )
        )
        g0, g1 = y0, y1
    else:  # WEST
        y0 = 400
        y1 = min(d - 400, y0 + gate_w)
        x0 = 0
        x1 = min(w, max(2600, env[0] + 200))
        drv_rect = (x0, y0, x1, y1)
        bay_depth_eff = max(4500, min(bay_d, x1 - x0)) if (x1 - x0) >= 4500 else 4500
        bays.append(
            ParkingBaySpec(
                id="bay_1",
                center_mm=Point2D(x=max(bay_depth_eff // 2, (x0 + x1) // 2), y=(y0 + y1) // 2),
                width_mm=max(2300, min(bay_w, y1 - y0)),
                depth_mm=bay_depth_eff,
                orientation="along_x",
            )
        )
        g0, g1 = y0, y1

    if spaces >= 2:
        if road in (PlotSide.NORTH, PlotSide.SOUTH) and (drv_rect[2] - drv_rect[0]) >= 4600:
            mid_x = (drv_rect[0] + drv_rect[2]) // 2
            bays[0] = ParkingBaySpec(
                id="bay_1",
                center_mm=Point2D(x=(drv_rect[0] + mid_x) // 2, y=bays[0].center_mm.y),
                width_mm=max(2300, mid_x - drv_rect[0] - 100),
                depth_mm=bays[0].depth_mm,
                orientation="along_y",
            )
            bays.append(
                ParkingBaySpec(
                    id="bay_2",
                    center_mm=Point2D(x=(mid_x + drv_rect[2]) // 2, y=bays[0].center_mm.y),
                    width_mm=max(2300, drv_rect[2] - mid_x - 100),
                    depth_mm=bays[0].depth_mm,
                    orientation="along_y",
                )
            )
        elif road in (PlotSide.EAST, PlotSide.WEST) and (drv_rect[3] - drv_rect[1]) >= 4600:
            mid_y = (drv_rect[1] + drv_rect[3]) // 2
            bays[0] = ParkingBaySpec(
                id="bay_1",
                center_mm=Point2D(x=bays[0].center_mm.x, y=(drv_rect[1] + mid_y) // 2),
                width_mm=max(2300, mid_y - drv_rect[1] - 100),
                depth_mm=bays[0].depth_mm,
                orientation="along_x",
            )
            bays.append(
                ParkingBaySpec(
                    id="bay_2",
                    center_mm=Point2D(x=bays[0].center_mm.x, y=(mid_y + drv_rect[3]) // 2),
                    width_mm=max(2300, drv_rect[3] - mid_y - 100),
                    depth_mm=bays[0].depth_mm,
                    orientation="along_x",
                )
            )

    avail_depth = (drv_rect[3] - drv_rect[1]) if road in (PlotSide.NORTH, PlotSide.SOUTH) else (drv_rect[2] - drv_rect[0])
    compliance_note = (
        f"{len(bays)} bay(s) sized inside plot apron ({avail_depth / 1000:.2f} m deep). "
        "Confirm municipal curb cut, turning radius & mandatory bay sizes — UNVERIFIED."
    )
    if avail_depth < 4800:
        compliance_note = (
            f"Note: front setback ({avail_depth / 1000:.2f} m) is shallower than a typical 5.0 m car bay — "
            "extend into a stilt/recessed parking porch or confirm bylaw setback (UNVERIFIED)."
        )

    spec = ParkingDrivewaySpec(
        surface=surface,
        surface_hex=SURFACE_HEX[surface],
        driveway_polygon_mm=_rect_poly(*drv_rect),
        bays=bays,
        carport_canopy=carport_canopy,
        canopy_height_mm=2750,
        ev_conduit_note="Provision 32A 3-phase conduit stub at gate pier / parking column for future EV charger.",
        source_status=VerificationStatus.UNVERIFIED,
        compliance_note=compliance_note,
    )
    return spec, drv_rect, g0, g1


def _build_boundary_wall(
    model: BuildingModel,
    height_mm: int,
    gate_type: GateType,
    g0: int,
    g1: int,
    mat: FacadeMaterialPreset,
) -> BoundaryWallSpec:
    w = model.plot.width_mm
    d = model.plot.depth_mm
    road = model.plot.road_side
    t = 200
    segments: list[BoundarySegment] = []
    piers: list[Point2D] = [Point2D(x=0, y=0), Point2D(x=w, y=0), Point2D(x=w, y=d), Point2D(x=0, y=d)]

    def add_edge(side: PlotSide, p_start: Point2D, p_end: Point2D) -> None:
        if side != road:
            segments.append(BoundarySegment(id=f"bw_{side.value}", side=side, start_mm=p_start, end_mm=p_end, height_mm=height_mm, thickness_mm=t))
            return
        if side in (PlotSide.SOUTH, PlotSide.NORTH):
            y = p_start.y
            if g0 > 150:
                segments.append(BoundarySegment(id=f"bw_{side.value}_a", side=side, start_mm=Point2D(x=0, y=y), end_mm=Point2D(x=g0, y=y), height_mm=height_mm, thickness_mm=t))
            if g1 < w - 150:
                segments.append(BoundarySegment(id=f"bw_{side.value}_b", side=side, start_mm=Point2D(x=g1, y=y), end_mm=Point2D(x=w, y=y), height_mm=height_mm, thickness_mm=t))
            piers.extend([Point2D(x=g0, y=y), Point2D(x=g1, y=y)])
        else:
            x = p_start.x
            if g0 > 150:
                segments.append(BoundarySegment(id=f"bw_{side.value}_a", side=side, start_mm=Point2D(x=x, y=0), end_mm=Point2D(x=x, y=g0), height_mm=height_mm, thickness_mm=t))
            if g1 < d - 150:
                segments.append(BoundarySegment(id=f"bw_{side.value}_b", side=side, start_mm=Point2D(x=x, y=g1), end_mm=Point2D(x=x, y=d), height_mm=height_mm, thickness_mm=t))
            piers.extend([Point2D(x=x, y=g0), Point2D(x=x, y=g1)])

    add_edge(PlotSide.SOUTH, Point2D(x=0, y=0), Point2D(x=w, y=0))
    add_edge(PlotSide.EAST, Point2D(x=w, y=0), Point2D(x=w, y=d))
    add_edge(PlotSide.NORTH, Point2D(x=w, y=d), Point2D(x=0, y=d))
    add_edge(PlotSide.WEST, Point2D(x=0, y=d), Point2D(x=0, y=0))

    if road == PlotSide.SOUTH:
        gs, ge = Point2D(x=g0, y=0), Point2D(x=g1, y=0)
    elif road == PlotSide.NORTH:
        gs, ge = Point2D(x=g0, y=d), Point2D(x=g1, y=d)
    elif road == PlotSide.EAST:
        gs, ge = Point2D(x=w, y=g0), Point2D(x=w, y=g1)
    else:
        gs, ge = Point2D(x=0, y=g0), Point2D(x=0, y=g1)

    return BoundaryWallSpec(
        road_side=road,
        height_mm=height_mm,
        thickness_mm=t,
        gate_type=gate_type,
        gate_width_mm=max(2400, min(6000, g1 - g0)),
        gate_height_mm=min(height_mm, 1800),
        gate_start_mm=gs,
        gate_end_mm=ge,
        pedestrian_gate_width_mm=1000,
        segments=segments,
        pier_positions_mm=piers,
        wall_hex=mat.parapet_hex,
        gate_hex=mat.wood_hex if gate_type == "timber_louvre" else mat.metal_hex,
        bylaw_status=VerificationStatus.UNVERIFIED,
        bylaw_note="Front & side boundary wall heights, corner visibility splays, and gate swing clearances vary by city bylaw — UNVERIFIED.",
    )


def _build_landscaping(
    model: BuildingModel,
    built_rects: list[Rect],
    drv_rect: Rect,
    preset: LandscapePreset,
) -> LandscapingSpec:
    w = model.plot.width_mm
    d = model.plot.depth_mm
    lawn_hex, bed_hex, palette = LANDSCAPE_PALETTES[preset]
    blocked = [*built_rects, drv_rect]

    # Sample open perimeter strip polygons from actual plot minus built envelope.
    env = _env_union(built_rects, w, d)
    zones: list[GardenZone] = []
    if env[1] > 400:
        zones.append(GardenZone(id="zone_south_garden", kind="gravel_court" if preset == "zen_gravel" else "lawn", polygon_mm=_rect_poly(200, 200, max(300, env[2]), env[1]), color_hex=lawn_hex))
    if d - env[3] > 400:
        zones.append(GardenZone(id="zone_north_bed", kind="planter_bed", polygon_mm=_rect_poly(200, env[3], w - 200, d - 200), color_hex=bed_hex if preset == "lush_courtyard" else lawn_hex))
    if env[0] > 400:
        zones.append(GardenZone(id="zone_west_lawn", kind="lawn" if preset != "zen_gravel" else "gravel_court", polygon_mm=_rect_poly(200, 200, env[0], d - 200), color_hex=lawn_hex))
    if w - env[2] > 400:
        zones.append(GardenZone(id="zone_east_lawn", kind="planter_bed", polygon_mm=_rect_poly(env[2], 200, w - 200, d - 200), color_hex=lawn_hex))

    # Candidate tree spots inside plot setbacks — strictly rejected if overlapping built rooms or driveway.
    candidates: list[tuple[int, int, str]] = [
        (750, 750, palette[0]),
        (w - 750, d - 750, palette[1]),
        (750, d - 750, palette[0]),
        (w - 750, 750, palette[2]),
        (w // 2, 650, palette[1]),
        (w // 2, d - 650, palette[0]),
        (650, d // 2, palette[2]),
        (w - 650, d // 2, palette[1]),
    ]
    trees: list[TreePlacement] = []
    for idx, (tx, ty, hint) in enumerate(candidates):
        if tx < 500 or ty < 500 or tx > w - 500 or ty > d - 500:
            continue
        if _inside_any(tx, ty, blocked, pad=350):
            continue
        if any(abs(t.position_mm.x - tx) < 1900 and abs(t.position_mm.y - ty) < 1900 for t in trees):
            continue
        trees.append(
            TreePlacement(
                id=f"tree_{idx + 1}",
                species_hint=hint,
                position_mm=Point2D(x=tx, y=ty),
                canopy_radius_mm=1100 if preset == "lush_courtyard" else 900,
                height_mm=4400 if idx % 2 == 0 else 3600,
            )
        )
        if len(trees) >= 4:
            break

    # Approximate unbuilt area on a coarse 0.5m grid (fast, exact enough for concept summary).
    step = 500
    open_cells = 0
    total_cells = 0
    for gx in range(step // 2, w, step):
        for gy in range(step // 2, d, step):
            total_cells += 1
            if not _inside_any(gx, gy, built_rects, pad=0):
                open_cells += 1
    plot_area_sqm = (w * d) / 1_000_000.0
    open_area_sqm = round(plot_area_sqm * (open_cells / max(1, total_cells)), 1)

    return LandscapingSpec(
        preset=preset,
        open_area_sqm=open_area_sqm,
        coverage_note=f"~{open_area_sqm} m² open setback/court area computed from ground-floor footprint.",
        trees=trees,
        zones=zones,
        plant_palette=palette,
        irrigation_note="Use drip irrigation + rainwater harvesting recharge pit in lowest setback corner (UNVERIFIED local mandate).",
    )


def _build_facade_elements(
    model: BuildingModel,
    style: FacadeStylePreset,
    mat: FacadeMaterialPreset,
    env: Rect,
) -> list[FacadeElement]:
    road = model.plot.road_side
    top_floor = max(model.floors, key=lambda f: f.index)
    elems: list[FacadeElement] = []

    cx = (env[0] + env[2]) // 2
    cy = (env[1] + env[3]) // 2
    span_x = max(1600, env[2] - env[0])
    span_y = max(1600, env[3] - env[1])

    def road_face_pos(offset_along: int, out_offset: int) -> Point2D:
        if road == PlotSide.SOUTH:
            return Point2D(x=cx + offset_along, y=env[1] - out_offset)
        if road == PlotSide.NORTH:
            return Point2D(x=cx + offset_along, y=env[3] + out_offset)
        if road == PlotSide.EAST:
            return Point2D(x=env[2] + out_offset, y=cy + offset_along)
        return Point2D(x=env[0] - out_offset, y=cy + offset_along)

    is_x_road = road in (PlotSide.SOUTH, PlotSide.NORTH)
    span_front = span_x if is_x_road else span_y

    for floor in model.floors:
        if style.has_stone_banding or style.key == "minimalist":
            bw = span_front + 240 if is_x_road else 260
            bd = 260 if is_x_road else span_front + 240
            elems.append(
                FacadeElement(
                    id=f"cornice_f{floor.index}",
                    kind="cornice_band",
                    side=road,
                    center_mm=road_face_pos(0, 120),
                    width_mm=bw,
                    depth_mm=bd,
                    height_mm=140 if style.key == "minimalist" else 220,
                    base_z_mm=floor.elevation_mm + floor.floor_to_floor_height_mm - 200,
                    material_hex=mat.accent_hex if style.key == "luxury" else mat.parapet_hex,
                    note="Projected slab band articulating floor datum and weather drip edge.",
                )
            )

        if style.has_chajja_overhangs:
            cw = max(1400, int(span_front * 0.42)) if is_x_road else 600
            cd = 600 if is_x_road else max(1400, int(span_front * 0.42))
            elems.append(
                FacadeElement(
                    id=f"chajja_f{floor.index}",
                    kind="chajja_overhang",
                    side=road,
                    center_mm=road_face_pos(-int(span_front * 0.14), 300),
                    width_mm=cw,
                    depth_mm=cd,
                    height_mm=110,
                    base_z_mm=floor.elevation_mm + 2150,
                    material_hex=mat.parapet_hex,
                    note="600 mm deep monsoon/solar chajja shading road-facing openings.",
                )
            )

    if style.has_jali_screens:
        jw = min(2800, max(1200, int(span_front * 0.34))) if is_x_road else 180
        jd = 180 if is_x_road else min(2800, max(1200, int(span_front * 0.34)))
        target_floor = top_floor if len(model.floors) > 1 else model.floors[0]
        elems.append(
            FacadeElement(
                id="indian_jali_screen",
                kind="jali_screen",
                side=road,
                center_mm=road_face_pos(int(span_front * 0.24), 160),
                width_mm=jw,
                depth_mm=jd,
                height_mm=min(2400, target_floor.ceiling_height_mm - 300),
                base_z_mm=target_floor.elevation_mm + 200,
                material_hex="#b96846",
                note="Perforated terracotta jali screen filtering western/harsh glare while enabling passive airflow.",
            )
        )

    if style.has_timber_louvers:
        lw = min(2000, max(900, int(span_front * 0.24))) if is_x_road else 160
        ld = 160 if is_x_road else min(2000, max(900, int(span_front * 0.24)))
        elems.append(
            FacadeElement(
                id="timber_louver_panel",
                kind="timber_louver",
                side=road,
                center_mm=road_face_pos(-int(span_front * 0.26), 140),
                width_mm=lw,
                depth_mm=ld,
                height_mm=min(2600, top_floor.ceiling_height_mm),
                base_z_mm=top_floor.elevation_mm,
                material_hex=mat.wood_hex,
                note="Seasoned timber/WPC vertical louver privacy fin.",
            )
        )

    if style.has_pitched_eaves or style.key == "luxury":
        for sign, tag in ((-1, "left"), (1, "right")):
            elems.append(
                FacadeElement(
                    id=f"pilaster_{tag}",
                    kind="pilaster",
                    side=road,
                    center_mm=road_face_pos(sign * (span_front // 2 - 180), 120),
                    width_mm=340,
                    depth_mm=340,
                    height_mm=top_floor.elevation_mm + top_floor.floor_to_floor_height_mm,
                    base_z_mm=0,
                    material_hex=mat.plinth_hex,
                    note="Corner architectural framing pilaster.",
                )
            )

    # Planter ledge for biophilic warmth on upper floor / terrace frontage
    elems.append(
        FacadeElement(
            id="front_planter_ledge",
            kind="planter_ledge",
            side=road,
            center_mm=road_face_pos(0, 260),
            width_mm=min(2600, int(span_front * 0.4)) if is_x_road else 420,
            depth_mm=420 if is_x_road else min(2600, int(span_front * 0.4)),
            height_mm=380,
            base_z_mm=top_floor.elevation_mm + 850 if len(model.floors) > 1 else 200,
            material_hex=mat.plinth_hex,
            note="Built-in waterproofed planter trough with overflow drain.",
        )
    )
    return elems


def _build_balcony_terrace(
    model: BuildingModel,
    env: Rect,
    railing: BalconyRailingStyle,
    terrace: TerraceFeatureStyle,
    mat: FacadeMaterialPreset,
) -> BalconyTerraceSpec:
    top_floor = max(model.floors, key=lambda f: f.index)
    roof_z = top_floor.elevation_mm + top_floor.floor_to_floor_height_mm
    has_pergola = terrace in ("pergola_garden", "lounge_deck")
    pw = max(1800, min(4200, int((env[2] - env[0]) * 0.48)))
    pd = max(1600, min(3600, int((env[3] - env[1]) * 0.42)))
    pcx = (env[0] + env[2]) // 2
    pcy = (env[1] + env[3]) // 2
    railing_hex = (
        "#b96846"
        if railing == "terracotta_jali"
        else mat.metal_hex
        if railing == "metal_picket"
        else mat.parapet_hex
        if railing == "masonry_parapet"
        else "#88c9e0"
    )
    planters = [
        Point2D(x=env[0] + 450, y=env[1] + 450),
        Point2D(x=env[2] - 450, y=env[1] + 450),
        Point2D(x=env[2] - 450, y=env[3] - 450),
    ]
    return BalconyTerraceSpec(
        railing_style=railing,
        railing_height_mm=1050,
        railing_hex=railing_hex,
        terrace_style=terrace,
        has_pergola=has_pergola,
        pergola_center_mm=Point2D(x=pcx, y=pcy) if has_pergola else None,
        pergola_width_mm=pw if has_pergola else 0,
        pergola_depth_mm=pd if has_pergola else 0,
        pergola_base_z_mm=roof_z if has_pergola else 0,
        pergola_height_mm=2450 if has_pergola else 0,
        planter_positions_mm=planters,
        planter_z_mm=roof_z,
        waterproofing_note="Slope roof terrace slab 1:80 to rainwater downpipes with brick-bat coba / membrane waterproofing.",
    )


def _build_exterior_lights(
    model: BuildingModel,
    style: FacadeStylePreset,
    boundary: BoundaryWallSpec,
    drv_rect: Rect,
    env: Rect,
    terrace: BalconyTerraceSpec,
) -> list[ExteriorLightFixture]:
    kelvin = style.recommended_kelvin
    lights: list[ExteriorLightFixture] = [
        ExteriorLightFixture(
            id="gate_lantern_1",
            kind="gate_lantern",
            position_mm=boundary.gate_start_mm,
            mount_z_mm=boundary.height_mm + 220,
            kelvin=kelvin,
            lumens=520,
            note="Weatherproof IP65 pillar lantern flanking main driveway gate.",
        ),
        ExteriorLightFixture(
            id="gate_lantern_2",
            kind="gate_lantern",
            position_mm=boundary.gate_end_mm,
            mount_z_mm=boundary.height_mm + 220,
            kelvin=kelvin,
            lumens=520,
            note="Weatherproof IP65 pillar lantern flanking main driveway gate.",
        ),
    ]

    # Bollard path lights along driveway flank
    road = model.plot.road_side
    if road in (PlotSide.SOUTH, PlotSide.NORTH):
        mid_y = (drv_rect[1] + drv_rect[3]) // 2
        lights.append(
            ExteriorLightFixture(
                id="bollard_1",
                kind="bollard",
                position_mm=Point2D(x=max(250, drv_rect[0] - 250), y=mid_y),
                mount_z_mm=750,
                kelvin=kelvin,
                lumens=320,
                note="Low-glare 750 mm LED pathway bollard.",
            )
        )
    else:
        mid_x = (drv_rect[0] + drv_rect[2]) // 2
        lights.append(
            ExteriorLightFixture(
                id="bollard_1",
                kind="bollard",
                position_mm=Point2D(x=mid_x, y=min(model.plot.depth_mm - 250, drv_rect[3] + 250)),
                mount_z_mm=750,
                kelvin=kelvin,
                lumens=320,
                note="Low-glare 750 mm LED pathway bollard.",
            )
        )

    # Facade wall sconces & grazing uplights
    if road in (PlotSide.SOUTH, PlotSide.NORTH):
        fy = env[1] - 100 if road == PlotSide.SOUTH else env[3] + 100
        lights.extend([
            ExteriorLightFixture(id="sconce_entry_l", kind="wall_sconce", position_mm=Point2D(x=env[0] + 600, y=max(0, fy)), mount_z_mm=1950, kelvin=kelvin, lumens=480, note="Up/down architectural wall sconce."),
            ExteriorLightFixture(id="sconce_entry_r", kind="wall_sconce", position_mm=Point2D(x=env[2] - 600, y=max(0, fy)), mount_z_mm=1950, kelvin=kelvin, lumens=480, note="Up/down architectural wall sconce."),
        ])
    else:
        fx = env[2] + 100 if road == PlotSide.EAST else env[0] - 100
        lights.extend([
            ExteriorLightFixture(id="sconce_entry_l", kind="wall_sconce", position_mm=Point2D(x=max(0, fx), y=env[1] + 600), mount_z_mm=1950, kelvin=kelvin, lumens=480, note="Up/down architectural wall sconce."),
            ExteriorLightFixture(id="sconce_entry_r", kind="wall_sconce", position_mm=Point2D(x=max(0, fx), y=env[3] - 600), mount_z_mm=1950, kelvin=kelvin, lumens=480, note="Up/down architectural wall sconce."),
        ])

    if terrace.has_pergola and terrace.pergola_center_mm:
        lights.append(
            ExteriorLightFixture(
                id="terrace_cove_1",
                kind="terrace_cove",
                position_mm=terrace.pergola_center_mm,
                mount_z_mm=terrace.pergola_base_z_mm + terrace.pergola_height_mm - 100,
                kelvin=2700,
                lumens=650,
                note="Warm recessed IP65 LED strip under terrace pergola.",
            )
        )
    return lights


def design_exterior(req: ExteriorDesignRequest) -> ExteriorDesignPlan:
    """Build a deterministic, geometry-locked exterior design plan for a BuildingModel."""
    model = BuildingModel.model_validate(req.model)
    style = next((s for s in FACADE_STYLES if s.key == req.facade_style), FACADE_STYLES[0])
    mat_key: ExteriorMaterialKey = req.material_key or style.default_material
    mat = next((m for m in EXTERIOR_MATERIALS if m.key == mat_key), EXTERIOR_MATERIALS[0])
    gate_type: GateType = req.gate_type or style.default_gate
    landscape_preset: LandscapePreset = req.landscape_preset or style.default_landscape
    railing: BalconyRailingStyle = req.balcony_railing or style.default_railing
    terrace_style: TerraceFeatureStyle = req.terrace_feature or style.default_terrace

    ground_floor: Floor = min(model.floors, key=lambda f: f.index)
    built_rects = [_rect_of_points(r.polygon) for r in (ground_floor.rooms or []) if not r.is_exterior]
    env = _env_union(built_rects, model.plot.width_mm, model.plot.depth_mm)

    parking, drv_rect, g0, g1 = _build_driveway_and_parking(model, env, req.parking_surface, req.carport_canopy)
    boundary = _build_boundary_wall(model, req.boundary_wall_height_mm, gate_type, g0, g1, mat)
    landscaping = _build_landscaping(model, built_rects, drv_rect, landscape_preset)
    facade_elements = _build_facade_elements(model, style, mat, env)
    balcony_terrace = _build_balcony_terrace(model, env, railing, terrace_style, mat)
    lights = _build_exterior_lights(model, style, boundary, drv_rect, env, balcony_terrace)

    light_desc = {
        "day": "crisp natural daylight photography",
        "golden": "warm golden-hour architectural photography with soft shadows",
        "night": f"blue-hour dusk photography with warm {style.recommended_kelvin}K sconce, gate lantern & bollard lighting",
    }[req.lighting_mode]
    render_prompt = (
        f"Photorealistic {len(model.floors)}-storey {style.name} residence ({model.project.name}) on a "
        f"{model.plot.width_mm / 1000:.1f}m × {model.plot.depth_mm / 1000:.1f}m {model.plot.road_side.value}-facing plot. "
        f"Primary finish: {mat.name} ({mat.description}). Gate: {gate_type.replace('_', ' ')}. "
        f"Terrace: {terrace_style.replace('_', ' ')} with {railing.replace('_', ' ')} railing. "
        f"Landscape: {landscape_preset.replace('_', ' ')} ({', '.join(landscaping.plant_palette[:2])}). "
        f"{light_desc}. Strictly preserve exact walls, openings, doors, windows, and roofline."
    )

    return ExteriorDesignPlan(
        project_id=model.project.id,
        model_version=model.versions[-1].version if model.versions else 1,
        facade_style=style,
        active_material=mat,
        material_alternatives=EXTERIOR_MATERIALS,
        facade_elements=facade_elements,
        boundary_wall=boundary,
        parking_and_driveway=parking,
        landscaping=landscaping,
        balcony_and_terrace=balcony_terrace,
        exterior_lights=lights,
        render_prompt=render_prompt,
        disclaimers=[
            "ILLUSTRATIVE — Exterior concept visualization only; NOT a construction or permit drawing.",
            "Boundary wall height, curb cut, gate swing, and parking bay dimensions are UNVERIFIED until checked against local city bylaws.",
            "Material, landscaping, and lighting costs require local vendor quotes; no unverified prices are assumed.",
        ],
    )
