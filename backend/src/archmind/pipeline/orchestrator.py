"""End-to-end orchestrator implementing the exact ArchMind AI architecture diagram.

Every node in the diagram is executed in sequence and logged into `stages`:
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

import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from archmind.cost import estimate_cost
from archmind.intake.engine import ConversationEngine
from archmind.intelligence import evaluate_architecture
from archmind.models.building import Plot, Project, Requirements, RoomRequirement, Setbacks
from archmind.models.common import PlotSide, RoomType, SourceRef, VastuPreference, VerificationStatus
from archmind.pipeline.schemas import (
    DownstreamOutputsSummary,
    LocalRulesSummary,
    PipelineRunRequest,
    PipelineRunResponse,
    PipelineTraceStage,
    RankedDesignCandidate,
    StructuredArchitecturalBrief,
)
from archmind.render import ILLUSTRATIVE_LABEL
from archmind.rules import evaluate_bylaws, load_bylaws_yaml
from archmind.rules.schemas import RuleStatus
from archmind.site import load_wind_json
from archmind.solver import SolverConfig, generate_layouts
from archmind.validation import validate_building_model


def _ascii_id(name: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9_-]+", "_", name.encode("ascii", "ignore").decode("ascii")).strip("_-").lower()
    if clean and clean[0].isalnum():
        return clean[:48]
    return f"project_{uuid4().hex[:8]}"


def build_structured_brief(
    req: PipelineRunRequest,
    bylaws_yaml: Path,
) -> tuple[StructuredArchitecturalBrief, list[PipelineTraceStage], object]:
    """Fuse LLM extraction, site context, and local YAML building rules into one brief."""
    stages: list[PipelineTraceStage] = []
    t0 = time.monotonic()

    # 1. User requirements received
    stages.append(
        PipelineTraceStage(
            node="user_requirements",
            status="ok",
            detail=(
                f"Prompt received ({len(req.user_prompt)} chars) + structured defaults."
                if req.user_prompt
                else "Structured requirement parameters received."
            ),
            duration_ms=0,
        )
    )

    # 2. LLM requirement extraction (never generates geometry)
    t_ext = time.monotonic()
    extraction_mode = "structured_input"
    unresolved_conflicts: list[str] = []
    plot_w = req.plot_width_mm
    plot_d = req.plot_depth_mm
    road_side = req.road_side
    north_deg = req.north_direction_deg
    max_floors = req.max_floors
    bedrooms = req.bedrooms
    bathrooms = req.bathrooms
    family_size = req.family_size
    parking_spaces = req.parking_spaces
    accessible_gf = req.accessible_ground_floor
    vastu = req.vastu_preference
    style = req.style
    room_program = [
        RoomRequirement(room_type=rt, count=1)
        for rt in req.extra_room_types
        if rt not in (RoomType.BEDROOM, RoomType.MASTER_BEDROOM, RoomType.BATHROOM, RoomType.TOILET)
    ]

    if req.user_prompt and req.user_prompt.strip():
        engine = ConversationEngine()
        sess = engine.create_session()
        resp = engine.handle_message(sess, req.user_prompt.strip())
        extraction_mode = resp.state.extractor_mode
        draft = resp.state.draft
        unresolved_conflicts = [c.description for c in resp.state.conflicts if not c.resolved]
        if draft.plot_width_mm:
            plot_w = draft.plot_width_mm
        if draft.plot_depth_mm:
            plot_d = draft.plot_depth_mm
        if draft.road_side:
            road_side = draft.road_side
        if draft.north_direction_deg is not None:
            north_deg = draft.north_direction_deg
        if draft.max_floors:
            max_floors = draft.max_floors
        if draft.bedrooms and draft.bedrooms >= 1:
            bedrooms = draft.bedrooms
        if draft.bathrooms and draft.bathrooms >= 1:
            bathrooms = draft.bathrooms
        if draft.family_size:
            family_size = draft.family_size
        if draft.parking_spaces is not None:
            parking_spaces = draft.parking_spaces
        if draft.accessible_ground_floor is not None:
            accessible_gf = draft.accessible_ground_floor
        if draft.architectural_style:
            style = draft.architectural_style
        if draft.room_program:
            seen = {r.room_type for r in room_program}
            for rp in draft.room_program:
                if rp.room_type not in seen and rp.room_type not in (
                    RoomType.BEDROOM,
                    RoomType.MASTER_BEDROOM,
                    RoomType.BATHROOM,
                    RoomType.TOILET,
                ):
                    room_program.append(rp)
                    seen.add(rp.room_type)

    stages.append(
        PipelineTraceStage(
            node="llm_extraction",
            status="warning" if unresolved_conflicts else "ok",
            detail=(
                f"Mode={extraction_mode}; {bedrooms}BHK, {bathrooms} bath, {max_floors} floor(s), "
                f"plot {plot_w}x{plot_d} mm, road={road_side.value}."
            ),
            duration_ms=int((time.monotonic() - t_ext) * 1000),
        )
    )

    # 3. Map and site information (NOT a legal boundary)
    sc = req.site_context
    orientation_notes: list[str] = []
    if sc.location_label:
        orientation_notes.append(f"Site: {sc.location_label}")
    if sc.latitude_deg is not None and sc.longitude_deg is not None:
        orientation_notes.append(f"Coords: {sc.latitude_deg:.5f}, {sc.longitude_deg:.5f}")
    if sc.elevation_m is not None:
        orientation_notes.append(f"Elevation: {sc.elevation_m:.1f} m")
    orientation_notes.append(f"Road frontage: {road_side.value.upper()}")
    if sc.prevailing_wind_sector:
        orientation_notes.append(
            f"Prevailing wind from {sc.prevailing_wind_sector} — align openings for cross-ventilation."
        )
    if sc.neighbor_shadow_sides:
        orientation_notes.append(
            f"Neighboring buildings on {', '.join(s.value.upper() for s in sc.neighbor_shadow_sides)}."
        )
    if sc.survey_reference:
        orientation_notes.append(
            f"Survey ref: {sc.survey_reference}" + (f" ({sc.survey_date})" if sc.survey_date else "")
        )
    stages.append(
        PipelineTraceStage(
            node="site_context",
            status="ok",
            detail=(
                f"Location={sc.location_label or 'unspecified'}; road={road_side.value}; "
                f"map_is_legal_boundary=False."
            ),
            duration_ms=0,
        )
    )

    # 4. Local building rules (YAML loader)
    t_rules = time.monotonic()
    ruleset = load_bylaws_yaml(bylaws_yaml)
    verified_cnt = sum(1 for r in ruleset.rules if r.verified and r.value is not None)
    unverified_cnt = len(ruleset.rules) - verified_cnt

    base_sb = 1200 if plot_w >= 9000 and plot_d >= 10000 else 600
    eff_sb = {
        "north": 2000 if road_side == PlotSide.NORTH else base_sb,
        "south": 2000 if road_side == PlotSide.SOUTH else base_sb,
        "east": 2000 if road_side == PlotSide.EAST else base_sb,
        "west": 2000 if road_side == PlotSide.WEST else base_sb,
    }
    local_rules = LocalRulesSummary(
        bylaws_file=bylaws_yaml.name,
        ruleset_name=getattr(ruleset, "name", bylaws_yaml.stem),
        total_rules=len(ruleset.rules),
        verified_rules=verified_cnt,
        unverified_rules=unverified_cnt,
        effective_setbacks_mm=eff_sb,
    )
    stages.append(
        PipelineTraceStage(
            node="local_rules",
            status="warning" if unverified_cnt > 0 else "ok",
            detail=(
                f"Loaded {bylaws_yaml.name}: {verified_cnt} verified, {unverified_cnt} unverified rule(s)."
            ),
            duration_ms=int((time.monotonic() - t_rules) * 1000),
        )
    )

    # 5. Structured architectural brief
    now = datetime.now(timezone.utc)
    project = Project(
        id=_ascii_id(req.project_name),
        name=req.project_name.strip() or "Concept House",
        created_at=now,
        updated_at=now,
    )
    plot = Plot(
        width_mm=plot_w,
        depth_mm=plot_d,
        road_side=road_side,
        north_direction_deg=north_deg,
        setbacks_mm=Setbacks(
            north_mm=eff_sb["north"],
            south_mm=eff_sb["south"],
            east_mm=eff_sb["east"],
            west_mm=eff_sb["west"],
            source_ref=SourceRef(
                status=VerificationStatus.UNVERIFIED,
                source="Studio placeholder setback — replace with verified local city bylaw YAML",
            ),
        ),
    )
    requirements = Requirements(
        family_size=family_size,
        max_floors=max_floors,
        bedrooms=bedrooms,
        bathrooms=bathrooms,
        parking_spaces=parking_spaces,
        accessible_ground_floor=accessible_gf,
        architectural_style=style,
        vastu_preference=vastu,
        orientation_notes=orientation_notes,
        room_program=room_program,
    )
    brief = StructuredArchitecturalBrief(
        project=project,
        plot=plot,
        requirements=requirements,
        extraction_mode=extraction_mode,
        extracted_from_prompt=req.user_prompt,
        unresolved_intake_conflicts=unresolved_conflicts,
        site_context=sc,
        local_rules=local_rules,
        disclaimers=[
            "Map outlines are NOT legal boundaries; confirm surveyed dimensions.",
            "Unverified bylaws and cost rates remain marked UNVERIFIED until replaced with official sources.",
        ],
    )
    stages.append(
        PipelineTraceStage(
            node="structured_brief",
            status="ok",
            detail=f"Unified brief ready for '{project.name}' ({plot_w}x{plot_d} mm, {max_floors}F, {bedrooms}BHK).",
            duration_ms=int((time.monotonic() - t0) * 1000),
        )
    )
    return brief, stages, ruleset


def run_architecture_pipeline(
    req: PipelineRunRequest,
    bylaws_yaml: Path,
    rates_csv: Path,
    wind_file: Path,
) -> PipelineRunResponse:
    """Execute the full ArchMind AI architecture pipeline end-to-end."""
    t_all = time.monotonic()
    brief, stages, ruleset = build_structured_brief(req, bylaws_yaml)

    # 6 & 7. OR-Tools layout solver <-> Architectural validation retry loop
    t_solve = time.monotonic()
    cfg = SolverConfig(
        num_layouts=req.num_layouts,
        max_total_seconds=req.max_total_seconds,
        enable_vastu=brief.requirements.vastu_preference in (VastuPreference.STRICT, VastuPreference.MODERATE),
        max_validation_retries=req.max_validation_retries,
        enforce_validation_loop=True,
    )
    solve_resp = generate_layouts(
        project=brief.project,
        plot=brief.plot,
        requirements=brief.requirements,
        ruleset=ruleset,  # type: ignore[arg-type]
        config=cfg,
    )
    solve_ms = int((time.monotonic() - t_solve) * 1000)
    stages.append(
        PipelineTraceStage(
            node="ortools_solver",
            status="failed" if not solve_resp.layouts else "ok",
            detail=f"Status={solve_resp.status}; generated {len(solve_resp.layouts)} candidate(s).",
            duration_ms=solve_ms,
        )
    )
    stages.append(
        PipelineTraceStage(
            node="architectural_validation",
            status=(
                "failed"
                if not solve_resp.layouts
                else ("retried" if solve_resp.rejected_attempts > 0 else "ok")
            ),
            detail=(
                f"Rejected {solve_resp.rejected_attempts} invalid attempt(s) & looped back to solver; "
                f"{len(solve_resp.layouts)} valid design(s) passed."
            ),
            duration_ms=0,
        )
    )

    if not solve_resp.layouts:
        return PipelineRunResponse(
            status="infeasible",
            brief=brief,
            rejected_attempts=solve_resp.rejected_attempts,
            rejection_log=solve_resp.rejection_log,
            conflicts=solve_resp.conflicts,
            ranked_designs=[],
            building_model=None,
            outputs=None,
            stages=stages,
            total_elapsed_ms=int((time.monotonic() - t_all) * 1000),
        )

    # 8. Design scoring and ranking (solver soft score + architectural intelligence score)
    t_rank = time.monotonic()
    wind = load_wind_json(wind_file) if wind_file.exists() else None
    ranked: list[RankedDesignCandidate] = []
    lat = brief.site_context.latitude_deg if brief.site_context.latitude_deg is not None else 30.901
    lon = brief.site_context.longitude_deg if brief.site_context.longitude_deg is not None else 75.8573
    for lay in solve_resp.layouts:
        intel = evaluate_architecture(
            model=lay.building_model,
            ruleset=ruleset,  # type: ignore[arg-type]
            rates_csv_path=rates_csv,
            wind=wind,
            latitude_deg=lat,
            longitude_deg=lon,
            timezone_offset_hours=brief.site_context.timezone_offset_hours,
            budget_limit_override=req.budget_limit_inr,
        )
        max_solver = (
            lay.score.adjacency_max
            + lay.score.daylight_max
            + 30
            + (lay.score.vastu_max or 0)
        )
        solver_norm = round((lay.score.total / max(1, max_solver)) * 100.0, 1)
        intel_score = intel.overall_score
        combined = (
            round(0.5 * solver_norm + 0.5 * intel_score, 1)
            if intel_score is not None
            else solver_norm
        )
        bylaw_ok = (
            all(r.status != RuleStatus.FAIL for r in lay.rule_report.results)
            if lay.rule_report is not None
            else True
        )
        ranked.append(
            RankedDesignCandidate(
                rank=0,
                building_model=lay.building_model,
                solver_score=lay.score,
                intelligence_score=intel_score,
                intelligence_grade=intel.overall_grade,
                combined_score=combined,
                validation_valid=lay.validation_valid,
                bylaw_passed=bylaw_ok,
            )
        )

    ranked.sort(key=lambda c: (c.validation_valid and c.bylaw_passed, c.combined_score), reverse=True)
    for i, cand in enumerate(ranked, start=1):
        cand.rank = i

    stages.append(
        PipelineTraceStage(
            node="scoring_and_ranking",
            status="ok",
            detail=(
                f"Ranked {len(ranked)} valid design(s); top combined score = {ranked[0].combined_score} "
                f"(grade {ranked[0].intelligence_grade})."
            ),
            duration_ms=int((time.monotonic() - t_rank) * 1000),
        )
    )

    # 9. Canonical BuildingModel (top-ranked single source of truth)
    top_model = ranked[0].building_model
    top_val = validate_building_model(top_model)
    stages.append(
        PipelineTraceStage(
            node="building_model",
            status="ok" if top_val.is_valid else "warning",
            detail=(
                f"Locked canonical BuildingModel '{top_model.project.id}' v{top_model.versions[-1].version} "
                f"({len(top_model.floors)} floor(s), valid={top_val.is_valid})."
            ),
            duration_ms=0,
        )
    )

    # 10. Fan out strictly to all 5 downstream outputs from the canonical BuildingModel
    t_out = time.monotonic()
    cost_est = estimate_cost(top_model, rates_csv)
    controlnet_on = bool(
        os.environ.get("ARCHMIND_IMAGE_API_URL") and os.environ.get("ARCHMIND_IMAGE_API_KEY")
    )
    door_count = sum(len(f.doors) for f in top_model.floors)
    win_count = sum(len(f.windows) for f in top_model.floors)
    outputs = DownstreamOutputsSummary(
        floor_plan_2d={
            "floor_count": len(top_model.floors),
            "unit": top_model.unit,
            "endpoint": "/api/studio/export/svg",
        },
        model_3d={
            "storeys": len(top_model.floors),
            "doors": door_count,
            "windows": win_count,
            "export_formats": ["glb", "gltf"],
        },
        cost_estimation=cost_est,
        ai_visualisation={
            "adapter_mode": "external_controlnet" if controlnet_on else "deterministic_offline_preview",
            "controlnet_configured": controlnet_on,
            "is_illustrative": True,
            "label": ILLUSTRATIVE_LABEL,
            "endpoint": "/api/studio/render-views",
        },
        pdf_cad_export={
            "exports_allowed": top_val.is_valid,
            "endpoints": {
                "pdf_plans": "/api/studio/export/pdf",
                "dxf_cad": "/api/studio/export/dxf",
                "full_report_pdf": "/api/studio/export/report.pdf",
            },
        },
    )
    stages.append(
        PipelineTraceStage(
            node="downstream_outputs",
            status="ok",
            detail=(
                f"5 outputs linked to canonical BuildingModel: 2D ({len(top_model.floors)} floor(s)), "
                f"3D ({door_count} doors, {win_count} windows), Cost ({len(cost_est.items)} items), "
                f"AI render ({outputs.ai_visualisation['adapter_mode']}), PDF/DXF (allowed={top_val.is_valid})."
            ),
            duration_ms=int((time.monotonic() - t_out) * 1000),
        )
    )

    return PipelineRunResponse(
        status=solve_resp.status,
        brief=brief,
        rejected_attempts=solve_resp.rejected_attempts,
        rejection_log=solve_resp.rejection_log,
        conflicts=solve_resp.conflicts,
        ranked_designs=ranked,
        building_model=top_model,
        outputs=outputs,
        stages=stages,
        total_elapsed_ms=int((time.monotonic() - t_all) * 1000),
    )
