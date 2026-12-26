/**
 * Offline procedural PBR texture generator for interior & exterior architectural materials.
 * - Retains fast 256x256 canvas fallback for lightweight previews.
 * - Adds tileable 1K (1024x1024) base-colour (sRGB), normal (linear) and roughness (linear)
 *   maps for limestone, teak/timber, brick, basalt, sandstone, lime plaster, pavers & asphalt.
 * - Supports 2048px lazy generation strictly for presentation/still export mode.
 * Zero external network requests.
 */

import * as THREE from "three";
import type { ExteriorMaterialKeyDto, ParkingSurfaceDto, WallTextureDto } from "../lib/studioApi.ts";

export type PbrMaterialKind =
  | ExteriorMaterialKeyDto
  | "pavers"
  | "asphalt"
  | "timber";

export interface PbrTextureSet {
  map: THREE.CanvasTexture;
  normalMap: THREE.CanvasTexture | null;
  roughnessMap: THREE.CanvasTexture | null;
}

function makeCanvas(size: number): { canvas: HTMLCanvasElement; ctx: CanvasRenderingContext2D } | null {
  if (typeof document === "undefined") return null;
  const canvas = document.createElement("canvas");
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  return { canvas, ctx };
}

function finalizeTexture(
  canvas: HTMLCanvasElement,
  rx: number,
  ry: number,
  colorSpace: THREE.ColorSpace,
): THREE.CanvasTexture {
  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(rx, ry);
  tex.colorSpace = colorSpace;
  tex.anisotropy = 4;
  tex.needsUpdate = true;
  return tex;
}

/** Deterministic pseudo-random helper so texture joints repeat identically across sessions. */
function hash2(x: number, y: number): number {
  const s = Math.sin(x * 127.1 + y * 311.7) * 43758.5453123;
  return s - Math.floor(s);
}

/** Derive a Sobel tangent-space normal map canvas directly from a grayscale height canvas. */
function heightToNormalCanvas(heightCanvas: HTMLCanvasElement, strength = 1.6): HTMLCanvasElement | null {
  const size = heightCanvas.width;
  const hCtx = heightCanvas.getContext("2d");
  const out = makeCanvas(size);
  if (!hCtx || !out) return null;
  const src = hCtx.getImageData(0, 0, size, size).data;
  const dst = out.ctx.createImageData(size, size);

  const sample = (x: number, y: number) => {
    const wx = ((x % size) + size) % size;
    const wy = ((y % size) + size) % size;
    return src[(wy * size + wx) * 4] / 255;
  };

  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const dx = (sample(x + 1, y) - sample(x - 1, y)) * strength;
      const dy = (sample(x, y + 1) - sample(x, y - 1)) * strength;
      let nx = -dx;
      let ny = -dy;
      let nz = 1.0;
      const len = Math.hypot(nx, ny, nz) || 1;
      nx /= len;
      ny /= len;
      nz /= len;
      const idx = (y * size + x) * 4;
      dst.data[idx] = Math.round((nx * 0.5 + 0.5) * 255);
      dst.data[idx + 1] = Math.round((ny * 0.5 + 0.5) * 255);
      dst.data[idx + 2] = Math.round((nz * 0.5 + 0.5) * 255);
      dst.data[idx + 3] = 255;
    }
  }
  out.ctx.putImageData(dst, 0, 0);
  return out.canvas;
}

