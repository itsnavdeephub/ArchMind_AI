"""Studio API routes exposing validation, bylaws, costs, edits, exports, renders, and CP-SAT solver."""

from __future__ import annotations

import base64
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import Field

from archmind.cost import CostEstimate, estimate_cost
from archmind.edits import (
    AcceptProposalRequest,
    EditProposalRequest,
    EditProposalResponse,
    EditSession,
    accept_edit_proposal,
    propose_conversational_edit,
)
from archmind.export import export_building_dxf, export_building_pdf, render_floor_svg
from archmind.export.report_pdf import build_full_report_pdf
from archmind.exterior import (
    EXTERIOR_MATERIALS,
    FACADE_STYLES,
    ExteriorDesignPlan,
    ExteriorDesignRequest,
    design_exterior,
)
from archmind.intelligence import ArchitecturalEvaluationReport, evaluate_architecture
from archmind.interior import InteriorDesignRequest, InteriorDesignResponse, PALETTES, design_interior
from archmind.models import BuildingModel, Plot, Project, Requirements
from archmind.models.building import RoomRequirement, Setbacks, SourceRef
from archmind.models.common import PlotSide, RoomType, StrictBaseModel, VastuPreference, VerificationStatus
from archmind.render import ILLUSTRATIVE_LABEL, render_five_stylized_views
from archmind.rules import evaluate_bylaws, load_bylaws_yaml
from archmind.site import load_wind_json
from archmind.site_dev import (
    SiteDevGenerateRequest,
    SiteDevelopmentModel,
    SiteDevResponse,
    SiteMetricsSummary,
    generate_site_development,
    validate_site_development,
)
from archmind.solver import SolverConfig, generate_layouts
from archmind.validation import validate_building_model

REPO_ROOT = Path(__file__).resolve().parents[4]
FIXTURES_DIR = REPO_ROOT / "fixtures"
DEFAULT_BYLAWS_YAML = Path(
    os.environ.get("ARCHMIND_BYLAWS_PATH", str(REPO_ROOT / "data" / "bylaws" / "template_unverified.yaml"))
)
DEFAULT_RATES_CSV = Path(
    os.environ.get("ARCHMIND_RATES_PATH", str(REPO_ROOT / "data" / "costs" / "rates_template_unverified.csv"))
)
DEFAULT_WIND_FILE = REPO_ROOT / "data" / "weather" / "wind_template_unverified.json"

STUDIO_FIXTURE_CATALOG = [
    ("A", "courtyard", "Courtyard House", "courtyard_l_shape", "courtyard_l_shape_two_floor.json"),
    ("B", "family", "Family 3BHK", "family_3bhk", "family_3bhk_two_floor.json"),
    ("C", "compact", "Compact 1BHK", "compact_1bhk", "compact_1bhk_single_floor.json"),
]


class ModelRequest(StrictBaseModel):
    model: BuildingModel


class ExportSvgRequest(StrictBaseModel):
    model: BuildingModel
    floor_index: int = 0
    scale_denom: int | None = None


class ExportReportRequest(StrictBaseModel):
    model: BuildingModel
    version: int = 1
    review_status: str = "draft"
    review_note: str | None = None


class StudioEditRequest(StrictBaseModel):
    model: BuildingModel
    edit_text: str = Field(min_length=1, max_length=1000)


class CostCsvTextRequest(StrictBaseModel):
    model: BuildingModel
    rates_csv_text: str | None = None


class EvaluateRequest(StrictBaseModel):
    model: BuildingModel
    latitude_deg: float = Field(default=30.901, ge=-90.0, le=90.0)
    longitude_deg: float = Field(default=75.8573, ge=-180.0, le=180.0)
    timezone_offset_hours: float = Field(default=5.5, ge=-12.0, le=14.0)
    budget_limit: float | None = Field(default=None, gt=0.0)
    rates_csv_text: str | None = None


class RenderViewsRequest(StrictBaseModel):
    model: BuildingModel
    style: str = "indian contemporary"
    material_key: str | None = None
    lighting_mode: str = "golden"
    custom_prompt: str | None = Field(default=None, max_length=1200)
    width_px: int = Field(default=512, ge=160, le=960)
    height_px: int = Field(default=320, ge=120, le=640)
    include_roof: bool = True


