"""Deterministic Blender Z-up & Three.js Y-up camera rigs and Catmull-Rom walkthrough splines."""

from __future__ import annotations

import math

from archmind.cycles.schemas import (
    CyclesCameraPose,
    WalkthroughKeyframe,
    WalkthroughPlan,
    WalkthroughPreset,
)
from archmind.models.building import BuildingModel
from archmind.models.common import PlotSide

MM_TO_M = 0.001
SENSOR_HEIGHT_MM = 24.0  # 36x24 mm full-frame virtual sensor (vertical FOV)


def model_to_blender(x_mm: float, y_mm: float, z_mm: float) -> tuple[float, float, float]:
    """Canonical BuildingModel (X=east, Y=north, Z=up in mm) -> Blender Z-up metres."""
    return (round(x_mm * MM_TO_M, 4), round(y_mm * MM_TO_M, 4), round(z_mm * MM_TO_M, 4))


def blender_to_three(bx: float, by: float, bz: float) -> tuple[float, float, float]:
    """Blender Z-up metres (X=east, Y=north, Z=up) -> Three.js Y-up metres (X=east, Y=up, Z=-north)."""
    return (round(bx, 4), round(bz, 4), round(-by, 4))


def three_to_blender(tx: float, ty: float, tz: float) -> tuple[float, float, float]:
    """Three.js Y-up metres -> Blender Z-up metres."""
    return (round(tx, 4), round(-tz, 4), round(ty, 4))


def lens_mm_from_fov_y(fov_y_deg: float, sensor_height_mm: float = SENSOR_HEIGHT_MM) -> float:
    """Convert vertical FOV (degrees) to full-frame equivalent focal length (mm)."""
    return round(sensor_height_mm / (2.0 * math.tan(math.radians(fov_y_deg) / 2.0)), 2)


def _road_outward_xy(road_side: PlotSide) -> tuple[float, float]:
    """Unit outward vector in Blender XY plane (east=+X, north=+Y)."""
    return {
        PlotSide.EAST: (1.0, 0.0),
        PlotSide.WEST: (-1.0, 0.0),
        PlotSide.NORTH: (0.0, 1.0),
        PlotSide.SOUTH: (0.0, -1.0),
    }[road_side]


def _rot_xy(vx: float, vy: float, deg: float) -> tuple[float, float]:
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return (vx * c - vy * s, vx * s + vy * c)


def _building_bounds_m(model: BuildingModel) -> tuple[float, float, float, float, float]:
    """Return (cx, cy, width_m, depth_m, height_m) in Blender Z-up metres."""
    w = model.plot.width_mm * MM_TO_M
    d = model.plot.depth_mm * MM_TO_M
    top = max(model.floors, key=lambda f: f.index)
    h = (top.elevation_mm + top.floor_to_floor_height_mm + 950) * MM_TO_M
    return (w * 0.5, d * 0.5, w, d, h)


def _pose(
    cam_id: str,
    label: str,
    b_pos: tuple[float, float, float],
    b_tgt: tuple[float, float, float],
    fov_y_deg: float = 40.0,
    fstop: float = 5.6,
    use_dof: bool = False,
) -> CyclesCameraPose:
    return CyclesCameraPose(
        id=cam_id,
        label=label,
        blender_position_m=(round(b_pos[0], 4), round(b_pos[1], 4), round(b_pos[2], 4)),
        blender_target_m=(round(b_tgt[0], 4), round(b_tgt[1], 4), round(b_tgt[2], 4)),
        three_position_m=blender_to_three(*b_pos),
        three_target_m=blender_to_three(*b_tgt),
        lens_mm=lens_mm_from_fov_y(fov_y_deg),
        fov_y_deg=fov_y_deg,
        fstop=fstop,
        use_dof=use_dof,
    )


