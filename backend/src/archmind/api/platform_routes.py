"""Authenticated REST routes for signup/login, saved projects, edits, compare, review, privacy, and PDF reports."""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, Response as RawResponse
from pydantic import Field

from archmind.cost import estimate_cost
from archmind.edits import EditSession
from archmind.export.report_pdf import build_full_report_pdf
from archmind.models import BuildingModel, ReviewStatus
from archmind.models.common import StrictBaseModel
from archmind.platform import (
    PlatformDB,
    SESSION_COOKIE_NAME,
    compare_versions,
    hash_password,
    hash_token,
    is_session_expired,
    new_session_token,
    normalize_email,
    verify_password,
)
from archmind.platform.rate_limit import SlidingWindowRateLimiter, build_default_limiters
from archmind.rules import evaluate_bylaws, load_bylaws_yaml
from archmind.site.weather_and_photos import SitePhotoStore
from archmind.validation import validate_building_model

REPO_ROOT = Path(__file__).resolve().parents[4]
FIXTURES_DIR = REPO_ROOT / "fixtures"
DEFAULT_DB_PATH = Path(os.environ.get("ARCHMIND_DB_PATH", str(REPO_ROOT / "data" / "archmind.sqlite3")))
DEFAULT_UPLOAD_DIR = REPO_ROOT / "data" / "project_photos"
DEFAULT_BYLAWS_YAML = REPO_ROOT / "data" / "bylaws" / "template_unverified.yaml"
DEFAULT_RATES_CSV = REPO_ROOT / "data" / "costs" / "rates_template_unverified.csv"

TEMPLATE_FIXTURES = {
    "compact_1bhk": "compact_1bhk_single_floor.json",
    "family_3bhk": "family_3bhk_two_floor.json",
    "courtyard_l_shape": "courtyard_l_shape_two_floor.json",
}


class SignupRequest(StrictBaseModel):
    email: str = Field(min_length=3, max_length=200)
    display_name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=8, max_length=200)


class LoginRequest(StrictBaseModel):
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=1, max_length=200)


class CreateProjectRequest(StrictBaseModel):
    name: str = Field(min_length=1, max_length=150)
    template_key: Literal["compact_1bhk", "family_3bhk", "courtyard_l_shape"] = "compact_1bhk"
    custom_model: BuildingModel | None = None
    latitude_deg: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude_deg: float | None = Field(default=None, ge=-180.0, le=180.0)
    share_location_exact: bool = False
    retain_photos: bool = True
    brief: dict[str, Any] | None = None


class BriefUpdateRequest(StrictBaseModel):
    brief: dict[str, Any]


class EditVersionRequest(StrictBaseModel):
    edit_text: str = Field(min_length=1, max_length=1000)


class ReviewUpdateRequest(StrictBaseModel):
    review_status: ReviewStatus
    review_note: str | None = Field(default=None, max_length=1000)
    version: int | None = Field(default=None, strict=True, ge=1)


class SaveVersionRequest(StrictBaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=150)
    model: BuildingModel
    summary: str = Field(default="Saved updated revision", min_length=1, max_length=500)
    brief: dict[str, Any] | None = None


class MasterplanSaveRequest(StrictBaseModel):
    id: str | None = None
    name: str = Field(min_length=1, max_length=150)
    development_type: str = Field(min_length=1, max_length=64)
    model: dict[str, Any]
    metrics: dict[str, Any] | None = None


class PrivacyUpdateRequest(StrictBaseModel):
    share_location_exact: bool | None = None
    share_photos_public: bool | None = None
    retain_photos: bool | None = None
    latitude_deg: float | None = Field(default=None, ge=-90.0, le=90.0)
    longitude_deg: float | None = Field(default=None, ge=-180.0, le=180.0)
    clear_location: bool = False


def _client_key(request: Request, suffix: str = "") -> str:
    ip = request.client.host if request.client else "unknown"
    return f"{ip}:{suffix}" if suffix else ip


def _enforce_rate(limiter: SlidingWindowRateLimiter, key: str) -> None:
    allowed, retry_after = limiter.check(key)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )


