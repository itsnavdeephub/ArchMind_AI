"""Unit tests for BuildingModel validation (valid fixtures + deliberately broken cases)."""

from __future__ import annotations

from pathlib import Path

import pytest

from archmind.models import BuildingModel, Door, DoorType, Point2D, Room, RoomType
from archmind.validation import (
    BuildingValidationError,
    assert_valid_building_model,
    validate_building_model,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "fixtures"
FIXTURE_FILES = sorted(FIXTURES_DIR.glob("*.json"))


def _load(name: str) -> BuildingModel:
    return BuildingModel.model_validate_json((FIXTURES_DIR / name).read_text(encoding="utf-8"))


def _rect(x0: int, y0: int, x1: int, y1: int) -> list[Point2D]:
    return [
        Point2D(x=x0, y=y0),
        Point2D(x=x1, y=y0),
        Point2D(x=x1, y=y1),
        Point2D(x=x0, y=y1),
    ]


@pytest.mark.parametrize("fixture_path", FIXTURE_FILES, ids=lambda p: p.name)
def test_all_sample_fixtures_pass_validation(fixture_path: Path) -> None:
    model = BuildingModel.model_validate_json(fixture_path.read_text(encoding="utf-8"))
    result = validate_building_model(model)
    assert result.is_valid, f"Expected valid model, got issues: {result.issues}"
    assert_valid_building_model(model)


def test_overlapping_rooms_fail_with_clear_message() -> None:
    model = _load("compact_1bhk_single_floor.json")
    # Expand living room 500 mm east into kitchen
    model.floors[0].rooms[0].polygon = _rect(1100, 2100, 5600, 6100)
    result = validate_building_model(model)
    assert not result.is_valid
    overlap_issues = [i for i in result.issues if i.code == "ROOM_OVERLAP"]
    assert overlap_issues
    msg = overlap_issues[0].message
    assert "f0_living" in msg and "f0_kitchen" in msg and "overlap" in msg.lower()

    with pytest.raises(BuildingValidationError, match="ROOM_OVERLAP"):
        assert_valid_building_model(model)


def test_identical_overlapping_rooms_fail() -> None:
    model = _load("compact_1bhk_single_floor.json")
    model.floors[0].rooms[1].polygon = list(model.floors[0].rooms[0].polygon)
    result = validate_building_model(model)
    assert any(i.code == "ROOM_OVERLAP" for i in result.issues)


def test_room_outside_buildable_area_fails_with_clear_message() -> None:
    model = _load("compact_1bhk_single_floor.json")
    # Push living room south past south setback y=2000 into setback zone
    model.floors[0].rooms[0].polygon = _rect(1100, 1500, 5100, 6100)
    result = validate_building_model(model)
    assert not result.is_valid
    issues = [i for i in result.issues if i.code == "OUTSIDE_BUILDABLE_AREA"]
    assert any("f0_living" in i.message and "buildable area" in i.message.lower() for i in issues)


def test_wall_thickness_protruding_into_setback_fails() -> None:
    model = _load("compact_1bhk_single_floor.json")
    # Move south wall centerline onto boundary y=2000 so 100 mm outer half pokes out to y=1900
    model.floors[0].walls[0].start = Point2D(x=1100, y=2000)
    model.floors[0].walls[0].end = Point2D(x=7900, y=2000)
    result = validate_building_model(model)
    issues = [i for i in result.issues if i.code == "OUTSIDE_BUILDABLE_AREA"]
    assert any("f0_w_south" in i.message and "200 mm" in i.message for i in issues)


def test_furniture_outside_room_and_buildable_area_fails() -> None:
    model = _load("compact_1bhk_single_floor.json")
    # Move sofa across west wall outside both f0_living and buildable area
    model.floors[0].furniture[0].position = Point2D(x=1200, y=4000)
    result = validate_building_model(model)
    codes = {i.code for i in result.issues}
    assert "FURNITURE_OUTSIDE_ROOM" in codes
    assert "OUTSIDE_BUILDABLE_AREA" in codes
    assert any("f0_fu_sofa" in i.message for i in result.issues)


def test_unreachable_room_on_ground_floor_fails_with_clear_message() -> None:
    model = _load("compact_1bhk_single_floor.json")
    # Remove the only door to utility
    model.floors[0].doors = [d for d in model.floors[0].doors if d.id != "f0_d_util"]
    result = validate_building_model(model)
    assert not result.is_valid
    unreach = [i for i in result.issues if i.code == "ROOM_UNREACHABLE"]
    assert len(unreach) == 1
    assert "f0_utility" in unreach[0].message
    assert "not reachable by any door" in unreach[0].message.lower()


def test_missing_exterior_entry_door_makes_all_rooms_unreachable() -> None:
    model = _load("compact_1bhk_single_floor.json")
    model.floors[0].doors = [d for d in model.floors[0].doors if d.id != "f0_d_main"]
    result = validate_building_model(model)
    assert any(i.code == "NO_EXTERIOR_ENTRY" for i in result.issues)
    unreach_ids = {i.element_ids[0] for i in result.issues if i.code == "ROOM_UNREACHABLE"}
    assert unreach_ids == {r.id for r in model.floors[0].rooms}


def test_disconnected_upper_floor_without_stair_fails() -> None:
    model = _load("family_3bhk_two_floor.json")
    model.stairs = []
    result = validate_building_model(model)
    unreach_ids = {i.element_ids[0] for i in result.issues if i.code == "ROOM_UNREACHABLE"}
    assert unreach_ids == {r.id for r in model.floors[1].rooms}


def test_upper_floor_exterior_door_cannot_bypass_stair_reachability() -> None:
    model = _load("family_3bhk_two_floor.json")
    model.stairs = []
    model.floors[1].doors.append(
        Door(
            id="u_d_floating",
            wall_id="u_w_east",
            door_type=DoorType.BALCONY,
            offset_mm=100,
            width_mm=900,
            height_mm=2100,
            from_room_id=None,
            to_room_id="u_balcony",
        )
    )
    result = validate_building_model(model)
    assert any(i.code == "INVALID_DOOR" and "upper-floor" in i.message.lower() for i in result.issues)
    assert any(i.code == "ROOM_UNREACHABLE" for i in result.issues)


def test_self_intersecting_room_polygon_fails() -> None:
    model = _load("compact_1bhk_single_floor.json")
    model.floors[0].rooms.append(
        Room(
            id="f0_bad_poly",
            name="Bad Room",
            room_type=RoomType.STORAGE,
            polygon=[
                Point2D(x=1200, y=2200),
                Point2D(x=2200, y=3200),
                Point2D(x=2200, y=2200),
                Point2D(x=1200, y=3200),
            ],
        )
    )
    result = validate_building_model(model)
    assert any(
        i.code == "INVALID_POLYGON" and "self-intersecting" in i.message and "f0_bad_poly" in i.message
        for i in result.issues
    )


def test_opening_out_of_wall_and_opening_overlap_fail() -> None:
    model = _load("compact_1bhk_single_floor.json")
    # Overlap living window with main entry door (door is [600, 1600])
    model.floors[0].windows[0].offset_mm = 1200
    # Push kitchen window beyond south wall length (6800 mm)
    model.floors[0].windows[1].offset_mm = 6000
    result = validate_building_model(model)
    assert any(i.code == "OPENING_OVERLAP" and "f0_d_main" in i.message for i in result.issues)
    assert any(i.code == "OPENING_OUT_OF_WALL" and "f0_win_kit" in i.message for i in result.issues)


def test_stair_outside_room_and_buildable_area_fail() -> None:
    model = _load("courtyard_l_shape_two_floor.json")
    # Shift stair footprint into east setback zone and outside c0_stair/c1_stair
    model.stairs[0].footprint = _rect(13000, 12700, 14000, 14700)
    result = validate_building_model(model)
    codes = {i.code for i in result.issues}
    assert "OUTSIDE_BUILDABLE_AREA" in codes
    assert "STAIR_OUTSIDE_ROOM" in codes


def test_plot_setbacks_leaving_no_buildable_area_fail() -> None:
    model = _load("compact_1bhk_single_floor.json")
    model.plot.setbacks_mm.west_mm = 5000
    model.plot.setbacks_mm.east_mm = 4500
    result = validate_building_model(model)
    assert any(i.code == "INVALID_PLOT" and "no buildable area" in i.message.lower() for i in result.issues)


def test_explicit_buildable_polygon_outside_plot_fails() -> None:
    model = _load("courtyard_l_shape_two_floor.json")
    model.plot.buildable_polygon = _rect(2500, 2000, 16000, 15000)
    result = validate_building_model(model)
    assert any(i.code == "INVALID_PLOT" and "outside plot bounds" in i.message.lower() for i in result.issues)


def test_invalid_versions_duplicate_ids_and_floor_sequence_fail() -> None:
    model = _load("compact_1bhk_single_floor.json")
    model.versions[1].parent_version = 99
    model.floors[0].rooms[1].id = model.floors[0].rooms[0].id
    model.floors[0].index = 1
    result = validate_building_model(model)
    codes = {i.code for i in result.issues}
    assert "INVALID_VERSION" in codes
    assert "DUPLICATE_ID" in codes
    assert "INVALID_FLOOR_SEQUENCE" in codes


def test_secondary_road_side_repeating_primary_fails() -> None:
    model = _load("courtyard_l_shape_two_floor.json")
    model.plot.secondary_road_sides = [model.plot.road_side]
    result = validate_building_model(model)
    assert any(i.code == "INVALID_PLOT" and "secondary road" in i.message.lower() for i in result.issues)


def test_door_unknown_wall_and_self_loop_and_both_null_fail() -> None:
    model = _load("compact_1bhk_single_floor.json")
    model.floors[0].doors.extend(
        [
            Door(
                id="bad_d1",
                wall_id="no_such_wall",
                door_type=DoorType.INTERIOR,
                offset_mm=0,
                width_mm=800,
                height_mm=2100,
                from_room_id="f0_living",
                to_room_id="f0_living",
            ),
            Door(
                id="bad_d2",
                wall_id="f0_w_south",
                door_type=DoorType.MAIN_ENTRY,
                offset_mm=500,
                width_mm=800,
                height_mm=2100,
                from_room_id=None,
                to_room_id=None,
            ),
        ]
    )
    result = validate_building_model(model)
    assert any(i.code == "INVALID_REFERENCE" and "no_such_wall" in i.message for i in result.issues)
    assert any(i.code == "INVALID_DOOR" and "itself" in i.message for i in result.issues)
    assert any(i.code == "INVALID_DOOR" and "null on both sides" in i.message for i in result.issues)
