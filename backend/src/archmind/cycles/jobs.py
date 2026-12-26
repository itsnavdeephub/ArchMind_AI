"""Thread-safe headless Blender Cycles subprocess job manager and ffmpeg MP4 assembler."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from archmind.cycles.blender_script import render_cycles_script_source
from archmind.cycles.detector import resolve_blender_binary
from archmind.cycles.schemas import CyclesJobRecord, CyclesSceneSpec

_PROGRESS_RE = re.compile(r"ARCHMIND_PROGRESS\s+(\d+(?:\.\d+)?)")
_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def encode_frames_to_mp4(
    frames_dir: Path,
    output_mp4: Path,
    fps: int = 24,
    pattern: str = "frame_%04d.png",
) -> Path:
    """Assemble numbered PNG frames into a web-ready H.264 yuv420p MP4 using ffmpeg."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg is not installed on this system.")
    if not frames_dir.is_dir():
        raise FileNotFoundError(f"Frames directory does not exist: {frames_dir}")

    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg,
        "-y",
        "-framerate",
        str(max(12, min(60, fps))),
        "-i",
        str(frames_dir / pattern),
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        "18",
        "-movflags",
        "+faststart",
        str(output_mp4),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg encoding failed ({proc.returncode}): {proc.stderr[-500:]}")
    return output_mp4


