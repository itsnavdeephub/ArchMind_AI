"""Depth-and-edge conditioned style adapters with mandatory illustrative labeling."""

from __future__ import annotations

import base64
import io
import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Literal, Protocol

import numpy as np
from PIL import Image, ImageDraw

from archmind.models.building import BuildingModel
from archmind.render.alignment import measure_geometry_alignment
from archmind.render.cameras import build_fixed_cameras
from archmind.render.passes import (
    CAT_DOOR,
    CAT_FLOOR,
    CAT_PLOT,
    CAT_ROOF,
    CAT_STAIR,
    CAT_WALL_EXT,
    CAT_WALL_INT,
    CAT_WINDOW,
    RenderedPassSet,
    render_camera_passes,
)
from archmind.render.schemas import (
    ILLUSTRATIVE_LABEL,
    RenderBatchReport,
    StylizedViewResult,
)

STYLE_PALETTES: dict[str, dict[int, tuple[int, int, int]]] = {
    "modern minimalist": {
        0: (212, 226, 240),
        CAT_PLOT: (198, 210, 186),
        CAT_FLOOR: (216, 209, 198),
        CAT_WALL_EXT: (244, 244, 241),
        CAT_WALL_INT: (231, 232, 230),
        CAT_DOOR: (92, 68, 48),
        CAT_WINDOW: (98, 152, 178),
        CAT_STAIR: (178, 181, 184),
        CAT_ROOF: (162, 166, 170),
    },
    "modern": {
        0: (206, 222, 238),
        CAT_PLOT: (168, 190, 154),
        CAT_FLOOR: (212, 206, 198),
        CAT_WALL_EXT: (236, 234, 228),
        CAT_WALL_INT: (224, 222, 216),
        CAT_DOOR: (96, 66, 40),
        CAT_WINDOW: (82, 134, 162),
        CAT_STAIR: (170, 173, 176),
        CAT_ROOF: (118, 124, 132),
    },
    "minimalist": {
        0: (220, 229, 238),
        CAT_PLOT: (196, 205, 188),
        CAT_FLOOR: (224, 220, 214),
        CAT_WALL_EXT: (246, 245, 242),
        CAT_WALL_INT: (236, 235, 232),
        CAT_DOOR: (112, 92, 74),
        CAT_WINDOW: (116, 152, 172),
        CAT_STAIR: (192, 193, 194),
        CAT_ROOF: (186, 188, 189),
    },
    "traditional": {
        0: (214, 222, 232),
        CAT_PLOT: (166, 188, 142),
        CAT_FLOOR: (200, 158, 122),
        CAT_WALL_EXT: (232, 216, 188),
        CAT_WALL_INT: (224, 208, 180),
        CAT_DOOR: (102, 54, 26),
        CAT_WINDOW: (92, 128, 148),
        CAT_STAIR: (172, 138, 106),
        CAT_ROOF: (158, 78, 52),
    },
    "luxury": {
        0: (196, 210, 228),
        CAT_PLOT: (146, 168, 138),
        CAT_FLOOR: (214, 200, 180),
        CAT_WALL_EXT: (224, 212, 194),
        CAT_WALL_INT: (210, 198, 180),
        CAT_DOOR: (68, 46, 28),
        CAT_WINDOW: (66, 108, 132),
        CAT_STAIR: (158, 146, 130),
        CAT_ROOF: (84, 86, 92),
    },
    "indian contemporary": {
        0: (212, 222, 234),
        CAT_PLOT: (152, 178, 132),
        CAT_FLOOR: (206, 180, 148),
        CAT_WALL_EXT: (235, 223, 202),
        CAT_WALL_INT: (226, 214, 192),
        CAT_DOOR: (116, 68, 32),
        CAT_WINDOW: (86, 138, 158),
        CAT_STAIR: (174, 152, 126),
        CAT_ROOF: (168, 92, 56),
    },
    "contemporary tropical": {
        0: (194, 222, 238),
        CAT_PLOT: (152, 182, 134),
        CAT_FLOOR: (204, 178, 142),
        CAT_WALL_EXT: (242, 232, 212),
        CAT_WALL_INT: (234, 222, 200),
        CAT_DOOR: (118, 72, 34),
        CAT_WINDOW: (82, 156, 172),
        CAT_STAIR: (176, 154, 128),
        CAT_ROOF: (154, 96, 68),
    },
    "traditional courtyard": {
        0: (214, 224, 234),
        CAT_PLOT: (182, 196, 158),
        CAT_FLOOR: (202, 152, 114),
        CAT_WALL_EXT: (236, 220, 190),
        CAT_WALL_INT: (228, 212, 184),
        CAT_DOOR: (106, 56, 28),
        CAT_WINDOW: (96, 136, 156),
        CAT_STAIR: (174, 132, 98),
        CAT_ROOF: (168, 86, 58),
    },
}

