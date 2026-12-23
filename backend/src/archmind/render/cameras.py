"""Canonical 5 fixed camera views derived purely from BuildingModel bounds and road_side."""

from __future__ import annotations

import math

from archmind.models.building import BuildingModel
from archmind.models.common import PlotSide
from archmind.render.schemas import CameraSpec

MM_TO_M = 0.001


def _model_to_three(x_mm: float, y_mm: float, z_mm: float) -> tuple[float, float, float]:
    """Match frontend/src/three/sceneBuilder.ts right-handed Y-up metres identically."""
    return (x_mm * MM_TO_M, z_mm * MM_TO_M, -y_mm * MM_TO_M)


def _road_outward_xz(road_side: PlotSide) -> tuple[float, float]:
    """Unit vector in Three.js XZ plane pointing outward toward the primary road."""
    return {
        PlotSide.SOUTH: (0.0, 1.0),
        PlotSide.NORTH: (0.0, -1.0),
        PlotSide.EAST: (1.0, 0.0),
        PlotSide.WEST: (-1.0, 0.0),
    }[road_side]


def build_fixed_cameras(
    model: BuildingModel,
    width_px: int = 640,
    height_px: int = 400,
) -> list[CameraSpec]:
    """Return 5 deterministic architectural camera views framing the building cleanly."""
    plot = model.plot
    top_floor = max(model.floors, key=lambda f: f.index)
    building_h_mm = top_floor.elevation_mm + top_floor.floor_to_floor_height_mm + 850

    cx, cy, cz = _model_to_three(plot.width_mm / 2.0, plot.depth_mm / 2.0, building_h_mm * 0.45)
    span_m = max(plot.width_mm, plot.depth_mm) * MM_TO_M
    h_m = building_h_mm * MM_TO_M
    dist = max(14.0, span_m * 1.45 + h_m * 0.4)

    fx, fz = _road_outward_xz(plot.road_side)
    # Right vector in XZ plane when facing from road toward building center (-fx, -fz)
    rx, rz = fz, -fx  # cross((fx, 0, fz), (0, 1, 0)) rotated for front view looking inward

    def rot_xz(vx: float, vz: float, deg: float) -> tuple[float, float]:
        r = math.radians(deg)
        c, s = math.cos(r), math.sin(r)
        return (vx * c - vz * s, vx * s + vz * c)

    fr_x, fr_z = rot_xz(fx, fz, -38.0)
    fl_x, fl_z = rot_xz(fx, fz, +38.0)
    ae_x, ae_z = rot_xz(fx, fz, +25.0)
    _ = (rx, rz)

    return [
        CameraSpec(
            id="front_elevation",
            label="Front Elevation (Road Side)",
            position_m=(round(cx + fx * dist, 3), round(cy + h_m * 0.12, 3), round(cz + fz * dist, 3)),
            target_m=(round(cx, 3), round(cy, 3), round(cz, 3)),
            fov_y_deg=38.0,
            width_px=width_px,
            height_px=height_px,
        ),
        CameraSpec(
            id="rear_elevation",
            label="Rear Elevation",
            position_m=(round(cx - fx * dist, 3), round(cy + h_m * 0.12, 3), round(cz - fz * dist, 3)),
            target_m=(round(cx, 3), round(cy, 3), round(cz, 3)),
            fov_y_deg=38.0,
            width_px=width_px,
            height_px=height_px,
        ),
        CameraSpec(
            id="iso_front_right",
            label="3/4 Front-Right Perspective",
            position_m=(round(cx + fr_x * dist * 1.05, 3), round(h_m * 1.35 + 3.0, 3), round(cz + fr_z * dist * 1.05, 3)),
            target_m=(round(cx, 3), round(cy * 0.9, 3), round(cz, 3)),
            fov_y_deg=42.0,
            width_px=width_px,
            height_px=height_px,
        ),
        CameraSpec(
            id="iso_front_left",
            label="3/4 Front-Left Perspective",
            position_m=(round(cx + fl_x * dist * 1.05, 3), round(h_m * 1.35 + 3.0, 3), round(cz + fl_z * dist * 1.05, 3)),
            target_m=(round(cx, 3), round(cy * 0.9, 3), round(cz, 3)),
            fov_y_deg=42.0,
            width_px=width_px,
            height_px=height_px,
        ),
        CameraSpec(
            id="aerial_overview",
            label="Aerial Overview",
            position_m=(round(cx + ae_x * dist * 0.9, 3), round(dist * 1.15, 3), round(cz + ae_z * dist * 0.9, 3)),
            target_m=(round(cx, 3), round(cy * 0.6, 3), round(cz, 3)),
            fov_y_deg=45.0,
            width_px=width_px,
            height_px=height_px,
        ),
    ]
