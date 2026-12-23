"""Comprehensive multi-page A3 PDF report: cover, plans, 5 views, cost, compliance, assumptions."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A3, landscape
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from archmind.cost.schemas import CostEstimate
from archmind.export.pdf_exporter import export_building_pdf
from archmind.models.building import BuildingModel
from archmind.render.stylizer import render_five_stylized_views
from archmind.rules.schemas import RuleEvaluationReport
from archmind.site.schemas import LEGAL_BOUNDARY_NOTICE


def _page_header(c: canvas.Canvas, page_w: float, page_h: float, title: str, subtitle: str) -> float:
    margin = 14 * mm
    c.setStrokeColor(colors.HexColor("#1b2430"))
    c.setLineWidth(0.7)
    c.rect(margin, margin, page_w - 2 * margin, page_h - 2 * margin)
    c.setFillColor(colors.HexColor("#1b2430"))
    c.setFont("Helvetica-Bold", 14)
    c.drawString(margin + 8 * mm, page_h - margin - 14 * mm, title)
    c.setFont("Helvetica", 8.5)
    c.setFillColor(colors.HexColor("#5b6673"))
    c.drawString(margin + 8 * mm, page_h - margin - 21 * mm, subtitle)
    c.line(margin + 8 * mm, page_h - margin - 25 * mm, page_w - margin - 8 * mm, page_h - margin - 25 * mm)
    return page_h - margin - 32 * mm


def _wrap_text(text: str, max_chars: int = 120) -> list[str]:
    words = text.split()
    lines: list[str] = []
    cur = ""
    for w in words:
        if len(cur) + len(w) + 1 <= max_chars:
            cur = f"{cur} {w}".strip()
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines or [""]


def build_full_report_pdf(
    model: BuildingModel,
    version: int,
    review_status: str,
    review_note: str | None,
    reviewer_email: str | None,
    rule_report: RuleEvaluationReport | None,
    cost_estimate: CostEstimate | None,
    location_info: dict[str, Any] | None = None,
    output_path: str | Path | None = None,
) -> bytes:
    """Assemble the complete architect-review PDF package strictly from BuildingModel."""
    page_w, page_h = landscape(A3)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(page_w, page_h))
    c.setTitle(f"{model.project.name} — v{version} Concept Report")
    margin = 14 * mm

    # --- Page 1: Cover, Summary & Architect Review Status ---
    y = _page_header(
        c, page_w, page_h,
        f"ArchMind AI — {model.project.name}",
        f"Project ID: {model.project.id} | Version: v{version} | Units: millimetres (mm) | CONCEPT ONLY — NOT FOR CONSTRUCTION",
    )

    c.setFillColor(colors.HexColor("#fae8e8"))
    c.setStrokeColor(colors.HexColor("#a42d2d"))
    c.rect(margin + 8 * mm, y - 14 * mm, page_w - 2 * margin - 16 * mm, 14 * mm, fill=1, stroke=1)
    c.setFillColor(colors.HexColor("#a42d2d"))
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(
        margin + 12 * mm, y - 9 * mm,
        "IMPORTANT: Concept house design only. A licensed architect and structural engineer must review and stamp drawings before construction.",
    )
    y -= 24 * mm

    # Review status card
    c.setFillColor(colors.HexColor("#f5f2eb"))
    c.setStrokeColor(colors.HexColor("#0f5c6e"))
    c.rect(margin + 8 * mm, y - 34 * mm, 180 * mm, 34 * mm, fill=1, stroke=1)
    c.setFillColor(colors.HexColor("#0f5c6e"))
    c.setFont("Helvetica-Bold", 10)
    c.drawString(margin + 12 * mm, y - 9 * mm, f"Architect Review Status: {review_status.upper()}")
    c.setFillColor(colors.HexColor("#1b2430"))
    c.setFont("Helvetica", 8.5)
    c.drawString(margin + 12 * mm, y - 17 * mm, f"Reviewer: {reviewer_email or 'Not yet assigned'}")
    note_lines = _wrap_text(f"Note: {review_note or 'No review notes recorded yet.'}", 75)[:2]
    for i, nl in enumerate(note_lines):
        c.drawString(margin + 12 * mm, y - (24 + i * 5) * mm, nl)

    # Project facts card
    fx = margin + 198 * mm
    c.setFillColor(colors.white)
    c.setStrokeColor(colors.HexColor("#ded8cb"))
    c.rect(fx, y - 34 * mm, 182 * mm, 34 * mm, fill=1, stroke=1)
    c.setFillColor(colors.HexColor("#1b2430"))
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(fx + 5 * mm, y - 9 * mm, "Building & Site Summary")
    c.setFont("Helvetica", 8.5)
    c.drawString(fx + 5 * mm, y - 17 * mm, f"Plot: {model.plot.width_mm} x {model.plot.depth_mm} mm | Road: {model.plot.road_side.value} | North: {model.plot.north_direction_deg:.0f} deg")
    c.drawString(fx + 5 * mm, y - 23 * mm, f"Floors: {len(model.floors)} | Rooms: {sum(len(f.rooms) for f in model.floors)} | Doors: {sum(len(f.doors) for f in model.floors)} | Windows: {sum(len(f.windows) for f in model.floors)}")
    loc_str = "Location not set"
    if location_info and location_info.get("latitude_deg") is not None:
        loc_str = f"Lat {location_info['latitude_deg']}, Lon {location_info['longitude_deg']} ({location_info.get('precision', 'blurred_1km')})"
    c.drawString(fx + 5 * mm, y - 29 * mm, f"Location: {loc_str}")
    y -= 48 * mm

    # Table of contents
    c.setFont("Helvetica-Bold", 10)
    c.drawString(margin + 8 * mm, y, "Contents")
    y -= 7 * mm
    c.setFont("Helvetica", 9)
    for line in (
        "1. Scaled 2D Floor Plans (exact mm dimensions, north arrow, graphic scale bar, room schedule)",
        "2. Five Fixed 3D Camera Views (depth & edge conditioned — ILLUSTRATIVE only)",
        "3. Bylaw Compliance Matrix (pass / fail / unverified with source, clause, and date checked)",
        "4. Quantity Takeoff, Low / Expected / High Cost Estimate & Explicit Assumptions",
    ):
        c.drawString(margin + 12 * mm, y, line)
        y -= 6.5 * mm

    y -= 8 * mm
    c.setFont("Helvetica-Oblique", 8)
    c.setFillColor(colors.HexColor("#5b6673"))
    c.drawString(margin + 8 * mm, y, LEGAL_BOUNDARY_NOTICE)
    c.showPage()

    # --- Page 2+: Scaled 2D Floor Plans ---
    # Reuse the exact vector renderer per floor by embedding floor-by-floor metadata sheet + inline?
    # Better: call pdf_exporter helpers directly? We can render each floor cleanly using the shared builder projection!
    from archmind.export.geometry_view import build_floor_projection, choose_scale, north_arrow_tip_vector
    from archmind.export.pdf_exporter import _draw_poly
    from archmind.models.common import PlotSide, WallKind

    chosen_scale = choose_scale(model.plot.width_mm, model.plot.depth_mm, 270.0, 210.0)
    factor = (1.0 / chosen_scale) * mm
    for floor in sorted(model.floors, key=lambda f: f.index):
        proj = build_floor_projection(model, floor_index=floor.index, scale_denom=chosen_scale)
        _page_header(
            c, page_w, page_h,
            f"Floor Plan — {proj.floor_name} (EL +{proj.elevation_mm} mm)",
            f"Scale 1:{proj.scale_denom} (A3) | Units: mm | {'SETBACKS: UNVERIFIED' if proj.setback_is_unverified else 'Setbacks sourced'}",
        )
        plot_w_pt = proj.plot_width_mm * factor
        plot_d_pt = proj.plot_depth_mm * factor
        ox = margin + 22 * mm + max(0.0, (250 * mm - plot_w_pt) / 2.0)
        oy = margin + 20 * mm + max(0.0, (215 * mm - plot_d_pt) / 2.0)
        tx = lambda v: ox + v * factor
        ty = lambda v: oy + v * factor

        c.setFillColor(colors.HexColor("#faf8f3"))
        c.setStrokeColor(colors.HexColor("#1b2430"))
        c.setLineWidth(1.0)
        c.rect(tx(0), ty(0), plot_w_pt, plot_d_pt, fill=1, stroke=1)
        if proj.buildable_polygon:
            c.saveState()
            c.setStrokeColor(colors.HexColor("#9a5b0a"))
            c.setDash(4, 3)
            _draw_poly(c, proj.buildable_polygon, tx, ty, fill=0, stroke=1)
            c.restoreState()
        for room in proj.rooms:
            c.setFillColor(colors.HexColor("#eef3f5") if room.is_exterior else colors.white)
            c.setStrokeColor(colors.HexColor("#cbd5e1"))
            c.setLineWidth(0.3)
            _draw_poly(c, room.polygon, tx, ty, fill=1, stroke=1)
        for wall in proj.walls:
            col = colors.HexColor("#1b2430") if wall.kind == WallKind.EXTERIOR else colors.HexColor("#475569")
            c.setFillColor(col)
            c.setStrokeColor(col)
            for poly in wall.solid_polygons:
                _draw_poly(c, poly, tx, ty, fill=1, stroke=1)
        for door in proj.doors:
            c.setStrokeColor(colors.HexColor("#8b4513"))
            c.setLineWidth(0.85)
            c.line(tx(door.hinge.x), ty(door.hinge.y), tx(door.leaf_end.x), ty(door.leaf_end.y))
            for arc in door.arcs:
                r_pt = arc.radius * factor
                cx_pt, cy_pt = tx(arc.cx), ty(arc.cy)
                c.arc(cx_pt - r_pt, cy_pt - r_pt, cx_pt + r_pt, cy_pt + r_pt, arc.start_deg, arc.end_deg - arc.start_deg)
        for win in proj.windows:
            c.setFillColor(colors.HexColor("#dff2f7"))
            c.setStrokeColor(colors.HexColor("#0f5c6e"))
            _draw_poly(c, win.frame_poly, tx, ty, fill=1, stroke=1)
        c.setFillColor(colors.HexColor("#1b2430"))
        for room in proj.rooms:
            lx, ly = tx(room.label_pos.x), ty(room.label_pos.y)
            c.setFont("Helvetica-Bold", 6)
            c.drawCentredString(lx, ly + 2.5, room.name)
            c.setFont("Helvetica", 5)
            c.drawCentredString(lx, ly - 3.5, f"{room.width_mm}x{room.depth_mm} mm" if room.is_rectangular else f"{room.area_m2:.2f} m2")
        c.setStrokeColor(colors.HexColor("#0f5c6e"))
        c.setFillColor(colors.HexColor("#0f5c6e"))
        c.setFont("Helvetica-Bold", 6.2)
        for dim in proj.dimensions[:2]:
            c.line(tx(dim.dim_p1.x), ty(dim.dim_p1.y), tx(dim.dim_p2.x), ty(dim.dim_p2.y))
            mx, my = tx((dim.dim_p1.x + dim.dim_p2.x) / 2), ty((dim.dim_p1.y + dim.dim_p2.y) / 2)
            c.drawCentredString(mx, my + 3 if dim.orientation == "h" else my, dim.label)

        # Sidebar north arrow & schedule
        sb_x = page_w - margin - 105 * mm
        c.setFillColor(colors.HexColor("#1b2430"))
        c.setFont("Helvetica-Bold", 8.5)
        c.drawString(sb_x, page_h - margin - 40 * mm, f"Road: {proj.road_side.value.upper()} | North: {proj.north_direction_deg:.0f} deg")
        ndx, ndy = north_arrow_tip_vector(proj.north_direction_deg)
        na_cx, na_cy, na_r = sb_x + 75 * mm, page_h - margin - 58 * mm, 9 * mm
        c.circle(na_cx, na_cy, na_r, fill=0, stroke=1)
        c.line(na_cx, na_cy, na_cx + ndx * na_r * 0.85, na_cy + ndy * na_r * 0.85)
        c.drawCentredString(na_cx, na_cy - na_r - 4 * mm, "N")

        sy = page_h - margin - 80 * mm
        c.setFont("Helvetica-Bold", 7.5)
        c.drawString(sb_x, sy, "Room Schedule")
        sy -= 5.5 * mm
        c.setFont("Helvetica", 6.8)
        for room in proj.rooms[:28]:
            c.drawString(sb_x, sy, f"{room.name[:24]} ({room.width_mm}x{room.depth_mm} mm)")
            c.drawRightString(sb_x + 95 * mm, sy, f"{room.area_m2:.2f} m2")
            sy -= 4.6 * mm
        c.showPage()

    # --- 5 Fixed 3D Camera Views (ILLUSTRATIVE) ---
    style_name = model.requirements.architectural_style or "modern minimalist"
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        render_rep = render_five_stylized_views(
            model, style=style_name, output_dir=td, width_px=480, height_px=300
        )
        _page_header(
            c, page_w, page_h,
            "3D Views — Depth & Edge Conditioned (ILLUSTRATIVE)",
            f"Style: {style_name} | Adapter: {render_rep.adapter_mode} | All views locked: {render_rep.all_views_locked} | NOT FOR CONSTRUCTION",
        )
        cols = [(margin + 10 * mm, page_h - margin - 115 * mm),
                (margin + 138 * mm, page_h - margin - 115 * mm),
                (margin + 266 * mm, page_h - margin - 115 * mm),
                (margin + 10 * mm, page_h - margin - 208 * mm),
                (margin + 138 * mm, page_h - margin - 208 * mm)]
        for view, (vx, vy) in zip(render_rep.views, cols):
            if view.stylized_png_path:
                c.drawImage(ImageReader(view.stylized_png_path), vx, vy, width=120 * mm, height=75 * mm)
                c.setFont("Helvetica-Bold", 7)
                c.setFillColor(colors.HexColor("#1b2430"))
                c.drawString(vx, vy - 4.5 * mm, f"{view.camera.label} — ILLUSTRATIVE")
                c.setFont("Helvetica", 6.2)
                c.setFillColor(colors.HexColor("#5b6673"))
                c.drawString(
                    vx, vy - 8.5 * mm,
                    f"edge recall {view.alignment.edge_recall:.0%}, opening lock {view.alignment.opening_lock_score:.0%}",
                )
        c.showPage()

    # --- Bylaw Compliance Table ---
    ry = _page_header(
        c, page_w, page_h,
        "Bylaw Compliance Report",
        (
            f"Jurisdiction: {rule_report.jurisdiction} | Passed: {rule_report.summary.passed}, "
            f"Failed: {rule_report.summary.failed}, Unverified: {rule_report.summary.unverified}"
            if rule_report
            else "No bylaw YAML configured — all checks UNVERIFIED."
        ),
    )
    if rule_report:
        c.setFont("Helvetica-Bold", 7.2)
        c.drawString(margin + 8 * mm, ry, "Rule ID")
        c.drawString(margin + 68 * mm, ry, "Status")
        c.drawString(margin + 96 * mm, ry, "Limit")
        c.drawString(margin + 128 * mm, ry, "Measured")
        c.drawString(margin + 162 * mm, ry, "Source / Clause / Date")
        ry -= 3 * mm
        c.line(margin + 8 * mm, ry, page_w - margin - 8 * mm, ry)
        ry -= 5 * mm
        c.setFont("Helvetica", 6.7)
        for res in rule_report.results:
            if ry < margin + 14 * mm:
                c.showPage()
                ry = _page_header(c, page_w, page_h, "Bylaw Compliance Report (cont.)", rule_report.jurisdiction)
            status_col = "#1f6f4a" if res.status.value == "pass" else ("#a42d2d" if res.status.value == "fail" else "#9a5b0a")
            c.setFillColor(colors.HexColor("#1b2430"))
            c.drawString(margin + 8 * mm, ry, res.rule_id[:30])
            c.setFillColor(colors.HexColor(status_col))
            c.drawString(margin + 68 * mm, ry, res.status.value.upper())
            c.setFillColor(colors.HexColor("#1b2430"))
            c.drawString(margin + 96 * mm, ry, f"{res.value if res.value is not None else '—'} {res.unit}")
            c.drawString(margin + 128 * mm, ry, f"{res.measured_value if res.measured_value is not None else '—'}")
            c.drawString(margin + 162 * mm, ry, f"{res.source_document[:48]} | {res.clause} | {res.date_checked or 'undated'}")
            ry -= 5.2 * mm
    c.showPage()

    # --- Cost Breakdown & Assumptions ---
    cy = _page_header(
        c, page_w, page_h,
        "Quantities, Cost Estimate & Assumptions",
        (
            f"Rate file: {cost_estimate.rate_file} | Currency: {cost_estimate.currency or 'UNVERIFIED'} | "
            f"Unverified items: {len(cost_estimate.unverified_items)}"
            if cost_estimate
            else "Cost estimate unavailable."
        ),
    )
    if cost_estimate:
        c.setFont("Helvetica-Bold", 7.5)
        c.drawString(margin + 8 * mm, cy, "Item")
        c.drawString(margin + 86 * mm, cy, "Qty")
        c.drawString(margin + 118 * mm, cy, "Unit")
        c.drawString(margin + 145 * mm, cy, "Status")
        c.drawRightString(margin + 225 * mm, cy, "Low")
        c.drawRightString(margin + 275 * mm, cy, "Expected")
        c.drawRightString(margin + 325 * mm, cy, "High")
        cy -= 3 * mm
        c.line(margin + 8 * mm, cy, page_w - margin - 8 * mm, cy)
        cy -= 5.5 * mm
        c.setFont("Helvetica", 7.2)
        for item in cost_estimate.items:
            c.setFillColor(colors.HexColor("#1b2430"))
            c.drawString(margin + 8 * mm, cy, item.label[:40])
            c.drawString(margin + 86 * mm, cy, f"{item.quantity:,.2f}")
            c.drawString(margin + 118 * mm, cy, item.unit)
            c.setFillColor(colors.HexColor("#1f6f4a" if item.status.value == "VERIFIED" else "#9a5b0a"))
            c.drawString(margin + 145 * mm, cy, item.status.value)
            c.setFillColor(colors.HexColor("#1b2430"))
            c.drawRightString(margin + 225 * mm, cy, f"{item.cost_low:,.2f}" if item.cost_low is not None else "UNVERIFIED")
            c.drawRightString(margin + 275 * mm, cy, f"{item.cost_expected:,.2f}" if item.cost_expected is not None else "UNVERIFIED")
            c.drawRightString(margin + 325 * mm, cy, f"{item.cost_high:,.2f}" if item.cost_high is not None else "UNVERIFIED")
            cy -= 5.8 * mm
        cy -= 2 * mm
        c.line(margin + 8 * mm, cy, page_w - margin - 8 * mm, cy)
        cy -= 6 * mm
        c.setFont("Helvetica-Bold", 8.5)
        c.drawString(margin + 8 * mm, cy, "Totals (priced items only)")
        c.drawRightString(margin + 225 * mm, cy, f"{cost_estimate.total_low:,.2f}" if cost_estimate.total_low is not None else "UNVERIFIED")
        c.drawRightString(margin + 275 * mm, cy, f"{cost_estimate.total_expected:,.2f}" if cost_estimate.total_expected is not None else "UNVERIFIED")
        c.drawRightString(margin + 325 * mm, cy, f"{cost_estimate.total_high:,.2f}" if cost_estimate.total_high is not None else "UNVERIFIED")
        cy -= 12 * mm

        c.setFont("Helvetica-Bold", 8.5)
        c.drawString(margin + 8 * mm, cy, "Assumptions & Disclaimers")
        cy -= 5.5 * mm
        c.setFont("Helvetica", 7.2)
        for idx, line in enumerate(cost_estimate.assumptions + [LEGAL_BOUNDARY_NOTICE], start=1):
            for wl in _wrap_text(f"{idx}. {line}", 145):
                if cy < margin + 12 * mm:
                    break
                c.drawString(margin + 10 * mm, cy, wl)
                cy -= 4.4 * mm

    c.showPage()
    c.save()
    pdf_bytes = buf.getvalue()
    if output_path is not None:
        Path(output_path).write_bytes(pdf_bytes)
    return pdf_bytes
