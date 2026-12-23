"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { API_BASE, type RenderViewsResponse } from "../lib/studioApi";
import {
  pickRoomByKind,
  polygonBoundsMm,
  polygonCentroidMm,
  STUDIO_OPTIONS,
  type OptionKey,
} from "../lib/studioModels";
import { downloadGltf } from "../three/exportGltf";
import {
  buildBuildingScene,
  modelToThree,
  type BuiltBuildingScene,
  type SceneMetadata,
} from "../three/sceneBuilder";
import { FirstPersonController } from "../three/walkthrough";
import { AskArchMindCard } from "./AskArchMindCard";
import {
  CameraIcon,
  ChevronRightIcon,
  CoffeeTableIcon,
  ExpandIcon,
  LayersIcon,
  OrbitIcon,
  PanIcon,
  SiteIcon,
  SofaIcon,
  SparkleIcon,
  SunIcon,
  WalkIcon,
  ZoomIcon,
} from "./StudioIcons";
import {
  useStudio,
  type ExteriorMaterialKey,
  type InteriorFinishKey,
} from "./StudioProvider";
import { StudioShell } from "./StudioShell";

type ViewerTab = "exterior" | "interior";
type SubMode = "3d" | "alt" | "compare";
type ExteriorPreset = "front" | "garden" | "side" | "aerial" | "dusk";

const EXTERIOR_SWATCHES: Array<{ key: ExteriorMaterialKey; label: string; img: string }> = [
  { key: "brick", label: "Brick", img: "/images/swatch-brick.jpg" },
  { key: "limestone", label: "Limestone", img: "/images/swatch-limestone.jpg" },
  { key: "teak", label: "Teak", img: "/images/swatch-teak.jpg" },
];

const INTERIOR_SWATCHES: Array<{ key: InteriorFinishKey; label: string; img: string }> = [
  { key: "oak", label: "Oak", img: "/images/swatch-teak.jpg" },
  { key: "linen", label: "Linen", img: "/images/swatch-linen.jpg" },
  { key: "stone", label: "Stone", img: "/images/swatch-limestone.jpg" },
];

function lightingLabel(v: number): string {
  if (v < 25) return "Morning";
  if (v < 52) return "Midday";
  if (v < 80) return "Golden hour";
  return "Dusk";
}

function applyLighting(
  scene: THREE.Scene,
  sun: THREE.DirectionalLight,
  hemi: THREE.HemisphereLight,
  renderer: THREE.WebGLRenderer,
  val: number,
) {
  const t = Math.max(0, Math.min(1, val / 100));
  if (t < 0.5) {
    const k = t * 2;
    scene.background = new THREE.Color().lerpColors(new THREE.Color(0xeef1ec), new THREE.Color(0xe8f0f4), k);
    sun.color.lerpColors(new THREE.Color(0xffe7c2), new THREE.Color(0xfffaf0), k);
    sun.position.set(14 + k * 4, 16 + k * 14, 18 - k * 4);
    sun.intensity = 1.05 + k * 0.3;
    hemi.intensity = 0.85 + k * 0.2;
    renderer.toneMappingExposure = 1.04;
  } else {
    const k = (t - 0.5) * 2;
    scene.background = new THREE.Color().lerpColors(new THREE.Color(0xf1e5d3), new THREE.Color(0x2d3544), k);
    sun.color.lerpColors(new THREE.Color(0xffbe7b), new THREE.Color(0x9ab0db), k);
    sun.position.set(18 - k * 34, 14 - k * 6, 16 + k * 4);
    sun.intensity = 1.25 - k * 0.65;
    hemi.intensity = 0.85 - k * 0.4;
    renderer.toneMappingExposure = 1.06 - k * 0.16;
  }
  if (scene.fog instanceof THREE.Fog) {
    scene.fog.color.copy(scene.background as THREE.Color);
  }
  renderer.shadowMap.needsUpdate = true;
}

