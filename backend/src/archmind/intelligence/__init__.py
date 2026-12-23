"""Aggregator producing the 11-dimension ArchitecturalEvaluationReport."""

from __future__ import annotations

from pathlib import Path

from archmind.intelligence.evaluators import (
    evaluate_accessibility,
    evaluate_bedroom_privacy,
    evaluate_budget,
    evaluate_cross_ventilation,
    evaluate_door_conflicts,
    evaluate_furniture_clearance,
    evaluate_regulations_dim,
    evaluate_space_utilisation,
    evaluate_staircase,
    evaluate_sunlight,
    evaluate_vastu,
)
from archmind.intelligence.schemas import ArchitecturalEvaluationReport, DimensionReport
from archmind.models.building import BuildingModel
from archmind.rules.schemas import BylawRuleSet
from archmind.site.schemas import WindRecord


def _grade(score: int | None) -> str:
    if score is None:
        return "UNVERIFIED"
    if score >= 88:
        return "A"
    if score >= 75:
        return "B"
    if score >= 60:
        return "C"
    if score >= 45:
        return "D"
    return "F"


def evaluate_architecture(
    model: BuildingModel,
    ruleset: BylawRuleSet,
    rates_csv_path: Path,
    wind: WindRecord,
    latitude_deg: float = 30.901,
    longitude_deg: float = 75.8573,
    timezone_offset_hours: float = 5.5,
    budget_limit_override: float | None = None,
) -> ArchitecturalEvaluationReport:
    """Run all 11 real-world livability, regulatory, ergonomic, and cost checks."""
    dimensions: list[DimensionReport] = [
        evaluate_sunlight(model, latitude_deg, longitude_deg, timezone_offset_hours, wind),
        evaluate_cross_ventilation(model),
        evaluate_bedroom_privacy(model),
        evaluate_furniture_clearance(model),
        evaluate_door_conflicts(model),
        evaluate_staircase(model),
        evaluate_accessibility(model),
        evaluate_vastu(model),
        evaluate_regulations_dim(model, ruleset),
        evaluate_space_utilisation(model),
        evaluate_budget(model, rates_csv_path, budget_limit_override=budget_limit_override),
    ]

    weighted_sum = 0.0
    weight_total = 0.0
    scored_count = 0
    unverified_count = 0
    critical_issues: list[str] = []
    strengths: list[str] = []
    recommendations: list[str] = []

    for dim in dimensions:
        if dim.score is not None and dim.status not in ("unverified", "not_applicable"):
            weighted_sum += dim.score * dim.weight
            weight_total += dim.weight
            scored_count += 1
            if dim.score >= 82:
                strengths.append(f"{dim.label}: {dim.score}/100")
        elif dim.status == "unverified":
            unverified_count += 1

        for f in dim.findings:
            if f.severity == "critical":
                critical_issues.append(f"[{dim.label}] {f.title}: {f.message}")
            if f.recommendation and f.recommendation not in recommendations:
                recommendations.append(f.recommendation)

    overall = int(round(weighted_sum / weight_total)) if weight_total > 0 else None
    # Hard architectural safety/privacy cap: critical bedroom-privacy violation caps overall <= 59!
    privacy_dim = next((d for d in dimensions if d.key == "bedroom_privacy"), None)
    if privacy_dim and any(f.code == "ACCESS_VIA_BATHROOM" for f in privacy_dim.findings) and overall is not None:
        overall = min(overall, 49)

    return ArchitecturalEvaluationReport(
        project_id=model.project.id,
        project_name=model.project.name,
        overall_score=overall,
        overall_grade=_grade(overall),
        scored_dimensions=scored_count,
        unverified_dimensions=unverified_count,
        dimensions=dimensions,
        critical_issues=critical_issues,
        strengths=strengths,
        recommendations=recommendations[:10],
        assumptions=[
            "Scores are computed strictly from canonical integer-millimetre BuildingModel geometry.",
            "Overall weighted score averages only verified/applicable dimensions; UNVERIFIED bylaws, costs, and missing furniture never inflate the score.",
            "Any bedroom or habitable room accessible only through a bathroom caps the overall score below 50.",
            f"Solar evaluation used coordinates ({latitude_deg:.4f}°, {longitude_deg:.4f}°, UTC{timezone_offset_hours:+.1f}).",
        ],
    )
