/**
 * Offline procedural HDRI-style sky environment & visible Sky Dome generator.
 * - Eliminates empty flat white backgrounds completely with a live sky dome featuring
 *   Rayleigh zenith-to-horizon gradient, soft cirrus cloud wisps, Mie sun halo, and subtle
 *   distant horizon silhouette ring.
 * - Also generates a matching PMREM environment map for crisp window glass & metal reflections.
 * - Zero external network requests and zero HDR licensing risk.
 */

import * as THREE from "three";

export type SkyMode = "day" | "golden" | "night";

function makeSkyEquirectCanvas(mode: SkyMode): HTMLCanvasElement | null {
  if (typeof document === "undefined") return null;
  const w = 1024;
  const h = 512;
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;

  // Vertical sky gradient (zenith -> mid-sky -> warm horizon -> soft ground bounce)
  const grad = ctx.createLinearGradient(0, 0, 0, h);
  if (mode === "night") {
    grad.addColorStop(0.0, "#060b16");
    grad.addColorStop(0.32, "#111c33");
    grad.addColorStop(0.49, "#26334c");
    grad.addColorStop(0.53, "#1f242c");
    grad.addColorStop(1.0, "#0f1115");
  } else if (mode === "golden") {
    grad.addColorStop(0.0, "#2f5788");
    grad.addColorStop(0.28, "#6f8fb3");
    grad.addColorStop(0.44, "#e6a777");
    grad.addColorStop(0.50, "#f8d4a0");
    grad.addColorStop(0.55, "#c9b091");
    grad.addColorStop(1.0, "#6e6254");
  } else {
    grad.addColorStop(0.0, "#2f6db0");
    grad.addColorStop(0.26, "#63a0d8");
    grad.addColorStop(0.45, "#bdd9ee");
    grad.addColorStop(0.50, "#e6eff5");
    grad.addColorStop(0.55, "#c4c9be");
    grad.addColorStop(1.0, "#858a7f");
  }
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, w, h);

  // Soft wispy high-altitude clouds across upper hemisphere (day & golden)
  if (mode !== "night") {
    const cloudAlpha = mode === "golden" ? 0.22 : 0.3;
    const cloudColor = mode === "golden" ? "255,228,195" : "255,255,255";
    for (let i = 0; i < 42; i++) {
      const s = Math.sin(i * 93.7) * 43758.5453;
      const r1 = s - Math.floor(s);
      const s2 = Math.sin(i * 31.3 + 7) * 29381.112;
      const r2 = s2 - Math.floor(s2);
      const cx = r1 * w;
      const cy = h * (0.14 + r2 * 0.28);
      const rx = 45 + (i % 6) * 28;
      const ry = 8 + (i % 4) * 6;
      const cg = ctx.createRadialGradient(cx, cy, 4, cx, cy, rx);
      cg.addColorStop(0, `rgba(${cloudColor},${cloudAlpha})`);
      cg.addColorStop(0.6, `rgba(${cloudColor},${cloudAlpha * 0.45})`);
      cg.addColorStop(1, `rgba(${cloudColor},0)`);
      ctx.save();
      ctx.translate(cx, cy);
      ctx.scale(1, ry / rx);
      ctx.fillStyle = cg;
      ctx.beginPath();
      ctx.arc(0, 0, rx, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    }
  } else {
    // Subtle crisp stars on night dome
    for (let i = 0; i < 160; i++) {
      const x = ((Math.sin(i * 127.1) * 43758.5) % 1 + 1) % 1 * w;
      const y = ((Math.sin(i * 311.7) * 19123.7) % 1 + 1) % 1 * (h * 0.42);
      const a = 0.25 + (i % 5) * 0.14;
      ctx.fillStyle = `rgba(225,236,255,${a})`;
      ctx.fillRect(x, y, i % 9 === 0 ? 2 : 1, i % 9 === 0 ? 2 : 1);
    }
  }

  // Subtle distant treeline / low urban horizon band so ground meets sky naturally
  ctx.fillStyle =
    mode === "night"
      ? "rgba(14,18,26,0.75)"
      : mode === "golden"
        ? "rgba(96,86,74,0.42)"
        : "rgba(116,130,114,0.36)";
  ctx.beginPath();
  ctx.moveTo(0, h * 0.515);
  for (let x = 0; x <= w; x += 12) {
    const wave =
      Math.sin(x * 0.045) * 4.5 + Math.cos(x * 0.11) * 3.0 + Math.sin(x * 0.27) * 1.8;
    ctx.lineTo(x, h * 0.502 - Math.abs(wave));
  }
  ctx.lineTo(w, h * 0.54);
  ctx.lineTo(0, h * 0.54);
  ctx.closePath();
  ctx.fill();

  return canvas;
}

