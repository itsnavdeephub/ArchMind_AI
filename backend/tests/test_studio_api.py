"""End-to-end API tests for /api/studio/* routes linking all backend engines to the frontend."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from archmind.api.app import create_app

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_3BHK = REPO_ROOT / "fixtures" / "family_3bhk_two_floor.json"
SYNTHETIC_RATES = REPO_ROOT / "backend" / "tests" / "fixtures" / "synthetic_rates_test.csv"


def _client() -> TestClient:
    return TestClient(create_app())


def test_studio_options_returns_three_canonical_models() -> None:
    client = _client()
    resp = client.get("/api/studio/options")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["options"]) == 3
    assert [o["option"] for o in body["options"]] == ["A", "B", "C"]
    for opt in body["options"]:
        assert opt["model"]["floors"]


def test_studio_validate_and_cost_and_csv_upload() -> None:
    client = _client()
    model = json.loads(FIXTURE_3BHK.read_text(encoding="utf-8"))

    val_resp = client.post("/api/studio/validate", json={"model": model})
    assert val_resp.status_code == 200
    val_body = val_resp.json()
    assert val_body["validation"]["is_valid"] is True
    assert val_body["rules"]["summary"]["total"] > 0

    cost_resp = client.post("/api/studio/cost", json={"model": model})
    assert cost_resp.status_code == 200
    cost_body = cost_resp.json()
    assert len(cost_body["items"]) == 8
    assert cost_body["total_expected"] is None  # template CSV is UNVERIFIED

    upload_resp = client.post(
        "/api/studio/cost/upload-csv",
        data={"model_json": json.dumps(model)},
        files={"file": ("rates.csv", SYNTHETIC_RATES.read_bytes(), "text/csv")},
    )
    assert upload_resp.status_code == 200
    upload_body = upload_resp.json()
    assert upload_body["total_expected"] > 0

    tmpl = client.get("/api/studio/rates-template")
    assert tmpl.status_code == 200
    assert "item_key" in tmpl.text


def test_studio_edit_command_and_exports() -> None:
    client = _client()
    model = json.loads(FIXTURE_3BHK.read_text(encoding="utf-8"))

    edit_resp = client.post(
        "/api/studio/edit",
        json={"model": model, "edit_text": "add a 1000x1200 mm window in the living room"},
    )
    assert edit_resp.status_code == 200
    assert edit_resp.json()["outcome"]["status"] in ("applied", "rejected", "ambiguous")

    svg = client.post("/api/studio/export/svg", json={"model": model, "floor_index": 0})
    assert svg.status_code == 200
    assert "<svg" in svg.text

    pdf = client.post("/api/studio/export/pdf", json={"model": model})
    assert pdf.status_code == 200
    assert pdf.content.startswith(b"%PDF")

    dxf = client.post("/api/studio/export/dxf", json={"model": model})
    assert dxf.status_code == 200
    assert b"SECTION" in dxf.content

    report = client.post("/api/studio/export/report.pdf", json={"model": model})
    assert report.status_code == 200
    assert report.content.startswith(b"%PDF")


def test_studio_render_five_views_and_solver() -> None:
    client = _client()
    model = json.loads(FIXTURE_3BHK.read_text(encoding="utf-8"))

    render = client.post(
        "/api/studio/render-views",
        json={"model": model, "style": "warm modern", "width_px": 256, "height_px": 160},
    )
    assert render.status_code == 200
    rb = render.json()
    assert len(rb["views"]) == 5
    assert rb["all_views_aligned"] is True
    assert rb["views"][0]["image_data_url"].startswith("data:image/png;base64,")

    solve = client.post(
        "/api/studio/generate-layouts",
        json={
            "project_name": "Smoke House",
            "plot_width_mm": 12000,
            "plot_depth_mm": 15000,
            "road_side": "south",
            "max_floors": 1,
            "bedrooms": 2,
            "bathrooms": 2,
            "family_size": 4,
            "parking_spaces": 1,
            "num_layouts": 2,
            "max_total_seconds": 15.0,
        },
    )
    assert solve.status_code == 200
    sb = solve.json()
    assert sb["status"] in ("solved", "partial", "infeasible")
    assert len(sb["layouts"]) >= 1
