"""Vector PDF architectural floor-plan exporter (true metric scale via ReportLab)."""

from __future__ import annotations

import io
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A3, landscape
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from archmind.export.geometry_view import (
    FloorProjection,
    Pt,
    build_floor_projection,
    choose_scale,
    north_arrow_tip_vector,
)
from archmind.models.building import BuildingModel
from archmind.models.common import PlotSide, WallKind


def _draw_poly(c: canvas.Canvas, pts: list[Pt], tx, ty, fill: int = 0, stroke: int = 1) -> None:
    if len(pts) < 3:
        return
    path = c.beginPath()
    path.moveTo(tx(pts[0].x), ty(pts[0].y))
    for p in pts[1:]:
        path.lineTo(tx(p.x), ty(p.y))
    path.close()
    c.drawPath(path, fill=fill, stroke=stroke)


def export_building_pdf(
    model: BuildingModel,
    output_path: str | Path | None = None,
    scale_denom: int | None = None,
) -> bytes:
    """Export all floors of BuildingModel to an A3-landscape vector PDF sheet set."""
    buf = io.BytesIO()
    page_w, page_h = landscape(A3)  # 420 x 297 mm
    c = canvas.Canvas(buf, pagesize=(page_w, page_h))
    c.setTitle(f"{model.project.name} — ArchMind AI Concept Plans")

    chosen_scale = scale_denom or choose_scale(
        model.plot.width_mm,
        model.plot.depth_mm,
        usable_paper_w_mm=270.0,
        usable_paper_h_mm=210.0,
    )
    # 1 model mm -> (1 / chosen_scale) paper mm -> reportlab points
    factor = (1.0 / chosen_scale) * mm

    for floor in sorted(model.floors, key=lambda f: f.index):
        proj: FloorProjection = build_floor_projection(model, floor_index=floor.index, scale_denom=chosen_scale)

        # Page frame
        margin = 12 * mm
        c.setStrokeColor(colors.HexColor("#1b2430"))
        c.setLineWidth(0.8)
        c.rect(margin, margin, page_w - 2 * margin, page_h - 2 * margin)

        # Origin places plot cleanly in the left/center drawing zone.
        draw_area_w = 290 * mm
        draw_area_h = page_h - 50 * mm
        plot_w_pt = proj.plot_width_mm * factor
        plot_d_pt = proj.plot_depth_mm * factor
        ox = margin + 18 * mm + max(0.0, (draw_area_w - 28 * mm - plot_w_pt) / 2.0)
        oy = margin + 22 * mm + max(0.0, (draw_area_h - plot_d_pt) / 2.0)

        def tx(x_mm: float) -> float:
            return ox + x_mm * factor

        def ty(y_mm: float) -> float:
            return oy + y_mm * factor

        # Plot boundary
        c.setFillColor(colors.HexColor("#faf8f3"))
        c.setStrokeColor(colors.HexColor("#1b2430"))
        c.setLineWidth(1.1)
        c.rect(tx(0), ty(0), plot_w_pt, plot_d_pt, fill=1, stroke=1)

        # Road labels
        c.setFillColor(colors.HexColor("#5b6673"))
        c.setFont("Helvetica-Bold", 7.5)
        for idx, rside in enumerate([proj.road_side, *proj.secondary_road_sides]):
            label = f"ROAD ({rside.value.upper()})" if idx == 0 else f"SECONDARY ROAD ({rside.value.upper()})"
            if rside == PlotSide.SOUTH:
                c.drawCentredString(tx(proj.plot_width_mm / 2), ty(-600), label)
            elif rside == PlotSide.NORTH:
                c.drawCentredString(tx(proj.plot_width_mm / 2), ty(proj.plot_depth_mm + 350), label)
            elif rside == PlotSide.EAST:
                c.saveState()
                c.translate(tx(proj.plot_width_mm + 500), ty(proj.plot_depth_mm / 2))
                c.rotate(90)
                c.drawCentredString(0, 0, label)
                c.restoreState()
            else:
                c.saveState()
                c.translate(tx(-500), ty(proj.plot_depth_mm / 2))
                c.rotate(90)
                c.drawCentredString(0, 0, label)
                c.restoreState()

        # Buildable setback dashed polygon
        if proj.buildable_polygon:
            c.saveState()
            c.setStrokeColor(colors.HexColor("#9a5b0a"))
            c.setLineWidth(0.6)
            c.setDash(4, 3)
            _draw_poly(c, proj.buildable_polygon, tx, ty, fill=0, stroke=1)
            c.restoreState()

        # Rooms
        for room in proj.rooms:
            c.setFillColor(colors.HexColor("#eef3f5") if room.is_exterior else colors.white)
            c.setStrokeColor(colors.HexColor("#cbd5e1"))
            c.setLineWidth(0.35)
            _draw_poly(c, room.polygon, tx, ty, fill=1, stroke=1)

        # Furniture
        c.saveState()
        c.setFillColor(colors.HexColor("#f1efe9"))
        c.setStrokeColor(colors.HexColor("#7c8794"))
        c.setLineWidth(0.35)
        c.setDash(2, 2)
        for fu in proj.furniture:
            _draw_poly(c, fu.polygon, tx, ty, fill=1, stroke=1)
        c.restoreState()

        # Stairs
        for st in proj.stairs:
            c.setFillColor(colors.HexColor("#f5f7fa"))
            c.setStrokeColor(colors.HexColor("#1b2430"))
            c.setLineWidth(0.6)
            _draw_poly(c, st.footprint, tx, ty, fill=1, stroke=1)
            c.setStrokeColor(colors.HexColor("#4a5565"))
            c.setLineWidth(0.35)
            for tl in st.tread_lines:
                c.line(tx(tl.a.x), ty(tl.a.y), tx(tl.b.x), ty(tl.b.y))
            c.setStrokeColor(colors.HexColor("#0f5c6e"))
            c.setLineWidth(0.8)
            c.line(tx(st.arrow_start.x), ty(st.arrow_start.y), tx(st.arrow_end.x), ty(st.arrow_end.y))

        # Walls
        for wall in proj.walls:
            col = colors.HexColor("#1b2430") if wall.kind == WallKind.EXTERIOR else colors.HexColor("#475569")
            c.setFillColor(col)
            c.setStrokeColor(col)
            c.setLineWidth(0.25)
            for poly in wall.solid_polygons:
                _draw_poly(c, poly, tx, ty, fill=1, stroke=1)

        # Doors
        for door in proj.doors:
            c.setStrokeColor(colors.HexColor("#8b4513"))
            c.setLineWidth(0.9)
            c.line(tx(door.hinge.x), ty(door.hinge.y), tx(door.leaf_end.x), ty(door.leaf_end.y))
            if door.second_leaf_hinge and door.second_leaf_end:
                c.line(
                    tx(door.second_leaf_hinge.x), ty(door.second_leaf_hinge.y),
                    tx(door.second_leaf_end.x), ty(door.second_leaf_end.y),
                )
            c.saveState()
            c.setLineWidth(0.45)
            c.setDash(2, 1.5)
            for arc in door.arcs:
                r_pt = arc.radius * factor
                cx_pt, cy_pt = tx(arc.cx), ty(arc.cy)
                c.arc(cx_pt - r_pt, cy_pt - r_pt, cx_pt + r_pt, cy_pt + r_pt, arc.start_deg, arc.end_deg - arc.start_deg)
            c.restoreState()
            for bar in door.sliding_bars:
                c.line(tx(bar.a.x), ty(bar.a.y), tx(bar.b.x), ty(bar.b.y))

        # Windows
        for win in proj.windows:
            c.setFillColor(colors.HexColor("#dff2f7"))
            c.setStrokeColor(colors.HexColor("#0f5c6e"))
            c.setLineWidth(0.5)
            _draw_poly(c, win.frame_poly, tx, ty, fill=1, stroke=1)
            for gl in win.glazing_lines:
                c.line(tx(gl.a.x), ty(gl.a.y), tx(gl.b.x), ty(gl.b.y))

        # Room labels
        c.setFillColor(colors.HexColor("#1b2430"))
        for room in proj.rooms:
            lx, ly = tx(room.label_pos.x), ty(room.label_pos.y)
            c.setFont("Helvetica-Bold", 6.2)
            c.drawCentredString(lx, ly + 3, room.name)
            c.setFont("Helvetica", 5.2)
            dim_txt = f"{room.width_mm}x{room.depth_mm} mm" if room.is_rectangular else f"{room.area_m2:.2f} m2"
            c.drawCentredString(lx, ly - 3, dim_txt)

        # Plot & setback dimensions
        c.setStrokeColor(colors.HexColor("#0f5c6e"))
        c.setFillColor(colors.HexColor("#0f5c6e"))
        c.setFont("Helvetica-Bold", 6.5)
        for dim in proj.dimensions:
            x1, y1 = tx(dim.dim_p1.x), ty(dim.dim_p1.y)
            x2, y2 = tx(dim.dim_p2.x), ty(dim.dim_p2.y)
            c.setLineWidth(0.55)
            c.line(x1, y1, x2, y2)
            c.saveState()
            c.setLineWidth(0.3)
            c.setDash(2, 2)
            c.line(tx(dim.p1.x), ty(dim.p1.y), x1, y1)
            c.line(tx(dim.p2.x), ty(dim.p2.y), x2, y2)
            c.restoreState()
            mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
            if dim.orientation == "h":
                c.drawCentredString(mx, my + 2.5, dim.label)
            else:
                c.saveState()
                c.translate(mx - 3, my)
                c.rotate(90)
                c.drawCentredString(0, 0, dim.label)
                c.restoreState()

        # Right-hand sidebar: title block, north arrow, scale bar, room schedule
        sb_x = page_w - margin - 102 * mm
        sb_w = 96 * mm
        c.setStrokeColor(colors.HexColor("#1b2430"))
        c.setLineWidth(0.6)
        c.rect(sb_x, margin + 6 * mm, sb_w, page_h - 2 * margin - 12 * mm)

        c.setFillColor(colors.HexColor("#1b2430"))
        c.setFont("Helvetica-Bold", 11)
        c.drawString(sb_x + 5 * mm, page_h - margin - 16 * mm, "ArchMind AI")
        c.setFont("Helvetica-Bold", 9)
        c.drawString(sb_x + 5 * mm, page_h - margin - 24 * mm, model.project.name[:38])
        c.setFont("Helvetica", 8)
        c.drawString(sb_x + 5 * mm, page_h - margin - 31 * mm, f"{proj.floor_name} (EL +{proj.elevation_mm} mm)")
        c.drawString(sb_x + 5 * mm, page_h - margin - 37 * mm, f"Plot: {proj.plot_width_mm} x {proj.plot_depth_mm} mm")
        c.drawString(sb_x + 5 * mm, page_h - margin - 43 * mm, f"Scale: 1:{proj.scale_denom} (A3) | Unit: mm")
        if proj.setback_is_unverified:
            c.setFillColor(colors.HexColor("#9a5b0a"))
            c.setFont("Helvetica-Bold", 7)
            c.drawString(sb_x + 5 * mm, page_h - margin - 50 * mm, "UNVERIFIED setbacks — concept review only")

        # North arrow inside sidebar
        na_cx = sb_x + sb_w - 20 * mm
        na_cy = page_h - margin - 72 * mm
        na_r = 10 * mm
        ndx, ndy = north_arrow_tip_vector(proj.north_direction_deg)
        c.setStrokeColor(colors.HexColor("#1b2430"))
        c.setFillColor(colors.HexColor("#1b2430"))
        c.setLineWidth(0.7)
        c.circle(na_cx, na_cy, na_r, fill=0, stroke=1)
        px, py = -ndy, ndx
        tri = [
            Pt(na_cx + ndx * na_r * 0.85, na_cy + ndy * na_r * 0.85),
            Pt(na_cx - ndx * na_r * 0.5 + px * 3.2 * mm, na_cy - ndy * na_r * 0.5 + py * 3.2 * mm),
            Pt(na_cx - ndx * na_r * 0.5 - px * 3.2 * mm, na_cy - ndy * na_r * 0.5 - py * 3.2 * mm),
        ]
        _draw_poly(c, tri, lambda v: v, lambda v: v, fill=1, stroke=1)
        c.setFont("Helvetica-Bold", 7.5)
        c.drawCentredString(na_cx, na_cy - na_r - 4 * mm, f"N ({proj.north_direction_deg:.0f}°)")

        # Graphic scale bar inside sidebar (exact 1:scale_denom length)
        bar_len_pt = proj.scale_bar_mm * factor
        bar_x = sb_x + 6 * mm
        bar_y = page_h - margin - 96 * mm
        segs = max(2, int(round(proj.scale_bar_mm / 1000.0)))
        seg_pt = bar_len_pt / segs
        for i in range(segs):
            c.setFillColor(colors.HexColor("#1b2430") if i % 2 == 0 else colors.white)
            c.rect(bar_x + i * seg_pt, bar_y, seg_pt, 3.2 * mm, fill=1, stroke=1)
        c.setFillColor(colors.HexColor("#1b2430"))
        c.setFont("Helvetica", 6.5)
        c.drawString(bar_x, bar_y + 4.5 * mm, "0")
        c.drawRightString(bar_x + bar_len_pt, bar_y + 4.5 * mm, f"{proj.scale_bar_mm / 1000:.0f} m")
        c.drawString(bar_x, bar_y - 3.5 * mm, f"Graphic Scale ({proj.scale_bar_mm} mm @ 1:{proj.scale_denom})")

        # Room Schedule table
        y_row = bar_y - 16 * mm
        c.setFont("Helvetica-Bold", 8)
        c.drawString(sb_x + 5 * mm, y_row, "Room Schedule")
        y_row -= 6 * mm
        c.setFont("Helvetica-Bold", 6.5)
        c.drawString(sb_x + 5 * mm, y_row, "Room")
        c.drawString(sb_x + 42 * mm, y_row, "Dims (mm)")
        c.drawRightString(sb_x + sb_w - 5 * mm, y_row, "Area (m²)")
        y_row -= 2.5 * mm
        c.line(sb_x + 5 * mm, y_row, sb_x + sb_w - 5 * mm, y_row)
        y_row -= 4.5 * mm
        c.setFont("Helvetica", 6.5)
        for room in proj.rooms:
            if y_row < margin + 12 * mm:
                break
            c.drawString(sb_x + 5 * mm, y_row, room.name[:22])
            dtxt = f"{room.width_mm}x{room.depth_mm}" if room.is_rectangular else "poly"
            c.drawString(sb_x + 42 * mm, y_row, dtxt)
            c.drawRightString(sb_x + sb_w - 5 * mm, y_row, f"{room.area_m2:.2f}")
            y_row -= 4.6 * mm

        c.showPage()

    c.save()
    pdf_bytes = buf.getvalue()
    if output_path is not None:
        Path(output_path).write_bytes(pdf_bytes)
    return pdf_bytes
