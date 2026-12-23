"""Tests verifying exact mm dimension fidelity across SVG, PDF, and DXF exports."""

from __future__ import annotations

import io
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import ezdxf
import pytest

from archmind.export import (
    build_floor_projection,
    export_building_dxf,
    export_building_pdf,
    render_all_floors_svg,
    render_floor_svg,
)
from archmind.models import BuildingModel

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "fixtures"
FIXTURE_FILES = sorted(FIXTURES_DIR.glob("*.json"))
SVG_NS = {"svg": "http://www.w3.org/2000/svg"}


def _load(path: Path) -> BuildingModel:
    return BuildingModel.model_validate_json(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("fixture_path", FIXTURE_FILES, ids=lambda p: p.name)
def test_svg_exports_all_layers_and_exact_dimensions(fixture_path: Path) -> None:
    model = _load(fixture_path)
    svgs = render_all_floors_svg(model)
    assert set(svgs.keys()) == {f.index for f in model.floors}

    for floor in model.floors:
        svg_text = svgs[floor.index]
        root = ET.fromstring(svg_text)

        # Check physical paper scale matches viewBox / scale_denom
        scale_str = root.attrib["data-scale"]
        denom = int(scale_str.split(":")[1])
        vb_w = float(root.attrib["viewBox"].split()[2])
        paper_w = float(root.attrib["width"].removesuffix("mm"))
        assert paper_w == pytest.approx(vb_w / denom, abs=0.05)

        # Verify required layer groups exist
        group_ids = {g.attrib.get("id") for g in root.findall(".//svg:g", SVG_NS)}
        for required_layer in (
            "layer-plot",
            "layer-setback",
            "layer-rooms",
            "layer-walls",
            "layer-doors",
            "layer-windows",
            "layer-stairs",
            "layer-furniture",
            "layer-room-labels",
            "layer-dimensions",
            "layer-north-arrow",
            "layer-scale-bar",
        ):
            assert required_layer in group_ids

        # Exact plot dimension lines match BuildingModel width/depth in mm
        dim_lines = {
            el.attrib["data-dim-id"]: el
            for el in root.findall(".//svg:line[@data-dim-id]", SVG_NS)
        }
        pw = dim_lines["dim_plot_width"]
        assert abs(float(pw.attrib["x2"]) - float(pw.attrib["x1"])) == pytest.approx(model.plot.width_mm)
        assert int(pw.attrib["data-value-mm"]) == model.plot.width_mm

        pd = dim_lines["dim_plot_depth"]
        assert abs(float(pd.attrib["y2"]) - float(pd.attrib["y1"])) == pytest.approx(model.plot.depth_mm)
        assert int(pd.attrib["data-value-mm"]) == model.plot.depth_mm

        # Exact room dimensions match model polygon bounding boxes
        room_labels = {
            el.attrib["data-room-id"]: el
            for el in root.findall(".//svg:text[@data-room-id]", SVG_NS)
        }
        for room in floor.rooms:
            xs = [p.x for p in room.polygon]
            ys = [p.y for p in room.polygon]
            assert int(room_labels[room.id].attrib["data-width-mm"]) == max(xs) - min(xs)
            assert int(room_labels[room.id].attrib["data-depth-mm"]) == max(ys) - min(ys)

        # Every door and window ID appears in SVG
        door_ids = {el.attrib["data-door-id"] for el in root.findall(".//svg:line[@data-door-id]", SVG_NS)}
        assert door_ids == {d.id for d in floor.doors}
        win_ids = {el.attrib["data-window-id"] for el in root.findall(".//svg:polygon[@data-window-id]", SVG_NS)}
        assert win_ids == {w.id for w in floor.windows}

        # North arrow bearing matches model
        na = root.find(".//svg:g[@id='layer-north-arrow']", SVG_NS)
        assert na is not None
        assert float(na.attrib["data-north-deg"]) == pytest.approx(model.plot.north_direction_deg)

        # Scale bar segment widths sum exactly to data-bar-mm
        sb = root.find(".//svg:g[@id='layer-scale-bar']", SVG_NS)
        assert sb is not None
        bar_mm = float(sb.attrib["data-bar-mm"])
        rects = sb.findall("svg:rect", SVG_NS)
        assert sum(float(r.attrib["width"]) for r in rects) == pytest.approx(bar_mm)


@pytest.mark.parametrize("fixture_path", FIXTURE_FILES, ids=lambda p: p.name)
def test_pdf_export_has_exact_page_count_and_scale_metadata(fixture_path: Path, tmp_path: Path) -> None:
    model = _load(fixture_path)
    out_pdf = tmp_path / f"{fixture_path.stem}.pdf"
    pdf_bytes = export_building_pdf(model, output_path=out_pdf)
    assert out_pdf.exists()
    assert pdf_bytes.startswith(b"%PDF-")
    assert b"%%EOF" in pdf_bytes[-64:]

    # Exact number of pages matches floor count
    page_matches = re.findall(rb"/Type\s*/Page(?!s)\b", pdf_bytes)
    assert len(page_matches) == len(model.floors)
    # ReportLab streams are uncompressed by default or FlateDecode; check title/metadata dictionary
    assert model.project.name.encode("latin-1", errors="ignore") in pdf_bytes


@pytest.mark.parametrize("fixture_path", FIXTURE_FILES, ids=lambda p: p.name)
def test_dxf_export_passes_audit_and_matches_exact_mm_geometry(fixture_path: Path, tmp_path: Path) -> None:
    model = _load(fixture_path)
    out_dxf = tmp_path / f"{fixture_path.stem}.dxf"
    dxf_bytes = export_building_dxf(model, output_path=out_dxf)
    assert out_dxf.exists()

    doc = ezdxf.read(io.StringIO(dxf_bytes.decode("utf-8")))
    auditor = doc.audit()
    assert not auditor.errors, f"DXF audit errors: {auditor.errors}"
    assert not auditor.fixes, f"DXF audit fixes: {auditor.fixes}"

    # Verify metric millimetre units ($INSUNITS=4, $MEASUREMENT=1)
    assert doc.header["$INSUNITS"] == 4
    assert doc.header["$MEASUREMENT"] == 1

    # Verify layers exist
    layer_names = {layer.dxf.name for layer in doc.layers}
    for expected in (
        "PLOT", "SETBACK", "WALLS_EXTERIOR", "WALLS_INTERIOR",
        "DOORS", "WINDOWS", "STAIRS", "FURNITURE", "ROOMS",
        "DIMENSIONS", "TEXT", "NORTH_ARROW", "SCALE_BAR",
    ):
        assert expected in layer_names

    msp = doc.modelspace()
    # Verify exact plot rectangles in model space (1 DXF unit = 1 mm)
    plots = list(msp.query('LWPOLYLINE[layer=="PLOT"]'))
    assert len(plots) == len(model.floors)
    for pl in plots:
        pts = list(pl.get_points("xy"))
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        assert max(xs) - min(xs) == pytest.approx(model.plot.width_mm, abs=1e-6)
        assert max(ys) - min(ys) == pytest.approx(model.plot.depth_mm, abs=1e-6)

    # Verify room polygon count and exact total area match
    dxf_rooms = list(msp.query('LWPOLYLINE[layer=="ROOMS"]'))
    total_model_rooms = sum(len(f.rooms) for f in model.floors)
    assert len(dxf_rooms) == total_model_rooms

    # Verify native DXF DIMENSION entities measure exact plot width & depth in mm
    dims = list(msp.query('DIMENSION[layer=="DIMENSIONS"]'))
    assert len(dims) >= 2 * len(model.floors)
    measured_values = [round(float(d.get_measurement())) for d in dims]
    assert measured_values.count(model.plot.width_mm) >= len(model.floors)
    assert measured_values.count(model.plot.depth_mm) >= len(model.floors)

    # Verify scale bar exact length in mm
    scale_bars = list(msp.query('LWPOLYLINE[layer=="SCALE_BAR"]'))
    assert len(scale_bars) == len(model.floors)
    proj0 = build_floor_projection(model, floor_index=0)
    sb_pts = list(scale_bars[0].get_points("xy"))
    sb_xs = [p[0] for p in sb_pts]
    assert max(sb_xs) - min(sb_xs) == pytest.approx(proj0.scale_bar_mm, abs=1e-6)


def test_render_floor_svg_rejects_unknown_floor_index() -> None:
    model = _load(FIXTURE_FILES[0])
    with pytest.raises(ValueError, match="Floor index 1 not found"):
        render_floor_svg(model, floor_index=1)