class GenerateLayoutsRequest(StrictBaseModel):
    project_name: str = "Concept House"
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
    num_layouts: int = Field(default=3, ge=1, le=3)
    max_total_seconds: float = Field(default=25.0, ge=2.0, le=60.0)
    # Optional real-world location intelligence context
    location_label: str | None = None
    latitude_deg: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude_deg: float | None = Field(default=None, ge=-180.0, le=180.0)
    elevation_m: float | None = None
    prevailing_wind_sector: str | None = None
    neighbor_shadow_sides: list[PlotSide] = Field(default_factory=list)
    survey_reference: str | None = None
    survey_date: str | None = None


def _array_to_png_data_url(path_str: str) -> str:
    data = Path(path_str).read_bytes()
    return f"data:image/png;base64,{base64.b64encode(data).decode('ascii')}"


def _safe_temp_csv(csv_bytes: bytes) -> Path:
    fd, tmp_path = tempfile.mkstemp(prefix="archmind_rates_", suffix=".csv")
    os.close(fd)
    path = Path(tmp_path)
    path.write_bytes(csv_bytes)
    return path


def _ascii_project_id(display_name: str) -> str:
    """Derive a guaranteed-valid ASCII internal Identifier from any Unicode name (e.g. Punjabi)."""
    ascii_part = re.sub(r"[^A-Za-z0-9_-]+", "_", display_name.encode("ascii", "ignore").decode("ascii"))
    ascii_part = ascii_part.strip("_-").lower()
    if ascii_part and ascii_part[0].isalnum():
        return ascii_part[:48]
    return f"project_{uuid4().hex[:8]}"


def _content_disposition(filename: str) -> str:
    """Build HTTP Content-Disposition header safe for non-ASCII / Unicode names (RFC 5987)."""
    ascii_name = re.sub(r"[^A-Za-z0-9._-]+", "_", filename.encode("ascii", "ignore").decode("ascii")).strip("._-") or "export"
    if "." in filename and "." not in ascii_name:
        ascii_name += "." + filename.rsplit(".", 1)[-1]
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"


def _require_valid_model_for_export(model: BuildingModel) -> None:
    """Enforce exact geometry, bounds, reachability, and privacy validation before final export."""
    res = validate_building_model(model)
    if not res.is_valid:
        raise HTTPException(
            status_code=422,
            detail={
                "message": f"Cannot export invalid design ({len(res.issues)} validation issue(s)). Fix issues first.",
                "issues": [i.model_dump(mode="json") for i in res.issues],
            },
        )


