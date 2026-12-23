"""Schemas for fixed 5-view rendering, depth/edge conditioning, and illustrative outputs."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from archmind.models.common import NonEmptyStr, StrictBaseModel

ILLUSTRATIVE_LABEL = "ILLUSTRATIVE — Concept visualization only, NOT a construction drawing."


class CameraSpec(StrictBaseModel):
    """Exact pinhole camera definition shared by Three.js and software pass rasterizer."""

    id: str
    label: str
    position_m: tuple[float, float, float]
    target_m: tuple[float, float, float]
    up: tuple[float, float, float] = (0.0, 1.0, 0.0)
    fov_y_deg: float = Field(default=42.0, gt=5.0, lt=120.0)
    width_px: int = Field(default=640, strict=True, ge=64)
    height_px: int = Field(default=400, strict=True, ge=64)


class AlignmentMetrics(StrictBaseModel):
    """Measured pixel alignment between canonical 3D walls/openings and stylized output."""

    view_id: str
    edge_recall: float = Field(ge=0.0, le=1.0)
    opening_lock_score: float = Field(ge=0.0, le=1.0)
    visible_opening_pixels: int = Field(strict=True, ge=0)
    visible_edge_pixels: int = Field(strict=True, ge=0)
    passed: bool
    message: str


class StylizedViewResult(StrictBaseModel):
    """Output bundle for one fixed camera view with illustrative labeling."""

    camera: CameraSpec
    style: str
    adapter_mode: Literal["deterministic_offline_preview", "external_controlnet"]
    is_illustrative: Literal[True] = True
    label: str = ILLUSTRATIVE_LABEL
    depth_conditioned: bool = True
    edge_conditioned: bool = True
    base_rgb_png_path: str | None = None
    depth_map_png_path: str | None = None
    edge_map_png_path: str | None = None
    opening_mask_png_path: str | None = None
    stylized_png_path: str | None = None
    alignment: AlignmentMetrics


class RenderBatchReport(StrictBaseModel):
    """Full 5-view render and geometry-lock verification report for a BuildingModel."""

    project_id: str
    model_version: int
    style: NonEmptyStr
    adapter_mode: Literal["deterministic_offline_preview", "external_controlnet"]
    is_illustrative: Literal[True] = True
    label: str = ILLUSTRATIVE_LABEL
    views: list[StylizedViewResult]
    all_views_locked: bool
