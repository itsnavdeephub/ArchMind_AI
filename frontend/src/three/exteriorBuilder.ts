/**
 * Builds the live Three.js exterior architectural layer directly from ExteriorDesignPlanDto:
 * - Boundary walls, piers & road-side gate
 * - Driveway paver apron, parking bay markings & optional carport canopy
 * - Landscaping zones, planter beds & low-poly native trees
 * - Facade articulation (jali screens, chajja overhangs, timber louvers, cornices, pilasters)
 * - Rooftop terrace pergola & parapet planters
 * - Exterior lighting fixtures (capped at 3 active PointLights for mid-range phone GPUs)
 */

import * as THREE from "three";
import type { ExteriorDesignPlanDto } from "../lib/studioApi";
import { makeJaliTexture, makePaverTexture } from "./proceduralTextures";
import { MM_TO_M, modelToThree } from "./sceneBuilder";

export interface BuiltExteriorDecor {
  group: THREE.Group;
  dispose: () => void;
}

export function buildExteriorDecor(
  plan: ExteriorDesignPlanDto,
  isNight: boolean,
): BuiltExteriorDecor {
  const group = new THREE.Group();
  group.name = "exterior_decor";

  const disposableTextures: THREE.Texture[] = [];
  const disposableMaterials: THREE.Material[] = [];
  const trackMat = <T extends THREE.Material>(m: T): T => {
    disposableMaterials.push(m);
    return m;
  };

  const wallMat = trackMat(
    new THREE.MeshStandardMaterial({ color: plan.boundary_wall.wall_hex, roughness: 0.88 }),
  );
  const pierMat = trackMat(
    new THREE.MeshStandardMaterial({ color: plan.active_material.plinth_hex, roughness: 0.84 }),
  );
  const gateMat = trackMat(
    new THREE.MeshStandardMaterial({
      color: plan.boundary_wall.gate_hex,
      roughness: plan.boundary_wall.gate_type === "timber_louvre" ? 0.65 : 0.45,
      metalness: plan.boundary_wall.gate_type === "timber_louvre" ? 0.08 : 0.45,
    }),
  );
  const woodMat = trackMat(
    new THREE.MeshStandardMaterial({ color: plan.active_material.wood_hex, roughness: 0.72 }),
  );
  const metalMat = trackMat(
    new THREE.MeshStandardMaterial({
      color: plan.active_material.metal_hex,
      roughness: 0.42,
      metalness: 0.55,
    }),
  );
  const foliageDark = trackMat(new THREE.MeshStandardMaterial({ color: "#4f7242", roughness: 0.92 }));
  const foliageLight = trackMat(new THREE.MeshStandardMaterial({ color: "#6d9354", roughness: 0.9 }));
  const trunkMat = trackMat(new THREE.MeshStandardMaterial({ color: "#6d4e37", roughness: 0.92 }));

  const jaliTex = makeJaliTexture("#b96846");
  if (jaliTex) disposableTextures.push(jaliTex);
  const jaliMat = trackMat(
    new THREE.MeshStandardMaterial({
      color: jaliTex ? "#ffffff" : "#b96846",
      map: jaliTex ?? undefined,
      alphaTest: jaliTex ? 0.35 : 0,
      transparent: Boolean(jaliTex),
      side: THREE.DoubleSide,
      roughness: 0.85,
    }),
  );

  // 1. Boundary wall segments + piers
  for (const seg of plan.boundary_wall.segments) {
    const dx = seg.end_mm.x - seg.start_mm.x;
    const dy = seg.end_mm.y - seg.start_mm.y;
    const len = Math.hypot(dx, dy);
    if (len < 10) continue;
    const mesh = new THREE.Mesh(
      new THREE.BoxGeometry(len * MM_TO_M, seg.height_mm * MM_TO_M, seg.thickness_mm * MM_TO_M),
      wallMat,
    );
    mesh.position.copy(
      modelToThree(
        (seg.start_mm.x + seg.end_mm.x) / 2,
        (seg.start_mm.y + seg.end_mm.y) / 2,
        seg.height_mm / 2,
      ),
    );
    mesh.rotation.y = Math.atan2(dy, dx);
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    group.add(mesh);
  }
  for (const pier of plan.boundary_wall.pier_positions_mm) {
    const h = (plan.boundary_wall.height_mm + 160) * MM_TO_M;
    const pMesh = new THREE.Mesh(new THREE.BoxGeometry(0.42, h, 0.42), pierMat);
    pMesh.position.copy(modelToThree(pier.x, pier.y, (plan.boundary_wall.height_mm + 160) / 2));
    pMesh.castShadow = true;
    pMesh.receiveShadow = true;
    group.add(pMesh);
  }

  // Gate panel (slats, louvers, or ornate bars)
  {
    const gs = plan.boundary_wall.gate_start_mm;
    const ge = plan.boundary_wall.gate_end_mm;
    const dx = ge.x - gs.x;
    const dy = ge.y - gs.y;
    const len = Math.hypot(dx, dy);
    const gh = plan.boundary_wall.gate_height_mm * MM_TO_M;
    const gateGrp = new THREE.Group();
    gateGrp.position.copy(
      modelToThree((gs.x + ge.x) / 2, (gs.y + ge.y) / 2, plan.boundary_wall.gate_height_mm / 2),
    );
    gateGrp.rotation.y = Math.atan2(dy, dx);
    const railH = 0.08;
    const topRail = new THREE.Mesh(new THREE.BoxGeometry(len * MM_TO_M, railH, 0.08), gateMat);
    topRail.position.y = gh / 2 - railH / 2;
    const botRail = new THREE.Mesh(new THREE.BoxGeometry(len * MM_TO_M, railH, 0.08), gateMat);
    botRail.position.y = -gh / 2 + railH / 2;
    gateGrp.add(topRail, botRail);
    const slatCount = Math.min(20, Math.max(8, Math.floor((len * MM_TO_M) / 0.22)));
    for (let i = 0; i < slatCount; i++) {
      const frac = slatCount === 1 ? 0 : i / (slatCount - 1) - 0.5;
      const slat = new THREE.Mesh(new THREE.BoxGeometry(0.06, gh - railH, 0.05), gateMat);
      slat.position.x = frac * (len * MM_TO_M - 0.14);
      slat.castShadow = true;
      gateGrp.add(slat);
    }
    group.add(gateGrp);
  }

  // 2. Driveway apron & optional carport pergola
  const drvPts = plan.parking_and_driveway.driveway_polygon_mm;
  if (drvPts.length >= 3) {
    const xs = drvPts.map((p) => p.x);
    const ys = drvPts.map((p) => p.y);
    const x0 = Math.min(...xs);
    const x1 = Math.max(...xs);
    const y0 = Math.min(...ys);
    const y1 = Math.max(...ys);
    const paverTex = makePaverTexture(
      plan.parking_and_driveway.surface,
      plan.parking_and_driveway.surface_hex,
    );
    if (paverTex) disposableTextures.push(paverTex);
    const drvMat = trackMat(
      new THREE.MeshStandardMaterial({
        color: paverTex ? "#ffffff" : plan.parking_and_driveway.surface_hex,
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
        metalMat,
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
        const post = new THREE.Mesh(
          new THREE.BoxGeometry(0.11, cz * MM_TO_M, 0.11),
          metalMat,
        );
        post.position.copy(modelToThree(px, py, cz / 2));
        group.add(post);
      }
    }
  }

  // 3. Landscaping garden zones & low-poly native trees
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
  for (const tr of plan.landscaping.trees) {
    const tGrp = new THREE.Group();
    const hM = tr.height_mm * MM_TO_M;
    const rM = tr.canopy_radius_mm * MM_TO_M;
    tGrp.position.copy(modelToThree(tr.position_mm.x, tr.position_mm.y, 0));
    const trunk = new THREE.Mesh(new THREE.CylinderGeometry(0.09, 0.14, hM * 0.48, 7), trunkMat);
    trunk.position.y = hM * 0.24;
    trunk.castShadow = true;
    const crownA = new THREE.Mesh(new THREE.IcosahedronGeometry(rM * 0.72, 1), foliageDark);
    crownA.position.set(0, hM * 0.65, 0);
    crownA.castShadow = true;
    const crownB = new THREE.Mesh(new THREE.IcosahedronGeometry(rM * 0.52, 1), foliageLight);
    crownB.position.set(rM * 0.28, hM * 0.8, -rM * 0.18);
    tGrp.add(trunk, crownA, crownB);
    group.add(tGrp);
  }

  // 4. Facade architectural articulation (jali screens, chajjas, louvers, cornices, pilasters, planters)
  for (const el of plan.facade_elements) {
    const wM = el.width_mm * MM_TO_M;
    const dM = el.depth_mm * MM_TO_M;
    const hM = el.height_mm * MM_TO_M;
    if (el.kind === "jali_screen") {
      const m = new THREE.Mesh(new THREE.BoxGeometry(wM, hM, dM), jaliMat);
      m.position.copy(modelToThree(el.center_mm.x, el.center_mm.y, el.base_z_mm + el.height_mm / 2));
      m.castShadow = true;
      group.add(m);
    } else if (el.kind === "timber_louver") {
      const alongX = wM >= dM;
      const slatCount = Math.min(10, Math.max(4, Math.floor((alongX ? wM : dM) / 0.2)));
      for (let i = 0; i < slatCount; i++) {
        const frac = slatCount === 1 ? 0 : i / (slatCount - 1) - 0.5;
        const slat = new THREE.Mesh(
          new THREE.BoxGeometry(alongX ? 0.05 : wM, hM, alongX ? dM : 0.05),
          woodMat,
        );
        slat.position.copy(
          modelToThree(
            el.center_mm.x + (alongX ? frac * (el.width_mm - 100) : 0),
            el.center_mm.y + (alongX ? 0 : frac * (el.depth_mm - 100)),
            el.base_z_mm + el.height_mm / 2,
          ),
        );
        slat.castShadow = true;
        group.add(slat);
      }
    } else {
      const mMat = trackMat(
        new THREE.MeshStandardMaterial({ color: el.material_hex, roughness: el.kind === "cornice_band" ? 0.72 : 0.85 }),
      );
      const box = new THREE.Mesh(new THREE.BoxGeometry(wM, hM, dM), mMat);
      box.position.copy(modelToThree(el.center_mm.x, el.center_mm.y, el.base_z_mm + el.height_mm / 2));
      box.castShadow = true;
      box.receiveShadow = true;
      group.add(box);
      if (el.kind === "planter_ledge") {
        const shrubs = new THREE.Mesh(
          new THREE.BoxGeometry(wM * 0.88, 0.24, dM * 0.65),
          foliageLight,
        );
        shrubs.position.copy(
          modelToThree(el.center_mm.x, el.center_mm.y, el.base_z_mm + el.height_mm + 120),
        );
        group.add(shrubs);
      }
    }
  }

  // 5. Rooftop terrace pergola & perimeter planters
  const bt = plan.balcony_and_terrace;
  if (bt.has_pergola && bt.pergola_center_mm) {
    const cx = bt.pergola_center_mm.x;
    const cy = bt.pergola_center_mm.y;
    const pw = bt.pergola_width_mm;
    const pd = bt.pergola_depth_mm;
    const z0 = bt.pergola_base_z_mm;
    const ph = bt.pergola_height_mm;
    for (const [dx, dy] of [
      [-pw / 2, -pd / 2],
      [pw / 2, -pd / 2],
      [-pw / 2, pd / 2],
      [pw / 2, pd / 2],
    ]) {
      const post = new THREE.Mesh(new THREE.BoxGeometry(0.11, ph * MM_TO_M, 0.11), metalMat);
      post.position.copy(modelToThree(cx + dx, cy + dy, z0 + ph / 2));
      post.castShadow = true;
      group.add(post);
    }
    const beamCount = 6;
    for (let i = 0; i < beamCount; i++) {
      const frac = i / (beamCount - 1) - 0.5;
      const beam = new THREE.Mesh(new THREE.BoxGeometry(pw * MM_TO_M, 0.11, 0.08), woodMat);
      beam.position.copy(modelToThree(cx, cy + frac * pd, z0 + ph));
      beam.castShadow = true;
      group.add(beam);
    }
  }
  for (const pl of bt.planter_positions_mm) {
    const pot = new THREE.Mesh(new THREE.BoxGeometry(0.65, 0.42, 0.65), pierMat);
    pot.position.copy(modelToThree(pl.x, pl.y, bt.planter_z_mm + 210));
    const bush = new THREE.Mesh(new THREE.IcosahedronGeometry(0.36, 1), foliageLight);
    bush.position.copy(modelToThree(pl.x, pl.y, bt.planter_z_mm + 620));
    group.add(pot, bush);
  }

  // 6. Exterior lighting fixtures (capped at 3 active PointLights for mid-range phones)
  let ptCount = 0;
  for (const fx of plan.exterior_lights) {
    const bulbMat = trackMat(
      new THREE.MeshStandardMaterial({
        color: "#ffffff",
        emissive: fx.kelvin <= 3000 ? 0xffcb80 : 0xf4f8ff,
        emissiveIntensity: isNight ? 2.4 : 0.4,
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

  return {
    group,
    dispose: () => {
      group.traverse((obj) => {
        if (obj instanceof THREE.Mesh) obj.geometry.dispose();
      });
      disposableMaterials.forEach((m) => m.dispose());
      disposableTextures.forEach((t) => t.dispose());
    },
  };
}
