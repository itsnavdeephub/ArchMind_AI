/**
 * Pure Three.js scene generator derived directly from the canonical BuildingModel JSON.
 *
 * Coordinate convention (right-handed, Y-up, 1 Three.js unit = 1 metre = 1000 mm):
 *   BuildingModel (x_mm east, y_mm north, z_mm up)
 *     -> Three.js (x_mm / 1000, z_mm / 1000, -y_mm / 1000)
 *
 * Performance choices for mid-range phones:
 * - Analytical wall panel splitting (no slow/heavy Boolean CSG).
 * - Shared MeshStandardMaterial pool (minimal GPU shader/state switches).
 * - Low-poly architectural massing (typically < 10k triangles for a 2-floor home).
 */

import * as THREE from "three";
import type { BuildingModel, Door, Floor, Furniture, Room, Stair, Wall, Window as WinModel } from "../types/building.ts";
import { subtractPolygonsToRects, type RoofPatch } from "./polygonOps.ts";

export const MM_TO_M = 0.001;

export interface Point3Mm {
  x: number;
  y: number;
  z: number;
}

export interface OpeningParityRecord {
  id: string;
  kind: "door" | "window";
  floor_index: number;
  wall_id: string;
  offset_mm: number;
  width_mm: number;
  height_mm: number;
  sill_height_mm: number;
  center_mm: Point3Mm;
  start_mm: { x: number; y: number };
  end_mm: { x: number; y: number };
  three_center_m: { x: number; y: number; z: number };
}

export interface SceneMetadata {
  project_id: string;
  floor_indices: number[];
  doors: OpeningParityRecord[];
  windows: OpeningParityRecord[];
  triangle_count: number;
  mesh_count: number;
  material_count: number;
  plot_bounds_m: { width: number; depth: number };
  building_height_m: number;
}

export interface BuiltBuildingScene {
  root: THREE.Group;
  roofGroup: THREE.Group;
  roofPatches: RoofPatch[];
  floorGroups: Map<number, THREE.Group>;
  materials: MaterialPool;
  metadata: SceneMetadata;
  dispose: () => void;
}

export function modelToThree(xMm: number, yMm: number, zMm: number): THREE.Vector3 {
  return new THREE.Vector3(xMm * MM_TO_M, zMm * MM_TO_M, -yMm * MM_TO_M);
}

interface WallOpening {
  s0: number;
  s1: number;
  z0: number;
  z1: number;
}

interface WallPanel {
  s0: number;
  s1: number;
  z0: number;
  z1: number;
}

/**
 * Split a wall rectangle [0..wallLen] x [0..wallH] around door/window openings
 * without CSG, yielding exact solid rectangular piers, sills, and headers.
 */
function splitWallPanels(wallLen: number, wallH: number, openings: WallOpening[]): WallPanel[] {
  if (openings.length === 0) {
    return [{ s0: 0, s1: wallLen, z0: 0, z1: wallH }];
  }

  const cuts = new Set<number>([0, wallLen]);
  for (const op of openings) {
    cuts.add(Math.max(0, Math.min(wallLen, op.s0)));
    cuts.add(Math.max(0, Math.min(wallLen, op.s1)));
  }
  const xs = Array.from(cuts).sort((a, b) => a - b);
  const panels: WallPanel[] = [];

  for (let i = 0; i < xs.length - 1; i++) {
    const s0 = xs[i];
    const s1 = xs[i + 1];
    if (s1 - s0 <= 0.5) continue;

    const mid = (s0 + s1) / 2;
    const blocking = openings
      .filter((op) => op.s0 <= mid && op.s1 >= mid)
      .sort((a, b) => a.z0 - b.z0);

    let cursorZ = 0;
    for (const op of blocking) {
      if (op.z0 > cursorZ + 0.5) {
        panels.push({ s0, s1, z0: cursorZ, z1: Math.min(op.z0, wallH) });
      }
      cursorZ = Math.max(cursorZ, op.z1);
    }
    if (cursorZ < wallH - 0.5) {
      panels.push({ s0, s1, z0: cursorZ, z1: wallH });
    }
  }
  return panels;
}