export interface ProceduralSkyResult {
  envMap: THREE.Texture;
  skyDome: THREE.Mesh;
  backgroundColor: THREE.Color;
  dispose: () => void;
}

export function buildProceduralSkyEnv(
  renderer: THREE.WebGLRenderer,
  mode: SkyMode,
  sunDirection?: THREE.Vector3,
): ProceduralSkyResult {
  const pmrem = new THREE.PMREMGenerator(renderer);
  pmrem.compileEquirectangularShader();

  const horizonHex = mode === "night" ? 0x1b2435 : mode === "golden" ? 0xf2c999 : 0xdde8f2;
  const equirectCanvas = makeSkyEquirectCanvas(mode);
  const envScene = new THREE.Scene();

  let domeTex: THREE.CanvasTexture | null = null;
  let domeMat: THREE.MeshBasicMaterial;
  const domeGeo = new THREE.SphereGeometry(115, 32, 20);

  if (equirectCanvas) {
    domeTex = new THREE.CanvasTexture(equirectCanvas);
    domeTex.mapping = THREE.EquirectangularReflectionMapping;
    domeTex.colorSpace = THREE.SRGBColorSpace;
    domeTex.needsUpdate = true;
    domeMat = new THREE.MeshBasicMaterial({ map: domeTex, side: THREE.BackSide, depthWrite: false, fog: false });
  } else {
    domeMat = new THREE.MeshBasicMaterial({ color: horizonHex, side: THREE.BackSide, depthWrite: false, fog: false });
  }

  const skyDome = new THREE.Mesh(domeGeo, domeMat);
  skyDome.name = "procedural_sky_dome";
  skyDome.renderOrder = -10;

  // Build reflection envScene mirroring visible sky dome + bright sun disc
  const envGeo = new THREE.SphereGeometry(20, 24, 16);
  const envMat = domeMat.clone();
  envScene.add(new THREE.Mesh(envGeo, envMat));

  let sunHalo: THREE.Mesh | null = null;
  if (mode !== "night") {
    const dir = (sunDirection?.clone() ?? new THREE.Vector3(10, mode === "golden" ? 5 : 13, 10)).normalize();
    const sunColor = mode === "golden" ? 0xffdaa0 : 0xffffff;
    const disc = new THREE.Mesh(new THREE.SphereGeometry(1.5, 12, 10), new THREE.MeshBasicMaterial({ color: sunColor }));
    disc.position.copy(dir.clone().multiplyScalar(17));
    envScene.add(disc);

    // Subtle soft sun halo mounted on visible sky dome
    sunHalo = new THREE.Mesh(
      new THREE.SphereGeometry(mode === "golden" ? 4.8 : 3.2, 14, 10),
      new THREE.MeshBasicMaterial({
        color: sunColor,
        transparent: true,
        opacity: mode === "golden" ? 0.55 : 0.42,
        fog: false,
      }),
    );
    sunHalo.position.copy(dir.clone().multiplyScalar(92));
    skyDome.add(sunHalo);
  }

  const rt = pmrem.fromScene(envScene, 0.025);
  envGeo.dispose();
  envMat.dispose();
  pmrem.dispose();

  return {
    envMap: rt.texture,
    skyDome,
    backgroundColor: new THREE.Color(horizonHex),
    dispose: () => {
      domeGeo.dispose();
      domeMat.dispose();
      domeTex?.dispose();
      if (sunHalo) {
        sunHalo.geometry.dispose();
        (sunHalo.material as THREE.Material).dispose();
      }
      rt.dispose();
    },
  };
}
