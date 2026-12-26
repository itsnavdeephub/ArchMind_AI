/**
 * Organic branching trees & botanical shrubs for ArchMind AI:
 * - Zero ball/sphere/icosahedron canopies!
 * - Builds tapered curved trunks, angled primary/secondary limbs, and InstancedMesh
 *   alpha-cutout leaf-cluster cards generated offline via <canvas>.
 * - Also provides an optional local GLB loader hook (`tryLoadLocalTreeGlb`) so licensed
 *   vegetation models placed in `frontend/public/models/tree_*.glb` load seamlessly
 *   without any external network request.
 */

import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";

function mulberry32(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Generate an offline alpha-cutout botanical leaf cluster sprite texture (no network). */
export function makeLeafClusterTexture(variant: "deep" | "fresh" | "shrub" = "deep"): THREE.CanvasTexture | null {
  if (typeof document === "undefined") return null;
  const size = 256;
  const canvas = document.createElement("canvas");
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  ctx.clearRect(0, 0, size, size);

  const palette =
    variant === "fresh"
      ? ["#4c7737", "#5e8f42", "#72a64f", "#3d642b"]
      : variant === "shrub"
        ? ["#3d6931", "#4f813c", "#669b49", "#2f5325"]
        : ["#2f5628", "#3e6d32", "#4e833d", "#264720"];

  const rng = mulberry32(variant === "fresh" ? 91 : variant === "shrub" ? 137 : 42);
  // Subtle twig skeleton
  ctx.strokeStyle = "#4d3826";
  ctx.lineWidth = 4;
  ctx.lineCap = "round";
  ctx.beginPath();
  ctx.moveTo(size * 0.5, size * 0.92);
  ctx.quadraticCurveTo(size * 0.48, size * 0.55, size * 0.52, size * 0.22);
  ctx.stroke();

  // Layered pointed ovate leaves (real silhouette instead of solid blobs!)
  const count = variant === "shrub" ? 34 : 42;
  for (let i = 0; i < count; i++) {
    const cx = size * (0.2 + rng() * 0.6);
    const cy = size * (0.14 + rng() * 0.68);
    // Keep outer margin soft
    if (Math.hypot(cx - size * 0.5, cy - size * 0.48) > size * 0.44) continue;
    const ang = rng() * Math.PI * 2;
    const lw = 16 + rng() * 20;
    const lh = 30 + rng() * 28;
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(ang);
    ctx.fillStyle = palette[i % palette.length];
    ctx.beginPath();
    ctx.moveTo(0, -lh * 0.55);
    ctx.quadraticCurveTo(lw * 0.65, -lh * 0.1, 0, lh * 0.55);
    ctx.quadraticCurveTo(-lw * 0.65, -lh * 0.1, 0, -lh * 0.55);
    ctx.closePath();
    ctx.fill();
    // Crisp central leaf midrib vein
    ctx.strokeStyle = "rgba(210, 232, 170, 0.28)";
    ctx.lineWidth = 1.4;
    ctx.beginPath();
    ctx.moveTo(0, -lh * 0.42);
    ctx.lineTo(0, lh * 0.45);
    ctx.stroke();
    ctx.restore();
  }

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  tex.needsUpdate = true;
  return tex;
}

/** Generate a soft radial contact-shadow AO decal texture for grounding plinths, trees & planters. */
export function makeContactShadowTexture(): THREE.CanvasTexture | null {
  if (typeof document === "undefined") return null;
  const size = 128;
  const canvas = document.createElement("canvas");
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  const g = ctx.createRadialGradient(size / 2, size / 2, 4, size / 2, size / 2, size / 2);
  g.addColorStop(0, "rgba(18, 20, 22, 0.46)");
  g.addColorStop(0.55, "rgba(18, 20, 22, 0.18)");
  g.addColorStop(1, "rgba(18, 20, 22, 0.0)");
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, size, size);
  const tex = new THREE.CanvasTexture(canvas);
  tex.needsUpdate = true;
  return tex;
}

export interface OrganicTreeOptions {
  heightM: number;
  canopyRadiusM: number;
  seed: number;
  highDetail: boolean;
  trunkMat: THREE.Material;
  leafMat: THREE.Material;
  shadowMat?: THREE.Material | null;
}

