"""Canonical ArchMind AI Building Model (single source of truth, units in mm)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator

from archmind.models.common import (
    AreaMm2,
    CoordMm,
    DoorType,
    FurnitureCategory,
    Identifier,
    LengthMm,
    NonEmptyStr,
    PlotSide,
    Point2D,
    PosLengthMm,
    ReviewStatus,
    RoomType,
    SourceRef,
    StairType,
    StrictBaseModel,
    SwingDirection,
    VastuPreference,
    WallKind,
    WindowType,
)


class Project(StrictBaseModel):
    """Top-level project metadata and architect review lifecycle state."""

    id: Identifier
    name: NonEmptyStr
    description: str | None = Field(default=None, max_length=1000)
    jurisdiction: str | None = Field(
        default=None,
        max_length=200,
        description="City/municipality bylaw jurisdiction; null if not yet selected.",
    )
    client_name: str | None = Field(default=None, max_length=200)
    review_status: ReviewStatus = ReviewStatus.DRAFT
    created_at: datetime
    updated_at: datetime


class Setbacks(StrictBaseModel):
    """Plot boundary setbacks in mm, tied to an explicit source/verification record."""

    north_mm: LengthMm = Field(description="Setback inward from the north edge (y = plot.depth_mm).")
    south_mm: LengthMm = Field(description="Setback inward from the south edge (y = 0).")
    east_mm: LengthMm = Field(description="Setback inward from the east edge (x = plot.width_mm).")
    west_mm: LengthMm = Field(description="Setback inward from the west edge (x = 0).")
    source_ref: SourceRef


class Plot(StrictBaseModel):
    """Rectangular site plot definition with road frontage and true north bearing."""

    width_mm: PosLengthMm = Field(description="Plot extent along the +X axis (west to east) in mm.")
    depth_mm: PosLengthMm = Field(description="Plot extent along the +Y axis (south to north) in mm.")
    road_side: PlotSide = Field(description="Primary road-facing plot edge.")
    secondary_road_sides: list[PlotSide] = Field(
        default_factory=list,
        description="Additional road-facing edges (e.g., corner plots).",
    )
    road_width_mm: PosLengthMm | None = Field(
        default=None,
        description="Width of the primary abutting road in mm.",
    )
    north_direction_deg: float = Field(
        ge=0.0,
        lt=360.0,
        description="True North bearing in degrees clockwise from plot +Y axis (0 means +Y is North).",
    )

    @field_validator("north_direction_deg", mode="before")
    @classmethod
    def _normalize_north_angle(cls, val: object) -> object:
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            import math
            fval = float(val)
            if math.isfinite(fval):
                return fval % 360.0
        return val
    setbacks_mm: Setbacks
    buildable_polygon: list[Point2D] | None = Field(
        default=None,
        min_length=3,
        description="Optional explicit buildable envelope polygon in mm; defaults to plot minus setbacks.",
    )


class RoomRequirement(StrictBaseModel):
    """Structured per-room requirement extracted from the family's brief."""

    room_type: RoomType
    count: int = Field(strict=True, ge=1, default=1)
    preferred_floor: int | None = Field(strict=True, ge=0, le=1, default=None)
    min_area_mm2: AreaMm2 | None = None
    min_width_mm: PosLengthMm | None = None
    adjacent_to: list[RoomType] = Field(default_factory=list)
    needs_exterior_wall: bool = False


class Requirements(StrictBaseModel):
    """Structured family needs (never raw geometry)."""

    family_size: int = Field(strict=True, ge=1)
    family_profile: str | None = Field(
        default=None,
        max_length=300,
        description="Optional household composition note (e.g., '2 adults, 2 kids, 1 senior').",
    )
    max_floors: int = Field(strict=True, ge=1, le=2, description="v1 scope supports 1 or 2 floors.")
    bedrooms: int = Field(strict=True, ge=0)
    bathrooms: int = Field(strict=True, ge=1)
    parking_spaces: int = Field(strict=True, ge=0, default=0)
    parking_notes: str | None = Field(default=None, max_length=300)
    accessible_ground_floor: bool = False
    accessibility_notes: list[str] = Field(default_factory=list)
    lifestyle_notes: list[str] = Field(default_factory=list)
    architectural_style: str | None = Field(default=None, max_length=200)
    preferred_materials: list[str] = Field(default_factory=list)
    vastu_preference: VastuPreference | None = None
    orientation_notes: list[str] = Field(default_factory=list)
    room_program: list[RoomRequirement] = Field(default_factory=list)
    budget_limit: int | None = Field(
        default=None,
        strict=True,
        gt=0,
        description="Optional budget ceiling in whole major currency units (e.g., 5000000 for INR 50 lakh).",
    )
    budget_currency: str | None = Field(
        default=None,
        min_length=3,
        max_length=3,
        pattern=r"^[A-Z]{3}$",
        description="ISO 4217 3-letter currency code (e.g., INR, USD).",
    )
    budget_note: str | None = Field(default=None, max_length=300)
    budget_source_ref: SourceRef | None = None
    notes: str | None = Field(default=None, max_length=1000)


