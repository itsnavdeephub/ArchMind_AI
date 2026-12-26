"""Tests for Blender Cycles ultra-realistic mode, bundles, camera paths, ffmpeg MP4, and API routes."""

from __future__ import annotations

import io
import json
import os
import py_compile
import shutil
import stat
import subprocess
import time
import zipfile
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from archmind.api.app import create_app
from archmind.api.cycles_routes import create_cycles_router
from archmind.cycles import (
    CyclesJobManager,
    CyclesRenderRequest,
    CyclesRenderSettings,
    blender_to_three,
    build_cycles_bundle_zip,
    build_cycles_cameras,
    build_cycles_scene_spec,
    build_walkthrough_plan,
    detect_cycles_capabilities,
    encode_frames_to_mp4,
    model_to_blender,
    render_cycles_script_source,
    three_to_blender,
)
from archmind.models import BuildingModel
from archmind.models.common import PlotSide

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"


def _load_fixture(name: str = "courtyard_l_shape_two_floor.json") -> BuildingModel:
    return BuildingModel.model_validate_json((FIXTURES / name).read_text(encoding="utf-8"))


def test_coordinate_roundtrip_blender_and_three() -> None:
    model_pt = (12500.0, 8400.0, 3150.0)
    b = model_to_blender(*model_pt)
    assert b == (12.5, 8.4, 3.15)
    t = blender_to_three(*b)
    assert t == (12.5, 3.15, -8.4)
    assert three_to_blender(*t) == b