def _living_interior_pose(model: BuildingModel) -> CyclesCameraPose:
    """Compute eye-level interior architectural camera inside the largest living room."""
    f0 = min(model.floors, key=lambda f: f.index)
    rooms = f0.rooms or []
    living = next(
        (r for r in rooms if r.room_type in ("living", "living_dining")),
        next((r for r in rooms if not r.is_exterior), None),
    )
    z_eye = (f0.elevation_mm + 1450) * MM_TO_M
    if not living or not living.polygon:
        cx, cy, _, _, _ = _building_bounds_m(model)
        return _pose("interior_living", "Interior Living View", (cx - 2.2, cy - 2.2, z_eye), (cx + 1.5, cy + 1.5, z_eye - 0.1), fov_y_deg=50.0, fstop=4.0)

    xs = [p.x * MM_TO_M for p in living.polygon]
    ys = [p.y * MM_TO_M for p in living.polygon]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    inset_x = min(0.55, (max_x - min_x) * 0.18)
    inset_y = min(0.55, (max_y - min_y) * 0.18)
    return _pose(
        "interior_living",
        f"Interior — {living.name}",
        (min_x + inset_x, min_y + inset_y, z_eye),
        (max_x - inset_x, max_y - inset_y, z_eye - 0.12),
        fov_y_deg=52.0,
        fstop=4.0,
    )


def build_cycles_cameras(model: BuildingModel) -> list[CyclesCameraPose]:
    """Return 6 architectural Cycles camera rigs aligned to plot.road_side."""
    cx, cy, w, d, h = _building_bounds_m(model)
    fx, fy = _road_outward_xy(model.plot.road_side)
    front_span = d if model.plot.road_side in (PlotSide.EAST, PlotSide.WEST) else w
    half_depth = (w if model.plot.road_side in (PlotSide.EAST, PlotSide.WEST) else d) * 0.5

    # Match street-level framing (~40 deg vertical FOV fitting gate + full facade + pergola)
    fov = 40.0
    fit_h = max(h + 1.2, front_span * 0.58)
    pull = max(11.5, (fit_h * 0.5) / math.tan(math.radians(fov) / 2.0) * 1.18)
    dist = half_depth + pull

    fr_x, fr_y = _rot_xy(fx, fy, -34.0)
    fl_x, fl_y = _rot_xy(fx, fy, +34.0)
    ae_x, ae_y = _rot_xy(fx, fy, +24.0)

    tgt_mid = (cx, cy, max(2.2, h * 0.44))
    return [
        _pose(
            "front_hero",
            "Street Hero (1.6 m eye level)",
            (cx + fx * dist, cy + fy * dist, 1.65),
            (cx, cy, max(2.3, h * 0.46)),
            fov_y_deg=fov,
            fstop=8.0,
        ),
        _pose(
            "three_quarter_hero",
            "3/4 Architectural Hero",
            (cx + fr_x * (dist * 1.02), cy + fr_y * (dist * 1.02), max(2.4, h * 0.42)),
            tgt_mid,
            fov_y_deg=38.0,
            fstop=5.6,
        ),
        _pose(
            "dusk_facade",
            "Golden / Dusk Facade Close-Up",
            (cx + fl_x * (dist * 0.88), cy + fl_y * (dist * 0.88), 2.1),
            (cx, cy, max(2.5, h * 0.5)),
            fov_y_deg=35.0,
            fstop=4.0,
            use_dof=True,
        ),
        _pose(
            "rear_garden",
            "Rear / Courtyard View",
            (cx - fx * (dist * 0.96), cy - fy * (dist * 0.96), 2.2),
            tgt_mid,
            fov_y_deg=42.0,
            fstop=5.6,
        ),
        _pose(
            "aerial_overview",
            "Aerial Drone Overview",
            (cx + ae_x * (dist * 0.98), cy + ae_y * (dist * 0.98), max(11.0, h * 2.15)),
            (cx, cy, h * 0.35),
            fov_y_deg=42.0,
            fstop=8.0,
        ),
        _living_interior_pose(model),
    ]


