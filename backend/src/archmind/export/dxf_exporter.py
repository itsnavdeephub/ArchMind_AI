"""AutoCAD R2010 DXF floor-plan exporter (1 DXF unit = 1 mm, $INSUNITS = 4)."""

from __future__ import annotations

import io
from pathlib import Path

import ezdxf
from ezdxf.document import Drawing
from ezdxf.enums import TextEntityAlignment

from archmind.export.geometry_view import build_floor_projection, north_arrow_tip_vector
from archmind.models.building import BuildingModel
from archmind.models.common import WallKind

LAYERS: list[tuple[str, int]] = [
    ("PLOT", 7),
    ("SETBACK", 30),
    ("WALLS_EXTERIOR", 7),
    ("WALLS_INTERIOR", 8),
    ("DOORS", 34),
    ("WINDOWS", 4),
    ("STAIRS", 5),
    ("FURNITURE", 252),
    ("ROOMS", 251),
    ("DIMENSIONS", 3),
    ("TEXT", 7),
    ("NORTH_ARROW", 1),
    ("SCALE_BAR", 7),
]


def _setup_doc() -> Drawing:
    doc = ezdxf.new("R2010", setup=True)
    doc.header["$INSUNITS"] = 4  # Millimetres
    doc.header["$MEASUREMENT"] = 1  # Metric
    doc.header["$LUNITS"] = 2  # Decimal
    doc.header["$LUPREC"] = 0  # Exact integer mm precision display
    for name, aci in LAYERS:
        if name not in doc.layers:
            doc.layers.add(name, color=aci)
    return doc


