/**
 * Offline procedural CanvasTexture generator for architectural interior & exterior materials.
 * Zero network requests, fast 256x256 repeatable textures for mid-range phones.
 */

import * as THREE from "three";
import type { ExteriorMaterialKeyDto, ParkingSurfaceDto, WallTextureDto } from "../lib/studioApi";

function makeCanvas(size = 256): { canvas: HTMLCanvasElement; ctx: CanvasRenderingContext2D } | null {
  if (typeof document === "undefined") return null;
  const canvas = document.createElement("canvas");
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  return { canvas, ctx };
}

function finalizeTexture(canvas: HTMLCanvasElement, rx = 2, ry = 1.5): THREE.CanvasTexture {
  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(rx, ry);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;
  return tex;
}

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

  return finalizeTexture(canvas, 2, 1.5);
}

export function makeExteriorTexture(
  kind: ExteriorMaterialKeyDto,
  baseHex: string,
): THREE.CanvasTexture | null {
  if (kind === "brick") return makeWallTexture("terracotta", baseHex);
  if (kind === "teak") return makeWallTexture("fluted_wood", baseHex);
  if (kind === "lime_plaster") return makeWallTexture("lime_plaster", baseHex);

  const c = makeCanvas(256);
  if (!c) return null;
  const { canvas, ctx } = c;
  const size = 256;
  ctx.fillStyle = baseHex;
  ctx.fillRect(0, 0, size, size);

  if (kind === "basalt") {
    // Ashlar dark architectural panels with crisp reveal joints
    for (let row = 0; row < 4; row++) {
      const y = row * 64;
      ctx.fillStyle = "rgba(18, 22, 26, 0.28)";
      ctx.fillRect(0, y, size, 2);
      const xOff = row % 2 === 0 ? 0 : 64;
      for (let x = xOff; x < size; x += 128) {
        ctx.fillRect(x, y, 2, 64);
      }
      ctx.fillStyle = "rgba(255, 255, 255, 0.04)";
      ctx.fillRect(4, y + 6, size - 8, 22);
    }
  } else if (kind === "sandstone") {
    // Stratified horizontal hand-dressed sandstone coursing
    for (let row = 0; row < 6; row++) {
      const y = Math.round((row * size) / 6);
      ctx.fillStyle = row % 2 === 0 ? "rgba(128, 72, 32, 0.14)" : "rgba(255, 232, 198, 0.11)";
      ctx.fillRect(0, y, size, Math.round(size / 6) - 2);
      ctx.fillStyle = "rgba(96, 62, 34, 0.22)";
      ctx.fillRect(0, y, size, 2);
    }
  } else {
    // Honed limestone large-format cladding
    for (let row = 0; row < 4; row++) {
      const y = row * 64;
      ctx.fillStyle = "rgba(125, 114, 96, 0.18)";
      ctx.fillRect(0, y, size, 2);
      ctx.fillRect(row % 2 === 0 ? 128 : 64, y, 2, 64);
      for (let i = 0; i < 6; i++) {
        ctx.fillStyle = i % 2 === 0 ? "rgba(255, 252, 245, 0.08)" : "rgba(130, 118, 96, 0.05)";
        ctx.fillRect(0, y + 8 + i * 9, size, 3);
      }
    }
  }

  return finalizeTexture(canvas, 3, 2);
}

export function makePaverTexture(
  surface: ParkingSurfaceDto,
  baseHex: string,
): THREE.CanvasTexture | null {
  const c = makeCanvas(256);
  if (!c) return null;
  const { canvas, ctx } = c;
  const size = 256;
  ctx.fillStyle = baseHex;
  ctx.fillRect(0, 0, size, size);

  if (surface === "permeable_grass") {
    ctx.fillStyle = "rgba(165, 165, 160, 0.55)";
    for (let y = 0; y < size; y += 32) {
      for (let x = 0; x < size; x += 32) {
        ctx.strokeStyle = "rgba(182, 180, 174, 0.72)";
        ctx.lineWidth = 6;
        ctx.strokeRect(x + 2, y + 2, 28, 28);
      }
    }
  } else if (surface === "granite_strip") {
    for (let y = 0; y < size; y += 42) {
      ctx.fillStyle = y % 84 === 0 ? "rgba(255,255,255,0.08)" : "rgba(0,0,0,0.12)";
      ctx.fillRect(0, y, size, 34);
      ctx.fillStyle = "rgba(20, 22, 24, 0.3)";
      ctx.fillRect(0, y + 34, size, 8);
    }
  } else if (surface === "concrete_grid") {
    ctx.strokeStyle = "rgba(45, 48, 52, 0.25)";
    ctx.lineWidth = 3;
    for (let i = 0; i <= size; i += 64) {
      ctx.beginPath();
      ctx.moveTo(i, 0);
      ctx.lineTo(i, size);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(0, i);
      ctx.lineTo(size, i);
      ctx.stroke();
    }
  } else {
    // Cobble paver
    for (let row = 0; row < 8; row++) {
      const off = row % 2 === 0 ? 0 : 16;
      for (let x = -off; x < size; x += 32) {
        ctx.fillStyle = (row + x) % 3 === 0 ? "rgba(255,248,236,0.1)" : "rgba(45,40,34,0.14)";
        ctx.fillRect(x + 2, row * 32 + 2, 28, 28);
      }
    }
  }
  return finalizeTexture(canvas, 3, 4);
}

export function makeJaliTexture(baseHex = "#b96846"): THREE.CanvasTexture | null {
  const c = makeCanvas(128);
  if (!c) return null;
  const { canvas, ctx } = c;
  ctx.fillStyle = baseHex;
  ctx.fillRect(0, 0, 128, 128);
  ctx.clearRect(0, 0, 128, 128);
  ctx.fillStyle = baseHex;
  // Crisp brick lattice perforations
  for (let y = 0; y < 128; y += 32) {
    ctx.fillRect(0, y, 128, 10);
  }
  for (let x = 0; x < 128; x += 32) {
    ctx.fillRect(x, 0, 10, 128);
  }
  for (let y = 16; y < 128; y += 32) {
    ctx.fillRect(0, y, 128, 4);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(3, 3);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;
  return tex;
}
