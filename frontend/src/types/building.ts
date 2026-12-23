/*
 * AUTO-GENERATED from backend/src/archmind/models/ (BuildingModel JSON Schema).
 * Do not edit manually. Regenerate with:
 *   .venv/bin/python -m archmind.models.export_schema
 *
 * Units: all lengths, thicknesses, heights, offsets, and 2D coordinates are
 * integer millimetres (mm) in the plot-local frame (+X east, +Y north).
 */
/** Door classification. */
export type DoorType = "main_entry" | "interior" | "sliding" | "double" | "bathroom" | "balcony";

/** Furniture and fixed fixture classification. */
export type FurnitureCategory = "bed" | "sofa" | "table" | "chair" | "wardrobe" | "desk" | "kitchen_counter" | "sink" | "toilet" | "shower" | "bathtub" | "appliance" | "storage" | "vehicle" | "other";

/** Side of the rectangular plot in the plot-local frame. */
export type PlotSide = "north" | "south" | "east" | "west";

/** Lifecycle review state for architect/engineer oversight. */
export type ReviewStatus = "draft" | "in_review" | "changes_requested" | "approved" | "superseded";

/** Standard residential room categories. */
export type RoomType = "living" | "dining" | "kitchen" | "bedroom" | "master_bedroom" | "bathroom" | "toilet" | "foyer" | "corridor" | "hallway" | "staircase" | "utility" | "balcony" | "parking" | "study" | "storage" | "puja" | "courtyard" | "other";

/** Staircase geometry classification. */
export type StairType = "straight" | "l_shaped" | "u_shaped" | "dog_leg" | "spiral";

/** Door opening direction. */
export type SwingDirection = "inward_left" | "inward_right" | "outward_left" | "outward_right" | "sliding" | "none";

/** Level of Vastu alignment requested by the family. */
export type VastuPreference = "strict" | "moderate" | "none" | "undecided";

/** Provenance status required on all bylaw and pricing references. */
export type VerificationStatus = "VERIFIED" | "UNVERIFIED";

/** Wall classification. */
export type WallKind = "exterior" | "interior" | "parapet" | "boundary";

/** Window classification. */
export type WindowType = "casement" | "sliding" | "fixed" | "ventilator" | "bay";

/** Door opening hosted on a wall, linking two rooms or a room and the exterior. */
export interface Door {
  /** Stable alphanumeric identifier (letters, digits, underscore, hyphen). */
  id: string;
  /** Stable alphanumeric identifier (letters, digits, underscore, hyphen). */
  wall_id: string;
  door_type: DoorType;
  /** Distance from wall.start along the wall axis to the start of the opening in mm. */
  offset_mm: number;
  /** Strictly positive dimension in integer millimetres (mm). */
  width_mm: number;
  /** Strictly positive dimension in integer millimetres (mm). */
  height_mm: number;
  swing?: SwingDirection;
  /** Room ID on one side of the door; null denotes the exterior. */
  from_room_id?: string | null;
  /** Room ID on the opposite side of the door; null denotes the exterior. */
  to_room_id?: string | null;
}

/** Single building storey containing its rooms, walls, openings, and furniture. */
export interface Floor {
  /** Stable alphanumeric identifier (letters, digits, underscore, hyphen). */
  id: string;
  /** 0 = ground floor, 1 = first floor. */
  index: number;
  name: string;
  /** Floor finish level relative to plot datum (0 mm). */
  elevation_mm: number;
  /** Strictly positive dimension in integer millimetres (mm). */
  floor_to_floor_height_mm: number;
  /** Strictly positive dimension in integer millimetres (mm). */
  slab_thickness_mm: number;
  /** Strictly positive dimension in integer millimetres (mm). */
  ceiling_height_mm: number;
  rooms?: Room[];
  walls?: Wall[];
  doors?: Door[];
  windows?: Window[];
  furniture?: Furniture[];
}

