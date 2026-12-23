"""FastAPI routes for site location, geocoding, sun path, licensed wind, and owner-scoped photo uploads."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import Field

from archmind.models.building import BuildingModel
from archmind.models.common import StrictBaseModel
from archmind.platform import PlatformDB, SESSION_COOKIE_NAME, hash_token, is_session_expired
from archmind.site import (
    LEGAL_BOUNDARY_NOTICE,
    SitePhoto,
    SitePhotoStore,
    SiteSunReport,
    WindRecord,
    compute_site_sun_report,
    load_wind_json,
)
from archmind.site.context import (
    GeocodeCandidate,
    LiveWeatherReport,
    SiteContextReport,
    analyze_overpass_context,
    parse_nominatim_candidates,
    parse_open_meteo_weather,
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


class GeocodeResult(StrictBaseModel):
    query: str
    display_name: str
    latitude_deg: float
    longitude_deg: float
    source: str = "OpenStreetMap Nominatim"
    candidates: list[GeocodeCandidate] = Field(default_factory=list)


def create_site_router(
    wind_file: Path = DEFAULT_WIND_FILE,
    upload_dir: Path = DEFAULT_UPLOAD_DIR,
    db: PlatformDB | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/site", tags=["site"])

    def _require_owner_id(request: Request) -> str:
        if db is None:
            raise HTTPException(status_code=503, detail="Auth database not configured.")
        auth = request.headers.get("authorization", "")
        raw = auth[7:].strip() if auth.lower().startswith("bearer ") else request.cookies.get(SESSION_COOKIE_NAME)
        if not raw:
            raise HTTPException(status_code=401, detail="Sign in to access private site photos.")
        sess = db.get_session(hash_token(raw))
        if not sess or is_session_expired(sess["expires_at"]):
            raise HTTPException(status_code=401, detail="Session expired or invalid.")
        return str(sess["user_id"])

    def _store_for_owner(owner_id: str) -> SitePhotoStore:
        safe_owner = "".join(c for c in owner_id if c.isalnum() or c in ("_", "-"))
        return SitePhotoStore(upload_dir / f"user_{safe_owner}")

    @router.get("/wind", response_model=WindRecord)
    def get_wind() -> WindRecord:
        return load_wind_json(wind_file)

    @router.get("/geocode", response_model=GeocodeResult)
    def geocode_place(q: str = Query(..., min_length=2, max_length=200)) -> GeocodeResult:
        """Geocode a property or city via OpenStreetMap Nominatim (returns up to 5 real matches)."""
        query = q.strip()
        url = f"https://nominatim.openstreetmap.org/search?{urllib.parse.urlencode({'q': query, 'format': 'json', 'limit': 5})}"
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "ArchMindAI/0.1 (architectural-concept-studio)"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                rows = json.loads(resp.read().decode("utf-8"))
        except urllib.error.URLError as exc:
            raise HTTPException(
                status_code=502,
                detail=f"Geocoding service unreachable: {exc}",
            ) from exc
        candidates = parse_nominatim_candidates(rows if isinstance(rows, list) else [])
        if not candidates:
            raise HTTPException(status_code=404, detail=f"No coordinates found for '{query}'.")
        top = candidates[0]
        return GeocodeResult(
            query=query,
            display_name=top.display_name or query,
            latitude_deg=top.latitude_deg,
            longitude_deg=top.longitude_deg,
            candidates=candidates,
        )

    @router.get("/context", response_model=SiteContextReport)
    def get_site_context(
        lat: float = Query(..., ge=-90.0, le=90.0),
        lon: float = Query(..., ge=-180.0, le=180.0),
        radius_m: int = Query(default=80, ge=25, le=200),
    ) -> SiteContextReport:
        """Fetch real nearby building footprints & roads from OpenStreetMap Overpass API."""
        overpass_ql = (
            f"[out:json][timeout:12];"
            f"("
            f'way["building"](around:{radius_m},{lat},{lon});'
            f'way["highway"](around:{radius_m},{lat},{lon});'
            f");"
            f"out geom;"
        )
        url = "https://overpass-api.de/api/interpreter"
        data = urllib.parse.urlencode({"data": overpass_ql}).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={
                "User-Agent": "ArchMindAI/0.1 (architectural-concept-studio)",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.URLError as exc:
            raise HTTPException(
                status_code=502,
                detail=f"Overpass context service unreachable: {exc}",
            ) from exc
        return analyze_overpass_context(lat, lon, radius_m, payload)

    @router.get("/weather", response_model=LiveWeatherReport)
    def get_site_weather(
        lat: float = Query(..., ge=-90.0, le=90.0),
        lon: float = Query(..., ge=-180.0, le=180.0),
    ) -> LiveWeatherReport:
        """Fetch site elevation, 7-day wind direction/speed & temperature from Open-Meteo (CC BY 4.0)."""
        qs = urllib.parse.urlencode(
            {
                "latitude": f"{lat:.5f}",
                "longitude": f"{lon:.5f}",
                "hourly": "temperature_2m,wind_speed_10m,wind_direction_10m",
                "forecast_days": 7,
                "timezone": "auto",
            }
        )
        url = f"https://api.open-meteo.com/v1/forecast?{qs}"
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "ArchMindAI/0.1 (architectural-concept-studio)"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.URLError as exc:
            raise HTTPException(
                status_code=502,
                detail=f"Open-Meteo weather service unreachable: {exc}",
            ) from exc
        return parse_open_meteo_weather(lat, lon, payload)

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
        request: Request,
        file: UploadFile = File(...),
        caption: str | None = Form(default=None),
    ) -> SitePhoto:
        owner_id = _require_owner_id(request)
        store = _store_for_owner(owner_id)
        data = await file.read()
        try:
            return store.save_photo(
                original_filename=file.filename or "site_photo",
                content_type=file.content_type or "",
                data=data,
                caption=caption,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/photos", response_model=list[SitePhoto])
    def list_photos(request: Request) -> list[SitePhoto]:
        owner_id = _require_owner_id(request)
        return _store_for_owner(owner_id).list_photos()

    @router.get("/photos/{photo_id}")
    def get_photo(photo_id: str, request: Request) -> FileResponse:
        owner_id = _require_owner_id(request)
        hit = _store_for_owner(owner_id).get_photo(photo_id)
        if hit is None:
            raise HTTPException(status_code=404, detail=f"Photo '{photo_id}' not found.")
        meta, path = hit
        return FileResponse(path, media_type=meta.content_type, filename=meta.filename)

    @router.delete("/photos/{photo_id}")
    def delete_photo(photo_id: str, request: Request) -> dict[str, object]:
        owner_id = _require_owner_id(request)
        ok = _store_for_owner(owner_id).delete_photo(photo_id)
        if not ok:
            raise HTTPException(status_code=404, detail=f"Photo '{photo_id}' not found.")
        return {"deleted": True, "photo_id": photo_id}

    return router
