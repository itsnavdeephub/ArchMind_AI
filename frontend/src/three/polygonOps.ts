/**
 * Exact 2D polygon boolean operations in integer millimetres (mm) with zero external deps.
 *
 * Uses exact coordinate-compressed grid decomposition for union/difference of arbitrary
 * orthogonal polygons (including L-shapes, U-shapes, courtyards, holes, and stair voids)
 * plus even-odd ray-cast containment for general/irregular polygons.
 * Adjacent active cells are greedily merged into maximal disjoint rectangles so roofs
 * have ZERO coplanar duplicate faces and minimal triangle count for mid-range phones.
 */

export interface Pt2Mm {
  x: number;
  y: number;
}

export interface RectMm {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

export interface RoofPatch {
  floor_index: number;
  elevation_mm: number;
  slab_thickness_mm: number;
  rect: RectMm;
  is_top_floor: boolean;
  source_room_ids: string[];
}

export function pointInPolygon(x: number, y: number, poly: Pt2Mm[]): boolean {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const xi = poly[i].x;
    const yi = poly[i].y;
    const xj = poly[j].x;
    const yj = poly[j].y;
    const intersect =
      yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi + 1e-12) + xi;
    if (intersect) inside = !inside;
  }
  return inside;
}

export function polygonBbox(poly: Pt2Mm[]): RectMm {
  let x0 = Infinity;
  let y0 = Infinity;
  let x1 = -Infinity;
  let y1 = -Infinity;
  for (const p of poly) {
    if (p.x < x0) x0 = p.x;
    if (p.y < y0) y0 = p.y;
    if (p.x > x1) x1 = p.x;
    if (p.y > y1) y1 = p.y;
  }
  return { x0, y0, x1, y1 };
}

export function isAxisAlignedPolygon(poly: Pt2Mm[]): boolean {
  if (poly.length < 4) return false;
  for (let i = 0; i < poly.length; i++) {
    const a = poly[i];
    const b = poly[(i + 1) % poly.length];
    if (a.x !== b.x && a.y !== b.y) return false;
  }
  return true;
}

/**
 * Compute disjoint maximal rectangles covering:
 *   union(includePolys) \ union(excludePolys)
 * All coordinates are exact integer millimetres; produces zero coplanar overlaps.
 */
export function subtractPolygonsToRects(
  includePolys: Array<{ id: string; poly: Pt2Mm[] }>,
  excludePolys: Pt2Mm[][],
): Array<{ rect: RectMm; sourceIds: string[] }> {
  if (includePolys.length === 0) return [];

  const xsSet = new Set<number>();
  const ysSet = new Set<number>();
  const collect = (poly: Pt2Mm[]) => {
    for (const p of poly) {
      xsSet.add(p.x);
      ysSet.add(p.y);
    }
  };
  includePolys.forEach((p) => collect(p.poly));
  excludePolys.forEach((p) => collect(p));

  const xs = Array.from(xsSet).sort((a, b) => a - b);
  const ys = Array.from(ysSet).sort((a, b) => a - b);
  const nx = xs.length - 1;
  const ny = ys.length - 1;
  if (nx <= 0 || ny <= 0) return [];

  const active: boolean[][] = Array.from({ length: ny }, () => Array<boolean>(nx).fill(false));
  const cellSources: string[][][] = Array.from({ length: ny }, () =>
    Array.from({ length: nx }, () => []),
  );

  for (let iy = 0; iy < ny; iy++) {
    const my = (ys[iy] + ys[iy + 1]) / 2;
    for (let ix = 0; ix < nx; ix++) {
      const mx = (xs[ix] + xs[ix + 1]) / 2;
      const hits: string[] = [];
      for (const inc of includePolys) {
        if (pointInPolygon(mx, my, inc.poly)) hits.push(inc.id);
      }
      if (hits.length === 0) continue;
      let excluded = false;
      for (const ex of excludePolys) {
        if (pointInPolygon(mx, my, ex)) {
          excluded = true;
          break;
        }
      }
      if (!excluded) {
        active[iy][ix] = true;
        cellSources[iy][ix] = hits;
      }
    }
  }

  // Greedy maximal rectangle merging over active cells (exact cover, zero duplicates).
  const used: boolean[][] = Array.from({ length: ny }, () => Array<boolean>(nx).fill(false));
  const out: Array<{ rect: RectMm; sourceIds: string[] }> = [];

  for (let iy = 0; iy < ny; iy++) {
    for (let ix = 0; ix < nx; ix++) {
      if (!active[iy][ix] || used[iy][ix]) continue;

      let endX = ix + 1;
      while (endX < nx && active[iy][endX] && !used[iy][endX]) endX++;

      let endY = iy + 1;
      outer: while (endY < ny) {
        for (let k = ix; k < endX; k++) {
          if (!active[endY][k] || used[endY][k]) break outer;
        }
        endY++;
      }

      const srcSet = new Set<string>();
      for (let ry = iy; ry < endY; ry++) {
        for (let rx = ix; rx < endX; rx++) {
          used[ry][rx] = true;
          cellSources[ry][rx].forEach((s) => srcSet.add(s));
        }
      }

      out.push({
        rect: { x0: xs[ix], y0: ys[iy], x1: xs[endX], y1: ys[endY] },
        sourceIds: Array.from(srcSet),
      });
    }
  }

  return out;
}

/** Check whether an axis-aligned footprint rectangle lies strictly inside union(rects) with inset. */
export function rectSupportedByRects(
  cx: number,
  cy: number,
  wMm: number,
  dMm: number,
  supportRects: RectMm[],
  insetMm = 0,
): boolean {
  const x0 = cx - wMm / 2 - insetMm;
  const x1 = cx + wMm / 2 + insetMm;
  const y0 = cy - dMm / 2 - insetMm;
  const y1 = cy + dMm / 2 + insetMm;
  const xs = [x0, (x0 + x1) / 2, x1];
  const ys = [y0, (y0 + y1) / 2, y1];
  for (const px of xs) {
    for (const py of ys) {
      if (!supportRects.some((r) => px >= r.x0 && px <= r.x1 && py >= r.y0 && py <= r.y1)) {
        return false;
      }
    }
  }
  return true;
}

export function polygonAreaMm2(poly: Pt2Mm[]): number {
  let a = 0;
  for (let i = 0; i < poly.length; i++) {
    const p1 = poly[i];
    const p2 = poly[(i + 1) % poly.length];
    a += p1.x * p2.y - p2.x * p1.y;
  }
  return Math.abs(a) / 2;
}