def create_studio_router(
    bylaws_yaml: Path = DEFAULT_BYLAWS_YAML,
    rates_csv: Path = DEFAULT_RATES_CSV,
) -> APIRouter:
    router = APIRouter(prefix="/api/studio", tags=["studio"])

    @router.get("/options")
    def list_studio_options() -> dict[str, object]:
        items = []
        for opt, key, title, template_key, filename in STUDIO_FIXTURE_CATALOG:
            model = BuildingModel.model_validate_json((FIXTURES_DIR / filename).read_text(encoding="utf-8"))
            items.append(
                {
                    "option": opt,
                    "key": key,
                    "title": title,
                    "template_key": template_key,
                    "subtitle": f"{len(model.floors)} {'storey' if len(model.floors) == 1 else 'storeys'} · {model.plot.width_mm / 1000:.0f} × {model.plot.depth_mm / 1000:.0f} m",
                    "model": model.model_dump(mode="json"),
                }
            )
        return {
            "options": items,
            "bylaws_file": bylaws_yaml.name,
            "rates_file": rates_csv.name,
        }

    @router.get("/interior/palettes")
    def list_interior_palettes() -> dict[str, object]:
        return {"palettes": [p.model_dump(mode="json") for p in PALETTES]}

    @router.post("/interior/design", response_model=InteriorDesignResponse)
    def run_interior_design(req: InteriorDesignRequest) -> InteriorDesignResponse:
        return design_interior(req)

    @router.get("/exterior/styles")
    def list_exterior_styles() -> dict[str, object]:
        return {
            "styles": [s.model_dump(mode="json") for s in FACADE_STYLES],
            "materials": [m.model_dump(mode="json") for m in EXTERIOR_MATERIALS],
            "controlnet_configured": bool(
                os.environ.get("ARCHMIND_IMAGE_API_URL") and os.environ.get("ARCHMIND_IMAGE_API_KEY")
            ),
        }

    @router.post("/exterior/design", response_model=ExteriorDesignPlan)
    def run_exterior_design(req: ExteriorDesignRequest) -> ExteriorDesignPlan:
        try:
            return design_exterior(req)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Exterior design failed: {exc}") from exc

    @router.post("/site-dev/generate", response_model=SiteDevResponse)
    def generate_site_masterplan(req: SiteDevGenerateRequest) -> SiteDevResponse:
        return generate_site_development(req)

    @router.post("/site-dev/validate", response_model=SiteMetricsSummary)
    def validate_site_masterplan(model: SiteDevelopmentModel) -> SiteMetricsSummary:
        return validate_site_development(model)

    @router.post("/evaluate", response_model=ArchitecturalEvaluationReport)
    def evaluate_design(req: EvaluateRequest) -> ArchitecturalEvaluationReport:
        ruleset = load_bylaws_yaml(bylaws_yaml)
        wind = load_wind_json(DEFAULT_WIND_FILE)
        if req.rates_csv_text and req.rates_csv_text.strip():
            tmp = _safe_temp_csv(req.rates_csv_text.encode("utf-8"))
            try:
                return evaluate_architecture(
                    model=req.model,
                    ruleset=ruleset,
                    rates_csv_path=tmp,
                    wind=wind,
                    latitude_deg=req.latitude_deg,
                    longitude_deg=req.longitude_deg,
                    timezone_offset_hours=req.timezone_offset_hours,
                    budget_limit_override=req.budget_limit,
                )
            finally:
                tmp.unlink(missing_ok=True)
        return evaluate_architecture(
            model=req.model,
            ruleset=ruleset,
            rates_csv_path=rates_csv,
            wind=wind,
            latitude_deg=req.latitude_deg,
            longitude_deg=req.longitude_deg,
            timezone_offset_hours=req.timezone_offset_hours,
            budget_limit_override=req.budget_limit,
        )

    @router.post("/validate")
    def validate_and_check_rules(req: ModelRequest) -> dict[str, object]:
        validation = validate_building_model(req.model)
        ruleset = load_bylaws_yaml(bylaws_yaml)
        rules = evaluate_bylaws(req.model, ruleset)
        return {
            "validation": validation.model_dump(mode="json"),
            "rules": rules.model_dump(mode="json"),
            "bylaws_file": bylaws_yaml.name,
        }

    @router.post("/cost", response_model=CostEstimate)
    def compute_cost(req: CostCsvTextRequest) -> CostEstimate:
        if req.rates_csv_text and req.rates_csv_text.strip():
            tmp = _safe_temp_csv(req.rates_csv_text.encode("utf-8"))
            try:
                return estimate_cost(req.model, tmp)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Invalid CSV rates: {exc}") from exc
            finally:
                tmp.unlink(missing_ok=True)
        return estimate_cost(req.model, rates_csv)

    @router.post("/cost/upload-csv", response_model=CostEstimate)
    async def compute_cost_upload_csv(
        model_json: str = Form(...),
        file: UploadFile = File(...),
    ) -> CostEstimate:
        try:
            model = BuildingModel.model_validate_json(model_json)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid model JSON: {exc}") from exc
        raw = await file.read()
        if len(raw) > 2_000_000:
            raise HTTPException(status_code=400, detail="CSV file too large (max 2 MB).")
        tmp = _safe_temp_csv(raw)
        try:
            return estimate_cost(model, tmp)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Failed to parse rates CSV: {exc}") from exc
        finally:
            tmp.unlink(missing_ok=True)

    @router.get("/rates-template")
    def download_rates_template() -> Response:
        content = rates_csv.read_bytes()
        return Response(
            content=content,
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="rates_template_unverified.csv"'},
        )

    @router.post("/edit")
    def apply_studio_edit(req: StudioEditRequest) -> dict[str, object]:
        ruleset = load_bylaws_yaml(bylaws_yaml)
        session = EditSession(req.model, ruleset=ruleset, rates_csv_path=rates_csv)
        outcome = session.apply_text(req.edit_text)
        return {
            "outcome": outcome.model_dump(mode="json"),
            "model": session.model.model_dump(mode="json"),
        }

    @router.post("/edit/propose", response_model=EditProposalResponse)
    def propose_studio_edit(req: EditProposalRequest) -> EditProposalResponse:
        ruleset = load_bylaws_yaml(bylaws_yaml)
        if req.rates_csv_text and req.rates_csv_text.strip():
            tmp = _safe_temp_csv(req.rates_csv_text.encode("utf-8"))
            try:
                return propose_conversational_edit(req, ruleset=ruleset, rates_csv_path=tmp)
            finally:
                tmp.unlink(missing_ok=True)
        return propose_conversational_edit(req, ruleset=ruleset, rates_csv_path=rates_csv)

    @router.post("/edit/accept")
    def accept_studio_edit(req: AcceptProposalRequest) -> dict[str, object]:
        try:
            updated = accept_edit_proposal(req)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        cost = estimate_cost(updated, rates_csv)
        return {
            "model": updated.model_dump(mode="json"),
            "cost": cost.model_dump(mode="json"),
            "version": max(v.version for v in updated.versions),
        }

    @router.post("/export/svg")
    def export_svg(req: ExportSvgRequest) -> Response:
        _require_valid_model_for_export(req.model)
        try:
            svg_text = render_floor_svg(
                req.model,
                floor_index=req.floor_index,
                scale_denom=req.scale_denom,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"SVG export failed: {exc}") from exc
        return Response(
            content=svg_text.encode("utf-8"),
            media_type="image/svg+xml; charset=utf-8",
            headers={
                "Content-Disposition": _content_disposition(f"{req.model.project.id}_f{req.floor_index}.svg"),
            },
        )

    @router.post("/export/pdf")
    def export_pdf(req: ModelRequest) -> Response:
        _require_valid_model_for_export(req.model)
        try:
            pdf_bytes = export_building_pdf(req.model)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"PDF export failed: {exc}") from exc
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": _content_disposition(f"{req.model.project.id}_plans.pdf"),
            },
        )

    @router.post("/export/dxf")
    def export_dxf(req: ModelRequest) -> Response:
        _require_valid_model_for_export(req.model)
        try:
            dxf_bytes = export_building_dxf(req.model)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"DXF export failed: {exc}") from exc
        return Response(
            content=dxf_bytes,
            media_type="application/dxf",
            headers={
                "Content-Disposition": _content_disposition(f"{req.model.project.id}.dxf"),
            },
        )

    @router.post("/export/report.pdf")
    def export_full_report(req: ExportReportRequest) -> Response:
        _require_valid_model_for_export(req.model)
        ruleset = load_bylaws_yaml(bylaws_yaml)
        rr = evaluate_bylaws(req.model, ruleset)
        ce = estimate_cost(req.model, rates_csv)
        pdf_bytes = build_full_report_pdf(
            model=req.model,
            version=req.version,
            review_status=req.review_status,
            review_note=req.review_note,
            reviewer_email=None,
            rule_report=rr,
            cost_estimate=ce,
            location_info=None,
        )
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": _content_disposition(f"{req.model.project.id}_report.pdf"),
            },
        )

    @router.post("/render-views")
    def render_views(req: RenderViewsRequest) -> dict[str, object]:
        controlnet_configured = bool(
            os.environ.get("ARCHMIND_IMAGE_API_URL") and os.environ.get("ARCHMIND_IMAGE_API_KEY")
        )
        with tempfile.TemporaryDirectory(prefix="archmind_render_") as tmpdir:
            batch = render_five_stylized_views(
                model=req.model,
                style=req.style,
                output_dir=tmpdir,
                width_px=req.width_px,
                height_px=req.height_px,
                include_roof=req.include_roof,
                material_key=req.material_key,
                lighting_mode=req.lighting_mode,
                custom_prompt=req.custom_prompt,
            )
            views = []
            for v in batch.views:
                views.append(
                    {
                        "camera_id": v.camera.id,
                        "label": v.camera.label,
                        "style": v.style,
                        "is_illustrative": True,
                        "illustrative_label": ILLUSTRATIVE_LABEL,
                        "image_data_url": _array_to_png_data_url(v.stylized_png_path) if v.stylized_png_path else None,
                        "edge_data_url": _array_to_png_data_url(v.edge_map_png_path) if v.edge_map_png_path else None,
                        "depth_data_url": _array_to_png_data_url(v.depth_map_png_path) if v.depth_map_png_path else None,
                        "alignment": v.alignment.model_dump(mode="json"),
                    }
                )
            return {
                "adapter_name": batch.adapter_mode,
                "controlnet_configured": controlnet_configured,
                "adapter_explanation": (
                    "Rendered via external ControlNet image model conditioned on exact depth & edge maps."
                    if controlnet_configured
                    else "Offline geometry-locked preview (no external AI image endpoint configured). Set ARCHMIND_IMAGE_API_URL and ARCHMIND_IMAGE_API_KEY to enable photorealistic ControlNet rendering."
                ),
                "all_views_aligned": batch.all_views_locked,
                "illustrative_label": ILLUSTRATIVE_LABEL,
                "views": views,
            }

    @router.post("/generate-layouts")
    def solve_layouts(req: GenerateLayoutsRequest) -> dict[str, object]:
        now = datetime.now(timezone.utc)
        project = Project(
            id=_ascii_project_id(req.project_name),
            name=req.project_name.strip() or "Concept House",
            created_at=now,
            updated_at=now,
        )
        # Conservative baseline setbacks marked UNVERIFIED (no bylaw invented).
        base_setback = 1200 if req.plot_width_mm >= 9000 and req.plot_depth_mm >= 10000 else 600
        setbacks = Setbacks(
            north_mm=2000 if req.road_side == PlotSide.NORTH else base_setback,
            south_mm=2000 if req.road_side == PlotSide.SOUTH else base_setback,
            east_mm=2000 if req.road_side == PlotSide.EAST else base_setback,
            west_mm=2000 if req.road_side == PlotSide.WEST else base_setback,
            source_ref=SourceRef(
                status=VerificationStatus.UNVERIFIED,
                source="Conservative studio placeholder setback — replace with verified city bylaw YAML",
            ),
        )
        plot = Plot(
            width_mm=req.plot_width_mm,
            depth_mm=req.plot_depth_mm,
            road_side=req.road_side,
            north_direction_deg=float(req.north_direction_deg) % 360.0,
            setbacks_mm=setbacks,
        )
        room_program = []
        for rt in req.extra_room_types:
            if rt not in (RoomType.BEDROOM, RoomType.MASTER_BEDROOM, RoomType.BATHROOM, RoomType.TOILET):
                room_program.append(RoomRequirement(room_type=rt, count=1))

        orientation_notes: list[str] = []
        if req.location_label:
            orientation_notes.append(f"Site: {req.location_label}")
        if req.latitude_deg is not None and req.longitude_deg is not None:
            orientation_notes.append(f"Coords: {req.latitude_deg:.5f}, {req.longitude_deg:.5f}")
        if req.elevation_m is not None:
            orientation_notes.append(f"Elevation: {req.elevation_m:.1f} m")
        orientation_notes.append(f"Road frontage: {req.road_side.value.upper()}")
        if req.prevailing_wind_sector:
            orientation_notes.append(f"Prevailing wind from {req.prevailing_wind_sector} — align openings for cross-ventilation.")
        if req.neighbor_shadow_sides:
            orientation_notes.append(
                f"Neighboring buildings on {', '.join(s.value.upper() for s in req.neighbor_shadow_sides)} — prioritize daylight on open facades."
            )
        if req.survey_reference:
            orientation_notes.append(f"Survey ref: {req.survey_reference}" + (f" ({req.survey_date})" if req.survey_date else ""))

        requirements = Requirements(
            family_size=req.family_size,
            max_floors=req.max_floors,
            bedrooms=req.bedrooms,
            bathrooms=req.bathrooms,
            parking_spaces=req.parking_spaces,
            accessible_ground_floor=req.accessible_ground_floor,
            architectural_style=req.style,
            vastu_preference=req.vastu_preference,
            orientation_notes=orientation_notes,
            room_program=room_program,
        )
        ruleset = load_bylaws_yaml(bylaws_yaml)
        cfg = SolverConfig(
            num_layouts=req.num_layouts,
            max_total_seconds=req.max_total_seconds,
            enable_vastu=req.vastu_preference in (VastuPreference.STRICT, VastuPreference.MODERATE),
        )
        resp = generate_layouts(
            project=project,
            plot=plot,
            requirements=requirements,
            ruleset=ruleset,
            config=cfg,
        )
        out = resp.model_dump(mode="json")
        out["location_notes"] = orientation_notes
        return out

    return router
