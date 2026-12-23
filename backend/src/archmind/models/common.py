"""Shared primitives, enums, and unit conventions for the ArchMind building model.

All lengths, thicknesses, heights, offsets, and 2D coordinates are stored as
integer millimetres (mm) in a plot-local coordinate frame:
- Origin (0, 0) is the south-west corner of the plot rectangle.
- +X runs west -> east across plot.width_mm.
- +Y runs south -> north across plot.depth_mm.
"""

from __future__ import annotations

from datetime import date
from enum import Enum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class StrictBaseModel(BaseModel):
    """Base model forbidding unexpected fields (e.g., stray LLM geometry keys)."""

    model_config = ConfigDict(
        extra="forbid",
        validate_assignment=True,
        str_strip_whitespace=True,
    )


CoordMm = Annotated[int, Field(strict=True, description="Coordinate in integer millimetres (mm).")]
LengthMm = Annotated[
    int,
    Field(strict=True, ge=0, description="Non-negative dimension in integer millimetres (mm)."),
]
PosLengthMm = Annotated[
    int,
    Field(strict=True, gt=0, description="Strictly positive dimension in integer millimetres (mm)."),
]
AreaMm2 = Annotated[
    int,
    Field(strict=True, gt=0, description="Strictly positive area in square millimetres (mm^2)."),
]
NonEmptyStr = Annotated[str, Field(min_length=1, max_length=200)]
Identifier = Annotated[
    str,
    Field(
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$",
        description="Stable alphanumeric identifier (letters, digits, underscore, hyphen).",
    ),
]


class Point2D(StrictBaseModel):
    """2D point in integer millimetres inside the plot-local coordinate system."""

    x: CoordMm
    y: CoordMm


class VerificationStatus(str, Enum):
    """Provenance status required on all bylaw and pricing references."""

    VERIFIED = "VERIFIED"
    UNVERIFIED = "UNVERIFIED"


class SourceRef(StrictBaseModel):
    """Source citation and date for any rule, setback, or cost assumption."""

    status: VerificationStatus
    source: NonEmptyStr = Field(
        description="Document/file citation, or explicit placeholder description when UNVERIFIED."
    )
    effective_date: date | None = Field(
        default=None,
        description="Effective or retrieval date (ISO YYYY-MM-DD) for the referenced data.",
    )
    notes: str | None = Field(default=None, max_length=500)


class PlotSide(str, Enum):
    """Side of the rectangular plot in the plot-local frame."""

    NORTH = "north"
    SOUTH = "south"
    EAST = "east"
    WEST = "west"


class ReviewStatus(str, Enum):
    """Lifecycle review state for architect/engineer oversight."""

    DRAFT = "draft"
    IN_REVIEW = "in_review"
    CHANGES_REQUESTED = "changes_requested"
    APPROVED = "approved"
    SUPERSEDED = "superseded"


class VastuPreference(str, Enum):
    """Level of Vastu alignment requested by the family."""

    STRICT = "strict"
    MODERATE = "moderate"
    NONE = "none"
    UNDECIDED = "undecided"


class RoomType(str, Enum):
    """Standard residential room categories."""

    LIVING = "living"
    DINING = "dining"
    KITCHEN = "kitchen"
    BEDROOM = "bedroom"
    MASTER_BEDROOM = "master_bedroom"
    BATHROOM = "bathroom"
    TOILET = "toilet"
    FOYER = "foyer"
    CORRIDOR = "corridor"
    HALLWAY = "hallway"
    STAIRCASE = "staircase"
    UTILITY = "utility"
    BALCONY = "balcony"
    PARKING = "parking"
    STUDY = "study"
    STORAGE = "storage"
    PUJA = "puja"
    COURTYARD = "courtyard"
    OTHER = "other"


class WallKind(str, Enum):
    """Wall classification."""

    EXTERIOR = "exterior"
    INTERIOR = "interior"
    PARAPET = "parapet"
    BOUNDARY = "boundary"


class DoorType(str, Enum):
    """Door classification."""

    MAIN_ENTRY = "main_entry"
    INTERIOR = "interior"
    SLIDING = "sliding"
    DOUBLE = "double"
    BATHROOM = "bathroom"
    BALCONY = "balcony"


class SwingDirection(str, Enum):
    """Door opening direction."""

    INWARD_LEFT = "inward_left"
    INWARD_RIGHT = "inward_right"
    OUTWARD_LEFT = "outward_left"
    OUTWARD_RIGHT = "outward_right"
    SLIDING = "sliding"
    NONE = "none"


class WindowType(str, Enum):
    """Window classification."""

    CASEMENT = "casement"
    SLIDING = "sliding"
    FIXED = "fixed"
    VENTILATOR = "ventilator"
    BAY = "bay"


class StairType(str, Enum):
    """Staircase geometry classification."""

    STRAIGHT = "straight"
    L_SHAPED = "l_shaped"
    U_SHAPED = "u_shaped"
    DOG_LEG = "dog_leg"
    SPIRAL = "spiral"


class FurnitureCategory(str, Enum):
    """Furniture and fixed fixture classification."""

    BED = "bed"
    SOFA = "sofa"
    TABLE = "table"
    CHAIR = "chair"
    WARDROBE = "wardrobe"
    DESK = "desk"
    KITCHEN_COUNTER = "kitchen_counter"
    SINK = "sink"
    TOILET = "toilet"
    SHOWER = "shower"
    BATHTUB = "bathtub"
    APPLIANCE = "appliance"
    STORAGE = "storage"
    VEHICLE = "vehicle"
    OTHER = "other"
