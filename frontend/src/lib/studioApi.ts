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
  controlnet_configured?: boolean;
  adapter_explanation?: string;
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
  location_label?: string | null;
  latitude_deg?: number | null;
  longitude_deg?: number | null;
  elevation_m?: number | null;
  prevailing_wind_sector?: string | null;
  neighbor_shadow_sides?: PlotSide[];
  survey_reference?: string | null;
  survey_date?: string | null;
}

export interface GeneratedLayoutDto {
  index: number;
  building_model: BuildingModel;
  score: {
    total: number;
    adjacency: number;
    adjacency_max: number;
    daylight: number;
    daylight_max: number;
    circulation: number;
    circulation_pct: number;
    vastu: number | null;
    vastu_max: number | null;
    details: string[];
  };
  validation_valid: boolean;
  solve_time_ms: number;
}

export interface SolveResponseDto {
  status: "solved" | "partial" | "infeasible";
  layouts: GeneratedLayoutDto[];
  conflicts: Array<{ constraint: string; message: string }>;
  explanation: string;
  elapsed_ms: number;
}

export interface GeocodeCandidateDto {
  display_name: string;
  latitude_deg: number;
  longitude_deg: number;
  place_type: string;
}

export interface GeocodeResultDto {
  query: string;
  display_name: string;
  latitude_deg: number;
  longitude_deg: number;
  source: string;
  candidates?: GeocodeCandidateDto[];
}

export interface NearbyBuildingDto {
  id: string;
  name: string | null;
  coords: Array<[number, number]>;
  bearing_deg: number;
  distance_m: number;
  side: PlotSide;
}

export interface NearbyRoadDto {
  id: string;
  name: string | null;
  highway: string | null;
  coords: Array<[number, number]>;
  bearing_deg: number;
  distance_m: number;
  side: PlotSide;
}

export interface SiteContextDto {
  latitude_deg: number;
  longitude_deg: number;
  radius_m: number;
  source: string;
  map_is_legal_boundary: boolean;
  buildings: NearbyBuildingDto[];
  roads: NearbyRoadDto[];
  detected_road_side: PlotSide | null;
  nearest_road_name: string | null;
  nearest_road_distance_m: number | null;
  neighbor_shadow_sides: PlotSide[];
  summary: string;
}

export interface LiveWeatherDto {
  latitude_deg: number;
  longitude_deg: number;
  elevation_m: number | null;
  prevailing_from_deg: number | null;
  prevailing_sector: string | null;
  avg_wind_speed_ms: number | null;
  temp_min_c: number | null;
  temp_max_c: number | null;
  sample_hours: number;
  source: string;
  license: string;
  retrieved_at: string;
  status: string;
}

export interface IntelligenceFindingDto {
  severity: "critical" | "warning" | "info";
  code: string;
  title: string;
  message: string;
  element_ids: string[];
  recommendation: string | null;
}

export interface DimensionReportDto {
  key: string;
  label: string;
  score: number | null;
  weight: number;
  status: "good" | "warning" | "fail" | "unverified" | "not_applicable";
  summary: string;
  metrics: Record<string, unknown>;
  findings: IntelligenceFindingDto[];
  source_note: string;
}

export interface ArchitecturalEvaluationDto {
  project_id: string;
  project_name: string;
  overall_score: number | null;
  overall_grade: string;
  scored_dimensions: number;
  unverified_dimensions: number;
  dimensions: DimensionReportDto[];
  critical_issues: string[];
  strengths: string[];
  recommendations: string[];
  assumptions: string[];
  disclaimer: string;
}

export type KitchenLayoutDto = "l_shape" | "u_shape" | "parallel";
export type CeilingStyleDto = "flat" | "cove_perimeter" | "tray" | "timber_baffle";
export type WallTextureDto =
  | "lime_plaster"
  | "fluted_wood"
  | "travertine"
  | "linen"
  | "terracotta"
  | "oak";

export interface PalettePresetDto {
  key: string;
  name: string;
  description: string;
  wall_hex: string;
  floor_hex: string;
  accent_hex: string;
  wood_hex: string;
  fabric_hex: string;
  ceiling_hex: string;
  wall_texture: WallTextureDto;
  recommended_kelvin: number;
}

export interface LightFixtureDto {
  id: string;
  room_id: string;
  kind: "downlight" | "pendant" | "cove_strip" | "wall_sconce";
  position: { x: number; y: number };
  mount_z_mm: number;
  kelvin: number;
  lumens: number;
}