/** Generate a full tileable PBR texture trio (sRGB albedo, linear normal, linear roughness). */
export function makePbrSet(
  kind: PbrMaterialKind,
  baseHex: string,
  size = 1024,
): PbrTextureSet | null {
  const cAlb = makeCanvas(size);
  const cHgt = makeCanvas(size);
  const cRgh = makeCanvas(size);
  if (!cAlb || !cHgt || !cRgh) return null;

  const { canvas: alb, ctx: aCtx } = cAlb;
  const { canvas: hgt, ctx: hCtx } = cHgt;
  const { canvas: rgh, ctx: rCtx } = cRgh;

  aCtx.fillStyle = baseHex;
  aCtx.fillRect(0, 0, size, size);
  hCtx.fillStyle = "#b8b8b8";
  hCtx.fillRect(0, 0, size, size);
  const baseRough =
    kind === "timber" || kind === "teak" ? 165 : kind === "asphalt" ? 230 : 208;
  rCtx.fillStyle = `rgb(${baseRough},${baseRough},${baseRough})`;
  rCtx.fillRect(0, 0, size, size);

  const scale = size / 256;

  if (kind === "limestone" || kind === "sandstone") {
    const rows = kind === "sandstone" ? 6 : 4;
    const rh = size / rows;
    for (let r = 0; r < rows; r++) {
      const y = Math.round(r * rh);
      const cols = 2;
      const cw = size / cols;
      const off = r % 2 === 0 ? 0 : cw / 2;
      for (let c = -1; c <= cols; c++) {
        const x = Math.round(c * cw + off);
        const shade = (hash2(r, c) - 0.5) * 16;
        aCtx.fillStyle = shade > 0 ? `rgba(255,250,240,${shade / 160})` : `rgba(80,66,48,${-shade / 180})`;
        aCtx.fillRect(x, y, cw, rh);
        // Subtle horizontal bedding veins
        for (let v = 0; v < 5; v++) {
          const vy = y + Math.round(((v + 0.5) / 5) * rh);
          aCtx.fillStyle = v % 2 === 0 ? "rgba(110,95,72,0.06)" : "rgba(255,252,244,0.05)";
          aCtx.fillRect(x, vy, cw, Math.max(2, Math.round(2 * scale)));
        }
        // Mortar joint recess in albedo, height & roughness
        const jw = Math.max(2, Math.round(2 * scale));
        aCtx.fillStyle = "rgba(95,84,68,0.28)";
        aCtx.fillRect(x, y, cw, jw);
        aCtx.fillRect(x, y, jw, rh);
        hCtx.fillStyle = "#484848";
        hCtx.fillRect(x, y, cw, jw);
        hCtx.fillRect(x, y, jw, rh);
        rCtx.fillStyle = "#ececec";
        rCtx.fillRect(x, y, cw, jw);
        rCtx.fillRect(x, y, jw, rh);
      }
    }
  } else if (kind === "brick") {
    const rows = 8;
    const rh = size / rows;
    const bw = size / 4;
    const mw = Math.max(2, Math.round(2.5 * scale));
    for (let r = 0; r < rows; r++) {
      const y = r * rh;
      const off = r % 2 === 0 ? 0 : bw / 2;
      for (let c = -1; c <= 4; c++) {
        const x = c * bw + off;
        const delta = hash2(r * 3, c * 7);
        aCtx.fillStyle = delta > 0.6 ? "rgba(195,92,48,0.26)" : "rgba(118,52,26,0.22)";
        aCtx.fillRect(x + mw, y + mw, bw - mw * 2, rh - mw * 2);
        hCtx.fillStyle = "#dcdcdc";
        hCtx.fillRect(x + mw, y + mw, bw - mw * 2, rh - mw * 2);
        hCtx.fillStyle = "#3a3a3a";
        hCtx.fillRect(x, y, bw, mw);
        hCtx.fillRect(x, y, mw, rh);
        aCtx.fillStyle = "rgba(228,220,206,0.45)";
        aCtx.fillRect(x, y, bw, mw);
        aCtx.fillRect(x, y, mw, rh);
        rCtx.fillStyle = "#f2f2f2";
        rCtx.fillRect(x, y, bw, mw);
      }
    }
  } else if (kind === "timber" || kind === "teak") {
    const slats = kind === "teak" ? 16 : 8;
    const sw = size / slats;
    for (let i = 0; i < slats; i++) {
      const x = i * sw;
      const shade = (hash2(i, 1) - 0.5) * 0.16;
      aCtx.fillStyle = shade > 0 ? `rgba(255,225,185,${shade})` : `rgba(38,20,8,${-shade})`;
      aCtx.fillRect(x, 0, sw, size);
      for (let g = 0; g < 6; g++) {
        aCtx.fillStyle = g % 2 === 0 ? "rgba(55,28,10,0.08)" : "rgba(255,230,195,0.05)";
        aCtx.fillRect(x + ((g + 0.5) / 6) * sw, 0, Math.max(1, scale), size);
      }
      const gap = Math.max(2, Math.round(2 * scale));
      aCtx.fillStyle = "rgba(32,16,6,0.4)";
      aCtx.fillRect(x, 0, gap, size);
      hCtx.fillStyle = "#303030";
      hCtx.fillRect(x, 0, gap, size);
      rCtx.fillStyle = "#c8c8c8";
      rCtx.fillRect(x, 0, gap, size);
    }
  } else if (kind === "basalt") {
    const rows = 4;
    const rh = size / rows;
    for (let r = 0; r < rows; r++) {
      const y = r * rh;
      const xOff = r % 2 === 0 ? 0 : size / 4;
      for (let c = -1; c <= 2; c++) {
        const x = c * (size / 2) + xOff;
        const n = hash2(r, c) * 0.08;
        aCtx.fillStyle = `rgba(255,255,255,${n})`;
        aCtx.fillRect(x, y, size / 2, rh);
        const j = Math.max(2, Math.round(2 * scale));
        aCtx.fillStyle = "rgba(10,12,16,0.4)";
        aCtx.fillRect(x, y, size / 2, j);
        aCtx.fillRect(x, y, j, rh);
        hCtx.fillStyle = "#404040";
        hCtx.fillRect(x, y, size / 2, j);
        hCtx.fillRect(x, y, j, rh);
      }
    }
  } else if (kind === "pavers") {
    const rows = 8;
    const cols = 8;
    const bh = size / rows;
    const bw = size / cols;
    const j = Math.max(2, Math.round(2 * scale));
    for (let r = 0; r < rows; r++) {
      const off = r % 2 === 0 ? 0 : bw / 2;
      for (let c = -1; c <= cols; c++) {
        const x = c * bw + off;
        const y = r * bh;
        const tone = (hash2(r, c) - 0.5) * 0.14;
        aCtx.fillStyle = tone > 0 ? `rgba(255,252,246,${tone})` : `rgba(35,32,28,${-tone})`;
        aCtx.fillRect(x + j, y + j, bw - j * 2, bh - j * 2);
        hCtx.fillStyle = "#d0d0d0";
        hCtx.fillRect(x + j, y + j, bw - j * 2, bh - j * 2);
        hCtx.fillStyle = "#424242";
        hCtx.fillRect(x, y, bw, j);
        hCtx.fillRect(x, y, j, bh);
        aCtx.fillStyle = "rgba(50,46,40,0.34)";
        aCtx.fillRect(x, y, bw, j);
        aCtx.fillRect(x, y, j, bh);
      }
    }
  } else if (kind === "asphalt") {
    // Aggregate mineral speckle for realistic street surface
    const dots = Math.min(4500, size * 4);
    for (let i = 0; i < dots; i++) {
      const px = Math.floor(hash2(i, 3) * size);
      const py = Math.floor(hash2(i, 9) * size);
      const rad = Math.max(1, Math.round((hash2(i, 17) * 1.8) * (scale / 2)));
      const light = i % 3 === 0;
      aCtx.fillStyle = light ? "rgba(210,214,220,0.12)" : "rgba(18,20,24,0.22)";
      aCtx.fillRect(px, py, rad, rad);
      hCtx.fillStyle = light ? "#cfcfcf" : "#707070";
      hCtx.fillRect(px, py, rad, rad);
    }
  } else {
    // Lime plaster subtle troweled clouding
    for (let i = 0; i < 420; i++) {
      const rx = hash2(i, 2) * size;
      const ry = hash2(i, 5) * size;
      const rad = (10 + (i % 16)) * scale * 0.6;
      aCtx.fillStyle = i % 2 === 0 ? "rgba(120,110,96,0.035)" : "rgba(255,255,255,0.04)";
      aCtx.beginPath();
      aCtx.arc(rx, ry, rad, 0, Math.PI * 2);
      aCtx.fill();
    }
  }

  const normalCanvas = heightToNormalCanvas(hgt, kind === "asphalt" ? 1.2 : 1.9);
  return {
    map: finalizeTexture(alb, 1, 1, THREE.SRGBColorSpace),
    normalMap: normalCanvas ? finalizeTexture(normalCanvas, 1, 1, THREE.NoColorSpace) : null,
    roughnessMap: finalizeTexture(rgh, 1, 1, THREE.NoColorSpace),
  };
}

