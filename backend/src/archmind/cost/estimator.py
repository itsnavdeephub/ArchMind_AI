"""Cost estimator combining BuildingModel quantities with dated CSV unit rates."""

from __future__ import annotations

from pathlib import Path

from archmind.cost.rates import load_rates_csv
from archmind.cost.schemas import CostEstimate, CostLineItem, TakeoffAssumptions
from archmind.cost.takeoff import calculate_quantities
from archmind.models.building import BuildingModel
from archmind.models.common import VerificationStatus


def estimate_cost(
    model: BuildingModel,
    rates_csv_path: str | Path,
    assumptions: TakeoffAssumptions | None = None,
) -> CostEstimate:
    """Compute low, expected, and high concept cost totals from model + dated rates CSV."""
    csv_path = Path(rates_csv_path)
    rates = load_rates_csv(csv_path)
    quantities, stated_assumptions = calculate_quantities(model, assumptions=assumptions)

    line_items: list[CostLineItem] = []
    unverified_items = []
    currencies: set[str] = set()
    dates = set()
    total_low = 0.0
    total_exp = 0.0
    total_high = 0.0
    any_priced = False

    for qty in quantities:
        rate = rates.get(qty.item_key)
        if rate is None:
            unverified_items.append(qty.item_key)
            line_items.append(
                CostLineItem(
                    item_key=qty.item_key,
                    label=qty.label,
                    quantity=qty.quantity,
                    unit=qty.unit,
                    formula_summary=qty.formula_summary,
                    status=VerificationStatus.UNVERIFIED,
                    notes=f"Missing rate row for '{qty.item_key}' in {csv_path.name}.",
                )
            )
            continue

        if rate.unit.strip().lower() != qty.unit.strip().lower():
            raise ValueError(
                f"Unit mismatch for '{qty.item_key}': takeoff uses '{qty.unit}', "
                f"but CSV '{csv_path.name}' specifies '{rate.unit}'."
            )

        if rate.effective_date is not None:
            dates.add(rate.effective_date)

        can_price = (
            rate.status == VerificationStatus.VERIFIED
            and rate.rate_low is not None
            and rate.rate_expected is not None
            and rate.rate_high is not None
            and rate.currency is not None
        )
        if can_price:
            assert rate.rate_low is not None
            assert rate.rate_expected is not None
            assert rate.rate_high is not None
            assert rate.currency is not None
            currencies.add(rate.currency)
            c_low = round(qty.quantity * rate.rate_low, 2)
            c_exp = round(qty.quantity * rate.rate_expected, 2)
            c_high = round(qty.quantity * rate.rate_high, 2)
            total_low += c_low
            total_exp += c_exp
            total_high += c_high
            any_priced = True
        else:
            c_low = c_exp = c_high = None
            unverified_items.append(qty.item_key)

        line_items.append(
            CostLineItem(
                item_key=qty.item_key,
                label=qty.label,
                quantity=qty.quantity,
                unit=qty.unit,
                formula_summary=qty.formula_summary,
                rate_low=rate.rate_low,
                rate_expected=rate.rate_expected,
                rate_high=rate.rate_high,
                currency=rate.currency,
                source=rate.source,
                effective_date=rate.effective_date,
                status=VerificationStatus.VERIFIED if can_price else VerificationStatus.UNVERIFIED,
                cost_low=c_low,
                cost_expected=c_exp,
                cost_high=c_high,
                notes=rate.notes,
            )
        )

    if len(currencies) > 1:
        raise ValueError(
            f"Mixed currencies found in rate CSV '{csv_path.name}': {sorted(currencies)}."
        )

    if unverified_items:
        stated_assumptions.append(
            f"UNVERIFIED rate(s) for {unverified_items}; totals omit unverified items and are incomplete."
        )

    return CostEstimate(
        project_id=model.project.id,
        rate_file=csv_path.name,
        currency=next(iter(currencies), None),
        rate_dates=sorted(dates),
        items=line_items,
        total_low=round(total_low, 2) if any_priced else None,
        total_expected=round(total_exp, 2) if any_priced else None,
        total_high=round(total_high, 2) if any_priced else None,
        has_unverified_rates=bool(unverified_items),
        unverified_items=unverified_items,
        assumptions=stated_assumptions,
    )
