"""Schemas for the OR-Tools CP-SAT floor layout solver."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from archmind.models.building import BuildingModel
from archmind.models.common import NonEmptyStr, PosLengthMm, RoomType, StrictBaseModel
from archmind.rules.schemas import RuleEvaluationReport


class SolverConfig(StrictBaseModel):
    """Configuration controlling CP-SAT layout generation and soft scoring."""

    num_layouts: int = Field(default=3, strict=True, ge=1, le=5)
    grid_mm: PosLengthMm = Field(
        default=200,
        description="Grid quantization step in mm (coordinates remain exact multiples of grid_mm).",
    )
    time_limit_per_layout_s: float = Field(default=12.0, gt=0.0, le=55.0)
    max_total_seconds: float = Field(default=50.0, gt=0.0, le=60.0)
    exterior_wall_thickness_mm: PosLengthMm = 200
    interior_wall_thickness_mm: PosLengthMm = 100
    floor_to_floor_height_mm: PosLengthMm = 3200
    slab_thickness_mm: PosLengthMm = 200
    ground_elevation_mm: int = Field(default=450, strict=True, ge=0)
    min_door_wall_mm: PosLengthMm = 1000
    enable_vastu: bool = False
    random_seed: int = Field(default=42, strict=True)


class RoomSpec(StrictBaseModel):
    """Concrete room instance prepared for one floor inside the CP-SAT solver."""

    id: str
    name: str
    room_type: RoomType
    floor_index: int
    min_width_mm: int
    max_width_mm: int
    min_area_mm2: int
    target_area_mm2: int
    is_exterior: bool = False
    needs_exterior_wall: bool = False
    is_entry: bool = False
    is_stair: bool = False
    is_circulation: bool = False
    ventilation_ratio_pct: float = 0.0
    adjacent_preferences: list[RoomType] = Field(default_factory=list)


class ScoreBreakdown(StrictBaseModel):
    """Soft-objective score breakdown for a generated layout."""

    adjacency: int
    adjacency_max: int
    daylight: int
    daylight_max: int
    circulation: int
    circulation_pct: float
    vastu: int | None = None
    vastu_max: int | None = None
    total: int
    details: list[str] = Field(default_factory=list)


class ConflictDetail(StrictBaseModel):
    """Specific constraint conflict explaining infeasibility or reduced diversity."""

    constraint: NonEmptyStr
    message: NonEmptyStr


class GeneratedLayout(StrictBaseModel):
    """Single validated BuildingModel layout plus its soft scores and bylaw report."""

    index: int
    building_model: BuildingModel
    score: ScoreBreakdown
    rule_report: RuleEvaluationReport | None = None
    validation_valid: bool
    solve_time_ms: int


class SolveResponse(StrictBaseModel):
    """Top-level response returned by the OR-Tools layout solver."""

    status: Literal["solved", "partial", "infeasible"]
    layouts: list[GeneratedLayout] = Field(default_factory=list)
    conflicts: list[ConflictDetail] = Field(default_factory=list)
    explanation: str
    elapsed_ms: int
