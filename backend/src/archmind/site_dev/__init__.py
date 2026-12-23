"""Deterministic generator and validator for site-level housing society & commercial masterplans.

All geometry is stored in integer millimetres (mm) inside [0, width_mm] x [0, depth_mm].
All bylaw thresholds (fire setbacks, lift counts, FAR/FSI, parking ratios, LPCD water rates)
are marked UNVERIFIED pending verified municipal bylaws / NBC / Fire NOC clauses.
"""

from __future__ import annotations

import math
import re
from uuid import uuid4

from archmind.models.common import PlotSide, Point2D, VerificationStatus
from archmind.site_dev.schemas import (
    AmenityItem,
    EmergencyAccessRoute,
    OpenSpaceZone,
    ParkingZone,
    SiteBuilding,
    SiteBuildingKind,
    SiteDevGenerateRequest,
    SiteDevelopmentModel,
    SiteDevResponse,
    SiteMetricsSummary,
    SiteRoadSegment,
    SiteValidationIssue,
    UnitMixEntry,
    UtilityNetworkSummary,
    UtilityNode,
    UtilityPipe,
    VerticalCoreSpec,
)

Rect = tuple[int, int, int, int]


def _slug(name: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_-]+", "_", name.encode("ascii", "ignore").decode("ascii")).strip("_-").lower()
    if clean and clean[0].isalnum():
        return clean[:48]
    return f"site_{uuid4().hex[:8]}"


def _rect_poly(x0: int, y0: int, x1: int, y1: int) -> list[Point2D]:
    return [Point2D(x=x0, y=y0), Point2D(x=x1, y=y0), Point2D(x=x1, y=y1), Point2D(x=x0, y=y1)]


def _rect_of(poly: list[Point2D]) -> Rect:
    xs = [p.x for p in poly]
    ys = [p.y for p in poly]
    return (min(xs), min(ys), max(xs), max(ys))


def _poly_area_sqm(poly: list[Point2D]) -> float:
    x0, y0, x1, y1 = _rect_of(poly)
    return round(((x1 - x0) * (y1 - y0)) / 1_000_000.0, 2)


def _overlap_positive(a: Rect, b: Rect) -> bool:
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def _rect_gap(a: Rect, b: Rect) -> int:
    dx = max(0, max(a[0], b[0]) - min(a[2], b[2]))
    dy = max(0, max(a[1], b[1]) - min(a[3], b[3]))
    return int(round(math.hypot(dx, dy)))


