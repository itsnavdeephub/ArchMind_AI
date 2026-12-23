"""Ensure exported JSON Schema and TypeScript types match Pydantic schemas byte-for-byte."""

from __future__ import annotations

from pathlib import Path

from archmind.models.export_schema import (
    INTAKE_TS_PATH,
    SCHEMA_PATH,
    TS_PATH,
    build_json_schema,
    render_intake_typescript_types,
    render_json_schema,
    render_typescript_types,
)


def test_exported_json_schema_is_in_sync() -> None:
    expected = render_json_schema(build_json_schema())
    actual = Path(SCHEMA_PATH).read_text(encoding="utf-8")
    assert actual == expected, (
        "schemas/building_model.schema.json is out of date; "
        "run `.venv/bin/python -m archmind.models.export_schema`."
    )


def test_exported_typescript_types_are_in_sync() -> None:
    expected = render_typescript_types(build_json_schema())
    actual = Path(TS_PATH).read_text(encoding="utf-8")
    assert actual == expected, (
        "frontend/src/types/building.ts is out of date; "
        "run `.venv/bin/python -m archmind.models.export_schema`."
    )


def test_exported_intake_typescript_types_are_in_sync() -> None:
    expected = render_intake_typescript_types()
    actual = Path(INTAKE_TS_PATH).read_text(encoding="utf-8")
    assert actual == expected, (
        "frontend/src/types/intake.ts is out of date; "
        "run `.venv/bin/python -m archmind.models.export_schema`."
    )


def test_all_required_domain_entities_exist_in_schema() -> None:
    schema = build_json_schema()
    root_props = set(schema["properties"].keys())
    for key in ("project", "plot", "requirements", "floors", "stairs", "versions", "unit"):
        assert key in root_props

    floor_props = set(schema["$defs"]["Floor"]["properties"].keys())
    for key in ("rooms", "walls", "doors", "windows", "furniture"):
        assert key in floor_props

    plot_props = set(schema["$defs"]["Plot"]["properties"].keys())
    for key in ("width_mm", "depth_mm", "road_side", "north_direction_deg", "setbacks_mm"):
        assert key in plot_props

    room_props = set(schema["$defs"]["Room"]["properties"].keys())
    assert "polygon" in room_props and "room_type" in room_props
