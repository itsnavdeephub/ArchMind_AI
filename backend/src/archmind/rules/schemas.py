"""Schemas for YAML-backed bylaw rules and rule-evaluation reports."""

from __future__ import annotations

from datetime import date
from enum import Enum
from typing import Literal

from pydantic import Field

from archmind.models.common import Identifier, NonEmptyStr, RoomType, StrictBaseModel


class RuleCategory(str, Enum):
    """Supported v1 bylaw rule categories."""

    SETBACKS = "setbacks"
    GROUND_COVERAGE = "ground_coverage"
    FAR = "far"
    HEIGHT = "height"
    MIN_ROOM_SIZE = "min_room_size"
    VENTILATION = "ventilation"
    STAIR = "stair"
    PARKING = "parking"


class RuleCheckType(str, Enum):
    """Typed check identifiers executed by the rules engine."""

    SETBACK_FRONT_MIN = "setback_front_min"
    SETBACK_REAR_MIN = "setback_rear_min"
    SETBACK_SIDE_MIN = "setback_side_min"
    SETBACK_NORTH_MIN = "setback_north_min"
    SETBACK_SOUTH_MIN = "setback_south_min"
    SETBACK_EAST_MIN = "setback_east_min"
    SETBACK_WEST_MIN = "setback_west_min"
    GROUND_COVERAGE_MAX = "ground_coverage_max"
    FAR_MAX = "far_max"
    BUILDING_HEIGHT_MAX = "building_height_max"
    MIN_ROOM_AREA = "min_room_area"
    MIN_ROOM_WIDTH = "min_room_width"
    VENTILATION_OPENING_RATIO_MIN = "ventilation_opening_ratio_min"
    STAIR_WIDTH_MIN = "stair_width_min"
    STAIR_RISER_HEIGHT_MAX = "stair_riser_height_max"
    STAIR_TREAD_DEPTH_MIN = "stair_tread_depth_min"
    PARKING_SPACES_MIN = "parking_spaces_min"


class RuleStatus(str, Enum):
    """Required per-rule output status."""

    PASS = "pass"
    FAIL = "fail"
    UNVERIFIED = "unverified"


class BylawRule(StrictBaseModel):
    """Single bylaw rule loaded from YAML with full provenance metadata."""

    id: Identifier
    category: RuleCategory
    check: RuleCheckType
    description: NonEmptyStr
    value: float | int | None = Field(
        default=None,
        description="Numeric threshold in the rule's stated unit; null marks the rule UNVERIFIED.",
    )
    unit: NonEmptyStr
    source_document: NonEmptyStr
    clause: NonEmptyStr
    date_checked: date | None = Field(
        default=None,
        description="ISO YYYY-MM-DD date when this rule was checked against the source document.",
    )
    verified: bool = Field(
        default=False,
        description="Must be true (alongside value, source_document, clause, date_checked) to pass/fail.",
    )
    room_types: list[RoomType] = Field(
        default_factory=list,
        description="Room types targeted by min_room_area, min_room_width, or ventilation checks.",
    )
    include_exterior_spaces: bool = Field(
        default=False,
        description="Whether open/semi-open rooms (is_exterior=true) count toward coverage or FAR.",
    )
    notes: str | None = Field(default=None, max_length=500)


class BylawRuleSet(StrictBaseModel):
    """Collection of bylaw rules loaded from a single jurisdiction YAML file."""

    schema_version: Literal["1.0.0"] = "1.0.0"
    jurisdiction: NonEmptyStr
    source_document: NonEmptyStr
    date_checked: date | None = None
    notes: str | None = Field(default=None, max_length=1000)
    rules: list[BylawRule] = Field(min_length=1)


class RuleResult(StrictBaseModel):
    """Evaluation output for a single bylaw rule."""

    rule_id: str
    category: RuleCategory
    check: RuleCheckType
    status: RuleStatus
    value: float | int | None
    unit: str
    measured_value: float | int | None = None
    source_document: str
    clause: str
    date_checked: date | None
    message: str
    element_ids: list[str] = Field(default_factory=list)


class RuleSummary(StrictBaseModel):
    """Aggregate pass/fail/unverified counts for a rule evaluation report."""

    total: int
    passed: int
    failed: int
    unverified: int


class RuleEvaluationReport(StrictBaseModel):
    """Complete bylaw compliance report derived from a BuildingModel and BylawRuleSet."""

    jurisdiction: str
    model_project_id: str
    summary: RuleSummary
    results: list[RuleResult]