class CyclesJobManager:
    """Manages local headless Blender Cycles subprocess jobs safely with bounded concurrency."""

    def __init__(
        self,
        jobs_root: Path | None = None,
        blender_path_override: str | None = None,
        max_jobs_kept: int = 50,
    ) -> None:
        self._jobs_root = jobs_root or Path(
            os.environ.get("ARCHMIND_CYCLES_OUTPUT_DIR", "data/cycles_jobs")
        )
        self._blender_override = blender_path_override
        self._max_jobs_kept = max_jobs_kept
        self._lock = threading.Lock()
        self._jobs: dict[str, CyclesJobRecord] = {}
        self._procs: dict[str, subprocess.Popen[str]] = {}

    def submit(
        self,
        spec: CyclesSceneSpec,
        glb_bytes: bytes | None = None,
    ) -> CyclesJobRecord:
        blender_bin = resolve_blender_binary(self._blender_override)
        if not blender_bin:
            raise RuntimeError(
                "Blender is not installed on this server. Download the Cycles Bundle (.zip) "
                "or set ARCHMIND_BLENDER_PATH to a valid Blender 3.6+/4.x executable."
            )

        job_id = f"cyc_{uuid4().hex[:12]}"
        job_dir = self._jobs_root / job_id
        out_dir = job_dir / "out"
        out_dir.mkdir(parents=True, exist_ok=True)

        effective_spec = spec.model_copy(
            update={
                "has_attached_glb": bool(glb_bytes),
                "glb_filename": "model.glb" if glb_bytes else None,
            }
        )
        if glb_bytes:
            (job_dir / "model.glb").write_bytes(glb_bytes)
        (job_dir / "scene_spec.json").write_text(
            effective_spec.model_dump_json(indent=2),
            encoding="utf-8",
        )
        script_path = job_dir / "render_cycles.py"
        script_path.write_text(render_cycles_script_source(), encoding="utf-8")

        cmd = [
            blender_bin,
            "--background",
            "--python",
            str(script_path),
            "--",
            "--scene",
            str(job_dir / "scene_spec.json"),
            "--out",
            str(out_dir),
        ]
        now = datetime.now(timezone.utc)
        record = CyclesJobRecord(
            job_id=job_id,
            project_id=effective_spec.project_id,
            mode=effective_spec.mode,
            status="queued",
            created_at=now,
            updated_at=now,
            progress_pct=0.0,
            command_preview=" ".join(cmd),
        )
        with self._lock:
            self._jobs[job_id] = record
            self._prune_old_locked()

        worker = threading.Thread(
            target=self._run_job,
            args=(job_id, cmd, out_dir),
            daemon=True,
        )
        worker.start()
        return record

    def _run_job(self, job_id: str, cmd: list[str], out_dir: Path) -> None:
        self._update(job_id, status="running", progress_pct=2.0)
        lines: list[str] = []
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            with self._lock:
                self._procs[job_id] = proc
            assert proc.stdout is not None
            for raw in proc.stdout:
                line = raw.rstrip("\n")
                lines.append(line)
                if len(lines) > 80:
                    lines = lines[-80:]
                m = _PROGRESS_RE.search(line)
                if m:
                    pct = max(0.0, min(100.0, float(m.group(1))))
                    self._update(job_id, progress_pct=pct, log_tail="\n".join(lines[-20:]))
            rc = proc.wait()
            with self._lock:
                self._procs.pop(job_id, None)
                current = self._jobs.get(job_id)
                already_cancelled = current is not None and current.status == "cancelled"

            artifacts = sorted(
                p.name
                for p in out_dir.iterdir()
                if p.is_file() and _SAFE_NAME_RE.match(p.name)
            )
            now = datetime.now(timezone.utc)
            if already_cancelled:
                self._update(job_id, completed_at=now, log_tail="\n".join(lines[-25:]), artifacts=artifacts)
            elif rc == 0:
                self._update(
                    job_id,
                    status="completed",
                    progress_pct=100.0,
                    completed_at=now,
                    log_tail="\n".join(lines[-25:]),
                    artifacts=artifacts,
                )
            else:
                self._update(
                    job_id,
                    status="failed",
                    completed_at=now,
                    error_message=f"Blender exited with code {rc}",
                    log_tail="\n".join(lines[-25:]),
                    artifacts=artifacts,
                )
        except Exception as exc:
            with self._lock:
                self._procs.pop(job_id, None)
            self._update(
                job_id,
                status="failed",
                completed_at=datetime.now(timezone.utc),
                error_message=str(exc),
                log_tail="\n".join(lines[-25:]),
            )

    def _update(self, job_id: str, **changes: object) -> None:
        with self._lock:
            rec = self._jobs.get(job_id)
            if not rec:
                return
            changes["updated_at"] = datetime.now(timezone.utc)
            self._jobs[job_id] = rec.model_copy(update=changes)

    def _prune_old_locked(self) -> None:
        if len(self._jobs) <= self._max_jobs_kept:
            return
        ordered = sorted(self._jobs.values(), key=lambda j: j.created_at)
        for old in ordered[: len(self._jobs) - self._max_jobs_kept]:
            if old.status not in ("queued", "running"):
                self._jobs.pop(old.job_id, None)

    def list_jobs(self) -> list[CyclesJobRecord]:
        with self._lock:
            return sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)

    def get_job(self, job_id: str) -> CyclesJobRecord | None:
        with self._lock:
            return self._jobs.get(job_id)

    def cancel_job(self, job_id: str) -> CyclesJobRecord | None:
        with self._lock:
            rec = self._jobs.get(job_id)
            if not rec:
                return None
            proc = self._procs.get(job_id)
            if rec.status in ("queued", "running"):
                self._jobs[job_id] = rec.model_copy(
                    update={"status": "cancelled", "updated_at": datetime.now(timezone.utc)}
                )
            if proc and proc.poll() is None:
                proc.terminate()
            return self._jobs[job_id]

    def resolve_artifact_path(self, job_id: str, filename: str) -> Path | None:
        if not _SAFE_NAME_RE.match(job_id) or not _SAFE_NAME_RE.match(filename):
            return None
        if ".." in filename or "/" in filename or "\\" in filename:
            return None
        out_dir = (self._jobs_root / job_id / "out").resolve()
        candidate = (out_dir / filename).resolve()
        if candidate.parent != out_dir or not candidate.is_file():
            return None
        return candidate