// --- Retained lightweight 256px canvas helpers (backwards compatible) ---

export function makeWallTexture(kind: WallTextureDto, baseHex: string): THREE.CanvasTexture | null {
  const c = makeCanvas(256);
  if (!c) return null;
  const { canvas, ctx } = c;
  const size = 256;
  ctx.fillStyle = baseHex;
  ctx.fillRect(0, 0, size, size);

  if (kind === "fluted_wood" || kind === "oak") {
    const slatW = kind === "fluted_wood" ? 16 : 32;
    for (let x = 0; x < size; x += slatW) {
      ctx.fillStyle = "rgba(65, 38, 16, 0.14)";
      ctx.fillRect(x, 0, kind === "fluted_wood" ? 4 : 2, size);
      ctx.fillStyle = "rgba(255, 240, 215, 0.08)";
      ctx.fillRect(x + (kind === "fluted_wood" ? 6 : 3), 0, 3, size);
    }
  } else if (kind === "terracotta") {
    const bw = 64;
    const bh = 32;
    for (let row = 0; row < size / bh; row++) {
      const off = row % 2 === 0 ? 0 : bw / 2;
      for (let x = -off; x < size; x += bw) {
        ctx.fillStyle = (row + x) % 3 === 0 ? "rgba(180, 95, 45, 0.25)" : "rgba(155, 76, 36, 0.18)";
        ctx.fillRect(x + 2, row * bh + 2, bw - 4, bh - 4);
      }
      ctx.fillStyle = "rgba(240, 232, 220, 0.3)";
      ctx.fillRect(0, row * bh, size, 2);
    }
  } else if (kind === "linen") {
    ctx.strokeStyle = "rgba(90, 82, 68, 0.09)";
    ctx.lineWidth = 1;
    for (let i = 0; i < size; i += 4) {
      ctx.beginPath();
      ctx.moveTo(i, 0);
      ctx.lineTo(i, size);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(0, i);
      ctx.lineTo(size, i);
      ctx.stroke();
    }
  } else if (kind === "travertine") {
    for (let y = 0; y < size; y += 6) {
      ctx.fillStyle = y % 12 === 0 ? "rgba(120, 108, 90, 0.11)" : "rgba(255, 252, 244, 0.1)";
      ctx.fillRect(0, y, size, 3);
    }
  } else {
    for (let i = 0; i < 420; i++) {
      const rx = (i * 73) % size;
      const ry = (i * 139) % size;
      const rad = 8 + (i % 14);
      ctx.fillStyle = i % 2 === 0 ? "rgba(120, 110, 96, 0.035)" : "rgba(255, 255, 255, 0.045)";
      ctx.beginPath();
      ctx.arc(rx, ry, rad, 0, Math.PI * 2);
      ctx.fill();
    }
  }
  return finalizeTexture(canvas, 2, 1.5, THREE.SRGBColorSpace);
}