function createMaterialPool() {
  const pool = {
    plot: new THREE.MeshStandardMaterial({ color: 0xdfe4d8, roughness: 0.95, metalness: 0.0 }),
    road: new THREE.MeshStandardMaterial({ color: 0x4b5563, roughness: 0.92, metalness: 0.0 }),
    slab: new THREE.MeshStandardMaterial({ color: 0xc9c3b8, roughness: 0.88, metalness: 0.0 }), // slab edge / fascia
    plinth: new THREE.MeshStandardMaterial({ color: 0x4e555e, roughness: 0.82, metalness: 0.04 }), // honed charcoal basalt plinth
    floorLiving: new THREE.MeshStandardMaterial({ color: 0xe6dcc8, roughness: 0.72, metalness: 0.0 }),
    floorBedroom: new THREE.MeshStandardMaterial({ color: 0xd8c3a5, roughness: 0.76, metalness: 0.0 }),
    floorWet: new THREE.MeshStandardMaterial({ color: 0xcbd5df, roughness: 0.55, metalness: 0.05 }),
    floorExterior: new THREE.MeshStandardMaterial({ color: 0xc7ced4, roughness: 0.9, metalness: 0.0 }),
    wallExterior: new THREE.MeshStandardMaterial({ color: 0xe9e1d2, roughness: 0.82, metalness: 0.0, envMapIntensity: 0.95 }),
    wallInterior: new THREE.MeshStandardMaterial({ color: 0xe8e4dc, roughness: 0.88, metalness: 0.0 }),
    roof: new THREE.MeshStandardMaterial({ color: 0xc9c4ba, roughness: 0.88, metalness: 0.0 }),
    parapet: new THREE.MeshStandardMaterial({ color: 0xdcd3c3, roughness: 0.84, metalness: 0.0 }),
    coping: new THREE.MeshStandardMaterial({ color: 0xede6da, roughness: 0.72, metalness: 0.0 }),
    doorFrame: new THREE.MeshStandardMaterial({ color: 0x5c3a21, roughness: 0.72, metalness: 0.05 }),
    doorLeaf: new THREE.MeshStandardMaterial({ color: 0x7b4c24, roughness: 0.58, metalness: 0.05 }),
    windowFrame: new THREE.MeshStandardMaterial({ color: 0x262d34, roughness: 0.36, metalness: 0.45 }),
    glass: new THREE.MeshPhysicalMaterial({
      color: 0xaad4e4,
      roughness: 0.05,
      metalness: 0.06,
      ior: 1.52,
      reflectivity: 0.95,
      clearcoat: 1.0,
      clearcoatRoughness: 0.04,
      envMapIntensity: 1.9,
      transparent: true,
      opacity: 0.46,
      depthWrite: false,
    }),
    curtain: new THREE.MeshStandardMaterial({
      color: 0xebe4d6,
      roughness: 0.95,
      transparent: true,
      opacity: 0.62,
      side: THREE.DoubleSide,
    }),
    stair: new THREE.MeshStandardMaterial({ color: 0xbcb7ad, roughness: 0.82, metalness: 0.0 }),
    furnitureWood: new THREE.MeshStandardMaterial({ color: 0x8f6b4a, roughness: 0.75, metalness: 0.0 }),
    furnitureFabric: new THREE.MeshStandardMaterial({ color: 0x4f6d7a, roughness: 0.92, metalness: 0.0 }),
    furnitureWhite: new THREE.MeshStandardMaterial({ color: 0xf2f4f6, roughness: 0.35, metalness: 0.05 }),
    furnitureDark: new THREE.MeshStandardMaterial({ color: 0x334155, roughness: 0.55, metalness: 0.25 }),
    setbackLine: new THREE.LineBasicMaterial({ color: 0x9a5b0a }),
  };
  return pool;
}

export type MaterialPool = ReturnType<typeof createMaterialPool>;

function floorMaterialForRoom(room: Room, mats: MaterialPool): THREE.MeshStandardMaterial {
  if (room.is_exterior) return mats.floorExterior;
  switch (room.room_type) {
    case "bathroom":
    case "toilet":
    case "utility":
    case "kitchen":
      return mats.floorWet;
    case "bedroom":
    case "master_bedroom":
    case "study":
      return mats.floorBedroom;
    default:
      return mats.floorLiving;
  }
}

function makeRoomShape(room: Room): THREE.Shape {
  const shape = new THREE.Shape();
  room.polygon.forEach((pt, idx) => {
    const xm = pt.x * MM_TO_M;
    const ym = pt.y * MM_TO_M;
    if (idx === 0) shape.moveTo(xm, ym);
    else shape.lineTo(xm, ym);
  });
  shape.closePath();
  return shape;
}

function makeWallBasis(wall: Wall) {
  const dx = wall.end.x - wall.start.x;
  const dy = wall.end.y - wall.start.y;
  const lengthMm = Math.hypot(dx, dy);
  const ux = dx / lengthMm;
  const uy = dy / lengthMm;
  const yawRad = Math.atan2(uy, ux);
  return { lengthMm, ux, uy, yawRad };
}

function addWallBox(
  parent: THREE.Object3D,
  wall: Wall,
  ux: number,
  uy: number,
  yawRad: number,
  floorElevMm: number,
  s0: number,
  s1: number,
  z0: number,
  z1: number,
  thicknessMm: number,
  mat: THREE.Material,
  name: string,
  castShadow: boolean,
): THREE.Mesh {
  const len = s1 - s0;
  const h = z1 - z0;
  const geo = new THREE.BoxGeometry(len * MM_TO_M, h * MM_TO_M, thicknessMm * MM_TO_M);
  // World-space metre UVs so coursing joints continue seamlessly across piers, sills & headers!
  const uAttr = geo.attributes.uv;
  const posAttr = geo.attributes.position;
  const normAttr = geo.attributes.normal;
  const tileM = 2.0; // 1 texture tile = 2.0 m x 2.0 m real architectural scale
  for (let i = 0; i < uAttr.count; i++) {
    const nx = Math.abs(normAttr.getX(i));
    const ny = Math.abs(normAttr.getY(i));
    const lx = posAttr.getX(i);
    const ly = posAttr.getY(i);
    const lz = posAttr.getZ(i);
    const worldS = ((s0 + s1) / 2) * MM_TO_M + lx;
    const worldZ = (floorElevMm + (z0 + z1) / 2) * MM_TO_M + ly;
    if (ny > 0.5) {
      uAttr.setXY(i, worldS / tileM, lz / tileM);
    } else if (nx > 0.5) {
      uAttr.setXY(i, lz / tileM, worldZ / tileM);
    } else {
      uAttr.setXY(i, worldS / tileM, worldZ / tileM);
    }
  }
  uAttr.needsUpdate = true;

  const mesh = new THREE.Mesh(geo, mat);
  mesh.name = name;
  const sMid = (s0 + s1) / 2;
  const zMid = floorElevMm + (z0 + z1) / 2;
  mesh.position.copy(modelToThree(wall.start.x + ux * sMid, wall.start.y + uy * sMid, zMid));
  mesh.rotation.y = yawRad;
  mesh.castShadow = castShadow;
  mesh.receiveShadow = true;
  parent.add(mesh);
  return mesh;
}

