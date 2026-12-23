"""30-command test suite for typed edits, ambiguity, hard-rule rejection, diffs, and undo."""

from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from archmind.edits import (
    EditSession,
    OpenAICompatibleEditParser,
    RuleBasedEditParser,
    validate_edit_command_payload,
)
from archmind.models import BuildingModel
from archmind.rules import load_bylaws_yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "fixtures"
SYNTHETIC_BYLAWS = Path(__file__).resolve().parent / "fixtures" / "synthetic_bylaws_test.yaml"
SYNTHETIC_RATES = Path(__file__).resolve().parent / "fixtures" / "synthetic_rates_test.csv"


def _load(name: str) -> BuildingModel:
    return BuildingModel.model_validate_json((FIXTURES_DIR / name).read_text(encoding="utf-8"))


def _session(fixture: str = "compact_1bhk_single_floor.json", with_bylaws: bool = True) -> EditSession:
    ruleset = load_bylaws_yaml(SYNTHETIC_BYLAWS) if with_bylaws else None
    if ruleset is not None and fixture == "compact_1bhk_single_floor.json":
        # Relax parking_min to 0 for compact_1bhk so unrelated baseline rules pass cleanly
        ruleset = ruleset.model_copy(
            update={
                "rules": [
                    r.model_copy(update={"value": 0}) if r.id == "parking_spaces_min" else r
                    for r in ruleset.rules
                ]
            }
        )
    return EditSession(_load(fixture), ruleset=ruleset, rates_csv_path=SYNTHETIC_RATES)


# 30 parameterized behavioral test commands!
COMMANDS_30: list[tuple[str, str, str, str, str]] = [
    # (id, fixture, request_text, expected_status, expected_substring)
    ("c01_kitchen_2ft_wider", "compact_1bhk_single_floor.json", "make the kitchen 2 feet wider", "applied", "3410 mm"),
    ("c02_kitchen_1ft_wider_2f", "family_3bhk_two_floor.json", "make the kitchen 1 foot wider", "applied", "3305 mm"),
    ("c03_shrink_bed_depth", "compact_1bhk_single_floor.json", "shrink the bedroom depth by 200 mm", "applied", "2900 mm"),
    ("c04_kitchen_target_width", "compact_1bhk_single_floor.json", "set kitchen width to 3.2 m", "applied", "3200 mm"),
    ("c05_rename_living", "compact_1bhk_single_floor.json", "rename living room to Family Lounge", "applied", "Family Lounge"),
    ("c06_convert_study_to_bed", "family_3bhk_two_floor.json", "turn the study on ground floor into a bedroom", "applied", "bedroom"),
    ("c07_swap_kitchen_living", "compact_1bhk_single_floor.json", "swap kitchen and living", "applied", "Swapped"),
    ("c08_widen_main_door", "compact_1bhk_single_floor.json", "widen door f0_d_main to 1100 mm", "applied", "1100"),
    ("c09_narrow_bath_door", "compact_1bhk_single_floor.json", "narrow door f0_d_bath1 by 50 mm", "applied", "750"),
    ("c10_taller_kit_door", "compact_1bhk_single_floor.json", "make door f0_d_kit taller by 100 mm", "applied", "2200"),
    ("c11_widen_living_win", "compact_1bhk_single_floor.json", "widen window f0_win_liv by 200 mm", "applied", "1700"),
    ("c12_window_sill_height", "compact_1bhk_single_floor.json", "set window f0_win_kit sill height to 1100 mm", "applied", "sill 1100"),
    ("c13_add_living_window", "compact_1bhk_single_floor.json", "add a 1000x1200 mm window in the living room", "applied", "Added window"),
    ("c14_add_bedroom_window", "compact_1bhk_single_floor.json", "add a 600x600 mm window in the bedroom", "applied", "Added window"),
    ("c15_remove_win_breaks_vent", "family_3bhk_two_floor.json", "remove window g_win_bed1", "rejected", "ventilation_opening_ratio_min"),
    ("c16_remove_door_unreachable", "compact_1bhk_single_floor.json", "remove door f0_d_util", "rejected", "ROOM_UNREACHABLE"),
    ("c17_remove_main_door", "compact_1bhk_single_floor.json", "remove door f0_d_main", "rejected", "NO_EXTERIOR_ENTRY"),
    ("c18_interior_walls_120", "compact_1bhk_single_floor.json", "make interior walls 120 mm", "applied", "120 mm"),
    ("c19_ext_walls_500_setback", "compact_1bhk_single_floor.json", "make exterior walls 500 mm", "rejected", "OUTSIDE_BUILDABLE_AREA"),
    ("c20_floor_height_plus_300", "compact_1bhk_single_floor.json", "increase floor height by 300 mm", "applied", "3500 mm"),
    ("c21_floor_height_11m_fail", "compact_1bhk_single_floor.json", "set floor height to 11 m", "rejected", "building_height_max"),
    ("c22_stair_width_1100", "family_3bhk_two_floor.json", "make stair width 1100 mm", "applied", "1100 mm"),
    ("c23_stair_riser_210_fail", "family_3bhk_two_floor.json", "make stair riser 210 mm", "rejected", "stair_riser_height_max"),
    ("c24_stair_tread_200_fail", "family_3bhk_two_floor.json", "set stair tread to 200 mm", "rejected", "stair_tread_depth_min"),
    ("c25_ambig_missing_amount", "compact_1bhk_single_floor.json", "make the bedroom wider", "ambiguous", "how much"),
    ("c26_ambig_missing_room", "compact_1bhk_single_floor.json", "make the room 2 feet wider", "ambiguous", "Which room"),
    ("c27_ambig_multi_bedrooms", "family_3bhk_two_floor.json", "make the bedroom 1 foot wider", "ambiguous", "Multiple rooms match"),
    ("c28_kitchen_10ft_breaks", "compact_1bhk_single_floor.json", "make the kitchen 10 feet wider", "rejected", "hard rule"),
    ("c29_north_setback_breaks", "compact_1bhk_single_floor.json", "set north setback to 2000 mm", "rejected", "OUTSIDE_BUILDABLE_AREA"),
    ("c30_unsupported_gibberish", "compact_1bhk_single_floor.json", "paint the clouds purple", "unsupported", "Could not map"),
]


