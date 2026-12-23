/*
 * AUTO-GENERATED from backend/src/archmind/intake/schemas.py.
 * Do not edit manually. Regenerate with:
 *   .venv/bin/python -m archmind.models.export_schema
 */
import type { PlotSide, Requirements, RoomRequirement, RoomType, SourceRef, VastuPreference, VerificationStatus } from "./building";
/** Completion and certainty status for each intake field. */
export type FieldStatus = "missing" | "ambiguous" | "conflict" | "confirmed";

/** All 12 intake fields collected during the requirements chat. */
export type IntakeField = "budget" | "plot_size" | "road_side" | "floors" | "family_members" | "lifestyle" | "rooms" | "style" | "materials" | "parking" | "accessibility" | "vastu";

/** Single message in an intake conversation transcript. */
export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
  timestamp: string;
}

/** Full server-side and API response state for an intake chat session. */
export interface ChatSessionState {
  session_id: string;
  extractor_mode?: "rule_based" | "llm";
  messages?: ChatMessage[];
  draft?: IntakeDraft;
  canonical_requirements?: Requirements | null;
  field_status?: Partial<Record<string, FieldStatus>>;
  ambiguity_notes?: Partial<Record<string, string>>;
  conflicts?: IntakeConflict[];
  next_field?: IntakeField | null;
  is_complete?: boolean;
  updated_at: string;
}

/** Recorded contradiction or out-of-scope value requiring user clarification. */
export interface IntakeConflict {
  field: IntakeField;
  description: string;
  previous_value?: string | null;
  new_value?: string | null;
  resolved?: boolean;
}

/** Structured draft collecting all 12 fields prior to building-model generation. Plot dimensions are always stored in integer millimetres (mm). No setbacks, bylaw values, or material prices are invented here. */
export interface IntakeDraft {
  budget_limit?: number | null;
  budget_currency?: string | null;
  budget_note?: string | null;
  budget_source_ref?: SourceRef | null;
  plot_width_mm?: number | null;
  plot_depth_mm?: number | null;
  plot_size_note?: string | null;
  road_side?: PlotSide | null;
  secondary_road_sides?: PlotSide[];
  north_direction_deg?: number | null;
  max_floors?: number | null;
  family_size?: number | null;
  family_profile?: string | null;
  lifestyle_notes?: string[];
  bedrooms?: number | null;
  bathrooms?: number | null;
  room_program?: RoomRequirement[];
  rooms_note?: string | null;
  architectural_style?: string | null;
  preferred_materials?: string[];
  parking_spaces?: number | null;
  parking_notes?: string | null;
  accessible_ground_floor?: boolean | null;
  accessibility_notes?: string[];
  vastu_preference?: VastuPreference | null;
  orientation_notes?: string[];
  notes?: string | null;
}

/** Response returned by POST /api/chat and summary endpoints. */
export interface ChatResponse {
  session_id: string;
  assistant_message: string;
  state: ChatSessionState;
}

/** Direct user edits from the live summary panel. */
export interface SummaryUpdateRequest {
  budget_limit?: number | null;
  budget_currency?: string | null;
  budget_note?: string | null;
  plot_width_mm?: number | null;
  plot_depth_mm?: number | null;
  road_side?: PlotSide | null;
  secondary_road_sides?: PlotSide[] | null;
  north_direction_deg?: number | null;
  max_floors?: number | null;
  family_size?: number | null;
  family_profile?: string | null;
  lifestyle_notes?: string[] | null;
  bedrooms?: number | null;
  bathrooms?: number | null;
  extra_room_types?: RoomType[] | null;
  architectural_style?: string | null;
  preferred_materials?: string[] | null;
  parking_spaces?: number | null;
  parking_notes?: string | null;
  accessible_ground_floor?: boolean | null;
  accessibility_notes?: string[] | null;
  vastu_preference?: VastuPreference | null;
  orientation_notes?: string[] | null;
  notes?: string | null;
  resolve_conflict_fields?: IntakeField[];
}
