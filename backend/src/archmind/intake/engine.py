"""Stateful intake conversation engine asking strictly one question at a time."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from archmind.intake.extractor import IntakeExtractor, build_default_extractor
from archmind.intake.schemas import (
    FIELD_ORDER,
    ChatMessage,
    ChatResponse,
    ChatSessionState,
    ExtractionPatch,
    FieldStatus,
    IntakeConflict,
    IntakeDraft,
    IntakeField,
    SummaryUpdateRequest,
)
from archmind.models.building import RoomRequirement
from archmind.models.common import RoomType, SourceRef, VerificationStatus

QUESTIONS: dict[IntakeField, str] = {
    IntakeField.PLOT_SIZE: "What are your rectangular plot dimensions (width × depth, e.g., 30×40 ft or 9×12 m)?",
    IntakeField.ROAD_SIDE: "Which side of the plot faces the main road (north, south, east, or west)?",
    IntakeField.BUDGET: "What is your approximate total budget and currency (e.g., INR 50 lakh or USD 250k)?",
    IntakeField.FLOORS: "How many floors do you want (1 or 2 floors in v1)?",
    IntakeField.FAMILY_MEMBERS: "How many family members will live in the house (and any age/household details)?",
    IntakeField.ROOMS: "How many bedrooms and bathrooms do you need, plus any extra rooms (e.g., study, puja, utility, courtyard)?",
    IntakeField.LIFESTYLE: "Tell me a bit about your family's lifestyle (e.g., work from home, hosting guests, gardening, pets, quiet reading)?",
    IntakeField.PARKING: "How many car parking spaces do you need (0 if none, or mention two-wheelers/EV charging)?",
    IntakeField.ACCESSIBILITY: "Do you need accessibility features on the ground floor (e.g., wheelchair ramp, step-free bedroom/bath, wider doors)?",
    IntakeField.STYLE: "What architectural style do you prefer (e.g., modern minimalist, contemporary tropical, traditional courtyard, or undecided)?",
    IntakeField.MATERIALS: "Do you have preferred construction materials (e.g., RCC frame, exposed brick, terracotta tiles, AAC blocks, or undecided)?",
    IntakeField.VASTU: "What is your Vastu preference (strict, moderate, none, or undecided)?",
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _merge_unique(existing: list[str], incoming: list[str]) -> list[str]:
    seen = {item.strip().lower() for item in existing}
    merged = list(existing)
    for item in incoming:
        cleaned = item.strip()
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            merged.append(cleaned)
    return merged


def _merge_room_program(existing: list[RoomRequirement], extra_types: list[RoomType]) -> list[RoomRequirement]:
    by_type = {req.room_type for req in existing}
    merged = list(existing)
    for rtype in extra_types:
        if rtype not in by_type:
            merged.append(RoomRequirement(room_type=rtype, count=1))
            by_type.add(rtype)
    return merged


class ConversationEngine:
    """Applies structured ExtractionPatch updates and asks one clear question at a time."""

    def __init__(self, extractor: IntakeExtractor | None = None) -> None:
        self.extractor = extractor or build_default_extractor()

    def create_session(self, session_id: str | None = None) -> ChatSessionState:
        now = _now()
        mode = "llm" if getattr(self.extractor, "mode", "rule_based") == "llm" else "rule_based"
        state = ChatSessionState(
            session_id=session_id or uuid4().hex[:12],
            extractor_mode=mode,
            updated_at=now,
        )
        next_field = self._pick_next_field(state)
        state.next_field = next_field
        state.messages.append(
            ChatMessage(
                role="assistant",
                content=(
                    "Share as many details as you like in one message — I'll track everything live. "
                    f"To start: {QUESTIONS[next_field]}" if next_field else "All requirements are ready."
                ),
                timestamp=now,
            )
        )
        return state

    def handle_message(self, state: ChatSessionState, user_message: str) -> ChatResponse:
        now = _now()
        expected = state.next_field
        state.messages.append(ChatMessage(role="user", content=user_message.strip(), timestamp=now))

        patch = self.extractor.extract(user_message, expected)
        self._apply_patch(state, patch)

        state.canonical_requirements = state.draft.to_canonical_requirements()
        next_field = self._pick_next_field(state)
        state.next_field = next_field
        state.is_complete = next_field is None and not self._unresolved_conflicts(state)
        state.updated_at = _now()

        assistant_message = self._compose_reply(state, next_field)
        state.messages.append(
            ChatMessage(role="assistant", content=assistant_message, timestamp=state.updated_at)
        )
        return ChatResponse(
            session_id=state.session_id,
            assistant_message=assistant_message,
            state=state,
        )

    def apply_summary_edit(self, state: ChatSessionState, edit: SummaryUpdateRequest) -> ChatResponse:
        """Apply direct user edits from the live summary panel and refresh the next question."""
        draft = state.draft
        provided = edit.model_fields_set

        if "budget_limit" in provided:
            draft.budget_limit = edit.budget_limit
        if "budget_currency" in provided:
            draft.budget_currency = edit.budget_currency
        if "budget_note" in provided:
            draft.budget_note = edit.budget_note
        if {"budget_limit", "budget_currency"} & provided:
            if draft.budget_limit is not None and draft.budget_currency is not None:
                draft.budget_source_ref = SourceRef(
                    status=VerificationStatus.UNVERIFIED,
                    source="User summary edit (preliminary budget ceiling, not cost-verified)",
                )
                self._confirm_field(state, IntakeField.BUDGET)

        if "plot_width_mm" in provided:
            draft.plot_width_mm = edit.plot_width_mm
        if "plot_depth_mm" in provided:
            draft.plot_depth_mm = edit.plot_depth_mm
        if {"plot_width_mm", "plot_depth_mm"} & provided and draft.plot_width_mm and draft.plot_depth_mm:
            draft.plot_size_note = None
            self._confirm_field(state, IntakeField.PLOT_SIZE)

        if "road_side" in provided:
            draft.road_side = edit.road_side
            if draft.road_side is not None:
                self._confirm_field(state, IntakeField.ROAD_SIDE)
        if "secondary_road_sides" in provided and edit.secondary_road_sides is not None:
            draft.secondary_road_sides = list(edit.secondary_road_sides)
        if "north_direction_deg" in provided:
            draft.north_direction_deg = edit.north_direction_deg

        if "max_floors" in provided and edit.max_floors is not None:
            draft.max_floors = edit.max_floors
            self._confirm_field(state, IntakeField.FLOORS)

        if "family_size" in provided and edit.family_size is not None:
            draft.family_size = edit.family_size
            self._confirm_field(state, IntakeField.FAMILY_MEMBERS)
        if "family_profile" in provided:
            draft.family_profile = edit.family_profile

        if "lifestyle_notes" in provided and edit.lifestyle_notes is not None:
            draft.lifestyle_notes = _merge_unique([], edit.lifestyle_notes)
            if draft.lifestyle_notes:
                self._confirm_field(state, IntakeField.LIFESTYLE)

        if "bedrooms" in provided and edit.bedrooms is not None:
            draft.bedrooms = edit.bedrooms
        if "bathrooms" in provided and edit.bathrooms is not None:
            draft.bathrooms = edit.bathrooms
        if "extra_room_types" in provided and edit.extra_room_types is not None:
            draft.room_program = _merge_room_program([], edit.extra_room_types)
        if ({"bedrooms", "bathrooms"} & provided) and draft.bedrooms is not None and draft.bathrooms is not None:
            draft.rooms_note = None
            self._confirm_field(state, IntakeField.ROOMS)

        if "architectural_style" in provided:
            draft.architectural_style = edit.architectural_style
            if draft.architectural_style:
                self._confirm_field(state, IntakeField.STYLE)

        if "preferred_materials" in provided and edit.preferred_materials is not None:
            draft.preferred_materials = _merge_unique([], edit.preferred_materials)
            if draft.preferred_materials:
                self._confirm_field(state, IntakeField.MATERIALS)

        if "parking_spaces" in provided and edit.parking_spaces is not None:
            draft.parking_spaces = edit.parking_spaces
            self._confirm_field(state, IntakeField.PARKING)
        if "parking_notes" in provided:
            draft.parking_notes = edit.parking_notes

        if "accessible_ground_floor" in provided and edit.accessible_ground_floor is not None:
            draft.accessible_ground_floor = edit.accessible_ground_floor
            self._confirm_field(state, IntakeField.ACCESSIBILITY)
        if "accessibility_notes" in provided and edit.accessibility_notes is not None:
            draft.accessibility_notes = _merge_unique([], edit.accessibility_notes)

        if "vastu_preference" in provided:
            draft.vastu_preference = edit.vastu_preference
            if draft.vastu_preference is not None:
                self._confirm_field(state, IntakeField.VASTU)
        if "orientation_notes" in provided and edit.orientation_notes is not None:
            draft.orientation_notes = _merge_unique([], edit.orientation_notes)

        if "notes" in provided:
            draft.notes = edit.notes

        for field in edit.resolve_conflict_fields:
            self._resolve_field_conflicts(state, field)

        state.canonical_requirements = draft.to_canonical_requirements()
        next_field = self._pick_next_field(state)
        state.next_field = next_field
        state.is_complete = next_field is None and not self._unresolved_conflicts(state)
        state.updated_at = _now()

        reply = self._compose_reply(state, next_field, edited=True)
        state.messages.append(ChatMessage(role="assistant", content=reply, timestamp=state.updated_at))
        return ChatResponse(session_id=state.session_id, assistant_message=reply, state=state)

    def _apply_patch(self, state: ChatSessionState, patch: ExtractionPatch) -> None:
        draft = state.draft
        corrections = set(patch.explicit_corrections)
        conflicted_fields: set[IntakeField] = set()

        for conflict in patch.detected_conflicts:
            self._add_conflict(state, conflict)
            conflicted_fields.add(conflict.field)

        # Ambiguity notes (only if the field isn't freshly conflicted or confirmed in same patch).
        for field, note in patch.ambiguous_fields.items():
            if field in conflicted_fields:
                continue
            state.ambiguity_notes[field] = note
            if state.field_status.get(field) != FieldStatus.CONFLICT:
                state.field_status[field] = FieldStatus.AMBIGUOUS

        # 1. Plot size
        if IntakeField.PLOT_SIZE not in conflicted_fields:
            if patch.plot_width_mm is not None and patch.plot_depth_mm is not None:
                prev_w, prev_d = draft.plot_width_mm, draft.plot_depth_mm
                if (
                    prev_w is not None
                    and prev_d is not None
                    and (prev_w, prev_d) != (patch.plot_width_mm, patch.plot_depth_mm)
                    and IntakeField.PLOT_SIZE not in corrections
                    and state.field_status.get(IntakeField.PLOT_SIZE) != FieldStatus.CONFLICT
                ):
                    self._add_conflict(
                        state,
                        IntakeConflict(
                            field=IntakeField.PLOT_SIZE,
                            description="New plot size differs from previously confirmed plot size.",
                            previous_value=f"{prev_w}x{prev_d} mm",
                            new_value=f"{patch.plot_width_mm}x{patch.plot_depth_mm} mm",
                        ),
                    )
                else:
                    draft.plot_width_mm = patch.plot_width_mm
                    draft.plot_depth_mm = patch.plot_depth_mm
                    draft.plot_size_note = None
                    self._confirm_field(state, IntakeField.PLOT_SIZE)
            elif patch.plot_size_note is not None:
                draft.plot_size_note = patch.plot_size_note

        # 2. Road side
        if IntakeField.ROAD_SIDE not in conflicted_fields and patch.road_side is not None:
            if (
                draft.road_side is not None
                and draft.road_side != patch.road_side
                and IntakeField.ROAD_SIDE not in corrections
                and state.field_status.get(IntakeField.ROAD_SIDE) != FieldStatus.CONFLICT
                and not patch.secondary_road_sides
            ):
                self._add_conflict(
                    state,
                    IntakeConflict(
                        field=IntakeField.ROAD_SIDE,
                        description="New road side conflicts with previously stated road side.",
                        previous_value=draft.road_side.value,
                        new_value=patch.road_side.value,
                    ),
                )
            else:
                draft.road_side = patch.road_side
                if patch.secondary_road_sides:
                    draft.secondary_road_sides = [
                        s for s in patch.secondary_road_sides if s != patch.road_side
                    ]
                self._confirm_field(state, IntakeField.ROAD_SIDE)

        # 3. Budget
        if IntakeField.BUDGET not in conflicted_fields:
            if patch.budget_limit is not None and patch.budget_currency is not None:
                if (
                    draft.budget_limit is not None
                    and (draft.budget_limit, draft.budget_currency)
                    != (patch.budget_limit, patch.budget_currency)
                    and IntakeField.BUDGET not in corrections
                    and state.field_status.get(IntakeField.BUDGET) != FieldStatus.CONFLICT
                ):
                    self._add_conflict(
                        state,
                        IntakeConflict(
                            field=IntakeField.BUDGET,
                            description="New budget differs from previously stated budget.",
                            previous_value=f"{draft.budget_limit:,} {draft.budget_currency}",
                            new_value=f"{patch.budget_limit:,} {patch.budget_currency}",
                        ),
                    )
                else:
                    draft.budget_limit = patch.budget_limit
                    draft.budget_currency = patch.budget_currency
                    draft.budget_note = patch.budget_note
                    draft.budget_source_ref = SourceRef(
                        status=VerificationStatus.UNVERIFIED,
                        source="User chat input (preliminary budget ceiling, not cost-verified)",
                    )
                    self._confirm_field(state, IntakeField.BUDGET)
            elif patch.budget_undecided:
                draft.budget_note = patch.budget_note or "Undecided (UNVERIFIED)"
                draft.budget_source_ref = SourceRef(
                    status=VerificationStatus.UNVERIFIED,
                    source="User indicated budget is undecided",
                )
                self._confirm_field(state, IntakeField.BUDGET)
            elif patch.budget_note is not None:
                draft.budget_note = patch.budget_note

        # 4. Floors
        if IntakeField.FLOORS not in conflicted_fields and patch.max_floors is not None:
            if (
                draft.max_floors is not None
                and draft.max_floors != patch.max_floors
                and IntakeField.FLOORS not in corrections
                and state.field_status.get(IntakeField.FLOORS) != FieldStatus.CONFLICT
            ):
                self._add_conflict(
                    state,
                    IntakeConflict(
                        field=IntakeField.FLOORS,
                        description="New floor count conflicts with previously stated floor count.",
                        previous_value=f"{draft.max_floors} floor(s)",
                        new_value=f"{patch.max_floors} floor(s)",
                    ),
                )
            else:
                draft.max_floors = patch.max_floors
                self._confirm_field(state, IntakeField.FLOORS)

        # 5. Family members
        if IntakeField.FAMILY_MEMBERS not in conflicted_fields and patch.family_size is not None:
            if (
                draft.family_size is not None
                and draft.family_size != patch.family_size
                and IntakeField.FAMILY_MEMBERS not in corrections
                and state.field_status.get(IntakeField.FAMILY_MEMBERS) != FieldStatus.CONFLICT
            ):
                self._add_conflict(
                    state,
                    IntakeConflict(
                        field=IntakeField.FAMILY_MEMBERS,
                        description="New family size differs from previously stated count.",
                        previous_value=str(draft.family_size),
                        new_value=str(patch.family_size),
                    ),
                )
            else:
                draft.family_size = patch.family_size
                if patch.family_profile:
                    draft.family_profile = patch.family_profile
                self._confirm_field(state, IntakeField.FAMILY_MEMBERS)
        elif patch.family_profile and not draft.family_profile:
            draft.family_profile = patch.family_profile

        # 6. Rooms
        if IntakeField.ROOMS not in conflicted_fields:
            room_conflict = False
            if (
                patch.bedrooms is not None
                and draft.bedrooms is not None
                and draft.bedrooms != patch.bedrooms
                and IntakeField.ROOMS not in corrections
                and state.field_status.get(IntakeField.ROOMS) != FieldStatus.CONFLICT
            ):
                self._add_conflict(
                    state,
                    IntakeConflict(
                        field=IntakeField.ROOMS,
                        description="New bedroom count conflicts with previously stated count.",
                        previous_value=f"{draft.bedrooms} bedrooms",
                        new_value=f"{patch.bedrooms} bedrooms",
                    ),
                )
                room_conflict = True
            if (
                patch.bathrooms is not None
                and draft.bathrooms is not None
                and draft.bathrooms != patch.bathrooms
                and IntakeField.ROOMS not in corrections
                and state.field_status.get(IntakeField.ROOMS) != FieldStatus.CONFLICT
            ):
                self._add_conflict(
                    state,
                    IntakeConflict(
                        field=IntakeField.ROOMS,
                        description="New bathroom count conflicts with previously stated count.",
                        previous_value=f"{draft.bathrooms} bathrooms",
                        new_value=f"{patch.bathrooms} bathrooms",
                    ),
                )
                room_conflict = True
            if not room_conflict:
                if patch.bedrooms is not None:
                    draft.bedrooms = patch.bedrooms
                if patch.bathrooms is not None:
                    draft.bathrooms = patch.bathrooms
                if patch.extra_room_types:
                    draft.room_program = _merge_room_program(draft.room_program, patch.extra_room_types)
                if patch.rooms_note:
                    draft.rooms_note = patch.rooms_note
                if draft.bedrooms is not None and draft.bathrooms is not None:
                    draft.rooms_note = None
                    self._confirm_field(state, IntakeField.ROOMS)
                elif draft.bedrooms is not None and draft.bathrooms is None:
                    state.field_status[IntakeField.ROOMS] = FieldStatus.AMBIGUOUS
                    state.ambiguity_notes[IntakeField.ROOMS] = (
                        f"Noted {draft.bedrooms} bedroom(s); how many bathrooms and any extra rooms do you need?"
                    )

        # 7. Lifestyle
        if patch.lifestyle_notes:
            draft.lifestyle_notes = _merge_unique(draft.lifestyle_notes, patch.lifestyle_notes)
            self._confirm_field(state, IntakeField.LIFESTYLE)

        # 8. Parking
        if IntakeField.PARKING not in conflicted_fields and patch.parking_spaces is not None:
            if (
                draft.parking_spaces is not None
                and draft.parking_spaces != patch.parking_spaces
                and IntakeField.PARKING not in corrections
                and state.field_status.get(IntakeField.PARKING) != FieldStatus.CONFLICT
            ):
                self._add_conflict(
                    state,
                    IntakeConflict(
                        field=IntakeField.PARKING,
                        description="New parking count conflicts with previously stated parking count.",
                        previous_value=f"{draft.parking_spaces} car(s)",
                        new_value=f"{patch.parking_spaces} car(s)",
                    ),
                )
            else:
                draft.parking_spaces = patch.parking_spaces
                if patch.parking_notes:
                    draft.parking_notes = patch.parking_notes
                self._confirm_field(state, IntakeField.PARKING)
        elif patch.parking_notes:
            draft.parking_notes = patch.parking_notes

        # 9. Accessibility
        if IntakeField.ACCESSIBILITY not in conflicted_fields and patch.accessible_ground_floor is not None:
            if (
                draft.accessible_ground_floor is not None
                and draft.accessible_ground_floor != patch.accessible_ground_floor
                and IntakeField.ACCESSIBILITY not in corrections
                and state.field_status.get(IntakeField.ACCESSIBILITY) != FieldStatus.CONFLICT
            ):
                self._add_conflict(
                    state,
                    IntakeConflict(
                        field=IntakeField.ACCESSIBILITY,
                        description="New accessibility answer conflicts with previously stated preference.",
                        previous_value="accessible ground floor" if draft.accessible_ground_floor else "not required",
                        new_value="accessible ground floor" if patch.accessible_ground_floor else "not required",
                    ),
                )
            else:
                draft.accessible_ground_floor = patch.accessible_ground_floor
                if patch.accessibility_notes:
                    draft.accessibility_notes = _merge_unique(
                        draft.accessibility_notes, patch.accessibility_notes
                    )
                self._confirm_field(state, IntakeField.ACCESSIBILITY)

        # Cross-turn conflict check (both orders): senior/elderly member vs accessibility=False.
        senior_keywords = ("senior", "elderly", "grandparent", "grandmother", "grandfather")
        has_senior_profile = bool(
            (patch.family_profile and any(k in patch.family_profile.lower() for k in senior_keywords))
            or (draft.family_profile and any(k in draft.family_profile.lower() for k in senior_keywords))
        )
        if (
            draft.accessible_ground_floor is False
            and has_senior_profile
            and IntakeField.ACCESSIBILITY not in conflicted_fields
            and IntakeField.ACCESSIBILITY not in corrections
            and state.field_status.get(IntakeField.ACCESSIBILITY) == FieldStatus.CONFIRMED
            and (
                (patch.family_profile and any(k in patch.family_profile.lower() for k in senior_keywords))
                or patch.accessible_ground_floor is False
            )
            and not any(
                c.field == IntakeField.ACCESSIBILITY and c.resolved for c in state.conflicts
            )
        ):
            self._add_conflict(
                state,
                IntakeConflict(
                    field=IntakeField.ACCESSIBILITY,
                    description="Household includes senior/elderly member(s), while accessibility was marked not required.",
                    previous_value="not required",
                    new_value=patch.family_profile or draft.family_profile,
                ),
            )

        # 10. Style
        if patch.architectural_style is not None:
            draft.architectural_style = patch.architectural_style
            self._confirm_field(state, IntakeField.STYLE)

        # 11. Materials
        if patch.preferred_materials:
            if IntakeField.MATERIALS in corrections:
                draft.preferred_materials = _merge_unique([], patch.preferred_materials)
            else:
                draft.preferred_materials = _merge_unique(
                    draft.preferred_materials, patch.preferred_materials
                )
            self._confirm_field(state, IntakeField.MATERIALS)

        # 12. Vastu
        if IntakeField.VASTU not in conflicted_fields:
            if patch.orientation_notes:
                draft.orientation_notes = _merge_unique(draft.orientation_notes, patch.orientation_notes)
            if patch.vastu_preference is not None:
                if (
                    draft.vastu_preference is not None
                    and draft.vastu_preference != patch.vastu_preference
                    and IntakeField.VASTU not in corrections
                    and state.field_status.get(IntakeField.VASTU) != FieldStatus.CONFLICT
                ):
                    self._add_conflict(
                        state,
                        IntakeConflict(
                            field=IntakeField.VASTU,
                            description="New Vastu preference conflicts with previously stated preference.",
                            previous_value=draft.vastu_preference.value,
                            new_value=patch.vastu_preference.value,
                        ),
                    )
                else:
                    draft.vastu_preference = patch.vastu_preference
                    self._confirm_field(state, IntakeField.VASTU)

        # Re-check cross-field rule: previously confirmed 1 floor + newly mentioned upstairs in lifestyle/rooms?
        # (Handled inside extractor for same-message; keep simple and predictable.)

    def _add_conflict(self, state: ChatSessionState, conflict: IntakeConflict) -> None:
        state.conflicts = [
            c for c in state.conflicts if not (c.field == conflict.field and not c.resolved)
        ]
        state.conflicts.append(conflict)
        state.field_status[conflict.field] = FieldStatus.CONFLICT

    def _resolve_field_conflicts(self, state: ChatSessionState, field: IntakeField) -> None:
        for conflict in state.conflicts:
            if conflict.field == field and not conflict.resolved:
                conflict.resolved = True
        state.ambiguity_notes.pop(field, None)

    def _confirm_field(self, state: ChatSessionState, field: IntakeField) -> None:
        self._resolve_field_conflicts(state, field)
        state.field_status[field] = FieldStatus.CONFIRMED

    def _unresolved_conflicts(self, state: ChatSessionState) -> list[IntakeConflict]:
        return [c for c in state.conflicts if not c.resolved]

    def _pick_next_field(self, state: ChatSessionState) -> IntakeField | None:
        # Priority 1: resolve contradictions first (one at a time, in deterministic field order).
        unresolved = self._unresolved_conflicts(state)
        if unresolved:
            unresolved.sort(key=lambda c: FIELD_ORDER.index(c.field))
            return unresolved[0].field

        # Priority 2: clarify vague/ambiguous answers before asking brand-new questions.
        for field in FIELD_ORDER:
            if state.field_status.get(field) == FieldStatus.AMBIGUOUS:
                return field

        # Priority 3: next missing field in architectural order.
        for field in FIELD_ORDER:
            if state.field_status.get(field) == FieldStatus.MISSING:
                return field

        return None

    def _compose_reply(
        self,
        state: ChatSessionState,
        next_field: IntakeField | None,
        edited: bool = False,
    ) -> str:
        prefix = "Updated the summary." if edited else "Got it — I've updated your requirements."
        if next_field is None:
            return (
                f"{prefix} All 12 requirement areas are captured with no unresolved conflicts. "
                "Review or edit any item in the live summary before generating concepts."
            )

        conflict = next((c for c in state.conflicts if c.field == next_field and not c.resolved), None)
        if conflict is not None:
            detail = conflict.description
            if conflict.previous_value and conflict.new_value:
                detail = f"{detail} (had '{conflict.previous_value}' vs '{conflict.new_value}')"
            return f"Quick clarification needed — {detail} {QUESTIONS[next_field]}"

        amb_note = state.ambiguity_notes.get(next_field)
        if amb_note:
            return f"Just to clarify: {amb_note}"

        return f"{prefix} {QUESTIONS[next_field]}"