function buildDoorMesh(
  parent: THREE.Object3D,
  door: Door,
  wall: Wall,
  floor: Floor,
  mats: MaterialPool,
): OpeningParityRecord {
  const { ux, uy, yawRad } = makeWallBasis(wall);
  const s0 = door.offset_mm;
  const s1 = door.offset_mm + door.width_mm;
  const sMid = (s0 + s1) / 2;
  const zMid = floor.elevation_mm + door.height_mm / 2;
  const centerMm: Point3Mm = {
    x: wall.start.x + ux * sMid,
    y: wall.start.y + uy * sMid,
    z: zMid,
  };
  const threeCenter = modelToThree(centerMm.x, centerMm.y, centerMm.z);

  const doorGroup = new THREE.Group();
  doorGroup.name = door.id;
  doorGroup.position.copy(threeCenter);
  doorGroup.rotation.y = yawRad;

  const wM = door.width_mm * MM_TO_M;
  const hM = door.height_mm * MM_TO_M;
  const frameT = Math.max(0.05, wall.thickness_mm * MM_TO_M + 0.012);
  const jambW = 0.045;

  // Frame (left jamb, right jamb, head)
  const leftJamb = new THREE.Mesh(new THREE.BoxGeometry(jambW, hM, frameT), mats.doorFrame);
  leftJamb.position.set(-wM / 2 + jambW / 2, 0, 0);
  const rightJamb = new THREE.Mesh(new THREE.BoxGeometry(jambW, hM, frameT), mats.doorFrame);
  rightJamb.position.set(wM / 2 - jambW / 2, 0, 0);
  const head = new THREE.Mesh(new THREE.BoxGeometry(wM, jambW, frameT), mats.doorFrame);
  head.position.set(0, hM / 2 - jambW / 2, 0);
  doorGroup.add(leftJamb, rightJamb, head);

  // Leaf panel (slightly ajar for swing doors so walkthrough & depth read clearly)
  if (door.swing !== "none") {
    const leafW = Math.max(0.2, wM - jambW * 2);
    const leafH = Math.max(0.5, hM - jambW);
    const leafT = 0.042;
    if (door.swing === "sliding") {
      const p1 = new THREE.Mesh(new THREE.BoxGeometry(leafW * 0.54, leafH, leafT * 0.7), mats.glass);
      p1.position.set(-leafW * 0.22, -jambW / 2, -0.02);
      const p2 = new THREE.Mesh(new THREE.BoxGeometry(leafW * 0.54, leafH, leafT * 0.7), mats.glass);
      p2.position.set(leafW * 0.22, -jambW / 2, 0.02);
      doorGroup.add(p1, p2);
    } else if (door.door_type === "double") {
      const halfLeaf = leafW / 2;
      const l1 = new THREE.Mesh(new THREE.BoxGeometry(halfLeaf, leafH, leafT), mats.doorLeaf);
      l1.position.set(-halfLeaf / 2, -jambW / 2, 0);
      const l2 = new THREE.Mesh(new THREE.BoxGeometry(halfLeaf, leafH, leafT), mats.doorLeaf);
      l2.position.set(halfLeaf / 2, -jambW / 2, 0);
      doorGroup.add(l1, l2);
    } else {
      const pivot = new THREE.Group();
      const hingeLeft = door.swing === "inward_left" || door.swing === "outward_left";
      const inward = door.swing === "inward_left" || door.swing === "inward_right";
      pivot.position.set(hingeLeft ? -wM / 2 + jambW : wM / 2 - jambW, -jambW / 2, 0);
      const leaf = new THREE.Mesh(new THREE.BoxGeometry(leafW, leafH, leafT), mats.doorLeaf);
      leaf.position.set(hingeLeft ? leafW / 2 : -leafW / 2, 0, 0);
      leaf.castShadow = true;
      pivot.add(leaf);
      const ajar = 0.35; // ~20 deg ajar
      pivot.rotation.y = (hingeLeft ? 1 : -1) * (inward ? 1 : -1) * ajar;
      doorGroup.add(pivot);
    }
  }

  doorGroup.userData = {
    kind: "door",
    id: door.id,
    floor_index: floor.index,
    wall_id: door.wall_id,
    offset_mm: door.offset_mm,
    width_mm: door.width_mm,
    height_mm: door.height_mm,
    center_mm: centerMm,
  };
  parent.add(doorGroup);

  return {
    id: door.id,
    kind: "door",
    floor_index: floor.index,
    wall_id: door.wall_id,
    offset_mm: door.offset_mm,
    width_mm: door.width_mm,
    height_mm: door.height_mm,
    sill_height_mm: 0,
    center_mm: centerMm,
    start_mm: { x: wall.start.x + ux * s0, y: wall.start.y + uy * s0 },
    end_mm: { x: wall.start.x + ux * s1, y: wall.start.y + uy * s1 },
    three_center_m: { x: threeCenter.x, y: threeCenter.y, z: threeCenter.z },
  };
}