def _make_building(
    bid: str,
    name: str,
    kind: SiteBuildingKind,
    rect: Rect,
    total_floors: int,
    stilt_floors: int,
    f2f_mm: int,
) -> SiteBuilding:
    x0, y0, x1, y1 = rect
    fp_sqm = round(((x1 - x0) * (y1 - y0)) / 1_000_000.0, 2)
    hab_floors = max(1, total_floors - stilt_floors)
    total_bua = round(fp_sqm * total_floors, 2)
    height_mm = total_floors * f2f_mm + 1200  # incl. parapet/terrace datum

    cx = (x0 + x1) // 2
    cy = (y0 + y1) // 2
    cw = min(5600, max(3200, (x1 - x0) // 4))
    cd = min(4800, max(3000, (y1 - y0) // 3))
    core_rect = (cx - cw // 2, cy - cd // 2, cx + cw // 2, cy + cd // 2)

    is_comm = kind == "commercial_block"
    is_tall = total_floors >= 6 or height_mm >= 15_000
    lift_count = 0 if kind == "utility_block" else (3 if (is_comm and total_floors >= 8) else (2 if total_floors >= 5 or is_comm else 1))
    stair_count = 1 if kind in ("amenity_clubhouse", "utility_block") else (2 if (is_tall or is_comm or total_floors >= 4) else 1)

    core = VerticalCoreSpec(
        id=f"core_{bid}",
        footprint_mm=_rect_poly(*core_rect),
        lift_count=lift_count,
        lift_capacity_persons=13 if is_comm else 8,
        fire_lift_included=is_tall and lift_count >= 1,
        stair_count=stair_count,
        stair_width_mm=1500 if (is_comm or is_tall) else 1250,
        stair_enclosure="fire_pressurized" if is_tall else "enclosed_dog_leg",
        accessibility_note="Step-free lobby ramp to lift car; tactile paving & stretcher-capable lift (verify local code).",
        bylaw_status=VerificationStatus.UNVERIFIED,
    )

    unit_mix: list[UnitMixEntry] = []
    total_units = 0
    occupants = 0
    if kind == "apartment_block":
        net_floor_sqm = fp_sqm * 0.80  # 20% core/circulation allowance
        u3 = max(1, int(net_floor_sqm // 260))
        u2 = max(1, int((net_floor_sqm - u3 * 145) // 105)) if net_floor_sqm > 170 else 1
        unit_mix = [
            UnitMixEntry(label="2BHK", units_per_floor=u2, approx_area_sqm=105.0, occupants_per_unit=4.0),
            UnitMixEntry(label="3BHK", units_per_floor=u3, approx_area_sqm=145.0, occupants_per_unit=5.0),
        ]
        total_units = (u2 + u3) * hab_floors
        occupants = int(round((u2 * 4.0 + u3 * 5.0) * hab_floors))
    elif kind == "commercial_block":
        suites = max(2, int((fp_sqm * 0.78) // 120))
        unit_mix = [
            UnitMixEntry(label="Office / Retail Suite", units_per_floor=suites, approx_area_sqm=120.0, occupants_per_unit=10.0),
        ]
        total_units = suites * hab_floors
        occupants = int(round(suites * 10.0 * hab_floors))
    elif kind == "mixed_use_block":
        retail = max(1, int((fp_sqm * 0.75) // 140))
        apts = max(1, int((fp_sqm * 0.78) // 125))
        unit_mix = [
            UnitMixEntry(label="Ground Retail", units_per_floor=retail, approx_area_sqm=130.0, occupants_per_unit=8.0),
            UnitMixEntry(label="Apartment (2/3BHK)", units_per_floor=apts, approx_area_sqm=125.0, occupants_per_unit=4.5),
        ]
        total_units = retail + apts * max(1, hab_floors - 1)
        occupants = int(round(retail * 8.0 + apts * 4.5 * max(1, hab_floors - 1)))

    return SiteBuilding(
        id=bid,
        name=name,
        kind=kind,
        footprint_mm=_rect_poly(*rect),
        total_floors=total_floors,
        stilt_or_podium_floors=stilt_floors,
        floor_to_floor_height_mm=f2f_mm,
        footprint_area_sqm=fp_sqm,
        total_bua_sqm=total_bua,
        height_mm=height_mm,
        unit_mix=unit_mix,
        total_units=total_units,
        estimated_occupants=occupants,
        vertical_core=core,
    )


def generate_site_development(req: SiteDevGenerateRequest) -> SiteDevResponse:
    """Generate a connected, non-overlapping masterplan for a housing society or commercial campus."""
    w = req.width_mm
    d = req.depth_mm
    dev = req.development_type
    site_id = _slug(req.name)

    fire_road_inset = 3000  # centerline of 6m perimeter loop road
    margin = 8500  # inner buildable envelope inside perimeter fire loop
    usable_w = max(12_000, w - 2 * margin)
    usable_d = max(12_000, d - 2 * margin)

    # 1. Perimeter internal loop road & entry spine
    loop_pts = [
        Point2D(x=fire_road_inset, y=fire_road_inset),
        Point2D(x=w - fire_road_inset, y=fire_road_inset),
        Point2D(x=w - fire_road_inset, y=d - fire_road_inset),
        Point2D(x=fire_road_inset, y=d - fire_road_inset),
        Point2D(x=fire_road_inset, y=fire_road_inset),
    ]
    spine_pts = [
        Point2D(x=w // 2, y=0) if req.road_side == PlotSide.SOUTH else Point2D(x=w // 2, y=d) if req.road_side == PlotSide.NORTH else Point2D(x=w, y=d // 2) if req.road_side == PlotSide.EAST else Point2D(x=0, y=d // 2),
        Point2D(x=w // 2, y=d // 2),
    ]
    roads = [
        SiteRoadSegment(id="road_perimeter_loop", name="Perimeter Fire & Access Loop", kind="internal_loop", centerline_mm=loop_pts, width_mm=6000, footpath_width_mm=1500),
        SiteRoadSegment(id="road_entry_spine", name="Main Entry Boulevard", kind="primary_spine", centerline_mm=spine_pts, width_mm=7500, footpath_width_mm=1800),
    ]

    # 2. Arrange multi-storey building blocks in 1 or 2 rows flanking a central park/plaza
    n = req.num_blocks
    n_south = math.ceil(n / 2) if n > 1 else 1
    n_north = n - n_south
    gap_x = 6500
    park_band_d = max(10_000, min(20_000, usable_d // 3)) if n_north > 0 else max(8_000, usable_d // 3)
    row_d_avail = (usable_d - park_band_d) // 2 if n_north > 0 else usable_d - park_band_d
    blk_d = max(9000, min(20_000, row_d_avail))

    f2f_mm = 3800 if dev == "commercial_complex" else (3450 if dev == "mixed_use" else 3150)
    bkind: SiteBuildingKind = (
        "commercial_block" if dev == "commercial_complex" else ("mixed_use_block" if dev == "mixed_use" else "apartment_block")
    )

    buildings: list[SiteBuilding] = []
    idx = 0

    def place_row(count: int, y0: int, prefix: str) -> None:
        nonlocal idx
        if count <= 0:
            return
        max_blk_w = (usable_w - gap_x * (count - 1)) // count
        bw = max(9000, min(26_000, max_blk_w))
        total_row_w = count * bw + (count - 1) * gap_x
        start_x = margin + max(0, (usable_w - total_row_w) // 2)
        for j in range(count):
            idx += 1
            bx0 = start_x + j * (bw + gap_x)
            bx1 = bx0 + bw
            label = f"{prefix} {chr(64 + idx)}" if dev == "commercial_complex" else f"Tower {chr(64 + idx)}"
            buildings.append(
                _make_building(
                    bid=f"blk_{idx}",
                    name=label,
                    kind=bkind,
                    rect=(bx0, y0, bx1, y0 + blk_d),
                    total_floors=req.floors_per_block,
                    stilt_floors=req.stilt_or_podium_floors,
                    f2f_mm=f2f_mm,
                )
            )

    place_row(n_south, margin, "Block")
    if n_north > 0:
        north_y0 = margin + blk_d + park_band_d
        place_row(n_north, north_y0, "Block")

    # 3. Central community park / plaza + optional clubhouse amenity pavilion
    park_y0 = margin + blk_d + 1500
    park_y1 = park_y0 + max(6000, park_band_d - 3000)
    park_x0 = margin
    park_x1 = w - margin
    club_rect: Rect | None = None
    amenities: list[AmenityItem] = []

    if req.include_clubhouse and (park_x1 - park_x0) >= 24_000 and (park_y1 - park_y0) >= 8_000:
        cw = min(14_000, (park_x1 - park_x0) // 4)
        ch = min(park_y1 - park_y0 - 1200, 9000)
        cx0 = park_x1 - cw - 1000
        cy0 = (park_y0 + park_y1 - ch) // 2
        club_rect = (cx0, cy0, cx0 + cw, cy0 + ch)
        buildings.append(
            _make_building(
                bid="club_1",
                name="Community Clubhouse" if dev != "commercial_complex" else "Food Court & Business Lounge",
                kind="amenity_clubhouse",
                rect=club_rect,
                total_floors=2,
                stilt_floors=0,
                f2f_mm=3400,
            )
        )
        park_x1 = cx0 - 2000
        amenities.append(
            AmenityItem(
                id="am_club",
                name="Clubhouse, Gym & Hall",
                kind="clubhouse",
                position_mm=Point2D(x=(club_rect[0] + club_rect[2]) // 2, y=(club_rect[1] + club_rect[3]) // 2),
                area_sqm=_poly_area_sqm(_rect_poly(*club_rect)),
                building_id="club_1",
                note="Shared resident lounge, indoor gym, multipurpose hall & rooftop solar.",
            )
        )

    park_poly = _rect_poly(park_x0, park_y0, max(park_x0 + 4000, park_x1), park_y1)
    trees: list[Point2D] = []
    px_step = max(5500, (max(park_x0 + 4000, park_x1) - park_x0) // 4)
    for tx in range(park_x0 + 2500, max(park_x0 + 4000, park_x1) - 1800, px_step):
        trees.append(Point2D(x=tx, y=park_y0 + 2000))
        if park_y1 - park_y0 >= 7500:
            trees.append(Point2D(x=tx + 1200, y=park_y1 - 2000))

    open_spaces = [
        OpenSpaceZone(
            id="park_central",
            name="Central Community Park" if dev == "housing_society" else ("Central Landscaped Plaza" if dev == "commercial_complex" else "Shared Courtyard Park"),
            kind="central_park" if dev == "housing_society" else ("plaza" if dev == "commercial_complex" else "central_park"),
            polygon_mm=park_poly,
            area_sqm=_poly_area_sqm(park_poly),
            tree_positions_mm=trees,
        )
    ]
    if dev != "commercial_complex":
        amenities.append(
            AmenityItem(
                id="am_pool",
                name="Swimming Pool & Kids Play Deck",
                kind="swimming_pool",
                position_mm=Point2D(x=park_x0 + 4500, y=(park_y0 + park_y1) // 2),
                area_sqm=96.0,
                note="Conceptual amenity position inside central park zone.",
            )
        )
    amenities.extend([
        AmenityItem(
            id="am_gatehouse",
            name="Security Gatehouse & Boom Barrier",
            kind="gatehouse",
            position_mm=Point2D(x=w // 2 - 4200, y=2200),
            area_sqm=18.0,
            note="Controlled entry/exit near primary road frontage.",
        ),
        AmenityItem(
            id="am_solar",
            name="Rooftop Solar PV Provision",
            kind="solar_array",
            position_mm=Point2D(x=w // 2, y=d - margin // 2),
            area_sqm=round(sum(b.footprint_area_sqm for b in buildings if b.kind != "utility_block") * 0.25, 1),
            note="Estimated 25% of clear roof slab reserved for net-metered solar PV.",
        ),
        AmenityItem(
            id="am_stp",
            name="STP / Sewage Treatment Zone",
            kind="stp_plant",
            position_mm=Point2D(x=w - 5000, y=d - 5000),
            area_sqm=48.0,
            note="Packaged decentralized STP sized from occupant sewage load (verify pollution board norms).",
        ),
    ])

    # 4. Parking zones (surface visitor bay + stilt/podium + optional basement)
    parking_zones: list[ParkingZone] = []
    vis_poly = _rect_poly(margin, 1200, min(w - margin, margin + 22_000), 4600)
    vis_area = _poly_area_sqm(vis_poly)
    vis_bays = max(4, int(vis_area // 28.0))
    parking_zones.append(
        ParkingZone(
            id="pk_surface",
            name="Surface Visitor Parking",
            kind="surface_visitor",
            polygon_mm=vis_poly,
            levels=1,
            estimated_car_bays=vis_bays,
            accessible_bays=max(1, vis_bays // 15),
            ev_ready_bays=max(1, vis_bays // 5),
            bylaw_status=VerificationStatus.UNVERIFIED,
        )
    )
    if req.stilt_or_podium_floors > 0:
        for b in buildings:
            if b.kind == "amenity_clubhouse" or b.kind == "utility_block":
                continue
            bays = max(4, int((b.footprint_area_sqm * req.stilt_or_podium_floors * 0.78) // 28.0))
            parking_zones.append(
                ParkingZone(
                    id=f"pk_stilt_{b.id}",
                    name=f"{b.name} {'Podium' if req.stilt_or_podium_floors > 1 else 'Stilt'} Parking",
                    kind="podium" if req.stilt_or_podium_floors > 1 else "stilt",
                    polygon_mm=b.footprint_mm,
                    levels=req.stilt_or_podium_floors,
                    estimated_car_bays=bays,
                    accessible_bays=max(1, bays // 20),
                    ev_ready_bays=max(2, bays // 5),
                    bylaw_status=VerificationStatus.UNVERIFIED,
                )
            )
    if req.include_basement_parking:
        bm_poly = _rect_poly(margin, margin, w - margin, d - margin)
        bm_area = _poly_area_sqm(bm_poly)
        bm_bays = max(12, int((bm_area * 0.65) // 32.0))
        parking_zones.append(
            ParkingZone(
                id="pk_basement_1",
                name="Basement Level 1 Parking",
                kind="basement",
                polygon_mm=bm_poly,
                levels=1,
                estimated_car_bays=bm_bays,
                accessible_bays=max(2, bm_bays // 20),
                ev_ready_bays=max(4, bm_bays // 4),
                bylaw_status=VerificationStatus.UNVERIFIED,
            )
        )

    # 5. Emergency access fire-tender loop + hydrants + assembly point
    emergency = EmergencyAccessRoute(
        id="fire_loop",
        loop_points_mm=loop_pts,
        min_width_mm=6000,
        turning_radius_mm=9000,
        hydrant_positions_mm=[
            Point2D(x=fire_road_inset, y=fire_road_inset),
            Point2D(x=w - fire_road_inset, y=fire_road_inset),
            Point2D(x=w - fire_road_inset, y=d - fire_road_inset),
            Point2D(x=fire_road_inset, y=d - fire_road_inset),
        ],
        assembly_point_mm=Point2D(x=(park_x0 + max(park_x0 + 4000, park_x1)) // 2, y=(park_y0 + park_y1) // 2),
        bylaw_status=VerificationStatus.UNVERIFIED,
        bylaw_note="6.0 m fire-tender drive & 9.0 m turning radius are NBC concept guidelines only — UNVERIFIED pending local Fire NOC.",
    )

    # 6. Connected Water, Stormwater & Sewerage networks
    total_occ = sum(b.estimated_occupants for b in buildings)
    lpcd = 45.0 if dev == "commercial_complex" else (90.0 if dev == "mixed_use" else 135.0)
    water_kld = round((total_occ * lpcd) / 1000.0, 2)
    sewage_kld = round(water_kld * 0.80, 2)
    ugt_kl = round(max(10.0, water_kld * 1.5), 1)

    nodes: list[UtilityNode] = [
        UtilityNode(id="w_ugt", network="water_supply", role="ugt_sump", position_mm=Point2D(x=4500, y=4500), capacity_kl=ugt_kl, label="UGT Water Sump"),
        UtilityNode(id="s_stp", network="sewerage", role="stp_inlet", position_mm=Point2D(x=w - 5000, y=d - 5000), capacity_kl=round(sewage_kld * 1.2, 1), label="STP Inlet"),
        UtilityNode(id="s_muni", network="sewerage", role="municipal_tie_in", position_mm=Point2D(x=w - 5000, y=0), label="Municipal Sewer Tie-in"),
        UtilityNode(id="sw_rwh", network="stormwater_drainage", role="rwh_recharge", position_mm=Point2D(x=5000, y=d - 5000), label="RWH Recharge Pit 1"),
        UtilityNode(id="sw_muni", network="stormwater_drainage", role="municipal_tie_in", position_mm=Point2D(x=5000, y=0), label="Stormwater Outfall"),
    ]
    pipes: list[UtilityPipe] = [
        UtilityPipe(id="sp_stp_muni", network="sewerage", from_node_id="s_stp", to_node_id="s_muni", points_mm=[Point2D(x=w - 5000, y=d - 5000), Point2D(x=w - 5000, y=0)], diameter_mm=250, invert_slope_note="Min 1:100 gravity fall (verify site invert levels)."),
        UtilityPipe(id="swp_rwh_out", network="stormwater_drainage", from_node_id="sw_rwh", to_node_id="sw_muni", points_mm=[Point2D(x=5000, y=d - 5000), Point2D(x=5000, y=0)], diameter_mm=300, invert_slope_note="Overflow from RWH pit to municipal drain."),
    ]
    for b in buildings:
        bx0, by0, bx1, by1 = _rect_of(b.footprint_mm)
        cx, cy = (bx0 + bx1) // 2, (by0 + by1) // 2
        wn_id = f"w_riser_{b.id}"
        sn_id = f"s_ic_{b.id}"
        sw_id = f"sw_pit_{b.id}"
        nodes.append(UtilityNode(id=wn_id, network="water_supply", role="building_riser", position_mm=Point2D(x=cx, y=by0), label=f"{b.name} Water Riser"))
        nodes.append(UtilityNode(id=sn_id, network="sewerage", role="inspection_chamber", position_mm=Point2D(x=bx1, y=cy), label=f"{b.name} IC"))
        nodes.append(UtilityNode(id=sw_id, network="stormwater_drainage", role="catch_pit", position_mm=Point2D(x=bx0, y=by0), label=f"{b.name} Catch Pit"))
        pipes.append(
            UtilityPipe(
                id=f"wp_{b.id}",
                network="water_supply",
                from_node_id="w_ugt",
                to_node_id=wn_id,
                points_mm=[Point2D(x=4500, y=4500), Point2D(x=cx, y=4500), Point2D(x=cx, y=by0)],
                diameter_mm=100 if b.total_floors >= 5 else 65,
                invert_slope_note="Pressurized UPVC/HDPE distribution header.",
            )
        )
        pipes.append(
            UtilityPipe(
                id=f"sp_{b.id}",
                network="sewerage",
                from_node_id=sn_id,
                to_node_id="s_stp",
                points_mm=[Point2D(x=bx1, y=cy), Point2D(x=w - 5000, y=cy), Point2D(x=w - 5000, y=d - 5000)],
                diameter_mm=150,
                invert_slope_note="Min 1:80 sewer slope to STP (concept).",
            )
        )
        pipes.append(
            UtilityPipe(
                id=f"swp_{b.id}",
                network="stormwater_drainage",
                from_node_id=sw_id,
                to_node_id="sw_rwh",
                points_mm=[Point2D(x=bx0, y=by0), Point2D(x=5000, y=by0), Point2D(x=5000, y=d - 5000)],
                diameter_mm=200,
                invert_slope_note="Stormwater pipe routed to RWH recharge pit.",
            )
        )

    utilities = UtilityNetworkSummary(
        nodes=nodes,
        pipes=pipes,
        estimated_water_demand_kld=water_kld,
        estimated_sewage_load_kld=sewage_kld,
        ugt_storage_kl=ugt_kl,
        rwh_pits_count=max(1, len(buildings) // 2),
        assumption_note=f"Concept estimate using {lpcd:g} LPCD × {total_occ} occupants; sewage = 80% of water; UGT = 1.5 days storage. Verify with IS 1172 & local utility board.",
        bylaw_status=VerificationStatus.UNVERIFIED,
    )

    model = SiteDevelopmentModel(
        site_id=site_id,
        name=req.name,
        development_type=dev,
        width_mm=w,
        depth_mm=d,
        road_side=req.road_side,
        north_direction_deg=req.north_direction_deg,
        buildings=buildings,
        roads=roads,
        emergency_access=emergency,
        open_spaces=open_spaces,
        parking_zones=parking_zones,
        amenities=amenities,
        utilities=utilities,
        bylaw_status=VerificationStatus.UNVERIFIED,
    )
    metrics = validate_site_development(model)
    return SiteDevResponse(model=model, metrics=metrics)


def validate_site_development(model: SiteDevelopmentModel) -> SiteMetricsSummary:
    """Validate site geometry, spacing, vertical cores, emergency access & utility connectivity."""
    issues: list[SiteValidationIssue] = []
    rects = [(b, _rect_of(b.footprint_mm)) for b in model.buildings]

    # 1. Site boundary & overlap checks
    for b, r in rects:
        if r[0] < 0 or r[1] < 0 or r[2] > model.width_mm or r[3] > model.depth_mm:
            issues.append(SiteValidationIssue(code="OUTSIDE_SITE", severity="critical", message=f"Building '{b.name}' extends outside site boundary.", element_ids=[b.id]))
    for i in range(len(rects)):
        ba, ra = rects[i]
        for j in range(i + 1, len(rects)):
            bb, rb = rects[j]
            if _overlap_positive(ra, rb):
                issues.append(SiteValidationIssue(code="BUILDING_OVERLAP", severity="critical", message=f"Buildings '{ba.name}' and '{bb.name}' overlap.", element_ids=[ba.id, bb.id]))
            elif ba.kind != "amenity_clubhouse" and bb.kind != "amenity_clubhouse":
                gap = _rect_gap(ra, rb)
                if gap < 6000:
                    issues.append(
                        SiteValidationIssue(
                            code="FIRE_SPACING_LOW",
                            severity="warning",
                            message=f"Gap between '{ba.name}' and '{bb.name}' is {gap / 1000:.1f} m (< 6.0 m guideline, UNVERIFIED).",
                            element_ids=[ba.id, bb.id],
                        )
                    )

    # 2. Lift, shared stair & fire egress checks
    for b in model.buildings:
        if b.total_floors > 2 and b.vertical_core.lift_count < 1:
            issues.append(SiteValidationIssue(code="MISSING_LIFT", severity="critical", message=f"'{b.name}' has {b.total_floors} floors with no lift.", element_ids=[b.id]))
        if (b.total_floors >= 6 or b.height_mm >= 15_000) and b.vertical_core.stair_count < 2:
            issues.append(SiteValidationIssue(code="SINGLE_STAIR_TALL", severity="warning", message=f"'{b.name}' ({b.height_mm / 1000:.1f} m) should provide >= 2 staircases (UNVERIFIED fire code).", element_ids=[b.id]))

    # 3. Emergency access width check
    if model.emergency_access.min_width_mm < 6000:
        issues.append(SiteValidationIssue(code="FIRE_ROAD_NARROW", severity="warning", message=f"Emergency access width {model.emergency_access.min_width_mm / 1000:.1f} m < 6.0 m guideline (UNVERIFIED).", element_ids=[model.emergency_access.id]))

    # 4. Utility connectivity check
    connected_to = {p.to_node_id for p in model.utilities.pipes}
    connected_from = {p.from_node_id for p in model.utilities.pipes}
    for b in model.buildings:
        if f"w_riser_{b.id}" not in connected_to:
            issues.append(SiteValidationIssue(code="NO_WATER_LINK", severity="warning", message=f"'{b.name}' has no connected water riser pipe.", element_ids=[b.id]))
        if f"s_ic_{b.id}" not in connected_from:
            issues.append(SiteValidationIssue(code="NO_SEWER_LINK", severity="warning", message=f"'{b.name}' has no connected sewer inspection chamber pipe.", element_ids=[b.id]))

    site_area_sqm = round((model.width_mm * model.depth_mm) / 1_000_000.0, 2)
    total_fp = round(sum(b.footprint_area_sqm for b in model.buildings), 2)
    total_bua = round(sum(b.total_bua_sqm for b in model.buildings), 2)
    open_sqm = round(sum(z.area_sqm for z in model.open_spaces), 2)

    has_crit = any(i.severity == "critical" for i in issues)
    return SiteMetricsSummary(
        site_area_sqm=site_area_sqm,
        total_footprint_sqm=total_fp,
        ground_coverage_pct=round((total_fp / max(1.0, site_area_sqm)) * 100.0, 1),
        total_bua_sqm=total_bua,
        far_fsi=round(total_bua / max(1.0, site_area_sqm), 2),
        open_space_sqm=open_sqm,
        open_space_pct=round((open_sqm / max(1.0, site_area_sqm)) * 100.0, 1),
        total_units=sum(b.total_units for b in model.buildings),
        total_estimated_occupants=sum(b.estimated_occupants for b in model.buildings),
        total_parking_bays=sum(p.estimated_car_bays for p in model.parking_zones),
        total_lifts=sum(b.vertical_core.lift_count for b in model.buildings),
        total_shared_stairs=sum(b.vertical_core.stair_count for b in model.buildings),
        max_building_height_m=round(max((b.height_mm for b in model.buildings), default=0) / 1000.0, 1),
        water_demand_kld=model.utilities.estimated_water_demand_kld,
        sewage_load_kld=model.utilities.estimated_sewage_load_kld,
        is_valid=not has_crit,
        issues=issues,
        disclaimers=[
            "ILLUSTRATIVE CONCEPT MASTERPLAN — Not a permit, structural, or fire-NOC submission.",
            "All FAR/FSI, ground coverage, fire spacing, lift/stair counts, parking ratios & LPCD water rates are UNVERIFIED until checked against local city bylaws & NBC.",
            "Existing single-plot 2-floor BuildingModel remains unaffected for detailed villa/house interior generation.",
        ],
    )
