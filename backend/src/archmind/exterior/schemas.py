"""Schemas for the Advanced Exterior Designer derived directly from the canonical BuildingModel."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from archmind.models.common import Identifier, PlotSide, Point2D, StrictBaseModel, VerificationStatus

FacadeStyleKey = Literal[
    "modern",
    "traditional",
    "luxury",
    "minimalist",
    "indian_contemporary",
]
ExteriorMaterialKey = Literal[
    "limestone",
    "brick",
    "teak",
    "basalt",
    "sandstone",
    "lime_plaster",
]
GateType = Literal["sliding_slat", "double_swing", "timber_louvre", "ornate_iron"]
LandscapePreset = Literal["lush_courtyard", "tropical_minimal", "zen_gravel", "lawn_hedge"]
BalconyRailingStyle = Literal["glass", "metal_picket", "terracotta_jali", "masonry_parapet"]
TerraceFeatureStyle = Literal["pergola_garden", "lounge_deck", "solar_minimal", "planter_parapet"]
ParkingSurface = Literal["cobble_paver", "concrete_grid", "permeable_grass", "granite_strip"]
ExteriorLightKind = Literal["bollard", "gate_lantern", "wall_sconce", "uplight", "terrace_cove"]


class FacadeMaterialPreset(StrictBaseModel):
    """Curated architectural exterior finish palette (offline procedural textures + hex colors)."""

    key: ExteriorMaterialKey
    name: str
    description: str
    wall_hex: str
    plinth_hex: str
    parapet_hex: str
    accent_hex: str
    wood_hex: str
    roof_hex: str
    metal_hex: str
    roughness: float = Field(ge=0.0, le=1.0)


class FacadeElement(StrictBaseModel):
    """Deterministic facade articulation element (jali screen, chajja, louver, cornice, pilaster)."""

    id: str
    kind: Literal["jali_screen", "chajja_overhang", "timber_louver", "cornice_band", "pilaster", "planter_ledge"]
    side: PlotSide
    center_mm: Point2D
    width_mm: int = Field(strict=True, gt=0)
    depth_mm: int = Field(strict=True, gt=0)
    height_mm: int = Field(strict=True, gt=0)
    base_z_mm: int = Field(strict=True, ge=0)
    material_hex: str
    note: str


class FacadeStylePreset(StrictBaseModel):
    """Named exterior architectural language preset."""

    key: FacadeStyleKey
    name: str
    region_note: str
    description: str
    default_material: ExteriorMaterialKey
    default_gate: GateType
    default_railing: BalconyRailingStyle
    default_terrace: TerraceFeatureStyle
    default_landscape: LandscapePreset
    has_jali_screens: bool = False
    has_chajja_overhangs: bool = False
    has_timber_louvers: bool = False
    has_pitched_eaves: bool = False
    has_stone_banding: bool = False
    recommended_kelvin: int = Field(strict=True, ge=2000, le=6500)


class BoundarySegment(StrictBaseModel):
    """Compound wall segment along the plot perimeter in integer millimetres."""

    id: str
    side: PlotSide
    start_mm: Point2D
    end_mm: Point2D
    height_mm: int = Field(strict=True, ge=600, le=3000)
    thickness_mm: int = Field(strict=True, ge=100, le=450)


class BoundaryWallSpec(StrictBaseModel):
    """Plot compound wall and road-side gate cutout specification."""

    road_side: PlotSide
    height_mm: int = Field(strict=True, ge=900, le=2400)
    thickness_mm: int = Field(strict=True, default=200)
    gate_type: GateType
    gate_width_mm: int = Field(strict=True, ge=2400, le=6000)
    gate_height_mm: int = Field(strict=True, ge=1200, le=2400)
    gate_start_mm: Point2D
    gate_end_mm: Point2D
    pedestrian_gate_width_mm: int = Field(strict=True, ge=900, le=1500)
    segments: list[BoundarySegment]
    pier_positions_mm: list[Point2D]
    wall_hex: str
    gate_hex: str
    bylaw_status: VerificationStatus = VerificationStatus.UNVERIFIED
    bylaw_note: str


class ParkingBaySpec(StrictBaseModel):
    """Single residential parking bay sized in integer millimetres."""

    id: str
    center_mm: Point2D
    width_mm: int = Field(strict=True, ge=2300)
    depth_mm: int = Field(strict=True, ge=4500)
    orientation: Literal["along_x", "along_y"]


class ParkingDrivewaySpec(StrictBaseModel):
    """Road-to-plot driveway apron and parking zone."""

    surface: ParkingSurface
    surface_hex: str
    driveway_polygon_mm: list[Point2D]
    bays: list[ParkingBaySpec]
    carport_canopy: bool
    canopy_height_mm: int = Field(strict=True, ge=2200, le=3600)
    ev_conduit_note: str
    source_status: VerificationStatus = VerificationStatus.UNVERIFIED
    compliance_note: str


class TreePlacement(StrictBaseModel):
    """Low-poly native shade/accent tree strictly outside building & driveway footprints."""

    id: str
    species_hint: str
    position_mm: Point2D
    canopy_radius_mm: int = Field(strict=True, ge=500, le=2800)
    height_mm: int = Field(strict=True, ge=1800, le=8500)


class GardenZone(StrictBaseModel):
    """Open-plot lawn, gravel court, or planter bed polygon."""

    id: str
    kind: Literal["lawn", "planter_bed", "gravel_court", "stepping_stone"]
    polygon_mm: list[Point2D]
    color_hex: str


class LandscapingSpec(StrictBaseModel):
    """Landscaping and garden layout derived from unbuilt plot setback area."""

    preset: LandscapePreset
    open_area_sqm: float = Field(ge=0.0)
    coverage_note: str
    trees: list[TreePlacement]
    zones: list[GardenZone]
    plant_palette: list[str]
    irrigation_note: str


class PlanterPlacement(StrictBaseModel):
    """Full 650x650 mm rooftop/terrace planter seated strictly inside a valid roof surface."""

    id: str
    position_mm: Point2D
    base_z_mm: int = Field(strict=True, ge=0)
    width_mm: int = Field(default=650, strict=True, gt=0)
    depth_mm: int = Field(default=650, strict=True, gt=0)
    height_mm: int = Field(default=420, strict=True, gt=0)


class SupportReport(StrictBaseModel):
    """Visual contact audit (does NOT infer structural load capacity)."""

    roof_patch_count: int = Field(strict=True, ge=0)
    repositioned_elements: list[str] = Field(default_factory=list)
    omitted_elements: list[str] = Field(default_factory=list)
    ambiguous_zones: list[str] = Field(default_factory=list)
    structural_disclaimer: str = (
        "Visual contact check only — does NOT verify structural slab capacity, waterproofing, or anchorage."
    )


class BalconyTerraceSpec(StrictBaseModel):
    """Balcony balustrades and rooftop terrace design elements."""

    railing_style: BalconyRailingStyle
    railing_height_mm: int = Field(strict=True, ge=900, le=1250)
    railing_hex: str
    terrace_style: TerraceFeatureStyle
    has_pergola: bool
    pergola_center_mm: Point2D | None = None
    pergola_width_mm: int = Field(strict=True, ge=0)
    pergola_depth_mm: int = Field(strict=True, ge=0)
    pergola_base_z_mm: int = Field(strict=True, ge=0)
    pergola_height_mm: int = Field(strict=True, ge=0)
    planter_positions_mm: list[Point2D]
    placed_planters: list[PlanterPlacement] = Field(default_factory=list)
    planter_z_mm: int = Field(strict=True, ge=0)
    waterproofing_note: str


class ExteriorLightFixture(StrictBaseModel):
    """Exterior architectural & landscape light fixture placed in integer millimetres."""

    id: str
    kind: ExteriorLightKind
    position_mm: Point2D
    mount_z_mm: int = Field(strict=True, ge=0)
    kelvin: int = Field(strict=True, ge=2000, le=6500)
    lumens: int = Field(strict=True, gt=0)
    note: str


class ExteriorDesignRequest(StrictBaseModel):
    """Request to compute a complete, geometry-locked exterior design plan."""

    model: dict  # validated into BuildingModel in handler/engine to avoid duplicate deep schema bloat
    facade_style: FacadeStyleKey = "indian_contemporary"
    material_key: ExteriorMaterialKey | None = None
    boundary_wall_height_mm: int = Field(default=1800, strict=True, ge=1200, le=2400)
    gate_type: GateType | None = None
    landscape_preset: LandscapePreset | None = None
    balcony_railing: BalconyRailingStyle | None = None
    terrace_feature: TerraceFeatureStyle | None = None
    parking_surface: ParkingSurface = "cobble_paver"
    carport_canopy: bool = False
    lighting_mode: Literal["day", "golden", "night"] = "golden"


class ExteriorDesignPlan(StrictBaseModel):
    """Complete deterministic exterior design package anchored to the canonical BuildingModel."""

    project_id: Identifier
    model_version: int
    facade_style: FacadeStylePreset
    active_material: FacadeMaterialPreset
    material_alternatives: list[FacadeMaterialPreset]
    facade_elements: list[FacadeElement]
    boundary_wall: BoundaryWallSpec
    parking_and_driveway: ParkingDrivewaySpec
    landscaping: LandscapingSpec
    balcony_and_terrace: BalconyTerraceSpec
    exterior_lights: list[ExteriorLightFixture]
    support_report: SupportReport = Field(default_factory=lambda: SupportReport(roof_patch_count=0))
    render_prompt: str
    disclaimers: list[str]
