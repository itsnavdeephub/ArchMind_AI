"""Exact-dimension SVG floor plan renderer derived solely from BuildingModel."""

from __future__ import annotations

import html
import math

from archmind.export.geometry_view import (
    Arc2D,
    FloorProjection,
    Pt,
    build_floor_projection,
    north_arrow_tip_vector,
)
from archmind.models.building import BuildingModel
from archmind.models.common import PlotSide, WallKind


def _fmt(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".") or "0"


def _arc_svg_path(arc: Arc2D, y_flip) -> str:
    """Build SVG arc path in Y-flipped coordinates from model-space CCW arc."""
    sx = arc.cx + arc.radius * math.cos(math.radians(arc.start_deg))
    sy = arc.cy + arc.radius * math.sin(math.radians(arc.start_deg))
    ex = arc.cx + arc.radius * math.cos(math.radians(arc.end_deg))
    ey = arc.cy + arc.radius * math.sin(math.radians(arc.end_deg))
    large = 1 if (arc.end_deg - arc.start_deg) > 180.0 else 0
    # Model CCW becomes SVG sweep-flag=0 because Y is flipped.
    return f"M {_fmt(sx)} {_fmt(y_flip(sy))} A {_fmt(arc.radius)} {_fmt(arc.radius)} 0 {large} 0 {_fmt(ex)} {_fmt(y_flip(ey))}"


def _poly_points(pts: list[Pt], y_flip) -> str:
    return " ".join(f"{_fmt(p.x)},{_fmt(y_flip(p.y))}" for p in pts)


