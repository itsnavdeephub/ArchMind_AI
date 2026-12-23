"""Strict YAML loader and validator for bylaw rule files."""

from __future__ import annotations

from pathlib import Path

import yaml

from archmind.rules.schemas import BylawRule, BylawRuleSet, RuleCheckType

LENGTH_UNITS: dict[str, float] = {
    "mm": 1.0,
    "cm": 10.0,
    "m": 1000.0,
    "ft": 304.8,
}

AREA_UNITS: dict[str, float] = {
    "mm2": 1.0,
    "m2": 1_000_000.0,
    "sqm": 1_000_000.0,
    "sqft": 92_903.04,
}

ALLOWED_UNITS_BY_CHECK: dict[RuleCheckType, set[str]] = {
    RuleCheckType.SETBACK_FRONT_MIN: set(LENGTH_UNITS),
    RuleCheckType.SETBACK_REAR_MIN: set(LENGTH_UNITS),
    RuleCheckType.SETBACK_SIDE_MIN: set(LENGTH_UNITS),
    RuleCheckType.SETBACK_NORTH_MIN: set(LENGTH_UNITS),
    RuleCheckType.SETBACK_SOUTH_MIN: set(LENGTH_UNITS),
    RuleCheckType.SETBACK_EAST_MIN: set(LENGTH_UNITS),
    RuleCheckType.SETBACK_WEST_MIN: set(LENGTH_UNITS),
    RuleCheckType.BUILDING_HEIGHT_MAX: set(LENGTH_UNITS),
    RuleCheckType.MIN_ROOM_WIDTH: set(LENGTH_UNITS),
    RuleCheckType.STAIR_WIDTH_MIN: set(LENGTH_UNITS),
    RuleCheckType.STAIR_RISER_HEIGHT_MAX: set(LENGTH_UNITS),
    RuleCheckType.STAIR_TREAD_DEPTH_MIN: set(LENGTH_UNITS),
    RuleCheckType.MIN_ROOM_AREA: set(AREA_UNITS),
    RuleCheckType.GROUND_COVERAGE_MAX: {"percent"},
    RuleCheckType.VENTILATION_OPENING_RATIO_MIN: {"percent"},
    RuleCheckType.FAR_MAX: {"ratio"},
    RuleCheckType.PARKING_SPACES_MIN: {"spaces"},
}

ROOM_SCOPED_CHECKS = {
    RuleCheckType.MIN_ROOM_AREA,
    RuleCheckType.MIN_ROOM_WIDTH,
    RuleCheckType.VENTILATION_OPENING_RATIO_MIN,
}


def validate_ruleset(ruleset: BylawRuleSet) -> None:
    """Validate unique rule IDs, units, and check-specific configuration."""
    seen_ids: set[str] = set()
    for rule in ruleset.rules:
        if rule.id in seen_ids:
            raise ValueError(f"Duplicate bylaw rule id '{rule.id}' in '{ruleset.jurisdiction}'.")
        seen_ids.add(rule.id)

        _validate_rule(rule)


def _validate_rule(rule: BylawRule) -> None:
    allowed_units = ALLOWED_UNITS_BY_CHECK[rule.check]
    unit_norm = rule.unit.strip().lower()
    if unit_norm not in allowed_units:
        raise ValueError(
            f"Rule '{rule.id}' uses unsupported unit '{rule.unit}' for check "
            f"'{rule.check.value}' (allowed: {sorted(allowed_units)})."
        )
    if rule.value is not None and rule.value < 0:
        raise ValueError(f"Rule '{rule.id}' threshold value must be non-negative, got {rule.value}.")
    if rule.check in ROOM_SCOPED_CHECKS and not rule.room_types:
        raise ValueError(
            f"Rule '{rule.id}' (check '{rule.check.value}') must specify at least one room_type."
        )


def load_bylaws_yaml(path: str | Path) -> BylawRuleSet:
    """Load and validate a BylawRuleSet from a YAML file on disk."""
    yaml_path = Path(path)
    raw_text = yaml_path.read_text(encoding="utf-8")
    data = yaml.safe_load(raw_text)
    if not isinstance(data, dict):
        raise ValueError(f"Bylaw YAML '{yaml_path}' must contain a top-level mapping.")
    ruleset = BylawRuleSet.model_validate(data)
    validate_ruleset(ruleset)
    return ruleset