function applyMaterialTheme(
  built: BuiltBuildingScene,
  extMat: ExteriorMaterialKey,
  intFinish: InteriorFinishKey,
  intStyle: string,
) {
  const { materials } = built;
  if (extMat === "brick") {
    materials.wallExterior.color.setHex(0xb96846);
    materials.wallExterior.roughness = 0.9;
    materials.parapet.color.setHex(0xc88a68);
  } else if (extMat === "teak") {
    materials.wallExterior.color.setHex(0xd4b692);
    materials.wallExterior.roughness = 0.8;
    materials.parapet.color.setHex(0x8a5b32);
    materials.doorLeaf.color.setHex(0x6e4321);
  } else {
    materials.wallExterior.color.setHex(0xe9e1d2);
    materials.wallExterior.roughness = 0.86;
    materials.parapet.color.setHex(0xdcd3c3);
    materials.doorLeaf.color.setHex(0x85522a);
  }

  if (intFinish === "linen") {
    materials.floorLiving.color.setHex(0xece6da);
    materials.wallInterior.color.setHex(0xf3efe8);
    materials.furnitureFabric.color.setHex(0xc9bfa9);
  } else if (intFinish === "stone") {
    materials.floorLiving.color.setHex(0xd8d2c6);
    materials.wallInterior.color.setHex(0xe7e2d8);
    materials.furnitureFabric.color.setHex(0x6b7068);
  } else {
    materials.floorLiving.color.setHex(0xdac29e);
    materials.wallInterior.color.setHex(0xeee8de);
    materials.furnitureFabric.color.setHex(0xb8ac96);
  }

  if (intStyle === "Classic timber") {
    materials.furnitureWood.color.setHex(0x6f4b2c);
  } else if (intStyle === "Soft contemporary") {
    materials.furnitureWood.color.setHex(0x9a846b);
  } else {
    materials.furnitureWood.color.setHex(0x8d633d);
  }
}

