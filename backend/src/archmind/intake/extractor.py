"""Structured intake extractors converting user messages into ExtractionPatch.

Extractors NEVER generate building geometry (no room polygons, walls, or coordinates).
They emit only validated ExtractionPatch payloads targeting requirements and plot basics.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from typing import Protocol

from archmind.intake.schemas import ExtractionPatch, IntakeConflict, IntakeField
from archmind.models.common import PlotSide, RoomType, VastuPreference

WORD_TO_NUM: dict[str, int] = {
    "zero": 0,
    "no": 0,
    "none": 0,
    "one": 1,
    "a": 1,
    "an": 1,
    "single": 1,
    "two": 2,
    "couple": 2,
    "double": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
}

UNIT_TO_MM: dict[str, float] = {
    "mm": 1.0,
    "millimeter": 1.0,
    "millimeters": 1.0,
    "millimetre": 1.0,
    "millimetres": 1.0,
    "cm": 10.0,
    "centimeter": 10.0,
    "centimeters": 10.0,
    "m": 1000.0,
    "meter": 1000.0,
    "meters": 1000.0,
    "metre": 1000.0,
    "metres": 1000.0,
    "ft": 304.8,
    "foot": 304.8,
    "feet": 304.8,
    "'": 304.8,
    "yd": 914.4,
    "yard": 914.4,
    "yards": 914.4,
}

CORRECTION_RE = re.compile(
    r"\b(actually|instead|change|changed|update|updated|replace|make it|rather|correction|sorry)\b",
    re.IGNORECASE,
)


def _parse_int_token(token: str) -> int | None:
    low = token.strip().lower()
    if low.isdigit():
        return int(low)
    return WORD_TO_NUM.get(low)


def _has_correction_near(text: str, start: int, window: int = 35) -> bool:
    prefix = text[max(0, start - window) : start]
    return bool(CORRECTION_RE.search(prefix))


def _dedupe_preserve(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        key = item.strip().lower()
        if key and key not in seen:
            seen.add(key)
            out.append(item.strip())
    return out


class IntakeExtractor(Protocol):
    """Protocol implemented by deterministic and LLM-backed structured extractors."""

    mode: str

    def extract(self, message: str, expected_field: IntakeField | None) -> ExtractionPatch:
        """Return a strictly validated ExtractionPatch for one user message."""
        ...


class RuleBasedStructuredExtractor:
    """Deterministic offline extractor handling multi-answer, vague, and contradictory messages."""

    mode = "rule_based"

    def extract(self, message: str, expected_field: IntakeField | None) -> ExtractionPatch:
        text = message.strip()
        low = text.lower()
        patch = ExtractionPatch()

        self._extract_plot_size(text, low, patch, expected_field)
        self._extract_road_side(text, low, patch, expected_field)
        self._extract_budget(text, low, patch, expected_field)
        self._extract_floors(text, low, patch, expected_field)
        self._extract_family(text, low, patch, expected_field)
        self._extract_rooms(text, low, patch, expected_field)
        self._extract_lifestyle(text, low, patch, expected_field)
        self._extract_parking(text, low, patch, expected_field)
        self._extract_accessibility(text, low, patch, expected_field)
        self._extract_style(text, low, patch, expected_field)
        self._extract_materials(text, low, patch, expected_field)
        self._extract_vastu(text, low, patch, expected_field)

        # Cross-field contradiction: single-floor requested while also mentioning upstairs rooms.
        if (
            patch.max_floors == 1
            and re.search(r"\b(upstairs|first floor|upper floor|second floor)\b", low)
            and not re.search(r"\bno\s+(upstairs|first floor|upper floor)\b", low)
        ):
            patch.detected_conflicts.append(
                IntakeConflict(
                    field=IntakeField.FLOORS,
                    description="Message mentions a single floor alongside upstairs/first-floor spaces.",
                    previous_value="1 floor",
                    new_value="upstairs / 2 floors",
                )
            )

        # Cross-field contradiction: elderly wheelchair/ramp need vs explicit "no accessibility needed".
        has_mob_need = bool(
            re.search(
                r"\b(wheelchair|ramp|elevator|lift|grab bar|mobility issue|can't climb|cannot climb|elderly parent|grandmother|grandfather|grandparent)\b",
                low,
            )
        )
        explicit_no_acc = bool(
            re.search(
                r"\b(no accessibility|no special access|don't need accessibility|do not need accessibility|not accessible)\b",
                low,
            )
        )
        if has_mob_need and explicit_no_acc:
            patch.detected_conflicts.append(
                IntakeConflict(
                    field=IntakeField.ACCESSIBILITY,
                    description="Message states no accessibility is needed while also mentioning mobility/senior needs.",
                    previous_value="no accessibility",
                    new_value="mobility/senior needs mentioned",
                )
            )

        return patch

    def _extract_plot_size(
        self,
        text: str,
        low: str,
        patch: ExtractionPatch,
        expected_field: IntakeField | None,
    ) -> None:
        unit_pattern = r"(mm|millimet(?:er|re)s?|cm|centimeters?|m|met(?:er|re)s?|ft|feet|foot|'|yd|yards?)"
        dim_re = re.compile(
            rf"(?<![\d.])(\d+(?:\.\d+)?)\s*{unit_pattern}?\s*(?:x|×|by|\*)\s*(\d+(?:\.\d+)?)\s*{unit_pattern}?(?![A-Za-z0-9])",
            re.IGNORECASE,
        )
        matches: list[tuple[int, int, int, str | None]] = []
        raw_no_unit: list[tuple[str, str, int]] = []
        for m in dim_re.finditer(text):
            # Ignore numeric multiplications that are obviously not plot dimensions (e.g. room ratios if labeled room)
            ctx = low[max(0, m.start() - 25) : m.start()]
            if any(tok in ctx for tok in ("budget", "family", "car ", "parking")):
                continue
            w_val = float(m.group(1))
            u1 = m.group(2)
            d_val = float(m.group(3))
            u2 = m.group(4)
            unit = (u2 or u1 or "").lower()
            if not unit:
                if expected_field == IntakeField.PLOT_SIZE or any(
                    k in ctx for k in ("plot", "site", "land", "size")
                ):
                    raw_no_unit.append((m.group(1), m.group(3), m.start()))
                continue
            # Filter out tiny ratios like "2x2" unless explicitly mm/m/ft plot
            if unit in UNIT_TO_MM:
                factor = UNIT_TO_MM[unit]
                w_mm = int(round(w_val * factor))
                d_mm = int(round(d_val * factor))
                if w_mm >= 1000 and d_mm >= 1000:
                    matches.append((w_mm, d_mm, m.start(), unit))

        if len(matches) >= 2:
            last_w, last_d, last_pos, _ = matches[-1]
            first_w, first_d, _, _ = matches[0]
            if (first_w, first_d) != (last_w, last_d):
                if _has_correction_near(text, last_pos):
                    patch.plot_width_mm = last_w
                    patch.plot_depth_mm = last_d
                    patch.explicit_corrections.append(IntakeField.PLOT_SIZE)
                else:
                    patch.detected_conflicts.append(
                        IntakeConflict(
                            field=IntakeField.PLOT_SIZE,
                            description="Multiple different plot sizes were stated in the same message.",
                            previous_value=f"{first_w}x{first_d} mm",
                            new_value=f"{last_w}x{last_d} mm",
                        )
                    )
            else:
                patch.plot_width_mm = first_w
                patch.plot_depth_mm = first_d
            return

        if len(matches) == 1:
            w_mm, d_mm, pos, _ = matches[0]
            patch.plot_width_mm = w_mm
            patch.plot_depth_mm = d_mm
            if _has_correction_near(text, pos):
                patch.explicit_corrections.append(IntakeField.PLOT_SIZE)
            return

        if raw_no_unit:
            w_s, d_s, _ = raw_no_unit[-1]
            patch.plot_size_note = f"{w_s} x {d_s} (unit unspecified)"
            patch.ambiguous_fields[IntakeField.PLOT_SIZE] = (
                f"Got plot dimensions '{w_s} x {d_s}' without units; please specify feet, metres, or millimetres."
            )
            return

        # Area-only mention without rectangular width x depth (e.g., "1200 sq ft").
        area_re = re.compile(
            r"(\d+(?:,\d{3})*(?:\.\d+)?)\s*(sq\.?\s*ft|sqft|square\s+feet|sq\.?\s*m|sqm|square\s+met(?:er|re)s?|sq\.?\s*yd|sqyd)",
            re.IGNORECASE,
        )
        area_match = area_re.search(text)
        if area_match:
            val_str = area_match.group(0).strip()
            patch.plot_size_note = f"{val_str} (need rectangular width x depth)"
            patch.ambiguous_fields[IntakeField.PLOT_SIZE] = (
                f"You mentioned an area of {val_str}, which does not define a rectangular plot; please share width x depth."
            )
            return

        if expected_field == IntakeField.PLOT_SIZE and re.search(
            r"\b(not sure|unsure|medium|standard|small|big|large|don't know|dont know|approx|around)\b",
            low,
        ):
            patch.ambiguous_fields[IntakeField.PLOT_SIZE] = (
                "Plot dimensions are unclear; please provide approximate rectangular width x depth with units (e.g., 30x40 ft or 9x12 m)."
            )

    def _extract_road_side(
        self,
        text: str,
        low: str,
        patch: ExtractionPatch,
        expected_field: IntakeField | None,
    ) -> None:
        # Remove Vastu room placement clauses so "kitchen in south-east" doesn't pollute road_side.
        cleaned = re.sub(
            r"\b(kitchen|master bedroom|bedroom|puja|pooja|prayer|toilet|bathroom|stair|staircase)\s+(?:in|on|at|towards?|facing)\s+(?:the\s+)?(north|south|east|west)(?:[\s-]?(?:east|west))?\b",
            "",
            low,
        )

        # Bare single/corner answer when asked specifically about road side.
        side_words = re.findall(r"\b(north|south|east|west)\b", cleaned)
        is_corner = bool(re.search(r"\b(corner|two roads|both roads|dual road)\b", cleaned))

        # Pattern 1: "road on the north and west", "north and east road", "road side: east"
        explicit_hits: list[tuple[PlotSide, int]] = []
        patterns = [
            r"\b(north|south|east|west)[\s-]+(?:facing|side\s+road|road)\b",
            r"\broad(?:\s+side)?\s*(?:is|on|:|faces?|facing)?\s*(?:the\s+)?(north|south|east|west)(?:\s*(?:and|&|/)\s*(?:the\s+)?(north|south|east|west))?\b",
            r"\bfaces?\s+(?:the\s+)?(north|south|east|west)\b",
            r"\bfront(?:age)?\s*(?:is|on|:|faces?|facing)?\s*(?:the\s+)?(north|south|east|west)\b",
        ]
        for pat in patterns:
            for m in re.finditer(pat, cleaned):
                for grp in m.groups():
                    if grp:
                        explicit_hits.append((PlotSide(grp), m.start()))

        if not explicit_hits and expected_field == IntakeField.ROAD_SIDE and side_words:
            # Handle bare "east" or "north and west"
            if len(side_words) == 1:
                explicit_hits.append((PlotSide(side_words[0]), 0))
            elif len(side_words) >= 2:
                unique_sides = list(dict.fromkeys(PlotSide(s) for s in side_words))
                if len(unique_sides) == 2 and (is_corner or " and " in cleaned or "&" in cleaned or "/" in cleaned):
                    patch.road_side = unique_sides[0]
                    patch.secondary_road_sides = [unique_sides[1]]
                    if _has_correction_near(text, 0) or CORRECTION_RE.search(low):
                        patch.explicit_corrections.append(IntakeField.ROAD_SIDE)
                    return

        if not explicit_hits:
            if expected_field == IntakeField.ROAD_SIDE and re.search(
                r"\b(not sure|unsure|don't know|dont know|maybe)\b", low
            ):
                patch.ambiguous_fields[IntakeField.ROAD_SIDE] = (
                    "Road-facing side is unclear; please specify north, south, east, or west."
                )
            return

        # Deduplicate while preserving order of mention.
        ordered: list[tuple[PlotSide, int]] = []
        for side, pos in sorted(explicit_hits, key=lambda x: x[1]):
            if not ordered or ordered[-1][0] != side:
                ordered.append((side, pos))

        unique_sides = list(dict.fromkeys(s for s, _ in ordered))
        if len(unique_sides) == 1:
            patch.road_side = unique_sides[0]
            if _has_correction_near(text, ordered[-1][1]):
                patch.explicit_corrections.append(IntakeField.ROAD_SIDE)
            return

        # Multiple distinct road sides mentioned.
        last_side, last_pos = ordered[-1]
        if is_corner or re.search(r"\b(north|south|east|west)\s*(?:and|&|/)\s*(?:the\s+)?(north|south|east|west)\b", cleaned):
            patch.road_side = unique_sides[0]
            patch.secondary_road_sides = unique_sides[1:]
            if CORRECTION_RE.search(low):
                patch.explicit_corrections.append(IntakeField.ROAD_SIDE)
        elif _has_correction_near(text, last_pos):
            patch.road_side = last_side
            patch.explicit_corrections.append(IntakeField.ROAD_SIDE)
        else:
            patch.detected_conflicts.append(
                IntakeConflict(
                    field=IntakeField.ROAD_SIDE,
                    description="Multiple conflicting road sides were stated without indicating a corner plot.",
                    previous_value=unique_sides[0].value,
                    new_value=unique_sides[1].value,
                )
            )

    def _extract_budget(
        self,
        text: str,
        low: str,
        patch: ExtractionPatch,
        expected_field: IntakeField | None,
    ) -> None:
        # Check range budgets first, e.g., "40 to 50 lakhs" or "40-50L" or "$200k-$250k"
        range_re = re.compile(
            r"(?:(₹|rs\.?|inr|\$|usd|€|eur|£|gbp)\s*)?(\d+(?:\.\d+)?)\s*(?:(k|m|million|lakh|lakhs|lac|lacs|cr|crore|crores|l)\s*)?(?:to|-|–|—)\s*(?:(₹|rs\.?|inr|\$|usd|€|eur|£|gbp)\s*)?(\d+(?:\.\d+)?)\s*(k|m|million|lakh|lakhs|lac|lacs|cr|crore|crores|l)(?![A-Za-z])",
            re.IGNORECASE,
        )
        m_range = range_re.search(text)
        if m_range:
            sym = (m_range.group(1) or m_range.group(4) or "").lower()
            unit_lo = (m_range.group(3) or m_range.group(6)).lower()
            unit_hi = m_range.group(6).lower()
            mult_lo = _budget_multiplier(unit_lo)
            mult_hi = _budget_multiplier(unit_hi)
            currency = _budget_currency(sym, unit_hi)
            if currency and mult_lo and mult_hi:
                lo_val = int(round(float(m_range.group(2)) * mult_lo))
                hi_val = int(round(float(m_range.group(5)) * mult_hi))
                patch.budget_limit = max(lo_val, hi_val)
                patch.budget_currency = currency
                patch.budget_note = f"Range {min(lo_val, hi_val):,}–{max(lo_val, hi_val):,} {currency} (using upper ceiling)"
                if _has_correction_near(text, m_range.start()):
                    patch.explicit_corrections.append(IntakeField.BUDGET)
                return

        money_re = re.compile(
            r"(?:(₹|rs\.?|inr|\$|usd|€|eur|£|gbp)\s*)?(\d+(?:,\d{2,3})*(?:\.\d+)?)\s*(k|m|million|lakh|lakhs|lac|lacs|cr|crore|crores|l)?(?![A-Za-z])",
            re.IGNORECASE,
        )
        found: list[tuple[int, str, int, str]] = []
        for m in money_re.finditer(text):
            sym = (m.group(1) or "").lower()
            num_str = m.group(2).replace(",", "")
            unit = (m.group(3) or "").lower()
            # Avoid picking up plot dimensions, years, floor counts, etc.
            if not sym and not unit:
                if expected_field == IntakeField.BUDGET and float(num_str) >= 10000:
                    patch.budget_note = f"{num_str} (currency unspecified)"
                    patch.ambiguous_fields[IntakeField.BUDGET] = (
                        f"Got budget amount '{m.group(2)}' without currency; please specify currency (e.g., INR, USD, EUR)."
                    )
                    return
                continue
            if unit == "m" and not sym:
                # "12m" is usually metres, not million dollars!
                continue
            if unit == "l" and not sym:
                # Require uppercase 'L' or budget context for bare 'L'
                if m.group(3) != "L" and "budget" not in low[max(0, m.start() - 25) : m.end()]:
                    continue
            mult = _budget_multiplier(unit) if unit else 1
            currency = _budget_currency(sym, unit)
            if not currency or not mult:
                continue
            val = int(round(float(num_str) * mult))
            if val <= 0:
                continue
            approx_tag = "approximate" if re.search(r"\b(about|around|roughly|approx|approximately|~)\s*$", low[: m.start()].rstrip()) else "user-stated ceiling"
            found.append((val, currency, m.start(), approx_tag))

        if len(found) >= 2 and (found[0][0], found[0][1]) != (found[-1][0], found[-1][1]):
            last_val, last_cur, last_pos, last_note = found[-1]
            if _has_correction_near(text, last_pos):
                patch.budget_limit = last_val
                patch.budget_currency = last_cur
                patch.budget_note = last_note
                patch.explicit_corrections.append(IntakeField.BUDGET)
            else:
                patch.detected_conflicts.append(
                    IntakeConflict(
                        field=IntakeField.BUDGET,
                        description="Multiple conflicting budgets were stated in the same message.",
                        previous_value=f"{found[0][0]:,} {found[0][1]}",
                        new_value=f"{last_val:,} {last_cur}",
                    )
                )
            return

        if found:
            val, cur, pos, note = found[-1]
            patch.budget_limit = val
            patch.budget_currency = cur
            patch.budget_note = note
            if _has_correction_near(text, pos):
                patch.explicit_corrections.append(IntakeField.BUDGET)
            return

        # Undecided or vague non-numeric budget responses.
        if re.search(
            r"\b(no fixed budget|undecided|haven't decided|havent decided|skip budget|flex(?:ible)? budget|not decided)\b",
            low,
        ) or (
            expected_field == IntakeField.BUDGET
            and re.search(r"\b(don't know|dont know|not sure|unsure|skip|undecided|flexible|tbd)\b", low)
        ):
            patch.budget_undecided = True
            patch.budget_note = "Undecided / not yet fixed (UNVERIFIED — requires cost check)"
            return

        if re.search(r"\b(tight budget|modest budget|affordable|low budget|medium budget|reasonable budget|moderate budget)\b", low):
            patch.budget_note = text[:120]
            patch.ambiguous_fields[IntakeField.BUDGET] = (
                "Budget is described qualitatively; please share an approximate ceiling with currency (or say 'undecided')."
            )

    def _extract_floors(
        self,
        text: str,
        low: str,
        patch: ExtractionPatch,
        expected_field: IntakeField | None,
    ) -> None:
        # Check out-of-scope floors first (v1 supports 1 or 2 floors only).
        oos_match = re.search(
            r"\b(?:g\s*\+\s*([2-9])|ground\s+(?:\+|plus)\s+([2-9]|two|three|four|five)|([3-9]|three|four|five)[\s-]*(?:floors?|storeys?|stories|levels?)|triplex)\b",
            low,
        )
        if oos_match:
            if "triplex" in oos_match.group(0):
                requested = 3
            elif oos_match.group(1):
                requested = int(oos_match.group(1)) + 1
            elif oos_match.group(2):
                n = _parse_int_token(oos_match.group(2)) or 2
                requested = n + 1
            else:
                requested = _parse_int_token(oos_match.group(3)) or 3
            patch.requested_floors_out_of_scope = requested
            patch.detected_conflicts.append(
                IntakeConflict(
                    field=IntakeField.FLOORS,
                    description=f"Requested {requested} floors, but v1 scope supports up to 2 floors only.",
                    previous_value=None,
                    new_value=f"{requested} floors",
                )
            )
            return

        # Ambiguous range "1 or 2 floors"
        if re.search(r"\b(?:1|one)\s*(?:or|to|-|/)\s*(?:2|two)\s*(?:floors?|storeys?|stories)\b", low) or (
            expected_field == IntakeField.FLOORS and re.search(r"\b(not sure|unsure|maybe|either)\b", low)
        ):
            patch.ambiguous_fields[IntakeField.FLOORS] = (
                "Unsure between 1 and 2 floors; please confirm whether to plan 1 floor or 2 floors."
            )
            return

        hits: list[tuple[int, int]] = []
        for m in re.finditer(
            r"\b(?:single[\s-]*(?:floor|storey|story)|ground\s+floor\s+only|g\s*\+\s*0|(?:1|one)[\s-]*(?:floor|storey|story|level)|bungalow)\b",
            low,
        ):
            hits.append((1, m.start()))
        for m in re.finditer(
            r"\b(?:double[\s-]*(?:floor|storey|story)|two[\s-]*(?:floors?|storeys?|stories|levels?)|2[\s-]*(?:floors?|storeys?|stories|levels?)|g\s*\+\s*1|ground\s+(?:\+|plus)\s+(?:1|one)|duplex)\b",
            low,
        ):
            hits.append((2, m.start()))

        if not hits and expected_field == IntakeField.FLOORS:
            bare = re.fullmatch(r"\s*(1|2|one|two)\s*", low)
            if bare:
                n = _parse_int_token(bare.group(1))
                if n in (1, 2):
                    hits.append((n, 0))

        if not hits:
            return

        hits.sort(key=lambda item: item[1])
        distinct = list(dict.fromkeys(v for v, _ in hits))
        if len(distinct) >= 2:
            last_val, last_pos = hits[-1]
            if _has_correction_near(text, last_pos):
                patch.max_floors = last_val
                patch.explicit_corrections.append(IntakeField.FLOORS)
            else:
                patch.detected_conflicts.append(
                    IntakeConflict(
                        field=IntakeField.FLOORS,
                        description="Message specifies conflicting floor counts (1 and 2 floors).",
                        previous_value=f"{distinct[0]} floor(s)",
                        new_value=f"{distinct[1]} floor(s)",
                    )
                )
            return

        val, pos = hits[-1]
        patch.max_floors = val
        if _has_correction_near(text, pos):
            patch.explicit_corrections.append(IntakeField.FLOORS)

    def _extract_family(
        self,
        text: str,
        low: str,
        patch: ExtractionPatch,
        expected_field: IntakeField | None,
    ) -> None:
        # Detailed breakdown like "2 adults, 2 kids, 1 elderly parent"
        breakdown_parts = re.findall(
            r"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+(adults?|kids?|children|child|seniors?|elderly(?:\s+parents?)?|parents?|grandparents?|teenagers?|teens?|bab(?:y|ies)|infants?)\b",
            low,
        )
        breakdown_sum = 0
        if breakdown_parts:
            profile_bits = []
            for num_tok, role in breakdown_parts:
                n = _parse_int_token(num_tok)
                if n is not None and n >= 0:
                    breakdown_sum += n
                    profile_bits.append(f"{n} {role}")
            if breakdown_sum > 0:
                patch.family_profile = ", ".join(profile_bits)

        fam_match = re.search(
            r"\b(?:family\s+of\s+(\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)|(\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+(?:family\s+members?|members?|people|persons?))\b",
            low,
        )
        if fam_match:
            tok = fam_match.group(1) or fam_match.group(2)
            n = _parse_int_token(tok)
            if n and n >= 1:
                patch.family_size = n
                if _has_correction_near(text, fam_match.start()):
                    patch.explicit_corrections.append(IntakeField.FAMILY_MEMBERS)
                return

        if breakdown_sum >= 1:
            patch.family_size = breakdown_sum
            if CORRECTION_RE.search(low):
                patch.explicit_corrections.append(IntakeField.FAMILY_MEMBERS)
            return

        if re.search(r"\b(just me|living alone|solo|only myself)\b", low):
            patch.family_size = 1
            return

        if re.search(r"\b(couple|husband and wife|just us two|two of us)\b", low) and not breakdown_parts:
            patch.family_size = 2
            patch.family_profile = "couple"
            return

        if expected_field == IntakeField.FAMILY_MEMBERS:
            bare = re.fullmatch(r"\s*(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s*", low)
            if bare:
                n = _parse_int_token(bare.group(1))
                if n and n >= 1:
                    patch.family_size = n
                    return
            if re.search(r"\b(small|big|large|joint|growing|not sure|unsure)\b", low):
                patch.ambiguous_fields[IntakeField.FAMILY_MEMBERS] = (
                    "Please give an approximate headcount of family members living in the house."
                )

    def _extract_rooms(
        self,
        text: str,
        low: str,
        patch: ExtractionPatch,
        expected_field: IntakeField | None,
    ) -> None:
        bed_hits: list[tuple[int, int]] = []
        for m in re.finditer(r"\b(\d+|one|two|three|four|five|six|seven|eight)\s*bhk\b", low):
            n = _parse_int_token(m.group(1))
            if n is not None:
                bed_hits.append((n, m.start()))
        for m in re.finditer(
            r"\b(\d+|one|two|three|four|five|six|seven|eight)\s*(?:bed(?:rooms?)?|br)\b",
            low,
        ):
            n = _parse_int_token(m.group(1))
            if n is not None:
                bed_hits.append((n, m.start()))

        if bed_hits:
            bed_hits.sort(key=lambda item: item[1])
            distinct_beds = list(dict.fromkeys(v for v, _ in bed_hits))
            if len(distinct_beds) >= 2:
                last_b, last_pos = bed_hits[-1]
                if _has_correction_near(text, last_pos):
                    patch.bedrooms = last_b
                    patch.explicit_corrections.append(IntakeField.ROOMS)
                else:
                    patch.detected_conflicts.append(
                        IntakeConflict(
                            field=IntakeField.ROOMS,
                            description="Multiple conflicting bedroom counts were stated in the same message.",
                            previous_value=f"{distinct_beds[0]} bedrooms",
                            new_value=f"{distinct_beds[1]} bedrooms",
                        )
                    )
            else:
                patch.bedrooms = bed_hits[-1][0]
                if _has_correction_near(text, bed_hits[-1][1]):
                    patch.explicit_corrections.append(IntakeField.ROOMS)

        bath_hits: list[tuple[int, int]] = []
        for m in re.finditer(
            r"\b(\d+|one|two|three|four|five|six)\s*(?:bathrooms?|baths?|washrooms?|toilets?|restrooms?)\b",
            low,
        ):
            n = _parse_int_token(m.group(1))
            if n is not None and n >= 1:
                bath_hits.append((n, m.start()))
        if bath_hits:
            bath_hits.sort(key=lambda item: item[1])
            distinct_baths = list(dict.fromkeys(v for v, _ in bath_hits))
            if len(distinct_baths) >= 2:
                last_ba, last_pos = bath_hits[-1]
                if _has_correction_near(text, last_pos):
                    patch.bathrooms = last_ba
                    patch.explicit_corrections.append(IntakeField.ROOMS)
                else:
                    patch.detected_conflicts.append(
                        IntakeConflict(
                            field=IntakeField.ROOMS,
                            description="Multiple conflicting bathroom counts were stated in the same message.",
                            previous_value=f"{distinct_baths[0]} bathrooms",
                            new_value=f"{distinct_baths[1]} bathrooms",
                        )
                    )
            else:
                patch.bathrooms = bath_hits[-1][0]
                if _has_correction_near(text, bath_hits[-1][1]):
                    patch.explicit_corrections.append(IntakeField.ROOMS)

        extra_map: list[tuple[str, RoomType]] = [
            (r"\b(study|home office|office room|work room)\b", RoomType.STUDY),
            (r"\b(puja|pooja|prayer room|mandirs?)\b", RoomType.PUJA),
            (r"\b(utility|laundry)\b", RoomType.UTILITY),
            (r"\b(balcon(?:y|ies)|sit[\s-]?out)\b", RoomType.BALCONY),
            (r"\b(courtyard|central open|aangan)\b", RoomType.COURTYARD),
            (r"\b(store room|storage room|pantry)\b", RoomType.STORAGE),
            (r"\b(foyer|entry lobby)\b", RoomType.FOYER),
            (r"\b(dining)\b", RoomType.DINING),
            (r"\b(kitchen)\b", RoomType.KITCHEN),
            (r"\b(living room|living area|lounge)\b", RoomType.LIVING),
        ]
        extras: list[RoomType] = []
        for pat, rtype in extra_map:
            if re.search(pat, low) and rtype not in extras:
                # Ignore Vastu-only placement wording for rooms? Actually mentioning "kitchen" in Vastu context still means kitchen is wanted.
                extras.append(rtype)
        if extras:
            patch.extra_room_types = extras

        if expected_field == IntakeField.ROOMS and patch.bedrooms is None and patch.bathrooms is None:
            if re.search(r"\b(enough|normal|standard|usual|whatever fits|not sure|unsure)\b", low):
                patch.rooms_note = text[:120]
                patch.ambiguous_fields[IntakeField.ROOMS] = (
                    "Room list is still general; please share how many bedrooms, bathrooms, and any extra rooms you need."
                )

    def _extract_lifestyle(
        self,
        text: str,
        low: str,
        patch: ExtractionPatch,
        expected_field: IntakeField | None,
    ) -> None:
        patterns: list[tuple[str, str]] = [
            (r"\b(work from home|wfh|remote work|home office)\b", "work from home"),
            (r"\b(host(?:ing)?|entertain(?:ing)?|guests?|parties|gatherings?)\b", "hosting guests"),
            (r"\b(garden(?:ing)?|plants?|terrace garden|backyard)\b", "gardening / plants"),
            (r"\b(pets?|dogs?|cats?)\b", "pet-friendly"),
            (r"\b(kids? play|children play|play area)\b", "kids play area"),
            (r"\b(quiet|reading|meditation|yoga|calm)\b", "quiet / reading / yoga"),
            (r"\b(cooking|cook daily|baking|large kitchen)\b", "frequent home cooking"),
            (r"\b(gym|workout|fitness)\b", "home fitness"),
            (r"\b(low maintenance|minimal clutter|simple living)\b", "low maintenance"),
            (r"\b(open plan|airy|natural light|ventilation|daylight)\b", "airy / natural light"),
            (r"\b(privacy)\b", "privacy"),
        ]
        notes = [label for pat, label in patterns if re.search(pat, low)]
        if notes:
            patch.lifestyle_notes = _dedupe_preserve(notes)
        elif expected_field == IntakeField.LIFESTYLE:
            if re.search(r"\b(not sure|unsure|skip|none|nothing special)\b", low):
                patch.lifestyle_notes = ["no special lifestyle constraints"]
            else:
                patch.lifestyle_notes = [text[:160]]

    def _extract_parking(
        self,
        text: str,
        low: str,
        patch: ExtractionPatch,
        expected_field: IntakeField | None,
    ) -> None:
        no_parking = re.search(
            r"\b(no parking|zero parking|don't need parking|do not need parking|no car|street parking|without parking)\b",
            low,
        )
        car_matches = list(
            re.finditer(
                r"\b(\d+|one|two|three|four)\s*(?:cars?|car\s+parking|parking\s+(?:spaces?|spots?|slots?|bays?))\b",
                low,
            )
        )
        bike_only = bool(re.search(r"\b(?:only\s+)?(?:two[\s-]?wheelers?|bikes?|scooters?)\s+only\b", low))
        has_bike = bool(re.search(r"\b(two[\s-]?wheelers?|bikes?|scooters?|motorcycles?)\b", low))
        has_ev = bool(re.search(r"\b(ev|electric vehicle|ev charger|ev charging)\b", low))

        if expected_field == IntakeField.PARKING and not no_parking and not car_matches and not bike_only:
            if re.fullmatch(r"\s*(none|no|zero|0)\s*", low):
                patch.parking_spaces = 0
                return
            bare = re.fullmatch(r"\s*(\d+|one|two|three|four)\s*", low)
            if bare:
                n = _parse_int_token(bare.group(1))
                if n is not None:
                    patch.parking_spaces = n
                    return

        if no_parking and car_matches:
            last_car_pos = car_matches[-1].start()
            n_car = _parse_int_token(car_matches[-1].group(1)) or 0
            if _has_correction_near(text, last_car_pos):
                patch.parking_spaces = n_car
                patch.explicit_corrections.append(IntakeField.PARKING)
            elif _has_correction_near(text, no_parking.start()):
                patch.parking_spaces = 0
                patch.explicit_corrections.append(IntakeField.PARKING)
            else:
                patch.detected_conflicts.append(
                    IntakeConflict(
                        field=IntakeField.PARKING,
                        description="Message states both no parking and car parking spaces.",
                        previous_value="0 cars",
                        new_value=f"{n_car} car(s)",
                    )
                )
            return

        if bike_only:
            patch.parking_spaces = 0
            patch.parking_notes = "two-wheeler parking only"
            return

        if no_parking:
            patch.parking_spaces = 0
            if has_bike:
                patch.parking_notes = "two-wheeler parking only"
            if _has_correction_near(text, no_parking.start()):
                patch.explicit_corrections.append(IntakeField.PARKING)
            return

        if car_matches:
            n = _parse_int_token(car_matches[-1].group(1))
            if n is not None:
                patch.parking_spaces = n
                extra_bits = []
                if has_bike:
                    extra_bits.append("plus two-wheeler space")
                if has_ev:
                    extra_bits.append("EV charging point")
                if "covered" in low:
                    extra_bits.append("covered")
                if extra_bits:
                    patch.parking_notes = ", ".join(extra_bits)
                if _has_correction_near(text, car_matches[-1].start()):
                    patch.explicit_corrections.append(IntakeField.PARKING)
            return

        if re.search(r"\b(maybe.*(?:car|parking)|possibly.*parking|not sure.*parking)\b", low) or (
            expected_field == IntakeField.PARKING and re.search(r"\b(maybe|unsure|not sure|possibly)\b", low)
        ):
            patch.ambiguous_fields[IntakeField.PARKING] = (
                "Parking count is uncertain; please confirm how many car parking spaces you want (0, 1, 2...)."
            )

    def _extract_accessibility(
        self,
        text: str,
        low: str,
        patch: ExtractionPatch,
        expected_field: IntakeField | None,
    ) -> None:
        notes: list[str] = []
        pos_map = [
            (r"\bwheelchair\b", "wheelchair access"),
            (r"\bramps?\b", "ramp access"),
            (r"\b(lift|elevator)\b", "lift / elevator provision"),
            (r"\bgrab bars?\b", "bathroom grab bars"),
            (r"\b(step[\s-]?free|barrier[\s-]?free|no steps)\b", "step-free layout"),
            (r"\bwide doors?\b", "wider doorways"),
            (r"\bground[\s-]?floor (?:bedroom|bath|bathroom)\b", "ground-floor bedroom/bath"),
            (r"\b(elderly[\s-]?friendly|senior[\s-]?friendly|aging in place|accessible)\b", "senior-friendly ground floor"),
        ]
        for pat, label in pos_map:
            if re.search(pat, low):
                notes.append(label)

        neg_re = re.search(
            r"\b(no accessibility|no special access(?:ibility)?|don't need accessibility|do not need accessibility|not needed|no wheelchair)\b",
            low,
        )
        # Skip setting false if a cross-field conflict was already triggered by elderly keywords.
        if notes and not neg_re:
            patch.accessible_ground_floor = True
            patch.accessibility_notes = _dedupe_preserve(notes)
            if CORRECTION_RE.search(low) and expected_field == IntakeField.ACCESSIBILITY:
                patch.explicit_corrections.append(IntakeField.ACCESSIBILITY)
            return

        if neg_re and not notes:
            # Guard against "no accessibility needed, but grandfather uses wheelchair"
            if not re.search(r"\b(elderly parent|grandmother|grandfather|grandparent)\b", low):
                patch.accessible_ground_floor = False
                if _has_correction_near(text, neg_re.start()):
                    patch.explicit_corrections.append(IntakeField.ACCESSIBILITY)
            return

        if expected_field == IntakeField.ACCESSIBILITY:
            if re.fullmatch(r"\s*(yes|yep|yeah|needed|required|please)\s*", low):
                patch.accessible_ground_floor = True
                patch.accessibility_notes = ["accessible ground floor requested"]
            elif re.fullmatch(r"\s*(no|nope|none|not really)\s*", low):
                patch.accessible_ground_floor = False
            elif re.search(r"\b(maybe|later|future|unsure|not sure)\b", low):
                patch.ambiguous_fields[IntakeField.ACCESSIBILITY] = (
                    "Accessibility is unclear; should we plan an accessible ground-floor bedroom/bath now?"
                )

    def _extract_style(
        self,
        text: str,
        low: str,
        patch: ExtractionPatch,
        expected_field: IntakeField | None,
    ) -> None:
        style_candidates = [
            ("modern minimalist", r"\bmodern\s+minimalist\b"),
            ("contemporary tropical", r"\bcontemporary\s+tropical\b"),
            ("traditional courtyard", r"\btraditional\s+courtyard\b"),
            ("minimalist", r"\bminimalist\b"),
            ("contemporary", r"\bcontemporary\b"),
            ("modern", r"\bmodern\b"),
            ("traditional", r"\btraditional\b"),
            ("vernacular", r"\bvernacular\b"),
            ("colonial", r"\bcolonial\b"),
            ("scandinavian", r"\bscandinavian\b"),
            ("mediterranean", r"\bmediterranean\b"),
            ("industrial", r"\bindustrial\b"),
            ("tropical", r"\btropical\b"),
            ("rustic", r"\brustic\b"),
            ("classic", r"\bclassic\b"),
        ]
        found_styles: list[str] = []
        for label, pat in style_candidates:
            if re.search(pat, low):
                # Skip shorter substring if already covered by multi-word style.
                if not any(label in existing for existing in found_styles):
                    found_styles.append(label)

        if found_styles:
            patch.architectural_style = found_styles[0]
            if CORRECTION_RE.search(low) and expected_field == IntakeField.STYLE:
                patch.explicit_corrections.append(IntakeField.STYLE)
            return

        if expected_field == IntakeField.STYLE:
            if re.search(r"\b(no preference|undecided|not sure|unsure|open to ideas|anything|don't mind|dont mind)\b", low):
                patch.architectural_style = "undecided"
            elif len(text) <= 100:
                patch.architectural_style = text

    def _extract_materials(
        self,
        text: str,
        low: str,
        patch: ExtractionPatch,
        expected_field: IntakeField | None,
    ) -> None:
        mat_map = [
            ("RCC frame", r"\brcc\b"),
            ("exposed brick", r"\bexposed\s+brick\b"),
            ("fly ash brick", r"\bfly\s+ash\s+brick\b"),
            ("AAC blocks", r"\baac(?:\s+blocks?)?\b"),
            ("brick", r"\bbricks?\b"),
            ("concrete", r"\bconcrete\b"),
            ("terracotta tiles", r"\bterracotta\b"),
            ("clay tiles", r"\bclay\s+tiles?\b"),
            ("laterite stone", r"\blaterite\b"),
            ("stone", r"\bstone\b"),
            ("granite", r"\bgranite\b"),
            ("marble", r"\bmarble\b"),
            ("teak wood", r"\bteak\b"),
            ("wood", r"\b(wood|timber)\b"),
            ("bamboo", r"\bbamboo\b"),
            ("steel", r"\bsteel\b"),
            ("glass", r"\bglass\b"),
            ("lime plaster", r"\blime\s+plaster\b"),
            ("rammed earth", r"\brammed\s+earth\b"),
            ("CSEB blocks", r"\bcseb\b"),
            ("vitrified tiles", r"\bvitrified\s+tiles?\b"),
        ]
        found: list[str] = []
        for label, pat in mat_map:
            if re.search(pat, low):
                if label == "brick" and any("brick" in f for f in found):
                    continue
                if label == "stone" and any("stone" in f for f in found):
                    continue
                if label == "wood" and any("wood" in f for f in found):
                    continue
                found.append(label)

        if found:
            patch.preferred_materials = _dedupe_preserve(found)
            return

        if expected_field == IntakeField.MATERIALS:
            if re.search(r"\b(no preference|undecided|standard|not sure|unsure|open|architect|anything)\b", low):
                patch.preferred_materials = ["undecided"]
            else:
                parts = [p.strip() for p in re.split(r"[,;/]", text) if p.strip()]
                if parts:
                    patch.preferred_materials = _dedupe_preserve(parts)

    def _extract_vastu(
        self,
        text: str,
        low: str,
        patch: ExtractionPatch,
        expected_field: IntakeField | None,
    ) -> None:
        strict_re = re.search(
            r"\b(strict\s+vastu|must\s+follow\s+vastu|100%\s*vastu|full\s+vastu|strictly\s+vastu)\b",
            low,
        )
        mod_re = re.search(
            r"\b(moderate\s+vastu|partial\s+vastu|basic\s+vastu|flexible\s+vastu|light\s+vastu|prefer\s+vastu|soft\s+vastu|vastu\s+if\s+possible|if\s+possible.*vastu)\b",
            low,
        )
        none_re = re.search(
            r"\b(no\s+vastu|don't\s+(?:care|follow|need)\s+(?:about\s+)?vastu|do\s+not\s+(?:care|follow|need)\s+(?:about\s+)?vastu|not\s+interested\s+in\s+vastu|skip\s+vastu|without\s+vastu|vastu\s+not\s+(?:needed|important|required))\b",
            low,
        )
        undec_re = re.search(r"\b(vastu\s+undecided|undecided\s+(?:on|about)\s+vastu)\b", low)

        orientation_notes: list[str] = []
        for m in re.finditer(
            r"\b(kitchen|master bedroom|bedroom|puja|pooja|prayer|entrance|stair(?:case)?|toilet)\s+(?:in|at|on|facing|towards?)\s+(?:the\s+)?(north[\s-]?east|north[\s-]?west|south[\s-]?east|south[\s-]?west|north|south|east|west)\b",
            low,
        ):
            orientation_notes.append(m.group(0).strip())
        if orientation_notes:
            patch.orientation_notes = _dedupe_preserve(orientation_notes)

        has_positive = bool(strict_re or mod_re or (orientation_notes and "vastu" in low))
        if none_re and has_positive:
            pos_match = strict_re or mod_re
            if pos_match and _has_correction_near(text, pos_match.start()):
                patch.vastu_preference = VastuPreference.STRICT if strict_re else VastuPreference.MODERATE
                patch.explicit_corrections.append(IntakeField.VASTU)
            elif _has_correction_near(text, none_re.start()):
                patch.vastu_preference = VastuPreference.NONE
                patch.explicit_corrections.append(IntakeField.VASTU)
            else:
                patch.detected_conflicts.append(
                    IntakeConflict(
                        field=IntakeField.VASTU,
                        description="Message states no Vastu preference while also requesting Vastu alignment.",
                        previous_value="none",
                        new_value="strict/moderate Vastu",
                    )
                )
            return

        if strict_re:
            patch.vastu_preference = VastuPreference.STRICT
            if _has_correction_near(text, strict_re.start()):
                patch.explicit_corrections.append(IntakeField.VASTU)
            return
        if mod_re:
            patch.vastu_preference = VastuPreference.MODERATE
            if _has_correction_near(text, mod_re.start()):
                patch.explicit_corrections.append(IntakeField.VASTU)
            return
        if none_re:
            patch.vastu_preference = VastuPreference.NONE
            if _has_correction_near(text, none_re.start()):
                patch.explicit_corrections.append(IntakeField.VASTU)
            return
        if undec_re:
            patch.vastu_preference = VastuPreference.UNDECIDED
            return

        if expected_field == IntakeField.VASTU:
            if re.search(r"\b(strict|mandatory|very important|must|essential)\b", low):
                patch.vastu_preference = VastuPreference.STRICT
            elif re.search(r"\b(moderate|basic|partial|prefer|preferred|nice to have|flexible|somewhat|yes)\b", low):
                patch.vastu_preference = VastuPreference.MODERATE
            elif re.search(r"\b(no|none|not important|doesn't matter|doesnt matter|don't care|dont care|nope)\b", low):
                patch.vastu_preference = VastuPreference.NONE
            elif re.search(r"\b(undecided|not sure|unsure|maybe)\b", low):
                patch.vastu_preference = VastuPreference.UNDECIDED
        elif orientation_notes and "vastu" in low:
            patch.vastu_preference = VastuPreference.MODERATE


def _budget_multiplier(unit: str) -> int | None:
    return {
        "k": 1_000,
        "m": 1_000_000,
        "million": 1_000_000,
        "l": 100_000,
        "lakh": 100_000,
        "lakhs": 100_000,
        "lac": 100_000,
        "lacs": 100_000,
        "cr": 10_000_000,
        "crore": 10_000_000,
        "crores": 10_000_000,
    }.get(unit)


def _budget_currency(sym: str, unit: str) -> str | None:
    if sym in ("₹", "rs", "rs.", "inr"):
        return "INR"
    if sym in ("$", "usd"):
        return "USD"
    if sym in ("€", "eur"):
        return "EUR"
    if sym in ("£", "gbp"):
        return "GBP"
    if unit in ("l", "lakh", "lakhs", "lac", "lacs", "cr", "crore", "crores"):
        return "INR"
    return None


class OpenAICompatibleExtractor:
    """Optional structured-output LLM extractor (never generates geometry).

    Uses an OpenAI-compatible Chat Completions endpoint with JSON Schema output
    constrained strictly to ExtractionPatch.
    """

    mode = "llm"

    def __init__(self, api_key: str, model: str, base_url: str = "https://api.openai.com/v1") -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")

    def extract(self, message: str, expected_field: IntakeField | None) -> ExtractionPatch:
        schema = ExtractionPatch.model_json_schema()
        system_prompt = (
            "You extract structured residential house requirements into ExtractionPatch JSON. "
            "Never generate geometry, room coordinates, polygons, walls, or invented bylaws/prices. "
            "Convert all plot dimensions to integer millimetres (mm). "
            "Flag vague answers in ambiguous_fields and contradictions in detected_conflicts. "
            f"The assistant most recently asked about: {expected_field.value if expected_field else 'initial brief'}."
        )
        body = {
            "model": self.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": message},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "ExtractionPatch",
                    "strict": False,
                    "schema": schema,
                },
            },
        }
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.URLError as exc:
            raise RuntimeError(f"LLM intake extractor request failed: {exc}") from exc

        content = payload["choices"][0]["message"]["content"]
        return ExtractionPatch.model_validate_json(content)


def build_default_extractor() -> IntakeExtractor:
    """Return LLM extractor if configured via env vars, else deterministic rule-based extractor."""
    api_key = os.environ.get("ARCHMIND_LLM_API_KEY")
    model = os.environ.get("ARCHMIND_LLM_MODEL")
    base_url = os.environ.get("ARCHMIND_LLM_BASE_URL", "https://api.openai.com/v1")
    if api_key and model:
        return OpenAICompatibleExtractor(api_key=api_key, model=model, base_url=base_url)
    return RuleBasedStructuredExtractor()
