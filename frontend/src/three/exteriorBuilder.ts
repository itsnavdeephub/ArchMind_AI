/**
 * Builds the live Three.js exterior architectural layer directly from ExteriorDesignPlanDto:
 * - Separate named material slots: charcoal basalt boundary wall, coping cap, teak gate
 * - Connected pergola: 4 posts -> 4 continuous perimeter ring beams -> 2 longitudinal purlins
 *   -> 6 transverse slats seated directly atop the longitudinal beams (zero gaps!)
 * - Instanced perforated 3D jaali modules (THREE.InstancedMesh) via THREE.LOD with
 *   alpha-tested texture panel at distance >= 18 m
 * - Projecting planter ledge with visible corbel brackets anchored back to the real wall
 * - Full-footprint 650x650 mm rooftop planters seated at exact elevation per roof patch
 * - Toggleable visual-contact support debug overlay (does NOT infer structural capacity!)
 */

import * as THREE from "three";
import type { ExteriorDesignPlanDto } from "../lib/studioApi.ts";
import { rectSupportedByRects, type RoofPatch } from "./polygonOps.ts";
import { makeJaliTexture, makePaverTexture, makePbrSet } from "./proceduralTextures.ts";
import { MM_TO_M, modelToThree } from "./sceneBuilder.ts";
import {
  buildOrganicShrub,
  buildOrganicTree,
  makeContactShadowTexture,
  makeLeafClusterTexture,
  tryAttachLocalTreeGlb,
} from "./vegetationBuilder.ts";

export interface BuiltExteriorDecor {
  group: THREE.Group;
  debugOverlay: THREE.Group;
  unsupportedCount: number;
  dispose: () => void;
}

