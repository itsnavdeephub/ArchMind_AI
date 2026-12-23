/**
 * Client-side quantity takeoff mirroring backend/src/archmind/cost/takeoff.py
 * so the Costs workspace displays exact quantities derived from the canonical BuildingModel
 * without inventing any prices. Blank or unverified rates remain UNVERIFIED / Pending.
 */

import type { BuildingModel } from "../types/building";
import { polygonAreaMm2 } from "./studioModels";

const MM_TO_M = 1e-3;
const MM2_TO_M2 = 1e-6;

export interface TakeoffLine {
  itemKey: string;
  label: string;
  quantity: number;
  unit: string;
  formula: string;
}

export interface ImportedRate {
  itemKey: string;
  label: string;
  unit: string;
  rateLow: number | null;
  rateExpected: number | null;
  rateHigh: number | null;
  currency: string;
  source: string;
  effectiveDate: string;
  status: "VERIFIED" | "UNVERIFIED";
  notes: string;
}

export function calculateTakeoff(model: BuildingModel): {
  lines: TakeoffLine[];
  assumptions: string[];
  enclosedAreaM2: number;
} {
  const sortedFloors = [...model.floors].sort((a, b) => a.index - b.index);
  const frameFactor = 0.35;
  const steelKgPerM3 = 85.0;
  const waistThickMm = 150;

  let floorSlabVolM3 = 0;
  let enclosedAllFloorsM2 = 0;
  let wallGrossAreaOneSideM2 = 0;
  let wallGrossVolM3 = 0;
  let openingAreaM2 = 0;
  let openingVolM3 = 0;
  let doorCount = 0;
  let windowCount = 0;

  for (const floor of sortedFloors) {
    const rooms = floor.rooms ?? [];
    const walls = floor.walls ?? [];
    const doors = floor.doors ?? [];
    const windows = floor.windows ?? [];

    const enclosedM2 = rooms
      .filter((r) => !r.is_exterior)
      .reduce((s, r) => s + polygonAreaMm2(r.polygon) * MM2_TO_M2, 0);
    enclosedAllFloorsM2 += enclosedM2;
    floorSlabVolM3 += enclosedM2 * (floor.slab_thickness_mm * MM_TO_M);

    const wallById = new Map(walls.map((w) => [w.id, w]));
    for (const wall of walls) {
      const lenM = Math.hypot(wall.end.x - wall.start.x, wall.end.y - wall.start.y) * MM_TO_M;
      const hM = wall.height_mm * MM_TO_M;
      const tM = wall.thickness_mm * MM_TO_M;
      wallGrossAreaOneSideM2 += lenM * hM;
      wallGrossVolM3 += lenM * tM * hM;
    }

    for (const d of doors) {
      const area = d.width_mm * MM_TO_M * (d.height_mm * MM_TO_M);
      doorCount += 1;
      openingAreaM2 += area;
      const wall = wallById.get(d.wall_id);
      if (wall) openingVolM3 += area * (wall.thickness_mm * MM_TO_M);
    }

    for (const w of windows) {
      const area = w.width_mm * MM_TO_M * (w.height_mm * MM_TO_M);
      windowCount += 1;
      openingAreaM2 += area;
      const wall = wallById.get(w.wall_id);
      if (wall) openingVolM3 += area * (wall.thickness_mm * MM_TO_M);
    }
  }

  const topFloor = sortedFloors[sortedFloors.length - 1];
  const topEnclosedM2 = (topFloor.rooms ?? [])
    .filter((r) => !r.is_exterior)
    .reduce((s, r) => s + polygonAreaMm2(r.polygon) * MM2_TO_M2, 0);
  const roofSlabVolM3 = topEnclosedM2 * (topFloor.slab_thickness_mm * MM_TO_M);

  let stairVolM3 = 0;
  for (const stair of model.stairs ?? []) {
    const stAreaM2 = polygonAreaMm2(stair.footprint) * MM2_TO_M2;
    stairVolM3 += stAreaM2 * ((waistThickMm + stair.riser_height_mm / 2) * MM_TO_M);
  }

  const baseSlab = floorSlabVolM3 + roofSlabVolM3;
  const totalConcrete = baseSlab + stairVolM3 + baseSlab * frameFactor;
  const steelKg = totalConcrete * steelKgPerM3;
  const masonryM3 = Math.max(0, wallGrossVolM3 - openingVolM3);
  const netWallBothFaces = Math.max(0, 2 * (wallGrossAreaOneSideM2 - openingAreaM2));
  const plasterM2 = netWallBothFaces + enclosedAllFloorsM2;
  const paintM2 = netWallBothFaces + enclosedAllFloorsM2;

  return {
    enclosedAreaM2: enclosedAllFloorsM2,
    lines: [
      {
        itemKey: "concrete",
        label: "Reinforced Concrete",
        quantity: Number(totalConcrete.toFixed(2)),
        unit: "m³",
        formula: "Floor + roof slabs + stairs + 35% frame/foundation thumb rule",
      },
      {
        itemKey: "steel",
        label: "Reinforcement Steel",
        quantity: Math.round(steelKg),
        unit: "kg",
        formula: "Concrete volume × 85 kg/m³ concept thumb rule",
      },
      {
        itemKey: "masonry",
        label: "Wall Masonry",
        quantity: Number(masonryM3.toFixed(2)),
        unit: "m³",
        formula: "Wall gross volume minus door and window openings",
      },
      {
        itemKey: "plaster",
        label: "Cement Plaster",
        quantity: Number(plasterM2.toFixed(1)),
        unit: "m²",
        formula: "2 × (wall area − openings) + enclosed ceilings",
      },
      {
        itemKey: "flooring",
        label: "Flooring",
        quantity: Number(enclosedAllFloorsM2.toFixed(1)),
        unit: "m²",
        formula: "Sum of enclosed room polygon areas",
      },
      {
        itemKey: "paint",
        label: "Wall & Ceiling Paint",
        quantity: Number(paintM2.toFixed(1)),
        unit: "m²",
        formula: "Net wall both faces + enclosed ceiling area",
      },
      {
        itemKey: "doors",
        label: "Doors (frame + shutter)",
        quantity: doorCount,
        unit: "count",
        formula: "count(floors[*].doors)",
      },
      {
        itemKey: "windows",
        label: "Windows & Ventilators",
        quantity: windowCount,
        unit: "count",
        formula: "count(floors[*].windows)",
      },
    ],
    assumptions: [
      "All quantities computed directly from canonical BuildingModel coordinates in integer mm.",
      "Frame/foundation concrete allowance (35%) and steel thumb rule (85 kg/m³) are concept-stage only; replace with structural engineer BBS.",
      "Rates default to UNVERIFIED — ArchMind never invents local market prices.",
      "Statutory fees, land purchase, electrical/plumbing BOQ, and loose furniture are excluded unless quoted separately.",
    ],
  };
}

