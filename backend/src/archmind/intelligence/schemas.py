"""Schemas for the ArchMind Architectural Intelligence Engine (11 livability dimensions)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from archmind.models.common import StrictBaseModel

DimensionStatus = Literal["good", "warning", "fail", "unverified", "not_applicable"]
FindingSeverity = Literal["critical", "warning", "info"]


class IntelligenceFinding(StrictBaseModel):
    severity: FindingSeverity
    code: str
    title: str
    message: str
    element_ids: list[str] = Field(default_factory=list)
    recommendation: str | None = None


class DimensionReport(StrictBaseModel):
    key: str
    label: str
    score: int | None = Field(default=None, ge=0, le=100)
    weight: float = Field(ge=0.0)
    status: DimensionStatus
    summary: str
    metrics: dict[str, Any] = Field(default_factory=dict)
    findings: list[IntelligenceFinding] = Field(default_factory=list)
    source_note: str


class ArchitecturalEvaluationReport(StrictBaseModel):
    project_id: str
    project_name: str
    overall_score: int | None = Field(default=None, ge=0, le=100)
    overall_grade: str
    scored_dimensions: int
    unverified_dimensions: int
    dimensions: list[DimensionReport]
    critical_issues: list[str] = Field(default_factory=list)
    strengths: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    disclaimer: str = (
        "Concept-stage architectural evaluation derived from BuildingModel geometry (mm). "
        "Does not replace review/stamping by a licensed architect or structural engineer."
    )