function buildWindowMesh(
  parent: THREE.Object3D,
  win: WinModel,
  wall: Wall,
  floor: Floor,
  mats: MaterialPool,
): OpeningParityRecord {
  const { ux, uy, yawRad } = makeWallBasis(wall);
  const s0 = win.offset_mm;
  const s1 = win.offset_mm + win.width_mm;
  const sMid = (s0 + s1) / 2;
  const zMid = floor.elevation_mm + win.sill_height_mm + win.height_mm / 2;
  const centerMm: Point3Mm = {
    x: wall.start.x + ux * sMid,
    y: wall.start.y + uy * sMid,
    z: zMid,
  };
  const threeCenter = modelToThree(centerMm.x, centerMm.y, centerMm.z);

  const winGroup = new THREE.Group();
  winGroup.name = win.id;
  winGroup.position.copy(threeCenter);
  winGroup.rotation.y = yawRad;

  const wM = win.width_mm * MM_TO_M;
  const hM = win.height_mm * MM_TO_M;
  const dM = Math.max(0.06, wall.thickness_mm * MM_TO_M + 0.014);
  const bar = 0.04;

  const top = new THREE.Mesh(new THREE.BoxGeometry(wM, bar, dM), mats.windowFrame);
  top.position.set(0, hM / 2 - bar / 2, 0);
  const bottom = new THREE.Mesh(new THREE.BoxGeometry(wM, bar, dM), mats.windowFrame);
  bottom.position.set(0, -hM / 2 + bar / 2, 0);
  const left = new THREE.Mesh(new THREE.BoxGeometry(bar, hM, dM), mats.windowFrame);
  left.position.set(-wM / 2 + bar / 2, 0, 0);
  const right = new THREE.Mesh(new THREE.BoxGeometry(bar, hM, dM), mats.windowFrame);
  right.position.set(wM / 2 - bar / 2, 0, 0);
  const mullion = new THREE.Mesh(new THREE.BoxGeometry(bar * 0.65, hM - bar * 2, dM * 0.5), mats.windowFrame);
  // Recessed glazing + perimeter reveal surround + transom bar + projecting stone sill + pleated curtains!
  const pane = new THREE.Mesh(
    new THREE.BoxGeometry(Math.max(0.1, wM - bar * 2), Math.max(0.1, hM - bar * 2), 0.02),
    mats.glass,
  );
  pane.position.z = -0.055;
  const sill = new THREE.Mesh(
    new THREE.BoxGeometry(wM + 0.12, 0.055, dM + 0.12),
    mats.coping,
  );
  sill.position.set(0, -hM / 2 + 0.005, 0.035);
  sill.castShadow = true;
  // Architectural projecting head brow / reveal trim (zero opening drift!)
  const brow = new THREE.Mesh(
    new THREE.BoxGeometry(wM + 0.10, 0.05, 0.075),
    mats.coping,
  );
  brow.position.set(0, hM / 2 + 0.015, dM * 0.5 + 0.025);
  brow.castShadow = true;
  winGroup.add(top, bottom, left, right, mullion, pane, sill, brow);
  if (hM >= 1.35) {
    const transom = new THREE.Mesh(
      new THREE.BoxGeometry(Math.max(0.1, wM - bar * 2), bar * 0.65, dM * 0.45),
      mats.windowFrame,
    );
    transom.position.set(0, hM * 0.18, 0);
    winGroup.add(transom);
  }
  const curtainW = Math.max(0.08, (wM - bar * 2) * 0.2);
  for (const sideSign of [-1, 1]) {
    const cStrip = new THREE.Mesh(
      new THREE.PlaneGeometry(curtainW, Math.max(0.1, hM - bar * 2)),
      mats.curtain,
    );
    cStrip.position.set(sideSign * (wM / 2 - bar - curtainW / 2), 0, -0.085);
    cStrip.rotation.y = sideSign * 0.14; // subtle angled fold for depth
    winGroup.add(cStrip);
  }

  winGroup.userData = {
    kind: "window",
    id: win.id,
    floor_index: floor.index,
    wall_id: win.wall_id,
    offset_mm: win.offset_mm,
    width_mm: win.width_mm,
    height_mm: win.height_mm,
    sill_height_mm: win.sill_height_mm,
    center_mm: centerMm,
  };
  parent.add(winGroup);

  return {
    id: win.id,
    kind: "window",
    floor_index: floor.index,
    wall_id: win.wall_id,
    offset_mm: win.offset_mm,
    width_mm: win.width_mm,
    height_mm: win.height_mm,
    sill_height_mm: win.sill_height_mm,
    center_mm: centerMm,
    start_mm: { x: wall.start.x + ux * s0, y: wall.start.y + uy * s0 },
    end_mm: { x: wall.start.x + ux * s1, y: wall.start.y + uy * s1 },
    three_center_m: { x: threeCenter.x, y: threeCenter.y, z: threeCenter.z },
  };
}