def export_building_dxf_document(
    model: BuildingModel,
    floor_gap_mm: int = 6000,
) -> Drawing:
    """Build an ezdxf Drawing placing each floor side-by-side at true 1:1 mm scale."""
    doc = _setup_doc()
    msp = doc.modelspace()

    for idx, floor in enumerate(sorted(model.floors, key=lambda f: f.index)):
        proj = build_floor_projection(model, floor_index=floor.index)
        ox = float(idx * (proj.plot_width_mm + floor_gap_mm))

        def tx(x: float) -> float:
            return ox + x

        # Title text
        title = f"{model.project.name} - {proj.floor_name} (EL +{proj.elevation_mm} mm) [mm]"
        msp.add_text(
            title,
            height=380,
            dxfattribs={"layer": "TEXT"},
        ).set_placement((tx(0), proj.plot_depth_mm + 2100), align=TextEntityAlignment.BOTTOM_LEFT)
        if proj.setback_is_unverified:
            msp.add_text(
                "SETBACKS: UNVERIFIED (CONCEPT ONLY)",
                height=240,
                dxfattribs={"layer": "SETBACK"},
            ).set_placement((tx(0), proj.plot_depth_mm + 1650), align=TextEntityAlignment.BOTTOM_LEFT)

        # Plot boundary
        msp.add_lwpolyline(
            [
                (tx(0), 0),
                (tx(proj.plot_width_mm), 0),
                (tx(proj.plot_width_mm), proj.plot_depth_mm),
                (tx(0), proj.plot_depth_mm),
            ],
            close=True,
            dxfattribs={"layer": "PLOT"},
        )

        # Buildable setback boundary
        if proj.buildable_polygon:
            msp.add_lwpolyline(
                [(tx(p.x), p.y) for p in proj.buildable_polygon],
                close=True,
                dxfattribs={"layer": "SETBACK", "linetype": "DASHED"},
            )

        # Rooms + room labels & exact mm dimensions
        for room in proj.rooms:
            msp.add_lwpolyline(
                [(tx(p.x), p.y) for p in room.polygon],
                close=True,
                dxfattribs={"layer": "ROOMS"},
            )
            dim_txt = (
                f"{room.width_mm}x{room.depth_mm} mm"
                if room.is_rectangular
                else f"{room.area_m2:.2f} m2"
            )
            msp.add_text(room.name, height=260, dxfattribs={"layer": "TEXT"}).set_placement(
                (tx(room.label_pos.x), room.label_pos.y + 180),
                align=TextEntityAlignment.MIDDLE_CENTER,
            )
            msp.add_text(dim_txt, height=190, dxfattribs={"layer": "TEXT"}).set_placement(
                (tx(room.label_pos.x), room.label_pos.y - 120),
                align=TextEntityAlignment.MIDDLE_CENTER,
            )
            msp.add_text(f"{room.area_m2:.2f} m2", height=175, dxfattribs={"layer": "TEXT"}).set_placement(
                (tx(room.label_pos.x), room.label_pos.y - 380),
                align=TextEntityAlignment.MIDDLE_CENTER,
            )

        # Furniture
        for fu in proj.furniture:
            msp.add_lwpolyline(
                [(tx(p.x), p.y) for p in fu.polygon],
                close=True,
                dxfattribs={"layer": "FURNITURE", "linetype": "DASHED"},
            )

        # Stairs
        for st in proj.stairs:
            msp.add_lwpolyline(
                [(tx(p.x), p.y) for p in st.footprint],
                close=True,
                dxfattribs={"layer": "STAIRS"},
            )
            for tl in st.tread_lines:
                msp.add_line((tx(tl.a.x), tl.a.y), (tx(tl.b.x), tl.b.y), dxfattribs={"layer": "STAIRS"})
            msp.add_line(
                (tx(st.arrow_start.x), st.arrow_start.y),
                (tx(st.arrow_end.x), st.arrow_end.y),
                dxfattribs={"layer": "STAIRS"},
            )
            msp.add_text("UP", height=180, dxfattribs={"layer": "TEXT"}).set_placement(
                (tx(st.label_pos.x), st.label_pos.y + 160),
                align=TextEntityAlignment.MIDDLE_CENTER,
            )

        # Walls (cut cleanly at doors and windows)
        for wall in proj.walls:
            layer = "WALLS_EXTERIOR" if wall.kind == WallKind.EXTERIOR else "WALLS_INTERIOR"
            for poly in wall.solid_polygons:
                msp.add_lwpolyline(
                    [(tx(p.x), p.y) for p in poly],
                    close=True,
                    dxfattribs={"layer": layer},
                )

        # Doors (leaves, arcs, sliding bars)
        for door in proj.doors:
            msp.add_line(
                (tx(door.hinge.x), door.hinge.y),
                (tx(door.leaf_end.x), door.leaf_end.y),
                dxfattribs={"layer": "DOORS"},
            )
            if door.second_leaf_hinge and door.second_leaf_end:
                msp.add_line(
                    (tx(door.second_leaf_hinge.x), door.second_leaf_hinge.y),
                    (tx(door.second_leaf_end.x), door.second_leaf_end.y),
                    dxfattribs={"layer": "DOORS"},
                )
            for arc in door.arcs:
                msp.add_arc(
                    center=(tx(arc.cx), arc.cy),
                    radius=arc.radius,
                    start_angle=arc.start_deg,
                    end_angle=arc.end_deg,
                    dxfattribs={"layer": "DOORS"},
                )
            for bar in door.sliding_bars:
                msp.add_line(
                    (tx(bar.a.x), bar.a.y),
                    (tx(bar.b.x), bar.b.y),
                    dxfattribs={"layer": "DOORS"},
                )

        # Windows
        for win in proj.windows:
            msp.add_lwpolyline(
                [(tx(p.x), p.y) for p in win.frame_poly],
                close=True,
                dxfattribs={"layer": "WINDOWS"},
            )
            for gl in win.glazing_lines:
                msp.add_line(
                    (tx(gl.a.x), gl.a.y),
                    (tx(gl.b.x), gl.b.y),
                    dxfattribs={"layer": "WINDOWS"},
                )

        # Native linear DXF DIMENSION entities (exact 1:1 mm)
        dim_overrides = {"dimtxt": 240, "dimasz": 180, "dimdec": 0, "dimexe": 120, "dimexo": 80}
        for dim in proj.dimensions:
            if dim.orientation == "h":
                d_ent = msp.add_linear_dim(
                    base=(tx((dim.dim_p1.x + dim.dim_p2.x) / 2.0), dim.dim_p1.y),
                    p1=(tx(dim.p1.x), dim.p1.y),
                    p2=(tx(dim.p2.x), dim.p2.y),
                    angle=0,
                    override=dim_overrides,
                    dxfattribs={"layer": "DIMENSIONS"},
                )
            else:
                d_ent = msp.add_linear_dim(
                    base=(tx(dim.dim_p1.x), (dim.dim_p1.y + dim.dim_p2.y) / 2.0),
                    p1=(tx(dim.p1.x), dim.p1.y),
                    p2=(tx(dim.p2.x), dim.p2.y),
                    angle=90,
                    override=dim_overrides,
                    dxfattribs={"layer": "DIMENSIONS"},
                )
            d_ent.render()

        # North arrow
        na_cx = tx(proj.plot_width_mm + 1800)
        na_cy = proj.plot_depth_mm * 0.85
        na_r = 600.0
        ndx, ndy = north_arrow_tip_vector(proj.north_direction_deg)
        px, py = -ndy, ndx
        msp.add_circle((na_cx, na_cy), radius=na_r, dxfattribs={"layer": "NORTH_ARROW"})
        msp.add_lwpolyline(
            [
                (na_cx + ndx * na_r, na_cy + ndy * na_r),
                (na_cx - ndx * na_r * 0.5 + px * 220, na_cy - ndy * na_r * 0.5 + py * 220),
                (na_cx - ndx * na_r * 0.5 - px * 220, na_cy - ndy * na_r * 0.5 - py * 220),
            ],
            close=True,
            dxfattribs={"layer": "NORTH_ARROW"},
        )
        msp.add_text(
            f"N ({proj.north_direction_deg:.0f} deg)",
            height=220,
            dxfattribs={"layer": "NORTH_ARROW"},
        ).set_placement((na_cx, na_cy - na_r - 320), align=TextEntityAlignment.MIDDLE_CENTER)

        # Graphic scale bar (exact model-space mm)
        sb_x = tx(0)
        sb_y = -2100.0
        sb_len = float(proj.scale_bar_mm)
        msp.add_lwpolyline(
            [(sb_x, sb_y), (sb_x + sb_len, sb_y), (sb_x + sb_len, sb_y + 180), (sb_x, sb_y + 180)],
            close=True,
            dxfattribs={"layer": "SCALE_BAR"},
        )
        msp.add_text(
            f"SCALE BAR: {proj.scale_bar_mm} mm (1:1 MODEL SPACE, PRINT 1:{proj.scale_denom})",
            height=200,
            dxfattribs={"layer": "SCALE_BAR"},
        ).set_placement((sb_x, sb_y - 320), align=TextEntityAlignment.BOTTOM_LEFT)

    return doc


def export_building_dxf(
    model: BuildingModel,
    output_path: str | Path | None = None,
    floor_gap_mm: int = 6000,
) -> bytes:
    """Serialize BuildingModel DXF to UTF-8 bytes and optionally write to disk."""
    doc = export_building_dxf_document(model, floor_gap_mm=floor_gap_mm)
    stream = io.StringIO()
    doc.write(stream)
    data = stream.getvalue().encode("utf-8")
    if output_path is not None:
        Path(output_path).write_bytes(data)
    return data
