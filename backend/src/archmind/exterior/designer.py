"""Deterministic exterior architectural design engine derived from the canonical BuildingModel.

Every dimension is computed in integer millimetres (mm) inside the plot-local frame:
origin (0, 0) at south-west, +X east, +Y north, +Z up.
Compound wall heights, curb cuts, and landscape/material assumptions carry UNVERIFIED
disclaimers pending local municipal bylaws and vendor quotes.
"""

from __future__ import annotations

from archmind.exterior.roof_geometry import (
    RoofSurfacePatch,
    derive_roof_surfaces,
    footprint_supported,
)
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
    PlanterPlacement,
    SupportReport,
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


def _road_facing_walls(floor: Floor, road: PlotSide) -> list[tuple[int, int, int, int]]:
    """Return actual exterior wall spans (x0, y0, x1, y1) facing `road` on this specific storey."""
    ext_walls = [w for w in floor.walls if w.kind == "exterior"]
    if not ext_walls:
        return []
    spans: list[tuple[int, int, int, int]] = []
    if road in (PlotSide.SOUTH, PlotSide.NORTH):
        horiz = [w for w in ext_walls if w.start.y == w.end.y and abs(w.end.x - w.start.x) >= 600]
        if not horiz:
            return []
        target_y = min(w.start.y for w in horiz) if road == PlotSide.SOUTH else max(w.start.y for w in horiz)
        # Include outermost plane AND stepped road-facing wall planes within 1.5m
        for w in horiz:
            if abs(w.start.y - target_y) <= 200:
                spans.append((min(w.start.x, w.end.x), w.start.y, max(w.start.x, w.end.x), w.end.y))
    else:
        vert = [w for w in ext_walls if w.start.x == w.end.x and abs(w.end.y - w.start.y) >= 600]
        if not vert:
            return []
        target_x = max(w.start.x for w in vert) if road == PlotSide.EAST else min(w.start.x for w in vert)
        for w in vert:
            if abs(w.start.x - target_x) <= 200:
                spans.append((w.start.x, min(w.start.y, w.end.y), w.end.x, max(w.start.y, w.end.y)))
    return spans