/** Furniture piece or fixed fixture placed inside a room (dimensions in mm). */
export interface Furniture {
  /** Stable alphanumeric identifier (letters, digits, underscore, hyphen). */
  id: string;
  /** Stable alphanumeric identifier (letters, digits, underscore, hyphen). */
  room_id: string;
  category: FurnitureCategory;
  label: string;
  /** Center point of the furniture footprint in mm. */
  position: Point2D;
  /** Local X extent before rotation in mm. */
  width_mm: number;
  /** Local Y extent before rotation in mm. */
  depth_mm: number;
  /** Vertical height above floor finish level in mm. */
  height_mm: number;
  /** Counter-clockwise rotation around position in degrees. */
  rotation_deg?: number;
}

/** Immutable revision metadata tracking how the building model evolved. */
export interface ModelVersion {
  version: number;
  parent_version?: number | null;
  created_at: string;
  author: string;
  summary: string;
  /** Structured edit command summaries or IDs applied to reach this version. */
  change_commands?: string[];
}

/** Rectangular site plot definition with road frontage and true north bearing. */
export interface Plot {
  /** Plot extent along the +X axis (west to east) in mm. */
  width_mm: number;
  /** Plot extent along the +Y axis (south to north) in mm. */
  depth_mm: number;
  /** Primary road-facing plot edge. */
  road_side: PlotSide;
  /** Additional road-facing edges (e.g., corner plots). */
  secondary_road_sides?: PlotSide[];
  /** Width of the primary abutting road in mm. */
  road_width_mm?: number | null;
  /** True North bearing in degrees clockwise from plot +Y axis (0 means +Y is North). */
  north_direction_deg: number;
  setbacks_mm: Setbacks;
  /** Optional explicit buildable envelope polygon in mm; defaults to plot minus setbacks. */
  buildable_polygon?: Point2D[] | null;
}

/** 2D point in integer millimetres inside the plot-local coordinate system. */
export interface Point2D {
  /** Coordinate in integer millimetres (mm). */
  x: number;
  /** Coordinate in integer millimetres (mm). */
  y: number;
}

/** Top-level project metadata and architect review lifecycle state. */
export interface Project {
  /** Stable alphanumeric identifier (letters, digits, underscore, hyphen). */
  id: string;
  name: string;
  description?: string | null;
  /** City/municipality bylaw jurisdiction; null if not yet selected. */
  jurisdiction?: string | null;
  client_name?: string | null;
  review_status?: ReviewStatus;
  created_at: string;
  updated_at: string;
}

/** Structured family needs (never raw geometry). */
export interface Requirements {
  family_size: number;
  /** Optional household composition note (e.g., '2 adults, 2 kids, 1 senior'). */
  family_profile?: string | null;
  /** v1 scope supports 1 or 2 floors. */
  max_floors: number;
  bedrooms: number;
  bathrooms: number;
  parking_spaces?: number;
  parking_notes?: string | null;
  accessible_ground_floor?: boolean;
  accessibility_notes?: string[];
  lifestyle_notes?: string[];
  architectural_style?: string | null;
  preferred_materials?: string[];
  vastu_preference?: VastuPreference | null;
  orientation_notes?: string[];
  room_program?: RoomRequirement[];
  /** Optional budget ceiling in whole major currency units (e.g., 5000000 for INR 50 lakh). */
  budget_limit?: number | null;
  /** ISO 4217 3-letter currency code (e.g., INR, USD). */
  budget_currency?: string | null;
  budget_note?: string | null;
  budget_source_ref?: SourceRef | null;
  notes?: string | null;
}

/** Single enclosed or semi-open space defined by a simple 2D polygon in mm. */
export interface Room {
  /** Stable alphanumeric identifier (letters, digits, underscore, hyphen). */
  id: string;
  name: string;
  room_type: RoomType;
  /** Ordered simple polygon vertices in mm (implicitly closed; do not repeat first point). */
  polygon: Point2D[];
  /** Optional room-specific clear height override; defaults to floor.ceiling_height_mm. */
  ceiling_height_mm?: number | null;
  /** True for open or semi-open spaces such as balconies, courtyards, or open carports. */
  is_exterior?: boolean;
  notes?: string | null;
}

