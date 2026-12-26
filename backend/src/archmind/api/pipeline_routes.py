"""FastAPI routes exposing the required ArchMind AI end-to-end architecture pipeline."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter

from archmind.api.studio_routes import DEFAULT_BYLAWS_YAML, DEFAULT_RATES_CSV, DEFAULT_WIND_FILE
from archmind.pipeline import (
    PipelineRunRequest,
    PipelineRunResponse,
    build_structured_brief,
    run_architecture_pipeline,
)


def create_pipeline_router(
    bylaws_yaml: Path = DEFAULT_BYLAWS_YAML,
    rates_csv: Path = DEFAULT_RATES_CSV,
    wind_file: Path = DEFAULT_WIND_FILE,
) -> APIRouter:
    router = APIRouter(prefix="/api/pipeline", tags=["pipeline"])

    @router.post("/brief")
    def build_brief(req: PipelineRunRequest) -> dict[str, object]:
        brief, stages, _ = build_structured_brief(req, bylaws_yaml=bylaws_yaml)
        return {
            "brief": brief.model_dump(mode="json"),
            "stages": [s.model_dump(mode="json") for s in stages],
        }

    @router.post("/run", response_model=PipelineRunResponse)
    def run_pipeline(req: PipelineRunRequest) -> PipelineRunResponse:
        return run_architecture_pipeline(
            req=req,
            bylaws_yaml=bylaws_yaml,
            rates_csv=rates_csv,
            wind_file=wind_file,
        )

    return router
