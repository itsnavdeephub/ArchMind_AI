"""Site-level masterplan schemas for housing societies, commercial complexes, and mixed-use campuses.

All planar coordinates and dimensions are integer millimetres (mm) in the site-local frame:
origin (0, 0) at south-west corner, +X east, +Y north, +Z up.
Supports unlimited multi-storey buildings (apartment blocks, commercial towers, podiums,
clubhouses, utility blocks), vertical cores (lifts & shared staircases), internal roads,
emergency fire-tender loops, community parks, parking zones, shared amenities, and
water / stormwater / sewerage utility networks.

All regulatory thresholds (FAR/FSI, fire setbacks, lift counts, water LPCD, parking ratios)
are marked UNVERIFIED until replaced with verified local municipal bylaws / NBC clauses.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from archmind.models.common import (
    Identifier,
    NonEmptyStr,
    PlotSide,
    Point2D,
    PosLengthMm,
    StrictBaseModel,
    VerificationStatus,
)

DevelopmentType = Literal["housing_society", "commercial_complex", "mixed_use"]
SiteBuildingKind = Literal[
    "apartment_block",
    "commercial_block",
    "mixed_use_block",
    "amenity_clubhouse",
    "utility_block",
]
RoadKind = Literal["primary_spine", "internal_loop", "service_lane"]
OpenSpaceKind = Literal["central_park", "play_area", "landscaped_buffer", "plaza"]
ParkingKind = Literal["surface_visitor", "stilt", "podium", "basement"]
AmenityKind = Literal[
    "clubhouse",
    "swimming_pool",
    "gym",
    "community_hall",
    "jogging_track",
    "gatehouse",
    "solar_array",
    "stp_plant",
    "dg_substation",
]
UtilityNetworkKind = Literal["water_supply", "stormwater_drainage", "sewerage"]
StairEnclosureKind = Literal["fire_pressurized", "enclosed_dog_leg", "open_external"]


class UnitMixEntry(StrictBaseModel):
    """Apartment or commercial suite count per floor."""

    label: str = Field(min_length=1, max_length=64)
    units_per_floor: int = Field(strict=True, ge=1, le=60)
    approx_area_sqm: float = Field(gt=0.0, le=5000.0)
    occupants_per_unit: float = Field(gt=0.0, le=50.0)


class VerticalCoreSpec(StrictBaseModel):
    """Shared vertical circulation core (lifts & shared staircases) inside a site building."""

    id: Identifier
    footprint_mm: list[Point2D]
    lift_count: int = Field(strict=True, ge=0, le=20)
    lift_capacity_persons: int = Field(strict=True, ge=4, le=26)
    fire_lift_included: bool = False
    stair_count: int = Field(strict=True, ge=1, le=8)
    stair_width_mm: int = Field(strict=True, ge=900, le=3000)
    stair_enclosure: StairEnclosureKind = "enclosed_dog_leg"
    accessibility_note: str
    bylaw_status: VerificationStatus = VerificationStatus.UNVERIFIED


class SiteBuilding(StrictBaseModel):
    """Multi-storey building block inside a site-level masterplan (no 2-floor cap)."""

    id: Identifier
    name: NonEmptyStr
    kind: SiteBuildingKind
    footprint_mm: list[Point2D]
    total_floors: int = Field(strict=True, ge=1, le=40)
    stilt_or_podium_floors: int = Field(default=0, strict=True, ge=0, le=6)
    floor_to_floor_height_mm: int = Field(default=3150, strict=True, ge=2600, le=5500)
    footprint_area_sqm: float = Field(gt=0.0)
    total_bua_sqm: float = Field(gt=0.0)
    height_mm: PosLengthMm
    unit_mix: list[UnitMixEntry] = Field(default_factory=list)
    total_units: int = Field(default=0, strict=True, ge=0)
    estimated_occupants: int = Field(default=0, strict=True, ge=0)
    vertical_core: VerticalCoreSpec
    linked_building_model_id: str | None = None


class SiteRoadSegment(StrictBaseModel):
    """Internal vehicular road centerline & carriageway width in integer mm."""

    id: Identifier
    name: NonEmptyStr
    kind: RoadKind
    centerline_mm: list[Point2D]
    width_mm: int = Field(strict=True, ge=3000, le=18000)
    footpath_width_mm: int = Field(default=1500, strict=True, ge=0, le=4000)
    one_way: bool = False


class EmergencyAccessRoute(StrictBaseModel):
    """Fire-tender perimeter loop, turning radii, hydrants & assembly point."""

    id: Identifier
    loop_points_mm: list[Point2D]
    min_width_mm: int = Field(strict=True, ge=4500, le=12000)
    turning_radius_mm: int = Field(strict=True, ge=6000, le=15000)
    hydrant_positions_mm: list[Point2D]
    assembly_point_mm: Point2D
    bylaw_status: VerificationStatus = VerificationStatus.UNVERIFIED
    bylaw_note: str


class OpenSpaceZone(StrictBaseModel):
    """Community park, play area, landscaped buffer, or commercial plaza."""

    id: Identifier
    name: NonEmptyStr
    kind: OpenSpaceKind
    polygon_mm: list[Point2D]
    area_sqm: float = Field(gt=0.0)
    tree_positions_mm: list[Point2D] = Field(default_factory=list)


class ParkingZone(StrictBaseModel):
    """Dedicated surface, stilt, podium, or basement parking area."""

    id: Identifier
    name: NonEmptyStr
    kind: ParkingKind
    polygon_mm: list[Point2D]
    levels: int = Field(default=1, strict=True, ge=1, le=5)
    estimated_car_bays: int = Field(strict=True, ge=0)
    accessible_bays: int = Field(default=0, strict=True, ge=0)
    ev_ready_bays: int = Field(default=0, strict=True, ge=0)
    bylaw_status: VerificationStatus = VerificationStatus.UNVERIFIED


class AmenityItem(StrictBaseModel):
    """Shared campus amenity (clubhouse, pool, gym, STP, DG room, solar array, gatehouse)."""

    id: Identifier
    name: NonEmptyStr
    kind: AmenityKind
    position_mm: Point2D
    area_sqm: float = Field(ge=0.0)
    building_id: str | None = None
    note: str


class UtilityNode(StrictBaseModel):
    """Node inside a water supply, stormwater, or sewerage network."""

    id: Identifier
    network: UtilityNetworkKind
    role: Literal["ugt_sump", "oht_header", "building_riser", "inspection_chamber", "stp_inlet", "municipal_tie_in", "catch_pit", "rwh_recharge"]
    position_mm: Point2D
    capacity_kl: float | None = None
    label: str


class UtilityPipe(StrictBaseModel):
    """Connected pipe segment between two utility nodes in integer mm."""

    id: Identifier
    network: UtilityNetworkKind
    from_node_id: str
    to_node_id: str
    points_mm: list[Point2D]
    diameter_mm: int = Field(strict=True, ge=50, le=1200)
    invert_slope_note: str


class UtilityNetworkSummary(StrictBaseModel):
    """Complete site water supply, stormwater drainage, and sewerage networks."""

    nodes: list[UtilityNode]
    pipes: list[UtilityPipe]
    estimated_water_demand_kld: float = Field(ge=0.0)
    estimated_sewage_load_kld: float = Field(ge=0.0)
    ugt_storage_kl: float = Field(ge=0.0)
    rwh_pits_count: int = Field(strict=True, ge=1)
    assumption_note: str
    bylaw_status: VerificationStatus = VerificationStatus.UNVERIFIED


class SiteValidationIssue(StrictBaseModel):
    code: str
    severity: Literal["critical", "warning", "info"]
    message: str
    element_ids: list[str] = Field(default_factory=list)


class SiteMetricsSummary(StrictBaseModel):
    site_area_sqm: float
    total_footprint_sqm: float
    ground_coverage_pct: float
    total_bua_sqm: float
    far_fsi: float
    open_space_sqm: float
    open_space_pct: float
    total_units: int
    total_estimated_occupants: int
    total_parking_bays: int
    total_lifts: int
    total_shared_stairs: int
    max_building_height_m: float
    water_demand_kld: float
    sewage_load_kld: float
    is_valid: bool
    issues: list[SiteValidationIssue]
    disclaimers: list[str]


class SiteDevelopmentModel(StrictBaseModel):
    """Canonical site-level model for housing societies and commercial developments."""

    schema_version: str = "1.0.0"
    unit: Literal["mm"] = "mm"
    site_id: Identifier
    name: NonEmptyStr
    development_type: DevelopmentType
    width_mm: PosLengthMm
    depth_mm: PosLengthMm
    road_side: PlotSide = PlotSide.SOUTH
    north_direction_deg: float = 0.0
    buildings: list[SiteBuilding]
    roads: list[SiteRoadSegment]
    emergency_access: EmergencyAccessRoute
    open_spaces: list[OpenSpaceZone]
    parking_zones: list[ParkingZone]
    amenities: list[AmenityItem]
    utilities: UtilityNetworkSummary
    bylaw_status: VerificationStatus = VerificationStatus.UNVERIFIED


class SiteDevGenerateRequest(StrictBaseModel):
    """Inputs to generate a deterministic multi-building masterplan."""

    name: str = Field(default="Greenview Residency", min_length=1, max_length=120)
    development_type: DevelopmentType = "housing_society"
    width_mm: int = Field(default=90_000, strict=True, ge=30_000, le=500_000)
    depth_mm: int = Field(default=75_000, strict=True, ge=30_000, le=500_000)
    road_side: PlotSide = PlotSide.SOUTH
    north_direction_deg: float = 0.0
    num_blocks: int = Field(default=4, strict=True, ge=1, le=8)
    floors_per_block: int = Field(default=8, strict=True, ge=2, le=25)
    stilt_or_podium_floors: int = Field(default=1, strict=True, ge=0, le=4)
    include_clubhouse: bool = True
    include_basement_parking: bool = False


class SiteDevResponse(StrictBaseModel):
    model: SiteDevelopmentModel
    metrics: SiteMetricsSummary