function buildStairGroup(stair: Stair, model: BuildingModel, mats: MaterialPool): THREE.Group {
  const g = new THREE.Group();
  g.name = stair.id;
  const fromFloor = model.floors.find((f) => f.index === stair.from_floor_index);
  const toFloor = model.floors.find((f) => f.index === stair.to_floor_index);
  const baseElevMm = fromFloor?.elevation_mm ?? 0;
  const topElevMm = toFloor?.elevation_mm ?? baseElevMm + stair.riser_count * stair.riser_height_mm;
  const totalRiseMm = Math.max(200, topElevMm - baseElevMm);
  const risers = Math.max(2, stair.riser_count);
  const riseMm = totalRiseMm / risers;

  const xs = stair.footprint.map((p) => p.x);
  const ys = stair.footprint.map((p) => p.y);
  const x0 = Math.min(...xs);
  const x1 = Math.max(...xs);
  const y0 = Math.min(...ys);
  const y1 = Math.max(...ys);
  const wMm = x1 - x0;
  const dMm = y1 - y0;
  const longAlongX = wMm >= dMm;

  // Real dog-leg / U-shaped multi-flight staircase with two parallel flights & mid-level landing!
  if ((stair.stair_type === "dog_leg" || stair.stair_type === "u_shaped") && risers >= 4) {
    const landingMm = Math.min(stair.landing_depth_mm || 950, (longAlongX ? wMm : dMm) * 0.42);
    const flightLenMm = Math.max(600, (longAlongX ? wMm : dMm) - landingMm);
    const gapMm = Math.min(180, (longAlongX ? dMm : wMm) * 0.08);
    const laneThickMm = Math.max(400, ((longAlongX ? dMm : wMm) - gapMm) / 2);
    const halfRisers = Math.ceil(risers / 2);
    const upperRisers = risers - halfRisers;
    const midElevMm = baseElevMm + halfRisers * riseMm;
    const slabThickMm = 150;

    // Flight 1 (ascending from start toward mid-landing)
    for (let i = 0; i < halfRisers; i++) {
      const stepH = (i + 1) * riseMm;
      const tread = flightLenMm / halfRisers;
      const box = longAlongX
        ? new THREE.BoxGeometry(tread * MM_TO_M, stepH * MM_TO_M, laneThickMm * MM_TO_M)
        : new THREE.BoxGeometry(laneThickMm * MM_TO_M, stepH * MM_TO_M, tread * MM_TO_M);
      const mesh = new THREE.Mesh(box, mats.stair);
      const cx = longAlongX ? x0 + (i + 0.5) * tread : x0 + laneThickMm / 2;
      const cy = longAlongX ? y0 + laneThickMm / 2 : y0 + (i + 0.5) * tread;
      mesh.position.copy(modelToThree(cx, cy, baseElevMm + stepH / 2));
      mesh.castShadow = true;
      mesh.receiveShadow = true;
      g.add(mesh);
    }

    // Mid-level half landing slab spanning both flights
    const lBox = longAlongX
      ? new THREE.BoxGeometry(landingMm * MM_TO_M, slabThickMm * MM_TO_M, dMm * MM_TO_M)
      : new THREE.BoxGeometry(wMm * MM_TO_M, slabThickMm * MM_TO_M, landingMm * MM_TO_M);
    const landing = new THREE.Mesh(lBox, mats.stair);
    const lcx = longAlongX ? x1 - landingMm / 2 : (x0 + x1) / 2;
    const lcy = longAlongX ? (y0 + y1) / 2 : y1 - landingMm / 2;
    landing.position.copy(modelToThree(lcx, lcy, midElevMm - slabThickMm / 2));
    landing.castShadow = true;
    landing.receiveShadow = true;
    g.add(landing);

    // Flight 2 (returning side-by-side from mid-landing up to upper floor)
    for (let i = 0; i < upperRisers; i++) {
      const tread = flightLenMm / Math.max(1, upperRisers);
      const stepTopMm = midElevMm + (i + 1) * riseMm;
      const stepH = Math.max(120, stepTopMm - midElevMm + slabThickMm);
      const box = longAlongX
        ? new THREE.BoxGeometry(tread * MM_TO_M, stepH * MM_TO_M, laneThickMm * MM_TO_M)
        : new THREE.BoxGeometry(laneThickMm * MM_TO_M, stepH * MM_TO_M, tread * MM_TO_M);
      const mesh = new THREE.Mesh(box, mats.stair);
      const cx = longAlongX ? x1 - landingMm - (i + 0.5) * tread : x1 - laneThickMm / 2;
      const cy = longAlongX ? y1 - laneThickMm / 2 : y1 - landingMm - (i + 0.5) * tread;
      mesh.position.copy(modelToThree(cx, cy, stepTopMm - stepH / 2));
      mesh.castShadow = true;
      mesh.receiveShadow = true;
      g.add(mesh);
    }
    return g;
  }

  // L-shaped staircase: lower leg + corner landing + perpendicular upper leg
  if (stair.stair_type === "l_shaped" && risers >= 4) {
    const landingMm = Math.min(wMm, dMm) * 0.45;
    const halfRisers = Math.ceil(risers / 2);
    const upperRisers = risers - halfRisers;
    const midElevMm = baseElevMm + halfRisers * riseMm;
    const f1Len = Math.max(400, wMm - landingMm);
    for (let i = 0; i < halfRisers; i++) {
      const tread = f1Len / halfRisers;
      const stepH = (i + 1) * riseMm;
      const mesh = new THREE.Mesh(new THREE.BoxGeometry(tread * MM_TO_M, stepH * MM_TO_M, landingMm * MM_TO_M), mats.stair);
      mesh.position.copy(modelToThree(x0 + (i + 0.5) * tread, y0 + landingMm / 2, baseElevMm + stepH / 2));
      mesh.castShadow = true;
      g.add(mesh);
    }
    const landing = new THREE.Mesh(new THREE.BoxGeometry(landingMm * MM_TO_M, 0.16, landingMm * MM_TO_M), mats.stair);
    landing.position.copy(modelToThree(x1 - landingMm / 2, y0 + landingMm / 2, midElevMm - 80));
    g.add(landing);
    const f2Len = Math.max(400, dMm - landingMm);
    for (let i = 0; i < upperRisers; i++) {
      const tread = f2Len / Math.max(1, upperRisers);
      const stepTop = midElevMm + (i + 1) * riseMm;
      const mesh = new THREE.Mesh(new THREE.BoxGeometry(landingMm * MM_TO_M, (i + 1) * riseMm * MM_TO_M + 0.16, tread * MM_TO_M), mats.stair);
      mesh.position.copy(modelToThree(x1 - landingMm / 2, y0 + landingMm + (i + 0.5) * tread, stepTop - ((i + 1) * riseMm + 160) / 2));
      mesh.castShadow = true;
      g.add(mesh);
    }
    return g;
  }

  // Straight staircase fallback
  for (let i = 0; i < risers; i++) {
    const stepH = (i + 1) * riseMm * MM_TO_M;
    const stepW = longAlongX ? (wMm / risers) * MM_TO_M : wMm * MM_TO_M;
    const stepD = longAlongX ? dMm * MM_TO_M : (dMm / risers) * MM_TO_M;
    const stepMesh = new THREE.Mesh(new THREE.BoxGeometry(stepW, stepH, stepD), mats.stair);
    const cxMm = longAlongX ? x0 + ((i + 0.5) * wMm) / risers : (x0 + x1) / 2;
    const cyMm = longAlongX ? (y0 + y1) / 2 : y0 + ((i + 0.5) * dMm) / risers;
    stepMesh.position.copy(modelToThree(cxMm, cyMm, baseElevMm + (stepH / MM_TO_M) / 2));
    stepMesh.castShadow = true;
    stepMesh.receiveShadow = true;
    g.add(stepMesh);
  }
  return g;
}

