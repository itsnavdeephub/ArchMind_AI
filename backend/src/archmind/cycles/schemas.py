"""Strict Pydantic schemas for Blender Cycles rendering, GI settings, and cinematic walkthroughs."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from archmind.models.building import BuildingModel
from archmind.models.common import PlotSide, StrictBaseModel
from archmind.render.schemas import ILLUSTRATIVE_LABEL

CyclesQualityPreset = Literal["draft", "studio", "print", "custom"]
CyclesResolutionPreset = Literal["1080p", "4k", "5k", "custom"]
CyclesDevice = Literal["CPU", "OPTIX", "CUDA", "HIP", "ONEAPI"]
CyclesLightingMode = Literal["day", "golden", "night"]
CyclesViewTransform = Literal["AgX", "Filmic"]
CyclesRenderMode = Literal["still", "multi_view", "walkthrough"]
WalkthroughPreset = Literal["street_approach", "golden_orbit", "interior_dolly", "full_showcase"]
CyclesJobStatus = Literal["queued", "running", "completed", "failed", "cancelled"]

RESOLUTION_PRESETS: dict[str, tuple[int, int]] = {
    "1080p": (1920, 1080),
    "4k": (3840, 2160),
    "5k": (5120, 2880),
}

QUALITY_PRESETS: dict[str, dict[str, object]] = {
    "draft": {
        "samples": 64,
        "adaptive_threshold": 0.03,
        "max_bounces": 8,
        "diffuse_bounces": 4,
        "glossy_bounces": 4,
        "transmission_bounces": 6,
        "transparent_max_bounces": 6,
        "volume_bounces": 0,
    },
    "studio": {
        "samples": 256,
        "adaptive_threshold": 0.015,
        "max_bounces": 12,
        "diffuse_bounces": 6,
        "glossy_bounces": 6,
        "transmission_bounces": 8,
        "transparent_max_bounces": 8,
        "volume_bounces": 2,
    },
    "print": {
        "samples": 512,
        "adaptive_threshold": 0.008,
        "max_bounces": 16,
        "diffuse_bounces": 8,
        "glossy_bounces": 8,
        "transmission_bounces": 12,
        "transparent_max_bounces": 12,
        "volume_bounces": 2,
    },
}


class CyclesCapabilities(StrictBaseModel):
    """Truthful server capability report for headless Blender Cycles rendering."""

    blender_installed: bool
    blender_path: str | None = None
    blender_version: str | None = None
    ffmpeg_installed: bool
    ffmpeg_path: str | None = None
    cpu_cores: int = Field(strict=True, ge=1)
    default_device: CyclesDevice = "CPU"
    supported_devices: list[CyclesDevice] = Field(default_factory=lambda: ["CPU"])
    max_width_px: int = 5120
    max_height_px: int = 2880
    max_samples: int = 2048
    install_hint: str
    disclaimer: str = ILLUSTRATIVE_LABEL


class CyclesRenderSettings(StrictBaseModel):
    """Global illumination, ray-tracing, reflection, and denoiser parameters for Cycles."""

    quality_preset: CyclesQualityPreset = "studio"
    resolution_preset: CyclesResolutionPreset = "4k"
    width_px: int = Field(default=3840, strict=True, ge=320, le=5120)
    height_px: int = Field(default=2160, strict=True, ge=180, le=2880)
    samples: int = Field(default=256, strict=True, ge=8, le=2048)
    adaptive_sampling: bool = True
    adaptive_threshold: float = Field(default=0.015, ge=0.001, le=0.2)
    use_denoising: bool = True
    denoiser: Literal["OPENIMAGEDENOISE", "OPTIX", "NONE"] = "OPENIMAGEDENOISE"
    max_bounces: int = Field(default=12, strict=True, ge=2, le=32)
    diffuse_bounces: int = Field(default=6, strict=True, ge=0, le=16)
    glossy_bounces: int = Field(default=6, strict=True, ge=0, le=16)
    transmission_bounces: int = Field(default=8, strict=True, ge=0, le=16)
    transparent_max_bounces: int = Field(default=8, strict=True, ge=0, le=16)
    volume_bounces: int = Field(default=2, strict=True, ge=0, le=8)
    sample_clamp_indirect: float = Field(default=10.0, ge=0.0, le=100.0)
    glass_ior: float = Field(default=1.52, ge=1.0, le=2.5)
    glass_roughness: float = Field(default=0.03, ge=0.0, le=0.5)
    reflection_strength: float = Field(default=1.0, ge=0.1, le=2.0)
    view_transform: CyclesViewTransform = "AgX"
    look: str = "AgX - Medium High Contrast"
    exposure_ev: float = Field(default=0.0, ge=-5.0, le=5.0)
    lighting_mode: CyclesLightingMode = "golden"
    sun_elevation_deg: float | None = Field(default=None, ge=-10.0, le=90.0)
    sun_azimuth_deg: float | None = Field(default=None, ge=0.0, le=360.0)
    device: CyclesDevice = "CPU"
    cpu_threads: int = Field(default=0, strict=True, ge=0, le=256)
    material_key: str = "limestone"
    facade_style: str = "indian_contemporary"
    include_street_context: bool = True
    include_illustrative_neighbors: bool = True
    stamp_illustrative_watermark: bool = True


class CyclesCameraPose(StrictBaseModel):
    """Dual-coordinate pinhole camera pose matching Three.js (Y-up) and Blender (Z-up)."""

    id: str
    label: str
    blender_position_m: tuple[float, float, float]
    blender_target_m: tuple[float, float, float]
    three_position_m: tuple[float, float, float]
    three_target_m: tuple[float, float, float]
    lens_mm: float = Field(default=32.0, gt=10.0, le=200.0)
    fov_y_deg: float = Field(default=40.0, gt=10.0, lt=110.0)
    fstop: float = Field(default=5.6, ge=1.2, le=22.0)
    use_dof: bool = False


class WalkthroughKeyframe(StrictBaseModel):
    """Single interpolated frame sample along a smooth cinematic walkthrough spline."""

    frame: int = Field(strict=True, ge=1)
    time_sec: float = Field(ge=0.0)
    blender_position_m: tuple[float, float, float]
    blender_target_m: tuple[float, float, float]
    three_position_m: tuple[float, float, float]
    three_target_m: tuple[float, float, float]
    lens_mm: float = Field(default=28.0, gt=10.0, le=200.0)


class WalkthroughPlan(StrictBaseModel):
    """Deterministic spline camera trajectory derived purely from BuildingModel bounds."""

    preset: WalkthroughPreset
    label: str
    duration_sec: float = Field(ge=1.0, le=60.0)
    fps: int = Field(strict=True, ge=12, le=60)
    total_frames: int = Field(strict=True, ge=1)
    keyframes: list[WalkthroughKeyframe]
    description: str


class CyclesRenderRequest(StrictBaseModel):
    """API request to plan, bundle, or execute an Ultra-Realistic Cycles render."""

    model: BuildingModel
    mode: CyclesRenderMode = "still"
    camera_id: str = "front_hero"
    walkthrough_preset: WalkthroughPreset = "street_approach"
    walkthrough_duration_sec: float = Field(default=8.0, ge=2.0, le=30.0)
    walkthrough_fps: int = Field(default=24, strict=True, ge=12, le=60)
    settings: CyclesRenderSettings = Field(default_factory=CyclesRenderSettings)
    exterior_plan: dict | None = None
    has_attached_glb: bool = False
    allow_unvalidated_draft: bool = False


class CyclesSceneSpec(StrictBaseModel):
    """Self-contained JSON specification read by standalone render_cycles.py."""

    schema_version: str = "1.0.0"
    project_id: str
    project_name: str
    model_version: int
    road_side: PlotSide
    north_direction_deg: float
    validation_valid: bool
    validation_issues: list[str] = Field(default_factory=list)
    mode: CyclesRenderMode
    selected_camera_id: str
    has_attached_glb: bool = False
    glb_filename: str | None = None
    is_illustrative: Literal[True] = True
    illustrative_label: str = ILLUSTRATIVE_LABEL
    settings: CyclesRenderSettings
    cameras: list[CyclesCameraPose]
    walkthrough: WalkthroughPlan | None = None
    building_model: dict
    exterior_plan: dict | None = None
    material_palette: dict[str, str]
    notes: list[str] = Field(default_factory=list)


class CyclesJobRecord(StrictBaseModel):
    """Persisted runtime status for an asynchronous local Blender Cycles job."""

    job_id: str
    project_id: str
    mode: CyclesRenderMode
    status: CyclesJobStatus
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None
    progress_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    command_preview: str
    log_tail: str = ""
    error_message: str | None = None
    artifacts: list[str] = Field(default_factory=list)
    is_illustrative: Literal[True] = True
    illustrative_label: str = ILLUSTRATIVE_LABEL
