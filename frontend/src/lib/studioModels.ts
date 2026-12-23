/**
 * Canonical sample BuildingModel catalog mapped to studio layout options A / B / C,
 * plus exact mm-based unit conversions and polygon helpers.
 */

import compact1bhk from "../../../fixtures/compact_1bhk_single_floor.json";
import family3bhk from "../../../fixtures/family_3bhk_two_floor.json";
import courtyardL from "../../../fixtures/courtyard_l_shape_two_floor.json";
import type { BuildingModel, Floor, Point2D, Room } from "../types/building";

export type OptionKey = "A" | "B" | "C";

export interface StudioModelOption {
  option: OptionKey;
  key: "courtyard" | "family" | "compact";
  title: string;
  subtitle: string;
  templateKey: "courtyard_l_shape" | "family_3bhk" | "compact_1bhk";
  model: BuildingModel;
}

export const STUDIO_OPTIONS: StudioModelOption[] = [
  {
    option: "A",
    key: "courtyard",
    title: "Courtyard House",
    subtitle: "2 storeys · L-shape courtyard · 15 × 18 m",
    templateKey: "courtyard_l_shape",
    model: courtyardL as BuildingModel,
  },
  {
    option: "B",
    key: "family",
    title: "Family 3BHK",
    subtitle: "2 storeys · East frontage · 12 × 15 m",
    templateKey: "family_3bhk",
    model: family3bhk as BuildingModel,
  },
  {
    option: "C",
    key: "compact",
    title: "Compact 1BHK",
    subtitle: "1 storey · Efficient core · 9 × 12 m",
    templateKey: "compact_1bhk",
    model: compact1bhk as BuildingModel,
  },
];

export function getOption(option: OptionKey): StudioModelOption {
  return STUDIO_OPTIONS.find((item) => item.option === option) ?? STUDIO_OPTIONS[0];
}

export const mmToM = (mm: number): string => (mm / 1000).toFixed(2);
export const mmToFt = (mm: number): string => (mm / 304.8).toFixed(1);
export const mm2ToSqFt = (mm2: number): number => (mm2 / 1_000_000) * 10.7639104;
export const mm2ToM2 = (mm2: number): number => mm2 / 1_000_000;

export function formatInrShort(amount: number | null): string {
  if (amount === null || !Number.isFinite(amount) || amount <= 0) return "Not set";
  if (amount >= 10_000_000) return `₹${(amount / 10_000_000).toFixed(2).replace(/\.00$/, "")} cr`;
  if (amount >= 100_000) return `₹${(amount / 100_000).toFixed(1).replace(/\.0$/, "")} lakh`;
  return `₹${Math.round(amount).toLocaleString("en-IN")}`;
}

export function polygonAreaMm2(poly: Point2D[]): number {
  let sum = 0;
  for (let i = 0; i < poly.length; i++) {
    const a = poly[i];
    const b = poly[(i + 1) % poly.length];
    sum += a.x * b.y - b.x * a.y;
  }
  return Math.abs(sum) / 2;
}

export function polygonCentroidMm(poly: Point2D[]): Point2D {
  if (poly.length === 0) return { x: 0, y: 0 };
  const x = poly.reduce((s, p) => s + p.x, 0) / poly.length;
  const y = poly.reduce((s, p) => s + p.y, 0) / poly.length;
  return { x, y };
}

export function polygonBoundsMm(poly: Point2D[]) {
  const xs = poly.map((p) => p.x);
  const ys = poly.map((p) => p.y);
  const minX = Math.min(...xs);
  const maxX = Math.max(...xs);
  const minY = Math.min(...ys);
  const maxY = Math.max(...ys);
  return { minX, maxX, minY, maxY, width: maxX - minX, height: maxY - minY };
}

export function countBedrooms(model: BuildingModel): number {
  return model.floors.reduce(
    (sum, f) =>
      sum + (f.rooms ?? []).filter((r) => r.room_type === "bedroom" || r.room_type === "master_bedroom").length,
    0,
  );
}

export function pickRoomByKind(floor: Floor, kind: "living" | "kitchen" | "bedroom"): Room | undefined {
  const rooms = floor.rooms ?? [];
  if (kind === "living") return rooms.find((r) => r.room_type === "living") ?? rooms[0];
  if (kind === "kitchen") return rooms.find((r) => r.room_type === "kitchen");
  return rooms.find((r) => r.room_type === "master_bedroom" || r.room_type === "bedroom");
}