function buildFurnitureGroup(fu: Furniture, floorElevMm: number, mats: MaterialPool): THREE.Group {
  const g = new THREE.Group();
  g.name = fu.id;
  const w = fu.width_mm * MM_TO_M;
  const d = fu.depth_mm * MM_TO_M;
  const h = fu.height_mm * MM_TO_M;

  g.position.copy(modelToThree(fu.position.x, fu.position.y, floorElevMm));
  // CCW in model (x, y) equals +rotation.y in right-handed (x, z, -y) frame.
  g.rotation.y = (fu.rotation_deg ?? 0) * (Math.PI / 180);

  if (fu.category === "bed") {
    const base = new THREE.Mesh(new THREE.BoxGeometry(w, h * 0.45, d), mats.furnitureWood);
    base.position.y = h * 0.225;
    const mattress = new THREE.Mesh(new THREE.BoxGeometry(w * 0.94, h * 0.42, d * 0.92), mats.furnitureWhite);
    mattress.position.y = h * 0.62;
    const headboard = new THREE.Mesh(new THREE.BoxGeometry(w, h * 1.45, 0.08), mats.furnitureWood);
    headboard.position.set(0, h * 0.725, -d / 2 + 0.04);
    g.add(base, mattress, headboard);
  } else if (fu.category === "sofa") {
    const seat = new THREE.Mesh(new THREE.BoxGeometry(w, h * 0.48, d), mats.furnitureFabric);
    seat.position.y = h * 0.24;
    const back = new THREE.Mesh(new THREE.BoxGeometry(w, h * 0.52, d * 0.24), mats.furnitureFabric);
    back.position.set(0, h * 0.74, -d * 0.38);
    g.add(seat, back);
  } else if (fu.category === "table" || fu.category === "desk") {
    const top = new THREE.Mesh(new THREE.BoxGeometry(w, 0.06, d), mats.furnitureWood);
    top.position.y = h - 0.03;
    const legGeo = new THREE.BoxGeometry(0.06, h - 0.06, 0.06);
    for (const sx of [-1, 1]) {
      for (const sz of [-1, 1]) {
        const leg = new THREE.Mesh(legGeo, mats.furnitureDark);
        leg.position.set(sx * (w / 2 - 0.08), (h - 0.06) / 2, sz * (d / 2 - 0.08));
        g.add(leg);
      }
    }
    g.add(top);
  } else if (fu.category === "vehicle") {
    const body = new THREE.Mesh(new THREE.BoxGeometry(w, h * 0.48, d), mats.furnitureDark);
    body.position.y = h * 0.32;
    const cabin = new THREE.Mesh(new THREE.BoxGeometry(w * 0.84, h * 0.38, d * 0.55), mats.glass);
    cabin.position.set(0, h * 0.74, -d * 0.05);
    g.add(body, cabin);
  } else if (fu.category === "toilet" || fu.category === "sink") {
    const body = new THREE.Mesh(new THREE.BoxGeometry(w, h * 0.65, d), mats.furnitureWhite);
    body.position.y = h * 0.325;
    g.add(body);
  } else {
    const boxMat =
      fu.category === "kitchen_counter" || fu.category === "appliance"
        ? mats.furnitureWhite
        : mats.furnitureWood;
    const box = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), boxMat);
    box.position.y = h / 2;
    g.add(box);
  }

  g.traverse((obj) => {
    if (obj instanceof THREE.Mesh) {
      obj.castShadow = true;
      obj.receiveShadow = true;
    }
  });
  return g;
}

