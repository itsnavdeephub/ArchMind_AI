/**
 * Exact unit conversions for residential plot measurements.
 * Internal canonical BuildingModel always stores integer millimetres (mm).
 */

export type PlotLengthUnit = "ft" | "m" | "yd" | "mm";

export const UNIT_TO_MM: Record<PlotLengthUnit, number> = {
  ft: 304.8,
  m: 1000,
  yd: 914.4,
  mm: 1,
};

export const UNIT_LABEL: Record<PlotLengthUnit, string> = {
  ft: "ft",
  m: "m",
  yd: "yd (gaj)",
  mm: "mm",
};

export function mmToUnit(mm: number, unit: PlotLengthUnit): number {
  return mm / UNIT_TO_MM[unit];
}

export function unitToMm(val: number, unit: PlotLengthUnit): number {
  return Math.round(val * UNIT_TO_MM[unit]);
}

export function formatLength(mm: number, unit: PlotLengthUnit): string {
  const v = mmToUnit(mm, unit);
  if (unit === "mm") return `${Math.round(v).toLocaleString("en-IN")} mm`;
  if (unit === "m") return `${v.toFixed(2)} m`;
  return `${v.toFixed(1)} ${unit === "yd" ? "yd" : "ft"}`;
}

export function formatMeters(meters: number, unit: PlotLengthUnit): string {
  return formatLength(meters * 1000, unit);
}

/** Great-circle Haversine distance between two WGS-84 points, returned in metres. */
export function haversineMeters(
  a: [number, number],
  b: [number, number],
): number {
  const R = 6_371_000;
  const toRad = (deg: number) => (deg * Math.PI) / 180;
  const dLat = toRad(b[0] - a[0]);
  const dLon = toRad(b[1] - a[1]);
  const lat1 = toRad(a[0]);
  const lat2 = toRad(b[0]);
  const h =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(lat1) * Math.cos(lat2) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(h)));
}

/**
 * Compute geodesic polygon area + rotated edge-aligned width/depth (works even for
 * diagonally oriented real-world streets and plots, not just N-S rectangles).
 */
export function measurePolygonMm(pts: Array<[number, number]>) {
  if (pts.length < 2) return null;
  const edgesM: number[] = [];
  for (let i = 0; i < pts.length - 1; i++) {
    edgesM.push(haversineMeters(pts[i], pts[i + 1]));
  }
  if (pts.length >= 3) {
    edgesM.push(haversineMeters(pts[pts.length - 1], pts[0]));
  }
  if (pts.length < 3) {
    return {
      edgesM,
      areaM2: 0,
      areaSqFt: 0,
      areaSqYd: 0,
      areaMarla: 0,
      widthMm: Math.max(3000, Math.round(edgesM[0] * 1000)),
      depthMm: 3000,
    };
  }

  const lat0 = pts.reduce((s, p) => s + p[0], 0) / pts.length;
  const lon0 = pts.reduce((s, p) => s + p[1], 0) / pts.length;
  const mPerDegLat = 111_320;
  const mPerDegLon = 111_320 * Math.cos((lat0 * Math.PI) / 180);
  const xy = pts.map(([la, lo]) => [(lo - lon0) * mPerDegLon, (la - lat0) * mPerDegLat]);

  // Shoelace area
  let area2 = 0;
  for (let i = 0; i < xy.length; i++) {
    const a = xy[i];
    const b = xy[(i + 1) % xy.length];
    area2 += a[0] * b[1] - b[0] * a[1];
  }
  const areaM2 = Math.abs(area2) / 2;

  // Align local axes to the first edge so diagonal street plots measure true frontage × depth!
  const ang = Math.atan2(xy[1][1] - xy[0][1], xy[1][0] - xy[0][0]);
  const cos = Math.cos(-ang);
  const sin = Math.sin(-ang);
  const rot = xy.map(([x, y]) => [x * cos - y * sin, x * sin + y * cos]);
  const us = rot.map((p) => p[0]);
  const vs = rot.map((p) => p[1]);
  const spanU = Math.max(...us) - Math.min(...us);
  const spanV = Math.max(...vs) - Math.min(...vs);

  const areaSqFt = areaM2 * 10.7639104;
  return {
    edgesM,
    areaM2,
    areaSqFt: Math.round(areaSqFt),
    areaSqYd: Math.round(areaSqFt / 9),
    areaMarla: Number((areaSqFt / 272.25).toFixed(2)),
    widthMm: Math.max(3000, Math.round(spanU * 1000)),
    depthMm: Math.max(3000, Math.round(spanV * 1000)),
  };
}

export function areaSummary(widthMm: number, depthMm: number) {
  const areaM2 = (widthMm * depthMm) / 1_000_000;
  const areaSqFt = areaM2 * 10.7639104;
  return {
    areaM2: Number(areaM2.toFixed(1)),
    areaSqFt: Math.round(areaSqFt),
    areaSqYd: Math.round(areaSqFt / 9),
    areaMarla: Number((areaSqFt / 272.25).toFixed(2)),
  };
}