export interface FalseCeilingSpecDto {
  room_id: string;
  style: CeilingStyleDto;
  drop_mm: number;
  finished_height_mm: number;
  material: string;
  cove_kelvin: number | null;
  notes: string;
}

export interface RoomInteriorPlanDto {
  room_id: string;
  room_name: string;
  floor_index: number;
  palette_key: string;
  wall_texture: WallTextureDto;
  kitchen_layout: KitchenLayoutDto | null;
  kitchen_work_triangle_note: string | null;
  ceiling: FalseCeilingSpecDto;
  lights: LightFixtureDto[];
  furniture_count: number;
}

export interface InteriorDesignResponseDto {
  model: BuildingModel;
  palette: PalettePresetDto;
  room_plans: RoomInteriorPlanDto[];
  validation_valid: boolean;
  warnings: string[];
}

export type FacadeStyleKeyDto =
  | "modern"
  | "traditional"
  | "luxury"
  | "minimalist"
  | "indian_contemporary";
export type ExteriorMaterialKeyDto =
  | "limestone"
  | "brick"
  | "teak"
  | "basalt"
  | "sandstone"
  | "lime_plaster";
export type GateTypeDto = "sliding_slat" | "double_swing" | "timber_louvre" | "ornate_iron";
export type LandscapePresetDto =
  | "lush_courtyard"
  | "tropical_minimal"
  | "zen_gravel"
  | "lawn_hedge";
export type BalconyRailingDto = "glass" | "metal_picket" | "terracotta_jali" | "masonry_parapet";
export type TerraceFeatureDto =
  | "pergola_garden"
  | "lounge_deck"
  | "solar_minimal"
  | "planter_parapet";
export type ParkingSurfaceDto =
  | "cobble_paver"
  | "concrete_grid"
  | "permeable_grass"
  | "granite_strip";

export interface FacadeMaterialPresetDto {
  key: ExteriorMaterialKeyDto;
  name: string;
  description: string;
  wall_hex: string;
  plinth_hex: string;
  parapet_hex: string;
  accent_hex: string;
  wood_hex: string;
  roof_hex: string;
  metal_hex: string;
  roughness: number;
}

export interface FacadeStylePresetDto {
  key: FacadeStyleKeyDto;
  name: string;
  region_note: string;
  description: string;
  default_material: ExteriorMaterialKeyDto;
  default_gate: GateTypeDto;
  default_railing: BalconyRailingDto;
  default_terrace: TerraceFeatureDto;
  default_landscape: LandscapePresetDto;
  has_jali_screens: boolean;
  has_chajja_overhangs: boolean;
  has_timber_louvers: boolean;
  has_pitched_eaves: boolean;
  has_stone_banding: boolean;
  recommended_kelvin: number;
}

export interface FacadeElementDto {
  id: string;
  kind:
    | "jali_screen"
    | "chajja_overhang"
    | "timber_louver"
    | "cornice_band"
    | "pilaster"
    | "planter_ledge";
  side: PlotSide;
  center_mm: { x: number; y: number };
  width_mm: number;
  depth_mm: number;
  height_mm: number;
  base_z_mm: number;
  material_hex: string;
  note: string;
}

export interface BoundaryWallSpecDto {
  road_side: PlotSide;
  height_mm: number;
  thickness_mm: number;
  gate_type: GateTypeDto;
  gate_width_mm: number;
  gate_height_mm: number;
  gate_start_mm: { x: number; y: number };
  gate_end_mm: { x: number; y: number };
  pedestrian_gate_width_mm: number;
  segments: Array<{
    id: string;
    side: PlotSide;
    start_mm: { x: number; y: number };
    end_mm: { x: number; y: number };
    height_mm: number;
    thickness_mm: number;
  }>;
  pier_positions_mm: Array<{ x: number; y: number }>;
  wall_hex: string;
  gate_hex: string;
  bylaw_status: "VERIFIED" | "UNVERIFIED";
  bylaw_note: string;
}

export interface ParkingDrivewaySpecDto {
  surface: ParkingSurfaceDto;
  surface_hex: string;
  driveway_polygon_mm: Array<{ x: number; y: number }>;
  bays: Array<{
    id: string;
    center_mm: { x: number; y: number };
    width_mm: number;
    depth_mm: number;
    orientation: "along_x" | "along_y";
  }>;
  carport_canopy: boolean;
  canopy_height_mm: number;
  ev_conduit_note: string;
  source_status: "VERIFIED" | "UNVERIFIED";
  compliance_note: string;
}

