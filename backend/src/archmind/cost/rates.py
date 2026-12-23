"""Strict dated CSV loader for construction unit rates."""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

from archmind.cost.schemas import RateRecord
from archmind.models.common import VerificationStatus

REQUIRED_COLUMNS = (
    "item_key",
    "label",
    "unit",
    "rate_low",
    "rate_expected",
    "rate_high",
    "currency",
    "source",
    "effective_date",
    "status",
    "notes",
)


def _parse_opt_float(raw: str, row_num: int, field: str) -> float | None:
    s = raw.strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError as exc:
        raise ValueError(f"Row {row_num}: invalid numeric value '{s}' for '{field}'.") from exc


def _parse_opt_date(raw: str, row_num: int) -> date | None:
    s = raw.strip()
    if not s:
        return None
    try:
        return date.fromisoformat(s)
    except ValueError as exc:
        raise ValueError(
            f"Row {row_num}: invalid ISO date '{s}' for 'effective_date' (expected YYYY-MM-DD)."
        ) from exc


def load_rates_csv(path: str | Path) -> dict[str, RateRecord]:
    """Load dated unit rates from CSV into a dict keyed by item_key."""
    csv_path = Path(path)
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError(f"Rate CSV '{csv_path}' is empty.")
        missing = [col for col in REQUIRED_COLUMNS if col not in reader.fieldnames]
        if missing:
            raise ValueError(f"Rate CSV '{csv_path}' missing required columns: {missing}.")

        records: dict[str, RateRecord] = {}
        for row_num, row in enumerate(reader, start=2):
            key = (row.get("item_key") or "").strip()
            if not key:
                raise ValueError(f"Row {row_num}: missing item_key.")
            if key in records:
                raise ValueError(f"Row {row_num}: duplicate item_key '{key}'.")

            low = _parse_opt_float(row.get("rate_low") or "", row_num, "rate_low")
            exp = _parse_opt_float(row.get("rate_expected") or "", row_num, "rate_expected")
            high = _parse_opt_float(row.get("rate_high") or "", row_num, "rate_high")
            eff_date = _parse_opt_date(row.get("effective_date") or "", row_num)
            cur = (row.get("currency") or "").strip().upper() or None
            status_raw = (row.get("status") or "UNVERIFIED").strip().upper()
            try:
                status = VerificationStatus(status_raw)
            except ValueError as exc:
                raise ValueError(
                    f"Row {row_num}: invalid status '{status_raw}' (expected VERIFIED or UNVERIFIED)."
                ) from exc

            # Never treat incomplete/undated rates as VERIFIED.
            if status == VerificationStatus.VERIFIED:
                if low is None or exp is None or high is None or cur is None or eff_date is None:
                    raise ValueError(
                        f"Row {row_num} ('{key}'): VERIFIED rows must include rate_low, "
                        f"rate_expected, rate_high, currency, and effective_date."
                    )
                if not (low <= exp <= high):
                    raise ValueError(
                        f"Row {row_num} ('{key}'): must satisfy rate_low <= rate_expected <= rate_high "
                        f"(got {low}, {exp}, {high})."
                    )

            records[key] = RateRecord(
                item_key=key,  # type: ignore[arg-type]
                label=(row.get("label") or "").strip(),
                unit=(row.get("unit") or "").strip(),
                rate_low=low,
                rate_expected=exp,
                rate_high=high,
                currency=cur,
                source=(row.get("source") or "").strip(),
                effective_date=eff_date,
                status=status,
                notes=(row.get("notes") or "").strip() or None,
            )

    return records
