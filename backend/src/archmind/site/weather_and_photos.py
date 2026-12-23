"""Licensed weather wind-rose loader and safe site photo upload storage."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from archmind.models.common import VerificationStatus
from archmind.site.schemas import SitePhoto, WindRecord
from archmind.site.solar import bearing_to_sector

MAX_PHOTO_BYTES = 10 * 1024 * 1024  # 10 MB

ALLOWED_PHOTO_TYPES: dict[str, tuple[str, tuple[bytes, ...]]] = {
    "image/jpeg": (".jpg", (b"\xff\xd8\xff",)),
    "image/png": (".png", (b"\x89PNG\r\n\x1a\n",)),
    "image/webp": (".webp", (b"RIFF",)),
}


def load_wind_json(path: str | Path) -> WindRecord:
    """Load a prevailing wind record from a licensed weather JSON file."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    record = WindRecord.model_validate(data)
    # Never treat incomplete/unlicensed wind entries as VERIFIED.
    if record.status == VerificationStatus.VERIFIED:
        if (
            record.prevailing_from_deg is None
            or record.effective_date is None
            or "unverified" in record.source.lower()
            or "unspecified" in record.license.lower()
        ):
            raise ValueError(
                "VERIFIED wind record must include prevailing_from_deg, effective_date, source, and license."
            )
    if record.prevailing_from_deg is not None and not record.prevailing_sector:
        record.prevailing_sector = bearing_to_sector(record.prevailing_from_deg)
    return record


class SitePhotoStore:
    """Safe local disk store for validated site photos (no path traversal, magic-byte check, persistent index)."""

    def __init__(self, upload_dir: str | Path) -> None:
        self.upload_dir = Path(upload_dir)
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self._index_path = self.upload_dir / "index.json"
        self._meta: dict[str, tuple[SitePhoto, Path]] = {}
        self._load_index()

    def _load_index(self) -> None:
        if not self._index_path.exists():
            return
        try:
            raw = json.loads(self._index_path.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                return
            for entry in raw:
                rec = SitePhoto.model_validate(entry["meta"])
                path = Path(entry["path"])
                if path.exists():
                    self._meta[rec.id] = (rec, path)
        except Exception:
            self._meta = {}

    def _save_index(self) -> None:
        payload = [
            {"meta": rec.model_dump(mode="json"), "path": str(path)}
            for rec, path in self._meta.values()
        ]
        self._index_path.write_text(json.dumps(payload), encoding="utf-8")

    def save_photo(
        self,
        original_filename: str,
        content_type: str,
        data: bytes,
        caption: str | None = None,
    ) -> SitePhoto:
        if content_type not in ALLOWED_PHOTO_TYPES:
            raise ValueError(
                f"Unsupported photo content_type '{content_type}'. Allowed: {sorted(ALLOWED_PHOTO_TYPES)}."
            )
        if len(data) == 0:
            raise ValueError("Uploaded photo is empty.")
        if len(data) > MAX_PHOTO_BYTES:
            raise ValueError(f"Uploaded photo exceeds maximum size ({MAX_PHOTO_BYTES} bytes).")

        ext, magics = ALLOWED_PHOTO_TYPES[content_type]
        if not any(data.startswith(m) for m in magics):
            raise ValueError(f"File bytes do not match declared content_type '{content_type}'.")
        if content_type == "image/webp" and data[8:12] != b"WEBP":
            raise ValueError("Invalid WebP signature.")

        photo_id = uuid4().hex[:12]
        safe_name = Path(original_filename or f"site{ext}").name[:120]
        target = self.upload_dir / f"{photo_id}{ext}"
        target.write_bytes(data)

        record = SitePhoto(
            id=photo_id,
            filename=safe_name,
            content_type=content_type,  # type: ignore[arg-type]
            size_bytes=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
            caption=caption,
            uploaded_at=datetime.now(timezone.utc),
        )
        self._meta[photo_id] = (record, target)
        self._save_index()
        return record

    def list_photos(self) -> list[SitePhoto]:
        return [rec for rec, _ in self._meta.values()]

    def get_photo(self, photo_id: str) -> tuple[SitePhoto, Path] | None:
        return self._meta.get(photo_id)

    def delete_photo(self, photo_id: str) -> bool:
        hit = self._meta.pop(photo_id, None)
        if hit is None:
            return False
        _, path = hit
        path.unlink(missing_ok=True)
        self._save_index()
        return True
