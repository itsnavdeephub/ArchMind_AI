"""FastAPI routes for Blender Cycles ultra-realistic rendering, bundles, and cinematic walkthroughs."""

from __future__ import annotations

import json
import mimetypes
import re
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response

from archmind.cycles import (
    QUALITY_PRESETS,
    RESOLUTION_PRESETS,
    CyclesCapabilities,
    CyclesJobManager,
    CyclesJobRecord,
    CyclesRenderRequest,
    CyclesSceneSpec,
    build_cycles_bundle_zip,
    build_cycles_scene_spec,
    detect_cycles_capabilities,
)
from archmind.validation import validate_building_model

_SAFE_STEM_RE = re.compile(r"[^A-Za-z0-9_-]+")
_MAX_GLB_BYTES = 120 * 1024 * 1024  # 120 MB safety cap


def _safe_stem(text: str) -> str:
    return _SAFE_STEM_RE.sub("_", text.encode("ascii", "ignore").decode("ascii")).strip("_-") or "archmind"


def _require_valid_or_draft(req: CyclesRenderRequest) -> None:
    if req.allow_unvalidated_draft:
        return
    res = validate_building_model(req.model)
    if not res.is_valid:
        raise HTTPException(
            status_code=422,
            detail={
                "message": f"Cannot run Cycles render on invalid model ({len(res.issues)} issue(s)). Fix issues or enable draft override.",
                "issues": [i.model_dump(mode="json") for i in res.issues],
            },
        )


def create_cycles_router(job_manager: CyclesJobManager | None = None) -> APIRouter:
    router = APIRouter(prefix="/api/studio/cycles", tags=["cycles"])
    manager = job_manager or CyclesJobManager()

    @router.get("/status")
    def get_cycles_status() -> dict[str, object]:
        caps: CyclesCapabilities = detect_cycles_capabilities()
        return {
            **caps.model_dump(mode="json"),
            "resolution_presets": RESOLUTION_PRESETS,
            "quality_presets": QUALITY_PRESETS,
            "walkthrough_presets": [
                {"key": "street_approach", "label": "Street Approach Push-In"},
                {"key": "golden_orbit", "label": "Golden Hour Orbit"},
                {"key": "interior_dolly", "label": "Interior Living Dolly"},
                {"key": "full_showcase", "label": "Full Architectural Showcase"},
            ],
        }

    @router.post("/plan", response_model=CyclesSceneSpec)
    def plan_cycles_scene(req: CyclesRenderRequest) -> CyclesSceneSpec:
        return build_cycles_scene_spec(req)

    @router.post("/bundle")
    async def download_cycles_bundle(
        request_json: str = Form(...),
        model_glb: UploadFile | None = File(default=None),
    ) -> Response:
        try:
            payload = json.loads(request_json)
            req = CyclesRenderRequest.model_validate(payload)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid Cycles request payload: {exc}") from exc

        _require_valid_or_draft(req)
        glb_bytes: bytes | None = None
        if model_glb is not None:
            raw = await model_glb.read()
            if len(raw) > _MAX_GLB_BYTES:
                raise HTTPException(status_code=413, detail="Uploaded model.glb exceeds 120 MB limit.")
            if raw:
                glb_bytes = raw

        spec = build_cycles_scene_spec(req, has_attached_glb=bool(glb_bytes))
        zip_bytes = build_cycles_bundle_zip(spec, glb_bytes=glb_bytes)
        filename = f"{_safe_stem(req.model.project.id)}_cycles_{req.mode}.zip"
        return Response(
            content=zip_bytes,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @router.post("/jobs", response_model=CyclesJobRecord)
    async def start_cycles_job(
        request_json: str = Form(...),
        model_glb: UploadFile | None = File(default=None),
    ) -> CyclesJobRecord:
        try:
            payload = json.loads(request_json)
            req = CyclesRenderRequest.model_validate(payload)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid Cycles request payload: {exc}") from exc

        _require_valid_or_draft(req)
        caps = detect_cycles_capabilities()
        if not caps.blender_installed:
            raise HTTPException(status_code=503, detail=caps.install_hint)

        glb_bytes: bytes | None = None
        if model_glb is not None:
            raw = await model_glb.read()
            if len(raw) > _MAX_GLB_BYTES:
                raise HTTPException(status_code=413, detail="Uploaded model.glb exceeds 120 MB limit.")
            if raw:
                glb_bytes = raw

        spec = build_cycles_scene_spec(req, has_attached_glb=bool(glb_bytes))
        try:
            return manager.submit(spec, glb_bytes=glb_bytes)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @router.get("/jobs", response_model=list[CyclesJobRecord])
    def list_cycles_jobs() -> list[CyclesJobRecord]:
        return manager.list_jobs()

    @router.get("/jobs/{job_id}", response_model=CyclesJobRecord)
    def get_cycles_job(job_id: str) -> CyclesJobRecord:
        job = manager.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail=f"Cycles job '{job_id}' not found.")
        return job

    @router.delete("/jobs/{job_id}", response_model=CyclesJobRecord)
    def cancel_cycles_job(job_id: str) -> CyclesJobRecord:
        job = manager.cancel_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail=f"Cycles job '{job_id}' not found.")
        return job

    @router.get("/jobs/{job_id}/artifacts/{filename}")
    def download_cycles_artifact(job_id: str, filename: str) -> FileResponse:
        path: Path | None = manager.resolve_artifact_path(job_id, filename)
        if path is None:
            raise HTTPException(status_code=404, detail="Artifact not found.")
        media_type, _ = mimetypes.guess_type(path.name)
        return FileResponse(path, media_type=media_type or "application/octet-stream", filename=path.name)

    return router
