/**
 * Typed client helpers for every FastAPI endpoint in ArchMind AI.
 * Uses relative /api/* URLs proxied by Next.js next.config.mjs (or NEXT_PUBLIC_API_BASE).
 */

import type { BuildingModel, PlotSide, RoomType, VastuPreference } from "../types/building";

export const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "";

export interface StudioOptionDto {
  option: "A" | "B" | "C";
  key: string;
  title: string;
  template_key: "courtyard_l_shape" | "family_3bhk" | "compact_1bhk";
  subtitle: string;
  model: BuildingModel;
}

export interface ValidationIssueDto {
  code: string;
  message: string;
  path: string;
  element_ids: string[];
}

export interface ValidationResultDto {
  is_valid: boolean;
  issues: ValidationIssueDto[];
}

export interface RuleResultDto {
  rule_id: string;
  category: string;
  status: "pass" | "fail" | "unverified";
  message: string;
  measured_value: number | null;
  limit_value: number | null;
  unit: string | null;
  source_document: string | null;
  clause: string | null;
  date_checked: string | null;
}

export interface RuleReportDto {
  ruleset_name?: string;
  results: RuleResultDto[];
  summary: {
    total: number;
    passed: number;
    failed: number;
    unverified: number;
    all_verified_passed?: boolean;
  };
}

export interface StudioValidateResponse {
  validation: ValidationResultDto;
  rules: RuleReportDto;
  bylaws_file: string;
}

export interface CostLineItemDto {
  item_key: string;
  label: string;
  quantity: number;
  unit: string;
  formula_summary: string;
  rate_low: number | null;
  rate_expected: number | null;
  rate_high: number | null;
  cost_low: number | null;
  cost_expected: number | null;
  cost_high: number | null;
  currency: string | null;
  source: string | null;
  effective_date: string | null;
  status: "VERIFIED" | "UNVERIFIED";
  notes: string | null;
}

export interface CostEstimateDto {
  project_id: string;
  rate_file: string;
  currency: string | null;
  rate_dates: string[];
  items: CostLineItemDto[];
  total_low: number | null;
  total_expected: number | null;
  total_high: number | null;
  has_unverified_rates: boolean;
  unverified_items: string[];
  assumptions: string[];
}

export interface EditOutcomeDto {
  status: "applied" | "rejected" | "ambiguous" | "undone" | "unsupported";
  message: string;
  clarification_question?: string | null;
  rejection_reasons?: string[];
  candidates?: string[];
}

export interface StudioEditResponse {
  outcome: EditOutcomeDto;
  model: BuildingModel;
}

export interface RenderedViewDto {
  camera_id: string;
  label: string;
  style: string;
  is_illustrative: true;
  illustrative_label: string;
  image_data_url: string | null;
  edge_data_url: string | null;
  depth_data_url: string | null;
  alignment: {
    view_id: string;
    edge_recall: number;
    opening_lock_score: number;
    passed: boolean;
    message: string;
  };
}

export interface RenderViewsResponse {
  adapter_name: string;
  all_views_aligned: boolean;
  illustrative_label: string;
  views: RenderedViewDto[];
}

export interface GenerateLayoutsRequestDto {
  project_name: string;
  plot_width_mm: number;
  plot_depth_mm: number;
  road_side: PlotSide;
  north_direction_deg?: number;
  max_floors: number;
  bedrooms: number;
  bathrooms: number;
  family_size: number;
  parking_spaces: number;
  accessible_ground_floor: boolean;
  vastu_preference: VastuPreference;
  style?: string | null;
  extra_room_types?: RoomType[];
  num_layouts?: number;
  max_total_seconds?: number;
}

export interface SolveResponseDto {
  status: "solved" | "partial" | "infeasible";
  layouts: Array<{
    layout_index: number;
    model: BuildingModel;
    score: {
      total: number;
      adjacency: number;
      daylight: number;
      circulation: number;
      vastu: number;
    };
  }>;
  conflicts: Array<{ constraint: string; message: string }>;
  explanation: string;
  elapsed_ms: number;
}

export interface SavedProjectSummary {
  id: string;
  name: string;
  review_status: string;
  latest_version: number;
  updated_at: string;
}

export async function downloadBlobFromPost(
  path: string,
  payload: unknown,
  fallbackFilename: string,
): Promise<string> {
  const res = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "include",
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`Export failed (${res.status}): ${text.slice(0, 180)}`);
  }
  const blob = await res.blob();
  const disp = res.headers.get("content-disposition") ?? "";
  const match = disp.match(/filename="?([^"]+)"?/i);
  const filename = match?.[1] ?? fallbackFilename;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
  return filename;
}
