"""Unit tests for exact 2D polygon geometry helpers."""

from __future__ import annotations

from fractions import Fraction

import pytest

from archmind.models.common import Point2D
from archmind.validation.geometry import (
    check_simple_polygon,
    furniture_footprint,
    interior_point,
    point_in_polygon,
    polygon_area_mm2,
    polygon_contains_polygon,
    polygons_overlap_positive_area,
    rect_polygon,
    to_polygon,
    wall_footprint,
    wall_length_sq,
)


def _poly(*coords: tuple[int, int]) -> list[tuple[Fraction, Fraction]]:
    return [(Fraction(x), Fraction(y)) for x, y in coords]


def test_simple_polygon_checks() -> None:
    assert check_simple_polygon(rect_polygon(0, 0, 1000, 2000)) is None
    # L-shape (concave simple polygon)
    l_shape = _poly((0, 0), (2000, 0), (2000, 1000), (1000, 1000), (1000, 2000), (0, 2000))
    assert check_simple_polygon(l_shape) is None
    assert polygon_area_mm2(l_shape) == pytest.approx(3_000_000.0)

    # Fewer than 3 vertices
    assert check_simple_polygon(_poly((0, 0), (1000, 0))) is not None
    # Duplicate closing vertex
    assert "duplicate vertex" in (check_simple_polygon(_poly((0, 0), (1000, 0), (1000, 1000), (0, 0))) or "")
    # Collinear zero-area polygon
    assert "zero area" in (check_simple_polygon(_poly((0, 0), (500, 0), (1000, 0))) or "")
    # Self-intersecting bow-tie
    bowtie = _poly((0, 0), (1000, 1000), (1000, 0), (0, 1000))
    assert "self-intersecting" in (check_simple_polygon(bowtie) or "")
    # Fold-back overlapping consecutive edges
    foldback = _poly((0, 0), (1000, 0), (500, 0), (500, 1000))
    assert "overlapping consecutive edges" in (check_simple_polygon(foldback) or "")


def test_point_in_polygon_exact_boundaries_and_vertices() -> None:
    l_shape = _poly((0, 0), (2000, 0), (2000, 1000), (1000, 1000), (1000, 2000), (0, 2000))
    assert point_in_polygon((Fraction(500), Fraction(500)), l_shape) == "inside"
    assert point_in_polygon((Fraction(1500), Fraction(1500)), l_shape) == "outside"
    assert point_in_polygon((Fraction(1000), Fraction(1000)), l_shape) == "boundary"
    assert point_in_polygon((Fraction(0), Fraction(1000)), l_shape) == "boundary"
    assert point_in_polygon((Fraction(2000), Fraction(1000)), l_shape) == "boundary"
    # Horizontal ray aligned directly with vertex y=1000 from outside left
    assert point_in_polygon((Fraction(-100), Fraction(1000)), l_shape) == "outside"


def test_polygon_containment_handles_concave_notch() -> None:
    l_outer = _poly((0, 0), (4000, 0), (4000, 2000), (2000, 2000), (2000, 4000), (0, 4000))
    # Inside lower wing
    assert polygon_contains_polygon(l_outer, rect_polygon(0, 0, 4000, 2000)) is True
    # Bridges straight across the concave notch from (2000, 3000) to (3000, 2000)
    bridging = _poly((1000, 1000), (3000, 2000), (2000, 3000))
    assert polygon_contains_polygon(l_outer, bridging) is False
    # Exact corner-to-corner bridge triangle whose vertices are all on boundary of l_outer
    notch_bridge = _poly((2000, 4000), (4000, 2000), (2000, 2000))
    assert polygon_contains_polygon(l_outer, notch_bridge) is False


def test_overlap_distinguishes_shared_edges_from_positive_area_overlap() -> None:
    a = rect_polygon(0, 0, 3000, 3000)
    # Shared edge -> False
    assert polygons_overlap_positive_area(a, rect_polygon(3000, 0, 6000, 3000)) is False
    # Shared corner only -> False
    assert polygons_overlap_positive_area(a, rect_polygon(3000, 3000, 6000, 6000)) is False
    # Identical polygons -> True
    assert polygons_overlap_positive_area(a, rect_polygon(0, 0, 3000, 3000)) is True
    # Partial overlap -> True
    assert polygons_overlap_positive_area(a, rect_polygon(2999, 0, 5000, 3000)) is True
    # Inscribed diamond with all vertices on boundary of square -> True
    diamond = _poly((1500, 0), (3000, 1500), (1500, 3000), (0, 1500))
    assert polygons_overlap_positive_area(a, diamond) is True
    # Crossing plus-shape rectangles (no vertex strictly inside the other) -> True
    horiz = rect_polygon(0, 1000, 4000, 2000)
    vert = rect_polygon(1500, 0, 2500, 3000)
    assert polygons_overlap_positive_area(horiz, vert) is True
    # Interlocking L-shapes sharing inner edges -> False
    l1 = _poly((0, 0), (2000, 0), (2000, 1000), (1000, 1000), (1000, 2000), (0, 2000))
    l2 = _poly((1000, 1000), (2000, 1000), (2000, 0), (3000, 0), (3000, 2000), (1000, 2000))
    assert polygons_overlap_positive_area(l1, l2) is False


def test_interior_point_always_strictly_inside_concave_polygon() -> None:
    c_shape = _poly(
        (0, 0), (4000, 0), (4000, 1000), (1000, 1000),
        (1000, 3000), (4000, 3000), (4000, 4000), (0, 4000),
    )
    pt = interior_point(c_shape)
    assert point_in_polygon(pt, c_shape) == "inside"


def test_wall_and_furniture_footprints() -> None:
    assert wall_length_sq(Point2D(x=0, y=0), Point2D(x=3000, y=4000)) == 25_000_000
    w_fp = wall_footprint(Point2D(x=1000, y=2000), Point2D(x=5000, y=2000), 200)
    assert polygon_area_mm2(w_fp) == pytest.approx(800_000.0)
    assert w_fp[0] == (Fraction(1000), Fraction(1900))
    assert w_fp[2] == (Fraction(5000), Fraction(2100))

    with pytest.raises(ValueError, match="zero length"):
        wall_footprint(Point2D(x=0, y=0), Point2D(x=0, y=0), 200)

    # 90-degree exact rotation swaps width and depth
    fu_fp = furniture_footprint(Point2D(x=1000, y=1000), 600, 1000, 90.0)
    xs = [p[0] for p in fu_fp]
    ys = [p[1] for p in fu_fp]
    assert (max(xs) - min(xs), max(ys) - min(ys)) == (Fraction(1000), Fraction(600))

    # Arbitrary 45-degree rotation preserves approximate area
    fu_45 = furniture_footprint(Point2D(x=1000, y=1000), 600, 600, 45.0)
    assert polygon_area_mm2(fu_45) == pytest.approx(360_000.0, rel=1e-6)

    # Round-trip Point2D conversion
    assert len(to_polygon([Point2D(x=0, y=0), Point2D(x=10, y=0), Point2D(x=0, y=10)])) == 3