export function buildBuildingScene(model: BuildingModel): BuiltBuildingScene {
  const mats = createMaterialPool();
  const root = new THREE.Group();
  root.name = `building_${model.project.id}`;

  const floorGroups = new Map<number, THREE.Group>();
  const doorRecords: OpeningParityRecord[] = [];
  const winRecords: OpeningParityRecord[] = [];

  // 1. Plot ground plane + road edge + setback outline
  const plotW = model.plot.width_mm * MM_TO_M;
  const plotD = model.plot.depth_mm * MM_TO_M;
  const plotMesh = new THREE.Mesh(new THREE.BoxGeometry(plotW, 0.08, plotD), mats.plot);
  plotMesh.name = "plot_ground";
  plotMesh.position.copy(modelToThree(model.plot.width_mm / 2, model.plot.depth_mm / 2, -40));
  plotMesh.receiveShadow = true;
  root.add(plotMesh);

  // Road strip along primary and secondary road sides
  const roadSides = [model.plot.road_side, ...(model.plot.secondary_road_sides ?? [])];
  const roadDepthM = 2.6;
  for (const side of roadSides) {
    let rw = plotW;
    let rd = roadDepthM;
    let rxMm = model.plot.width_mm / 2;
    let ryMm = -roadDepthM * 500;
    if (side === "north") {
      ryMm = model.plot.depth_mm + roadDepthM * 500;
    } else if (side === "east") {
      rw = roadDepthM;
      rd = plotD;
      rxMm = model.plot.width_mm + roadDepthM * 500;
      ryMm = model.plot.depth_mm / 2;
    } else if (side === "west") {
      rw = roadDepthM;
      rd = plotD;
      rxMm = -roadDepthM * 500;
      ryMm = model.plot.depth_mm / 2;
    }
    const roadMesh = new THREE.Mesh(new THREE.BoxGeometry(rw, 0.04, rd), mats.road);
    roadMesh.position.copy(modelToThree(rxMm, ryMm, -20));
    roadMesh.receiveShadow = true;
    root.add(roadMesh);
  }

  // Buildable setback line
  const sb = model.plot.setbacks_mm;
  const sbPts = model.plot.buildable_polygon
    ? model.plot.buildable_polygon.map((p) => modelToThree(p.x, p.y, 12))
    : [
        modelToThree(sb.west_mm, sb.south_mm, 12),
        modelToThree(model.plot.width_mm - sb.east_mm, sb.south_mm, 12),
        modelToThree(model.plot.width_mm - sb.east_mm, model.plot.depth_mm - sb.north_mm, 12),
        modelToThree(sb.west_mm, model.plot.depth_mm - sb.north_mm, 12),
      ];
  sbPts.push(sbPts[0].clone());
  root.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(sbPts), mats.setbackLine));

  // 2. Floors (slabs, room finishes, walls with exact openings, doors, windows, furniture)
  const sortedFloors = [...model.floors].sort((a, b) => a.index - b.index);
  for (const floor of sortedFloors) {
    const fg = new THREE.Group();
    fg.name = `floor_${floor.index}`;
    floorGroups.set(floor.index, fg);

    const slabM = floor.slab_thickness_mm * MM_TO_M;
    for (const room of floor.rooms ?? []) {
      const shape = makeRoomShape(room);
      const extrude = new THREE.ExtrudeGeometry(shape, { depth: slabM, bevelEnabled: false });
      extrude.rotateX(-Math.PI / 2);
      const slabMesh = new THREE.Mesh(extrude, [floorMaterialForRoom(room, mats), mats.slab]);
      slabMesh.name = `room_${room.id}`;
      // Top surface of extruded room sits exactly at floor.elevation_mm; vertical edge uses neutral fascia!
      slabMesh.position.y = floor.elevation_mm * MM_TO_M - slabM;
      slabMesh.receiveShadow = true;
      fg.add(slabMesh);

      // Charcoal basalt plinth base under enclosed ground-floor rooms (0 .. floor0.elevation_mm)
      if (
        floor.index === 0 &&
        floor.elevation_mm > 50 &&
        !room.is_exterior &&
        room.room_type !== "courtyard" &&
        room.room_type !== "parking"
      ) {
        const plinthH = floor.elevation_mm * MM_TO_M;
        const plinthGeo = new THREE.ExtrudeGeometry(shape, { depth: plinthH, bevelEnabled: false });
        plinthGeo.rotateX(-Math.PI / 2);
        const plinthMesh = new THREE.Mesh(plinthGeo, mats.plinth);
        plinthMesh.name = `plinth_${room.id}`;
        plinthMesh.position.y = 0;
        plinthMesh.receiveShadow = true;
        plinthMesh.castShadow = true;
        fg.add(plinthMesh);
      }
    }

    const wallById = new Map<string, Wall>();
    for (const wall of floor.walls ?? []) wallById.set(wall.id, wall);

    const openingsByWall = new Map<string, WallOpening[]>();
    for (const door of floor.doors ?? []) {
      const list = openingsByWall.get(door.wall_id) ?? [];
      list.push({
        s0: door.offset_mm,
        s1: door.offset_mm + door.width_mm,
        z0: 0,
        z1: door.height_mm,
      });
      openingsByWall.set(door.wall_id, list);
    }
    for (const win of floor.windows ?? []) {
      const list = openingsByWall.get(win.wall_id) ?? [];
      list.push({
        s0: win.offset_mm,
        s1: win.offset_mm + win.width_mm,
        z0: win.sill_height_mm,
        z1: win.sill_height_mm + win.height_mm,
      });
      openingsByWall.set(win.wall_id, list);
    }

    for (const wall of floor.walls ?? []) {
      const { lengthMm, ux, uy, yawRad } = makeWallBasis(wall);
      if (lengthMm <= 0) continue;
      const mat = wall.kind === "exterior" || wall.kind === "parapet" ? mats.wallExterior : mats.wallInterior;
      const panels = splitWallPanels(lengthMm, wall.height_mm, openingsByWall.get(wall.id) ?? []);
      panels.forEach((panel, idx) => {
        addWallBox(
          fg,
          wall,
          ux,
          uy,
          yawRad,
          floor.elevation_mm,
          panel.s0,
          panel.s1,
          panel.z0,
          panel.z1,
          wall.thickness_mm,
          mat,
          `${wall.id}_p${idx}`,
          wall.kind === "exterior",
        );
      });
    }

    for (const door of floor.doors ?? []) {
      const wall = wallById.get(door.wall_id);
      if (wall) doorRecords.push(buildDoorMesh(fg, door, wall, floor, mats));
    }

    for (const win of floor.windows ?? []) {
      const wall = wallById.get(win.wall_id);
      if (wall) winRecords.push(buildWindowMesh(fg, win, wall, floor, mats));
    }

    for (const fu of floor.furniture ?? []) {
      fg.add(buildFurnitureGroup(fu, floor.elevation_mm, mats));
    }

    root.add(fg);
  }

  // 3. Stairs
  for (const stair of model.stairs ?? []) {
    const targetFloorGroup = floorGroups.get(stair.from_floor_index) ?? root;
    targetFloorGroup.add(buildStairGroup(stair, model, mats));
  }

  // 4. Closed Building Envelope: for EVERY floor, cover union(enclosed_f) - union(all_slabs_above)!
  //    Keeps courtyards, parking bays, and balconies intentionally open; zero coplanar duplicate faces.
  const OPEN_EXT_TYPES = new Set(["courtyard", "parking", "balcony"]);
  const roofGroup = new THREE.Group();
  roofGroup.name = "roof";
  const roofPatches: RoofPatch[] = [];
  const floorByIndex = new Map<number, Floor>();
  for (const f of sortedFloors) floorByIndex.set(f.index, f);
  const topFloor = sortedFloors[sortedFloors.length - 1];

  for (const floor of sortedFloors) {
    const includes = (floor.rooms ?? [])
      .filter((r) => !r.is_exterior && !OPEN_EXT_TYPES.has(r.room_type))
      .map((r) => ({ id: r.id, poly: r.polygon }));
    const above = floorByIndex.get(floor.index + 1);
    const excludes = above ? (above.rooms ?? []).map((r) => r.polygon) : [];
    const roofTopMm = floor.elevation_mm + floor.floor_to_floor_height_mm;
    const roofThickM = floor.slab_thickness_mm * MM_TO_M;
    const patches = subtractPolygonsToRects(includes, excludes);

    for (const p of patches) {
      const rwM = (p.rect.x1 - p.rect.x0) * MM_TO_M;
      const rdM = (p.rect.y1 - p.rect.y0) * MM_TO_M;
      if (rwM < 0.01 || rdM < 0.01) continue;
      roofPatches.push({
        floor_index: floor.index,
        elevation_mm: roofTopMm,
        slab_thickness_mm: floor.slab_thickness_mm,
        rect: p.rect,
        is_top_floor: floor.index === topFloor.index,
        source_room_ids: p.sourceIds,
      });
      const rMesh = new THREE.Mesh(
        new THREE.BoxGeometry(rwM, roofThickM, rdM),
        [mats.slab, mats.slab, mats.roof, mats.slab, mats.slab, mats.slab],
      );
      rMesh.name = `roof_f${floor.index}_${roofPatches.length}`;
      rMesh.position.copy(
        modelToThree(
          (p.rect.x0 + p.rect.x1) / 2,
          (p.rect.y0 + p.rect.y1) / 2,
          roofTopMm - floor.slab_thickness_mm / 2,
        ),
      );
      rMesh.castShadow = true;
      rMesh.receiveShadow = true;
      roofGroup.add(rMesh);

      // Subtle projecting fascia drip overhang / slab eyebrow for crisp architectural depth!
      const drip = new THREE.Mesh(
        new THREE.BoxGeometry(rwM + 0.14, 0.055, rdM + 0.14),
        mats.coping,
      );
      drip.position.copy(
        modelToThree(
          (p.rect.x0 + p.rect.x1) / 2,
          (p.rect.y0 + p.rect.y1) / 2,
          roofTopMm - floor.slab_thickness_mm - 20,
        ),
      );
      drip.castShadow = true;
      drip.receiveShadow = true;
      roofGroup.add(drip);
    }
  }

  const roofBaseMm = topFloor.elevation_mm + topFloor.floor_to_floor_height_mm - topFloor.slab_thickness_mm;
  // Parapet rim + stone coping cap over top-floor exterior walls
  for (const wall of topFloor.walls ?? []) {
    if (wall.kind !== "exterior") continue;
    const { lengthMm, ux, uy, yawRad } = makeWallBasis(wall);
    if (lengthMm <= 0) continue;
    addWallBox(
      roofGroup,
      wall,
      ux,
      uy,
      yawRad,
      roofBaseMm + topFloor.slab_thickness_mm,
      0,
      lengthMm,
      0,
      850,
      wall.thickness_mm,
      mats.parapet,
      `parapet_${wall.id}`,
      true,
    );
    addWallBox(
      roofGroup,
      wall,
      ux,
      uy,
      yawRad,
      roofBaseMm + topFloor.slab_thickness_mm + 850,
      0,
      lengthMm,
      0,
      65,
      wall.thickness_mm + 50,
      mats.coping,
      `coping_${wall.id}`,
      true,
    );
  }
  root.add(roofGroup);

  // Measure triangle / mesh / material counts for mobile budget tracking.
  let triangleCount = 0;
  let meshCount = 0;
  const usedMaterials = new Set<THREE.Material>();
  root.traverse((obj) => {
    if (obj instanceof THREE.Mesh) {
      meshCount += 1;
      const g = obj.geometry;
      if (g.index) triangleCount += g.index.count / 3;
      else if (g.attributes.position) triangleCount += g.attributes.position.count / 3;
      if (Array.isArray(obj.material)) obj.material.forEach((m) => usedMaterials.add(m));
      else usedMaterials.add(obj.material);
    }
  });

  const buildingHeightM = (roofBaseMm + topFloor.slab_thickness_mm + 850) * MM_TO_M;

  const dispose = () => {
    root.traverse((obj) => {
      if (obj instanceof THREE.Mesh || obj instanceof THREE.Line) {
        obj.geometry.dispose();
      }
    });
    Object.values(mats).forEach((m) => m.dispose());
  };

  return {
    root,
    roofGroup,
    roofPatches,
    floorGroups,
    materials: mats,
    metadata: {
      project_id: model.project.id,
      floor_indices: sortedFloors.map((f) => f.index),
      doors: doorRecords,
      windows: winRecords,
      triangle_count: Math.round(triangleCount),
      mesh_count: meshCount,
      material_count: usedMaterials.size,
      plot_bounds_m: { width: plotW, depth: plotD },
      building_height_m: buildingHeightM,
    },
    dispose,
  };
}
