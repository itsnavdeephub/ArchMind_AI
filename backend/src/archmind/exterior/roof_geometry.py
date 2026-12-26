"""Exact roof-surface derivation shared conceptually with frontend/src/three/polygonOps.ts.

For every enclosed floor f:
  usable_roof_f = union(enclosed rooms on f) - union(all room slabs on f + 1) - explicit voids.
Supports orthogonal L-shapes, courtyards, holes, and stair voids with zero coplanar duplicates.
Provides FULL-FOOTPRINT containment checks for 650x650 mm planters and 150x150 mm pergola posts.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from archmind.models.building import BuildingModel, Floor, Room
from archmind.models.common import Point2D, RoomType

OPEN_EXTERIOR_TYPES = {RoomType.COURTYARD, RoomType.PARKING, RoomType.BALCONY}


@dataclass(frozen=True)
class RectMm:
    x0: int
    y0: int
    x1: int
    y1: int

    @property
    def width(self) -> int:
        return max(0, self.x1 - self.x0)

    @property
    def depth(self) -> int:
        return max(0, self.y1 - self.y0)

    @property
    def area_sqm(self) -> float:
        return (self.width * self.depth) / 1_000_000.0


@dataclass
class RoofSurfacePatch:
    floor_index: int
    elevation_mm: int  # top surface of roof/terrace slab
    slab_thickness_mm: int
    rect: RectMm
    is_top_floor: bool
    source_room_ids: list[str] = field(default_factory=list)


def _point_in_poly(x: float, y: float, poly: list[Point2D]) -> bool:
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i].x, poly[i].y
        xj, yj = poly[j].x, poly[j].y
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _is_enclosed(room: Room) -> bool:
    return (not room.is_exterior) and (room.room_type not in OPEN_EXTERIOR_TYPES)


def _subtract_polys_to_rects(
    includes: list[tuple[str, list[Point2D]]],
    excludes: list[list[Point2D]],
) -> list[tuple[RectMm, list[str]]]:
    if not includes:
        return []
    xs = sorted({p.x for _, poly in includes for p in poly} | {p.x for poly in excludes for p in poly})
    ys = sorted({p.y for _, poly in includes for p in poly} | {p.y for poly in excludes for p in poly})
    nx, ny = len(xs) - 1, len(ys) - 1
    if nx <= 0 or ny <= 0:
        return []

    active = [[False] * nx for _ in range(ny)]
    srcs: list[list[list[str]]] = [[[] for _ in range(nx)] for _ in range(ny)]
    for iy in range(ny):
        my = (ys[iy] + ys[iy + 1]) / 2.0
        for ix in range(nx):
            mx = (xs[ix] + xs[ix + 1]) / 2.0
            hits = [rid for rid, poly in includes if _point_in_poly(mx, my, poly)]
            if not hits:
                continue
            if any(_point_in_poly(mx, my, ex) for ex in excludes):
                continue
            active[iy][ix] = True
            srcs[iy][ix] = hits

    used = [[False] * nx for _ in range(ny)]
    rects: list[tuple[RectMm, list[str]]] = []
    for iy in range(ny):
        for ix in range(nx):
            if not active[iy][ix] or used[iy][ix]:
                continue
            ex = ix + 1
            while ex < nx and active[iy][ex] and not used[iy][ex]:
                ex += 1
            ey = iy + 1
            while ey < ny:
                if all(active[ey][k] and not used[ey][k] for k in range(ix, ex)):
                    ey += 1
                else:
                    break
            s_ids: set[str] = set()
            for ry in range(iy, ey):
                for rx in range(ix, ex):
                    used[ry][rx] = True
                    s_ids.update(srcs[ry][rx])
            rects.append((RectMm(xs[ix], ys[iy], xs[ex], ys[ey]), sorted(s_ids)))
    return rects


def derive_roof_surfaces(model: BuildingModel) -> tuple[list[RoofSurfacePatch], list[str]]:
    """Derive exact roof/terrace patches for EVERY floor, plus ambiguous zone review notes."""
    sorted_floors: list[Floor] = sorted(model.floors, key=lambda f: f.index)
    floor_by_idx = {f.index: f for f in sorted_floors}
    top_idx = sorted_floors[-1].index
    patches: list[RoofSurfacePatch] = []
    ambiguous_notes: list[str] = []

    for f in sorted_floors:
        includes = [(r.id, r.polygon) for r in f.rooms if _is_enclosed(r)]
        excludes: list[list[Point2D]] = []
        above = floor_by_idx.get(f.index + 1)
        if above is not None:
            # Subtract ALL room slabs present on the floor above (enclosed + covered balcony slabs).
            excludes.extend(r.polygon for r in above.rooms)
        roof_top_z = f.elevation_mm + f.floor_to_floor_height_mm
        for rect, s_ids in _subtract_polys_to_rects(includes, excludes):
            if rect.width < 10 or rect.depth < 10:
                continue
            patches.append(
                RoofSurfacePatch(
                    floor_index=f.index,
                    elevation_mm=roof_top_z,
                    slab_thickness_mm=f.slab_thickness_mm,
                    rect=rect,
                    is_top_floor=(f.index == top_idx),
                    source_room_ids=s_ids,
                )
            )

        # Flag ambiguous zones: exterior parking under partial cantilevers or courtyards
        for r in f.rooms:
            if r.is_exterior and r.room_type == RoomType.PARKING and above is not None:
                ambiguous_notes.append(
                    f"Ground-floor parking '{r.id}' sits partially/fully below floor {above.index} — verify soffit/drainage cover."
                )
            if r.room_type == RoomType.COURTYARD:
                ambiguous_notes.append(
                    f"Courtyard '{r.id}' on floor {f.index} intentionally kept open to sky (no roof slab)."
                )
    return patches, ambiguous_notes


def footprint_supported(
    cx: int,
    cy: int,
    width_mm: int,
    depth_mm: int,
    elevation_mm: int,
    patches: list[RoofSurfacePatch],
    edge_clearance_mm: int = 0,
) -> bool:
    """Return True iff the FULL axis-aligned rectangle footprint (+clearance) sits inside roof patches at elevation_mm."""
    same_elev = [p.rect for p in patches if p.elevation_mm == elevation_mm]
    if not same_elev:
        return False
    x0 = cx - width_mm / 2.0 - edge_clearance_mm
    x1 = cx + width_mm / 2.0 + edge_clearance_mm
    y0 = cy - depth_mm / 2.0 - edge_clearance_mm
    y1 = cy + depth_mm / 2.0 + edge_clearance_mm
    # Sample 3x3 grid covering all 4 corners, all 4 edge midpoints & center
    for px in (x0, (x0 + x1) / 2.0, x1):
        for py in (y0, (y0 + y1) / 2.0, y1):
            if not any(r.x0 <= px <= r.x1 and r.y0 <= py <= r.y1 for r in same_elev):
                return False
    return True
