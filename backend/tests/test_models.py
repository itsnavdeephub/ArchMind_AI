"""Unit tests for ArchMind AI Pydantic BuildingModel schemas."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from archmind.models import BuildingModel, Point2D, RoomType, VerificationStatus

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "fixtures"
FIXTURE_FILES = sorted(FIXTURES_DIR.glob("*.json"))


@pytest.mark.parametrize("fixture_path", FIXTURE_FILES, ids=lambda p: p.name)
def test_fixture_loads_and_roundtrips_json(fixture_path: Path) -> None:
    raw = fixture_path.read_text(encoding="utf-8")
    model = BuildingModel.model_validate_json(raw)
    assert model.unit == "mm"
    assert model.schema_version == "1.0.0"
    assert model.plot.setbacks_mm.source_ref.status == VerificationStatus.UNVERIFIED

    dumped = model.model_dump_json()
    reloaded = BuildingModel.model_validate_json(dumped)
    assert reloaded == model


def test_exactly_three_sample_fixtures_exist() -> None:
    assert len(FIXTURE_FILES) == 3


def test_extra_keys_forbidden_everywhere() -> None:
    data = FIXTURE_FILES[0].read_text(encoding="utf-8")
    model = BuildingModel.model_validate_json(data)
    payload = model.model_dump(mode="json")
    payload["unexpected_field"] = 123
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        BuildingModel.model_validate(payload)

    req_payload = model.model_dump(mode="json")
    req_payload["requirements"]["raw_polygon"] = [{"x": 0, "y": 0}]
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        BuildingModel.model_validate(req_payload)


def test_mm_coordinates_and_dimensions_require_strict_integers() -> None:
    with pytest.raises(ValidationError):
        Point2D(x=100.5, y=200)  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        Point2D(x="100", y=200)  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        Point2D(x=True, y=200)  # type: ignore[arg-type]


def test_requirements_enforce_v1_two_floor_cap() -> None:
    model = BuildingModel.model_validate_json(FIXTURE_FILES[0].read_text(encoding="utf-8"))
    payload = model.model_dump(mode="json")
    payload["requirements"]["max_floors"] = 3
    with pytest.raises(ValidationError):
        BuildingModel.model_validate(payload)


def test_north_direction_bounds() -> None:
    model = BuildingModel.model_validate_json(FIXTURE_FILES[0].read_text(encoding="utf-8"))
    payload = model.model_dump(mode="json")
    payload["plot"]["north_direction_deg"] = 360.0
    assert BuildingModel.model_validate(payload).plot.north_direction_deg == 0.0

    payload["plot"]["north_direction_deg"] = -1.0
    assert BuildingModel.model_validate(payload).plot.north_direction_deg == 359.0

    payload["plot"]["north_direction_deg"] = float("nan")
    with pytest.raises(ValidationError):
        BuildingModel.model_validate(payload)


def test_room_type_enum_contains_expected_residential_types() -> None:
    values = {rt.value for rt in RoomType}
    for expected in ("living", "dining", "kitchen", "bedroom", "bathroom", "staircase", "courtyard"):
        assert expected in values