export function buildExteriorDecor(
  plan: ExteriorDesignPlanDto,
  isNight: boolean,
  roofPatches: RoofPatch[] = [],
  presentation = false,
): BuiltExteriorDecor {
  const group = new THREE.Group();
  group.name = "exterior_decor";
  const debugOverlay = new THREE.Group();
  debugOverlay.name = "support_debug_overlay";
  debugOverlay.visible = false;
  let unsupportedCount = 0;

  const disposableTextures: THREE.Texture[] = [];
  const disposableMaterials: THREE.Material[] = [];
  const trackMat = <T extends THREE.Material>(m: T): T => {
    disposableMaterials.push(m);
    return m;
  };

  // --- Separate named material slots (Indian Contemporary baseline) ---
  const basaltSet = makePbrSet("basalt", "#525860", presentation ? 1024 : 512);
  if (basaltSet) {
    disposableTextures.push(basaltSet.map);
    if (basaltSet.normalMap) disposableTextures.push(basaltSet.normalMap);
    if (basaltSet.roughnessMap) disposableTextures.push(basaltSet.roughnessMap);
  }
  const boundaryMat = trackMat(
    new THREE.MeshStandardMaterial({
      name: "mat_boundary_basalt",
      color: basaltSet ? 0xffffff : 0x525860,
      map: basaltSet?.map ?? undefined,
      normalMap: basaltSet?.normalMap ?? undefined,
      normalScale: new THREE.Vector2(0.9, 0.9),
      roughnessMap: basaltSet?.roughnessMap ?? undefined,
      roughness: 0.84,
      envMapIntensity: 0.85,
    }),
  );
  const copingMat = trackMat(
    new THREE.MeshStandardMaterial({
      name: "mat_coping_cap",
      color: plan.active_material.parapet_hex ?? "#dfd6c7",
      roughness: 0.72,
    }),
  );
  const pierMat = trackMat(
    new THREE.MeshStandardMaterial({
      name: "mat_pier_basalt",
      color: 0x484f57,
      roughness: 0.8,
      envMapIntensity: 0.9,
    }),
  );

  const teakSet = makePbrSet("teak", plan.active_material.wood_hex, presentation ? 1024 : 512);
  if (teakSet) {
    disposableTextures.push(teakSet.map);
    if (teakSet.normalMap) disposableTextures.push(teakSet.normalMap);
    if (teakSet.roughnessMap) disposableTextures.push(teakSet.roughnessMap);
  }
  const woodMat = trackMat(
    new THREE.MeshStandardMaterial({
      name: "mat_teak_soffit",
      color: teakSet ? 0xffffff : plan.active_material.wood_hex,
      map: teakSet?.map ?? undefined,
      normalMap: teakSet?.normalMap ?? undefined,
      roughnessMap: teakSet?.roughnessMap ?? undefined,
      roughness: 0.68,
    }),
  );
  const gateMat = trackMat(
    new THREE.MeshStandardMaterial({
      name: "mat_gate",
      color: plan.boundary_wall.gate_type === "timber_louvre" ? 0x7b4c24 : plan.boundary_wall.gate_hex,
      roughness: plan.boundary_wall.gate_type === "timber_louvre" ? 0.62 : 0.4,
      metalness: plan.boundary_wall.gate_type === "timber_louvre" ? 0.08 : 0.52,
    }),
  );
  const metalMat = trackMat(
    new THREE.MeshStandardMaterial({
      name: "mat_dark_metal",
      color: plan.active_material.metal_hex,
      roughness: 0.38,
      metalness: 0.62,
    }),
  );
  const foliageDark = trackMat(new THREE.MeshStandardMaterial({ color: 0x4b6e3f, roughness: 0.92 }));
  const foliageLight = trackMat(new THREE.MeshStandardMaterial({ color: 0x6d9354, roughness: 0.9 }));
  const trunkMat = trackMat(new THREE.MeshStandardMaterial({ color: 0x6a4b34, roughness: 0.92 }));
  const terracottaMat = trackMat(new THREE.MeshStandardMaterial({ color: 0xb96846, roughness: 0.84 }));
  const okDebugMat = trackMat(
    new THREE.MeshBasicMaterial({ color: 0x16a34a, transparent: true, opacity: 0.45, depthWrite: false }),
  );
  const badDebugMat = trackMat(
    new THREE.MeshBasicMaterial({ color: 0xdc2626, wireframe: true }),
  );

  const jaliTex = makeJaliTexture("#b96846");
  if (jaliTex) disposableTextures.push(jaliTex);
  const jaliFarMat = trackMat(
    new THREE.MeshStandardMaterial({
      color: jaliTex ? 0xffffff : 0xb96846,
      map: jaliTex ?? undefined,
      alphaTest: jaliTex ? 0.35 : 0,
      transparent: Boolean(jaliTex),
      side: THREE.DoubleSide,
      roughness: 0.85,
    }),
  );

  const addSupportMarker = (cxMm: number, cyMm: number, zMm: number, wMm: number, dMm: number, ok: boolean) => {
    const marker = new THREE.Mesh(
      new THREE.BoxGeometry(Math.max(0.2, wMm * MM_TO_M), ok ? 0.06 : 0.8, Math.max(0.2, dMm * MM_TO_M)),
      ok ? okDebugMat : badDebugMat,
    );
    marker.position.copy(modelToThree(cxMm, cyMm, ok ? zMm + 30 : zMm + 400));
    debugOverlay.add(marker);
    if (!ok) unsupportedCount++;
  };

  // 1. Boundary wall segments + piers + coping caps
  for (const seg of plan.boundary_wall.segments) {
    const dx = seg.end_mm.x - seg.start_mm.x;
    const dy = seg.end_mm.y - seg.start_mm.y;
    const len = Math.hypot(dx, dy);
    if (len < 10) continue;
    const yaw = Math.atan2(dy, dx);
    const body = new THREE.Mesh(
      new THREE.BoxGeometry(len * MM_TO_M, seg.height_mm * MM_TO_M, seg.thickness_mm * MM_TO_M),
      boundaryMat,
    );
    body.position.copy(
      modelToThree(
        (seg.start_mm.x + seg.end_mm.x) / 2,
        (seg.start_mm.y + seg.end_mm.y) / 2,
        seg.height_mm / 2,
      ),
    );
    body.rotation.y = yaw;
    body.castShadow = true;
    body.receiveShadow = true;
    group.add(body);

    // Beveled stone coping cap on top of boundary wall
    const cap = new THREE.Mesh(
      new THREE.BoxGeometry(len * MM_TO_M, 0.07, (seg.thickness_mm + 60) * MM_TO_M),
      copingMat,
    );
    cap.position.copy(
      modelToThree(
        (seg.start_mm.x + seg.end_mm.x) / 2,
        (seg.start_mm.y + seg.end_mm.y) / 2,
        seg.height_mm + 35,
      ),
    );
    cap.rotation.y = yaw;
    cap.castShadow = true;
    group.add(cap);
  }
  for (const pier of plan.boundary_wall.pier_positions_mm) {
    const hMm = plan.boundary_wall.height_mm + 160;
    const pMesh = new THREE.Mesh(new THREE.BoxGeometry(0.44, hMm * MM_TO_M, 0.44), pierMat);
    pMesh.position.copy(modelToThree(pier.x, pier.y, hMm / 2));
    pMesh.castShadow = true;
    pMesh.receiveShadow = true;
    const cap = new THREE.Mesh(new THREE.BoxGeometry(0.5, 0.07, 0.5), copingMat);
    cap.position.copy(modelToThree(pier.x, pier.y, hMm + 35));
    group.add(pMesh, cap);
  }

  // Gate panel aligned with driveway entrance
  {
    const gs = plan.boundary_wall.gate_start_mm;
    const ge = plan.boundary_wall.gate_end_mm;
    const dx = ge.x - gs.x;
    const dy = ge.y - gs.y;
    const len = Math.hypot(dx, dy);
    const gh = plan.boundary_wall.gate_height_mm * MM_TO_M;
    const gateGrp = new THREE.Group();
    gateGrp.name = "entrance_gate";
    gateGrp.position.copy(
      modelToThree((gs.x + ge.x) / 2, (gs.y + ge.y) / 2, plan.boundary_wall.gate_height_mm / 2),
    );
    gateGrp.rotation.y = Math.atan2(dy, dx);
    const railH = 0.08;
    const topRail = new THREE.Mesh(new THREE.BoxGeometry(len * MM_TO_M, railH, 0.09), metalMat);
    topRail.position.y = gh / 2 - railH / 2;
    const botRail = new THREE.Mesh(new THREE.BoxGeometry(len * MM_TO_M, railH, 0.09), metalMat);
    botRail.position.y = -gh / 2 + railH / 2;
    gateGrp.add(topRail, botRail);
    const slatCount = Math.min(22, Math.max(9, Math.floor((len * MM_TO_M) / 0.18)));
    for (let i = 0; i < slatCount; i++) {
      const frac = slatCount === 1 ? 0 : i / (slatCount - 1) - 0.5;
      const slat = new THREE.Mesh(new THREE.BoxGeometry(0.07, gh - railH, 0.05), gateMat);
      slat.position.x = frac * (len * MM_TO_M - 0.14);
      slat.castShadow = true;
      gateGrp.add(slat);
    }
    group.add(gateGrp);
  }

  // 2. Driveway apron & optional carport canopy
  const drvPts = plan.parking_and_driveway.driveway_polygon_mm;
  if (drvPts.length >= 3) {
    const xs = drvPts.map((p) => p.x);
    const ys = drvPts.map((p) => p.y);
    const x0 = Math.min(...xs);
    const x1 = Math.max(...xs);
    const y0 = Math.min(...ys);
    const y1 = Math.max(...ys);
    const paverTex = makePaverTexture(plan.parking_and_driveway.surface, plan.parking_and_driveway.surface_hex);
    if (paverTex) disposableTextures.push(paverTex);
    const drvMat = trackMat(
      new THREE.MeshStandardMaterial({
        color: paverTex ? 0xffffff : plan.parking_and_driveway.surface_hex,
        map: paverTex ?? undefined,
        roughness: 0.9,
      }),
    );
    const drvMesh = new THREE.Mesh(
      new THREE.BoxGeometry((x1 - x0) * MM_TO_M, 0.05, (y1 - y0) * MM_TO_M),
      drvMat,
    );
    drvMesh.position.copy(modelToThree((x0 + x1) / 2, (y0 + y1) / 2, 18));
    drvMesh.receiveShadow = true;
    group.add(drvMesh);

    if (plan.parking_and_driveway.carport_canopy) {
      const cz = plan.parking_and_driveway.canopy_height_mm;
      const deck = new THREE.Mesh(
        new THREE.BoxGeometry((x1 - x0) * MM_TO_M, 0.09, (y1 - y0) * MM_TO_M),
        woodMat,
      );
      deck.position.copy(modelToThree((x0 + x1) / 2, (y0 + y1) / 2, cz));
      deck.castShadow = true;
      group.add(deck);
      for (const [px, py] of [
        [x0 + 180, y0 + 180],
        [x1 - 180, y0 + 180],
        [x0 + 180, y1 - 180],
        [x1 - 180, y1 - 180],
      ]) {
        const post = new THREE.Mesh(new THREE.BoxGeometry(0.11, cz * MM_TO_M, 0.11), metalMat);
        post.position.copy(modelToThree(px, py, cz / 2));
        group.add(post);
      }
    }
  }

  // 3. Landscaping garden zones & trees
  for (const zone of plan.landscaping.zones) {
    const xs = zone.polygon_mm.map((p) => p.x);
    const ys = zone.polygon_mm.map((p) => p.y);
    const wM = (Math.max(...xs) - Math.min(...xs)) * MM_TO_M;
    const dM = (Math.max(...ys) - Math.min(...ys)) * MM_TO_M;
    if (wM < 0.25 || dM < 0.25) continue;
    const zMat = trackMat(new THREE.MeshStandardMaterial({ color: zone.color_hex, roughness: 0.96 }));
    const zMesh = new THREE.Mesh(new THREE.BoxGeometry(wM, 0.04, dM), zMat);
    zMesh.position.copy(
      modelToThree((Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2, 10),
    );
    zMesh.receiveShadow = true;
    group.add(zMesh);
  }
  const leafDeepTex = makeLeafClusterTexture("deep");
  const leafFreshTex = makeLeafClusterTexture("shrub");
  if (leafDeepTex) disposableTextures.push(leafDeepTex);
  if (leafFreshTex) disposableTextures.push(leafFreshTex);
  const organicLeafMat = trackMat(
    new THREE.MeshStandardMaterial({
      color: leafDeepTex ? 0xffffff : 0x4c7737,
      map: leafDeepTex ?? undefined,
      alphaTest: leafDeepTex ? 0.35 : 0,
      side: THREE.DoubleSide,
      roughness: 0.86,
    }),
  );
  const organicShrubMat = trackMat(
    new THREE.MeshStandardMaterial({
      color: leafFreshTex ? 0xffffff : 0x5c8b42,
      map: leafFreshTex ?? undefined,
      alphaTest: leafFreshTex ? 0.35 : 0,
      side: THREE.DoubleSide,
      roughness: 0.86,
    }),
  );
  const contactShadowTex = makeContactShadowTexture();
  if (contactShadowTex) disposableTextures.push(contactShadowTex);
  const contactShadowMat = contactShadowTex
    ? trackMat(new THREE.MeshBasicMaterial({ map: contactShadowTex, transparent: true, depthWrite: false }))
    : null;

  plan.landscaping.trees.forEach((tr, ti) => {
    const hM = tr.height_mm * MM_TO_M;
    const rM = tr.canopy_radius_mm * MM_TO_M;
    const tGrp = buildOrganicTree({
      heightM: hM,
      canopyRadiusM: rM,
      seed: 311 + ti * 53,
      highDetail: presentation,
      trunkMat,
      leafMat: organicLeafMat,
      shadowMat: contactShadowMat,
    });
    tGrp.position.copy(modelToThree(tr.position_mm.x, tr.position_mm.y, 0));
    tryAttachLocalTreeGlb(tGrp, "/models/tree_broadleaf.glb", hM);
    group.add(tGrp);
  });

  // 4. Facade architectural articulation (instanced 3D jaali LOD, teak soffit chajjas, louvers, corbelled planter ledge)
  for (const el of plan.facade_elements) {
    const wM = el.width_mm * MM_TO_M;
    const dM = el.depth_mm * MM_TO_M;
    const hM = el.height_mm * MM_TO_M;
    const alongX = wM >= dM;

    if (el.kind === "jali_screen") {
      const lod = new THREE.LOD();
      lod.position.copy(modelToThree(el.center_mm.x, el.center_mm.y, el.base_z_mm + el.height_mm / 2));

      // Close-range: real InstancedMesh terracotta perforated block lattice!
      const nearGrp = new THREE.Group();
      const spanM = alongX ? wM : dM;
      const thickM = alongX ? dM : wM;
      const cell = 0.26;
      const cols = Math.max(3, Math.floor(spanM / cell));
      const rows = Math.max(3, Math.floor(hM / cell));
      const count = cols * rows;
      // Frame slats (horizontal & vertical bars forming crisp 3D apertures)
      const hBarGeo = new THREE.BoxGeometry(alongX ? cell : thickM, 0.055, alongX ? thickM : cell);
      const vBarGeo = new THREE.BoxGeometry(alongX ? 0.055 : thickM, cell, alongX ? thickM : 0.055);
      const hInst = new THREE.InstancedMesh(hBarGeo, terracottaMat, count + cols);
      const vInst = new THREE.InstancedMesh(vBarGeo, terracottaMat, count + rows);
      const dummy = new THREE.Object3D();
      let hi = 0;
      let vi = 0;
      for (let r = 0; r < rows; r++) {
        const py = -hM / 2 + (r + 0.5) * (hM / rows);
        for (let c = 0; c < cols; c++) {
          const pu = -spanM / 2 + (c + 0.5) * (spanM / cols);
          dummy.position.set(alongX ? pu : 0, py + (hM / rows) * 0.42, alongX ? 0 : pu);
          dummy.updateMatrix();
          if (hi < count + cols) hInst.setMatrixAt(hi++, dummy.matrix);
          dummy.position.set(alongX ? pu - (spanM / cols) * 0.42 : 0, py, alongX ? 0 : pu - (spanM / cols) * 0.42);
          dummy.updateMatrix();
          if (vi < count + rows) vInst.setMatrixAt(vi++, dummy.matrix);
        }
      }
      hInst.count = hi;
      vInst.count = vi;
      hInst.castShadow = true;
      vInst.castShadow = true;
      nearGrp.add(hInst, vInst);
      lod.addLevel(nearGrp, 0);

      // Far-range: lightweight alpha-tested terracotta jaali plane
      const farMesh = new THREE.Mesh(new THREE.BoxGeometry(wM, hM, dM), jaliFarMat);
      lod.addLevel(farMesh, 18);
      group.add(lod);
    } else if (el.kind === "timber_louver") {
      const slatCount = Math.min(12, Math.max(4, Math.floor((alongX ? wM : dM) / 0.17)));
      for (let i = 0; i < slatCount; i++) {
        const frac = slatCount === 1 ? 0 : i / (slatCount - 1) - 0.5;
        const slat = new THREE.Mesh(
          new THREE.BoxGeometry(alongX ? 0.05 : wM, hM, alongX ? dM : 0.05),
          woodMat,
        );
        slat.position.copy(
          modelToThree(
            el.center_mm.x + (alongX ? frac * (el.width_mm - 80) : 0),
            el.center_mm.y + (alongX ? 0 : frac * (el.depth_mm - 80)),
            el.base_z_mm + el.height_mm / 2,
          ),
        );
        slat.castShadow = true;
        group.add(slat);
      }
    } else {
      const isChajja = el.kind === "chajja_overhang";
      const mMat = isChajja
        ? copingMat
        : trackMat(new THREE.MeshStandardMaterial({ color: el.material_hex, roughness: el.kind === "cornice_band" ? 0.72 : 0.85 }));
      const box = new THREE.Mesh(new THREE.BoxGeometry(wM, hM, dM), mMat);
      box.position.copy(modelToThree(el.center_mm.x, el.center_mm.y, el.base_z_mm + el.height_mm / 2));
      box.castShadow = true;
      box.receiveShadow = true;
      group.add(box);

      // Warm teak soffit underside on chajja overhangs
      if (isChajja) {
        const soffit = new THREE.Mesh(new THREE.BoxGeometry(wM * 0.98, 0.03, dM * 0.98), woodMat);
        soffit.position.copy(modelToThree(el.center_mm.x, el.center_mm.y, el.base_z_mm - 15));
        group.add(soffit);
      }

      // Projecting planter ledge: visible corbel brackets tying flush back to the wall + organic shrubs!
      if (el.kind === "planter_ledge") {
        const ledgeShrubs = Math.max(2, Math.floor((alongX ? wM : dM) / 0.75));
        for (let si = 0; si < ledgeShrubs; si++) {
          const sFrac = ledgeShrubs === 1 ? 0 : si / (ledgeShrubs - 1) - 0.5;
          const sg = buildOrganicShrub(0.32, 0.42, 700 + si * 19, organicShrubMat);
          sg.position.copy(
            modelToThree(
              el.center_mm.x + (alongX ? sFrac * (el.width_mm - 500) : 0),
              el.center_mm.y + (alongX ? 0 : sFrac * (el.depth_mm - 500)),
              el.base_z_mm + el.height_mm - 20,
            ),
          );
          group.add(sg);
        }
        // 3 steel/concrete corbel brackets under trough connected flush to exterior wall
        const spanM = alongX ? wM : dM;
        for (const frac of [-0.36, 0, 0.36]) {
          const brk = new THREE.Mesh(
            new THREE.BoxGeometry(alongX ? 0.09 : dM + 0.14, 0.18, alongX ? dM + 0.14 : 0.09),
            metalMat,
          );
          brk.position.copy(
            modelToThree(
              el.center_mm.x + (alongX ? frac * spanM * 1000 : 0),
              el.center_mm.y + (alongX ? 0 : frac * spanM * 1000),
              el.base_z_mm - 90,
            ),
          );
          group.add(brk);
        }
      }
    }
  }

  // 5. Connected Rooftop Pergola (4 posts -> 4 perimeter ring beams -> 2 longitudinal purlins -> 6 slats seated ON TOP)
  const bt = plan.balcony_and_terrace;
  if (bt.has_pergola && bt.pergola_center_mm && bt.pergola_width_mm > 0 && bt.pergola_depth_mm > 0) {
    const pergGrp = new THREE.Group();
    pergGrp.name = "terrace_pergola";
    const cx = bt.pergola_center_mm.x;
    const cy = bt.pergola_center_mm.y;
    const pw = bt.pergola_width_mm;
    const pd = bt.pergola_depth_mm;
    const z0 = bt.pergola_base_z_mm;
    const ph = bt.pergola_height_mm;
    const supportRects = roofPatches.filter((r) => Math.abs(r.elevation_mm - z0) <= 5).map((r) => r.rect);

    const postW = 150;
    const beamH = 140;
    const purlinH = 90;
    const slatH = 80;

    // 4 seated structural posts (exact base contact at z0!)
    for (const [dx, dy] of [
      [-pw / 2, -pd / 2],
      [pw / 2, -pd / 2],
      [-pw / 2, pd / 2],
      [pw / 2, pd / 2],
    ]) {
      const post = new THREE.Mesh(
        new THREE.BoxGeometry(postW * MM_TO_M, ph * MM_TO_M, postW * MM_TO_M),
        metalMat,
      );
      post.position.copy(modelToThree(cx + dx, cy + dy, z0 + ph / 2));
      post.castShadow = true;
      pergGrp.add(post);
      // Base mounting flange plate flush on roof slab
      const plate = new THREE.Mesh(new THREE.BoxGeometry(0.24, 0.03, 0.24), metalMat);
      plate.position.copy(modelToThree(cx + dx, cy + dy, z0 + 15));
      pergGrp.add(plate);

      const postOk =
        supportRects.length === 0 ||
        rectSupportedByRects(cx + dx, cy + dy, postW, postW, supportRects);
      addSupportMarker(cx + dx, cy + dy, z0, postW + 100, postW + 100, postOk);
    }

    // 4 continuous perimeter ring beams resting flush atop the 4 posts (z = z0 + ph .. z0 + ph + beamH)
    const ringCenterZ = z0 + ph + beamH / 2;
    for (const sy of [-1, 1]) {
      const bX = new THREE.Mesh(
        new THREE.BoxGeometry((pw + postW) * MM_TO_M, beamH * MM_TO_M, postW * MM_TO_M),
        metalMat,
      );
      bX.position.copy(modelToThree(cx, cy + sy * (pd / 2), ringCenterZ));
      bX.castShadow = true;
      pergGrp.add(bX);
    }
    for (const sx of [-1, 1]) {
      const bY = new THREE.Mesh(
        new THREE.BoxGeometry(postW * MM_TO_M, beamH * MM_TO_M, (pd + postW) * MM_TO_M),
        metalMat,
      );
      bY.position.copy(modelToThree(cx + sx * (pw / 2), cy, ringCenterZ));
      bY.castShadow = true;
      pergGrp.add(bY);
    }

    // 2 interior longitudinal purlin beams resting on perimeter beams (connects all slats continuously!)
    const purlinCenterZ = z0 + ph + beamH + purlinH / 2;
    for (const fracX of [-0.26, 0.26]) {
      const purlin = new THREE.Mesh(
        new THREE.BoxGeometry(0.1 * 1, purlinH * MM_TO_M, (pd + postW) * MM_TO_M),
        metalMat,
      );
      purlin.position.copy(modelToThree(cx + fracX * pw, cy, purlinCenterZ));
      purlin.castShadow = true;
      pergGrp.add(purlin);
    }

    // 6 transverse teak shade slats seated DIRECTLY on top of the 2 longitudinal purlins!
    const slatCenterZ = z0 + ph + beamH + purlinH + slatH / 2;
    const beamCount = 6;
    for (let i = 0; i < beamCount; i++) {
      const frac = i / (beamCount - 1) - 0.5;
      const slat = new THREE.Mesh(
        new THREE.BoxGeometry((pw + postW + 120) * MM_TO_M, slatH * MM_TO_M, 0.09),
        woodMat,
      );
      slat.position.copy(modelToThree(cx, cy + frac * (pd - 160), slatCenterZ));
      slat.castShadow = true;
      pergGrp.add(slat);
    }
    group.add(pergGrp);
  }

  // 6. Full-footprint 650x650 mm rooftop planters seated at EXACT patch elevation
  const planterList =
    bt.placed_planters && bt.placed_planters.length > 0
      ? bt.placed_planters
      : bt.planter_positions_mm.map((p, idx) => ({
          id: `planter_${idx + 1}`,
          position_mm: p,
          base_z_mm: bt.planter_z_mm,
          width_mm: 650,
          depth_mm: 650,
          height_mm: 420,
        }));
  planterList.forEach((pl, pi) => {
    const pot = new THREE.Mesh(
      new THREE.BoxGeometry(pl.width_mm * MM_TO_M, pl.height_mm * MM_TO_M, pl.depth_mm * MM_TO_M),
      copingMat,
    );
    pot.name = pl.id;
    pot.position.copy(modelToThree(pl.position_mm.x, pl.position_mm.y, pl.base_z_mm + pl.height_mm / 2));
    pot.castShadow = true;
    pot.receiveShadow = true;
    // Rim lip molding around top of planter box for architectural relief
    const rim = new THREE.Mesh(
      new THREE.BoxGeometry((pl.width_mm + 50) * MM_TO_M, 0.045, (pl.depth_mm + 50) * MM_TO_M),
      pierMat,
    );
    rim.position.copy(modelToThree(pl.position_mm.x, pl.position_mm.y, pl.base_z_mm + pl.height_mm + 15));
    const bush = buildOrganicShrub(0.36, 0.56, 501 + pi * 29, organicShrubMat);
    bush.position.copy(modelToThree(pl.position_mm.x, pl.position_mm.y, pl.base_z_mm + pl.height_mm - 20));
    group.add(pot, rim, bush);
    if (contactShadowMat) {
      const ao = new THREE.Mesh(
        new THREE.PlaneGeometry((pl.width_mm + 360) * MM_TO_M, (pl.depth_mm + 360) * MM_TO_M),
        contactShadowMat,
      );
      ao.rotation.x = -Math.PI / 2;
      ao.position.copy(modelToThree(pl.position_mm.x, pl.position_mm.y, pl.base_z_mm + 6));
      group.add(ao);
    }

    const supportRects = roofPatches.filter((r) => Math.abs(r.elevation_mm - pl.base_z_mm) <= 5).map((r) => r.rect);
    const ok =
      supportRects.length === 0 ||
      rectSupportedByRects(pl.position_mm.x, pl.position_mm.y, pl.width_mm, pl.depth_mm, supportRects);
    addSupportMarker(pl.position_mm.x, pl.position_mm.y, pl.base_z_mm, pl.width_mm + 80, pl.depth_mm + 80, ok);
  });

  // 7. Exterior lighting fixtures (capped at 3 active PointLights for mid-range phones)
  let ptCount = 0;
  for (const fx of plan.exterior_lights) {
    const bulbMat = trackMat(
      new THREE.MeshStandardMaterial({
        color: 0xffffff,
        emissive: fx.kelvin <= 3000 ? 0xffcb80 : 0xf4f8ff,
        emissiveIntensity: isNight ? 2.4 : 0.35,
      }),
    );
    if (fx.kind === "bollard") {
      const post = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.07, 0.72, 8), metalMat);
      post.position.copy(modelToThree(fx.position_mm.x, fx.position_mm.y, 360));
      const head = new THREE.Mesh(new THREE.CylinderGeometry(0.065, 0.065, 0.14, 8), bulbMat);
      head.position.copy(modelToThree(fx.position_mm.x, fx.position_mm.y, 700));
      group.add(post, head);
    } else {
      const lamp = new THREE.Mesh(
        fx.kind === "gate_lantern"
          ? new THREE.BoxGeometry(0.18, 0.24, 0.18)
          : new THREE.BoxGeometry(0.12, 0.22, 0.1),
        bulbMat,
      );
      lamp.position.copy(modelToThree(fx.position_mm.x, fx.position_mm.y, fx.mount_z_mm));
      group.add(lamp);
    }

    if (ptCount < 3 && (fx.kind === "gate_lantern" || fx.kind === "wall_sconce")) {
      const pt = new THREE.PointLight(
        fx.kelvin <= 3000 ? 0xffcf94 : 0xf5f9ff,
        isNight ? 18.0 : 3.0,
        11.0,
        1.4,
      );
      pt.position.copy(modelToThree(fx.position_mm.x, fx.position_mm.y, fx.mount_z_mm));
      group.add(pt);
      ptCount++;
    }
  }

  group.add(debugOverlay);

  return {
    group,
    debugOverlay,
    unsupportedCount,
    dispose: () => {
      group.traverse((obj) => {
        if (obj instanceof THREE.Mesh) obj.geometry.dispose();
      });
      disposableMaterials.forEach((m) => m.dispose());
      disposableTextures.forEach((t) => t.dispose());
    },
  };
}
