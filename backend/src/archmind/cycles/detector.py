"""Truthful detection of local Blender Cycles and ffmpeg binaries."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

from archmind.cycles.schemas import CyclesCapabilities, CyclesDevice

_VERSION_RE = re.compile(r"Blender\s+(\d+\.\d+(?:\.\d+)?)", re.IGNORECASE)


def resolve_blender_binary(explicit_path: str | None = None) -> str | None:
    """Return absolute path to a runnable Blender binary, or None if not installed."""
    candidates: list[str] = []
    if explicit_path:
        candidates.append(explicit_path)
    env_path = os.environ.get("ARCHMIND_BLENDER_PATH")
    if env_path:
        candidates.append(env_path)
    which_path = shutil.which("blender")
    if which_path:
        candidates.append(which_path)
    candidates.extend(
        [
            "/usr/bin/blender",
            "/usr/local/bin/blender",
            "/snap/bin/blender",
        ]
    )
    for cand in candidates:
        p = Path(cand)
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
    return None


def probe_blender_version(blender_path: str, timeout_sec: float = 8.0) -> str | None:
    """Run `blender --version` and return parsed semantic version string."""
    try:
        proc = subprocess.run(
            [blender_path, "--version"],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    text = f"{proc.stdout}\n{proc.stderr}"
    match = _VERSION_RE.search(text)
    if match:
        return match.group(1)
    first = proc.stdout.strip().splitlines()
    return first[0][:64] if first else None


def detect_cycles_capabilities(blender_path_override: str | None = None) -> CyclesCapabilities:
    """Inspect server environment honestly without fabricating GPU or Blender readiness."""
    blender_bin = resolve_blender_binary(blender_path_override)
    blender_ver = probe_blender_version(blender_bin) if blender_bin else None
    ffmpeg_bin = shutil.which("ffmpeg")
    cpu_cores = max(1, os.cpu_count() or 1)

    supported_devices: list[CyclesDevice] = ["CPU"]
    # Keep CPU as default so shared host GPU workloads are never disrupted unprompted.
    if blender_bin and shutil.which("nvidia-smi"):
        supported_devices.extend(["CUDA", "OPTIX"])

    install_hint = (
        "Blender is ready on this server — Cycles renders can run directly."
        if blender_bin
        else (
            "Blender is not installed on this server. Download the ready-to-run Cycles Bundle (.zip) "
            "and run it locally on any machine with Blender 3.6+/4.x (`./run_render.sh`), or install "
            "Blender on the backend and set ARCHMIND_BLENDER_PATH."
        )
    )
    return CyclesCapabilities(
        blender_installed=blender_bin is not None,
        blender_path=blender_bin,
        blender_version=blender_ver,
        ffmpeg_installed=ffmpeg_bin is not None,
        ffmpeg_path=ffmpeg_bin,
        cpu_cores=cpu_cores,
        default_device="CPU",
        supported_devices=supported_devices,
        install_hint=install_hint,
    )
