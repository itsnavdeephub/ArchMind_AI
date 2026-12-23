"""Deterministic pinhole Z-buffer rasterizer emitting RGB, depth, edge, and opening mask passes.

Uses the exact same right-handed Y-up metre coordinates and analytical wall opening
splits as frontend/src/three/sceneBuilder.ts.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from archmind.models.building import BuildingModel, Wall
from archmind.models.common import WallKind
from archmind.render.schemas import CameraSpec

MM_TO_M = 0.001

# Semantic RGB base colors (matching architectural drafting readability)
CAT_PLOT = 1
CAT_FLOOR = 2
CAT_WALL_EXT = 3
CAT_WALL_INT = 4
CAT_DOOR = 5
CAT_WINDOW = 6
CAT_STAIR = 7
CAT_ROOF = 8

BASE_COLORS: dict[int, tuple[int, int, int]] = {
    0: (224, 234, 242),  # sky background
    CAT_PLOT: (213, 222, 204),
    CAT_FLOOR: (220, 208, 186),
    CAT_WALL_EXT: (242, 239, 232),
    CAT_WALL_INT: (226, 222, 214),
    CAT_DOOR: (139, 90, 43),
    CAT_WINDOW: (116, 182, 208),
    CAT_STAIR: (186, 180, 170),
    CAT_ROOF: (196, 190, 180),
}


@dataclass(frozen=True)
class Triangle:
    v0: tuple[float, float, float]
    v1: tuple[float, float, float]
    v2: tuple[float, float, float]
    obj_id: int
    cat_id: int
    normal: tuple[float, float, float]


@dataclass
class RenderedPassSet:
    camera: CameraSpec
    rgb: np.ndarray            # (H, W, 3) uint8
    depth_u8: np.ndarray       # (H, W) uint8 (near=255, far=0, bg=0)
    edge_u8: np.ndarray        # (H, W) uint8 (255 on wall/opening/silhouette edges, 0 elsewhere)
    opening_mask: np.ndarray   # (H, W) uint8 (255 on door/window pixels, 0 elsewhere)
    cat_map: np.ndarray        # (H, W) int32
    obj_map: np.ndarray        # (H, W) int32


def _m2t(x_mm: float, y_mm: float, z_mm: float) -> tuple[float, float, float]:
    return (x_mm * MM_TO_M, z_mm * MM_TO_M, -y_mm * MM_TO_M)


def _split_wall_panels(wall_len: float, wall_h: float, openings: list[tuple[float, float, float, float]]) -> list[tuple[float, float, float, float]]:
    if not openings:
        return [(0.0, wall_len, 0.0, wall_h)]
    cuts = sorted({0.0, wall_len, *(max(0.0, min(wall_len, op[0])) for op in openings), *(max(0.0, min(wall_len, op[1])) for op in openings)})
    panels: list[tuple[float, float, float, float]] = []
    for i in range(len(cuts) - 1):
        s0, s1 = cuts[i], cuts[i + 1]
        if s1 - s0 <= 0.5:
            continue
        mid = (s0 + s1) / 2.0
        blocking = sorted((op for op in openings if op[0] <= mid <= op[1]), key=lambda o: o[2])
        cz = 0.0
        for op in blocking:
            if op[2] > cz + 0.5:
                panels.append((s0, s1, cz, min(op[2], wall_h)))
            cz = max(cz, op[3])
        if cz < wall_h - 0.5:
            panels.append((s0, s1, cz, wall_h))
    return panels


def _append_oriented_box(
    tris: list[Triangle],
    corners_m: list[tuple[float, float, float]],
    obj_id: int,
    cat_id: int,
) -> None:
    """Emit 12 triangles for a hexahedron given bottom 0..3 and top 4..7 corners."""
    faces = (
        (0, 3, 2, 1),  # bottom
        (4, 5, 6, 7),  # top
        (0, 1, 5, 4),  # side 0
        (1, 2, 6, 5),  # side 1
        (2, 3, 7, 6),  # side 2
        (3, 0, 4, 7),  # side 3
    )
    for a, b, c, d in faces:
        p0, p1, p2 = corners_m[a], corners_m[b], corners_m[c]
        ux, uy, uz = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
        vx, vy, vz = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        ln = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
        n = (nx / ln, ny / ln, nz / ln)
        tris.append(Triangle(corners_m[a], corners_m[b], corners_m[c], obj_id, cat_id, n))
        tris.append(Triangle(corners_m[a], corners_m[c], corners_m[d], obj_id, cat_id, n))


def _wall_box_corners(wall: Wall, elev_mm: float, s0: float, s1: float, z0: float, z1: float, thickness_mm: float) -> list[tuple[float, float, float]]:
    dx = wall.end.x - wall.start.x
    dy = wall.end.y - wall.start.y
    length = math.hypot(dx, dy)
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    ht = thickness_mm / 2.0

    def pt(s: float, t: float, z: float) -> tuple[float, float, float]:
        return _m2t(wall.start.x + ux * s + nx * t, wall.start.y + uy * s + ny * t, elev_mm + z)

    return [
        pt(s0, -ht, z0), pt(s1, -ht, z0), pt(s1, ht, z0), pt(s0, ht, z0),
        pt(s0, -ht, z1), pt(s1, -ht, z1), pt(s1, ht, z1), pt(s0, ht, z1),
    ]


def extract_building_triangles(model: BuildingModel, include_roof: bool = True) -> list[Triangle]:
    """Build exact 3D triangles for plot, floors, walls (split around openings), doors, windows, stairs, roof."""
    tris: list[Triangle] = []
    next_id = 1

    # Plot base slab
    pw, pd = model.plot.width_mm, model.plot.depth_mm
    _append_oriented_box(
        tris,
        [
            _m2t(0, 0, -80), _m2t(pw, 0, -80), _m2t(pw, pd, -80), _m2t(0, pd, -80),
            _m2t(0, 0, 0), _m2t(pw, 0, 0), _m2t(pw, pd, 0), _m2t(0, pd, 0),
        ],
        obj_id=next_id,
        cat_id=CAT_PLOT,
    )
    next_id += 1

    sorted_floors = sorted(model.floors, key=lambda f: f.index)
    for floor in sorted_floors:
        elev = floor.elevation_mm
        slab = floor.slab_thickness_mm
        # Floor slabs per room bbox (exact for rectangular; concave rooms use fan/triangulation? Use bbox or ear?)
        for room in floor.rooms:
            xs = [p.x for p in room.polygon]
            ys = [p.y for p in room.polygon]
            # Use simple axis-aligned box for rectangular rooms, bounding box skipped? Triangulate polygon cleanly!
            pts = room.polygon
            top_pts = [_m2t(p.x, p.y, elev) for p in pts]
            bot_pts = [_m2t(p.x, p.y, elev - slab) for p in pts]
            # Compute room floor plate using exact quad when 4-vertex rect else ear/fan from first vertex
            if len(pts) == 4 and len(set(xs)) == 2 and len(set(ys)) == 2:
                _append_oriented_box(tris, bot_pts + top_pts, obj_id=next_id, cat_id=CAT_FLOOR)
            else:
                for k in range(1, len(pts) - 1):
                    tris.append(Triangle(top_pts[0], top_pts[k], top_pts[k + 1], next_id, CAT_FLOOR, (0.0, 1.0, 0.0)))
            next_id += 1

        openings_by_wall: dict[str, list[tuple[float, float, float, float]]] = {}
        wall_by_id = {w.id: w for w in floor.walls}
        for d in floor.doors:
            openings_by_wall.setdefault(d.wall_id, []).append(
                (float(d.offset_mm), float(d.offset_mm + d.width_mm), 0.0, float(d.height_mm))
            )
        for win in floor.windows:
            openings_by_wall.setdefault(win.wall_id, []).append(
                (float(win.offset_mm), float(win.offset_mm + win.width_mm), float(win.sill_height_mm), float(win.sill_height_mm + win.height_mm))
            )

        for wall in floor.walls:
            length = math.hypot(wall.end.x - wall.start.x, wall.end.y - wall.start.y)
            if length <= 0:
                continue
            cat = CAT_WALL_EXT if wall.kind in (WallKind.EXTERIOR, WallKind.PARAPET) else CAT_WALL_INT
            for s0, s1, z0, z1 in _split_wall_panels(length, float(wall.height_mm), openings_by_wall.get(wall.id, [])):
                _append_oriented_box(
                    tris,
                    _wall_box_corners(wall, elev, s0, s1, z0, z1, float(wall.thickness_mm)),
                    obj_id=next_id,
                    cat_id=cat,
                )
            next_id += 1

        # Doors recessed slightly inside wall thickness for crisp depth edges
        for d in floor.doors:
            wall = wall_by_id.get(d.wall_id)
            if wall is None:
                continue
            _append_oriented_box(
                tris,
                _wall_box_corners(wall, elev, d.offset_mm, d.offset_mm + d.width_mm, 0.0, d.height_mm, max(60.0, wall.thickness_mm * 0.55)),
                obj_id=next_id,
                cat_id=CAT_DOOR,
            )
            next_id += 1

        # Windows recessed slightly inside wall thickness for crisp frame silhouette edges
        for win in floor.windows:
            wall = wall_by_id.get(win.wall_id)
            if wall is None:
                continue
            _append_oriented_box(
                tris,
                _wall_box_corners(
                    wall,
                    elev,
                    win.offset_mm,
                    win.offset_mm + win.width_mm,
                    win.sill_height_mm,
                    win.sill_height_mm + win.height_mm,
                    max(50.0, wall.thickness_mm * 0.45),
                ),
                obj_id=next_id,
                cat_id=CAT_WINDOW,
            )
            next_id += 1

    # Stairs
    for st in model.stairs:
        xs = [p.x for p in st.footprint]
        ys = [p.y for p in st.footprint]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        from_fl = next((f for f in sorted_floors if f.index == st.from_floor_index), sorted_floors[0])
        to_fl = next((f for f in sorted_floors if f.index == st.to_floor_index), sorted_floors[-1])
        base_z = from_fl.elevation_mm
        rise = (to_fl.elevation_mm - from_fl.elevation_mm) / max(1, st.riser_count)
        along_x = (x1 - x0) >= (y1 - y0)
        steps = min(st.riser_count, 20)
        for i in range(steps):
            sx0 = x0 + ((x1 - x0) * i) / steps if along_x else x0
            sx1 = x0 + ((x1 - x0) * (i + 1)) / steps if along_x else x1
            sy0 = y0 if along_x else y0 + ((y1 - y0) * i) / steps
            sy1 = y1 if along_x else y0 + ((y1 - y0) * (i + 1)) / steps
            sz1 = base_z + (i + 1) * (rise * st.riser_count / steps)
            _append_oriented_box(
                tris,
                [
                    _m2t(sx0, sy0, base_z), _m2t(sx1, sy0, base_z), _m2t(sx1, sy1, base_z), _m2t(sx0, sy1, base_z),
                    _m2t(sx0, sy0, sz1), _m2t(sx1, sy0, sz1), _m2t(sx1, sy1, sz1), _m2t(sx0, sy1, sz1),
                ],
                obj_id=next_id,
                cat_id=CAT_STAIR,
            )
        next_id += 1

    # Flat roof + parapet rim on top floor
    if include_roof:
        top = sorted_floors[-1]
        roof_base = top.elevation_mm + top.floor_to_floor_height_mm - top.slab_thickness_mm
        for room in top.rooms:
            if room.is_exterior:
                continue
            pts = room.polygon
            xs = [p.x for p in pts]
            ys = [p.y for p in pts]
            top_pts = [_m2t(p.x, p.y, roof_base + top.slab_thickness_mm) for p in pts]
            bot_pts = [_m2t(p.x, p.y, roof_base) for p in pts]
            if len(pts) == 4 and len(set(xs)) == 2 and len(set(ys)) == 2:
                _append_oriented_box(tris, bot_pts + top_pts, obj_id=next_id, cat_id=CAT_ROOF)
                next_id += 1
        for wall in top.walls:
            if wall.kind != WallKind.EXTERIOR:
                continue
            length = math.hypot(wall.end.x - wall.start.x, wall.end.y - wall.start.y)
            if length > 0:
                _append_oriented_box(
                    tris,
                    _wall_box_corners(wall, roof_base + top.slab_thickness_mm, 0, length, 0, 850, float(wall.thickness_mm)),
                    obj_id=next_id,
                    cat_id=CAT_ROOF,
                )
                next_id += 1

    return tris


def _camera_basis(cam: CameraSpec) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    pos = np.array(cam.position_m, dtype=np.float64)
    tgt = np.array(cam.target_m, dtype=np.float64)
    fwd = tgt - pos
    fwd /= np.linalg.norm(fwd)
    up_hint = np.array(cam.up, dtype=np.float64)
    if abs(float(np.dot(fwd, up_hint))) > 0.99:
        up_hint = np.array([0.0, 0.0, -1.0], dtype=np.float64)
    right = np.cross(fwd, up_hint)
    right /= np.linalg.norm(right)
    up = np.cross(right, fwd)
    return pos, right, up, fwd


def render_camera_passes(
    model: BuildingModel,
    cam: CameraSpec,
    include_roof: bool = True,
) -> RenderedPassSet:
    """Rasterize RGB, normalized depth, structural edge map, and opening mask for one camera."""
    tris = extract_building_triangles(model, include_roof=include_roof)
    w, h = cam.width_px, cam.height_px
    pos, right, up, fwd = _camera_basis(cam)
    focal = (h / 2.0) / math.tan(math.radians(cam.fov_y_deg) / 2.0)
    cx, cy = w / 2.0, h / 2.0

    zbuf = np.full((h, w), np.inf, dtype=np.float32)
    rgb = np.full((h, w, 3), BASE_COLORS[0], dtype=np.uint8)
    cat_map = np.zeros((h, w), dtype=np.int32)
    obj_map = np.zeros((h, w), dtype=np.int32)

    light_dir = np.array([0.55, 0.72, 0.42], dtype=np.float64)
    light_dir /= np.linalg.norm(light_dir)

    for tri in tris:
        verts = np.array([tri.v0, tri.v1, tri.v2], dtype=np.float64) - pos
        xc = verts @ right
        yc = verts @ up
        zc = verts @ fwd
        if np.any(zc <= 0.15):
            continue

        u = cx + (xc / zc) * focal
        v = cy - (yc / zc) * focal

        min_u = max(0, int(math.floor(float(u.min()))))
        max_u = min(w - 1, int(math.ceil(float(u.max()))))
        min_v = max(0, int(math.floor(float(v.min()))))
        max_v = min(h - 1, int(math.ceil(float(v.max()))))
        if min_u > max_u or min_v > max_v:
            continue

        denom = (v[1] - v[2]) * (u[0] - u[2]) + (u[2] - u[1]) * (v[0] - v[2])
        if abs(denom) < 1e-6:
            continue

        grid_u, grid_v = np.meshgrid(
            np.arange(min_u, max_u + 1, dtype=np.float64) + 0.5,
            np.arange(min_v, max_v + 1, dtype=np.float64) + 0.5,
        )
        w0 = ((v[1] - v[2]) * (grid_u - u[2]) + (u[2] - u[1]) * (grid_v - v[2])) / denom
        w1 = ((v[2] - v[0]) * (grid_u - u[2]) + (u[0] - u[2]) * (grid_v - v[2])) / denom
        w2 = 1.0 - w0 - w1
        inside = (w0 >= -1e-4) & (w1 >= -1e-4) & (w2 >= -1e-4)
        if not np.any(inside):
            continue

        inv_z = w0 / zc[0] + w1 / zc[1] + w2 / zc[2]
        depth_px = np.where(inside, 1.0 / np.maximum(inv_z, 1e-6), np.inf).astype(np.float32)

        sub_z = zbuf[min_v : max_v + 1, min_u : max_u + 1]
        closer = depth_px < sub_z
        if not np.any(closer):
            continue

        sub_z[closer] = depth_px[closer]
        sub_cat = cat_map[min_v : max_v + 1, min_u : max_u + 1]
        sub_obj = obj_map[min_v : max_v + 1, min_u : max_u + 1]
        sub_cat[closer] = tri.cat_id
        sub_obj[closer] = tri.obj_id

        base_c = BASE_COLORS[tri.cat_id]
        n = np.array(tri.normal, dtype=np.float64)
        lambert = abs(float(np.dot(n, light_dir)))
        shade = 0.58 + 0.42 * lambert
        shaded = tuple(min(255, int(round(ch * shade))) for ch in base_c)
        sub_rgb = rgb[min_v : max_v + 1, min_u : max_u + 1]
        sub_rgb[closer] = shaded

    # Normalized depth map (ControlNet convention: near=255 white, far=0 black)
    finite = np.isfinite(zbuf)
    depth_u8 = np.zeros((h, w), dtype=np.uint8)
    if np.any(finite):
        d_min = float(zbuf[finite].min())
        d_max = float(zbuf[finite].max())
        span = max(1e-3, d_max - d_min)
        norm = np.clip((d_max - zbuf[finite]) / span, 0.0, 1.0)
        depth_u8[finite] = (40.0 + norm * 215.0).astype(np.uint8)

    # Exact structural edge map from object boundaries + depth discontinuities
    edge = np.zeros((h, w), dtype=bool)
    edge[:, :-1] |= obj_map[:, :-1] != obj_map[:, 1:]
    edge[:, 1:] |= obj_map[:, :-1] != obj_map[:, 1:]
    edge[:-1, :] |= obj_map[:-1, :] != obj_map[1:, :]
    edge[1:, :] |= obj_map[:-1, :] != obj_map[1:, :]

    # Catch subtle creases inside the same object via depth gradient
    dz_x = np.abs(np.diff(depth_u8.astype(np.int16), axis=1))
    dz_y = np.abs(np.diff(depth_u8.astype(np.int16), axis=0))
    edge[:, :-1] |= dz_x > 18
    edge[:-1, :] |= dz_y > 18
    edge_u8 = np.where(edge, 255, 0).astype(np.uint8)

    opening_mask = np.where((cat_map == CAT_DOOR) | (cat_map == CAT_WINDOW), 255, 0).astype(np.uint8)

    return RenderedPassSet(
        camera=cam,
        rgb=rgb,
        depth_u8=depth_u8,
        edge_u8=edge_u8,
        opening_mask=opening_mask,
        cat_map=cat_map,
        obj_map=obj_map,
    )
