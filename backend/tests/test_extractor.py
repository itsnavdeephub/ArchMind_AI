"""Unit tests for rule-based and LLM-compatible structured extractors."""

from __future__ import annotations

import json
from io import BytesIO
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from archmind.intake.extractor import OpenAICompatibleExtractor, RuleBasedStructuredExtractor
from archmind.intake.schemas import ExtractionPatch, IntakeField
from archmind.models.common import PlotSide, RoomType, VastuPreference


def test_rule_based_extracts_units_to_integer_mm() -> None:
    ex = RuleBasedStructuredExtractor()
    assert (ex.extract("30x40 ft", None).plot_width_mm, ex.extract("30x40 ft", None).plot_depth_mm) == (9144, 12192)
    assert (ex.extract("9.5 x 12 m", None).plot_width_mm, ex.extract("9.5 x 12 m", None).plot_depth_mm) == (9500, 12000)
    assert (ex.extract("12000mm x 15000mm", None).plot_width_mm, ex.extract("12000mm x 15000mm", None).plot_depth_mm) == (12000, 15000)


def test_rule_based_does_not_guess_missing_units_or_area_only() -> None:
    ex = RuleBasedStructuredExtractor()
    p1 = ex.extract("plot is 30 x 40", IntakeField.PLOT_SIZE)
    assert p1.plot_width_mm is None
    assert IntakeField.PLOT_SIZE in p1.ambiguous_fields

    p2 = ex.extract("1200 sq ft plot", None)
    assert p2.plot_width_mm is None
    assert IntakeField.PLOT_SIZE in p2.ambiguous_fields


def test_vastu_clause_does_not_overwrite_road_side() -> None:
    ex = RuleBasedStructuredExtractor()
    p = ex.extract("South-facing plot, moderate Vastu with kitchen in south-east", None)
    assert p.road_side == PlotSide.SOUTH
    assert p.vastu_preference == VastuPreference.MODERATE
    assert "kitchen in south-east" in p.orientation_notes


def test_multi_answer_extraction_and_negations() -> None:
    ex = RuleBasedStructuredExtractor()
    p = ex.extract(
        "10x15 m east-facing, ₹55 lakh, 2 floors, family of 4, 3BHK 2 baths with study, "
        "work from home, no parking, no accessibility needed, modern minimalist, exposed brick, no Vastu.",
        None,
    )
    assert (p.plot_width_mm, p.plot_depth_mm) == (10000, 15000)
    assert p.road_side == PlotSide.EAST
    assert p.budget_limit == 5_500_000 and p.budget_currency == "INR"
    assert p.max_floors == 2
    assert p.family_size == 4
    assert p.bedrooms == 3 and p.bathrooms == 2
    assert RoomType.STUDY in p.extra_room_types
    assert "work from home" in p.lifestyle_notes
    assert p.parking_spaces == 0
    assert p.accessible_ground_floor is False
    assert p.architectural_style == "modern minimalist"
    assert "exposed brick" in p.preferred_materials
    assert p.vastu_preference == VastuPreference.NONE


def test_extraction_patch_forbids_geometry_keys() -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        ExtractionPatch.model_validate({"room_polygons": [[0, 0]]})


def test_openai_compatible_extractor_uses_structured_schema_and_rejects_geometry() -> None:
    extractor = OpenAICompatibleExtractor(api_key="test-key", model="test-model")

    good_response = {
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {"plot_width_mm": 9000, "plot_depth_mm": 12000, "road_side": "north"}
                    )
                }
            }
        ]
    }

    class _FakeResp(BytesIO):
        def __enter__(self) -> "_FakeResp":
            return self

        def __exit__(self, *args: object) -> None:
            return None

    with patch("urllib.request.urlopen", return_value=_FakeResp(json.dumps(good_response).encode())):
        result = extractor.extract("9x12m north-facing", None)
    assert result.plot_width_mm == 9000
    assert result.road_side == PlotSide.NORTH

    bad_response = {
        "choices": [
            {
                "message": {
                    "content": json.dumps({"walls": [{"start": [0, 0], "end": [1000, 0]}]})
                }
            }
        ]
    }
    with patch("urllib.request.urlopen", return_value=_FakeResp(json.dumps(bad_response).encode())):
        with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
            extractor.extract("draw walls", None)
