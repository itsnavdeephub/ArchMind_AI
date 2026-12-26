/**
 * Extended street environment derived strictly from model.plot.road_side & gate position:
 * - Asphalt carriageway extending past the camera frame with edge lines, centreline dashes & gutters
 * - Raised concrete kerb, paved footpath with expansion joints & sloped curb-cut driveway apron
 * - Bordered soil tree pits with organic multi-branch trees (zero ball/sphere trees!)
 * - Minimalist streetlamp poles (warm evening bulbs)
 * - Stepped-parapet neighbouring massing silhouettes (explicitly tagged ILLUSTRATIVE — no invented windows)
 *
 * Privacy guarantee: never fetches external imagery or transmits private site coordinates.
 */

import * as THREE from "three";
import type { ExteriorDesignPlanDto } from "../lib/studioApi.ts";
import type { BuildingModel, PlotSide } from "../types/building.ts";
import { makePbrSet } from "./proceduralTextures.ts";
import { MM_TO_M, modelToThree } from "./sceneBuilder.ts";
import {
  buildOrganicTree,
  makeContactShadowTexture,
  makeLeafClusterTexture,
  tryAttachLocalTreeGlb,
} from "./vegetationBuilder.ts";

export interface BuiltStreetContext {
  group: THREE.Group;
  dispose: () => void;
}