export function BuildingViewer3D() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const { state, activeModel, selectOption, updateState, applyEditCommand } = useStudio();

  const initialTab: ViewerTab =
    searchParams.get("tab") === "interior" ? "interior" : "exterior";
  const [tab, setTab] = useState<ViewerTab>(initialTab);
  const [subMode, setSubMode] = useState<SubMode>("3d");
  const [walkthrough, setWalkthrough] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [extPreset, setExtPreset] = useState<ExteriorPreset>("front");
  const [roomKind, setRoomKind] = useState<"living" | "kitchen" | "bedroom">("living");
  const [meta, setMeta] = useState<SceneMetadata | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [askBusy, setAskBusy] = useState(false);
  const [askReply, setAskReply] = useState<string | null>(null);
  const [renderModalOpen, setRenderModalOpen] = useState(false);
  const [renderBusy, setRenderBusy] = useState(false);
  const [renderBatch, setRenderBatch] = useState<RenderViewsResponse | null>(null);

  const containerRef = useRef<HTMLDivElement | null>(null);
  const sceneRef = useRef<THREE.Scene | null>(null);
  const builtRef = useRef<BuiltBuildingScene | null>(null);
  const orbitRef = useRef<OrbitControls | null>(null);
  const fpRef = useRef<FirstPersonController | null>(null);
  const cameraRef = useRef<THREE.PerspectiveCamera | null>(null);
  const rendererRef = useRef<THREE.WebGLRenderer | null>(null);
  const sunRef = useRef<THREE.DirectionalLight | null>(null);
  const hemiRef = useRef<THREE.HemisphereLight | null>(null);

  useEffect(() => {
    const q = searchParams.get("tab");
    if (q === "interior" || q === "exterior") {
      setTab(q);
      setSubMode("3d");
      setWalkthrough(false);
    }
  }, [searchParams]);

  const model = activeModel;
  const groundFloor = model.floors[0];
  const selectedRoom = useMemo(
    () => pickRoomByKind(groundFloor, roomKind) ?? (groundFloor.rooms ?? [])[0],
    [groundFloor, roomKind],
  );

  const moveCameraToPreset = (preset: ExteriorPreset | "elevation") => {
    const camera = cameraRef.current;
    const orbit = orbitRef.current;
    const built = builtRef.current;
    if (!camera || !orbit || !built) return;
    const w = model.plot.width_mm;
    const d = model.plot.depth_mm;
    const hMm = built.metadata.building_height_m * 1000;
    const center = modelToThree(w / 2, d / 2, hMm * 0.42);
    const span = Math.max(w, d) * 0.00145;

    if (preset === "elevation") {
      camera.position.set(center.x, center.y + 0.5, center.z + span * 1.38);
    } else if (preset === "garden") {
      camera.position.set(center.x - span * 0.72, Math.max(6, span * 0.55), center.z - span * 0.92);
    } else if (preset === "side") {
      camera.position.set(center.x + span * 1.25, Math.max(5.5, span * 0.48), center.z + span * 0.25);
    } else if (preset === "aerial") {
      camera.position.set(center.x + span * 0.55, Math.max(14, span * 1.15), center.z + span * 0.75);
    } else {
      camera.position.set(center.x + span * 0.62, Math.max(5.2, span * 0.36), center.z + span * 1.15);
    }
    orbit.target.copy(center);
    orbit.update();
  };

  const focusCameraOnRoom = () => {
    const camera = cameraRef.current;
    const orbit = orbitRef.current;
    if (!camera || !orbit || !selectedRoom) return;
    const bounds = polygonBoundsMm(selectedRoom.polygon);
    const c = polygonCentroidMm(selectedRoom.polygon);
    const zEye = groundFloor.elevation_mm + 1650;
    camera.position.copy(
      modelToThree(bounds.minX + bounds.width * 0.22, bounds.minY + bounds.height * 0.22, zEye),
    );
    orbit.target.copy(
      modelToThree(c.x + bounds.width * 0.2, c.y + bounds.height * 0.2, groundFloor.elevation_mm + 1150),
    );
    orbit.update();
  };

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0xf1e5d3);
    scene.fog = new THREE.Fog(0xf1e5d3, 30, 80);
    sceneRef.current = scene;

    const width = container.clientWidth || 800;
    const height = container.clientHeight || 520;
    const camera = new THREE.PerspectiveCamera(48, width / height, 0.1, 140);
    cameraRef.current = camera;

    const renderer = new THREE.WebGLRenderer({
      antialias: true,
      powerPreference: "high-performance",
      preserveDrawingBuffer: true,
    });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
    renderer.setSize(width, height);
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFShadowMap;
    renderer.shadowMap.autoUpdate = false;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.05;
    container.innerHTML = "";
    container.appendChild(renderer.domElement);
    rendererRef.current = renderer;

    const hemi = new THREE.HemisphereLight(0xfffaf0, 0xbcae97, 0.85);
    scene.add(hemi);
    hemiRef.current = hemi;
    const sun = new THREE.DirectionalLight(0xffcf94, 1.25);
    sun.position.set(18, 18, 16);
    sun.castShadow = true;
    sun.shadow.mapSize.set(1024, 1024);
    sun.shadow.camera.near = 2;
    sun.shadow.camera.far = 75;
    sun.shadow.camera.left = -24;
    sun.shadow.camera.right = 24;
    sun.shadow.camera.top = 24;
    sun.shadow.camera.bottom = -24;
    scene.add(sun);
    sunRef.current = sun;

    const orbit = new OrbitControls(camera, renderer.domElement);
    orbit.enableDamping = true;
    orbit.dampingFactor = 0.08;
    orbit.maxPolarAngle = Math.PI / 2 - 0.02;
    orbit.minDistance = 0.8;
    orbit.maxDistance = 60;
    orbitRef.current = orbit;

    const fp = new FirstPersonController(camera);
    fpRef.current = fp;

    const built = buildBuildingScene(model);
    scene.add(built.root);
    builtRef.current = built;
    setMeta(built.metadata);

    applyMaterialTheme(built, state.exteriorMaterial, state.interiorFinish, state.interiorStyle);
    applyLighting(scene, sun, hemi, renderer, state.lightingValue);

    const onResize = () => {
      const w = container.clientWidth || 800;
      const h = container.clientHeight || 520;
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
    };
    window.addEventListener("resize", onResize);

    let rafId = 0;
    let lastTime = performance.now();
    const animate = (now: number) => {
      rafId = requestAnimationFrame(animate);
      const dt = (now - lastTime) / 1000;
      lastTime = now;
      if (orbit.enabled) orbit.update();
      else fp.update(dt);
      renderer.render(scene, camera);
    };
    rafId = requestAnimationFrame(animate);

    return () => {
      cancelAnimationFrame(rafId);
      window.removeEventListener("resize", onResize);
      orbit.dispose();
      fp.detach();
      built.dispose();
      renderer.dispose();
      builtRef.current = null;
      orbitRef.current = null;
      fpRef.current = null;
      cameraRef.current = null;
      rendererRef.current = null;
      sceneRef.current = null;
      sunRef.current = null;
      hemiRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [model]);

  useEffect(() => {
    const built = builtRef.current;
    if (!built) return;
    applyMaterialTheme(built, state.exteriorMaterial, state.interiorFinish, state.interiorStyle);
  }, [state.exteriorMaterial, state.interiorFinish, state.interiorStyle]);

  useEffect(() => {
    if (!sceneRef.current || !sunRef.current || !hemiRef.current || !rendererRef.current) return;
    applyLighting(sceneRef.current, sunRef.current, hemiRef.current, rendererRef.current, state.lightingValue);
  }, [state.lightingValue]);

  useEffect(() => {
    const built = builtRef.current;
    if (!built || walkthrough) return;
    if (tab === "exterior") {
      built.roofGroup.visible = true;
      built.floorGroups.forEach((grp) => {
        grp.visible = true;
      });
      moveCameraToPreset(subMode === "alt" ? "elevation" : extPreset);
    } else {
      built.roofGroup.visible = false;
      built.floorGroups.forEach((grp, idx) => {
        grp.visible = idx === 0;
      });
      focusCameraOnRoom();
    }
    if (rendererRef.current) rendererRef.current.shadowMap.needsUpdate = true;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab, subMode, extPreset, roomKind, model, walkthrough]);

  useEffect(() => {
    const orbit = orbitRef.current;
    const fp = fpRef.current;
    const renderer = rendererRef.current;
    const built = builtRef.current;
    if (!orbit || !fp || !renderer || !built) return;

    if (!walkthrough) {
      fp.detach();
      orbit.enabled = true;
      return;
    }

    orbit.enabled = false;
    built.floorGroups.forEach((grp) => {
      grp.visible = true;
    });
    const r = selectedRoom ?? (groundFloor.rooms ?? [])[0];
    if (!r) return;
    const c = polygonCentroidMm(r.polygon);
    fp.enter(
      modelToThree(c.x, c.y, groundFloor.elevation_mm + 1650),
      modelToThree(model.plot.width_mm / 2, model.plot.depth_mm / 2, groundFloor.elevation_mm + 1600),
    );
    fp.attach(renderer.domElement);
  }, [walkthrough, selectedRoom, groundFloor, model]);

  const handleExportGltf = async (binary: boolean) => {
    const built = builtRef.current;
    if (!built) return;
    setStatusMsg(`Exporting .${binary ? "glb" : "gltf"}…`);
    try {
      await downloadGltf(built.root, model.project.id, binary);
      setStatusMsg(`Exported ${model.project.id}.${binary ? "glb" : "gltf"}`);
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Export failed.");
    }
  };

  const captureSnapshot = () => {
    const renderer = rendererRef.current;
    if (!renderer) return;
    const url = renderer.domElement.toDataURL("image/png");
    const a = document.createElement("a");
    a.href = url;
    a.download = `${model.project.id}-${tab}-view.png`;
    a.click();
    setStatusMsg("Snapshot downloaded.");
  };

  const generateFiveViews = async () => {
    setRenderModalOpen(true);
    setRenderBusy(true);
    setStatusMsg(null);
    try {
      const res = await fetch(`${API_BASE}/api/studio/render-views`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          model,
          style: state.styleKey.replace("-", " "),
          width_px: 480,
          height_px: 300,
          include_roof: true,
        }),
      });
      if (!res.ok) throw new Error(`Render API failed (${res.status})`);
      setRenderBatch((await res.json()) as RenderViewsResponse);
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Could not render 5 views.");
    } finally {
      setRenderBusy(false);
    }
  };

  const roomFurniture = useMemo(() => {
    const all = groundFloor.furniture ?? [];
    if (!selectedRoom) return all.slice(0, 4);
    const byId = all.filter((f) => f.room_id === selectedRoom.id);
    if (byId.length > 0) return byId;
    const b = polygonBoundsMm(selectedRoom.polygon);
    const inside = all.filter(
      (f) => f.position.x >= b.minX && f.position.x <= b.maxX && f.position.y >= b.minY && f.position.y <= b.maxY,
    );
    return inside.length > 0 ? inside : all.slice(0, 3);
  }, [groundFloor, selectedRoom]);

  const handleAsk = async (prompt: string) => {
    const low = prompt.toLowerCase();
    // Instant local swatch/lighting commands
    if (low === "brick" || (low.includes("brick") && !low.includes("wall") && !low.includes("wider"))) {
      updateState({ exteriorMaterial: "brick" });
      setAskReply("Switched exterior material swatch to Brick.");
      return;
    }
    if (low.includes("warmer") || low.includes("teak")) {
      updateState(tab === "exterior" ? { exteriorMaterial: "teak", lightingValue: 70 } : { interiorFinish: "oak", lightingValue: 70 });
      setAskReply("Applied warmer timber palette and golden-hour sun.");
      return;
    }
    if (low.includes("linen") && !low.includes("wider")) {
      updateState({ interiorFinish: "linen", lightingValue: 38 });
      setAskReply("Applied Linen interior finish with brighter daylight.");
      return;
    }
    if (low.includes("stone") && !low.includes("wider")) {
      updateState(tab === "exterior" ? { exteriorMaterial: "limestone" } : { interiorFinish: "stone" });
      setAskReply("Applied honed Limestone/Stone finish.");
      return;
    }
    if (low.includes("dusk") || low.includes("sunset") || low.includes("night")) {
      updateState({ lightingValue: 92 });
      setAskReply("Adjusted Three.js sun light to Dusk.");
      return;
    }

    // Geometry/opening edits go directly through live backend EditSession!
    setAskBusy(true);
    try {
      const outcome = await applyEditCommand(prompt);
      setAskReply(`[${outcome.status}] ${outcome.message}`);
    } catch (err) {
      setAskReply(err instanceof Error ? err.message : "Could not reach /api/studio/edit.");
    } finally {
      setAskBusy(false);
    }
  };

  const setWalkMove = (forward: number, right: number) => {
    if (fpRef.current) {
      fpRef.current.virtualInput.forward = forward;
      fpRef.current.virtualInput.right = right;
    }
  };

  const inspector =
    tab === "exterior" ? (
      <>
        <div className="inspector-top">
          <span className="eyebrow">Exterior</span>
          <h2 className="serif-title">{state.projectName}</h2>
          <span className="inspector-subtitle">
            <SiteIcon size={15} />
            <span>{state.locationLabel}</span>
          </span>
        </div>

        <div className="inspector-section">
          <h3 className="inspector-section-title">Design options</h3>
          <div className="segmented-abc" role="group" aria-label="Design options">
            {(["A", "B", "C"] as OptionKey[]).map((opt) => (
              <button
                key={opt}
                type="button"
                className={state.optionKey === opt ? "active" : ""}
                onClick={() => selectOption(opt)}
              >
                {opt}
              </button>
            ))}
          </div>
          {meta && (
            <span className="helper">
              Live 3D · {meta.doors.length} doors · {meta.windows.length} windows · {meta.triangle_count.toLocaleString()} tris
            </span>
          )}
        </div>

        <div className="inspector-section">
          <h3 className="inspector-section-title">Materials</h3>
          <div className="swatch-grid">
            {EXTERIOR_SWATCHES.map((sw) => (
              <button
                key={sw.key}
                type="button"
                className={`swatch-btn ${state.exteriorMaterial === sw.key ? "active" : ""}`}
                onClick={() => updateState({ exteriorMaterial: sw.key })}
              >
                <img src={sw.img} alt={sw.label} className="swatch-square" style={{ objectFit: "cover" }} />
                <span>{sw.label}</span>
              </button>
            ))}
          </div>
        </div>

        <div className="inspector-section">
          <h3 className="inspector-section-title">Lighting</h3>
          <div style={{ display: "inline-flex", alignItems: "center", gap: 8, fontSize: "0.9rem", color: "var(--ink-secondary)" }}>
            <SunIcon size={17} style={{ color: "var(--terracotta)" }} />
            <span>{lightingLabel(state.lightingValue)}</span>
          </div>
          <input
            type="range"
            min={0}
            max={100}
            className="studio-slider"
            aria-label="Sun lighting time of day"
            value={state.lightingValue}
            onChange={(e) => updateState({ lightingValue: Number(e.target.value) })}
          />
        </div>

        <button type="button" className="btn btn-sm" onClick={() => void generateFiveViews()}>
          <SparkleIcon size={15} />
          <span>5-view concept renders</span>
        </button>

        <div className="inspector-spacer" />

        <AskArchMindCard
          placeholder='Describe a change (e.g. "brick" or "widen kitchen 2 ft")'
          busy={askBusy}
          reply={askReply}
          onSubmit={handleAsk}
        />
      </>
    ) : (
      <>
        <div className="inspector-top">
          <span className="eyebrow">Interior</span>
          <h2 className="serif-title">{selectedRoom?.name ?? "Living room"}</h2>
          <span className="inspector-subtitle">
            <LayersIcon size={15} />
            <span>{groundFloor.name}</span>
          </span>
        </div>

        <div className="inspector-section">
          <h3 className="inspector-section-title">Style</h3>
          <select
            className="studio-select"
            aria-label="Interior style"
            value={state.interiorStyle}
            onChange={(e) => updateState({ interiorStyle: e.target.value })}
          >
            <option value="Warm minimal">Warm minimal</option>
            <option value="Soft contemporary">Soft contemporary</option>
            <option value="Classic timber">Classic timber</option>
          </select>
        </div>

        <div className="inspector-section">
          <h3 className="inspector-section-title">Finishes</h3>
          <div className="swatch-grid">
            {INTERIOR_SWATCHES.map((sw) => (
              <button
                key={sw.key}
                type="button"
                className={`swatch-btn ${state.interiorFinish === sw.key ? "active" : ""}`}
                onClick={() => updateState({ interiorFinish: sw.key })}
              >
                <img src={sw.img} alt={sw.label} className="swatch-square" style={{ objectFit: "cover" }} />
                <span>{sw.label}</span>
              </button>
            ))}
          </div>
        </div>

        <div className="inspector-section">
          <h3 className="inspector-section-title">Furniture</h3>
          <div className="space-list" style={{ maxHeight: 160 }}>
            {roomFurniture.map((f, i) => (
              <button
                key={f.id}
                type="button"
                className="space-row"
                onClick={() => setAskReply(`${f.label}: ${f.width_mm} × ${f.depth_mm} × ${f.height_mm} mm`)}
              >
                <span className="space-row-left">
                  {i % 2 === 0 ? <SofaIcon size={16} /> : <CoffeeTableIcon size={16} />}
                  <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                    {f.label}
                  </span>
                </span>
                <ChevronRightIcon size={15} />
              </button>
            ))}
          </div>
        </div>

        <div className="inspector-spacer" />

        <AskArchMindCard
          placeholder="Try a warmer palette or room edit..."
          busy={askBusy}
          reply={askReply}
          onSubmit={handleAsk}
        />
      </>
    );

  return (
    <StudioShell
      activeTab={tab}
      stageMode="bleed"
      inspector={expanded ? undefined : inspector}
      extraExportItems={
        <>
          <button type="button" className="popover-item" onClick={() => void handleExportGltf(true)}>
            <span>3D Binary (.glb)</span>
            <span className="helper">Three.js</span>
          </button>
          <button type="button" className="popover-item" onClick={() => void handleExportGltf(false)}>
            <span>3D JSON (.gltf)</span>
            <span className="helper">glTF 2.0</span>
          </button>
        </>
      }
    >
      <div className="hero-3d-shell">
        <div className="hero-3d-viewport">
          <div ref={containerRef} className="viewer-canvas" />

          {tab === "interior" && subMode === "alt" && (
            <div
              style={{
                position: "absolute",
                inset: 0,
                background: "rgba(250, 248, 244, 0.94)",
                padding: "76px 24px 80px",
                overflowY: "auto",
                zIndex: 8,
              }}
            >
              <h3 className="serif-title" style={{ fontSize: "1.5rem", marginBottom: 12 }}>
                Furniture Schedule — {selectedRoom?.name ?? groundFloor.name}
              </h3>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 12 }}>
                {roomFurniture.map((item) => (
                  <div key={item.id} className="panel" style={{ padding: 14 }}>
                    <strong>{item.label}</strong>
                    <span className="helper">{item.category}</span>
                    <div className="kv-row" style={{ marginTop: 8 }}>
                      <span className="kv-key">W × D × H</span>
                      <span className="kv-val">{item.width_mm} × {item.depth_mm} × {item.height_mm} mm</span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {subMode === "compare" && (
            <div
              style={{
                position: "absolute",
                inset: 0,
                background: "rgba(250, 248, 244, 0.94)",
                padding: "76px 24px 24px",
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))",
                gap: 14,
                alignContent: "start",
                zIndex: 8,
              }}
            >
              {STUDIO_OPTIONS.map((opt) => {
                const target = state.modelsByOption?.[opt.option] ?? opt.model;
                return (
                  <button
                    key={opt.option}
                    type="button"
                    className="panel"
                    style={{
                      padding: 16,
                      textAlign: "left",
                      cursor: "pointer",
                      borderColor: state.optionKey === opt.option ? "var(--accent)" : "var(--line)",
                    }}
                    onClick={() => {
                      selectOption(opt.option);
                      setSubMode("3d");
                    }}
                  >
                    <span className="eyebrow">Option {opt.option}</span>
                    <h3 className="serif-title" style={{ fontSize: "1.4rem", marginTop: 4 }}>{target.project.name}</h3>
                    <p className="helper">{target.floors.length} storey(s) · {target.plot.width_mm} × {target.plot.depth_mm} mm</p>
                    <span className="pill pill-accent" style={{ marginTop: 8 }}>
                      {target.floors.reduce((s, f) => s + (f.doors ?? []).length, 0)} doors ·{" "}
                      {target.floors.reduce((s, f) => s + (f.windows ?? []).length, 0)} windows
                    </span>
                  </button>
                );
              })}
            </div>
          )}

          <div style={{ position: "absolute", top: 18, left: "50%", transform: "translateX(-50%)", zIndex: 12 }}>
            <div className="float-pills">
              <button type="button" className={subMode === "3d" ? "active" : ""} onClick={() => setSubMode("3d")}>
                3D view
              </button>
              <button type="button" className={subMode === "alt" ? "active" : ""} onClick={() => setSubMode("alt")}>
                {tab === "exterior" ? "Elevation" : "Furniture"}
              </button>
              <button type="button" className={subMode === "compare" ? "active" : ""} onClick={() => setSubMode("compare")}>
                Compare
              </button>
            </div>
          </div>

          <button
            type="button"
            className="float-circle-btn"
            style={{ position: "absolute", top: 18, right: 18, zIndex: 12 }}
            aria-label={expanded ? "Show inspector" : "Expand 3D stage"}
            onClick={() => setExpanded((v) => !v)}
          >
            <ExpandIcon size={16} />
          </button>

          <div style={{ position: "absolute", bottom: 18, left: 18, zIndex: 12 }}>
            {tab === "exterior" ? (
              <select
                aria-label="Camera preset"
                className="float-select-pill"
                value={extPreset}
                onChange={(e) => {
                  const p = e.target.value as ExteriorPreset;
                  setExtPreset(p);
                  setWalkthrough(false);
                  if (p === "dusk") updateState({ lightingValue: 92 });
                  else if (state.lightingValue > 80) updateState({ lightingValue: 68 });
                }}
              >
                <option value="front">Front view</option>
                <option value="garden">Garden / Rear</option>
                <option value="side">Side elevation</option>
                <option value="aerial">Aerial</option>
                <option value="dusk">Dusk</option>
              </select>
            ) : (
              <select
                aria-label="Select room"
                className="float-select-pill"
                value={roomKind}
                onChange={(e) => {
                  setRoomKind(e.target.value as "living" | "kitchen" | "bedroom");
                  setWalkthrough(false);
                }}
              >
                <option value="living">Living room</option>
                <option value="kitchen">Kitchen</option>
                <option value="bedroom">Bedroom</option>
              </select>
            )}
          </div>

          <div style={{ position: "absolute", bottom: 18, left: "50%", transform: "translateX(-50%)", zIndex: 12 }}>
            <div className="dark-cam-bar" role="toolbar" aria-label="3D camera controls">
              <button type="button" title="Reset view" onClick={() => (tab === "exterior" ? moveCameraToPreset("front") : focusCameraOnRoom())}>
                <PanIcon size={17} />
              </button>
              <button type="button" className={!walkthrough ? "active" : ""} title="Orbit mode" onClick={() => setWalkthrough(false)}>
                <OrbitIcon size={17} />
              </button>
              <button
                type="button"
                title="Zoom closer"
                onClick={() => {
                  const cam = cameraRef.current;
                  const orb = orbitRef.current;
                  if (cam && orb) {
                    cam.position.lerp(orb.target, 0.2);
                    orb.update();
                  }
                }}
              >
                <ZoomIcon size={17} />
              </button>
              <button type="button" title="Cycle lighting" onClick={() => updateState({ lightingValue: (state.lightingValue + 30) % 100 })}>
                <SunIcon size={17} />
              </button>
              <button type="button" title="Save snapshot PNG" onClick={captureSnapshot}>
                <CameraIcon size={17} />
              </button>
            </div>
          </div>

          {walkthrough && (
            <div className="walk-pad" aria-label="Walkthrough movement controls">
              <div className="walk-hint">Drag to look · WASD / pad</div>
              <div className="walk-grid">
                <span />
                <button type="button" className="btn btn-sm" onPointerDown={() => setWalkMove(1, 0)} onPointerUp={() => setWalkMove(0, 0)} onPointerLeave={() => setWalkMove(0, 0)}>▲</button>
                <span />
                <button type="button" className="btn btn-sm" onPointerDown={() => setWalkMove(0, -1)} onPointerUp={() => setWalkMove(0, 0)} onPointerLeave={() => setWalkMove(0, 0)}>◀</button>
                <button type="button" className="btn btn-sm" onPointerDown={() => setWalkMove(-1, 0)} onPointerUp={() => setWalkMove(0, 0)} onPointerLeave={() => setWalkMove(0, 0)}>▼</button>
                <button type="button" className="btn btn-sm" onPointerDown={() => setWalkMove(0, 1)} onPointerUp={() => setWalkMove(0, 0)} onPointerLeave={() => setWalkMove(0, 0)}>▶</button>
              </div>
            </div>
          )}

          {statusMsg && (
            <div
              style={{
                position: "absolute",
                top: 18,
                left: 18,
                background: "rgba(255,255,255,0.92)",
                padding: "6px 12px",
                borderRadius: 999,
                border: "1px solid var(--line)",
                fontSize: "0.78rem",
                zIndex: 12,
              }}
            >
              {statusMsg}
            </div>
          )}
        </div>

        <div className="hero-strip">
          <div className="thumb-strip">
            {tab === "exterior" ? (
              <>
                <button
                  type="button"
                  className={`thumb-card ${extPreset === "front" && state.lightingValue < 80 ? "active" : ""}`}
                  onClick={() => {
                    setWalkthrough(false);
                    setSubMode("3d");
                    setExtPreset("front");
                    updateState({ lightingValue: 68 });
                  }}
                >
                  <div className="thumb-box" style={{ background: "linear-gradient(135deg, #c9b9a3, #6e6353)" }}>
                    Live 3D
                  </div>
                  <span className="thumb-label">Front</span>
                </button>
                <button
                  type="button"
                  className={`thumb-card ${extPreset === "garden" ? "active" : ""}`}
                  onClick={() => {
                    setWalkthrough(false);
                    setSubMode("3d");
                    setExtPreset("garden");
                    updateState({ lightingValue: 55 });
                  }}
                >
                  <div className="thumb-box" style={{ background: "linear-gradient(135deg, #8ea07d, #3a4f38)" }}>
                    Live 3D
                  </div>
                  <span className="thumb-label">Garden</span>
                </button>
                <button
                  type="button"
                  className={`thumb-card ${extPreset === "dusk" || state.lightingValue >= 80 ? "active" : ""}`}
                  onClick={() => {
                    setWalkthrough(false);
                    setSubMode("3d");
                    setExtPreset("dusk");
                    updateState({ lightingValue: 92 });
                  }}
                >
                  <div className="thumb-box" style={{ background: "linear-gradient(135deg, #525c73, #232834)" }}>
                    Live 3D
                  </div>
                  <span className="thumb-label">Dusk</span>
                </button>
              </>
            ) : (
              (["living", "kitchen", "bedroom"] as const).map((rk) => (
                <button
                  key={rk}
                  type="button"
                  className={`thumb-card ${roomKind === rk ? "active" : ""}`}
                  onClick={() => {
                    setWalkthrough(false);
                    setSubMode("3d");
                    setRoomKind(rk);
                    router.replace("/viewer?tab=interior");
                  }}
                >
                  <div
                    className="thumb-box"
                    style={{
                      background:
                        rk === "living"
                          ? "linear-gradient(135deg, #c7b194, #6a5640)"
                          : rk === "kitchen"
                            ? "linear-gradient(135deg, #a67c52, #4d3724)"
                            : "linear-gradient(135deg, #b8ab9a, #5c544a)",
                    }}
                  >
                    Live 3D
                  </div>
                  <span className="thumb-label">
                    {rk === "living" ? "Living room" : rk === "kitchen" ? "Kitchen" : "Bedroom"}
                  </span>
                </button>
              ))
            )}
          </div>

          <button type="button" className={`walkthrough-btn ${walkthrough ? "active" : ""}`} onClick={() => setWalkthrough((v) => !v)}>
            <WalkIcon size={19} />
            <span>{walkthrough ? "Exit walk" : "Walkthrough"}</span>
          </button>
        </div>
      </div>

      {/* 5-View Geometry-Locked Illustrative Concept Renders Modal */}
      {renderModalOpen && (
        <div className="modal-backdrop" onClick={() => setRenderModalOpen(false)}>
          <div className="modal-card" style={{ maxWidth: 880 }} onClick={(e) => e.stopPropagation()}>
            <div className="card-head">
              <div>
                <span className="eyebrow">ILLUSTRATIVE — Depth &amp; Edge Conditioned</span>
                <h2 className="serif-title" style={{ fontSize: "1.6rem" }}>
                  5-view geometry-locked renders
                </h2>
              </div>
              <button type="button" className="btn btn-sm" onClick={() => setRenderModalOpen(false)}>
                Close
              </button>
            </div>

            {renderBusy && <div className="helper">Rendering 5 views with depth + edge alignment checks…</div>}
            {renderBatch && (
              <>
                <div className="helper">
                  Adapter: <strong>{renderBatch.adapter_name}</strong> · All views locked:{" "}
                  <strong>{renderBatch.all_views_aligned ? "YES" : "NO"}</strong> · {renderBatch.illustrative_label}
                </div>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))", gap: 12 }}>
                  {renderBatch.views.map((v) => (
                    <div key={v.camera_id} className="panel">
                      {v.image_data_url && (
                        <img src={v.image_data_url} alt={v.label} style={{ width: "100%", display: "block" }} />
                      )}
                      <div style={{ padding: 10 }}>
                        <div className="card-head">
                          <strong style={{ fontSize: "0.86rem" }}>{v.label}</strong>
                          <span className={`pill ${v.alignment.passed ? "pill-ok" : "pill-warn"}`}>
                            Lock {Math.round(v.alignment.opening_lock_score * 100)}%
                          </span>
                        </div>
                        <span className="helper">
                          Edge recall: {Math.round(v.alignment.edge_recall * 100)}% · ILLUSTRATIVE
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </StudioShell>
  );
}