def render_floor_svg(
    model: BuildingModel,
    floor_index: int = 0,
    scale_denom: int | None = None,
) -> str:
    """Render one floor of BuildingModel to a scaled, exact-mm SVG document."""
    proj: FloorProjection = build_floor_projection(model, floor_index=floor_index, scale_denom=scale_denom)
    w_mm = proj.plot_width_mm
    d_mm = proj.plot_depth_mm

    pad_left = 2400.0
    pad_right = 3400.0
    pad_top = 2400.0
    pad_bottom = 2600.0
    vb_x = -pad_left
    vb_y = -pad_top
    vb_w = w_mm + pad_left + pad_right
    vb_h = d_mm + pad_top + pad_bottom

    # Physical SVG paper size in mm matches 1:scale_denom exactly!
    paper_w_mm = vb_w / proj.scale_denom
    paper_h_mm = vb_h / proj.scale_denom

    def y_flip(y: float) -> float:
        return d_mm - y

    lines: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" '
            f'width="{paper_w_mm:.2f}mm" height="{paper_h_mm:.2f}mm" '
            f'viewBox="{_fmt(vb_x)} {_fmt(vb_y)} {_fmt(vb_w)} {_fmt(vb_h)}" '
            f'data-scale="1:{proj.scale_denom}" data-unit="mm" '
            f'data-plot-width-mm="{w_mm}" data-plot-depth-mm="{d_mm}">'
        ),
        "<style>",
        "  text { font-family: Arial, Helvetica, sans-serif; fill: #1b2430; }",
        "  .room-name { font-size: 280px; font-weight: 700; text-anchor: middle; }",
        "  .room-meta { font-size: 205px; fill: #4a5565; text-anchor: middle; }",
        "  .dim-text { font-size: 230px; font-weight: 600; fill: #0f5c6e; text-anchor: middle; }",
        "  .title { font-size: 380px; font-weight: 700; }",
        "  .subtitle { font-size: 220px; fill: #5b6673; }",
        "  .road-label { font-size: 240px; font-weight: 700; fill: #5b6673; text-anchor: middle; letter-spacing: 12px; }",
        "</style>",
        f'<rect x="{_fmt(vb_x)}" y="{_fmt(vb_y)}" width="{_fmt(vb_w)}" height="{_fmt(vb_h)}" fill="#ffffff"/>',
    ]

    # Title block top
    badge = " | SETBACKS: UNVERIFIED" if proj.setback_is_unverified else ""
    lines.append(
        f'<text x="0" y="{_fmt(-1400)}" class="title">{html.escape(model.project.name)} — {html.escape(proj.floor_name)}</text>'
    )
    lines.append(
        f'<text x="0" y="{_fmt(-950)}" class="subtitle">Elevation: +{proj.elevation_mm} mm | Scale 1:{proj.scale_denom} | Units: mm{badge}</text>'
    )

    # Layer 1: Plot & road side indicator
    lines.append('<g id="layer-plot">')
    lines.append(
        f'  <rect x="0" y="0" width="{w_mm}" height="{d_mm}" fill="#faf8f3" stroke="#1b2430" stroke-width="50"/>'
    )
    for idx, rside in enumerate([proj.road_side, *proj.secondary_road_sides]):
        label = "ROAD" if idx == 0 else "SECONDARY ROAD"
        if rside == PlotSide.SOUTH:
            lines.append(f'  <text x="{_fmt(w_mm / 2)}" y="{_fmt(d_mm + 520)}" class="road-label">{label} ({rside.value.upper()})</text>')
        elif rside == PlotSide.NORTH:
            lines.append(f'  <text x="{_fmt(w_mm / 2)}" y="{_fmt(-300)}" class="road-label">{label} ({rside.value.upper()})</text>')
        elif rside == PlotSide.EAST:
            lines.append(f'  <text x="{_fmt(w_mm + 450)}" y="{_fmt(d_mm / 2)}" class="road-label" transform="rotate(90 {_fmt(w_mm + 450)} {_fmt(d_mm / 2)})">{label} ({rside.value.upper()})</text>')
        elif rside == PlotSide.WEST:
            lines.append(f'  <text x="{_fmt(-450)}" y="{_fmt(d_mm / 2)}" class="road-label" transform="rotate(-90 {_fmt(-450)} {_fmt(d_mm / 2)})">{label} ({rside.value.upper()})</text>')
    lines.append("</g>")

    # Layer 2: Buildable setback boundary
    if proj.buildable_polygon:
        lines.append('<g id="layer-setback">')
        lines.append(
            f'  <polygon points="{_poly_points(proj.buildable_polygon, y_flip)}" '
            f'fill="none" stroke="#9a5b0a" stroke-width="25" stroke-dasharray="180,120"/>'
        )
        lines.append("</g>")

    # Layer 3: Rooms (fill first, then labels after furniture/stairs)
    lines.append('<g id="layer-rooms">')
    for room in proj.rooms:
        fill = "#eef3f5" if room.is_exterior else "#ffffff"
        lines.append(
            f'  <polygon data-room-id="{html.escape(room.id)}" '
            f'points="{_poly_points(room.polygon, y_flip)}" '
            f'fill="{fill}" stroke="#cbd5e1" stroke-width="15"/>'
        )
    lines.append("</g>")

    # Layer 4: Furniture
    lines.append('<g id="layer-furniture">')
    for fu in proj.furniture:
        lines.append(
            f'  <polygon data-furniture-id="{html.escape(fu.id)}" '
            f'points="{_poly_points(fu.polygon, y_flip)}" '
            f'fill="#f1efe9" stroke="#7c8794" stroke-width="15" stroke-dasharray="80,60"/>'
        )
    lines.append("</g>")

    # Layer 5: Stairs
    lines.append('<g id="layer-stairs">')
    for st in proj.stairs:
        lines.append(
            f'  <polygon data-stair-id="{html.escape(st.id)}" '
            f'points="{_poly_points(st.footprint, y_flip)}" '
            f'fill="#f5f7fa" stroke="#1b2430" stroke-width="25"/>'
        )
        for tl in st.tread_lines:
            lines.append(
                f'  <line x1="{_fmt(tl.a.x)}" y1="{_fmt(y_flip(tl.a.y))}" '
                f'x2="{_fmt(tl.b.x)}" y2="{_fmt(y_flip(tl.b.y))}" stroke="#4a5565" stroke-width="15"/>'
            )
        lines.append(
            f'  <line x1="{_fmt(st.arrow_start.x)}" y1="{_fmt(y_flip(st.arrow_start.y))}" '
            f'x2="{_fmt(st.arrow_end.x)}" y2="{_fmt(y_flip(st.arrow_end.y))}" stroke="#0f5c6e" stroke-width="28"/>'
        )
        lines.append(
            f'  <text x="{_fmt(st.label_pos.x)}" y="{_fmt(y_flip(st.label_pos.y) - 90)}" '
            f'class="room-meta">UP</text>'
        )
    lines.append("</g>")

    # Layer 6: Walls (solid cut around openings)
    lines.append('<g id="layer-walls">')
    for wall in proj.walls:
        fill = "#1b2430" if wall.kind == WallKind.EXTERIOR else "#475569"
        for poly in wall.solid_polygons:
            lines.append(
                f'  <polygon data-wall-id="{html.escape(wall.id)}" '
                f'points="{_poly_points(poly, y_flip)}" fill="{fill}" stroke="#1b2430" stroke-width="10"/>'
            )
    lines.append("</g>")

    # Layer 7: Doors
    lines.append('<g id="layer-doors">')
    for door in proj.doors:
        lines.append(
            f'  <line data-door-id="{html.escape(door.id)}" '
            f'x1="{_fmt(door.hinge.x)}" y1="{_fmt(y_flip(door.hinge.y))}" '
            f'x2="{_fmt(door.leaf_end.x)}" y2="{_fmt(y_flip(door.leaf_end.y))}" '
            f'stroke="#8b4513" stroke-width="35"/>'
        )
        if door.second_leaf_hinge and door.second_leaf_end:
            lines.append(
                f'  <line x1="{_fmt(door.second_leaf_hinge.x)}" y1="{_fmt(y_flip(door.second_leaf_hinge.y))}" '
                f'x2="{_fmt(door.second_leaf_end.x)}" y2="{_fmt(y_flip(door.second_leaf_end.y))}" '
                f'stroke="#8b4513" stroke-width="35"/>'
            )
        for arc in door.arcs:
            lines.append(
                f'  <path d="{_arc_svg_path(arc, y_flip)}" fill="none" stroke="#8b4513" stroke-width="16" stroke-dasharray="60,40"/>'
            )
        for bar in door.sliding_bars:
            lines.append(
                f'  <line x1="{_fmt(bar.a.x)}" y1="{_fmt(y_flip(bar.a.y))}" '
                f'x2="{_fmt(bar.b.x)}" y2="{_fmt(y_flip(bar.b.y))}" stroke="#8b4513" stroke-width="28"/>'
            )
    lines.append("</g>")

    # Layer 8: Windows
    lines.append('<g id="layer-windows">')
    for win in proj.windows:
        lines.append(
            f'  <polygon data-window-id="{html.escape(win.id)}" '
            f'points="{_poly_points(win.frame_poly, y_flip)}" '
            f'fill="#dff2f7" stroke="#0f5c6e" stroke-width="20"/>'
        )
        for gl in win.glazing_lines:
            lines.append(
                f'  <line x1="{_fmt(gl.a.x)}" y1="{_fmt(y_flip(gl.a.y))}" '
                f'x2="{_fmt(gl.b.x)}" y2="{_fmt(y_flip(gl.b.y))}" stroke="#0f5c6e" stroke-width="18"/>'
            )
    lines.append("</g>")

    # Layer 9: Room labels & dimensions
    lines.append('<g id="layer-room-labels">')
    for room in proj.rooms:
        lx, ly = room.label_pos.x, y_flip(room.label_pos.y)
        dim_line = (
            f"{room.width_mm} × {room.depth_mm} mm"
            if room.is_rectangular
            else f"{room.area_m2:.2f} m² (L/poly)"
        )
        lines.append(f'  <text x="{_fmt(lx)}" y="{_fmt(ly - 80)}" class="room-name">{html.escape(room.name)}</text>')
        lines.append(
            f'  <text x="{_fmt(lx)}" y="{_fmt(ly + 190)}" class="room-meta" '
            f'data-room-id="{html.escape(room.id)}" data-width-mm="{room.width_mm}" data-depth-mm="{room.depth_mm}">'
            f'{html.escape(dim_line)}</text>'
        )
        lines.append(
            f'  <text x="{_fmt(lx)}" y="{_fmt(ly + 420)}" class="room-meta">{room.area_m2:.2f} m²</text>'
        )
    lines.append("</g>")

    # Layer 10: Exact plot & setback dimensions
    lines.append('<g id="layer-dimensions">')
    for dim in proj.dimensions:
        x1, y1 = dim.dim_p1.x, y_flip(dim.dim_p1.y)
        x2, y2 = dim.dim_p2.x, y_flip(dim.dim_p2.y)
        lines.append(
            f'  <line data-dim-id="{html.escape(dim.id)}" data-value-mm="{dim.value_mm}" '
            f'x1="{_fmt(x1)}" y1="{_fmt(y1)}" x2="{_fmt(x2)}" y2="{_fmt(y2)}" '
            f'stroke="#0f5c6e" stroke-width="22"/>'
        )
        # Extension lines
        lines.append(
            f'  <line x1="{_fmt(dim.p1.x)}" y1="{_fmt(y_flip(dim.p1.y))}" x2="{_fmt(x1)}" y2="{_fmt(y1)}" '
            f'stroke="#0f5c6e" stroke-width="12" stroke-dasharray="60,60"/>'
        )
        lines.append(
            f'  <line x1="{_fmt(dim.p2.x)}" y1="{_fmt(y_flip(dim.p2.y))}" x2="{_fmt(x2)}" y2="{_fmt(y2)}" '
            f'stroke="#0f5c6e" stroke-width="12" stroke-dasharray="60,60"/>'
        )
        # Tick marks
        tick = 110.0
        for tx, ty in ((x1, y1), (x2, y2)):
            lines.append(
                f'  <line x1="{_fmt(tx - tick)}" y1="{_fmt(ty + tick)}" x2="{_fmt(tx + tick)}" y2="{_fmt(ty - tick)}" '
                f'stroke="#0f5c6e" stroke-width="26"/>'
            )
        mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        if dim.orientation == "h":
            lines.append(
                f'  <text x="{_fmt(mx)}" y="{_fmt(my - 110)}" class="dim-text" '
                f'data-dim-id="{html.escape(dim.id)}" data-value-mm="{dim.value_mm}">{html.escape(dim.label)}</text>'
            )
        else:
            lines.append(
                f'  <text x="{_fmt(mx - 130)}" y="{_fmt(my)}" class="dim-text" '
                f'data-dim-id="{html.escape(dim.id)}" data-value-mm="{dim.value_mm}" '
                f'transform="rotate(-90 {_fmt(mx - 130)} {_fmt(my)})">{html.escape(dim.label)}</text>'
            )
    lines.append("</g>")

    # Layer 11: North arrow (true bearing clockwise from +Y)
    na_cx = w_mm + 1850.0
    na_cy = d_mm * 0.14
    na_r = 650.0
    ndx, ndy = north_arrow_tip_vector(proj.north_direction_deg)
    # In SVG Y-down space: (+dx, -dy)
    tip_x, tip_y = na_cx + ndx * na_r, na_cy - ndy * na_r
    base_x, base_y = na_cx - ndx * (na_r * 0.6), na_cy + ndy * (na_r * 0.6)
    px, py = -ndy, -ndx  # perpendicular in SVG space
    wing_w = 240.0
    lines.append(f'<g id="layer-north-arrow" data-north-deg="{proj.north_direction_deg}">')
    lines.append(f'  <circle cx="{_fmt(na_cx)}" cy="{_fmt(na_cy)}" r="{_fmt(na_r)}" fill="#faf8f3" stroke="#1b2430" stroke-width="28"/>')
    lines.append(
        f'  <polygon points="{_fmt(tip_x)},{_fmt(tip_y)} {_fmt(base_x + px * wing_w)},{_fmt(base_y + py * wing_w)} '
        f'{_fmt(base_x - px * wing_w)},{_fmt(base_y - py * wing_w)}" fill="#1b2430"/>'
    )
    lines.append(
        f'  <text x="{_fmt(na_cx + ndx * (na_r + 360))}" y="{_fmt(na_cy - ndy * (na_r + 360) + 90)}" '
        f'class="title" style="text-anchor:middle;font-size:320px;">N</text>'
    )
    lines.append(
        f'  <text x="{_fmt(na_cx)}" y="{_fmt(na_cy + na_r + 420)}" class="room-meta">{proj.north_direction_deg:.0f}°</text>'
    )
    lines.append("</g>")

    # Layer 12: Graphic scale bar (exact mm length in model space)
    sb_x = 0.0
    sb_y = d_mm + 1650.0
    sb_len = float(proj.scale_bar_mm)
    sb_h = 180.0
    segs = max(2, int(round(sb_len / 1000.0)))
    seg_w = sb_len / segs
    lines.append(f'<g id="layer-scale-bar" data-scale="1:{proj.scale_denom}" data-bar-mm="{proj.scale_bar_mm}">')
    for i in range(segs):
        fill = "#1b2430" if i % 2 == 0 else "#ffffff"
        lines.append(
            f'  <rect x="{_fmt(sb_x + i * seg_w)}" y="{_fmt(sb_y)}" width="{_fmt(seg_w)}" height="{_fmt(sb_h)}" '
            f'fill="{fill}" stroke="#1b2430" stroke-width="20"/>'
        )
    lines.append(f'  <text x="{_fmt(sb_x)}" y="{_fmt(sb_y - 90)}" class="room-meta">0</text>')
    lines.append(f'  <text x="{_fmt(sb_x + sb_len / 2)}" y="{_fmt(sb_y - 90)}" class="room-meta">{sb_len / 2000:.1f} m</text>')
    lines.append(f'  <text x="{_fmt(sb_x + sb_len)}" y="{_fmt(sb_y - 90)}" class="room-meta">{sb_len / 1000:.0f} m</text>')
    lines.append(f'  <text x="{_fmt(sb_x)}" y="{_fmt(sb_y + sb_h + 300)}" class="subtitle">Scale 1:{proj.scale_denom} (bar = {proj.scale_bar_mm} mm)</text>')
    lines.append("</g>")

    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def render_all_floors_svg(model: BuildingModel, scale_denom: int | None = None) -> dict[int, str]:
    """Render every floor in BuildingModel to SVG, keyed by floor.index."""
    return {
        floor.index: render_floor_svg(model, floor_index=floor.index, scale_denom=scale_denom)
        for floor in sorted(model.floors, key=lambda f: f.index)
    }
