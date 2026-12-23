"""Schemas for structured requirements intake chat (never emits geometry)."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import Field

from archmind.models.building import Requirements, RoomRequirement
from archmind.models.common import (
    PlotSide,
    PosLengthMm,
    RoomType,
    SourceRef,
    StrictBaseModel,
    VastuPreference,
    VerificationStatus,
)


class IntakeField(str, Enum):
    """All 12 intake fields collected during the requirements chat."""

    BUDGET = "budget"
    PLOT_SIZE = "plot_size"
    ROAD_SIDE = "road_side"
    FLOORS = "floors"
    FAMILY_MEMBERS = "family_members"
    LIFESTYLE = "lifestyle"
    ROOMS = "rooms"
    STYLE = "style"
    MATERIALS = "materials"
    PARKING = "parking"
    ACCESSIBILITY = "accessibility"
    VASTU = "vastu"


FIELD_ORDER: list[IntakeField] = [
    IntakeField.PLOT_SIZE,
    IntakeField.ROAD_SIDE,
    IntakeField.BUDGET,
    IntakeField.FLOORS,
    IntakeField.FAMILY_MEMBERS,
    IntakeField.ROOMS,
    IntakeField.LIFESTYLE,
    IntakeField.PARKING,
    IntakeField.ACCESSIBILITY,
    IntakeField.STYLE,
    IntakeField.MATERIALS,
    IntakeField.VASTU,
]


class FieldStatus(str, Enum):
    """Completion and certainty status for each intake field."""

    MISSING = "missing"
    AMBIGUOUS = "ambiguous"
    CONFLICT = "conflict"
    CONFIRMED = "confirmed"


class IntakeConflict(StrictBaseModel):
    """Recorded contradiction or out-of-scope value requiring user clarification."""

    field: IntakeField
    description: str = Field(min_length=1, max_length=500)
    previous_value: str | None = None
    new_value: str | None = None
    resolved: bool = False


class IntakeDraft(StrictBaseModel):
    """Structured draft collecting all 12 fields prior to building-model generation.

    Plot dimensions are always stored in integer millimetres (mm).
    No setbacks, bylaw values, or material prices are invented here.
    """

    # Budget
    budget_limit: int | None = Field(default=None, strict=True, gt=0)
    budget_currency: str | None = Field(
        default=None,
        min_length=3,
        max_length=3,
        pattern=r"^[A-Z]{3}$",
    )
    budget_note: str | None = Field(default=None, max_length=300)
    budget_source_ref: SourceRef | None = None

    # Plot basics (mm)
    plot_width_mm: PosLengthMm | None = None
    plot_depth_mm: PosLengthMm | None = None
    plot_size_note: str | None = Field(default=None, max_length=300)
    road_side: PlotSide | None = None
    secondary_road_sides: list[PlotSide] = Field(default_factory=list)
    north_direction_deg: float | None = Field(default=None, ge=0.0, lt=360.0)

    # Floors & household
    max_floors: int | None = Field(default=None, strict=True, ge=1, le=2)
    family_size: int | None = Field(default=None, strict=True, ge=1)
    family_profile: str | None = Field(default=None, max_length=300)

    # Lifestyle & rooms
    lifestyle_notes: list[str] = Field(default_factory=list)
    bedrooms: int | None = Field(default=None, strict=True, ge=0)
    bathrooms: int | None = Field(default=None, strict=True, ge=1)
    room_program: list[RoomRequirement] = Field(default_factory=list)
    rooms_note: str | None = Field(default=None, max_length=300)

    # Style & materials
    architectural_style: str | None = Field(default=None, max_length=200)
    preferred_materials: list[str] = Field(default_factory=list)

    # Parking, accessibility, Vastu
    parking_spaces: int | None = Field(default=None, strict=True, ge=0)
    parking_notes: str | None = Field(default=None, max_length=300)
    accessible_ground_floor: bool | None = None
    accessibility_notes: list[str] = Field(default_factory=list)
    vastu_preference: VastuPreference | None = None
    orientation_notes: list[str] = Field(default_factory=list)

    notes: str | None = Field(default=None, max_length=1000)

    def to_canonical_requirements(self) -> Requirements | None:
        """Convert to canonical Requirements once core required fields are known."""
        if (
            self.family_size is None
            or self.max_floors is None
            or self.bedrooms is None
            or self.bathrooms is None
        ):
            return None

        source_ref = self.budget_source_ref
        if source_ref is None and self.budget_limit is not None:
            source_ref = SourceRef(
                status=VerificationStatus.UNVERIFIED,
                source="User chat input (preliminary budget ceiling, not cost-verified)",
            )

        return Requirements(
            family_size=self.family_size,
            family_profile=self.family_profile,
            max_floors=self.max_floors,
            bedrooms=self.bedrooms,
            bathrooms=self.bathrooms,
            parking_spaces=self.parking_spaces if self.parking_spaces is not None else 0,
            parking_notes=self.parking_notes,
            accessible_ground_floor=(
                self.accessible_ground_floor if self.accessible_ground_floor is not None else False
            ),
            accessibility_notes=list(self.accessibility_notes),
            lifestyle_notes=list(self.lifestyle_notes),
            architectural_style=self.architectural_style,
            preferred_materials=list(self.preferred_materials),
            vastu_preference=self.vastu_preference,
            orientation_notes=list(self.orientation_notes),
            room_program=list(self.room_program),
            budget_limit=self.budget_limit,
            budget_currency=self.budget_currency,
            budget_source_ref=source_ref,
            budget_note=self.budget_note,
            notes=self.notes,
        )


class ExtractionPatch(StrictBaseModel):
    """Structured output returned by an extractor (LLM or deterministic rule-based).

    Strictly forbids arbitrary geometry fields via StrictBaseModel (extra='forbid').
    """

    # Extracted values (only populated when mentioned in the user message)
    budget_limit: int | None = Field(default=None, strict=True, gt=0)
    budget_currency: str | None = Field(default=None, min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    budget_note: str | None = None
    budget_undecided: bool = False

    plot_width_mm: PosLengthMm | None = None
    plot_depth_mm: PosLengthMm | None = None
    plot_size_note: str | None = None
    road_side: PlotSide | None = None
    secondary_road_sides: list[PlotSide] = Field(default_factory=list)
    north_direction_deg: float | None = Field(default=None, ge=0.0, lt=360.0)

    max_floors: int | None = Field(default=None, strict=True, ge=1, le=2)
    requested_floors_out_of_scope: int | None = Field(default=None, strict=True, ge=3)
    family_size: int | None = Field(default=None, strict=True, ge=1)
    family_profile: str | None = None

    lifestyle_notes: list[str] = Field(default_factory=list)
    bedrooms: int | None = Field(default=None, strict=True, ge=0)
    bathrooms: int | None = Field(default=None, strict=True, ge=1)
    extra_room_types: list[RoomType] = Field(default_factory=list)
    rooms_note: str | None = None

    architectural_style: str | None = None
    preferred_materials: list[str] = Field(default_factory=list)

    parking_spaces: int | None = Field(default=None, strict=True, ge=0)
    parking_notes: str | None = None
    accessible_ground_floor: bool | None = None
    accessibility_notes: list[str] = Field(default_factory=list)

    vastu_preference: VastuPreference | None = None
    orientation_notes: list[str] = Field(default_factory=list)

    # Fields the user explicitly corrected / replaced ("actually change X to Y")
    explicit_corrections: list[IntakeField] = Field(default_factory=list)
    # Fields mentioned vaguely or incompletely ("not sure", "1200 sq ft", "maybe a car")
    ambiguous_fields: dict[IntakeField, str] = Field(default_factory=dict)
    # Contradictions detected within the same message or cross-field rules
    detected_conflicts: list[IntakeConflict] = Field(default_factory=list)


class ChatMessage(StrictBaseModel):
    """Single message in an intake conversation transcript."""

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)
    timestamp: datetime


class ChatSessionState(StrictBaseModel):
    """Full server-side and API response state for an intake chat session."""

    session_id: str
    extractor_mode: Literal["rule_based", "llm"] = "rule_based"
    messages: list[ChatMessage] = Field(default_factory=list)
    draft: IntakeDraft = Field(default_factory=IntakeDraft)
    canonical_requirements: Requirements | None = None
    field_status: dict[IntakeField, FieldStatus] = Field(
        default_factory=lambda: {field: FieldStatus.MISSING for field in FIELD_ORDER}
    )
    ambiguity_notes: dict[IntakeField, str] = Field(default_factory=dict)
    conflicts: list[IntakeConflict] = Field(default_factory=list)
    next_field: IntakeField | None = None
    is_complete: bool = False
    updated_at: datetime


class ChatRequest(StrictBaseModel):
    """Incoming user chat message payload."""

    session_id: str | None = Field(default=None, max_length=128)
    message: str = Field(min_length=1, max_length=4000)


class SummaryUpdateRequest(StrictBaseModel):
    """Direct user edits from the live summary panel."""

    budget_limit: int | None = Field(default=None, strict=True, gt=0)
    budget_currency: str | None = Field(default=None, min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    budget_note: str | None = Field(default=None, max_length=300)
    plot_width_mm: PosLengthMm | None = None
    plot_depth_mm: PosLengthMm | None = None
    road_side: PlotSide | None = None
    secondary_road_sides: list[PlotSide] | None = None
    north_direction_deg: float | None = Field(default=None, ge=0.0, lt=360.0)
    max_floors: int | None = Field(default=None, strict=True, ge=1, le=2)
    family_size: int | None = Field(default=None, strict=True, ge=1)
    family_profile: str | None = Field(default=None, max_length=300)
    lifestyle_notes: list[str] | None = None
    bedrooms: int | None = Field(default=None, strict=True, ge=0)
    bathrooms: int | None = Field(default=None, strict=True, ge=1)
    extra_room_types: list[RoomType] | None = None
    architectural_style: str | None = Field(default=None, max_length=200)
    preferred_materials: list[str] | None = None
    parking_spaces: int | None = Field(default=None, strict=True, ge=0)
    parking_notes: str | None = Field(default=None, max_length=300)
    accessible_ground_floor: bool | None = None
    accessibility_notes: list[str] | None = None
    vastu_preference: VastuPreference | None = None
    orientation_notes: list[str] | None = None
    notes: str | None = Field(default=None, max_length=1000)
    resolve_conflict_fields: list[IntakeField] = Field(default_factory=list)


class ChatResponse(StrictBaseModel):
    """Response returned by POST /api/chat and summary endpoints."""

    session_id: str
    assistant_message: str
    state: ChatSessionState