/**
 * Construct an organic multi-branch tree with tapered trunk, spreading limbs,
 * and crossed InstancedMesh alpha-cutout leaf cards (zero ball/sphere geometry!).
 */
export function buildOrganicTree(opts: OrganicTreeOptions): THREE.Group {
  const { heightM, canopyRadiusM, seed, highDetail, trunkMat, leafMat, shadowMat } = opts;
  const rng = mulberry32(seed);
  const grp = new THREE.Group();
  grp.name = `organic_tree_${seed}`;

  const trunkH = heightM * 0.46;
  const baseR = Math.max(0.11, heightM * 0.036);
  const topR = Math.max(0.055, baseR * 0.48);

  // Tapered main trunk with subtle natural flare & lean
  const trunk = new THREE.Mesh(
    new THREE.CylinderGeometry(topR, baseR, trunkH, highDetail ? 9 : 6),
    trunkMat,
  );
  trunk.position.y = trunkH * 0.5;
  trunk.rotation.z = (rng() - 0.5) * 0.05;
  trunk.rotation.x = (rng() - 0.5) * 0.04;
  trunk.castShadow = true;
  trunk.receiveShadow = true;
  grp.add(trunk);

  // Subtle root flare collar at ground contact
  const flare = new THREE.Mesh(
    new THREE.CylinderGeometry(baseR * 0.95, baseR * 1.38, 0.28, highDetail ? 8 : 5),
    trunkMat,
  );
  flare.position.y = 0.14;
  flare.receiveShadow = true;
  grp.add(flare);

  // Spreading primary branches & foliage anchor tips
  const branchCount = highDetail ? 6 : 4;
  const tips: THREE.Vector3[] = [new THREE.Vector3(0, heightM * 0.86, 0)];
  for (let i = 0; i < branchCount; i++) {
    const azim = (i / branchCount) * Math.PI * 2 + (rng() - 0.5) * 0.45;
    const tilt = 0.48 + rng() * 0.34;
    const len = canopyRadiusM * (0.72 + rng() * 0.38);
    const startY = trunkH * (0.74 + rng() * 0.24);
    const bMesh = new THREE.Mesh(
      new THREE.CylinderGeometry(0.025, Math.max(0.04, topR * 0.72), len, 5),
      trunkMat,
    );
    const dir = new THREE.Vector3(
      Math.cos(azim) * Math.sin(tilt),
      Math.cos(tilt),
      Math.sin(azim) * Math.sin(tilt),
    ).normalize();
    const start = new THREE.Vector3(0, startY, 0);
    const tip = start.clone().addScaledVector(dir, len);
    const mid = start.clone().addScaledVector(dir, len * 0.5);
    bMesh.position.copy(mid);
    bMesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir);
    bMesh.castShadow = true;
    grp.add(bMesh);
    tips.push(tip);
    if (highDetail) {
      // Secondary twig fork for natural layered silhouette
      const subAzim = azim + (rng() > 0.5 ? 0.55 : -0.55);
      const subTip = tip.clone().add(
        new THREE.Vector3(Math.cos(subAzim) * canopyRadiusM * 0.35, 0.25 + rng() * 0.45, Math.sin(subAzim) * canopyRadiusM * 0.35),
      );
      tips.push(subTip);
    }
  }

  // Instanced crossed botanical leaf-cluster cards (1 draw call for entire canopy!)
  const cardsPerTip = highDetail ? 7 : 4;
  const totalCards = tips.length * cardsPerTip * 2;
  const cardW = Math.max(0.75, canopyRadiusM * 0.62);
  const cardGeo = new THREE.PlaneGeometry(cardW, cardW);
  const leafInst = new THREE.InstancedMesh(cardGeo, leafMat, totalCards);
  leafInst.castShadow = true;
  leafInst.receiveShadow = true;

  const dummy = new THREE.Object3D();
  const colorVar = new THREE.Color();
  let idx = 0;
  for (const tip of tips) {
    for (let c = 0; c < cardsPerTip; c++) {
      const ox = (rng() - 0.5) * canopyRadiusM * 0.55;
      const oy = (rng() - 0.42) * canopyRadiusM * 0.42;
      const oz = (rng() - 0.5) * canopyRadiusM * 0.55;
      const sc = 0.72 + rng() * 0.56;
      const ry = rng() * Math.PI * 2;
      const rx = (rng() - 0.5) * 0.75;
      const rz = (rng() - 0.5) * 0.55;

      // Pair of crossed cards per leaf clump so silhouette reads lush from every angle!
      for (const cross of [0, Math.PI * 0.5]) {
        dummy.position.set(tip.x + ox, Math.max(trunkH * 0.72, tip.y + oy), tip.z + oz);
        dummy.rotation.set(rx, ry + cross, rz);
        dummy.scale.setScalar(sc);
        dummy.updateMatrix();
        leafInst.setMatrixAt(idx, dummy.matrix);
        const shade = 0.84 + rng() * 0.28;
        colorVar.setRGB(shade, Math.min(1.0, shade * 1.03), shade * 0.92);
        leafInst.setColorAt(idx, colorVar);
        idx++;
      }
    }
  }
  leafInst.count = idx;
  leafInst.instanceMatrix.needsUpdate = true;
  if (leafInst.instanceColor) leafInst.instanceColor.needsUpdate = true;
  grp.add(leafInst);

  if (shadowMat) {
    const disc = new THREE.Mesh(
      new THREE.PlaneGeometry(canopyRadiusM * 2.4, canopyRadiusM * 2.4),
      shadowMat,
    );
    disc.rotation.x = -Math.PI / 2;
    disc.position.y = 0.015;
    grp.add(disc);
  }

  return grp;
}