export function buildStreetContext(
  model: BuildingModel,
  plan: ExteriorDesignPlanDto | null,
  presentation: boolean,
  isNight = false,
): BuiltStreetContext {
  const group = new THREE.Group();
  group.name = "street_context_illustrative";

  const mats: THREE.Material[] = [];
  const texs: THREE.Texture[] = [];
  const trackMat = <T extends THREE.Material>(m: T): T => {
    mats.push(m);
    return m;
  };
  const trackPbr = (kind: "asphalt" | "pavers" | "limestone", baseHex: string) => {
    const set = makePbrSet(kind, baseHex, presentation ? 1024 : 512);
    if (set) {
      texs.push(set.map);
      if (set.normalMap) texs.push(set.normalMap);
      if (set.roughnessMap) texs.push(set.roughnessMap);
    }
    return set;
  };

  const wM = model.plot.width_mm * MM_TO_M;
  const dM = model.plot.depth_mm * MM_TO_M;
  const roadSide: PlotSide = model.plot.road_side;
  const isXRoad = roadSide === "south" || roadSide === "north";

  // 1. Extended turf/earth ground plane with natural muted lawn tone (far past camera frame)
  const terrainMat = trackMat(
    new THREE.MeshStandardMaterial({ color: 0x8ea07a, roughness: 0.96, metalness: 0.0 }),
  );
  const terrain = new THREE.Mesh(new THREE.PlaneGeometry(220, 220), terrainMat);
  terrain.rotation.x = -Math.PI / 2;
  const plotMid = modelToThree(model.plot.width_mm / 2, model.plot.depth_mm / 2, -65);
  terrain.position.set(plotMid.x, -0.065, plotMid.z);
  terrain.receiveShadow = true;
  group.add(terrain);

  // 2. Asphalt road, lane markings, gutter channels, concrete kerb, paved footpath & driveway apron
  const asphaltSet = trackPbr("asphalt", "#3a3f45");
  if (asphaltSet) {
    asphaltSet.map.repeat.set(12, 2);
    if (asphaltSet.normalMap) asphaltSet.normalMap.repeat.set(12, 2);
    if (asphaltSet.roughnessMap) asphaltSet.roughnessMap.repeat.set(12, 2);
  }
  const asphaltMat = trackMat(
    new THREE.MeshStandardMaterial({
      color: asphaltSet ? 0xffffff : 0x3a3f45,
      map: asphaltSet?.map ?? undefined,
      normalMap: asphaltSet?.normalMap ?? undefined,
      normalScale: new THREE.Vector2(0.85, 0.85),
      roughnessMap: asphaltSet?.roughnessMap ?? undefined,
      roughness: 0.9,
    }),
  );

  const paverSet = trackPbr("pavers", "#cdc6ba");
  if (paverSet) {
    paverSet.map.repeat.set(18, 1.2);
    if (paverSet.normalMap) paverSet.normalMap.repeat.set(18, 1.2);
    if (paverSet.roughnessMap) paverSet.roughnessMap.repeat.set(18, 1.2);
  }
  const footpathMat = trackMat(
    new THREE.MeshStandardMaterial({
      color: paverSet ? 0xffffff : 0xcdc6ba,
      map: paverSet?.map ?? undefined,
      normalMap: paverSet?.normalMap ?? undefined,
      roughnessMap: paverSet?.roughnessMap ?? undefined,
      roughness: 0.86,
    }),
  );
  const kerbMat = trackMat(new THREE.MeshStandardMaterial({ color: 0xa49e93, roughness: 0.86 }));
  const gutterMat = trackMat(new THREE.MeshStandardMaterial({ color: 0x565a5e, roughness: 0.92 }));
  const stripeMat = trackMat(new THREE.MeshStandardMaterial({ color: 0xe9e6dc, roughness: 0.82 }));
  const soilMat = trackMat(new THREE.MeshStandardMaterial({ color: 0x534232, roughness: 0.98 }));
  const poleMat = trackMat(new THREE.MeshStandardMaterial({ color: 0x2d3237, roughness: 0.42, metalness: 0.68 }));
  const lampHeadMat = trackMat(
    new THREE.MeshStandardMaterial({
      color: 0xffffff,
      emissive: 0xffd28c,
      emissiveIntensity: isNight ? 2.8 : 0.25,
    }),
  );

  const roadLenM = 110;
  const roadWM = 7.4;
  const walkWM = 2.05;
  const outSign = roadSide === "north" || roadSide === "east" ? 1 : -1;

  const addStrip = (uMidMm: number, vOffMm: number, lenM: number, widthM: number, hM: number, zTopMm: number, mat: THREE.Material) => {
    const geo = isXRoad
      ? new THREE.BoxGeometry(lenM, hM, widthM)
      : new THREE.BoxGeometry(widthM, hM, lenM);
    const mesh = new THREE.Mesh(geo, mat);
    const xMm = isXRoad ? uMidMm : (roadSide === "east" ? model.plot.width_mm : 0) + outSign * vOffMm;
    const yMm = isXRoad ? (roadSide === "north" ? model.plot.depth_mm : 0) + outSign * vOffMm : uMidMm;
    mesh.position.copy(modelToThree(xMm, yMm, zTopMm - (hM * 1000) / 2));
    mesh.receiveShadow = true;
    group.add(mesh);
    return mesh;
  };

  const uCenterMm = isXRoad ? model.plot.width_mm / 2 : model.plot.depth_mm / 2;
  // Paved footpath abutting plot boundary (top at z = +25 mm)
  addStrip(uCenterMm, walkWM * 500, roadLenM, walkWM, 0.14, 25, footpathMat);
  // Subtle concrete gutter strip between kerb and asphalt
  addStrip(uCenterMm, (walkWM + 0.16) * 1000, roadLenM, 0.34, 0.08, -28, gutterMat);
  // Asphalt carriageway outside footpath (top at z = -30 mm)
  addStrip(uCenterMm, (walkWM + roadWM / 2) * 1000, roadLenM, roadWM, 0.08, -30, asphaltMat);
  // Opposite side kerb + verge footpath so street feels complete in wide/aerial shots
  addStrip(uCenterMm, (walkWM + roadWM + 0.9) * 1000, roadLenM, 1.8, 0.14, 20, footpathMat);
  addStrip(uCenterMm, (walkWM + roadWM) * 1000, roadLenM, 0.18, 0.13, 55, kerbMat);

  // Continuous white road edge lines + dashed centreline
  addStrip(uCenterMm, (walkWM + 0.42) * 1000, roadLenM, 0.1, 0.012, -18, stripeMat);
  addStrip(uCenterMm, (walkWM + roadWM - 0.32) * 1000, roadLenM, 0.1, 0.012, -18, stripeMat);
  for (let i = -48; i <= 48; i += 6) {
    addStrip(uCenterMm + i * 1000, (walkWM + roadWM / 2) * 1000, 2.6, 0.14, 0.012, -18, stripeMat);
  }

  // Raised kerb with clean curb-cut gap aligned directly with the driveway gate!
  const gs = plan?.boundary_wall.gate_start_mm;
  const ge = plan?.boundary_wall.gate_end_mm;
  const cutA = gs && ge ? (isXRoad ? Math.min(gs.x, ge.x) : Math.min(gs.y, ge.y)) : uCenterMm - 1800;
  const cutB = gs && ge ? (isXRoad ? Math.max(gs.x, ge.x) : Math.max(gs.y, ge.y)) : uCenterMm + 1800;
  const halfLenMm = roadLenM * 500;
  const leftStart = uCenterMm - halfLenMm;
  const rightEnd = uCenterMm + halfLenMm;
  if (cutA > leftStart + 400) {
    addStrip((leftStart + cutA) / 2, walkWM * 1000, (cutA - leftStart) * MM_TO_M, 0.2, 0.15, 65, kerbMat);
  }
  if (rightEnd > cutB + 400) {
    addStrip((cutB + rightEnd) / 2, walkWM * 1000, (rightEnd - cutB) * MM_TO_M, 0.2, 0.15, 65, kerbMat);
  }
  // Sloped concrete driveway apron ramp connecting gate opening cleanly to asphalt
  const apron = addStrip((cutA + cutB) / 2, (walkWM + 0.14) * 1000, Math.max(2.6, (cutB - cutA) * MM_TO_M), 0.72, 0.06, -4, kerbMat);
  apron.rotation[isXRoad ? "x" : "z"] = outSign * (isXRoad ? 0.06 : -0.06);

  // Subtle footpath expansion joint grooves every 2.2 m
  for (let u = -24000; u <= 24000; u += 2200) {
    addStrip(uCenterMm + u, walkWM * 500, 0.03, walkWM - 0.04, 0.008, 28, gutterMat);
  }

  // 3. Restrained stepped-parapet neighbouring massing (flagged ILLUSTRATIVE — zero invented windows)
  const nbMat = trackMat(new THREE.MeshStandardMaterial({ color: 0xd6cfc3, roughness: 0.9 }));
  const nbTrimMat = trackMat(new THREE.MeshStandardMaterial({ color: 0xb7b0a4, roughness: 0.85 }));
  const nbSideOffsetMm = 4000;
  const nbSpanM = isXRoad ? wM : dM;
  const nbDepthM = isXRoad ? dM : wM;
  const placeNeighbor = (uOffMm: number, vCenterMm: number, heightM: number, label: string) => {
    const gw = Math.max(8.0, nbSpanM * 0.88);
    const gd = Math.max(9.5, nbDepthM * 0.76);
    const nGrp = new THREE.Group();
    nGrp.name = `illustrative_neighbor_${label}`;
    nGrp.userData = { illustrative: true, label: "ILLUSTRATIVE — neighbouring massing only" };
    const main = new THREE.Mesh(
      isXRoad ? new THREE.BoxGeometry(gw, heightM, gd) : new THREE.BoxGeometry(gd, heightM, gw),
      nbMat,
    );
    main.position.y = heightM / 2;
    main.receiveShadow = true;
    const band = new THREE.Mesh(
      isXRoad ? new THREE.BoxGeometry(gw + 0.25, 0.28, gd + 0.25) : new THREE.BoxGeometry(gd + 0.25, 0.28, gw + 0.25),
      nbTrimMat,
    );
    band.position.y = heightM * 0.52;
    const parapet = new THREE.Mesh(
      isXRoad ? new THREE.BoxGeometry(gw * 0.65, 1.0, gd * 0.65) : new THREE.BoxGeometry(gd * 0.65, 1.0, gw * 0.65),
      nbTrimMat,
    );
    parapet.position.y = heightM + 0.5;
    nGrp.add(main, band, parapet);
    const xMm = isXRoad ? uOffMm : vCenterMm;
    const yMm = isXRoad ? vCenterMm : uOffMm;
    nGrp.position.copy(modelToThree(xMm, yMm, 0));
    group.add(nGrp);
  };
  const plotMidV = isXRoad ? model.plot.depth_mm / 2 : model.plot.width_mm / 2;
  const plotU = isXRoad ? model.plot.width_mm : model.plot.depth_mm;
  placeNeighbor(-nbSideOffsetMm - nbSpanM * 440, plotMidV, 6.8, "left");
  placeNeighbor(plotU + nbSideOffsetMm + nbSpanM * 440, plotMidV, 7.3, "right");

  // 4. Organic multi-branch street trees in bordered soil tree pits + warm streetlamp poles
  const trunkMat = trackMat(new THREE.MeshStandardMaterial({ color: 0x5c422e, roughness: 0.94 }));
  const leafTex = makeLeafClusterTexture("deep");
  if (leafTex) texs.push(leafTex);
  const leafMat = trackMat(
    new THREE.MeshStandardMaterial({
      color: leafTex ? 0xffffff : 0x4b7039,
      map: leafTex ?? undefined,
      alphaTest: leafTex ? 0.35 : 0,
      side: THREE.DoubleSide,
      roughness: 0.88,
    }),
  );
  const shadowTex = makeContactShadowTexture();
  if (shadowTex) texs.push(shadowTex);
  const shadowMat = shadowTex
    ? trackMat(new THREE.MeshBasicMaterial({ map: shadowTex, transparent: true, depthWrite: false }))
    : null;

  const treeOffsets = [cutA - 3800, cutB + 3800];
  treeOffsets.forEach((tu, i) => {
    const xMm = isXRoad ? tu : (roadSide === "east" ? model.plot.width_mm : 0) + outSign * 1350;
    const yMm = isXRoad ? (roadSide === "north" ? model.plot.depth_mm : 0) + outSign * 1350 : tu;

    // Bordered soil planter pit cut into the footpath
    addStrip(tu, 1350, 1.35, 1.35, 0.05, 52, kerbMat);
    addStrip(tu, 1350, 1.15, 1.15, 0.055, 55, soilMat);

    const tree = buildOrganicTree({
      heightM: i === 0 ? 6.2 : 5.6,
      canopyRadiusM: i === 0 ? 2.2 : 1.95,
      seed: 101 + i * 37,
      highDetail: presentation,
      trunkMat,
      leafMat,
      shadowMat,
    });
    tree.position.copy(modelToThree(xMm, yMm, 50));
    tryAttachLocalTreeGlb(tree, "/models/tree_broadleaf.glb", i === 0 ? 6.2 : 5.6);
    group.add(tree);
  });

  // Minimalist architectural streetlamp poles flanking frontage footpath
  for (const lu of [cutA - 7400, cutB + 7400]) {
    const lampGrp = new THREE.Group();
    const xMm = isXRoad ? lu : (roadSide === "east" ? model.plot.width_mm : 0) + outSign * 1820;
    const yMm = isXRoad ? (roadSide === "north" ? model.plot.depth_mm : 0) + outSign * 1820 : lu;
    const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.055, 0.08, 4.4, 8), poleMat);
    pole.position.y = 2.2;
    pole.castShadow = true;
    const arm = new THREE.Mesh(new THREE.BoxGeometry(isXRoad ? 0.1 : 0.72, 0.07, isXRoad ? 0.72 : 0.1), poleMat);
    arm.position.set(isXRoad ? 0 : outSign * 0.3, 4.35, isXRoad ? -outSign * 0.3 : 0);
    const bulb = new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.06, 0.36), lampHeadMat);
    bulb.position.set(isXRoad ? 0 : outSign * 0.56, 4.3, isXRoad ? -outSign * 0.56 : 0);
    lampGrp.add(pole, arm, bulb);
    lampGrp.position.copy(modelToThree(xMm, yMm, 25));
    group.add(lampGrp);
  }

  return {
    group,
    dispose: () => {
      group.traverse((obj) => {
        if (obj instanceof THREE.Mesh) obj.geometry.dispose();
      });
      mats.forEach((m) => m.dispose());
      texs.forEach((t) => t.dispose());
    },
  };
}
