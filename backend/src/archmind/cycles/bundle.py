"""Cycles scene specification builder and runnable .zip bundle packager."""

from __future__ import annotations

import io
import json
import zipfile

from archmind.cycles.blender_script import render_cycles_script_source
from archmind.cycles.paths import build_cycles_cameras, build_walkthrough_plan
from archmind.cycles.schemas import (
    QUALITY_PRESETS,
    RESOLUTION_PRESETS,
    CyclesRenderRequest,
    CyclesRenderSettings,
    CyclesSceneSpec,
)
from archmind.exterior.designer import EXTERIOR_MATERIALS
from archmind.validation import validate_building_model


def resolve_material_palette(material_key: str) -> dict[str, str]:
    """Look up verified hex palette entries from ArchMind's exterior materials catalog."""
    preset = next((m for m in EXTERIOR_MATERIALS if m.key == material_key), EXTERIOR_MATERIALS[0])
    return {
        "key": preset.key,
        "name": preset.name,
        "wall_hex": preset.wall_hex,
        "plinth_hex": preset.plinth_hex,
        "parapet_hex": preset.parapet_hex,
        "accent_hex": preset.accent_hex,
        "wood_hex": preset.wood_hex,
        "roof_hex": preset.roof_hex,
        "metal_hex": preset.metal_hex,
    }


def _apply_presets(settings: CyclesRenderSettings) -> CyclesRenderSettings:
    """Expand named resolution/quality presets cleanly without overriding explicit custom values."""
    updates: dict[str, object] = {}
    if settings.resolution_preset in RESOLUTION_PRESETS:
        w, h = RESOLUTION_PRESETS[settings.resolution_preset]
        updates["width_px"] = w
        updates["height_px"] = h
    if settings.quality_preset in QUALITY_PRESETS:
        updates.update(QUALITY_PRESETS[settings.quality_preset])
    return settings.model_copy(update=updates) if updates else settings


def build_cycles_scene_spec(
    req: CyclesRenderRequest,
    has_attached_glb: bool | None = None,
) -> CyclesSceneSpec:
    """Build deterministic CyclesSceneSpec derived purely from the canonical BuildingModel."""
    effective_settings = _apply_presets(req.settings)
    validation = validate_building_model(req.model)
    cameras = build_cycles_cameras(req.model)
    walkthrough = (
        build_walkthrough_plan(
            req.model,
            preset=req.walkthrough_preset,
            duration_sec=req.walkthrough_duration_sec,
            fps=req.walkthrough_fps,
        )
        if req.mode == "walkthrough"
        else None
    )
    attached = req.has_attached_glb if has_attached_glb is None else has_attached_glb
    notes = [
        "All geometry derived strictly from canonical ArchMind BuildingModel (integer mm).",
        "Global Illumination via Cycles path tracing + Nishita physical sky + OpenImageDenoise.",
        "Neighbouring context masses (if enabled) are purely ILLUSTRATIVE.",
    ]
    if not validation.is_valid:
        notes.append(f"WARNING: BuildingModel has {len(validation.issues)} validation issue(s).")

    return CyclesSceneSpec(
        project_id=req.model.project.id,
        project_name=req.model.project.name,
        model_version=max(v.version for v in req.model.versions),
        road_side=req.model.plot.road_side,
        north_direction_deg=float(req.model.plot.north_direction_deg),
        validation_valid=validation.is_valid,
        validation_issues=[i.message for i in validation.issues],
        mode=req.mode,
        selected_camera_id=req.camera_id,
        has_attached_glb=attached,
        glb_filename="model.glb" if attached else None,
        settings=effective_settings,
        cameras=cameras,
        walkthrough=walkthrough,
        building_model=req.model.model_dump(mode="json"),
        exterior_plan=req.exterior_plan,
        material_palette=resolve_material_palette(effective_settings.material_key),
        notes=notes,
    )


def build_cycles_bundle_zip(
    spec: CyclesSceneSpec,
    glb_bytes: bytes | None = None,
) -> bytes:
    """Package a self-contained runnable Blender Cycles render bundle as an in-memory ZIP."""
    effective_spec = spec
    if glb_bytes:
        effective_spec = spec.model_copy(update={"has_attached_glb": True, "glb_filename": "model.glb"})
    else:
        effective_spec = spec.model_copy(update={"has_attached_glb": False, "glb_filename": None})

    s = effective_spec.settings
    readme = f"""# ArchMind AI — Blender Cycles Render Bundle

Project: **{effective_spec.project_name}** (`{effective_spec.project_id}`, v{effective_spec.model_version})
Mode: `{effective_spec.mode}` | Resolution: `{s.width_px} × {s.height_px}` | Samples: `{s.samples}`
Global Illumination bounces: max `{s.max_bounces}` (diffuse `{s.diffuse_bounces}`, glossy `{s.glossy_bounces}`, transmission `{s.transmission_bounces}`)
Denoiser: `{s.denoiser}` | Color Management: `{s.view_transform}` | Device: `{s.device}`
Geometry source: `{"model.glb (exported from Three.js including exterior_decor)" if glb_bytes else "canonical BuildingModel JSON (built in bpy)"}`

> **{effective_spec.illustrative_label}**

## How to Run (Requires Blender 3.6+ or 4.x)

### Linux / macOS
```bash
chmod +x run_render.sh
./run_render.sh
```

### Direct CLI (all platforms including Windows)
```bash
blender --background --python render_cycles.py -- --scene scene_spec.json --out out/
```

Outputs are written to `out/` (`*.png`, `*.mp4` for walkthroughs when `ffmpeg` is installed, and `render_manifest.json`).
"""

    run_sh = """#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BLENDER_BIN="${ARCHMIND_BLENDER_PATH:-blender}"
if ! command -v "$BLENDER_BIN" >/dev/null 2>&1; then
  echo "ERROR: Blender binary not found. Install Blender 3.6+/4.x or set ARCHMIND_BLENDER_PATH." >&2
  exit 1
fi
"$BLENDER_BIN" --background --python "$SCRIPT_DIR/render_cycles.py" -- \\
  --scene "$SCRIPT_DIR/scene_spec.json" \\
  --out "$SCRIPT_DIR/out"
echo "Done. Renders written to $SCRIPT_DIR/out"
"""

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("scene_spec.json", json.dumps(effective_spec.model_dump(mode="json"), indent=2))
        zf.writestr("render_cycles.py", render_cycles_script_source())
        zf.writestr("README.md", readme)
        info = zipfile.ZipInfo("run_render.sh")
        info.external_attr = 0o755 << 16
        zf.writestr(info, run_sh)
        if glb_bytes:
            zf.writestr("model.glb", glb_bytes)
    return buf.getvalue()