@pytest.mark.parametrize(
    "case_id,fixture,request_text,expected_status,expected_sub",
    COMMANDS_30,
    ids=[c[0] for c in COMMANDS_30],
)
def test_thirty_edit_commands(
    case_id: str,
    fixture: str,
    request_text: str,
    expected_status: str,
    expected_sub: str,
) -> None:
    session = _session(fixture)
    initial_version = session.current.version
    outcome = session.apply_text(request_text)

    assert outcome.status == expected_status, f"{case_id}: {outcome.message}"
    assert expected_sub.lower() in outcome.message.lower(), f"{case_id}: '{expected_sub}' not in '{outcome.message}'"

    if expected_status == "applied":
        assert outcome.version == initial_version + 1
        assert outcome.validation is not None and outcome.validation.is_valid
        assert outcome.diff is not None and outcome.diff.geometry_changes
        assert session.model.versions[-1].version == outcome.version
    else:
        assert outcome.version == initial_version
        assert session.current.version == initial_version


def test_version_history_cost_deltas_and_multi_step_undo() -> None:
    session = _session("compact_1bhk_single_floor.json")
    v0 = session.current.version
    base_cost = session.current.cost_estimate.total_expected
    assert base_cost is not None

    # Step 1: add a window -> expected cost increases by 8,000 INR (1 window rate)
    r1 = session.apply_text("add a 1000x1200 mm window in the living room")
    assert r1.status == "applied"
    assert r1.diff is not None
    win_delta = next(c for c in r1.diff.cost_changes if c.item_key == "windows")
    assert win_delta.qty_delta == 1.0
    assert win_delta.expected_delta == pytest.approx(8000.0)

    # Step 2: thicken interior walls -> masonry volume and cost increase
    r2 = session.apply_text("make interior walls 120 mm")
    assert r2.status == "applied"
    assert r2.diff is not None and r2.diff.total_expected_delta is not None and r2.diff.total_expected_delta > 0

    # Rejected edit must NOT pollute version history
    r_bad = session.apply_text("remove door f0_d_util")
    assert r_bad.status == "rejected"
    assert session.version_numbers == [v0, v0 + 1, v0 + 2]

    # Undo step 2 via natural-language command
    u1 = session.apply_text("undo")
    assert u1.status == "undone"
    assert u1.version == v0 + 1

    # Undo step 1 via method
    u2 = session.undo()
    assert u2.status == "undone"
    assert u2.version == v0
    assert session.current.cost_estimate.total_expected == pytest.approx(base_cost)

    # Undo past baseline is rejected cleanly
    u3 = session.undo()
    assert u3.status == "rejected"
    assert "nothing to undo" in u3.message.lower()


def test_edit_command_forbids_geometry_and_llm_parser_validates_schema() -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        validate_edit_command_payload(
            {"action": "resize_room", "axis": "width", "delta_mm": 610, "polygon": [[0, 0]]}
        )

    parser = OpenAICompatibleEditParser(api_key="k", model="m")

    class _FakeResp(BytesIO):
        def __enter__(self) -> "_FakeResp":
            return self

        def __exit__(self, *args: object) -> None:
            return None

    good = {
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "status": "parsed",
                            "command": {
                                "action": "resize_room",
                                "room_type": "kitchen",
                                "axis": "width",
                                "delta_mm": 610,
                            },
                            "message": "Widen kitchen by 610 mm.",
                        }
                    )
                }
            }
        ]
    }
    with patch("urllib.request.urlopen", return_value=_FakeResp(json.dumps(good).encode())):
        res = parser.parse("make the kitchen 2 feet wider")
    assert res.status == "parsed" and res.command is not None and res.command.delta_mm == 610  # type: ignore[attr-defined]


def test_parser_unit_conversion_kitchen_two_feet() -> None:
    parsed = RuleBasedEditParser().parse("make the kitchen 2 feet wider")
    assert parsed.status == "parsed"
    assert parsed.command is not None
    assert parsed.command.action == "resize_room"
    assert parsed.command.delta_mm == 610  # round(2 * 304.8)