def _catmull_rom(
    p0: tuple[float, float, float],
    p1: tuple[float, float, float],
    p2: tuple[float, float, float],
    p3: tuple[float, float, float],
    t: float,
) -> tuple[float, float, float]:
    t2 = t * t
    t3 = t2 * t
    out = []
    for i in range(3):
        v = 0.5 * (
            (2.0 * p1[i])
            + (-p0[i] + p2[i]) * t
            + (2.0 * p0[i] - 5.0 * p1[i] + 4.0 * p2[i] - p3[i]) * t2
            + (-p0[i] + 3.0 * p1[i] - 3.0 * p2[i] + p3[i]) * t3
        )
        out.append(v)
    return (out[0], out[1], out[2])


def _sample_spline(
    control_pts: list[tuple[float, float, float]],
    u: float,
) -> tuple[float, float, float]:
    n = len(control_pts)
    if n == 0:
        return (0.0, 0.0, 1.6)
    if n == 1:
        return control_pts[0]
    u = max(0.0, min(1.0, u))
    seg_count = n - 1
    scaled = u * seg_count
    idx = min(seg_count - 1, int(scaled))
    local_t = scaled - idx
    p0 = control_pts[max(0, idx - 1)]
    p1 = control_pts[idx]
    p2 = control_pts[idx + 1]
    p3 = control_pts[min(n - 1, idx + 2)]
    return _catmull_rom(p0, p1, p2, p3, local_t)


