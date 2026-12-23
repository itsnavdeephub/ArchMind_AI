"""Schemas for quantity takeoff, dated CSV rates, and low/expected/high cost estimates."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import Field

from archmind.models.common import NonEmptyStr, StrictBaseModel, VerificationStatus

ItemKey = Literal[
    "concrete",
    "steel",
    "masonry",
    "plaster",
    "flooring",
    "paint",
    "doors",
    "windows",
]

REQUIRED_ITEM_KEYS: tuple[ItemKey, ...] = (
    "concrete",
    "steel",
    "masonry",
    "plaster",
    "flooring",
    "paint",
    "doors",
    "windows",
)


class TakeoffAssumptions(StrictBaseModel):
    """Explicit engineering thumb rules and scope assumptions used in quantity takeoff."""

    include_top_roof_slab: bool = True
    structural_frame_concrete_factor: float = Field(
        default=0.25,
        ge=0.0,
        le=1.0,
        description="Extra concrete fraction of slab volume for footings/columns/beams (concept thumb rule).",
    )
    steel_kg_per_m3_concrete: float = Field(
        default=80.0,
        gt=0.0,
        description="Reinforcement steel thumb rule in kg per m^3 of concrete.",
    )
    stair_waist_slab_thickness_mm: int = Field(default=150, strict=True, gt=0)
    include_exterior_flooring: bool = False
    include_ceiling_plaster: bool = True
    include_ceiling_paint: bool = True


class QuantityItem(StrictBaseModel):
    """Derived quantity for one construction trade from the canonical BuildingModel."""

    item_key: ItemKey
    label: NonEmptyStr
    quantity: float = Field(ge=0.0)
    unit: NonEmptyStr
    formula_summary: NonEmptyStr
    details: dict[str, float | int | str] = Field(default_factory=dict)


class RateRecord(StrictBaseModel):
    """One dated unit-rate row loaded from CSV with explicit provenance."""

    item_key: ItemKey
    label: NonEmptyStr
    unit: NonEmptyStr
    rate_low: float | None = Field(default=None, ge=0.0)
    rate_expected: float | None = Field(default=None, ge=0.0)
    rate_high: float | None = Field(default=None, ge=0.0)
    currency: str | None = Field(default=None, min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    source: NonEmptyStr
    effective_date: date | None = None
    status: VerificationStatus
    notes: str | None = None


class CostLineItem(StrictBaseModel):
    """Combined quantity + dated unit rate producing low/expected/high cost range."""

    item_key: ItemKey
    label: NonEmptyStr
    quantity: float
    unit: NonEmptyStr
    formula_summary: NonEmptyStr
    rate_low: float | None = None
    rate_expected: float | None = None
    rate_high: float | None = None
    currency: str | None = None
    source: str | None = None
    effective_date: date | None = None
    status: VerificationStatus
    cost_low: float | None = None
    cost_expected: float | None = None
    cost_high: float | None = None
    notes: str | None = None


class CostEstimate(StrictBaseModel):
    """Full concept-stage cost estimate with low/expected/high totals and stated assumptions."""

    project_id: str
    rate_file: str
    currency: str | None = None
    rate_dates: list[date] = Field(default_factory=list)
    items: list[CostLineItem]
    total_low: float | None = None
    total_expected: float | None = None
    total_high: float | None = None
    has_unverified_rates: bool
    unverified_items: list[ItemKey] = Field(default_factory=list)
    assumptions: list[str]
