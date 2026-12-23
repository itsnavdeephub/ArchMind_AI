"""Exact 2D polygon geometry helpers for integer-mm building model validation.

Uses exact rational arithmetic (fractions.Fraction) for polygon simplicity,
point-in-polygon, containment, and positive-area overlap predicates so shared
walls and touching corners never suffer floating-point epsilon bugs.
"""

from __future__ import annotations

import math
from decimal import Decimal
from fractions import Fraction
from typing import Literal

from archmind.models.common import Point2D

Point = tuple[Fraction, Fraction]
Polygon = list[Point]
PointLocation = Literal["inside", "boundary", "outside"]


def to_point(pt: Point2D) -> Point:
    """Convert an integer-mm Point2D model to an exact rational point."""
    return (Fraction(pt.x), Fraction(pt.y))


def to_polygon(pts: list[Point2D]) -> Polygon:
    """Convert a list of Point2D models to an exact rational polygon."""
    return [to_point(pt) for pt in pts]


def rect_polygon(min_x: int, min_y: int, max_x: int, max_y: int) -> Polygon:
    """Construct an axis-aligned CCW rectangle polygon."""
    return [
        (Fraction(min_x), Fraction(min_y)),
        (Fraction(max_x), Fraction(min_y)),
        (Fraction(max_x), Fraction(max_y)),
        (Fraction(min_x), Fraction(max_y)),
    ]


def signed_area_2x(poly: Polygon) -> Fraction:
    """Return twice the signed shoelace area (>0 CCW, <0 CW, 0 degenerate)."""
    total = Fraction(0)
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        total += x1 * y2 - x2 * y1
    return total


def polygon_area_mm2(poly: Polygon) -> float:
    """Return absolute polygon area in square millimetres."""
    return float(abs(signed_area_2x(poly)) / 2)


def orient(a: Point, b: Point, c: Point) -> Fraction:
    """Cross product of vectors (b - a) and (c - a)."""
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def on_segment(a: Point, b: Point, p: Point) -> bool:
    """Return True if p lies on closed segment ab."""
    if orient(a, b, p) != 0:
        return False
    return (
        min(a[0], b[0]) <= p[0] <= max(a[0], b[0])
        and min(a[1], b[1]) <= p[1] <= max(a[1], b[1])
    )


def segments_proper_cross(a: Point, b: Point, c: Point, d: Point) -> bool:
    """Return True if closed segments ab and cd cross strictly at an interior point."""
    o1 = orient(a, b, c)
    o2 = orient(a, b, d)
    o3 = orient(c, d, a)
    o4 = orient(c, d, b)
    return (o1 * o2 < 0) and (o3 * o4 < 0)


def segment_intersection_points(a: Point, b: Point, c: Point, d: Point) -> list[Point]:
    """Return all intersection endpoints between closed segments ab and cd."""
    rx, ry = b[0] - a[0], b[1] - a[1]
    sx, sy = d[0] - c[0], d[1] - c[1]
    denom = rx * sy - ry * sx

    if denom == 0:
        if orient(a, b, c) != 0:
            return []
        pts: list[Point] = []
        for candidate in (a, b):
            if on_segment(c, d, candidate) and candidate not in pts:
                pts.append(candidate)
        for candidate in (c, d):
            if on_segment(a, b, candidate) and candidate not in pts:
                pts.append(candidate)
        return pts

    qpx, qpy = c[0] - a[0], c[1] - a[1]
    t = (qpx * sy - qpy * sx) / denom
    u = (qpx * ry - qpy * rx) / denom
    if 0 <= t <= 1 and 0 <= u <= 1:
        return [(a[0] + t * rx, a[1] + t * ry)]
    return []