def build_walkthrough_plan(
    model: BuildingModel,
    preset: WalkthroughPreset = "street_approach",
    duration_sec: float = 8.0,
    fps: int = 24,
) -> WalkthroughPlan:
    """Generate smooth, ground-safe cinematic spline keyframes anchored to BuildingModel."""
    cx, cy, w, d, h = _building_bounds_m(model)
    fx, fy = _road_outward_xy(model.plot.road_side)
    # Right vector when standing on road looking toward house (-fx, -fy)
    rx, ry = (-fy, fx)
    half_depth = (w if model.plot.road_side in (PlotSide.EAST, PlotSide.WEST) else d) * 0.5
    front_span = d if model.plot.road_side in (PlotSide.EAST, PlotSide.WEST) else w
    dist_far = half_depth + max(15.0, front_span * 1.45)
    dist_near = half_depth + max(7.0, front_span * 0.55)
    interior = _living_interior_pose(model)

    if preset == "street_approach":
        label = "Street Approach Push-In"
        description = "Eye-level 1.65 m dolly gliding diagonally across the street toward the gate and main facade."
        pos_ctrl = [
            (cx + fx * dist_far - rx * (front_span * 0.55), cy + fy * dist_far - ry * (front_span * 0.55), 1.65),
            (cx + fx * (dist_far * 0.85) - rx * (front_span * 0.18), cy + fy * (dist_far * 0.85) - ry * (front_span * 0.18), 1.68),
            (cx + fx * (dist_near * 1.15) + rx * (front_span * 0.14), cy + fy * (dist_near * 1.15) + ry * (front_span * 0.14), 1.75),
            (cx + fx * dist_near + rx * (front_span * 0.25), cy + fy * dist_near + ry * (front_span * 0.25), 2.1),
        ]
        tgt_ctrl = [
            (cx, cy, max(2.2, h * 0.42)),
            (cx, cy, max(2.4, h * 0.46)),
            (cx + rx * 0.6, cy + ry * 0.6, max(2.7, h * 0.50)),
            (cx + rx * 0.4, cy + ry * 0.4, max(3.0, h * 0.52)),
        ]
        lens_mm = 30.0
    elif preset == "golden_orbit":
        label = "Golden Hour Orbit"
        description = "Slow 160° elevated architectural crane arc sweeping from road frontage around the corner facade."
        r = half_depth + max(13.5, front_span * 1.25)
        pos_ctrl = []
        for ang in (-75.0, -35.0, 0.0, 40.0, 82.0):
            ax, ay = _rot_xy(fx, fy, ang)
            z = 2.6 + (abs(ang) / 85.0) * 3.8 + h * 0.18
            pos_ctrl.append((cx + ax * r, cy + ay * r, z))
        tgt_ctrl = [(cx, cy, h * 0.44)] * len(pos_ctrl)
        lens_mm = 32.0
    elif preset == "interior_dolly":
        label = "Interior Living Dolly"
        description = "Smooth wide-angle interior track gliding through the main ground-floor living space."
        p0 = interior.blender_position_m
        t0 = interior.blender_target_m
        vx, vy = (t0[0] - p0[0], t0[1] - p0[1])
        pos_ctrl = [
            p0,
            (p0[0] + vx * 0.25, p0[1] + vy * 0.25, p0[2]),
            (p0[0] + vx * 0.52, p0[1] + vy * 0.52, p0[2] + 0.04),
            (p0[0] + vx * 0.68, p0[1] + vy * 0.68, p0[2] + 0.06),
        ]
        tgt_ctrl = [
            t0,
            (t0[0] + vx * 0.15, t0[1] + vy * 0.15, t0[2]),
            (t0[0] + vx * 0.30, t0[1] + vy * 0.30, t0[2] + 0.05),
            (t0[0] + vx * 0.40, t0[1] + vy * 0.40, t0[2] + 0.05),
        ]
        lens_mm = 24.0
    else:  # full_showcase
        label = "Full Architectural Showcase"
        description = "Multi-phase cinematic sequence: high aerial reveal → street hero → corner terrace → interior living target."
        ax1, ay1 = _rot_xy(fx, fy, -48.0)
        ax2, ay2 = _rot_xy(fx, fy, +30.0)
        pos_ctrl = [
            (cx + ax1 * (dist_far * 1.1), cy + ay1 * (dist_far * 1.1), max(9.5, h * 1.7)),
            (cx + fx * (dist_far * 0.92), cy + fy * (dist_far * 0.92), 3.4),
            (cx + fx * dist_near, cy + fy * dist_near, 1.75),
            (cx + ax2 * (dist_near * 1.15), cy + ay2 * (dist_near * 1.15), 2.4),
            (cx + ax2 * (dist_far * 0.85), cy + ay2 * (dist_far * 0.85), max(4.2, h * 0.72)),
        ]
        tgt_ctrl = [
            (cx, cy, h * 0.40),
            (cx, cy, h * 0.45),
            (cx, cy, h * 0.48),
            (cx, cy, h * 0.46),
            (cx, cy, h * 0.42),
        ]
        lens_mm = 28.0

    total_frames = max(2, int(round(duration_sec * fps)))
    keyframes: list[WalkthroughKeyframe] = []
    for f in range(1, total_frames + 1):
        u = (f - 1) / float(total_frames - 1)
        bp = _sample_spline(pos_ctrl, u)
        bt = _sample_spline(tgt_ctrl, u)
        # Never clip below pedestrian ground floor
        bp = (bp[0], bp[1], max(1.2, bp[2]))
        keyframes.append(
            WalkthroughKeyframe(
                frame=f,
                time_sec=round((f - 1) / float(fps), 4),
                blender_position_m=(round(bp[0], 4), round(bp[1], 4), round(bp[2], 4)),
                blender_target_m=(round(bt[0], 4), round(bt[1], 4), round(bt[2], 4)),
                three_position_m=blender_to_three(*bp),
                three_target_m=blender_to_three(*bt),
                lens_mm=lens_mm,
            )
        )

    return WalkthroughPlan(
        preset=preset,
        label=label,
        duration_sec=duration_sec,
        fps=fps,
        total_frames=total_frames,
        keyframes=keyframes,
        description=description,
    )
