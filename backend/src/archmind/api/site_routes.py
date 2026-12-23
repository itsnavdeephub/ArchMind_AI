"""FastAPI routes for site location, sun path per room, licensed wind, and photo uploads."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import Field

from archmind.models.building import BuildingModel
from archmind.models.common import StrictBaseModel
from archmind.site import (
    LEGAL_BOUNDARY_NOTICE,
    SitePhoto,
    SitePhotoStore,
    SiteSunReport,
    WindRecord,
    compute_site_sun_report,
    load_wind_json,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_WIND_FILE = REPO_ROOT / "data" / "weather" / "wind_template_unverified.json"
DEFAULT_UPLOAD_DIR = REPO_ROOT / "data" / "site_uploads"


class SunPathRequest(StrictBaseModel):
    model: BuildingModel
    latitude_deg: float = Field(ge=-90.0, le=90.0)
    longitude_deg: float = Field(ge=-180.0, le=180.0)
    timezone_offset_hours: float = Field(default=0.0, ge=-12.0, le=14.0)
    target_date: date


def create_site_router(
    wind_file: Path = DEFAULT_WIND_FILE,
    upload_dir: Path = DEFAULT_UPLOAD_DIR,
) -> APIRouter:
    router = APIRouter(prefix="/api/site", tags=["site"])
    photo_store = SitePhotoStore(upload_dir)

    @router.get("/wind", response_model=WindRecord)
    def get_wind() -> WindRecord:
        return load_wind_json(wind_file)

    @router.post("/sun-path", response_model=SiteSunReport)
    def post_sun_path(req: SunPathRequest) -> SiteSunReport:
        wind = load_wind_json(wind_file)
        return compute_site_sun_report(
            model=req.model,
            latitude_deg=req.latitude_deg,
            longitude_deg=req.longitude_deg,
            target_date=req.target_date,
            wind=wind,
            timezone_offset_hours=req.timezone_offset_hours,
        )

    @router.get("/notice")
    def get_legal_notice() -> dict[str, object]:
        return {
            "map_is_legal_boundary": False,
            "notice": LEGAL_BOUNDARY_NOTICE,
        }

    @router.post("/photos", response_model=SitePhoto)
    async def upload_photo(
        file: UploadFile = File(...),
        caption: str | None = Form(default=None),
    ) -> SitePhoto:
        data = await file.read()
        try:
            return photo_store.save_photo(
                original_filename=file.filename or "site_photo",
                content_type=file.content_type or "",
                data=data,
                caption=caption,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/photos", response_model=list[SitePhoto])
    def list_photos() -> list[SitePhoto]:
        return photo_store.list_photos()

    @router.get("/photos/{photo_id}")
    def get_photo(photo_id: str) -> FileResponse:
        hit = photo_store.get_photo(photo_id)
        if hit is None:
            raise HTTPException(status_code=404, detail=f"Photo '{photo_id}' not found.")
        meta, path = hit
        return FileResponse(path, media_type=meta.content_type, filename=meta.filename)

    return router