EXTERIOR_WALL_TINTS: dict[str, tuple[int, int, int]] = {
    "limestone": (233, 225, 210),
    "brick": (185, 104, 70),
    "teak": (184, 136, 86),
    "basalt": (98, 104, 110),
    "sandstone": (214, 178, 136),
    "lime_plaster": (243, 240, 232),
}


def _png_bytes(arr: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


def stamp_illustrative_banner(img_arr: np.ndarray, view_label: str, style: str) -> np.ndarray:
    """Stamp a clear, high-contrast illustrative watermark bar along the bottom edge."""
    img = Image.fromarray(img_arr).convert("RGB")
    draw = ImageDraw.Draw(img)
    w, h = img.size
    bar_h = max(24, int(h * 0.07))
    draw.rectangle([0, h - bar_h, w, h], fill=(24, 32, 43))
    text = f"ILLUSTRATIVE - {style} | {view_label} | NOT FOR CONSTRUCTION"
    draw.text((10, h - bar_h + max(4, (bar_h - 12) // 2)), text, fill=(245, 242, 235))
    return np.array(img, dtype=np.uint8)


class StyleModelAdapter(Protocol):
    """Protocol for image stylizers conditioned strictly on depth and edge maps."""

    mode: Literal["deterministic_offline_preview", "external_controlnet"]

    def stylize(self, passes: RenderedPassSet, style: str) -> np.ndarray:
        ...


class DeterministicStylePreviewAdapter:
    """Offline geometry-locked style preview conditioned directly on depth_u8 and edge_u8.

    Never moves walls or openings; applies style palette + depth-based atmospheric shading
    while preserving structural edge contrast. Used when no external ControlNet API is configured.
    """

    mode: Literal["deterministic_offline_preview", "external_controlnet"] = "deterministic_offline_preview"

    def stylize(
        self,
        passes: RenderedPassSet,
        style: str,
        material_key: str | None = None,
        lighting_mode: str = "golden",
    ) -> np.ndarray:
        key = style.strip().lower().replace("_", " ")
        palette = dict(STYLE_PALETTES.get(key, STYLE_PALETTES["modern minimalist"]))
        if material_key and material_key in EXTERIOR_WALL_TINTS:
            tint = EXTERIOR_WALL_TINTS[material_key]
            palette[CAT_WALL_EXT] = tint
            palette[CAT_WALL_INT] = tuple(max(0, min(255, c - 12)) for c in tint)

        lm = lighting_mode.strip().lower()
        if lm == "night":
            palette[0] = (32, 42, 62)
            palette[CAT_WINDOW] = (232, 186, 110)  # warm lit glazing
            palette[CAT_PLOT] = (72, 90, 70)
        elif lm == "golden":
            palette[0] = (232, 214, 188)
            palette[CAT_WINDOW] = (118, 148, 168)

        h, w = passes.cat_map.shape
        out = np.zeros((h, w, 3), dtype=np.float32)

        # Apply chosen architectural material palette per semantic surface category.
        for cat_id, color in palette.items():
            mask = passes.cat_map == cat_id
            if np.any(mask):
                out[mask] = color

        # Modulate luminance softly using the original shaded RGB + depth map conditioning.
        orig_luma = (
            0.299 * passes.rgb[:, :, 0].astype(np.float32)
            + 0.587 * passes.rgb[:, :, 1].astype(np.float32)
            + 0.114 * passes.rgb[:, :, 2].astype(np.float32)
        ) / 255.0
        depth_norm = passes.depth_u8.astype(np.float32) / 255.0
        if lm == "night":
            tone = np.where(
                passes.cat_map == CAT_WINDOW,
                0.96 + 0.08 * orig_luma,
                np.where(passes.cat_map > 0, 0.58 + 0.30 * orig_luma + 0.06 * depth_norm, 1.0),
            )
        elif lm == "golden":
            tone = np.where(passes.cat_map > 0, 0.76 + 0.32 * orig_luma + 0.08 * depth_norm, 1.0)
            warm = np.array([1.05, 1.0, 0.92], dtype=np.float32)
            out *= np.where(passes.cat_map[:, :, None] > 0, warm, 1.0)
        else:
            tone = np.where(passes.cat_map > 0, 0.72 + 0.35 * orig_luma + 0.08 * depth_norm, 1.0)
        out *= tone[:, :, None]

        # Reinforce crisp architectural edges conditioned on passes.edge_u8.
        edge_mask = passes.edge_u8 > 127
        out[edge_mask] *= 0.44

        return np.clip(out, 0, 255).astype(np.uint8)


class ControlNetHTTPStyleAdapter:
    """External ControlNet image-model adapter conditioned on depth_map and edge_map."""

    mode: Literal["deterministic_offline_preview", "external_controlnet"] = "external_controlnet"

    def __init__(self, api_url: str, api_key: str, conditioning_scale: float = 0.85) -> None:
        self.api_url = api_url
        self.api_key = api_key
        self.conditioning_scale = conditioning_scale

    def stylize(
        self,
        passes: RenderedPassSet,
        style: str,
        material_key: str | None = None,
        lighting_mode: str = "golden",
        custom_prompt: str | None = None,
    ) -> np.ndarray:
        mat_clause = f", {material_key.replace('_', ' ')} facade finish" if material_key else ""
        light_clause = {
            "day": "bright crisp daylight",
            "golden": "warm golden hour sunlight with long architectural shadows",
            "night": "twilight architectural photography with warm 2700K interior and exterior sconce lighting",
        }.get(lighting_mode.strip().lower(), "daylight photography")
        prompt = custom_prompt or (
            f"Photorealistic architectural exterior render in {style.replace('_', ' ')} style{mat_clause}, "
            f"{light_clause}, landscaped garden, compound wall, preserve exact wall corners, doors, windows, and roofline."
        )
        payload = {
            "prompt": prompt,
            "base_rgb_png_b64": base64.b64encode(_png_bytes(passes.rgb)).decode("ascii"),
            "depth_map_png_b64": base64.b64encode(_png_bytes(passes.depth_u8)).decode("ascii"),
            "edge_map_png_b64": base64.b64encode(_png_bytes(passes.edge_u8)).decode("ascii"),
            "depth_conditioning_scale": self.conditioning_scale,
            "edge_conditioning_scale": self.conditioning_scale,
            "width": passes.camera.width_px,
            "height": passes.camera.height_px,
        }
        req = urllib.request.Request(
            self.api_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.URLError as exc:
            raise RuntimeError(f"ControlNet style request failed: {exc}") from exc

        img_bytes = base64.b64decode(body["image_png_b64"])
        img = Image.open(io.BytesIO(img_bytes)).convert("RGB")
        if img.size != (passes.camera.width_px, passes.camera.height_px):
            raise ValueError(
                f"Style model returned size {img.size}, expected "
                f"{(passes.camera.width_px, passes.camera.height_px)}."
            )
        return np.array(img, dtype=np.uint8)


def build_default_style_adapter() -> StyleModelAdapter:
    url = os.environ.get("ARCHMIND_IMAGE_API_URL")
    key = os.environ.get("ARCHMIND_IMAGE_API_KEY")
    if url and key:
        return ControlNetHTTPStyleAdapter(api_url=url, api_key=key)
    return DeterministicStylePreviewAdapter()


def _invoke_adapter(
    adapter: StyleModelAdapter,
    passes: RenderedPassSet,
    style: str,
    material_key: str | None,
    lighting_mode: str,
    custom_prompt: str | None,
) -> np.ndarray:
    if isinstance(adapter, ControlNetHTTPStyleAdapter):
        return adapter.stylize(
            passes,
            style,
            material_key=material_key,
            lighting_mode=lighting_mode,
            custom_prompt=custom_prompt,
        )
    if isinstance(adapter, DeterministicStylePreviewAdapter):
        return adapter.stylize(
            passes,
            style,
            material_key=material_key,
            lighting_mode=lighting_mode,
        )
    return adapter.stylize(passes, style)


def render_five_stylized_views(
    model: BuildingModel,
    style: str = "contemporary tropical",
    output_dir: str | Path | None = None,
    adapter: StyleModelAdapter | None = None,
    width_px: int = 640,
    height_px: int = 400,
    include_roof: bool = True,
    material_key: str | None = None,
    lighting_mode: str = "golden",
    custom_prompt: str | None = None,
) -> RenderBatchReport:
    """Render 5 fixed camera views, condition style on depth+edges, label illustrative, verify lock."""
    chosen_adapter = adapter or build_default_style_adapter()
    cameras = build_fixed_cameras(model, width_px=width_px, height_px=height_px)
    out_path = Path(output_dir) if output_dir is not None else None
    if out_path is not None:
        out_path.mkdir(parents=True, exist_ok=True)

    results: list[StylizedViewResult] = []
    for cam in cameras:
        passes = render_camera_passes(model, cam, include_roof=include_roof)
        raw_stylized = _invoke_adapter(
            chosen_adapter,
            passes,
            style,
            material_key=material_key,
            lighting_mode=lighting_mode,
            custom_prompt=custom_prompt,
        )
        alignment = measure_geometry_alignment(passes, raw_stylized)
        banner_style = f"{style} ({lighting_mode})" if lighting_mode else style
        labeled_img = stamp_illustrative_banner(raw_stylized, cam.label, banner_style)

        paths: dict[str, str | None] = {
            "base_rgb": None,
            "depth": None,
            "edge": None,
            "mask": None,
            "stylized": None,
        }
        if out_path is not None:
            for key, arr in (
                ("base_rgb", passes.rgb),
                ("depth", passes.depth_u8),
                ("edge", passes.edge_u8),
                ("mask", passes.opening_mask),
                ("stylized", labeled_img),
            ):
                p = out_path / f"{cam.id}_{key}.png"
                Image.fromarray(arr).save(p, format="PNG")
                paths[key] = str(p)

        results.append(
            StylizedViewResult(
                camera=cam,
                style=style,
                adapter_mode=chosen_adapter.mode,
                is_illustrative=True,
                label=ILLUSTRATIVE_LABEL,
                depth_conditioned=True,
                edge_conditioned=True,
                base_rgb_png_path=paths["base_rgb"],
                depth_map_png_path=paths["depth"],
                edge_map_png_path=paths["edge"],
                opening_mask_png_path=paths["mask"],
                stylized_png_path=paths["stylized"],
                alignment=alignment,
            )
        )

    return RenderBatchReport(
        project_id=model.project.id,
        model_version=model.versions[-1].version,
        style=style,
        adapter_mode=chosen_adapter.mode,
        views=results,
        all_views_locked=all(v.alignment.passed for v in results),
    )