export function makeExteriorTexture(
  kind: ExteriorMaterialKeyDto,
  baseHex: string,
): THREE.CanvasTexture | null {
  return makePbrSet(kind, baseHex, 256)?.map ?? null;
}

export function makePaverTexture(
  surface: ParkingSurfaceDto,
  baseHex: string,
): THREE.CanvasTexture | null {
  if (surface === "cobble_paver" || surface === "concrete_grid") {
    return makePbrSet("pavers", baseHex, 256)?.map ?? null;
  }
  const c = makeCanvas(256);
  if (!c) return null;
  const { canvas, ctx } = c;
  ctx.fillStyle = baseHex;
  ctx.fillRect(0, 0, 256, 256);
  if (surface === "permeable_grass") {
    ctx.strokeStyle = "rgba(182, 180, 174, 0.72)";
    ctx.lineWidth = 6;
    for (let y = 0; y < 256; y += 32) {
      for (let x = 0; x < 256; x += 32) {
        ctx.strokeRect(x + 2, y + 2, 28, 28);
      }
    }
  } else {
    for (let y = 0; y < 256; y += 42) {
      ctx.fillStyle = y % 84 === 0 ? "rgba(255,255,255,0.08)" : "rgba(0,0,0,0.12)";
      ctx.fillRect(0, y, 256, 34);
      ctx.fillStyle = "rgba(20,22,24,0.3)";
      ctx.fillRect(0, y + 34, 256, 8);
    }
  }
  return finalizeTexture(canvas, 3, 4, THREE.SRGBColorSpace);
}

export function makeJaliTexture(baseHex = "#b96846"): THREE.CanvasTexture | null {
  const c = makeCanvas(128);
  if (!c) return null;
  const { canvas, ctx } = c;
  ctx.clearRect(0, 0, 128, 128);
  ctx.fillStyle = baseHex;
  for (let y = 0; y < 128; y += 32) ctx.fillRect(0, y, 128, 10);
  for (let x = 0; x < 128; x += 32) ctx.fillRect(x, 0, 10, 128);
  for (let y = 16; y < 128; y += 32) ctx.fillRect(0, y, 128, 4);
  return finalizeTexture(canvas, 3, 3, THREE.SRGBColorSpace);
}
