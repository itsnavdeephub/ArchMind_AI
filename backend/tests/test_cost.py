"""Unit tests for quantity takeoff, dated CSV rate loader, and hand-calculation match."""

from __future__ import annotations

from pathlib import Path

import pytest

from archmind.cost import TakeoffAssumptions, calculate_quantities, estimate_cost, load_rates_csv
from archmind.models import BuildingModel, VerificationStatus

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "fixtures"
TEMPLATE_CSV = REPO_ROOT / "data" / "costs" / "rates_template_unverified.csv"
SYNTHETIC_CSV = Path(__file__).resolve().parent / "fixtures" / "synthetic_rates_test.csv"


def _load(name: str) -> BuildingModel:
    return BuildingModel.model_validate_json((FIXTURES_DIR / name).read_text(encoding="utf-8"))


def test_hand_calculation_matches_compact_1bhk_fixture() -> None:
    """Exact manual derivation for fixtures/compact_1bhk_single_floor.json:

    - Enclosed floor area: 6.8 m x 8.3 m = 56.44 m2
    - Concrete:
        ground slab (0.2 m) = 11.288 m3
        roof slab   (0.2 m) = 11.288 m3
        frame/foundation allowance (+25% of 22.576) = 5.644 m3
        total = 28.220 m3
    - Steel (80 kg/m3 thumb rule): 28.220 * 80 = 2257.60 kg
    - Masonry:
        ext walls: (6.8+6.8+8.3+8.3)=30.2 m * 0.2 * 3.0 = 18.120 m3
          less ext openings (2.10+1.80+1.26+0.36+1.92+0.30=7.74 m2) * 0.2 = 1.548 m3
        int walls: (4.0+6.8+1.2+6.8+3.1)=21.9 m * 0.1 * 3.0 = 6.570 m3
          less int openings (1.89+2.10+1.575+1.89+1.68=9.135 m2) * 0.1 = 0.9135 m3
        total = 16.572 + 5.6565 = 22.2285 m3
    - Plaster:
        2 * (52.1*3.0 - 16.875) = 278.85 m2 + ceiling 56.44 m2 = 335.29 m2
    - Flooring: 56.44 m2
    - Paint: 335.29 m2
    - Doors: 6 count
    - Windows: 5 count
    """
    model = _load("compact_1bhk_single_floor.json")
    est = estimate_cost(model, SYNTHETIC_CSV)
    by_key = {item.item_key: item for item in est.items}

    assert by_key["concrete"].quantity == pytest.approx(28.22, abs=1e-4)
    assert by_key["steel"].quantity == pytest.approx(2257.6, abs=1e-2)
    assert by_key["masonry"].quantity == pytest.approx(22.2285, abs=1e-4)
    assert by_key["plaster"].quantity == pytest.approx(335.29, abs=1e-4)
    assert by_key["flooring"].quantity == pytest.approx(56.44, abs=1e-4)
    assert by_key["paint"].quantity == pytest.approx(335.29, abs=1e-4)
    assert by_key["doors"].quantity == pytest.approx(6.0)
    assert by_key["windows"].quantity == pytest.approx(5.0)

    # Exact low / expected / high totals against SYNTHETIC_CSV
    assert by_key["concrete"].cost_low == pytest.approx(141100.0)
    assert by_key["concrete"].cost_expected == pytest.approx(169320.0)
    assert by_key["concrete"].cost_high == pytest.approx(197540.0)
    assert by_key["steel"].cost_expected == pytest.approx(158032.0)
    assert by_key["masonry"].cost_expected == pytest.approx(111142.5)
    assert by_key["plaster"].cost_expected == pytest.approx(83822.5)
    assert by_key["flooring"].cost_expected == pytest.approx(56440.0)
    assert by_key["paint"].cost_expected == pytest.approx(40234.8)
    assert by_key["doors"].cost_expected == pytest.approx(60000.0)
    assert by_key["windows"].cost_expected == pytest.approx(40000.0)

    assert est.currency == "INR"
    assert est.has_unverified_rates is False
    assert est.total_low == pytest.approx(589209.0)
    assert est.total_expected == pytest.approx(718991.8)
    assert est.total_high == pytest.approx(852127.5)
    assert any("80.0 kg per m3" in a for a in est.assumptions)
    assert any("25%" in a for a in est.assumptions)


