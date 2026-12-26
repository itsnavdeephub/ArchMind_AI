"""Tests verifying the exact required ArchMind AI architecture pipeline & validation retry loop."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from archmind.api.app import create_app
from archmind.models import Plot, Project, Requirements
from archmind.models.building import Setbacks
from archmind.models.common import PlotSide, SourceRef, VerificationStatus
from archmind.pipeline import PipelineRunRequest, SiteInfoInput, run_architecture_pipeline
from archmind.rules import load_bylaws_yaml
from archmind.solver import SolverConfig, generate_layouts
from archmind.validation.validator import ValidationIssue, ValidationResult

REPO_ROOT = Path(__file__).resolve().parents[2]
BYLAWS_YAML = REPO_ROOT / "data" / "bylaws" / "template_unverified.yaml"
RATES_CSV = REPO_ROOT / "data" / "costs" / "rates_template_unverified.csv"
WIND_FILE = REPO_ROOT / "data" / "weather" / "wind_template_unverified.json"


def test_validation_failure_loops_back_to_ortools_solver() -> None:
    """When architectural validation fails on candidate 1, solver must reject it and retry."""
    from datetime import datetime, timezone

    from archmind.validation import validate_building_model as real_validate

    now = datetime.now(timezone.utc)
    proj = Project(id="retry_test", name="Retry Test", created_at=now, updated_at=now)
    plot = Plot(
        width_mm=12000,
        depth_mm=15000,
        road_side=PlotSide.SOUTH,
        north_direction_deg=0.0,
        setbacks_mm=Setbacks(
            north_mm=1200,
            south_mm=2000,
            east_mm=1200,
            west_mm=1200,
            source_ref=SourceRef(status=VerificationStatus.UNVERIFIED, source="test"),
        ),
    )
    reqs = Requirements(family_size=4, max_floors=1, bedrooms=2, bathrooms=2, parking_spaces=1)
    ruleset = load_bylaws_yaml(BYLAWS_YAML)

    calls = {"n": 0}

    def flaky_validator(model):
        calls["n"] += 1
        if calls["n"] == 1:
            return ValidationResult(
                is_valid=False,
                issues=[
                    ValidationIssue(
                        code="ROOM_PRIVACY_ACCESS",
                        message="Simulated invalid layout on attempt 1",
                        path="floors[0].doors",
                    )
                ],
            )
        return real_validate(model)

    with patch("archmind.solver.solver.validate_building_model", side_effect=flaky_validator):
        resp = generate_layouts(
            project=proj,
            plot=plot,
            requirements=reqs,
            ruleset=ruleset,
            config=SolverConfig(num_layouts=2, max_total_seconds=25.0, max_validation_retries=3),
        )

    assert resp.rejected_attempts >= 1
    assert any("ROOM_PRIVACY_ACCESS" in msg for msg in resp.rejection_log)
    assert len(resp.layouts) >= 1
    assert all(lay.validation_valid for lay in resp.layouts)
    # Designs must be ranked descending by score
    scores = [lay.score.total for lay in resp.layouts]
    assert scores == sorted(scores, reverse=True)
    assert [lay.rank for lay in resp.layouts] == list(range(1, len(resp.layouts) + 1))


def test_full_architecture_pipeline_matches_required_flow_and_api() -> None:
    req = PipelineRunRequest(
        project_name="Diagram Verification House",
        user_prompt="30x40 ft south facing plot, 2 floors, 2 bedrooms, 2 bathrooms, 1 car parking",
        plot_width_mm=12000,
        plot_depth_mm=15000,
        road_side=PlotSide.SOUTH,
        max_floors=1,
        bedrooms=2,
        bathrooms=2,
        parking_spaces=1,
        site_context=SiteInfoInput(
            location_label="Ludhiana, Punjab",
            latitude_deg=30.901,
            longitude_deg=75.8573,
            prevailing_wind_sector="NW",
        ),
        num_layouts=2,
        max_total_seconds=25.0,
    )
    out = run_architecture_pipeline(req, BYLAWS_YAML, RATES_CSV, WIND_FILE)
    expected_nodes = [
        "user_requirements",
        "llm_extraction",
        "site_context",
        "local_rules",
        "structured_brief",
        "ortools_solver",
        "architectural_validation",
    ]
    actual_nodes = [s.node for s in out.stages]
    assert actual_nodes[: len(expected_nodes)] == expected_nodes
    assert out.brief.site_context.map_is_legal_boundary is False
    assert out.brief.local_rules.bylaws_file == BYLAWS_YAML.name

    # If feasible on extracted plot, verify full fan-out to all 5 downstream products
    if out.building_model is not None and out.outputs is not None:
        assert actual_nodes[-3:] == ["scoring_and_ranking", "building_model", "downstream_outputs"]
        assert out.outputs.floor_plan_2d["endpoint"] == "/api/studio/export/svg"
        assert "gltf" in out.outputs.model_3d["export_formats"]
        assert out.outputs.cost_estimation is not None
        assert out.outputs.ai_visualisation["is_illustrative"] is True
        assert out.outputs.pdf_cad_export["exports_allowed"] is True

    # Verify REST API endpoints
    client = TestClient(create_app())
    brief_resp = client.post(
        "/api/pipeline/brief",
        json={
            "project_name": "API Brief Check",
            "user_prompt": "12x15 m east facing plot, 2 bedrooms, 2 bathrooms",
            "plot_width_mm": 12000,
            "plot_depth_mm": 15000,
            "road_side": "east",
        },
    )
    assert brief_resp.status_code == 200
    assert brief_resp.json()["brief"]["site_context"]["map_is_legal_boundary"] is False

    run_resp = client.post(
        "/api/pipeline/run",
        json={
            "project_name": "API Pipeline Check",
            "plot_width_mm": 12000,
            "plot_depth_mm": 15000,
            "road_side": "south",
            "max_floors": 1,
            "bedrooms": 2,
            "bathrooms": 2,
            "parking_spaces": 1,
            "num_layouts": 2,
            "max_total_seconds": 20.0,
        },
    )
    assert run_resp.status_code == 200
    rdata = run_resp.json()
    assert rdata["status"] in ("solved", "partial")
    assert rdata["building_model"] is not None
    assert rdata["ranked_designs"][0]["rank"] == 1
    assert len(rdata["outputs"]) == 5