export interface LandscapingSpecDto {
  preset: LandscapePresetDto;
  open_area_sqm: number;
  coverage_note: string;
  trees: Array<{
    id: string;
    species_hint: string;
    position_mm: { x: number; y: number };
    canopy_radius_mm: number;
    height_mm: number;
  }>;
  zones: Array<{
    id: string;
    kind: "lawn" | "planter_bed" | "gravel_court" | "stepping_stone";
    polygon_mm: Array<{ x: number; y: number }>;
    color_hex: string;
  }>;
  plant_palette: string[];
  irrigation_note: string;
}

export interface PlanterPlacementDto {
  id: string;
  position_mm: { x: number; y: number };
  base_z_mm: number;
  width_mm: number;
  depth_mm: number;
  height_mm: number;
}

export interface SupportReportDto {
  roof_patch_count: number;
  repositioned_elements: string[];
  omitted_elements: string[];
  ambiguous_zones: string[];
  structural_disclaimer: string;
}

export interface BalconyTerraceSpecDto {
  railing_style: BalconyRailingDto;
  railing_height_mm: number;
  railing_hex: string;
  terrace_style: TerraceFeatureDto;
  has_pergola: boolean;
  pergola_center_mm: { x: number; y: number } | null;
  pergola_width_mm: number;
  pergola_depth_mm: number;
  pergola_base_z_mm: number;
  pergola_height_mm: number;
  planter_positions_mm: Array<{ x: number; y: number }>;
  placed_planters?: PlanterPlacementDto[];
  planter_z_mm: number;
  waterproofing_note: string;
}

export interface ExteriorLightFixtureDto {
  id: string;
  kind: "bollard" | "gate_lantern" | "wall_sconce" | "uplight" | "terrace_cove";
  position_mm: { x: number; y: number };
  mount_z_mm: number;
  kelvin: number;
  lumens: number;
  note: string;
}

export interface ExteriorDesignPlanDto {
  project_id: string;
  model_version: number;
  facade_style: FacadeStylePresetDto;
  active_material: FacadeMaterialPresetDto;
  material_alternatives: FacadeMaterialPresetDto[];
  facade_elements: FacadeElementDto[];
  boundary_wall: BoundaryWallSpecDto;
  parking_and_driveway: ParkingDrivewaySpecDto;
  landscaping: LandscapingSpecDto;
  balcony_and_terrace: BalconyTerraceSpecDto;
  exterior_lights: ExteriorLightFixtureDto[];
  support_report?: SupportReportDto;
  render_prompt: string;
  disclaimers: string[];
}

export interface ClauseIntentDto {
  raw_clause: string;
  kind: "scale_area" | "resize_linear" | "move_direction" | "lock_room" | "budget_cap" | "unsupported";
  room_type: RoomType | null;
  room_id: string | null;
  floor_index: number | null;
  percent_change: number | null;
  target_direction: string | null;
  budget_limit_inr: number | null;
  summary: string;
}

export interface ConflictItemDto {
  code: string;
  severity: "critical" | "warning" | "info";
  message: string;
  resolution_hint: string | null;
}

export interface CostDeltaDto {
  item_key: string;
  unit: string;
  old_qty: number;
  new_qty: number;
  qty_delta: number;
  old_expected: number | null;
  new_expected: number | null;
  expected_delta: number | null;
}

export interface ChangeDiffDto {
  geometry_changes: string[];
  rule_changes: Array<{ rule_id: string; old_status: string; new_status: string; message: string }>;
  cost_changes: CostDeltaDto[];
  total_low_delta: number | null;
  total_expected_delta: number | null;
  total_high_delta: number | null;
}

export interface EditProposalResponseDto {
  proposal_id: string;
  status: "ready" | "ready_with_conflicts" | "blocked" | "ambiguous" | "unsupported";
  original_message: string;
  parsed_clauses: ClauseIntentDto[];
  locked_room_ids: string[];
  staircase_locked: boolean;
  preserved_locked_rooms: string[];
  conflicts: ConflictItemDto[];
  geometry_changes: string[];
  rule_changes: Array<{ rule_id: string; old_status: string; new_status: string; message: string }>;
  cost_before: CostEstimateDto | null;
  cost_after: CostEstimateDto | null;
  cost_diff: ChangeDiffDto | null;
  budget_limit_inr: number | null;
  budget_status: "within_budget" | "exceeds_budget" | "unverified" | "not_set";
  budget_delta_inr: number | null;
  proposed_model: BuildingModel | null;
  can_accept: boolean;
  summary: string;
}