def check_simple_polygon(poly: Polygon) -> str | None:
    """Return None if poly is a valid non-degenerate simple polygon, else an error reason."""
    n = len(poly)
    if n < 3:
        return f"has only {n} vertex/vertices (minimum 3 required)"

    seen: set[Point] = set()
    for idx, pt in enumerate(poly):
        if pt in seen:
            return f"contains duplicate vertex ({int(pt[0])}, {int(pt[1])}) at index {idx}"
        seen.add(pt)

    for i in range(n):
        a = poly[i]
        b = poly[(i + 1) % n]
        if a == b:
            return f"contains zero-length edge at index {i}"

    if all(orient(poly[0], poly[1], poly[k]) == 0 for k in range(2, n)):
        return "has zero area (collinear vertices)"

    # Adjacent edges must not fold back over one another.
    for i in range(n):
        prev_pt = poly[(i - 1) % n]
        curr_pt = poly[i]
        next_pt = poly[(i + 1) % n]
        if on_segment(prev_pt, curr_pt, next_pt) or on_segment(curr_pt, next_pt, prev_pt):
            return f"has overlapping consecutive edges meeting at vertex index {i}"

    # Non-adjacent edges must not intersect or touch (checked before signed_area_2x
    # so symmetric bow-ties report self-intersection rather than zero area).
    for i in range(n):
        a1, a2 = poly[i], poly[(i + 1) % n]
        for j in range(i + 1, n):
            if j == i + 1 or (i == 0 and j == n - 1):
                continue
            b1, b2 = poly[j], poly[(j + 1) % n]
            if segment_intersection_points(a1, a2, b1, b2):
                return f"is self-intersecting between edge {i} and edge {j}"

    if signed_area_2x(poly) == 0:
        return "has zero area (collinear vertices)"

    return None


def bbox(poly: Polygon) -> tuple[Fraction, Fraction, Fraction, Fraction]:
    """Return (min_x, min_y, max_x, max_y) for a non-empty polygon."""
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return (min(xs), min(ys), max(xs), max(ys))


def point_in_polygon(p: Point, poly: Polygon) -> PointLocation:
    """Classify p as 'inside', 'boundary', or 'outside' relative to simple polygon poly."""
    n = len(poly)
    for i in range(n):
        if on_segment(poly[i], poly[(i + 1) % n], p):
            return "boundary"

    inside = False
    px, py = p
    for i in range(n):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % n]
        if (ay > py) != (by > py):
            x_intersect = ax + (bx - ax) * (py - ay) / (by - ay)
            if x_intersect > px:
                inside = not inside
    return "inside" if inside else "outside"


def _split_edge_by_polygon(a: Point, b: Point, poly: Polygon) -> list[tuple[Point, Point]]:
    """Split segment ab at every intersection point with edges of poly."""
    pts: list[Point] = [a, b]
    n = len(poly)
    for i in range(n):
        c, d = poly[i], poly[(i + 1) % n]
        for ip in segment_intersection_points(a, b, c, d):
            if ip not in pts:
                pts.append(ip)

    dx = b[0] - a[0]
    dy = b[1] - a[1]
    denom = dx * dx + dy * dy
    pts.sort(key=lambda p: ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / denom)
    return [(pts[k], pts[k + 1]) for k in range(len(pts) - 1) if pts[k] != pts[k + 1]]


def polygon_contains_polygon(outer: Polygon, inner: Polygon) -> bool:
    """Return True if simple polygon outer contains inner (shared boundaries allowed)."""
    o_min_x, o_min_y, o_max_x, o_max_y = bbox(outer)
    i_min_x, i_min_y, i_max_x, i_max_y = bbox(inner)
    if i_min_x < o_min_x or i_max_x > o_max_x or i_min_y < o_min_y or i_max_y > o_max_y:
        return False

    for pt in inner:
        if point_in_polygon(pt, outer) == "outside":
            return False

    n = len(inner)
    for i in range(n):
        a, b = inner[i], inner[(i + 1) % n]
        for s0, s1 in _split_edge_by_polygon(a, b, outer):
            mid = ((s0[0] + s1[0]) / 2, (s0[1] + s1[1]) / 2)
            if point_in_polygon(mid, outer) == "outside":
                return False
    return True


def interior_point(poly: Polygon) -> Point:
    """Return a point guaranteed to lie strictly inside a simple polygon via an ear triangle."""
    work = list(poly)
    if signed_area_2x(work) < 0:
        work.reverse()

    n = len(work)
    if n == 3:
        return (
            (work[0][0] + work[1][0] + work[2][0]) / 3,
            (work[0][1] + work[1][1] + work[2][1]) / 3,
        )

    for i in range(n):
        prev_pt = work[(i - 1) % n]
        curr_pt = work[i]
        next_pt = work[(i + 1) % n]
        if orient(prev_pt, curr_pt, next_pt) <= 0:
            continue
        tri = [prev_pt, curr_pt, next_pt]
        if all(
            j in ((i - 1) % n, i, (i + 1) % n) or point_in_polygon(work[j], tri) == "outside"
            for j in range(n)
        ):
            return (
                (prev_pt[0] + curr_pt[0] + next_pt[0]) / 3,
                (prev_pt[1] + curr_pt[1] + next_pt[1]) / 3,
            )

    raise ValueError("Could not find a valid ear inside polygon (polygon may not be simple).")