function parseCsvLine(line: string): string[] {
  const out: string[] = [];
  let cur = "";
  let inQuotes = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (ch === '"') {
      if (inQuotes && line[i + 1] === '"') {
        cur += '"';
        i++;
      } else {
        inQuotes = !inQuotes;
      }
    } else if (ch === "," && !inQuotes) {
      out.push(cur.trim());
      cur = "";
    } else {
      cur += ch;
    }
  }
  out.push(cur.trim());
  return out;
}

const toNumOrNull = (val: string | undefined): number | null => {
  if (!val) return null;
  const n = Number(val.replace(/,/g, ""));
  return Number.isFinite(n) && n >= 0 ? n : null;
};

export function parseRatesCsv(csvText: string): Record<string, ImportedRate> {
  const lines = csvText
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean);
  if (lines.length < 2) return {};
  const headers = parseCsvLine(lines[0]).map((h) => h.toLowerCase());
  const idx = (name: string) => headers.indexOf(name);
  const result: Record<string, ImportedRate> = {};

  for (let i = 1; i < lines.length; i++) {
    const cols = parseCsvLine(lines[i]);
    const itemKey = cols[idx("item_key")] ?? "";
    if (!itemKey) continue;
    const rateLow = toNumOrNull(cols[idx("rate_low")]);
    const rateExpected = toNumOrNull(cols[idx("rate_expected")]);
    const rateHigh = toNumOrNull(cols[idx("rate_high")]);
    const rawStatus = (cols[idx("status")] ?? "UNVERIFIED").toUpperCase();
    const effectiveDate = cols[idx("effective_date")] ?? "";
    const isVerified =
      rawStatus === "VERIFIED" &&
      rateExpected !== null &&
      effectiveDate.length > 0;
    result[itemKey] = {
      itemKey,
      label: cols[idx("label")] ?? itemKey,
      unit: cols[idx("unit")] ?? "",
      rateLow,
      rateExpected,
      rateHigh,
      currency: cols[idx("currency")] || "INR",
      source: cols[idx("source")] || "Imported CSV",
      effectiveDate,
      status: isVerified ? "VERIFIED" : "UNVERIFIED",
      notes: cols[idx("notes")] ?? "",
    };
  }
  return result;
}