export function isConversationalProposalPrompt(text: string): boolean {
  const low = text.toLowerCase();
  return (
    low.includes(",") ||
    low.includes("%") ||
    low.includes("unchanged") ||
    low.includes("lock ") ||
    low.includes("keep ") ||
    low.includes("budget") ||
    low.includes("lakh") ||
    low.includes("crore") ||
    low.includes("₹") ||
    /\b(southeast|northeast|southwest|northwest|south-east|north-east|south-west|north-west)\b/.test(low) ||
    /\b(move|shift|relocate)\b.*\b(north|south|east|west)\b/.test(low)
  );
}

export type DevelopmentTypeDto = "housing_society" | "commercial_complex" | "mixed_use";

export interface SiteDevPointDto {
  x: number;
  y: number;
}

export interface SiteBuildingDto {
  id: string;
  name: string;
  kind: "apartment_block" | "commercial_block" | "mixed_use_block" | "amenity_clubhouse" | "utility_block";
  footprint_mm: SiteDevPointDto[];
  total_floors: number;
  stilt_or_podium_floors: number;
  floor_to_floor_height_mm: number;
  footprint_area_sqm: number;
  total_bua_sqm: number;
  height_mm: number;
  unit_mix: Array<{ label: string; units_per_floor: number; approx_area_sqm: number; occupants_per_unit: number }>;
  total_units: number;
  estimated_occupants: number;
  vertical_core: {
    id: string;
    footprint_mm: SiteDevPointDto[];
    lift_count: number;
    lift_capacity_persons: number;
    fire_lift_included: boolean;
    stair_count: number;
    stair_width_mm: number;
    stair_enclosure: string;
    accessibility_note: string;
    bylaw_status: "VERIFIED" | "UNVERIFIED";
  };
}

export interface SiteDevelopmentModelDto {
  schema_version: string;
  unit: "mm";
  site_id: string;
  name: string;
  development_type: DevelopmentTypeDto;
  width_mm: number;
  depth_mm: number;
  road_side: PlotSide;
  north_direction_deg: number;
  buildings: SiteBuildingDto[];
  roads: Array<{ id: string; name: string; kind: string; centerline_mm: SiteDevPointDto[]; width_mm: number; footpath_width_mm: number }>;
  emergency_access: {
    id: string;
    loop_points_mm: SiteDevPointDto[];
    min_width_mm: number;
    turning_radius_mm: number;
    hydrant_positions_mm: SiteDevPointDto[];
    assembly_point_mm: SiteDevPointDto;
    bylaw_status: "VERIFIED" | "UNVERIFIED";
    bylaw_note: string;
  };
  open_spaces: Array<{ id: string; name: string; kind: string; polygon_mm: SiteDevPointDto[]; area_sqm: number; tree_positions_mm: SiteDevPointDto[] }>;
  parking_zones: Array<{ id: string; name: string; kind: string; polygon_mm: SiteDevPointDto[]; levels: number; estimated_car_bays: number; accessible_bays: number; ev_ready_bays: number }>;
  amenities: Array<{ id: string; name: string; kind: string; position_mm: SiteDevPointDto; area_sqm: number; note: string }>;
  utilities: {
    nodes: Array<{ id: string; network: "water_supply" | "stormwater_drainage" | "sewerage"; role: string; position_mm: SiteDevPointDto; capacity_kl: number | null; label: string }>;
    pipes: Array<{ id: string; network: "water_supply" | "stormwater_drainage" | "sewerage"; from_node_id: string; to_node_id: string; points_mm: SiteDevPointDto[]; diameter_mm: number; invert_slope_note: string }>;
    estimated_water_demand_kld: number;
    estimated_sewage_load_kld: number;
    ugt_storage_kl: number;
    rwh_pits_count: number;
    assumption_note: string;
    bylaw_status: "VERIFIED" | "UNVERIFIED";
  };
  bylaw_status: "VERIFIED" | "UNVERIFIED";
}

export interface SiteMetricsSummaryDto {
  site_area_sqm: number;
  total_footprint_sqm: number;
  ground_coverage_pct: number;
  total_bua_sqm: number;
  far_fsi: number;
  open_space_sqm: number;
  open_space_pct: number;
  total_units: number;
  total_estimated_occupants: number;
  total_parking_bays: number;
  total_lifts: number;
  total_shared_stairs: number;
  max_building_height_m: number;
  water_demand_kld: number;
  sewage_load_kld: number;
  is_valid: boolean;
  issues: Array<{ code: string; severity: "critical" | "warning" | "info"; message: string; element_ids: string[] }>;
  disclaimers: string[];
}