def _unlink_paths(paths: list[str]) -> None:
    for p in paths:
        try:
            Path(p).unlink(missing_ok=True)
        except OSError:
            pass


def create_platform_router(
    db_path: Path = DEFAULT_DB_PATH,
    upload_dir: Path = DEFAULT_UPLOAD_DIR,
    bylaws_yaml: Path = DEFAULT_BYLAWS_YAML,
    rates_csv: Path = DEFAULT_RATES_CSV,
    limiters: dict[str, SlidingWindowRateLimiter] | None = None,
    db: PlatformDB | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api", tags=["platform"])
    db = db or PlatformDB(db_path)
    photo_store = SitePhotoStore(upload_dir)
    rate_limiters = limiters or build_default_limiters()
    cookie_secure = os.environ.get("ARCHMIND_COOKIE_SECURE", "false").lower() == "true"

    def _extract_raw_token(request: Request) -> str | None:
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
        return request.cookies.get(SESSION_COOKIE_NAME)

    def current_user(request: Request) -> dict:
        _enforce_rate(rate_limiters["general"], _client_key(request, "gen"))
        raw = _extract_raw_token(request)
        if not raw:
            raise HTTPException(status_code=401, detail="Authentication required.")
        sess = db.get_session(hash_token(raw))
        if not sess or is_session_expired(sess["expires_at"]):
            if sess:
                db.delete_session(sess["token_hash"])
            raise HTTPException(status_code=401, detail="Session expired or invalid.")
        user = db.get_user_by_id(sess["user_id"])
        if not user:
            raise HTTPException(status_code=401, detail="User not found.")
        return user

    def owned_project(project_id: str, user: dict) -> dict:
        proj = db.get_project(project_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found.")
        if proj["owner_id"] != user["id"]:
            raise HTTPException(status_code=403, detail="Access denied.")
        return proj

    def _evaluate_artifacts(model: BuildingModel) -> tuple[dict, dict]:
        ruleset = load_bylaws_yaml(bylaws_yaml)
        rr = evaluate_bylaws(model, ruleset).model_dump(mode="json")
        ce = estimate_cost(model, rates_csv).model_dump(mode="json")
        return rr, ce

    # --- Auth ---

    @router.post("/auth/signup")
    def signup(req: SignupRequest, request: Request, response: Response) -> dict:
        _enforce_rate(rate_limiters["auth"], _client_key(request, "auth"))
        email = normalize_email(req.email)
        if "@" not in email or "." not in email.split("@", 1)[-1]:
            raise HTTPException(status_code=400, detail="Enter a valid email address.")
        if db.get_user_by_email(email) is not None:
            raise HTTPException(status_code=409, detail="An account with this email already exists.")
        user = db.create_user(email=email, display_name=req.display_name.strip(), password_hash=hash_password(req.password))
        raw, thash, exp = new_session_token()
        db.create_session(thash, user["id"], exp)
        response.set_cookie(
            SESSION_COOKIE_NAME, raw, httponly=True, samesite="lax", secure=cookie_secure, max_age=7 * 24 * 3600
        )
        return {"user": user, "token": raw}

    @router.post("/auth/login")
    def login(req: LoginRequest, request: Request, response: Response) -> dict:
        _enforce_rate(rate_limiters["auth"], _client_key(request, "auth"))
        email = normalize_email(req.email)
        user_row = db.get_user_by_email(email)
        if not user_row or not verify_password(req.password, user_row["password_hash"]):
            raise HTTPException(status_code=401, detail="Invalid email or password.")
        raw, thash, exp = new_session_token()
        db.create_session(thash, user_row["id"], exp)
        response.set_cookie(
            SESSION_COOKIE_NAME, raw, httponly=True, samesite="lax", secure=cookie_secure, max_age=7 * 24 * 3600
        )
        public_user = {k: user_row[k] for k in ("id", "email", "display_name", "role", "created_at")}
        return {"user": public_user, "token": raw}

    @router.post("/auth/logout")
    def logout(request: Request, response: Response) -> dict:
        raw = _extract_raw_token(request)
        if raw:
            db.delete_session(hash_token(raw))
        response.delete_cookie(SESSION_COOKIE_NAME)
        return {"ok": True}

    @router.get("/auth/me")
    def me(user: dict = Depends(current_user)) -> dict:
        return {"user": user}

    # --- Saved Projects, Versions, Comparison, Review, Privacy ---

    @router.get("/projects")
    def list_projects(user: dict = Depends(current_user)) -> list[dict]:
        return db.list_projects_for_owner(user["id"])

    @router.post("/projects")
    def create_project(req: CreateProjectRequest, user: dict = Depends(current_user)) -> dict:
        if req.custom_model is not None:
            model = req.custom_model
        else:
            fname = TEMPLATE_FIXTURES[req.template_key]
            model = BuildingModel.model_validate_json((FIXTURES_DIR / fname).read_text(encoding="utf-8"))
        model = model.model_copy(
            update={
                "project": model.project.model_copy(
                    update={"name": req.name.strip(), "updated_at": datetime.now(timezone.utc)}
                )
            }
        )
        rr, ce = _evaluate_artifacts(model)
        return db.create_project(
            owner_id=user["id"],
            name=req.name.strip(),
            model_dict=model.model_dump(mode="json"),
            rule_report_dict=rr,
            cost_estimate_dict=ce,
            author=user["email"],
            latitude_deg=req.latitude_deg,
            longitude_deg=req.longitude_deg,
            share_location_exact=req.share_location_exact,
            retain_photos=req.retain_photos,
            brief_dict=req.brief,
        )

    @router.patch("/projects/{project_id}/brief")
    def update_project_brief(
        project_id: str,
        req: BriefUpdateRequest,
        user: dict = Depends(current_user),
    ) -> dict:
        owned_project(project_id, user)
        return {"project": db.update_brief(project_id, req.brief)}

    @router.get("/projects/{project_id}")
    def get_project_detail(project_id: str, user: dict = Depends(current_user)) -> dict:
        proj = owned_project(project_id, user)
        versions = db.list_versions(project_id)
        latest = db.get_version(project_id, proj["latest_version"])
        photos = db.list_photos(project_id)
        return {
            "project": proj,
            "versions": versions,
            "latest": latest,
            "photos": photos,
        }

    @router.delete("/projects/{project_id}")
    def delete_project(project_id: str, user: dict = Depends(current_user)) -> dict:
        owned_project(project_id, user)
        paths = db.delete_project(project_id)
        _unlink_paths(paths)
        return {"deleted": True, "project_id": project_id, "photos_deleted": len(paths)}

    @router.get("/projects/{project_id}/versions/{version}")
    def get_project_version(project_id: str, version: int, user: dict = Depends(current_user)) -> dict:
        owned_project(project_id, user)
        v = db.get_version(project_id, version)
        if not v:
            raise HTTPException(status_code=404, detail=f"Version {version} not found.")
        return v

    @router.post("/projects/{project_id}/versions")
    def save_project_version(
        project_id: str,
        req: SaveVersionRequest,
        user: dict = Depends(current_user),
    ) -> dict:
        proj = owned_project(project_id, user)
        if req.name or req.brief is not None:
            db.update_project_meta(project_id, (req.name or proj["name"]).strip(), req.brief)
        rr, ce = _evaluate_artifacts(req.model)
        saved = db.add_version(
            project_id=project_id,
            parent_version=proj["latest_version"],
            author=user["email"],
            summary=req.summary,
            model_dict=req.model.model_dump(mode="json"),
            rule_report_dict=rr,
            cost_estimate_dict=ce,
        )
        return {"project": db.get_project(project_id), "version": saved}

    @router.post("/projects/{project_id}/undo")
    def undo_project_version(
        project_id: str,
        user: dict = Depends(current_user),
    ) -> dict:
        owned_project(project_id, user)
        restored = db.pop_latest_version(project_id)
        if restored is None:
            raise HTTPException(status_code=409, detail="Already at the first saved version; nothing to undo.")
        return {"project": db.get_project(project_id), "version": restored}

    @router.post("/projects/{project_id}/versions/edit")
    def edit_project_version(
        project_id: str,
        req: EditVersionRequest,
        request: Request,
        user: dict = Depends(current_user),
    ) -> dict:
        _enforce_rate(rate_limiters["heavy"], _client_key(request, f"edit:{user['id']}"))
        proj = owned_project(project_id, user)
        latest = db.get_version(project_id, proj["latest_version"])
        assert latest is not None
        base_model = BuildingModel.model_validate(latest["model"])
        ruleset = load_bylaws_yaml(bylaws_yaml)
        session = EditSession(base_model, ruleset=ruleset, rates_csv_path=rates_csv)
        outcome = session.apply_text(req.edit_text)

        saved_version = None
        if outcome.status == "applied":
            saved_version = db.add_version(
                project_id=project_id,
                parent_version=proj["latest_version"],
                author=user["email"],
                summary=outcome.message,
                model_dict=session.model.model_dump(mode="json"),
                rule_report_dict=outcome.rule_report.model_dump(mode="json") if outcome.rule_report else None,
                cost_estimate_dict=outcome.cost_estimate.model_dump(mode="json") if outcome.cost_estimate else None,
            )
        return {
            "outcome": outcome.model_dump(mode="json"),
            "saved_version": saved_version["version"] if saved_version else None,
        }

    @router.get("/projects/{project_id}/compare")
    def compare_project_versions(
        project_id: str,
        from_v: int,
        to_v: int,
        user: dict = Depends(current_user),
    ) -> dict:
        owned_project(project_id, user)
        v1 = db.get_version(project_id, from_v)
        v2 = db.get_version(project_id, to_v)
        if not v1 or not v2:
            raise HTTPException(status_code=404, detail="Requested version(s) not found.")
        return compare_versions(v1, v2)

    @router.post("/projects/{project_id}/review")
    def update_review(
        project_id: str,
        req: ReviewUpdateRequest,
        user: dict = Depends(current_user),
    ) -> dict:
        owned_project(project_id, user)
        updated = db.update_review_status(
            project_id=project_id,
            review_status=req.review_status.value,
            review_note=req.review_note,
            reviewer_email=user["email"],
            version=req.version,
        )
        return {"project": updated}

    # --- Persistent Campus / Housing Society Masterplans ---

    @router.get("/masterplans")
    def list_masterplans(user: dict = Depends(current_user)) -> list[dict]:
        return db.list_masterplans_for_owner(user["id"])

    @router.post("/masterplans")
    def save_masterplan(req: MasterplanSaveRequest, user: dict = Depends(current_user)) -> dict:
        return db.upsert_masterplan(
            owner_id=user["id"],
            masterplan_id=req.id,
            name=req.name.strip(),
            development_type=req.development_type,
            model_dict=req.model,
            metrics_dict=req.metrics,
        )

    @router.get("/masterplans/{masterplan_id}")
    def get_masterplan(masterplan_id: str, user: dict = Depends(current_user)) -> dict:
        mp = db.get_masterplan(masterplan_id)
        if not mp:
            raise HTTPException(status_code=404, detail="Masterplan not found.")
        if mp["owner_id"] != user["id"]:
            raise HTTPException(status_code=403, detail="Access denied.")
        return mp

    @router.delete("/masterplans/{masterplan_id}")
    def delete_masterplan(masterplan_id: str, user: dict = Depends(current_user)) -> dict:
        mp = db.get_masterplan(masterplan_id)
        if not mp:
            raise HTTPException(status_code=404, detail="Masterplan not found.")
        if mp["owner_id"] != user["id"]:
            raise HTTPException(status_code=403, detail="Access denied.")
        db.delete_masterplan(masterplan_id)
        return {"deleted": True, "id": masterplan_id}

    @router.patch("/projects/{project_id}/privacy")
    def update_privacy(
        project_id: str,
        req: PrivacyUpdateRequest,
        user: dict = Depends(current_user),
    ) -> dict:
        owned_project(project_id, user)
        updated, deleted_paths = db.update_privacy(
            project_id,
            share_location_exact=req.share_location_exact,
            share_photos_public=req.share_photos_public,
            retain_photos=req.retain_photos,
            latitude_deg=req.latitude_deg,
            longitude_deg=req.longitude_deg,
            clear_location=req.clear_location,
        )
        _unlink_paths(deleted_paths)
        return {"project": updated, "photos_purged": len(deleted_paths)}

    @router.post("/projects/{project_id}/photos")
    async def upload_project_photo(
        project_id: str,
        file: UploadFile = File(...),
        caption: str | None = Form(default=None),
        user: dict = Depends(current_user),
    ) -> dict:
        proj = owned_project(project_id, user)
        if not proj["privacy"]["retain_photos"]:
            raise HTTPException(
                status_code=400,
                detail="Photo retention is disabled by project privacy settings.",
            )
        data = await file.read()
        try:
            saved = photo_store.save_photo(
                original_filename=file.filename or "photo",
                content_type=file.content_type or "",
                data=data,
                caption=caption,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        _, stored_path = photo_store.get_photo(saved.id)  # type: ignore[misc]
        return db.add_photo(
            photo_id=saved.id,
            project_id=project_id,
            owner_id=user["id"],
            filename=saved.filename,
            content_type=saved.content_type,
            size_bytes=saved.size_bytes,
            sha256=saved.sha256,
            caption=caption,
            storage_path=str(stored_path),
        )

    @router.get("/projects/{project_id}/photos/{photo_id}")
    def download_project_photo(
        project_id: str,
        photo_id: str,
        user: dict = Depends(current_user),
    ) -> FileResponse:
        owned_project(project_id, user)
        row = db.get_photo(project_id, photo_id)
        if not row or not Path(row["storage_path"]).exists():
            raise HTTPException(status_code=404, detail="Photo not found.")
        return FileResponse(row["storage_path"], media_type=row["content_type"], filename=row["filename"])

    @router.delete("/projects/{project_id}/photos/{photo_id}")
    def delete_project_photo(
        project_id: str,
        photo_id: str,
        user: dict = Depends(current_user),
    ) -> dict:
        owned_project(project_id, user)
        path = db.delete_photo(project_id, photo_id)
        if not path:
            raise HTTPException(status_code=404, detail="Photo not found.")
        _unlink_paths([path])
        return {"deleted": True, "photo_id": photo_id}

    @router.get("/projects/{project_id}/report.pdf")
    def download_report_pdf(
        project_id: str,
        request: Request,
        version: int | None = None,
        user: dict = Depends(current_user),
    ) -> RawResponse:
        _enforce_rate(rate_limiters["heavy"], _client_key(request, f"pdf:{user['id']}"))
        proj = owned_project(project_id, user)
        target_v = version or proj["latest_version"]
        vdata = db.get_version(project_id, target_v)
        if not vdata:
            raise HTTPException(status_code=404, detail=f"Version {target_v} not found.")
        model = BuildingModel.model_validate(vdata["model"])
        val_res = validate_building_model(model)
        if not val_res.is_valid:
            raise HTTPException(
                status_code=422,
                detail={
                    "message": f"Cannot export invalid design ({len(val_res.issues)} validation issue(s)).",
                    "issues": [i.model_dump(mode="json") for i in val_res.issues],
                },
            )
        from archmind.cost.schemas import CostEstimate
        from archmind.rules.schemas import RuleEvaluationReport

        rr = RuleEvaluationReport.model_validate(vdata["rule_report"]) if vdata.get("rule_report") else None
        ce = CostEstimate.model_validate(vdata["cost_estimate"]) if vdata.get("cost_estimate") else None
        loc_info = {
            "latitude_deg": proj["latitude_deg"],
            "longitude_deg": proj["longitude_deg"],
            "precision": proj["privacy"]["location_precision"],
        }
        pdf_bytes = build_full_report_pdf(
            model=model,
            version=target_v,
            review_status=vdata.get("review_status") or "draft",
            review_note=vdata.get("review_note"),
            reviewer_email=vdata.get("reviewer_email"),
            rule_report=rr,
            cost_estimate=ce,
            location_info=loc_info,
        )
        ascii_fname = re.sub(r"[^A-Za-z0-9._-]+", "_", f"{project_id}_v{target_v}_report.pdf")
        return RawResponse(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f"attachment; filename=\"{ascii_fname}\"; filename*=UTF-8''{quote(f'{project_id}_v{target_v}_report.pdf')}",
                "X-Content-Type-Options": "nosniff",
            },
        )

    return router