class Room(StrictBaseModel):
    """Single enclosed or semi-open space defined by a simple 2D polygon in mm."""

    id: Identifier
    name: NonEmptyStr
    room_type: RoomType
    polygon: list[Point2D] = Field(
        min_length=3,
        description="Ordered simple polygon vertices in mm (implicitly closed; do not repeat first point).",
    )
    ceiling_height_mm: PosLengthMm | None = Field(
        default=None,
        description="Optional room-specific clear height override; defaults to floor.ceiling_height_mm.",
    )
    is_exterior: bool = Field(
        default=False,
        description="True for open or semi-open spaces such as balconies, courtyards, or open carports.",
    )
    notes: str | None = Field(default=None, max_length=500)


class Wall(StrictBaseModel):
    """Straight wall segment defined by its centerline, thickness, and height in mm."""

    id: Identifier
    kind: WallKind
    start: Point2D
    end: Point2D
    thickness_mm: PosLengthMm
    height_mm: PosLengthMm
    is_load_bearing: bool = False
    room_ids: list[Identifier] = Field(
        default_factory=list,
        description="Rooms bounded by this wall (may be empty for standalone parapet/boundary walls).",
    )


class Door(StrictBaseModel):
    """Door opening hosted on a wall, linking two rooms or a room and the exterior."""

    id: Identifier
    wall_id: Identifier
    door_type: DoorType
    offset_mm: LengthMm = Field(
        description="Distance from wall.start along the wall axis to the start of the opening in mm."
    )
    width_mm: PosLengthMm
    height_mm: PosLengthMm
    swing: SwingDirection = SwingDirection.INWARD_LEFT
    from_room_id: Identifier | None = Field(
        default=None,
        description="Room ID on one side of the door; null denotes the exterior.",
    )
    to_room_id: Identifier | None = Field(
        default=None,
        description="Room ID on the opposite side of the door; null denotes the exterior.",
    )


class Window(StrictBaseModel):
    """Window or ventilator opening hosted on a wall for a given room."""

    id: Identifier
    wall_id: Identifier
    window_type: WindowType
    offset_mm: LengthMm = Field(
        description="Distance from wall.start along the wall axis to the start of the opening in mm."
    )
    width_mm: PosLengthMm
    height_mm: PosLengthMm
    sill_height_mm: LengthMm = Field(
        description="Height from floor finish level to the bottom of the window opening in mm."
    )
    room_id: Identifier


class Stair(StrictBaseModel):
    """Vertical circulation element connecting two floors."""

    id: Identifier
    name: NonEmptyStr
    stair_type: StairType
    footprint: list[Point2D] = Field(
        min_length=3,
        description="2D stair footprint polygon in mm (implicitly closed).",
    )
    from_floor_index: int = Field(strict=True, ge=0, le=1)
    to_floor_index: int = Field(strict=True, ge=1, le=1)
    from_room_id: Identifier
    to_room_id: Identifier
    width_mm: PosLengthMm
    riser_count: int = Field(strict=True, ge=1)
    riser_height_mm: PosLengthMm
    tread_depth_mm: PosLengthMm
    landing_depth_mm: LengthMm = 0


class Furniture(StrictBaseModel):
    """Furniture piece or fixed fixture placed inside a room (dimensions in mm)."""

    id: Identifier
    room_id: Identifier
    category: FurnitureCategory
    label: NonEmptyStr
    position: Point2D = Field(description="Center point of the furniture footprint in mm.")
    width_mm: PosLengthMm = Field(description="Local X extent before rotation in mm.")
    depth_mm: PosLengthMm = Field(description="Local Y extent before rotation in mm.")
    height_mm: PosLengthMm = Field(description="Vertical height above floor finish level in mm.")
    rotation_deg: float = Field(
        default=0.0,
        ge=0.0,
        lt=360.0,
        description="Counter-clockwise rotation around position in degrees.",
    )


class Floor(StrictBaseModel):
    """Single building storey containing its rooms, walls, openings, and furniture."""

    id: Identifier
    index: int = Field(strict=True, ge=0, le=1, description="0 = ground floor, 1 = first floor.")
    name: NonEmptyStr
    elevation_mm: CoordMm = Field(
        description="Floor finish level relative to plot datum (0 mm)."
    )
    floor_to_floor_height_mm: PosLengthMm
    slab_thickness_mm: PosLengthMm
    ceiling_height_mm: PosLengthMm
    rooms: list[Room] = Field(default_factory=list)
    walls: list[Wall] = Field(default_factory=list)
    doors: list[Door] = Field(default_factory=list)
    windows: list[Window] = Field(default_factory=list)
    furniture: list[Furniture] = Field(default_factory=list)


class ModelVersion(StrictBaseModel):
    """Immutable revision metadata tracking how the building model evolved."""

    version: int = Field(strict=True, ge=1)
    parent_version: int | None = Field(default=None, strict=True, ge=1)
    created_at: datetime
    author: NonEmptyStr
    summary: NonEmptyStr
    change_commands: list[str] = Field(
        default_factory=list,
        description="Structured edit command summaries or IDs applied to reach this version.",
    )


class BuildingModel(StrictBaseModel):
    """Root canonical building model (only source of truth for 2D, 3D, cost, and reports)."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    unit: Literal["mm"] = "mm"
    project: Project
    plot: Plot
    requirements: Requirements
    floors: list[Floor] = Field(min_length=1, max_length=2)
    stairs: list[Stair] = Field(default_factory=list)
    versions: list[ModelVersion] = Field(min_length=1)