/**
 * Build an organic multi-card planter shrub cluster (replaces icosahedron balls in rooftop planters!).
 */
export function buildOrganicShrub(
  radiusM: number,
  heightM: number,
  seed: number,
  leafMat: THREE.Material,
): THREE.Group {
  const rng = mulberry32(seed);
  const grp = new THREE.Group();
  const count = 9;
  const cardGeo = new THREE.PlaneGeometry(radiusM * 1.65, heightM * 1.35);
  const inst = new THREE.InstancedMesh(cardGeo, leafMat, count);
  inst.castShadow = true;
  const dummy = new THREE.Object3D();
  for (let i = 0; i < count; i++) {
    const ang = (i / count) * Math.PI * 2 + rng() * 0.4;
    const dist = i === 0 ? 0 : radiusM * (0.28 + rng() * 0.34);
    dummy.position.set(Math.cos(ang) * dist, heightM * (0.45 + rng() * 0.16), Math.sin(ang) * dist);
    dummy.rotation.set((rng() - 0.5) * 0.55, ang + Math.PI / 2, (rng() - 0.5) * 0.35);
    const sc = 0.72 + rng() * 0.48;
    dummy.scale.setScalar(sc);
    dummy.updateMatrix();
    inst.setMatrixAt(i, dummy.matrix);
  }
  inst.instanceMatrix.needsUpdate = true;
  grp.add(inst);
  return grp;
}

/**
 * Optional local GLB vegetation hook.
 * If a licensed GLB exists at `/models/tree_broadleaf.glb` inside `frontend/public/models/`,
 * it is loaded, normalized to `targetHeightM`, and substituted into the scene group.
 * Never makes external network requests and silently keeps procedural branching trees if absent.
 */
export function tryAttachLocalTreeGlb(
  targetGroup: THREE.Group,
  url: string,
  targetHeightM: number,
): void {
  if (typeof window === "undefined") return;
  const loader = new GLTFLoader();
  loader.load(
    url,
    (gltf) => {
      const root = gltf.scene;
      const box = new THREE.Box3().setFromObject(root);
      const h = box.max.y - box.min.y;
      if (h > 0.1) {
        const sc = targetHeightM / h;
        root.scale.setScalar(sc);
        root.position.y -= box.min.y * sc;
      }
      root.traverse((o) => {
        if (o instanceof THREE.Mesh) {
          o.castShadow = true;
          o.receiveShadow = true;
        }
      });
      targetGroup.clear();
      targetGroup.add(root);
    },
    undefined,
    () => {
      /* no local GLB placed in /public/models/ — keep organic procedural branching tree */
    },
  );
}