export interface SiteDevResponseDto {
  model: SiteDevelopmentModelDto;
  metrics: SiteMetricsSummaryDto;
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
    const raw = await res.text();
    let msg = raw.slice(0, 220);
    try {
      const parsed = JSON.parse(raw) as { detail?: string | { message?: string } };
      if (typeof parsed.detail === "string") msg = parsed.detail;
      else if (parsed.detail?.message) msg = parsed.detail.message;
    } catch {
      /* keep raw slice */
    }
    throw new Error(`Export blocked (${res.status}): ${msg}`);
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

// ---------------------------------------------------------------------------
// Ultra-Realistic Mode — Blender Cycles rendering, GI, reflections & walkthroughs
// ---------------------------------------------------------------------------

export type CyclesQualityPresetDto = "draft" | "studio" | "print" | "custom";
export type CyclesResolutionPresetDto = "1080p" | "4k" | "5k" | "custom";
export type CyclesDeviceDto = "CPU" | "OPTIX" | "CUDA" | "HIP" | "ONEAPI";
export type CyclesRenderModeDto = "still" | "multi_view" | "walkthrough";
export type CyclesWalkthroughPresetDto =
  | "street_approach"
  | "golden_orbit"
  | "interior_dolly"
  | "full_showcase";

export interface CyclesStatusDto {
  blender_installed: boolean;
  blender_path: string | null;
  blender_version: string | null;
  ffmpeg_installed: boolean;
  ffmpeg_path: string | null;
  cpu_cores: number;
  default_device: CyclesDeviceDto;
  supported_devices: CyclesDeviceDto[];
  max_width_px: number;
  max_height_px: number;
  max_samples: number;
  install_hint: string;
  disclaimer: string;
  resolution_presets: Record<string, [number, number]>;
  quality_presets: Record<string, Record<string, number>>;
  walkthrough_presets: Array<{ key: CyclesWalkthroughPresetDto; label: string }>;
}

export interface CyclesRenderSettingsDto {
  quality_preset: CyclesQualityPresetDto;
  resolution_preset: CyclesResolutionPresetDto;
  width_px: number;
  height_px: number;
  samples: number;
  adaptive_sampling: boolean;
  adaptive_threshold: number;
  use_denoising: boolean;
  denoiser: "OPENIMAGEDENOISE" | "OPTIX" | "NONE";
  max_bounces: number;
  diffuse_bounces: number;
  glossy_bounces: number;
  transmission_bounces: number;
  transparent_max_bounces: number;
  volume_bounces: number;
  sample_clamp_indirect: number;
  glass_ior: number;
  glass_roughness: number;
  reflection_strength: number;
  view_transform: "AgX" | "Filmic";
  look: string;
  exposure_ev: number;
  lighting_mode: "day" | "golden" | "night";
  device: CyclesDeviceDto;
  cpu_threads: number;
  material_key: string;
  facade_style: string;
  include_street_context: boolean;
  include_illustrative_neighbors: boolean;
  stamp_illustrative_watermark: boolean;
}

export interface CyclesCameraPoseDto {
  id: string;
  label: string;
  blender_position_m: [number, number, number];
  blender_target_m: [number, number, number];
  three_position_m: [number, number, number];
  three_target_m: [number, number, number];
  lens_mm: number;
  fov_y_deg: number;
  fstop: number;
  use_dof: boolean;
}

export interface CyclesWalkthroughKeyframeDto {
  frame: number;
  time_sec: number;
  blender_position_m: [number, number, number];
  blender_target_m: [number, number, number];
  three_position_m: [number, number, number];
  three_target_m: [number, number, number];
  lens_mm: number;
}

export interface CyclesWalkthroughPlanDto {
  preset: CyclesWalkthroughPresetDto;
  label: string;
  duration_sec: number;
  fps: number;
  total_frames: number;
  keyframes: CyclesWalkthroughKeyframeDto[];
  description: string;
}

export interface CyclesRenderRequestDto {
  model: BuildingModel;
  mode: CyclesRenderModeDto;
  camera_id: string;
  walkthrough_preset: CyclesWalkthroughPresetDto;
  walkthrough_duration_sec: number;
  walkthrough_fps: number;
  settings: CyclesRenderSettingsDto;
  exterior_plan?: Record<string, unknown> | null;
  has_attached_glb?: boolean;
  allow_unvalidated_draft?: boolean;
}

export interface CyclesSceneSpecDto {
  project_id: string;
  project_name: string;
  model_version: number;
  validation_valid: boolean;
  validation_issues: string[];
  mode: CyclesRenderModeDto;
  cameras: CyclesCameraPoseDto[];
  walkthrough: CyclesWalkthroughPlanDto | null;
  is_illustrative: true;
  illustrative_label: string;
}

export interface CyclesJobRecordDto {
  job_id: string;
  project_id: string;
  mode: CyclesRenderModeDto;
  status: "queued" | "running" | "completed" | "failed" | "cancelled";
  created_at: string;
  updated_at: string;
  completed_at: string | null;
  progress_pct: number;
  command_preview: string;
  log_tail: string;
  error_message: string | null;
  artifacts: string[];
  is_illustrative: true;
  illustrative_label: string;
}

export async function fetchCyclesStatus(): Promise<CyclesStatusDto> {
  const res = await fetch(`${API_BASE}/api/studio/cycles/status`);
  if (!res.ok) throw new Error(`Cycles status failed (${res.status})`);
  return (await res.json()) as CyclesStatusDto;
}

export async function planCyclesScene(req: CyclesRenderRequestDto): Promise<CyclesSceneSpecDto> {
  const res = await fetch(`${API_BASE}/api/studio/cycles/plan`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(req),
  });
  if (!res.ok) throw new Error(`Cycles plan failed (${res.status})`);
  return (await res.json()) as CyclesSceneSpecDto;
}

