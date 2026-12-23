"""Tests for 5-view rendering, depth/edge conditioning, illustrative labeling, and geometry lock."""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image
import pytest

from archmind.models import BuildingModel
from archmind.render import (
    ControlNetHTTPStyleAdapter,
    DeterministicStylePreviewAdapter,
    ILLUSTRATIVE_LABEL,
    build_fixed_cameras,
    measure_geometry_alignment,
    render_camera_passes,
    render_five_stylized_views,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_3BHK = REPO_ROOT / "fixtures" / "family_3bhk_two_floor.json"
FIXTURE_1BHK = REPO_ROOT / "fixtures" / "compact_1bhk_single_floor.json"


def _load(path: Path) -> BuildingModel:
    return BuildingModel.model_validate_json(path.read_text(encoding="utf-8"))


def test_five_fixed_cameras_are_distinct_and_oriented_to_road_side() -> None:
    cams_east = build_fixed_cameras(_load(FIXTURE_3BHK))
    assert len(cams_east) == 5
    positions_e = {c.position_m for c in cams_east}
    assert len(positions_e) == 5
    front_e = next(c for c in cams_east if c.id == "front_elevation")
    # East road side -> camera sits at larger +X than target
    assert front_e.position_m[0] > front_e.target_m[0]

    cams_south = build_fixed_cameras(_load(FIXTURE_1BHK))
    front_s = next(c for c in cams_south if c.id == "front_elevation")
    # South road side maps to +Z in right-handed Y-up Three.js space
    assert front_s.position_m[2] > front_s.target_m[2]


def test_five_views_keep_walls_and_openings_locked_and_labeled_illustrative(tmp_path: Path) -> None:
    model = _load(FIXTURE_3BHK)
    report = render_five_stylized_views(
        model,
        style="contemporary tropical",
        output_dir=tmp_path,
        width_px=320,
        height_px=200,
    )
    assert len(report.views) == 5
    assert report.is_illustrative is True
    assert report.label == ILLUSTRATIVE_LABEL
    assert report.all_views_locked is True, [v.alignment.model_dump() for v in report.views]

    for v in report.views:
        assert v.is_illustrative is True
        assert v.depth_conditioned is True
        assert v.edge_conditioned is True
        assert v.alignment.passed is True
        assert v.alignment.edge_recall >= 0.90
        assert v.alignment.opening_lock_score >= 0.90
        for p_attr in (
            v.base_rgb_png_path,
            v.depth_map_png_path,
            v.edge_map_png_path,
            v.opening_mask_png_path,
            v.stylized_png_path,
        ):
            assert p_attr is not None and Path(p_attr).exists()


def test_alignment_check_rejects_shifted_hallucinated_geometry() -> None:
    model = _load(FIXTURE_3BHK)
    cam = build_fixed_cameras(model, width_px=320, height_px=200)[0]
    passes = render_camera_passes(model, cam)
    good = DeterministicStylePreviewAdapter().stylize(passes, "modern minimalist")
    assert measure_geometry_alignment(passes, good).passed is True

    # Simulate an unconditioned image model shifting walls/openings by 14 px horizontally
    shifted = np.roll(good, shift=14, axis=1)
    bad_metrics = measure_geometry_alignment(passes, shifted)
    assert bad_metrics.passed is False
    assert bad_metrics.edge_recall < 0.85


def test_controlnet_http_adapter_sends_depth_and_edge_conditioning_and_checks_size() -> None:
    model = _load(FIXTURE_1BHK)
    cam = build_fixed_cameras(model, width_px=160, height_px=100)[0]
    passes = render_camera_passes(model, cam)
    styled = DeterministicStylePreviewAdapter().stylize(passes, "modern minimalist")

    buf = io.BytesIO()
    Image.fromarray(styled).save(buf, format="PNG")
    b64_img = base64.b64encode(buf.getvalue()).decode("ascii")

    captured: dict = {}

    class _FakeResp(io.BytesIO):
        def __enter__(self) -> "_FakeResp":
            return self

        def __exit__(self, *args: object) -> None:
            return None

    def _fake_urlopen(req, timeout=60):
        captured["payload"] = json.loads(req.data.decode("utf-8"))
        return _FakeResp(json.dumps({"image_png_b64": b64_img}).encode("utf-8"))

    adapter = ControlNetHTTPStyleAdapter(api_url="https://example.invalid/controlnet", api_key="test")
    with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
        out = adapter.stylize(passes, "modern minimalist")

    assert out.shape == (100, 160, 3)
    assert "depth_map_png_b64" in captured["payload"]
    assert "edge_map_png_b64" in captured["payload"]
    assert captured["payload"]["depth_conditioning_scale"] > 0
    assert captured["payload"]["edge_conditioning_scale"] > 0
