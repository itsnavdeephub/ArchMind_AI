"""Durable SQLite persistence layer for users, sessions, saved projects, versions, and photos.

Schema mirrors the planned PostgreSQL tables (see deploy/docker-compose.yml for Postgres
production deployment). All timestamps are UTC ISO-8601 strings; building models remain
canonical JSON documents in millimetres.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Any
from uuid import uuid4

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT UNIQUE NOT NULL,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'owner',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    name TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'draft',
    review_note TEXT,
    reviewer_email TEXT,
    reviewed_at TEXT,
    share_location_exact INTEGER NOT NULL DEFAULT 0,
    share_photos_public INTEGER NOT NULL DEFAULT 0,
    retain_photos INTEGER NOT NULL DEFAULT 1,
    latitude_deg REAL,
    longitude_deg REAL,
    brief_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (owner_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS project_versions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    parent_version INTEGER,
    author TEXT NOT NULL,
    summary TEXT NOT NULL,
    model_json TEXT NOT NULL,
    rule_report_json TEXT,
    cost_estimate_json TEXT,
    review_status TEXT NOT NULL DEFAULT 'draft',
    review_note TEXT,
    reviewer_email TEXT,
    reviewed_at TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(project_id, version),
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS masterplans (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    name TEXT NOT NULL,
    development_type TEXT NOT NULL,
    model_json TEXT NOT NULL,
    metrics_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (owner_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS project_photos (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    filename TEXT NOT NULL,
    content_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    caption TEXT,
    storage_path TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
);
"""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def blur_coords(
    lat: float | None,
    lon: float | None,
    exact: bool,
) -> tuple[float | None, float | None]:
    """Redact exact coordinates to ~1.1 km grid (0.01 deg) unless share_location_exact is True."""
    if lat is None or lon is None:
        return (None, None)
    if exact:
        return (lat, lon)
    return (round(lat, 2), round(lon, 2))