def polygons_overlap_positive_area(a: Polygon, b: Polygon) -> bool:
    """Return True iff simple polygons a and b share strictly positive intersection area.

    Shared edges and shared corner vertices return False.
    """
    ax0, ay0, ax1, ay1 = bbox(a)
    bx0, by0, bx1, by1 = bbox(b)
    if ax1 <= bx0 or bx1 <= ax0 or ay1 <= by0 or by1 <= ay0:
        return False

    na, nb = len(a), len(b)
    for i in range(na):
        a0, a1 = a[i], a[(i + 1) % na]
        for j in range(nb):
            b0, b1 = b[j], b[(j + 1) % nb]
            if segments_proper_cross(a0, a1, b0, b1):
                return True

    for pt in a:
        if point_in_polygon(pt, b) == "inside":
            return True
    for pt in b:
        if point_in_polygon(pt, a) == "inside":
            return True

    for i in range(na):
        for s0, s1 in _split_edge_by_polygon(a[i], a[(i + 1) % na], b):
            mid = ((s0[0] + s1[0]) / 2, (s0[1] + s1[1]) / 2)
            if point_in_polygon(mid, b) == "inside":
                return True
    for j in range(nb):
        for s0, s1 in _split_edge_by_polygon(b[j], b[(j + 1) % nb], a):
            mid = ((s0[0] + s1[0]) / 2, (s0[1] + s1[1]) / 2)
            if point_in_polygon(mid, a) == "inside":
                return True

    # Identical polygons (A == B) have all boundary points on each other's boundary.
    return (
        point_in_polygon(interior_point(a), b) == "inside"
        or point_in_polygon(interior_point(b), a) == "inside"
    )


def wall_length_sq(start: Point2D, end: Point2D) -> int:
    """Exact squared wall centerline length in mm^2."""
    dx = end.x - start.x
    dy = end.y - start.y
    return dx * dx + dy * dy


def wall_footprint(start: Point2D, end: Point2D, thickness_mm: int) -> Polygon:
    """Compute the 4-corner wall footprint rectangle centered on (start, end).

    Exact rational math is used for horizontal and vertical walls; angled walls
    round the unit normal to 9 decimal places to avoid binary float artifacts.
    """
    dx = end.x - start.x
    dy = end.y - start.y
    if dx == 0 and dy == 0:
        raise ValueError("Wall has zero length.")

    half = Fraction(thickness_mm, 2)
    if dy == 0:
        nx, ny = Fraction(0), half
    elif dx == 0:
        nx, ny = half, Fraction(0)
    else:
        length = math.hypot(dx, dy)
        nx = Fraction(Decimal(f"{(-dy / length):.9f}")) * half
        ny = Fraction(Decimal(f"{(dx / length):.9f}")) * half

    sx, sy = Fraction(start.x), Fraction(start.y)
    ex, ey = Fraction(end.x), Fraction(end.y)
    return [
        (sx - nx, sy - ny),
        (ex - nx, ey - ny),
        (ex + nx, ey + ny),
        (sx + nx, sy + ny),
    ]


def furniture_footprint(
    position: Point2D,
    width_mm: int,
    depth_mm: int,
    rotation_deg: float,
) -> Polygon:
    """Compute the rotated 4-corner footprint of a rectangular furniture item."""
    hw = Fraction(width_mm, 2)
    hd = Fraction(depth_mm, 2)
    local_corners = [(-hw, -hd), (hw, -hd), (hw, hd), (-hw, hd)]

    if rotation_deg == 0.0:
        cos_a, sin_a = Fraction(1), Fraction(0)
    elif rotation_deg == 90.0:
        cos_a, sin_a = Fraction(0), Fraction(1)
    elif rotation_deg == 180.0:
        cos_a, sin_a = Fraction(-1), Fraction(0)
    elif rotation_deg == 270.0:
        cos_a, sin_a = Fraction(0), Fraction(-1)
    else:
        rad = math.radians(rotation_deg)
        cos_a = Fraction(Decimal(f"{math.cos(rad):.9f}"))
        sin_a = Fraction(Decimal(f"{math.sin(rad):.9f}"))

    cx, cy = Fraction(position.x), Fraction(position.y)
    return [
        (cx + lx * cos_a - ly * sin_a, cy + lx * sin_a + ly * cos_a)
        for lx, ly in local_corners
    ]