export async function downloadCyclesBundleZip(
  req: CyclesRenderRequestDto,
  glbBlob?: Blob | null,
): Promise<string> {
  const form = new FormData();
  form.append("request_json", JSON.stringify(req));
  if (glbBlob) form.append("model_glb", glbBlob, "model.glb");
  const res = await fetch(`${API_BASE}/api/studio/cycles/bundle`, {
    method: "POST",
    body: form,
  });
  if (!res.ok) {
    const raw = await res.text();
    throw new Error(`Bundle export failed (${res.status}): ${raw.slice(0, 220)}`);
  }
  const blob = await res.blob();
  const disp = res.headers.get("content-disposition") ?? "";
  const match = disp.match(/filename="?([^"]+)"?/i);
  const filename = match?.[1] ?? `${req.model.project.id}_cycles_${req.mode}.zip`;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
  return filename;
}

export async function startCyclesJob(
  req: CyclesRenderRequestDto,
  glbBlob?: Blob | null,
): Promise<CyclesJobRecordDto> {
  const form = new FormData();
  form.append("request_json", JSON.stringify(req));
  if (glbBlob) form.append("model_glb", glbBlob, "model.glb");
  const res = await fetch(`${API_BASE}/api/studio/cycles/jobs`, {
    method: "POST",
    body: form,
  });
  if (!res.ok) {
    const raw = await res.text();
    let msg = raw.slice(0, 240);
    try {
      const parsed = JSON.parse(raw) as { detail?: string | { message?: string } };
      if (typeof parsed.detail === "string") msg = parsed.detail;
      else if (parsed.detail?.message) msg = parsed.detail.message;
    } catch {
      /* keep raw */
    }
    throw new Error(msg);
  }
  return (await res.json()) as CyclesJobRecordDto;
}

export async function pollCyclesJob(jobId: string): Promise<CyclesJobRecordDto> {
  const res = await fetch(`${API_BASE}/api/studio/cycles/jobs/${encodeURIComponent(jobId)}`);
  if (!res.ok) throw new Error(`Job poll failed (${res.status})`);
  return (await res.json()) as CyclesJobRecordDto;
}

export async function cancelCyclesJob(jobId: string): Promise<CyclesJobRecordDto> {
  const res = await fetch(`${API_BASE}/api/studio/cycles/jobs/${encodeURIComponent(jobId)}`, {
    method: "DELETE",
  });
  if (!res.ok) throw new Error(`Cancel failed (${res.status})`);
  return (await res.json()) as CyclesJobRecordDto;
}

export function cyclesArtifactUrl(jobId: string, filename: string): string {
  return `${API_BASE}/api/studio/cycles/jobs/${encodeURIComponent(jobId)}/artifacts/${encodeURIComponent(filename)}`;
}
