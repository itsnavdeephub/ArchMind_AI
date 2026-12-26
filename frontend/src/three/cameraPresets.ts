/**
 * Road-side-aware architectural camera presets in Three.js coordinates:
 *   east = +X, west = -X, north = -Z, south = +Z, up = +Y.
 *
 * Street view places the camera ~1.6 m above pavement opposite the front road & gate,
 * using a level 40° vertical FOV and computing exact pullback distance to frame the
 * complete gate, facade, and rooftop pergola cleanly inside the viewport.
 */

import * as THREE from "three";
import type { BuildingModel, PlotSide } from "../types/building.ts";
import { MM_TO_M, modelToThree } from "./sceneBuilder.ts";

export type CameraPresetKind = "front" | "elevation" | "garden" | "side" | "aerial";

export interface ComputedCameraPose {
  position: THREE.Vector3;
  target: THREE.Vector3;
  fov: number;
  outwardDir: THREE.Vector3;
}

export function roadOutwardNormal(side: PlotSide): THREE.Vector3 {
  switch (side) {
    case "east":
      return new THREE.Vector3(1, 0, 0);
    case "west":
      return new THREE.Vector3(-1, 0, 0);
    case "north":
      return new THREE.Vector3(0, 0, -1);
    case "south":
    default:
      return new THREE.Vector3(0, 0, 1);
  }
}

export function computeCameraPreset(
  model: BuildingModel,
  buildingHeightM: number,
  preset: CameraPresetKind,
  gateCenterMm?: { x: number; y: number } | null,
): ComputedCameraPose {
  const pw = model.plot.width_mm;
  const pd = model.plot.depth_mm;
  const roadSide = model.plot.road_side;
  const out = roadOutwardNormal(roadSide);
  const up = new THREE.Vector3(0, 1, 0);
  const right = new THREE.Vector3().crossVectors(up, out).normalize();

  const centerPlot = modelToThree(pw / 2, pd / 2, (buildingHeightM * 1000) * 0.44);
  const frontageSpanM =
    (roadSide === "east" || roadSide === "west" ? pd : pw) * MM_TO_M;
  const plotDepthM =
    (roadSide === "east" || roadSide === "west" ? pw : pd) * MM_TO_M;

  // Bias horizontal focus slightly toward gate center when available
  const focus = centerPlot.clone();
  if (gateCenterMm) {
    const gate3 = modelToThree(gateCenterMm.x, gateCenterMm.y, 1600);
    const lateral = gate3.clone().sub(centerPlot).dot(right);
    focus.addScaledVector(right, lateral * 0.18);
  }

  // Fit complete facade width + height (incl. pergola ~2.5m above roof) inside 40° vertical FOV
  const fullHeightM = Math.max(5.5, buildingHeightM + 2.4);
  const fovStreet = 40;
  const fovRad = (fovStreet * Math.PI) / 180;
  const distForH = (fullHeightM * 0.62) / Math.tan(fovRad / 2);
  const distForW = (frontageSpanM * 0.62) / (Math.tan(fovRad / 2) * 1.45);
  const frontEdgeDist = plotDepthM / 2 + 2.2;
  const streetDist = Math.max(frontEdgeDist + 8.5, distForH + frontEdgeDist * 0.5, distForW + frontEdgeDist * 0.5);

  if (preset === "front") {
    // Eye-level street view (1.6 m above pavement), subtle level upward framing shift
    const pos = centerPlot
      .clone()
      .setY(1.6)
      .addScaledVector(out, streetDist)
      .addScaledVector(right, frontageSpanM * 0.12);
    const tgt = focus.clone().setY(Math.max(2.6, fullHeightM * 0.42));
    return { position: pos, target: tgt, fov: fovStreet, outwardDir: out };
  }

  if (preset === "elevation") {
    const pos = centerPlot
      .clone()
      .setY(Math.max(2.8, fullHeightM * 0.46))
      .addScaledVector(out, streetDist * 1.05);
    return { position: pos, target: centerPlot.clone().setY(fullHeightM * 0.44), fov: 36, outwardDir: out };
  }

  if (preset === "garden") {
    const pos = centerPlot
      .clone()
      .setY(Math.max(4.5, fullHeightM * 0.6))
      .addScaledVector(out, -streetDist * 0.92)
      .addScaledVector(right, -frontageSpanM * 0.45);
    return { position: pos, target: centerPlot, fov: 44, outwardDir: out };
  }

  if (preset === "side") {
    const pos = centerPlot
      .clone()
      .setY(Math.max(4.8, fullHeightM * 0.58))
      .addScaledVector(right, streetDist * 0.95)
      .addScaledVector(out, plotDepthM * 0.3);
    return { position: pos, target: centerPlot, fov: 42, outwardDir: out };
  }

  // Aerial overview
  const pos = centerPlot
    .clone()
    .setY(Math.max(15, streetDist * 0.78))
    .addScaledVector(out, streetDist * 0.68)
    .addScaledVector(right, frontageSpanM * 0.45);
  return { position: pos, target: centerPlot.clone().setY(1.8), fov: 45, outwardDir: out };
}
