"""Schemas matching the required ArchMind AI end-to-end architecture pipeline.

Flow:
  User requirements -> LLM requirement extraction \\
  Map and site information -------------------------+-> Structured architectural brief
  Local building rules ----------------------------/
                                                          |
                                                          v
                                                OR-Tools layout solver <---+
                                                          |                | No
                                                          v                |
                                                Architectural validation   |
                                                          |                |
                                                     Valid design? --------+
                                                          | Yes
                                                          v
                                              Design scoring and ranking
                                                          |
                                                          v
                                                    BuildingModel
                   +--------------+--------------+--------+--------+----------------+
                   v              v              v                 v                v
            2D floor plan     3D model     Cost estimation  AI visualisation  PDF & CAD export
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from archmind.cost.schemas import CostEstimate
from archmind.models.building import BuildingModel, Plot, Project, Requirements
from archmind.models.common import PlotSide, RoomType, StrictBaseModel, VastuPreference
from archmind.solver.schemas import ConflictDetail, ScoreBreakdown


class SiteInfoInput(StrictBaseModel):
    """Map, location, survey, wind, and neighbor shadow context (NOT a legal boundary)."""

    location_label: str | None = None
    latitude_deg: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude_deg: float | None = Field(default=None, ge=-180.0, le=180.0)
    timezone_offset_hours: float = Field(default=5.5, ge=-12.0, le=14.0)
    elevation_m: float | None = None
    prevailing_wind_sector: str | None = None
    neighbor_shadow_sides: list[PlotSide] = Field(default_factory=list)
    survey_reference: str | None = None
    survey_date: str | None = None
    map_is_legal_boundary: Literal[False] = False


class LocalRulesSummary(StrictBaseModel):
    """Summary of loaded local YAML building rules feeding the structured brief."""

    bylaws_file: str
    ruleset_name: str
    total_rules: int
    verified_rules: int
    unverified_rules: int
    effective_setbacks_mm: dict[str, int]


class StructuredArchitecturalBrief(StrictBaseModel):
    """Canonical unified brief fusing extracted requirements, site info & local rules."""

    project: Project
    plot: Plot
    requirements: Requirements
    extraction_mode: str
    extracted_from_prompt: str | None = None
    unresolved_intake_conflicts: list[str] = Field(default_factory=list)
    site_context: SiteInfoInput
    local_rules: LocalRulesSummary
    disclaimers: list[str] = Field(default_factory=list)


class PipelineTraceStage(StrictBaseModel):
    """Execution record for each node in the required architecture diagram."""

    node: Literal[
        "user_requirements",
        "llm_extraction",
        "site_context",
        "local_rules",
        "structured_brief",
        "ortools_solver",
        "architectural_validation",
        "scoring_and_ranking",
        "building_model",
        "downstream_outputs",
    ]
    status: Literal["ok", "retried", "warning", "failed"]
    detail: str
    duration_ms: int = 0


class RankedDesignCandidate(StrictBaseModel):
    """Validated BuildingModel ranked by combined solver + architectural intelligence scores."""

    rank: int
    building_model: BuildingModel
    solver_score: ScoreBreakdown
    intelligence_score: float | None = None
    intelligence_grade: str | None = None
    combined_score: float
    validation_valid: bool
    bylaw_passed: bool


class DownstreamOutputsSummary(StrictBaseModel):
    """All 5 downstream products derived strictly from the ranked canonical BuildingModel."""

    floor_plan_2d: dict[str, object]
    model_3d: dict[str, object]
    cost_estimation: CostEstimate | None = None
    ai_visualisation: dict[str, object]
    pdf_cad_export: dict[str, object]


class PipelineRunRequest(StrictBaseModel):
    """Unified request entering the ArchMind AI architecture pipeline."""

    project_name: str = "Concept House"
    user_prompt: str | None = Field(default=None, max_length=2000)
    plot_width_mm: int = Field(ge=3000, le=100000)
    plot_depth_mm: int = Field(ge=3000, le=100000)
    road_side: PlotSide = PlotSide.SOUTH
    north_direction_deg: float = 0.0
    max_floors: int = Field(default=2, ge=1, le=2)
    bedrooms: int = Field(default=3, ge=1, le=6)
    bathrooms: int = Field(default=2, ge=1, le=6)
    family_size: int = Field(default=4, ge=1, le=20)
    parking_spaces: int = Field(default=1, ge=0, le=4)
    accessible_ground_floor: bool = False
    vastu_preference: VastuPreference = VastuPreference.MODERATE
    style: str | None = None
    extra_room_types: list[RoomType] = Field(default_factory=list)
    site_context: SiteInfoInput = Field(default_factory=SiteInfoInput)
    num_layouts: int = Field(default=3, ge=1, le=3)
    max_total_seconds: float = Field(default=25.0, ge=2.0, le=60.0)
    max_validation_retries: int = Field(default=3, ge=1, le=6)
    budget_limit_inr: float | None = Field(default=None, gt=0.0)


class PipelineRunResponse(StrictBaseModel):
    """Complete traceable result of the ArchMind AI architecture pipeline."""

    status: Literal["solved", "partial", "infeasible"]
    brief: StructuredArchitecturalBrief
    rejected_attempts: int = 0
    rejection_log: list[str] = Field(default_factory=list)
    conflicts: list[ConflictDetail] = Field(default_factory=list)
    ranked_designs: list[RankedDesignCandidate] = Field(default_factory=list)
    building_model: BuildingModel | None = None
    outputs: DownstreamOutputsSummary | None = None
    stages: list[PipelineTraceStage] = Field(default_factory=list)
    total_elapsed_ms: int
