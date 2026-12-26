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
        net_floor_sqm = round(fp_sqm * 0.80, 1)  # 20% core/circulation allowance
        if net_floor_sqm >= 250.0:
            u3 = max(1, int(net_floor_sqm // 260))
            rem = max(0.0, net_floor_sqm - u3 * 145.0)
            u2 = int(rem // 105.0)
            if u2 > 0:
                unit_mix.append(UnitMixEntry(label="2BHK", units_per_floor=u2, approx_area_sqm=105.0, occupants_per_unit=4.0))
            unit_mix.append(UnitMixEntry(label="3BHK", units_per_floor=u3, approx_area_sqm=145.0, occupants_per_unit=5.0))
        elif net_floor_sqm >= 105.0:
            u2 = max(1, int(net_floor_sqm // 105.0))
            unit_mix.append(UnitMixEntry(label="2BHK", units_per_floor=u2, approx_area_sqm=105.0, occupants_per_unit=4.0))
        else:
            unit_mix.append(UnitMixEntry(label="1BHK / Studio", units_per_floor=1, approx_area_sqm=max(25.0, net_floor_sqm), occupants_per_unit=2.5))
        total_units = sum(u.units_per_floor for u in unit_mix) * hab_floors
        occupants = int(round(sum(u.units_per_floor * u.occupants_per_unit for u in unit_mix) * hab_floors))
    elif kind == "commercial_block":
        net_floor_sqm = round(fp_sqm * 0.78, 1)
        if net_floor_sqm >= 120.0:
            suites = max(1, int(net_floor_sqm // 120.0))
            unit_mix = [
                UnitMixEntry(label="Office / Retail Suite", units_per_floor=suites, approx_area_sqm=120.0, occupants_per_unit=10.0),
            ]
        else:
            unit_mix = [
                UnitMixEntry(label="Compact Retail / Office", units_per_floor=1, approx_area_sqm=max(25.0, net_floor_sqm), occupants_per_unit=6.0),
            ]
        total_units = sum(u.units_per_floor for u in unit_mix) * hab_floors
        occupants = int(round(sum(u.units_per_floor * u.occupants_per_unit for u in unit_mix) * hab_floors))
    elif kind == "mixed_use_block":
        net_floor_sqm = round(fp_sqm * 0.78, 1)
        retail_area = min(130.0, max(25.0, net_floor_sqm))
        retail = max(1, int(net_floor_sqm // retail_area)) if net_floor_sqm >= 60.0 else 1
        apt_area = min(125.0, max(35.0, net_floor_sqm))
        apts = max(1, int(net_floor_sqm // apt_area)) if net_floor_sqm >= 60.0 else 1
        # Mixed-use stacks retail on ground/podium and apartments on upper floors (never side-by-side exceeding 1 floor!)
        unit_mix = [
            UnitMixEntry(label="Ground Retail (Floor 0)", units_per_floor=retail, approx_area_sqm=round(retail_area, 1), occupants_per_unit=8.0),
            UnitMixEntry(label="Upper Apt (2/3BHK)", units_per_floor=apts, approx_area_sqm=round(apt_area, 1), occupants_per_unit=4.5),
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


def _road_segment_rects(road: SiteRoadSegment) -> list[Rect]:
    """Convert an axis-aligned road polyline into exact carriageway Rect strips."""
    hw = road.width_mm // 2
    rects: list[Rect] = []
    pts = road.centerline_mm
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        x0, x1 = min(a.x, b.x), max(a.x, b.x)
        y0, y1 = min(a.y, b.y), max(a.y, b.y)
        if x1 - x0 >= y1 - y0:
            rects.append((x0, y0 - hw, x1, y1 + hw))
        else:
            rects.append((x0 - hw, y0, x1 + hw, y1))
    return rects


def generate_site_development(req: SiteDevGenerateRequest) -> SiteDevResponse:
    """Generate a collision-free masterplan reserving road corridors BEFORE placing buildings."""
    w = req.width_mm
    d = req.depth_mm
    dev = req.development_type
    site_id = _slug(req.name)

    fire_road_inset = 3000  # centerline of 6m perimeter loop road (spans 0..6000 mm)
    margin = 8000  # inner buildable envelope strictly clear of 6m perimeter fire loop + 2m verge
    spine_w = 7500
    spine_half = spine_w // 2
    corridor_pad = 1250  # footpath/buffer on each side -> 10m clear spine corridor!
    spine_corridor_half = spine_half + corridor_pad

    # 1. Reserve internal perimeter loop road & entry spine FIRST (stops cleanly at central park!)
    loop_pts = [
        Point2D(x=fire_road_inset, y=fire_road_inset),
        Point2D(x=w - fire_road_inset, y=fire_road_inset),
        Point2D(x=w - fire_road_inset, y=d - fire_road_inset),
        Point2D(x=fire_road_inset, y=d - fire_road_inset),
        Point2D(x=fire_road_inset, y=fire_road_inset),
    ]
    # Primary spine road enters from road_side straight to the opposite side along a clear corridor
    spine_vertical = req.road_side in (PlotSide.SOUTH, PlotSide.NORTH)
    if req.road_side == PlotSide.SOUTH:
        spine_pts = [Point2D(x=w // 2, y=0), Point2D(x=w // 2, y=d - fire_road_inset)]
    elif req.road_side == PlotSide.NORTH:
        spine_pts = [Point2D(x=w // 2, y=d), Point2D(x=w // 2, y=fire_road_inset)]
    elif req.road_side == PlotSide.EAST:
        spine_pts = [Point2D(x=w, y=d // 2), Point2D(x=fire_road_inset, y=d // 2)]
    else:
        spine_pts = [Point2D(x=0, y=d // 2), Point2D(x=w - fire_road_inset, y=d // 2)]

    roads = [
        SiteRoadSegment(id="road_perimeter_loop", name="Perimeter Fire & Access Loop", kind="internal_loop", centerline_mm=loop_pts, width_mm=6000, footpath_width_mm=1500),
        SiteRoadSegment(id="road_entry_spine", name="Main Entry Boulevard", kind="primary_spine", centerline_mm=spine_pts, width_mm=spine_w, footpath_width_mm=1500),
    ]

    # 2. Compute strictly road-free buildable quadrants on either side of the spine corridor!
    f2f_mm = 3800 if dev == "commercial_complex" else (3450 if dev == "mixed_use" else 3150)
    bkind: SiteBuildingKind = (
        "commercial_block" if dev == "commercial_complex" else ("mixed_use_block" if dev == "mixed_use" else "apartment_block")
    )
    buildings: list[SiteBuilding] = []
    park_rects: list[Rect] = []
    club_rect: Rect | None = None
    amenities: list[AmenityItem] = []

    if spine_vertical:
        # Left zone [margin .. w//2 - spine_corridor_half], Right zone [w//2 + spine_corridor_half .. w - margin]
        side_x0_l, side_x1_l = margin, max(margin + 3000, w // 2 - spine_corridor_half)
        side_x0_r, side_x1_r = min(w - margin - 3000, w // 2 + spine_corridor_half), w - margin
        band_w_l = side_x1_l - side_x0_l
        band_w_r = side_x1_r - side_x0_r
        usable_d = max(12_000, d - 2 * margin)
        n_left = math.ceil(req.num_blocks / 2)
        n_right = req.num_blocks - n_left
        gap_y = 6500

        def place_col(count: int, x0: int, x1: int, start_idx: int, reserve_club_h: int = 0) -> int:
            if count <= 0 or (x1 - x0) < 4000:
                return start_idx
            bw = min(22_000, x1 - x0)
            bx0 = x0 + (x1 - x0 - bw) // 2
            bx1 = bx0 + bw
            avail_d_col = max(4500 * count + gap_y * (count - 1), usable_d - reserve_club_h)
            max_h = (avail_d_col - gap_y * (count - 1)) // count
            bh = max(4500, min(20_000, max_h))
            total_h = count * bh + (count - 1) * gap_y
            y_cur = margin + (0 if reserve_club_h > 0 else max(0, (usable_d - total_h) // 2))
            for _ in range(count):
                start_idx += 1
                label = f"Block {chr(64 + start_idx)}" if dev == "commercial_complex" else f"Tower {chr(64 + start_idx)}"
                buildings.append(_make_building(f"blk_{start_idx}", label, bkind, (bx0, y_cur, bx1, y_cur + bh), req.floors_per_block, req.stilt_or_podium_floors, f2f_mm))
                y_cur += bh + gap_y
            return start_idx

        reserve_r = 14_000 if (req.include_clubhouse and n_right > 0 and usable_d >= 36_000 and band_w_r >= 10_000) else 0
        idx_after = place_col(n_left, side_x0_l, side_x1_l, 0)
        place_col(n_right, side_x0_r, side_x1_r, idx_after, reserve_club_h=reserve_r)

        # Central park occupies top/free band strictly inside one side if right side has fewer blocks, else south-west/west strip clear of spine!
        if req.include_clubhouse and band_w_r >= 8000 and n_right < n_left and n_right > 0:
            park_rects.append((side_x0_r, d - margin - 8000, side_x1_r, d - margin))
        elif n_right == 0 and band_w_r >= 6000:
            park_rects.append((side_x0_r, margin, side_x1_r, d - margin))
        else:
            park_rects.append((side_x0_l, d - min(margin, 8000) + 1000, side_x1_l, d - 6500))
            if (park_rects[0][3] - park_rects[0][1]) < 2000:
                park_rects = [(w - 7500, margin, w - 6500, d - margin)]

        # Better central green buffer along perimeter inside west/east edge (never touching towers or roads!)
        park_y0, park_y1 = margin, d - margin
        park_poly_rect = (max(6300, margin - 1600), park_y0, min(side_x0_l - 400, margin - 200), park_y1)
        if n_right == 0 and band_w_r >= 6000:
            park_poly_rect = (side_x0_r, margin, side_x1_r, d - margin)
            if req.include_clubhouse and (side_x1_r - side_x0_r) >= 10_000 and (d - 2 * margin) >= 18_000:
                cw = min(14_000, side_x1_r - side_x0_r - 2000)
                ch = min(10_000, (d - 2 * margin) // 3)
                club_rect = (side_x0_r + 1000, margin, side_x0_r + 1000 + cw, margin + ch)
                park_poly_rect = (side_x0_r, margin + ch + 3000, side_x1_r, d - margin)
        elif req.include_clubhouse and (w - margin - side_x0_r) >= 10_000:
            # Place clubhouse in clear pocket inside right strip above last right tower if room exists
            right_blks = [b for b in buildings if _rect_of(b.footprint_mm)[0] >= side_x0_r - 10]
            max_ry1 = max((_rect_of(b.footprint_mm)[3] for b in right_blks), default=margin)
            if (d - margin - max_ry1) >= 11_000:
                cw = min(12_000, side_x1_r - side_x0_r)
                club_rect = (side_x0_r, max_ry1 + 6000, side_x0_r + cw, min(d - margin, max_ry1 + 6000 + 8000))
    else:
        # Horizontal spine road at y = d//2 -> South zone [margin .. d//2 - spine_corridor_half], North zone [d//2 + spine_corridor_half .. d - margin]
        side_y0_s, side_y1_s = margin, max(margin + 3000, d // 2 - spine_corridor_half)
        side_y0_n, side_y1_n = min(d - margin - 3000, d // 2 + spine_corridor_half), d - margin
        usable_w = max(12_000, w - 2 * margin)
        n_south = math.ceil(req.num_blocks / 2)
        n_north = req.num_blocks - n_south
        gap_x = 6500

        def place_row_h(count: int, y0: int, y1: int, start_idx: int) -> int:
            if count <= 0 or (y1 - y0) < 4000:
                return start_idx
            bh = min(20_000, y1 - y0)
            by0 = y0 + (y1 - y0 - bh) // 2
            by1 = by0 + bh
            max_w = (usable_w - gap_x * (count - 1)) // count
            bw = max(4500, min(24_000, max_w))
            total_w = count * bw + (count - 1) * gap_x
            x_cur = margin + max(0, (usable_w - total_w) // 2)
            for _ in range(count):
                start_idx += 1
                label = f"Block {chr(64 + start_idx)}" if dev == "commercial_complex" else f"Tower {chr(64 + start_idx)}"
                buildings.append(_make_building(f"blk_{start_idx}", label, bkind, (x_cur, by0, x_cur + bw, by1), req.floors_per_block, req.stilt_or_podium_floors, f2f_mm))
                x_cur += bw + gap_x
            return start_idx

        idx_after = place_row_h(n_south, side_y0_s, side_y1_s, 0)
        place_row_h(n_north, side_y0_n, side_y1_n, idx_after)
        if n_north == 0 and (side_y1_n - side_y0_n) >= 6000:
            park_poly_rect = (margin, side_y0_n, w - margin, side_y1_n)
        else:
            park_poly_rect = (margin, max(6300, margin - 1600), w - margin, min(side_y0_s - 400, margin - 200))

    if club_rect is not None:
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

    px0, py0, px1, py1 = park_poly_rect
    if px1 - px0 < 2000:
        px1 = px0 + 2000
    if py1 - py0 < 2000:
        py1 = py0 + 2000
    park_poly = _rect_poly(px0, py0, px1, py1)
    trees: list[Point2D] = []
    if px1 - px0 >= 4000 and py1 - py0 >= 4000:
        for tx in range(px0 + 1800, px1 - 1200, max(5000, (px1 - px0) // 3)):
            trees.append(Point2D(x=tx, y=(py0 + py1) // 2))

    open_spaces = [
        OpenSpaceZone(
            id="park_central",
            name="Community Park & Green Belt" if dev == "housing_society" else ("Landscaped Plaza & Green Belt" if dev == "commercial_complex" else "Shared Landscaped Park"),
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
                position_mm=Point2D(x=(px0 + px1) // 2, y=(py0 + py1) // 2),
                area_sqm=96.0,
                note="Conceptual amenity position inside landscaped park zone.",
            )
        )
    gate_pos = (
        Point2D(x=max(7000, w // 2 - spine_half - 1500), y=2200)
        if req.road_side == PlotSide.SOUTH
        else Point2D(x=max(7000, w // 2 - spine_half - 1500), y=d - 2200)
        if req.road_side == PlotSide.NORTH
        else Point2D(x=w - 2200, y=max(7000, d // 2 - spine_half - 1500))
        if req.road_side == PlotSide.EAST
        else Point2D(x=2200, y=max(7000, d // 2 - spine_half - 1500))
    )
    amenities.extend([
        AmenityItem(id="am_gatehouse", name="Security Gatehouse & Boom Barrier", kind="gatehouse", position_mm=gate_pos, area_sqm=18.0, note="Controlled entry/exit beside primary boulevard."),
        AmenityItem(id="am_solar", name="Rooftop Solar PV Provision", kind="solar_array", position_mm=Point2D(x=w // 2, y=d - margin // 2), area_sqm=round(sum(b.footprint_area_sqm for b in buildings if b.kind != "utility_block") * 0.25, 1), note="Estimated 25% of clear roof slab reserved for net-metered solar PV."),
        AmenityItem(id="am_stp", name="STP / Sewage Treatment Zone", kind="stp_plant", position_mm=Point2D(x=w - 5000, y=d - 5000), area_sqm=48.0, note="Packaged decentralized STP sized from occupant sewage load (verify pollution board norms)."),
    ])

    # 4. Parking zones (surface visitor bay placed STRICTLY outside roads & buildings!)
    parking_zones: list[ParkingZone] = []
    if spine_vertical:
        # Clear pocket strictly between perimeter road (y=6000) and buildings (y=margin=8000), left of spine!
        vis_x0 = 6500
        vis_x1 = max(vis_x0 + 3000, min(w // 2 - spine_half - 600, vis_x0 + 18_000))
        vis_poly = _rect_poly(vis_x0, 6200, vis_x1, 7800)
    else:
        vis_y0 = 6500
        vis_y1 = max(vis_y0 + 3000, min(d // 2 - spine_half - 600, vis_y0 + 16_000))
        vis_poly = _rect_poly(6200, vis_y0, 7800, vis_y1)
    vis_area = _poly_area_sqm(vis_poly)
    vis_bays = max(2, int(vis_area // 28.0))
    parking_zones.append(
        ParkingZone(
            id="pk_surface",
            name="Surface Visitor Parking Bay",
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
        assembly_point_mm=Point2D(x=(px0 + px1) // 2, y=(py0 + py1) // 2),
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

    # 1. Site boundary, building overlap, road-building collision, parking collision & unit area checks
    for b, r in rects:
        if r[0] < 0 or r[1] < 0 or r[2] > model.width_mm or r[3] > model.depth_mm:
            issues.append(SiteValidationIssue(code="OUTSIDE_SITE", severity="critical", message=f"Building '{b.name}' extends outside site boundary.", element_ids=[b.id]))
        if b.kind in ("apartment_block", "commercial_block") and b.unit_mix:
            alloc_sqm = sum(u.units_per_floor * u.approx_area_sqm for u in b.unit_mix)
            if alloc_sqm > b.footprint_area_sqm * 0.85 + 0.5:
                issues.append(
                    SiteValidationIssue(
                        code="UNIT_AREA_EXCEEDS_FLOOR",
                        severity="critical",
                        message=f"'{b.name}' allocates {alloc_sqm:.1f} m²/floor inside {b.footprint_area_sqm:.1f} m² footprint (> 85% usable).",
                        element_ids=[b.id],
                    )
                )
        elif b.kind == "mixed_use_block" and b.unit_mix:
            for u in b.unit_mix:
                if u.units_per_floor * u.approx_area_sqm > b.footprint_area_sqm * 0.85 + 0.5:
                    issues.append(
                        SiteValidationIssue(
                            code="UNIT_AREA_EXCEEDS_FLOOR",
                            severity="critical",
                            message=f"'{b.name}' group '{u.label}' allocates {u.units_per_floor * u.approx_area_sqm:.1f} m² inside {b.footprint_area_sqm:.1f} m² floor.",
                            element_ids=[b.id],
                        )
                    )

    for road in model.roads:
        for rr in _road_segment_rects(road):
            for b, br in rects:
                if _overlap_positive(rr, br):
                    issues.append(
                        SiteValidationIssue(
                            code="ROAD_BUILDING_OVERLAP",
                            severity="critical",
                            message=f"Road '{road.name}' intersects building '{b.name}'.",
                            element_ids=[road.id, b.id],
                        )
                    )

    for pk in model.parking_zones:
        if pk.kind != "surface_visitor":
            continue
        pr = _rect_of(pk.polygon_mm)
        for b, br in rects:
            if _overlap_positive(pr, br):
                issues.append(
                    SiteValidationIssue(
                        code="PARKING_BUILDING_OVERLAP",
                        severity="critical",
                        message=f"Surface parking '{pk.name}' overlaps building '{b.name}'.",
                        element_ids=[pk.id, b.id],
                    )
                )
        for road in model.roads:
            for rr in _road_segment_rects(road):
                if _overlap_positive(pr, rr):
                    issues.append(
                        SiteValidationIssue(
                            code="PARKING_ROAD_OVERLAP",
                            severity="critical",
                            message=f"Surface parking '{pk.name}' overlaps road '{road.name}'.",
                            element_ids=[pk.id, road.id],
                        )
                    )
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