class PlatformDB:
    """Thread-safe SQLite repository with strict foreign keys and parameterized queries."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON;")
        self._conn.execute("PRAGMA journal_mode = WAL;")
        self._conn.executescript(SCHEMA_SQL)
        # Safe in-place migrations for existing SQLite databases.
        cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(projects)").fetchall()}
        if "brief_json" not in cols:
            self._conn.execute("ALTER TABLE projects ADD COLUMN brief_json TEXT")
        vcols = {r["name"] for r in self._conn.execute("PRAGMA table_info(project_versions)").fetchall()}
        for col_name, col_def in (
            ("review_status", "TEXT NOT NULL DEFAULT 'draft'"),
            ("review_note", "TEXT"),
            ("reviewer_email", "TEXT"),
            ("reviewed_at", "TEXT"),
        ):
            if col_name not in vcols:
                self._conn.execute(f"ALTER TABLE project_versions ADD COLUMN {col_name} {col_def}")
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # --- Users & Sessions ---

    def create_user(self, email: str, display_name: str, password_hash: str, role: str = "owner") -> dict[str, Any]:
        uid = uuid4().hex[:12]
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                "INSERT INTO users (id, email, display_name, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (uid, email, display_name, password_hash, role, now),
            )
            self._conn.commit()
        return {"id": uid, "email": email, "display_name": display_name, "role": role, "created_at": now}

    def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        return dict(row) if row else None

    def get_user_by_id(self, user_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT id, email, display_name, role, created_at FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
        return dict(row) if row else None

    def create_session(self, token_hash: str, user_id: str, expires_at_iso: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO sessions (token_hash, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
                (token_hash, user_id, expires_at_iso, utc_now_iso()),
            )
            self._conn.commit()

    def get_session(self, token_hash: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM sessions WHERE token_hash = ?", (token_hash,)).fetchone()
        return dict(row) if row else None

    def delete_session(self, token_hash: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
            self._conn.commit()

    # --- Projects & Versions ---

    def create_project(
        self,
        owner_id: str,
        name: str,
        model_dict: dict[str, Any],
        rule_report_dict: dict[str, Any] | None,
        cost_estimate_dict: dict[str, Any] | None,
        author: str,
        latitude_deg: float | None = None,
        longitude_deg: float | None = None,
        share_location_exact: bool = False,
        retain_photos: bool = True,
        brief_dict: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        pid = uuid4().hex[:12]
        now = utc_now_iso()
        vid = uuid4().hex[:12]
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO projects (
                    id, owner_id, name, review_status, share_location_exact,
                    share_photos_public, retain_photos, latitude_deg, longitude_deg,
                    brief_json, created_at, updated_at
                ) VALUES (?, ?, ?, 'draft', ?, 0, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pid,
                    owner_id,
                    name,
                    1 if share_location_exact else 0,
                    1 if retain_photos else 0,
                    latitude_deg,
                    longitude_deg,
                    json.dumps(brief_dict) if brief_dict is not None else None,
                    now,
                    now,
                ),
            )
            self._conn.execute(
                """
                INSERT INTO project_versions (
                    id, project_id, version, parent_version, author, summary,
                    model_json, rule_report_json, cost_estimate_json, created_at
                ) VALUES (?, ?, 1, NULL, ?, ?, ?, ?, ?, ?)
                """,
                (
                    vid,
                    pid,
                    author,
                    "Initial saved project version",
                    json.dumps(model_dict),
                    json.dumps(rule_report_dict) if rule_report_dict is not None else None,
                    json.dumps(cost_estimate_dict) if cost_estimate_dict is not None else None,
                    now,
                ),
            )
            self._conn.commit()
        return self.get_project(pid)  # type: ignore[return-value]

    def list_projects_for_owner(self, owner_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT p.*, (SELECT MAX(version) FROM project_versions v WHERE v.project_id = p.id) AS latest_version
                FROM projects p
                WHERE p.owner_id = ?
                ORDER BY p.updated_at DESC
                """,
                (owner_id,),
            ).fetchall()
        return [self._format_project_row(r) for r in rows]

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT p.*, (SELECT MAX(version) FROM project_versions v WHERE v.project_id = p.id) AS latest_version
                FROM projects p
                WHERE p.id = ?
                """,
                (project_id,),
            ).fetchone()
        return self._format_project_row(row) if row else None

    def delete_project(self, project_id: str) -> list[str]:
        """Delete project + cascaded versions/photos and return stored file paths to unlink."""
        with self._lock:
            photo_rows = self._conn.execute(
                "SELECT storage_path FROM project_photos WHERE project_id = ?",
                (project_id,),
            ).fetchall()
            paths = [r["storage_path"] for r in photo_rows]
            self._conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
            self._conn.commit()
        return paths

    def add_version(
        self,
        project_id: str,
        parent_version: int,
        author: str,
        summary: str,
        model_dict: dict[str, Any],
        rule_report_dict: dict[str, Any] | None,
        cost_estimate_dict: dict[str, Any] | None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(version), 0) AS max_v FROM project_versions WHERE project_id = ?",
                (project_id,),
            ).fetchone()
            next_v = int(row["max_v"]) + 1
            vid = uuid4().hex[:12]
            self._conn.execute(
                """
                INSERT INTO project_versions (
                    id, project_id, version, parent_version, author, summary,
                    model_json, rule_report_json, cost_estimate_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    vid,
                    project_id,
                    next_v,
                    parent_version,
                    author,
                    summary,
                    json.dumps(model_dict),
                    json.dumps(rule_report_dict) if rule_report_dict is not None else None,
                    json.dumps(cost_estimate_dict) if cost_estimate_dict is not None else None,
                    now,
                ),
            )
            # Any new geometry revision invalidates prior architect review/approval!
            self._conn.execute(
                """
                UPDATE projects
                SET review_status = 'draft',
                    review_note = NULL,
                    reviewer_email = NULL,
                    reviewed_at = NULL,
                    updated_at = ?
                WHERE id = ?
                """,
                (now, project_id),
            )
            self._conn.commit()
        return self.get_version(project_id, next_v)  # type: ignore[return-value]

    def update_brief(self, project_id: str, brief_dict: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                "UPDATE projects SET brief_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(brief_dict), now, project_id),
            )
            self._conn.commit()
        return self.get_project(project_id)  # type: ignore[return-value]

    def update_project_meta(self, project_id: str, name: str, brief_dict: dict[str, Any] | None = None) -> None:
        now = utc_now_iso()
        with self._lock:
            if brief_dict is not None:
                self._conn.execute(
                    "UPDATE projects SET name = ?, brief_json = ?, updated_at = ? WHERE id = ?",
                    (name, json.dumps(brief_dict), now, project_id),
                )
            else:
                self._conn.execute(
                    "UPDATE projects SET name = ?, updated_at = ? WHERE id = ?",
                    (name, now, project_id),
                )
            self._conn.commit()

    def pop_latest_version(self, project_id: str) -> dict[str, Any] | None:
        """Delete the latest saved version (when >= 2 exist) and restore project review header to the prior version."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT version, review_status, review_note, reviewer_email, reviewed_at FROM project_versions WHERE project_id = ? ORDER BY version DESC LIMIT 2",
                (project_id,),
            ).fetchall()
            if len(rows) < 2:
                return None
            latest_v = int(rows[0]["version"])
            prev = rows[1]
            self._conn.execute("DELETE FROM project_versions WHERE project_id = ? AND version = ?", (project_id, latest_v))
            self._conn.execute(
                """
                UPDATE projects
                SET review_status = ?, review_note = ?, reviewer_email = ?, reviewed_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (prev["review_status"], prev["review_note"], prev["reviewer_email"], prev["reviewed_at"], utc_now_iso(), project_id),
            )
            self._conn.commit()
            prev_v = int(prev["version"])
        return self.get_version(project_id, prev_v)

    def upsert_masterplan(
        self,
        owner_id: str,
        masterplan_id: str | None,
        name: str,
        development_type: str,
        model_dict: dict[str, Any],
        metrics_dict: dict[str, Any] | None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        mid = ""
        with self._lock:
            if masterplan_id:
                existing = self._conn.execute(
                    "SELECT owner_id FROM masterplans WHERE id = ?", (masterplan_id,)
                ).fetchone()
                if existing and existing["owner_id"] == owner_id:
                    self._conn.execute(
                        """
                        UPDATE masterplans
                        SET name = ?, development_type = ?, model_json = ?, metrics_json = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (name, development_type, json.dumps(model_dict), json.dumps(metrics_dict) if metrics_dict is not None else None, now, masterplan_id),
                    )
                    self._conn.commit()
                    mid = masterplan_id
            if not mid:
                mid = uuid4().hex[:12]
                self._conn.execute(
                    """
                    INSERT INTO masterplans (id, owner_id, name, development_type, model_json, metrics_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (mid, owner_id, name, development_type, json.dumps(model_dict), json.dumps(metrics_dict) if metrics_dict is not None else None, now, now),
                )
                self._conn.commit()
        return self.get_masterplan(mid)  # type: ignore[return-value]

    def list_masterplans_for_owner(self, owner_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, owner_id, name, development_type, created_at, updated_at FROM masterplans WHERE owner_id = ? ORDER BY updated_at DESC",
                (owner_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_masterplan(self, masterplan_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM masterplans WHERE id = ?", (masterplan_id,)).fetchone()
        if not row:
            return None
        return {
            "id": row["id"],
            "owner_id": row["owner_id"],
            "name": row["name"],
            "development_type": row["development_type"],
            "model": json.loads(row["model_json"]),
            "metrics": json.loads(row["metrics_json"]) if row["metrics_json"] else None,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def delete_masterplan(self, masterplan_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM masterplans WHERE id = ?", (masterplan_id,))
            self._conn.commit()

    def list_versions(self, project_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT version, parent_version, author, summary, review_status, review_note, reviewer_email, reviewed_at, created_at
                FROM project_versions
                WHERE project_id = ?
                ORDER BY version ASC
                """,
                (project_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_version(self, project_id: str, version: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM project_versions WHERE project_id = ? AND version = ?",
                (project_id, version),
            ).fetchone()
        if not row:
            return None
        return {
            "version": row["version"],
            "parent_version": row["parent_version"],
            "author": row["author"],
            "summary": row["summary"],
            "model": json.loads(row["model_json"]),
            "rule_report": json.loads(row["rule_report_json"]) if row["rule_report_json"] else None,
            "cost_estimate": json.loads(row["cost_estimate_json"]) if row["cost_estimate_json"] else None,
            "review_status": row["review_status"],
            "review_note": row["review_note"],
            "reviewer_email": row["reviewer_email"],
            "reviewed_at": row["reviewed_at"],
            "created_at": row["created_at"],
        }

    def update_review_status(
        self,
        project_id: str,
        review_status: str,
        review_note: str | None,
        reviewer_email: str,
        version: int | None = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(version), 1) AS max_v FROM project_versions WHERE project_id = ?",
                (project_id,),
            ).fetchone()
            max_v = int(row["max_v"])
            target_v = version if version is not None else max_v
            self._conn.execute(
                """
                UPDATE project_versions
                SET review_status = ?, review_note = ?, reviewer_email = ?, reviewed_at = ?
                WHERE project_id = ? AND version = ?
                """,
                (review_status, review_note, reviewer_email, now, project_id, target_v),
            )
            # Only mirror onto the project summary header when reviewing the latest version!
            if target_v == max_v:
                self._conn.execute(
                    """
                    UPDATE projects
                    SET review_status = ?, review_note = ?, reviewer_email = ?, reviewed_at = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (review_status, review_note, reviewer_email, now, now, project_id),
                )
            else:
                self._conn.execute(
                    "UPDATE projects SET updated_at = ? WHERE id = ?",
                    (now, project_id),
                )
            self._conn.commit()
        return self.get_project(project_id)  # type: ignore[return-value]

    def update_privacy(
        self,
        project_id: str,
        *,
        share_location_exact: bool | None = None,
        share_photos_public: bool | None = None,
        retain_photos: bool | None = None,
        latitude_deg: float | None = None,
        longitude_deg: float | None = None,
        clear_location: bool = False,
    ) -> tuple[dict[str, Any], list[str]]:
        deleted_paths: list[str] = []
        now = utc_now_iso()
        with self._lock:
            cur = self._conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
            assert cur is not None
            exact = cur["share_location_exact"] if share_location_exact is None else (1 if share_location_exact else 0)
            pub = cur["share_photos_public"] if share_photos_public is None else (1 if share_photos_public else 0)
            retain = cur["retain_photos"] if retain_photos is None else (1 if retain_photos else 0)
            lat = None if clear_location else (cur["latitude_deg"] if latitude_deg is None else latitude_deg)
            lon = None if clear_location else (cur["longitude_deg"] if longitude_deg is None else longitude_deg)

            self._conn.execute(
                """
                UPDATE projects
                SET share_location_exact = ?, share_photos_public = ?, retain_photos = ?,
                    latitude_deg = ?, longitude_deg = ?, updated_at = ?
                WHERE id = ?
                """,
                (exact, pub, retain, lat, lon, now, project_id),
            )
            if retain == 0:
                rows = self._conn.execute(
                    "SELECT storage_path FROM project_photos WHERE project_id = ?",
                    (project_id,),
                ).fetchall()
                deleted_paths = [r["storage_path"] for r in rows]
                self._conn.execute("DELETE FROM project_photos WHERE project_id = ?", (project_id,))
            self._conn.commit()
        return self.get_project(project_id), deleted_paths  # type: ignore[return-value]

    # --- Photos ---

    def add_photo(
        self,
        photo_id: str,
        project_id: str,
        owner_id: str,
        filename: str,
        content_type: str,
        size_bytes: int,
        sha256: str,
        caption: str | None,
        storage_path: str,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO project_photos (
                    id, project_id, owner_id, filename, content_type,
                    size_bytes, sha256, caption, storage_path, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (photo_id, project_id, owner_id, filename, content_type, size_bytes, sha256, caption, storage_path, now),
            )
            self._conn.commit()
        return {
            "id": photo_id,
            "project_id": project_id,
            "filename": filename,
            "content_type": content_type,
            "size_bytes": size_bytes,
            "sha256": sha256,
            "caption": caption,
            "created_at": now,
        }

    def list_photos(self, project_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, project_id, filename, content_type, size_bytes, sha256, caption, created_at FROM project_photos WHERE project_id = ? ORDER BY created_at DESC",
                (project_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_photo(self, project_id: str, photo_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM project_photos WHERE project_id = ? AND id = ?",
                (project_id, photo_id),
            ).fetchone()
        return dict(row) if row else None

    def delete_photo(self, project_id: str, photo_id: str) -> str | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT storage_path FROM project_photos WHERE project_id = ? AND id = ?",
                (project_id, photo_id),
            ).fetchone()
            if not row:
                return None
            self._conn.execute("DELETE FROM project_photos WHERE id = ?", (photo_id,))
            self._conn.commit()
            return str(row["storage_path"])

    @staticmethod
    def _format_project_row(row: sqlite3.Row) -> dict[str, Any]:
        exact = bool(row["share_location_exact"])
        disp_lat, disp_lon = blur_coords(row["latitude_deg"], row["longitude_deg"], exact)
        return {
            "id": row["id"],
            "owner_id": row["owner_id"],
            "name": row["name"],
            "review_status": row["review_status"],
            "review_note": row["review_note"],
            "reviewer_email": row["reviewer_email"],
            "reviewed_at": row["reviewed_at"],
            "latest_version": row["latest_version"] or 1,
            "privacy": {
                "share_location_exact": exact,
                "share_photos_public": bool(row["share_photos_public"]),
                "retain_photos": bool(row["retain_photos"]),
                "location_precision": "exact" if exact else "blurred_1km",
            },
            "latitude_deg": disp_lat,
            "longitude_deg": disp_lon,
            "brief": json.loads(row["brief_json"]) if row["brief_json"] else None,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