def test_detector_reports_truthfully_and_parses_fake_blender(tmp_path: Path) -> None:
    missing = detect_cycles_capabilities(str(tmp_path / "does-not-exist-blender"))
    assert missing.blender_installed is False
    assert missing.default_device == "CPU"
    assert missing.ffmpeg_installed == (shutil.which("ffmpeg") is not None)

    fake = tmp_path / "blender"
    fake.write_text("#!/usr/bin/env bash\necho 'Blender 4.2.3'\n", encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    found = detect_cycles_capabilities(str(fake))
    assert found.blender_installed is True
    assert found.blender_version == "4.2.3"
    assert found.blender_path == str(fake)


def test_cameras_and_walkthrough_paths_respect_all_four_road_sides() -> None:
    base = _load_fixture("family_3bhk_two_floor.json")
    for side in (PlotSide.EAST, PlotSide.WEST, PlotSide.NORTH, PlotSide.SOUTH):
        m = base.model_copy(update={"plot": base.plot.model_copy(update={"road_side": side})})
        cams = build_cycles_cameras(m)
        assert len(cams) == 6
        front = next(c for c in cams if c.id == "front_hero")
        cx = m.plot.width_mm / 2000.0
        cy = m.plot.depth_mm / 2000.0
        assert abs(front.blender_position_m[2] - 1.65) < 1e-3
        if side == PlotSide.EAST:
            assert front.blender_position_m[0] > cx
            assert front.three_position_m[0] > cx
        elif side == PlotSide.WEST:
            assert front.blender_position_m[0] < cx
            assert front.three_position_m[0] < cx
        elif side == PlotSide.NORTH:
            assert front.blender_position_m[1] > cy
            assert front.three_position_m[2] < -cy
        else:
            assert front.blender_position_m[1] < cy
            assert front.three_position_m[2] > -cy

    wt = build_walkthrough_plan(base, preset="golden_orbit", duration_sec=3.0, fps=12)
    assert wt.total_frames == 36
    assert len(wt.keyframes) == 36
    assert all(k.blender_position_m[2] >= 1.2 for k in wt.keyframes)
    # Smooth step-to-step movement (no teleport jumps)
    for a, b in zip(wt.keyframes, wt.keyframes[1:]):
        dist = sum((p - q) ** 2 for p, q in zip(a.blender_position_m, b.blender_position_m)) ** 0.5
        assert dist < 2.5


def test_standalone_blender_script_compiles_cleanly(tmp_path: Path) -> None:
    src = render_cycles_script_source()
    script_path = tmp_path / "render_cycles.py"
    script_path.write_text(src, encoding="utf-8")
    py_compile.compile(str(script_path), doraise=True)
    assert "CYCLES" in src
    assert "OPENIMAGEDENOISER" in src
    assert "NISHITA" in src
    assert "libx264" in src


def test_bundle_zip_contents_with_and_without_glb() -> None:
    m = _load_fixture("courtyard_l_shape_two_floor.json")
    req = CyclesRenderRequest(
        model=m,
        mode="walkthrough",
        walkthrough_preset="street_approach",
        walkthrough_duration_sec=2.0,
        walkthrough_fps=12,
        settings=CyclesRenderSettings(resolution_preset="4k", quality_preset="studio", device="CPU"),
    )
    spec = build_cycles_scene_spec(req)
    assert spec.settings.width_px == 3840
    assert spec.settings.height_px == 2160
    assert spec.settings.samples == 256
    assert spec.walkthrough is not None
    assert spec.walkthrough.total_frames == 24

    zip_no_glb = build_cycles_bundle_zip(spec)
    with zipfile.ZipFile(io.BytesIO(zip_no_glb)) as zf:
        names = set(zf.namelist())
        assert {"scene_spec.json", "render_cycles.py", "README.md", "run_render.sh"} == names
        parsed = json.loads(zf.read("scene_spec.json"))
        assert parsed["has_attached_glb"] is False
        assert parsed["is_illustrative"] is True

    fake_glb = b"glTF\x02\x00\x00\x00fake-binary"
    zip_with_glb = build_cycles_bundle_zip(spec, glb_bytes=fake_glb)
    with zipfile.ZipFile(io.BytesIO(zip_with_glb)) as zf:
        assert "model.glb" in zf.namelist()
        assert zf.read("model.glb") == fake_glb
        parsed = json.loads(zf.read("scene_spec.json"))
        assert parsed["has_attached_glb"] is True


def test_ffmpeg_encodes_real_h264_mp4_walkthrough(tmp_path: Path) -> None:
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        return
    frames_dir = tmp_path / "frames"
    frames_dir.mkdir()
    for idx in range(1, 13):
        img = Image.new("RGB", (320, 180), (idx * 18, 90, 140))
        img.save(frames_dir / f"frame_{idx:04d}.png")
    out_mp4 = tmp_path / "walkthrough.mp4"
    encode_frames_to_mp4(frames_dir, out_mp4, fps=12)
    assert out_mp4.is_file() and out_mp4.stat().st_size > 1000
    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=codec_name,pix_fmt,width,height",
            "-of",
            "json",
            str(out_mp4),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    info = json.loads(probe.stdout)["streams"][0]
    assert info["codec_name"] == "h264"
    assert info["pix_fmt"] == "yuv420p"
    assert info["width"] == 320 and info["height"] == 180


def test_cycles_api_routes_and_mocked_job_lifecycle(tmp_path: Path, monkeypatch) -> None:
    m = _load_fixture("compact_1bhk_single_floor.json")
    client = TestClient(create_app())

    status = client.get("/api/studio/cycles/status")
    assert status.status_code == 200
    body = status.json()
    assert "blender_installed" in body
    assert "resolution_presets" in body

    plan_res = client.post(
        "/api/studio/cycles/plan",
        json={"model": m.model_dump(mode="json"), "mode": "walkthrough", "walkthrough_duration_sec": 2.0, "walkthrough_fps": 12},
    )
    assert plan_res.status_code == 200
    assert len(plan_res.json()["cameras"]) == 6
    assert plan_res.json()["walkthrough"]["total_frames"] == 24

    bundle_res = client.post(
        "/api/studio/cycles/bundle",
        data={"request_json": json.dumps({"model": m.model_dump(mode="json"), "mode": "still"})},
        files={"model_glb": ("model.glb", b"glTF\x02\x00\x00\x00payload", "model/gltf-binary")},
    )
    assert bundle_res.status_code == 200
    assert bundle_res.headers["content-type"] == "application/zip"

    # Without Blender installed, live job submission MUST fail honestly with 503
    if not body["blender_installed"]:
        no_blender = client.post(
            "/api/studio/cycles/jobs",
            data={"request_json": json.dumps({"model": m.model_dump(mode="json"), "mode": "still"})},
        )
        assert no_blender.status_code == 503

    # Test full mocked Blender subprocess job lifecycle
    fake_blender = tmp_path / "blender"
    fake_blender.write_text(
        """#!/usr/bin/env python3
import sys, pathlib
args = sys.argv
if "--version" in args:
    print("Blender 4.2.0")
    raise SystemExit(0)
out = pathlib.Path(args[args.index("--out") + 1])
out.mkdir(parents=True, exist_ok=True)
print("ARCHMIND_PROGRESS 50.0", flush=True)
(out / "render_out.png").write_bytes(b"\\x89PNG\\r\\n\\x1a\\nfake")
print("ARCHMIND_PROGRESS 100.0", flush=True)
""",
        encoding="utf-8",
    )
    fake_blender.chmod(fake_blender.stat().st_mode | stat.S_IXUSR)

    monkeypatch.setenv("ARCHMIND_BLENDER_PATH", str(fake_blender))
    mgr = CyclesJobManager(jobs_root=tmp_path / "jobs", blender_path_override=str(fake_blender))
    app = FastAPI()
    app.include_router(create_cycles_router(job_manager=mgr))
    jc = TestClient(app)

    sub = jc.post(
        "/api/studio/cycles/jobs",
        data={"request_json": json.dumps({"model": m.model_dump(mode="json"), "mode": "still"})},
    )
    assert sub.status_code == 200
    job_id = sub.json()["job_id"]

    deadline = time.time() + 5.0
    final = None
    while time.time() < deadline:
        polled = jc.get(f"/api/studio/cycles/jobs/{job_id}").json()
        if polled["status"] in ("completed", "failed"):
            final = polled
            break
        time.sleep(0.05)
    assert final is not None and final["status"] == "completed"
    assert "render_out.png" in final["artifacts"]

    art = jc.get(f"/api/studio/cycles/jobs/{job_id}/artifacts/render_out.png")
    assert art.status_code == 200
    assert art.content.startswith(b"\x89PNG")

    # Path traversal must be rejected
    trav = jc.get(f"/api/studio/cycles/jobs/{job_id}/artifacts/..%2Fscene_spec.json")
    assert trav.status_code == 404
    assert len(jc.get("/api/studio/cycles/jobs").json()) == 1
    assert os.path.exists(tmp_path / "jobs" / job_id / "scene_spec.json")