def _build_facade_elements(
    model: BuildingModel,
    style: FacadeStylePreset,
    mat: FacadeMaterialPreset,
    env: Rect,
) -> list[FacadeElement]:
    """Attach facade details directly to each storey's actual road-facing exterior wall segments.

    Indian Contemporary composition viewed from the street facing `road_side`:
    - Terracotta jaali screen sits on the viewer's UPPER LEFT.
    - Teak vertical louvers/fins sit on the viewer's UPPER RIGHT.
    """
    road = model.plot.road_side
    sorted_floors = sorted(model.floors, key=lambda f: f.index)
    top_floor = sorted_floors[-1]
    is_x_road = road in (PlotSide.SOUTH, PlotSide.NORTH)
    elems: list[FacadeElement] = []

    for floor in sorted_floors:
        spans = _road_facing_walls(floor, road)
        if not spans:
            continue
        # Union bounding span along the real road-facing exterior wall on this floor
        if is_x_road:
            u0 = min(s[0] for s in spans)
            u1 = max(s[2] for s in spans)
            face_const = spans[0][1]
            # Viewed from street: SOUTH looks +Y (left=-X, right=+X); NORTH looks -Y (left=+X, right=-X)
            left_is_min = road == PlotSide.SOUTH
            out_dir = -1 if road == PlotSide.SOUTH else 1
        else:
            u0 = min(s[1] for s in spans)
            u1 = max(s[3] for s in spans)
            face_const = spans[0][0]
            # Viewed from street: EAST looks -X (left=-Y, right=+Y); WEST looks +X (left=+Y, right=-Y)
            left_is_min = road == PlotSide.EAST
            out_dir = 1 if road == PlotSide.EAST else -1

        span_len = max(1200, u1 - u0)
        u_mid = (u0 + u1) // 2

        def at_face(u: int, out_mm: int) -> Point2D:
            if is_x_road:
                return Point2D(x=u, y=face_const + out_dir * out_mm)
            return Point2D(x=face_const + out_dir * out_mm, y=u)

        # Cornice slab edge band attached flush along the actual floor wall plane
        if style.has_stone_banding or style.key == "minimalist":
            elems.append(
                FacadeElement(
                    id=f"cornice_f{floor.index}",
                    kind="cornice_band",
                    side=road,
                    center_mm=at_face(u_mid, 110),
                    width_mm=span_len + 180 if is_x_road else 220,
                    depth_mm=220 if is_x_road else span_len + 180,
                    height_mm=130 if style.key == "minimalist" else 200,
                    base_z_mm=floor.elevation_mm + floor.floor_to_floor_height_mm - 180,
                    material_hex=mat.accent_hex if style.key == "luxury" else mat.parapet_hex,
                    note="Projected slab band attached directly to storey exterior wall plane.",
                )
            )

        if style.has_chajja_overhangs:
            # Place chajja flush against the longest actual exterior wall segment on this floor
            best = max(spans, key=lambda s: (s[2] - s[0]) if is_x_road else (s[3] - s[1]))
            bu0, bu1 = (best[0], best[2]) if is_x_road else (best[1], best[3])
            cw = max(1000, min(3200, int((bu1 - bu0) * 0.65)))
            elems.append(
                FacadeElement(
                    id=f"chajja_f{floor.index}",
                    kind="chajja_overhang",
                    side=road,
                    center_mm=at_face((bu0 + bu1) // 2, 260),
                    width_mm=cw if is_x_road else 520,
                    depth_mm=520 if is_x_road else cw,
                    height_mm=100,
                    base_z_mm=floor.elevation_mm + 2150,
                    material_hex=mat.wood_hex if style.key == "indian_contemporary" else mat.parapet_hex,
                    note="520 mm deep chajja overhang with teak soffit seated against real wall segment.",
                )
            )

        # Upper-storey signature composition (or ground floor on single-storey homes)
        if floor.index == top_floor.index:
            left_u = int(u0 + span_len * 0.24) if left_is_min else int(u1 - span_len * 0.24)
            right_u = int(u1 - span_len * 0.24) if left_is_min else int(u0 + span_len * 0.24)

            if style.has_jali_screens:
                jw = min(2600, max(1200, int(span_len * 0.34)))
                elems.append(
                    FacadeElement(
                        id="indian_jali_screen",
                        kind="jali_screen",
                        side=road,
                        center_mm=at_face(left_u, 150),
                        width_mm=jw if is_x_road else 160,
                        depth_mm=160 if is_x_road else jw,
                        height_mm=min(2300, max(1400, floor.ceiling_height_mm - 300)),
                        base_z_mm=floor.elevation_mm + 220,
                        material_hex="#b96846",
                        note="Upper-left terracotta jaali screen mounted flush on real road-facing wall.",
                    )
                )

            if style.has_timber_louvers:
                lw = min(1900, max(900, int(span_len * 0.24)))
                elems.append(
                    FacadeElement(
                        id="timber_louver_panel",
                        kind="timber_louver",
                        side=road,
                        center_mm=at_face(right_u, 130),
                        width_mm=lw if is_x_road else 150,
                        depth_mm=150 if is_x_road else lw,
                        height_mm=min(2500, floor.ceiling_height_mm),
                        base_z_mm=floor.elevation_mm,
                        material_hex=mat.wood_hex,
                        note="Upper-right vertical teak privacy fins anchored flush to exterior wall.",
                    )
                )

            if style.has_pitched_eaves or style.key == "luxury":
                for u_pos, tag in ((u0 + 160, "left"), (u1 - 160, "right")):
                    elems.append(
                        FacadeElement(
                            id=f"pilaster_{tag}",
                            kind="pilaster",
                            side=road,
                            center_mm=at_face(u_pos, 110),
                            width_mm=300,
                            depth_mm=300,
                            height_mm=top_floor.elevation_mm + top_floor.floor_to_floor_height_mm,
                            base_z_mm=0,
                            material_hex=mat.plinth_hex,
                            note="Corner framing pilaster aligned with real exterior corner.",
                        )
                    )

            # Projecting planter ledge with visible corbel brackets anchored directly to real wall
            lw_p = min(2200, max(1000, int(span_len * 0.30)))
            elems.append(
                FacadeElement(
                    id="front_planter_ledge",
                    kind="planter_ledge",
                    side=road,
                    center_mm=at_face(u_mid, 240),
                    width_mm=lw_p if is_x_road else 400,
                    depth_mm=400 if is_x_road else lw_p,
                    height_mm=340,
                    base_z_mm=floor.elevation_mm + 520 if len(sorted_floors) > 1 else 260,
                    material_hex=mat.plinth_hex,
                    note="Projecting planter trough supported on steel/concrete corbel brackets tied flush to wall.",
                )
            )
    return elems


def _build_balcony_terrace(
    model: BuildingModel,
    patches: list[RoofSurfacePatch],
    ambiguous_notes: list[str],
    railing: BalconyRailingStyle,
    terrace: TerraceFeatureStyle,
    mat: FacadeMaterialPreset,
) -> tuple[BalconyTerraceSpec, SupportReport]:
    """Seat pergola & 650x650 mm planters strictly inside actual usable roof surfaces."""
    repositioned: list[str] = []
    omitted: list[str] = []

    top_floor = max(model.floors, key=lambda f: f.index)
    default_z = top_floor.elevation_mm + top_floor.floor_to_floor_height_mm
    railing_hex = (
        "#b96846"
        if railing == "terracotta_jali"
        else mat.metal_hex
        if railing == "metal_picket"
        else mat.parapet_hex
        if railing == "masonry_parapet"
        else "#88c9e0"
    )

    # Sort roof patches by top-floor first, then largest area!
    sorted_patches = sorted(patches, key=lambda p: (1 if p.is_top_floor else 0, p.rect.area_sqm), reverse=True)

    # --- 1. Pergola placement (must fit ALL 4 post bases + clearance on ONE continuous roof patch) ---
    want_pergola = terrace in ("pergola_garden", "lounge_deck")
    has_pergola = False
    pergola_center: Point2D | None = None
    pw = 0
    pd = 0
    pergola_z = default_z
    pergola_h = 0

    if want_pergola:
        edge_clear = 450
        post_half = 75  # 150x150 mm post base
        best_patch = next(
            (
                p
                for p in sorted_patches
                if (p.rect.width - 2 * edge_clear) >= 2000 and (p.rect.depth - 2 * edge_clear) >= 1800
            ),
            None,
        )
        if best_patch is not None:
            r = best_patch.rect
            pw = min(4000, max(2000, r.width - 2 * edge_clear))
            pd = min(3400, max(1800, r.depth - 2 * edge_clear))
            cx = (r.x0 + r.x1) // 2
            cy = (r.y0 + r.y1) // 2
            # Verify ALL FOUR 150x150 mm post footprints explicitly
            all_posts_ok = all(
                footprint_supported(
                    cx + sx * (pw // 2),
                    cy + sy * (pd // 2),
                    post_half * 2,
                    post_half * 2,
                    best_patch.elevation_mm,
                    patches,
                    edge_clearance_mm=120,
                )
                for sx in (-1, 1)
                for sy in (-1, 1)
            )
            if all_posts_ok:
                has_pergola = True
                pergola_center = Point2D(x=cx, y=cy)
                pergola_z = best_patch.elevation_mm
                pergola_h = 2450
                if not best_patch.is_top_floor:
                    repositioned.append(
                        f"Pergola placed on lower terrace roof (floor {best_patch.floor_index}, z={pergola_z} mm) because top roof had insufficient continuous span."
                    )
                else:
                    repositioned.append(
                        f"Pergola fitted & centered on continuous roof patch ({r.width}×{r.depth} mm -> pergola {pw}×{pd} mm)."
                    )
            else:
                omitted.append("Pergola omitted: not all four 150×150 mm post bases fit inside a valid roof slab.")
        else:
            omitted.append("Pergola omitted: no continuous roof patch >= 2900×2700 mm (with 450 mm parapet clearance).")

    # --- 2. Rooftop planters (full 650x650 mm footprint + 250 mm inset check!) ---
    placed_planters: list[PlanterPlacement] = []
    planter_pts: list[Point2D] = []
    planter_size = 650
    planter_clear = 260

    for patch in sorted_patches:
        r = patch.rect
        if r.width < planter_size + 2 * planter_clear or r.depth < planter_size + 2 * planter_clear:
            continue
        corners = [
            (r.x0 + planter_clear + planter_size // 2, r.y0 + planter_clear + planter_size // 2),
            (r.x1 - planter_clear - planter_size // 2, r.y0 + planter_clear + planter_size // 2),
            (r.x1 - planter_clear - planter_size // 2, r.y1 - planter_clear - planter_size // 2),
            (r.x0 + planter_clear + planter_size // 2, r.y1 - planter_clear - planter_size // 2),
        ]
        for px, py in corners:
            if len(placed_planters) >= 4:
                break
            if any(abs(pp.position_mm.x - px) < 1200 and abs(pp.position_mm.y - py) < 1200 and pp.base_z_mm == patch.elevation_mm for pp in placed_planters):
                continue
            if footprint_supported(px, py, planter_size, planter_size, patch.elevation_mm, patches, edge_clearance_mm=120):
                placed_planters.append(
                    PlanterPlacement(
                        id=f"planter_{len(placed_planters) + 1}",
                        position_mm=Point2D(x=px, y=py),
                        base_z_mm=patch.elevation_mm,
                        width_mm=planter_size,
                        depth_mm=planter_size,
                        height_mm=420,
                    )
                )
                planter_pts.append(Point2D(x=px, y=py))
        if len(placed_planters) >= 4:
            break

    if not placed_planters:
        omitted.append("Rooftop planters omitted: no roof patch fits a 650×650 mm planter with edge clearance.")

    support_report = SupportReport(
        roof_patch_count=len(patches),
        repositioned_elements=repositioned,
        omitted_elements=omitted,
        ambiguous_zones=ambiguous_notes,
    )
    spec = BalconyTerraceSpec(
        railing_style=railing,
        railing_height_mm=1050,
        railing_hex=railing_hex,
        terrace_style=terrace,
        has_pergola=has_pergola,
        pergola_center_mm=pergola_center,
        pergola_width_mm=pw,
        pergola_depth_mm=pd,
        pergola_base_z_mm=pergola_z,
        pergola_height_mm=pergola_h,
        planter_positions_mm=planter_pts,
        placed_planters=placed_planters,
        planter_z_mm=placed_planters[0].base_z_mm if placed_planters else default_z,
        waterproofing_note="Slope roof terrace slab 1:80 to rainwater downpipes with brick-bat coba / membrane waterproofing.",
    )
    return spec, support_report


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

    roof_patches, ambiguous_notes = derive_roof_surfaces(model)
    parking, drv_rect, g0, g1 = _build_driveway_and_parking(model, env, req.parking_surface, req.carport_canopy)
    boundary = _build_boundary_wall(model, req.boundary_wall_height_mm, gate_type, g0, g1, mat)
    landscaping = _build_landscaping(model, built_rects, drv_rect, landscape_preset)
    facade_elements = _build_facade_elements(model, style, mat, env)
    balcony_terrace, support_report = _build_balcony_terrace(model, roof_patches, ambiguous_notes, railing, terrace_style, mat)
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
        support_report=support_report,
        render_prompt=render_prompt,
        disclaimers=[
            "ILLUSTRATIVE — Exterior concept visualization only; NOT a construction or permit drawing.",
            "Boundary wall height, curb cut, gate swing, and parking bay dimensions are UNVERIFIED until checked against local city bylaws.",
            "Material, landscaping, and lighting costs require local vendor quotes; no unverified prices are assumed.",
        ],
    )