/** Structured per-room requirement extracted from the family's brief. */
export interface RoomRequirement {
  room_type: RoomType;
  count?: number;
  preferred_floor?: number | null;
  min_area_mm2?: number | null;
  min_width_mm?: number | null;
  adjacent_to?: RoomType[];
  needs_exterior_wall?: boolean;
}

/** Plot boundary setbacks in mm, tied to an explicit source/verification record. */
export interface Setbacks {
  /** Setback inward from the north edge (y = plot.depth_mm). */
  north_mm: number;
  /** Setback inward from the south edge (y = 0). */
  south_mm: number;
  /** Setback inward from the east edge (x = plot.width_mm). */
  east_mm: number;
  /** Setback inward from the west edge (x = 0). */
  west_mm: number;
  source_ref: SourceRef;
}

/** Source citation and date for any rule, setback, or cost assumption. */
export interface SourceRef {
  status: VerificationStatus;
  /** Document/file citation, or explicit placeholder description when UNVERIFIED. */
  source: string;
  /** Effective or retrieval date (ISO YYYY-MM-DD) for the referenced data. */
  effective_date?: string | null;
  notes?: string | null;
}

/** Vertical circulation element connecting two floors. */
export interface Stair {
  /** Stable alphanumeric identifier (letters, digits, underscore, hyphen). */
  id: string;
  name: string;
  stair_type: StairType;
  /** 2D stair footprint polygon in mm (implicitly closed). */
  footprint: Point2D[];
  from_floor_index: number;
  to_floor_index: number;
  /** Stable alphanumeric identifier (letters, digits, underscore, hyphen). */
  from_room_id: string;
  /** Stable alphanumeric identifier (letters, digits, underscore, hyphen). */
  to_room_id: string;
  /** Strictly positive dimension in integer millimetres (mm). */
  width_mm: number;
  riser_count: number;
  /** Strictly positive dimension in integer millimetres (mm). */
  riser_height_mm: number;
  /** Strictly positive dimension in integer millimetres (mm). */
  tread_depth_mm: number;
  /** Non-negative dimension in integer millimetres (mm). */
  landing_depth_mm?: number;
}

/** Straight wall segment defined by its centerline, thickness, and height in mm. */
export interface Wall {
  /** Stable alphanumeric identifier (letters, digits, underscore, hyphen). */
  id: string;
  kind: WallKind;
  start: Point2D;
  end: Point2D;
  /** Strictly positive dimension in integer millimetres (mm). */
  thickness_mm: number;
  /** Strictly positive dimension in integer millimetres (mm). */
  height_mm: number;
  is_load_bearing?: boolean;
  /** Rooms bounded by this wall (may be empty for standalone parapet/boundary walls). */
  room_ids?: string[];
}

/** Window or ventilator opening hosted on a wall for a given room. */
export interface Window {
  /** Stable alphanumeric identifier (letters, digits, underscore, hyphen). */
  id: string;
  /** Stable alphanumeric identifier (letters, digits, underscore, hyphen). */
  wall_id: string;
  window_type: WindowType;
  /** Distance from wall.start along the wall axis to the start of the opening in mm. */
  offset_mm: number;
  /** Strictly positive dimension in integer millimetres (mm). */
  width_mm: number;
  /** Strictly positive dimension in integer millimetres (mm). */
  height_mm: number;
  /** Height from floor finish level to the bottom of the window opening in mm. */
  sill_height_mm: number;
  /** Stable alphanumeric identifier (letters, digits, underscore, hyphen). */
  room_id: string;
}

/** Root canonical building model (only source of truth for 2D, 3D, cost, and reports). */
export interface BuildingModel {
  schema_version?: "1.0.0";
  unit?: "mm";
  project: Project;
  plot: Plot;
  requirements: Requirements;
  floors: Floor[];
  stairs?: Stair[];
  versions: ModelVersion[];
}