def test_two_floor_stair_concrete_and_custom_assumptions() -> None:
    model = _load("family_3bhk_two_floor.json")
    items, assumptions = calculate_quantities(
        model,
        TakeoffAssumptions(steel_kg_per_m3_concrete=90.0, include_exterior_flooring=True),
    )
    by_key = {i.item_key: i for i in items}
    # stair_main footprint: [1750,5350]..[3850,9050] = 2.1 * 3.7 = 7.77 m2
    # avg thick = (150 + 160/2)/1000 = 0.23 m -> 1.7871 m3
    assert by_key["concrete"].details["stair_vol_m3"] == pytest.approx(1.7871, abs=1e-4)
    assert by_key["steel"].quantity == pytest.approx(by_key["concrete"].quantity * 90.0, abs=0.05)
    assert any("90.0 kg per m3" in a for a in assumptions)
    # Including exterior parking & balcony increases flooring over enclosed-only
    items_enc, _ = calculate_quantities(model)
    fl_enc = next(i.quantity for i in items_enc if i.item_key == "flooring")
    assert by_key["flooring"].quantity > fl_enc


def test_template_unverified_csv_never_invents_prices() -> None:
    model = _load("compact_1bhk_single_floor.json")
    est = estimate_cost(model, TEMPLATE_CSV)
    assert est.has_unverified_rates is True
    assert len(est.unverified_items) == 8
    assert est.total_low is None
    assert est.total_expected is None
    assert est.total_high is None
    assert all(i.status == VerificationStatus.UNVERIFIED for i in est.items)
    assert all(i.quantity > 0 for i in est.items)


def test_partial_unverified_and_validation_guards(tmp_path: Path) -> None:
    model = _load("compact_1bhk_single_floor.json")

    # Missing columns
    bad_cols = tmp_path / "bad_cols.csv"
    bad_cols.write_text("item_key,rate\nconcrete,5000\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing required columns"):
        load_rates_csv(bad_cols)

    # Inverted low/expected/high
    bad_range = tmp_path / "bad_range.csv"
    bad_range.write_text(
        "item_key,label,unit,rate_low,rate_expected,rate_high,currency,source,effective_date,status,notes\n"
        "concrete,Concrete,m3,7000,6000,5000,INR,Spec,2026-12-22,VERIFIED,\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="rate_low <= rate_expected <= rate_high"):
        load_rates_csv(bad_range)

    # Unit mismatch against takeoff
    bad_unit = tmp_path / "bad_unit.csv"
    bad_unit.write_text(
        "item_key,label,unit,rate_low,rate_expected,rate_high,currency,source,effective_date,status,notes\n"
        "doors,Doors,m2,8000,10000,12000,INR,Spec,2026-12-22,VERIFIED,\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Unit mismatch for 'doors'"):
        estimate_cost(model, bad_unit)

    # Partial CSV: only concrete priced, rest flagged UNVERIFIED
    partial = tmp_path / "partial.csv"
    partial.write_text(
        "item_key,label,unit,rate_low,rate_expected,rate_high,currency,source,effective_date,status,notes\n"
        "concrete,Concrete,m3,5000,6000,7000,INR,Spec,2026-12-22,VERIFIED,\n",
        encoding="utf-8",
    )
    est = estimate_cost(model, partial)
    assert est.has_unverified_rates is True
    assert len(est.unverified_items) == 7
    assert est.total_expected == pytest.approx(28.22 * 6000)

    # Mixed currencies rejected
    mixed_cur = tmp_path / "mixed.csv"
    mixed_cur.write_text(
        "item_key,label,unit,rate_low,rate_expected,rate_high,currency,source,effective_date,status,notes\n"
        "concrete,Concrete,m3,5000,6000,7000,INR,Spec,2026-12-22,VERIFIED,\n"
        "steel,Steel,kg,1,2,3,USD,Spec,2026-12-22,VERIFIED,\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Mixed currencies"):
        estimate_cost(model, mixed_cur)
