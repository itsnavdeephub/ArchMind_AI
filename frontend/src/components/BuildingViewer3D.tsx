"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import {
  API_BASE,
  isConversationalProposalPrompt,
  type BalconyRailingDto,
  type CeilingStyleDto,
  type CyclesWalkthroughKeyframeDto,
  type CyclesWalkthroughPlanDto,
  type ExteriorDesignPlanDto,
  type ExteriorMaterialKeyDto,
  type FacadeMaterialPresetDto,
  type FacadeStyleKeyDto,
  type FacadeStylePresetDto,
  type GateTypeDto,
  type InteriorDesignResponseDto,
  type KitchenLayoutDto,
  type LandscapePresetDto,
  type PalettePresetDto,
  type ParkingSurfaceDto,
  type RenderViewsResponse,
  type RoomInteriorPlanDto,
  type TerraceFeatureDto,
  type WallTextureDto,
} from "../lib/studioApi";
import {
  polygonBoundsMm,
  polygonCentroidMm,
  STUDIO_OPTIONS,
  type OptionKey,
} from "../lib/studioModels";
import { downloadGltf, exportObjectToGltf } from "../three/exportGltf";
import { computeCameraPreset } from "../three/cameraPresets";
import { buildExteriorDecor, type BuiltExteriorDecor } from "../three/exteriorBuilder";
import { makePbrSet, makeWallTexture, type PbrTextureSet } from "../three/proceduralTextures";
import { buildProceduralSkyEnv, type ProceduralSkyResult, type SkyMode } from "../three/skyEnvironment";
import { buildStreetContext, type BuiltStreetContext } from "../three/streetContext";
import {
  buildBuildingScene,
  MM_TO_M,
  modelToThree,
  type BuiltBuildingScene,
  type SceneMetadata,
} from "../three/sceneBuilder";
import { FirstPersonController } from "../three/walkthrough";
import { AskArchMindCard } from "./AskArchMindCard";
import { CyclesRenderModal } from "./CyclesRenderModal";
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
} from "./StudioProvider";
import { StudioShell } from "./StudioShell";

type ViewerTab = "exterior" | "interior";
type SubMode = "3d" | "alt" | "compare";
type ExteriorPreset = "front" | "garden" | "side" | "aerial" | "dusk";

const EXTERIOR_SWATCHES: Array<{ key: ExteriorMaterialKey; label: string; img?: string; hex: string }> = [
  { key: "limestone", label: "Limestone", img: "/images/swatch-limestone.jpg", hex: "#e9e1d2" },
  { key: "brick", label: "Brick", img: "/images/swatch-brick.jpg", hex: "#b96846" },
  { key: "teak", label: "Teak", img: "/images/swatch-teak.jpg", hex: "#8a5b32" },
  { key: "basalt", label: "Basalt", hex: "#5a6269" },
  { key: "sandstone", label: "Sandstone", hex: "#d8b288" },
  { key: "lime_plaster", label: "Plaster", hex: "#f3f0e8" },
];

const FALLBACK_FACADE_STYLES: FacadeStylePresetDto[] = [
  {
    key: "indian_contemporary",
    name: "Indian Contemporary",
    region_note: "Climate-responsive Indian residential",
    description: "Deep chajja sunshades, terracotta jali screens & warm teak louvers.",
    default_material: "limestone",
    default_gate: "timber_louvre",
    default_railing: "terracotta_jali",
    default_terrace: "pergola_garden",
    default_landscape: "lush_courtyard",
    has_jali_screens: true,
    has_chajja_overhangs: true,
    has_timber_louvers: true,
    has_pitched_eaves: false,
    has_stone_banding: true,
    recommended_kelvin: 2700,
  },
];

function lightingModeOf(v: number): "day" | "golden" | "night" {
  if (v < 28) return "day";
  if (v < 72) return "golden";
  return "night";
}

const FALLBACK_PALETTES: PalettePresetDto[] = [
  {
    key: "warm_minimal",
    name: "Warm Minimal",
    description: "Cream lime plaster, honey oak & oatmeal linen.",
    wall_hex: "#efeae1",
    floor_hex: "#dac29e",
    accent_hex: "#b45f2d",
    wood_hex: "#8d633d",
    fabric_hex: "#c9bfa9",
    ceiling_hex: "#f7f4ee",
    wall_texture: "lime_plaster",
    recommended_kelvin: 3000,
  },
];

function lightingLabel(v: number): string {
  if (v < 28) return "Day";
  if (v < 72) return "Golden hour";
  return "Night";
}

/** Compute a flattering 3/4 front-raking sun direction facing plot.road_side so front walls are never backlit black! */
function sunVectorForRoadSide(roadSide: string, t: number): THREE.Vector3 {
  const base =
    roadSide === "north"
      ? { fx: 0, fz: -1 }
      : roadSide === "east"
        ? { fx: 1, fz: 0 }
        : roadSide === "west"
          ? { fx: -1, fz: 0 }
          : { fx: 0, fz: 1 };
  const rx = -base.fz;
  const rz = base.fx;
  // Sweep smoothly from raking right (day) -> low warm 3/4 left-front (golden) -> cool moon high-back (night)
  const elev = t < 0.5 ? 26 - t * 22 : Math.max(8, 15 - (t - 0.5) * 14);
  const sideBias = t < 0.72 ? 0.85 - t * 0.6 : -0.7;
  const frontBias = t < 0.72 ? 0.78 : -0.35;
  return new THREE.Vector3(
    (base.fx * frontBias + rx * sideBias) * 24,
    elev,
    (base.fz * frontBias + rz * sideBias) * 24,
  );
}

function applyLighting(
  scene: THREE.Scene,
  sun: THREE.DirectionalLight,
  fill: THREE.DirectionalLight | null,
  hemi: THREE.HemisphereLight,
  renderer: THREE.WebGLRenderer,
  val: number,
  roadSide: string,
  interiorLightsGroup: THREE.Group | null,
  exteriorLightsGroup?: THREE.Group | null,
  plotCenter?: THREE.Vector3,
) {
  const t = Math.max(0, Math.min(1, val / 100));
  const isNight = t >= 0.72;
  const offset = sunVectorForRoadSide(roadSide, t);
  const center = plotCenter ?? new THREE.Vector3(0, 0, 0);
  sun.position.copy(center).add(offset);
  if (fill) {
    // Cool opposite sky-bounce fill (no shadow map) so shadowed limestone/basalt walls never crush to flat black
    fill.position.set(center.x - offset.x * 0.8, 14, center.z - offset.z * 0.8);
  }
  if (t < 0.5) {
    const k = t * 2;
    scene.background = new THREE.Color().lerpColors(new THREE.Color(0xcbe0f2), new THREE.Color(0xf0d7b5), k);
    sun.color.lerpColors(new THREE.Color(0xfffaf0), new THREE.Color(0xffd093), k);
    sun.intensity = 1.95 - k * 0.25;
    if (fill) {
      fill.color.setHex(0xbcd6f0);
      fill.intensity = 0.58 - k * 0.08;
    }
    hemi.intensity = 1.05 - k * 0.1;
    renderer.toneMappingExposure = 1.08;
  } else {
    const k = (t - 0.5) * 2;
    scene.background = new THREE.Color().lerpColors(new THREE.Color(0xf0d1a8), new THREE.Color(0x162033), k);
    sun.color.lerpColors(new THREE.Color(0xffbe7b), new THREE.Color(0x88a4d4), k);
    sun.intensity = 1.7 - k * 1.25;
    if (fill) {
      fill.color.setHex(isNight ? 0x3b4d70 : 0xc6d4ea);
      fill.intensity = 0.5 - k * 0.28;
    }
    hemi.intensity = 0.92 - k * 0.58;
    renderer.toneMappingExposure = 1.08 - k * 0.14;
  }
  if (scene.fog instanceof THREE.Fog) {
    scene.fog.color.copy(scene.background as THREE.Color);
  }
  for (const grp of [interiorLightsGroup, exteriorLightsGroup]) {
    if (!grp) continue;
    grp.traverse((obj) => {
      if (obj instanceof THREE.PointLight) {
        obj.intensity = isNight ? 20.0 : 3.2;
      } else if (obj instanceof THREE.Mesh && obj.material instanceof THREE.MeshStandardMaterial && obj.material.emissiveIntensity > 0) {
        obj.material.emissiveIntensity = isNight ? 2.6 : 0.4;
      }
    });
  }
  renderer.shadowMap.needsUpdate = true;
}

export function BuildingViewer3D() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const {
    state,
    activeModel,
    availableOptions,
    selectOption,
    updateState,
    updateActiveModel,
    applyEditCommand,
    proposeConversationalEdit,
  } = useStudio();

  const initialTab: ViewerTab =
    searchParams.get("tab") === "interior" ? "interior" : "exterior";
  const [tab, setTab] = useState<ViewerTab>(initialTab);
  const [subMode, setSubMode] = useState<SubMode>("3d");
  const [walkthrough, setWalkthrough] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [extPreset, setExtPreset] = useState<ExteriorPreset>("front");
  const [activeFloorIdx, setActiveFloorIdx] = useState(0);
  const [selectedRoomId, setSelectedRoomId] = useState<string>("");
  const [selectedFurnId, setSelectedFurnId] = useState<string | null>(null);

  // Advanced Interior Designer state
  const [palettes, setPalettes] = useState<PalettePresetDto[]>(FALLBACK_PALETTES);
  const [paletteKey, setPaletteKey] = useState("warm_minimal");
  const [wallTexture, setWallTexture] = useState<WallTextureDto>("lime_plaster");
  const [ceilingStyle, setCeilingStyle] = useState<CeilingStyleDto>("cove_perimeter");
  const [kitchenLayout, setKitchenLayout] = useState<KitchenLayoutDto>("l_shape");
  const [roomPlans, setRoomPlans] = useState<Record<string, RoomInteriorPlanDto>>({});
  const [designBusy, setDesignBusy] = useState(false);

  // Advanced Exterior Designer state
  const [facadeStyles, setFacadeStyles] = useState<FacadeStylePresetDto[]>(FALLBACK_FACADE_STYLES);
  const [extMaterials, setExtMaterials] = useState<FacadeMaterialPresetDto[]>([]);
  const [facadeStyle, setFacadeStyle] = useState<FacadeStyleKeyDto>("indian_contemporary");
  const [wallHeightMm, setWallHeightMm] = useState(1800);
  const [gateType, setGateType] = useState<GateTypeDto>("timber_louvre");
  const [landscapePreset, setLandscapePreset] = useState<LandscapePresetDto>("lush_courtyard");
  const [balconyRailing, setBalconyRailing] = useState<BalconyRailingDto>("terracotta_jali");
  const [terraceFeature, setTerraceFeature] = useState<TerraceFeatureDto>("pergola_garden");
  const [parkingSurface, setParkingSurface] = useState<ParkingSurfaceDto>("cobble_paver");
  const [carportCanopy, setCarportCanopy] = useState(false);
  const [exteriorPlan, setExteriorPlan] = useState<ExteriorDesignPlanDto | null>(null);
  const [extBusy, setExtBusy] = useState(false);
  const [renderPassTab, setRenderPassTab] = useState<"stylized" | "depth" | "edge">("stylized");
  const [controlnetReady, setControlnetReady] = useState(false);
  const [presentationMode, setPresentationMode] = useState(false);
  const [showSupportDebug, setShowSupportDebug] = useState(false);
  const [unsupportedCount, setUnsupportedCount] = useState(0);

  const [meta, setMeta] = useState<SceneMetadata | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [askBusy, setAskBusy] = useState(false);
  const [askReply, setAskReply] = useState<string | null>(null);
  const [renderModalOpen, setRenderModalOpen] = useState(false);
  const [cyclesModalOpen, setCyclesModalOpen] = useState(false);
  const [cinematicActive, setCinematicActive] = useState(false);
  const [renderBusy, setRenderBusy] = useState(false);
  const [renderBatch, setRenderBatch] = useState<RenderViewsResponse | null>(null);

  const cinematicRef = useRef<{
    keyframes: CyclesWalkthroughKeyframeDto[];
    startTime: number;
    durationMs: number;
  } | null>(null);

  const containerRef = useRef<HTMLDivElement | null>(null);
  const sceneRef = useRef<THREE.Scene | null>(null);
  const builtRef = useRef<BuiltBuildingScene | null>(null);
  const interiorDecorRef = useRef<THREE.Group | null>(null);
  const exteriorDecorRef = useRef<BuiltExteriorDecor | null>(null);
  const streetRef = useRef<BuiltStreetContext | null>(null);
  const skyEnvRef = useRef<ProceduralSkyResult | null>(null);
  const skyModeRef = useRef<SkyMode | null>(null);
  const texRef = useRef<THREE.CanvasTexture | null>(null);
  const extPbrRef = useRef<PbrTextureSet | null>(null);
  const orbitRef = useRef<OrbitControls | null>(null);
  const fpRef = useRef<FirstPersonController | null>(null);
  const cameraRef = useRef<THREE.PerspectiveCamera | null>(null);
  const rendererRef = useRef<THREE.WebGLRenderer | null>(null);
  const sunRef = useRef<THREE.DirectionalLight | null>(null);
  const fillRef = useRef<THREE.DirectionalLight | null>(null);
  const hemiRef = useRef<THREE.HemisphereLight | null>(null);

  useEffect(() => {
    const q = searchParams.get("tab");
    if (q === "interior" || q === "exterior") {
      setTab(q);
      setSubMode("3d");
      setWalkthrough(false);
    }
  }, [searchParams]);

  // Fetch curated interior palettes & exterior facade styles from backend once.
  useEffect(() => {
    fetch(`${API_BASE}/api/studio/interior/palettes`)
      .then((res) => (res.ok ? res.json() : null))
      .then((d: { palettes?: PalettePresetDto[] } | null) => {
        if (d?.palettes && d.palettes.length > 0) setPalettes(d.palettes);
      })
      .catch(() => {});
    fetch(`${API_BASE}/api/studio/exterior/styles`)
      .then((res) => (res.ok ? res.json() : null))
      .then((d: { styles?: FacadeStylePresetDto[]; materials?: FacadeMaterialPresetDto[]; controlnet_configured?: boolean } | null) => {
        if (d?.styles && d.styles.length > 0) setFacadeStyles(d.styles);
        if (d?.materials && d.materials.length > 0) setExtMaterials(d.materials);
        if (typeof d?.controlnet_configured === "boolean") setControlnetReady(d.controlnet_configured);
      })
      .catch(() => {});
  }, []);

  const model = activeModel;
  const activeFloor = useMemo(
    () => model.floors.find((f) => f.index === activeFloorIdx) ?? model.floors[0],
    [model, activeFloorIdx],
  );
  const interiorRooms = useMemo(
    () => (activeFloor.rooms ?? []).filter((r) => !r.is_exterior),
    [activeFloor],
  );
  const selectedRoom = useMemo(
    () => interiorRooms.find((r) => r.id === selectedRoomId) ?? interiorRooms[0] ?? (activeFloor.rooms ?? [])[0],
    [interiorRooms, selectedRoomId, activeFloor],
  );
  const activePalette = palettes.find((p) => p.key === paletteKey) ?? palettes[0];
  const activePlan = selectedRoom ? roomPlans[selectedRoom.id] : undefined;

  const moveCameraToPreset = (preset: ExteriorPreset | "elevation") => {
    const camera = cameraRef.current;
    const orbit = orbitRef.current;
    const built = builtRef.current;
    if (!camera || !orbit || !built) return;
    const gs = exteriorPlan?.boundary_wall.gate_start_mm;
    const ge = exteriorPlan?.boundary_wall.gate_end_mm;
    const gateMid = gs && ge ? { x: (gs.x + ge.x) / 2, y: (gs.y + ge.y) / 2 } : null;
    const mapped = preset === "dusk" ? "front" : preset;
    const pose = computeCameraPreset(model, built.metadata.building_height_m, mapped, gateMid);
    camera.fov = pose.fov;
    camera.updateProjectionMatrix();
    camera.position.copy(pose.position);
    orbit.target.copy(pose.target);
    orbit.update();
  };

  const focusCameraOnRoom = () => {
    const camera = cameraRef.current;
    const orbit = orbitRef.current;
    if (!camera || !orbit || !selectedRoom) return;
    const bounds = polygonBoundsMm(selectedRoom.polygon);
    const c = polygonCentroidMm(selectedRoom.polygon);
    camera.position.copy(
      modelToThree(bounds.minX + bounds.width * 0.2, bounds.minY + bounds.height * 0.2, activeFloor.elevation_mm + 1650),
    );
    orbit.target.copy(
      modelToThree(c.x + bounds.width * 0.18, c.y + bounds.height * 0.18, activeFloor.elevation_mm + 1100),
    );
    orbit.update();
  };

  const applyExteriorAndInteriorMaterials = (built: BuiltBuildingScene) => {
    const { materials } = built;
    const matSpec = extMaterials.find((m) => m.key === state.exteriorMaterial);
    const swatchHex = matSpec?.wall_hex ?? EXTERIOR_SWATCHES.find((s) => s.key === state.exteriorMaterial)?.hex ?? "#e9e1d2";
    const parapetHex = matSpec?.parapet_hex ?? (state.exteriorMaterial === "brick" ? "#c88a68" : state.exteriorMaterial === "teak" ? "#8a5b32" : state.exteriorMaterial === "basalt" ? "#4e555d" : "#dcd3c3");
    const doorHex = matSpec?.wood_hex ?? (state.exteriorMaterial === "teak" ? "#6e4321" : "#85522a");

    if (extPbrRef.current) {
      extPbrRef.current.map.dispose();
      extPbrRef.current.normalMap?.dispose();
      extPbrRef.current.roughnessMap?.dispose();
      extPbrRef.current = null;
    }
    const pbrSize = presentationMode ? 2048 : 1024;
    const extPbr = makePbrSet(state.exteriorMaterial as ExteriorMaterialKeyDto, swatchHex, pbrSize);
    if (extPbr) {
      extPbrRef.current = extPbr;
      materials.wallExterior.map = extPbr.map;
      materials.wallExterior.normalMap = extPbr.normalMap;
      materials.wallExterior.roughnessMap = extPbr.roughnessMap;
      materials.wallExterior.color.setHex(0xffffff);
    } else {
      materials.wallExterior.map = null;
      materials.wallExterior.normalMap = null;
      materials.wallExterior.roughnessMap = null;
      materials.wallExterior.color.set(swatchHex);
    }
    materials.wallExterior.roughness = matSpec?.roughness ?? 0.85;
    materials.wallExterior.needsUpdate = true;
    materials.parapet.color.set(parapetHex);
    materials.doorLeaf.color.set(doorHex);
    if (matSpec?.roof_hex) materials.roof.color.set(matSpec.roof_hex);

    // Apply palette colors + real procedural CanvasTexture onto interior walls!
    if (texRef.current) {
      texRef.current.dispose();
      texRef.current = null;
    }
    const wallTex = makeWallTexture(wallTexture, activePalette.wall_hex);
    if (wallTex) {
      texRef.current = wallTex;
      materials.wallInterior.map = wallTex;
      materials.wallInterior.color.setHex(0xffffff);
    } else {
      materials.wallInterior.map = null;
      materials.wallInterior.color.set(activePalette.wall_hex);
    }
    materials.wallInterior.needsUpdate = true;
    materials.floorLiving.color.set(activePalette.floor_hex);
    materials.furnitureWood.color.set(activePalette.wood_hex);
    materials.furnitureFabric.color.set(activePalette.fabric_hex);
  };

  // Rebuild false-ceiling & lighting fixture meshes for the active room inside Three.js.
  const rebuildInteriorDecor = () => {
    const scene = sceneRef.current;
    if (!scene) return;
    if (interiorDecorRef.current) {
      scene.remove(interiorDecorRef.current);
      interiorDecorRef.current.traverse((obj) => {
        if (obj instanceof THREE.Mesh) {
          obj.geometry.dispose();
          if (obj.material instanceof THREE.Material) obj.material.dispose();
        }
      });
      interiorDecorRef.current = null;
    }
    if (tab !== "interior" || !selectedRoom) return;

    const grp = new THREE.Group();
    grp.name = "interior_decor";
    const bounds = polygonBoundsMm(selectedRoom.polygon);
    const rwM = bounds.width * MM_TO_M;
    const rdM = bounds.height * MM_TO_M;
    const c = polygonCentroidMm(selectedRoom.polygon);
    const ceilDropMm = activePlan?.ceiling.drop_mm ?? (ceilingStyle === "flat" ? 0 : 140);
    const ceilY = (activeFloor.elevation_mm + (selectedRoom.ceiling_height_mm ?? activeFloor.ceiling_height_mm) - ceilDropMm) * MM_TO_M;
    const centerPos = modelToThree(c.x, c.y, 0);

    // False ceiling tray / cove / timber baffle slab (semi-transparent from above so orbit still sees in!)
    if (ceilingStyle !== "flat") {
      const mat = new THREE.MeshStandardMaterial({
        color: ceilingStyle === "timber_baffle" ? activePalette.wood_hex : activePalette.ceiling_hex,
        roughness: 0.85,
        transparent: true,
        opacity: 0.25,
        side: THREE.DoubleSide,
      });
      const ceilMesh = new THREE.Mesh(new THREE.PlaneGeometry(rwM * 0.92, rdM * 0.92), mat);
      ceilMesh.rotation.x = Math.PI / 2;
      ceilMesh.position.set(centerPos.x, ceilY, centerPos.z);
      grp.add(ceilMesh);

      if (ceilingStyle === "cove_perimeter" || ceilingStyle === "tray") {
        const coveMat = new THREE.MeshStandardMaterial({
          color: 0xffeed0,
          emissive: 0xffcc80,
          emissiveIntensity: state.lightingValue >= 72 ? 2.4 : 0.4,
        });
        const rim = new THREE.Mesh(new THREE.BoxGeometry(rwM * 0.9, 0.04, 0.06), coveMat);
        rim.position.set(centerPos.x, ceilY - 0.02, centerPos.z - rdM * 0.44);
        grp.add(rim);
      } else if (ceilingStyle === "timber_baffle") {
        const slatMat = new THREE.MeshStandardMaterial({ color: activePalette.wood_hex, roughness: 0.72 });
        const count = Math.min(8, Math.max(3, Math.floor(rdM / 0.5)));
        for (let i = 0; i < count; i++) {
          const slat = new THREE.Mesh(new THREE.BoxGeometry(rwM * 0.9, 0.09, 0.07), slatMat);
          slat.position.set(centerPos.x, ceilY - 0.05, centerPos.z - rdM * 0.4 + (i / (count - 1)) * rdM * 0.8);
          grp.add(slat);
        }
      }
    }

    // Lighting fixtures (from backend plan or center fallback)
    const fixtures = activePlan?.lights ?? [
      {
        id: "default_pend",
        room_id: selectedRoom.id,
        kind: "pendant" as const,
        position: { x: c.x, y: c.y },
        mount_z_mm: activeFloor.elevation_mm + activeFloor.ceiling_height_mm - 650,
        kelvin: 2700,
        lumens: 900,
      },
    ];
    let ptCount = 0;
    for (const fx of fixtures.slice(0, 6)) {
      const fp = modelToThree(fx.position.x, fx.position.y, fx.mount_z_mm);
      const isWarm = fx.kelvin <= 3000;
      const bulbMat = new THREE.MeshStandardMaterial({
        color: 0xffffff,
        emissive: isWarm ? 0xffcb80 : 0xf4f8ff,
        emissiveIntensity: state.lightingValue >= 72 ? 2.4 : 0.4,
      });
      const geo =
        fx.kind === "pendant"
          ? new THREE.SphereGeometry(0.14, 12, 10)
          : new THREE.CylinderGeometry(0.08, 0.08, 0.04, 10);
      const mesh = new THREE.Mesh(geo, bulbMat);
      mesh.position.copy(fp);
      grp.add(mesh);

      if (ptCount < 2 && (fx.kind === "pendant" || fx.kind === "downlight")) {
        const pt = new THREE.PointLight(
          isWarm ? 0xffcf94 : 0xf5f9ff,
          state.lightingValue >= 72 ? 18.0 : 3.0,
          Math.max(rwM, rdM) * 2.2,
          1.4,
        );
        pt.position.copy(fp);
        grp.add(pt);
        ptCount++;
      }
    }

    scene.add(grp);
    interiorDecorRef.current = grp;
  };

  const rebuildExteriorDecor = () => {
    const scene = sceneRef.current;
    const built = builtRef.current;
    if (!scene || !built) return;
    if (exteriorDecorRef.current) {
      exteriorDecorRef.current.group.parent?.remove(exteriorDecorRef.current.group);
      exteriorDecorRef.current.dispose();
      exteriorDecorRef.current = null;
    }
    if (streetRef.current) {
      scene.remove(streetRef.current.group);
      streetRef.current.dispose();
      streetRef.current = null;
    }
    if (tab !== "exterior") {
      setUnsupportedCount(0);
      return;
    }
    // Extended road, kerb, curb cut, trees & illustrative neighbours (kept separate from exported house GLB)
    const street = buildStreetContext(model, exteriorPlan, presentationMode, state.lightingValue >= 72);
    scene.add(street.group);
    streetRef.current = street;

    if (exteriorPlan) {
      const builtExt = buildExteriorDecor(
        exteriorPlan,
        state.lightingValue >= 72,
        built.roofPatches,
        presentationMode,
      );
      builtExt.debugOverlay.visible = showSupportDebug;
      // Attach INSIDE built.root so GLB/glTF export includes all visible exterior decor!
      built.root.add(builtExt.group);
      exteriorDecorRef.current = builtExt;
      setUnsupportedCount(builtExt.unsupportedCount);
    }
    // Keep Day/Golden/Night lighting & cached shadow maps consistent after async exterior rebuild!
    if (sunRef.current && hemiRef.current && rendererRef.current) {
      applyLighting(
        scene,
        sunRef.current,
        fillRef.current,
        hemiRef.current,
        rendererRef.current,
        state.lightingValue,
        model.plot.road_side,
        interiorDecorRef.current,
        exteriorDecorRef.current?.group ?? null,
        modelToThree(model.plot.width_mm / 2, model.plot.depth_mm / 2, 0),
      );
    }
  };

  const syncSkyEnv = (mode: SkyMode) => {
    const scene = sceneRef.current;
    const renderer = rendererRef.current;
    if (!scene || !renderer || skyModeRef.current === mode) return;
    if (skyEnvRef.current) {
      scene.remove(skyEnvRef.current.skyDome);
      skyEnvRef.current.dispose();
      skyEnvRef.current = null;
    }
    try {
      const sunDir = sunVectorForRoadSide(model.plot.road_side, mode === "day" ? 0.18 : mode === "night" ? 0.92 : 0.56);
      const env = buildProceduralSkyEnv(renderer, mode, sunDir);
      skyEnvRef.current = env;
      skyModeRef.current = mode;
      scene.environment = env.envMap;
      scene.add(env.skyDome);
    } catch {
      /* gracefully fall back on devices without PMREM support */
    }
  };

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0xcbe0f2);
    scene.fog = new THREE.Fog(0xd8e5ef, 48, 125);
    sceneRef.current = scene;

    const width = container.clientWidth || 800;
    const height = container.clientHeight || 520;
    const camera = new THREE.PerspectiveCamera(44, width / height, 0.1, 260);
    cameraRef.current = camera;

    const renderer = new THREE.WebGLRenderer({
      antialias: true,
      powerPreference: "high-performance",
      preserveDrawingBuffer: true,
    });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
    renderer.setSize(width, height);
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.shadowMap.autoUpdate = false;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.08;
    container.innerHTML = "";
    container.appendChild(renderer.domElement);
    rendererRef.current = renderer;

    const hemi = new THREE.HemisphereLight(0xdceeff, 0xa89b84, 0.95);
    scene.add(hemi);
    hemiRef.current = hemi;
    const sun = new THREE.DirectionalLight(0xffd296, 1.8);
    sun.position.set(18, 18, 16);
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048);
    sun.shadow.radius = 2.5;
    sun.shadow.normalBias = 0.025;
    sun.shadow.camera.near = 2;
    sun.shadow.camera.far = 85;
    sun.shadow.camera.left = -24;
    sun.shadow.camera.right = 24;
    sun.shadow.camera.top = 24;
    sun.shadow.camera.bottom = -24;
    scene.add(sun);
    sunRef.current = sun;

    // Soft cool sky-bounce fill opposite the sun (no shadows) so shadowed walls stay rich & textured
    const fill = new THREE.DirectionalLight(0xbcd6f0, 0.52);
    fill.position.set(-16, 14, -14);
    fill.castShadow = false;
    scene.add(fill);
    fillRef.current = fill;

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

    // Center directional light target & shadow frustum tightly on building + plot bounds!
    const plotCenter = modelToThree(model.plot.width_mm / 2, model.plot.depth_mm / 2, 0);
    sun.target.position.copy(plotCenter);
    scene.add(sun.target);
    const halfSpan = Math.max(12, Math.max(built.metadata.plot_bounds_m.width, built.metadata.plot_bounds_m.depth) * 0.96);
    sun.shadow.mapSize.set(presentationMode ? 4096 : 2048, presentationMode ? 4096 : 2048);
    sun.shadow.camera.left = -halfSpan;
    sun.shadow.camera.right = halfSpan;
    sun.shadow.camera.top = halfSpan;
    sun.shadow.camera.bottom = -halfSpan;
    sun.shadow.camera.near = 2;
    sun.shadow.camera.far = halfSpan * 4 + 35;
    sun.shadow.bias = -0.00025;
    sun.shadow.normalBias = 0.025;
    sun.shadow.camera.updateProjectionMatrix();

    syncSkyEnv(lightingModeOf(state.lightingValue));
    applyExteriorAndInteriorMaterials(built);
    rebuildInteriorDecor();
    rebuildExteriorDecor();
    applyLighting(
      scene,
      sun,
      fill,
      hemi,
      renderer,
      state.lightingValue,
      model.plot.road_side,
      interiorDecorRef.current,
      exteriorDecorRef.current?.group ?? null,
      plotCenter,
    );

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
      const cin = cinematicRef.current;
      if (cin && cin.keyframes.length >= 2) {
        const elapsed = now - cin.startTime;
        if (elapsed >= cin.durationMs) {
          cinematicRef.current = null;
          orbit.enabled = true;
          setCinematicActive(false);
          setStatusMsg("Cinematic path preview finished.");
        } else {
          const u = elapsed / cin.durationMs;
          const f = u * (cin.keyframes.length - 1);
          const i0 = Math.floor(f);
          const i1 = Math.min(cin.keyframes.length - 1, i0 + 1);
          const t = f - i0;
          const k0 = cin.keyframes[i0];
          const k1 = cin.keyframes[i1];
          camera.position.set(
            k0.three_position_m[0] + (k1.three_position_m[0] - k0.three_position_m[0]) * t,
            k0.three_position_m[1] + (k1.three_position_m[1] - k0.three_position_m[1]) * t,
            k0.three_position_m[2] + (k1.three_position_m[2] - k0.three_position_m[2]) * t,
          );
          orbit.target.set(
            k0.three_target_m[0] + (k1.three_target_m[0] - k0.three_target_m[0]) * t,
            k0.three_target_m[1] + (k1.three_target_m[1] - k0.three_target_m[1]) * t,
            k0.three_target_m[2] + (k1.three_target_m[2] - k0.three_target_m[2]) * t,
          );
          camera.lookAt(orbit.target);
        }
      } else if (orbit.enabled) {
        orbit.update();
      } else {
        fp.update(dt);
      }
      renderer.render(scene, camera);
    };
    rafId = requestAnimationFrame(animate);

    return () => {
      cancelAnimationFrame(rafId);
      window.removeEventListener("resize", onResize);
      orbit.dispose();
      fp.detach();
      built.dispose();
      if (exteriorDecorRef.current) {
        exteriorDecorRef.current.group.parent?.remove(exteriorDecorRef.current.group);
        exteriorDecorRef.current.dispose();
        exteriorDecorRef.current = null;
      }
      if (streetRef.current) {
        scene.remove(streetRef.current.group);
        streetRef.current.dispose();
        streetRef.current = null;
      }
      if (skyEnvRef.current) {
        scene.remove(skyEnvRef.current.skyDome);
        skyEnvRef.current.dispose();
        skyEnvRef.current = null;
        skyModeRef.current = null;
      }
      if (texRef.current) {
        texRef.current.dispose();
        texRef.current = null;
      }
      if (extPbrRef.current) {
        extPbrRef.current.map.dispose();
        extPbrRef.current.normalMap?.dispose();
        extPbrRef.current.roughnessMap?.dispose();
        extPbrRef.current = null;
      }
      renderer.dispose();
      builtRef.current = null;
      interiorDecorRef.current = null;
      orbitRef.current = null;
      fpRef.current = null;
      cameraRef.current = null;
      rendererRef.current = null;
      sceneRef.current = null;
      sunRef.current = null;
      fillRef.current = null;
      hemiRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [model]);

  useEffect(() => {
    const built = builtRef.current;
    if (!built) return;
    applyExteriorAndInteriorMaterials(built);
    rebuildInteriorDecor();
    rebuildExteriorDecor();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state.exteriorMaterial, extMaterials, paletteKey, wallTexture, ceilingStyle, selectedRoomId, activeFloorIdx, tab, roomPlans, exteriorPlan, presentationMode]);

  useEffect(() => {
    if (exteriorDecorRef.current) {
      exteriorDecorRef.current.debugOverlay.visible = showSupportDebug;
    }
  }, [showSupportDebug]);

  useEffect(() => {
    if (!sceneRef.current || !sunRef.current || !hemiRef.current || !rendererRef.current) return;
    syncSkyEnv(lightingModeOf(state.lightingValue));
    applyLighting(
      sceneRef.current,
      sunRef.current,
      fillRef.current,
      hemiRef.current,
      rendererRef.current,
      state.lightingValue,
      model.plot.road_side,
      interiorDecorRef.current,
      exteriorDecorRef.current?.group ?? null,
      modelToThree(model.plot.width_mm / 2, model.plot.depth_mm / 2, 0),
    );
  }, [state.lightingValue]);

  // Keep exterior architectural package synchronized with canonical BuildingModel & controls.
  useEffect(() => {
    if (tab !== "exterior") return;
    const ctrl = new AbortController();
    setExtBusy(true);
    fetch(`${API_BASE}/api/studio/exterior/design`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal: ctrl.signal,
      body: JSON.stringify({
        model,
        facade_style: facadeStyle,
        material_key: state.exteriorMaterial,
        boundary_wall_height_mm: wallHeightMm,
        gate_type: gateType,
        landscape_preset: landscapePreset,
        balcony_railing: balconyRailing,
        terrace_feature: terraceFeature,
        parking_surface: parkingSurface,
        carport_canopy: carportCanopy,
        lighting_mode: lightingModeOf(state.lightingValue),
      }),
    })
      .then((res) => (res.ok ? res.json() : null))
      .then((plan: ExteriorDesignPlanDto | null) => {
        if (plan) setExteriorPlan(plan);
      })
      .catch(() => {})
      .finally(() => setExtBusy(false));
    return () => ctrl.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab, model, facadeStyle, state.exteriorMaterial, wallHeightMm, gateType, landscapePreset, balconyRailing, terraceFeature, parkingSurface, carportCanopy]);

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
        grp.visible = idx <= activeFloorIdx;
      });
      focusCameraOnRoom();
    }
    if (rendererRef.current) rendererRef.current.shadowMap.needsUpdate = true;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab, subMode, extPreset, selectedRoomId, activeFloorIdx, model, walkthrough]);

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
    const r = selectedRoom ?? (activeFloor.rooms ?? [])[0];
    if (!r) return;
    const c = polygonCentroidMm(r.polygon);
    fp.enter(
      modelToThree(c.x, c.y, activeFloor.elevation_mm + 1650),
      modelToThree(model.plot.width_mm / 2, model.plot.depth_mm / 2, activeFloor.elevation_mm + 1600),
    );
    fp.attach(renderer.domElement);
  }, [walkthrough, selectedRoom, activeFloor, model]);

  const runInteriorDesigner = async (singleRoom: boolean) => {
    setDesignBusy(true);
    setStatusMsg(null);
    try {
      const res = await fetch(`${API_BASE}/api/studio/interior/design`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          model,
          palette_key: paletteKey,
          wall_texture: wallTexture,
          ceiling_style: ceilingStyle,
          kitchen_layout: kitchenLayout,
          target_room_id: singleRoom && selectedRoom ? selectedRoom.id : null,
          auto_furnish: true,
        }),
      });
      if (!res.ok) throw new Error(`Interior API failed (${res.status})`);
      const data = (await res.json()) as InteriorDesignResponseDto;
      setRoomPlans((prev) => {
        const next = { ...prev };
        for (const rp of data.room_plans) next[rp.room_id] = rp;
        return next;
      });
      updateActiveModel(data.model, singleRoom ? "Room redesigned" : "Home furnished");
      setStatusMsg(
        `${singleRoom ? selectedRoom?.name : "All rooms"} redesigned (${data.room_plans.length} plan(s), valid: ${data.validation_valid ? "YES" : "NO"}).`,
      );
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Could not run interior designer.");
    } finally {
      setDesignBusy(false);
    }
  };

  // Interactive canonical furniture movement (dx/dy mm, rotate, delete)
  const mutateFurniture = (furnId: string, action: { dx?: number; dy?: number; rotate?: number; remove?: boolean }) => {
    const nextFloors = model.floors.map((f) => {
      if (f.index !== activeFloor.index) return f;
      const items = f.furniture ?? [];
      if (action.remove) {
        return { ...f, furniture: items.filter((it) => it.id !== furnId) };
      }
      return {
        ...f,
        furniture: items.map((it) =>
          it.id !== furnId
            ? it
            : {
                ...it,
                position: {
                  x: it.position.x + (action.dx ?? 0),
                  y: it.position.y + (action.dy ?? 0),
                },
                rotation_deg: (((it.rotation_deg ?? 0) + (action.rotate ?? 0)) % 360 + 360) % 360,
              },
        ),
      };
    });
    updateActiveModel({ ...model, floors: nextFloors }, "Moved furniture");
  };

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

  const exportGlbBlob = async (): Promise<Blob | null> => {
    const built = builtRef.current;
    if (!built) return null;
    try {
      const result = await exportObjectToGltf(built.root, { binary: true, onlyVisible: false });
      return result instanceof ArrayBuffer ? new Blob([result], { type: "model/gltf-binary" }) : null;
    } catch {
      return null;
    }
  };

  const startCinematicPreview = (plan: CyclesWalkthroughPlanDto) => {
    const orbit = orbitRef.current;
    const camera = cameraRef.current;
    if (!orbit || !camera || plan.keyframes.length < 2) return;
    setWalkthrough(false);
    setSubMode("3d");
    orbit.enabled = false;
    const fov = (2 * Math.atan(24 / (2 * plan.keyframes[0].lens_mm)) * 180) / Math.PI;
    camera.fov = Math.max(20, Math.min(75, fov));
    camera.updateProjectionMatrix();
    cinematicRef.current = {
      keyframes: plan.keyframes,
      startTime: performance.now(),
      durationMs: plan.duration_sec * 1000,
    };
    setCinematicActive(true);
    setStatusMsg(`Previewing "${plan.label}" spline (Live 3D preview — not path-traced Cycles)`);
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

  const generateFiveViews = async (overrideStyle?: string, overrideLighting?: "day" | "golden" | "night") => {
    setRenderModalOpen(true);
    setRenderBusy(true);
    const chosenStyle = overrideStyle ?? facadeStyle.replace("_", " ");
    const chosenLight = overrideLighting ?? lightingModeOf(state.lightingValue);
    try {
      const res = await fetch(`${API_BASE}/api/studio/render-views`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          model,
          style: chosenStyle,
          material_key: state.exteriorMaterial,
          lighting_mode: chosenLight,
          custom_prompt: exteriorPlan?.render_prompt ?? null,
          width_px: 480,
          height_px: 300,
          include_roof: true,
        }),
      });
      if (!res.ok) throw new Error(`Render API failed (${res.status})`);
      const data = (await res.json()) as RenderViewsResponse;
      setRenderBatch(data);
      if (typeof data.controlnet_configured === "boolean") setControlnetReady(data.controlnet_configured);
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Could not render 5 views.");
    } finally {
      setRenderBusy(false);
    }
  };

  const roomFurniture = useMemo(() => {
    const all = activeFloor.furniture ?? [];
    if (!selectedRoom) return all;
    return all.filter((f) => f.room_id === selectedRoom.id);
  }, [activeFloor, selectedRoom]);

  const handleAsk = async (prompt: string) => {
    const low = prompt.toLowerCase();
    if (low === "brick") {
      updateState({ exteriorMaterial: "brick" });
      setAskReply("Switched exterior material to Brick.");
      return;
    }
    if (low.includes("night") || low.includes("dusk")) {
      updateState({ lightingValue: 92 });
      setAskReply("Switched to Night visualization — interior lights active.");
      return;
    }
    if (low.includes("day")) {
      updateState({ lightingValue: 18 });
      setAskReply("Switched to Day visualization.");
      return;
    }
    setAskBusy(true);
    try {
      if (isConversationalProposalPrompt(prompt)) {
        const prop = await proposeConversationalEdit(prompt);
        setAskReply(`[preview · ${prop.status}] ${prop.summary}`);
      } else {
        const outcome = await applyEditCommand(prompt);
        setAskReply(`[${outcome.status}] ${outcome.message}`);
      }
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

  const isKitchen = selectedRoom?.room_type === "kitchen";

  const inspector =
    tab === "exterior" ? (
      <>
        <div className="inspector-top">
          <span className="eyebrow">Exterior Designer</span>
          <h2 className="serif-title">{state.projectName}</h2>
          <span className="inspector-subtitle">
            <SiteIcon size={15} /><span>{state.locationLabel}</span>
          </span>
        </div>

        <div className="inspector-section" style={{ gap: 6 }}>
          <h3 className="inspector-section-title">Design options</h3>
          <div className="segmented-abc" role="group" aria-label="Design options">
            {(["A", "B", "C"] as OptionKey[]).map((opt) => (
              <button key={opt} type="button" disabled={!availableOptions.includes(opt)} className={state.optionKey === opt ? "active" : ""} onClick={() => selectOption(opt)}>
                {opt}
              </button>
            ))}
          </div>
          {meta && <span className="helper">{meta.doors.length} doors · {meta.windows.length} windows · {meta.triangle_count.toLocaleString()} tris</span>}
        </div>

        {/* Facade architectural style */}
        <div className="inspector-section" style={{ gap: 6 }}>
          <div className="card-head">
            <h3 className="inspector-section-title">Facade style</h3>
            {extBusy && <span className="helper">Updating…</span>}
          </div>
          <div style={{ display: "flex", gap: 5, flexWrap: "wrap" }}>
            {facadeStyles.map((s) => (
              <button
                key={s.key}
                type="button"
                title={s.description}
                className={`toggle-chip ${facadeStyle === s.key ? "active" : ""}`}
                style={{ padding: "4px 8px", fontSize: "0.72rem" }}
                onClick={() => {
                  setFacadeStyle(s.key);
                  setGateType(s.default_gate);
                  setLandscapePreset(s.default_landscape);
                  setBalconyRailing(s.default_railing);
                  setTerraceFeature(s.default_terrace);
                  updateState({ exteriorMaterial: s.default_material });
                }}
              >
                {s.name}
              </button>
            ))}
          </div>
        </div>

        {/* Material alternatives (6 textured finishes) */}
        <div className="inspector-section" style={{ gap: 6 }}>
          <h3 className="inspector-section-title">Material alternatives</h3>
          <div className="swatch-grid" style={{ gridTemplateColumns: "repeat(3, 1fr)", gap: 6 }}>
            {EXTERIOR_SWATCHES.map((sw) => (
              <button key={sw.key} type="button" className={`swatch-btn ${state.exteriorMaterial === sw.key ? "active" : ""}`} style={{ padding: 4 }} onClick={() => updateState({ exteriorMaterial: sw.key })}>
                {sw.img ? (
                  <img src={sw.img} alt={sw.label} className="swatch-square" style={{ objectFit: "cover", height: 34 }} />
                ) : (
                  <div className="swatch-square" style={{ background: sw.hex, height: 34 }} />
                )}
                <span style={{ fontSize: "0.71rem" }}>{sw.label}</span>
              </button>
            ))}
          </div>
        </div>

        {/* Boundary wall, Gate, Landscaping, Balcony, Terrace & Parking */}
        <div className="field-grid" style={{ gap: 7 }}>
          <label className="field-label">
            Gate type
            <select value={gateType} onChange={(e) => setGateType(e.target.value as GateTypeDto)}>
              <option value="timber_louvre">Timber louvre</option>
              <option value="sliding_slat">Sliding slat</option>
              <option value="double_swing">Double swing</option>
              <option value="ornate_iron">Ornate iron</option>
            </select>
          </label>
          <label className="field-label">
            Wall height
            <select value={wallHeightMm} onChange={(e) => setWallHeightMm(Number(e.target.value))}>
              <option value={1500}>1500 mm (5 ft)</option>
              <option value={1800}>1800 mm (6 ft)</option>
              <option value={2100}>2100 mm (7 ft)</option>
            </select>
          </label>
          <label className="field-label">
            Landscape
            <select value={landscapePreset} onChange={(e) => setLandscapePreset(e.target.value as LandscapePresetDto)}>
              <option value="lush_courtyard">Lush courtyard</option>
              <option value="tropical_minimal">Tropical minimal</option>
              <option value="zen_gravel">Zen gravel</option>
              <option value="lawn_hedge">Lawn &amp; hedge</option>
            </select>
          </label>
          <label className="field-label">
            Driveway
            <select value={parkingSurface} onChange={(e) => setParkingSurface(e.target.value as ParkingSurfaceDto)}>
              <option value="cobble_paver">Cobble paver</option>
              <option value="concrete_grid">Concrete grid</option>
              <option value="permeable_grass">Permeable grass</option>
              <option value="granite_strip">Granite strip</option>
            </select>
          </label>
          <label className="field-label">
            Balcony railing
            <select value={balconyRailing} onChange={(e) => setBalconyRailing(e.target.value as BalconyRailingDto)}>
              <option value="terracotta_jali">Terracotta jali</option>
              <option value="glass">Frameless glass</option>
              <option value="metal_picket">Metal picket</option>
              <option value="masonry_parapet">Masonry parapet</option>
            </select>
          </label>
          <label className="field-label">
            Terrace design
            <select value={terraceFeature} onChange={(e) => setTerraceFeature(e.target.value as TerraceFeatureDto)}>
              <option value="pergola_garden">Pergola garden</option>
              <option value="lounge_deck">Lounge deck</option>
              <option value="solar_minimal">Solar minimal</option>
              <option value="planter_parapet">Planter parapet</option>
            </select>
          </label>
        </div>

        <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: "0.76rem", cursor: "pointer" }}>
          <input type="checkbox" checked={carportCanopy} onChange={(e) => setCarportCanopy(e.target.checked)} />
          <span>Add carport canopy over driveway</span>
        </label>

        {exteriorPlan && (
          <div className="helper" style={{ fontSize: "0.71rem", lineHeight: 1.35 }}>
            {exteriorPlan.landscaping.open_area_sqm} m² garden · {exteriorPlan.landscaping.trees.length} tree(s) · {exteriorPlan.parking_and_driveway.bays.length} bay(s) · {exteriorPlan.exterior_lights.length} light(s) · {exteriorPlan.support_report?.roof_patch_count ?? 0} roof slab(s).
            <span style={{ display: "block", opacity: 0.85 }}>
              Support check: {unsupportedCount === 0 ? "all checked bases seated (visual only)" : `${unsupportedCount} unsupported!`} · Neighbours: ILLUSTRATIVE.
            </span>
          </div>
        )}

        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center", fontSize: "0.72rem" }}>
          <button
            type="button"
            className={`toggle-chip ${presentationMode ? "active" : ""}`}
            style={{ padding: "3px 8px", fontSize: "0.7rem" }}
            onClick={() => setPresentationMode((v) => !v)}
          >
            {presentationMode ? "Presentation (2K)" : "Interactive (1K)"}
          </button>
          <button
            type="button"
            className={`toggle-chip ${showSupportDebug ? "active" : ""}`}
            style={{ padding: "3px 8px", fontSize: "0.7rem" }}
            onClick={() => setShowSupportDebug((v) => !v)}
          >
            Support overlay
          </button>
          <button
            type="button"
            className="btn btn-sm"
            style={{ padding: "3px 8px", fontSize: "0.7rem" }}
            onClick={() => {
              const r = rendererRef.current;
              const s = sceneRef.current;
              const c = cameraRef.current;
              if (!r || !s || !c) return;
              const prevPR = r.getPixelRatio();
              r.setPixelRatio(Math.min(3, Math.max(2, prevPR * 1.5)));
              r.shadowMap.needsUpdate = true;
              r.render(s, c);
              const url = r.domElement.toDataURL("image/png");
              r.setPixelRatio(prevPR);
              const a = document.createElement("a");
              a.href = url;
              a.download = `${model.project.id}-hq-still.png`;
              a.click();
              setStatusMsg("High-res still PNG downloaded.");
            }}
          >
            2× Still PNG
          </button>
        </div>

        <div className="inspector-section" style={{ gap: 5 }}>
          <div className="card-head">
            <h3 className="inspector-section-title">Exterior lighting</h3>
            <span className="helper">{lightingLabel(state.lightingValue)}</span>
          </div>
          <div className="segmented-abc">
            <button type="button" className={state.lightingValue < 28 ? "active" : ""} onClick={() => updateState({ lightingValue: 18 })}>Day</button>
            <button type="button" className={state.lightingValue >= 28 && state.lightingValue < 72 ? "active" : ""} onClick={() => updateState({ lightingValue: 56 })}>Golden</button>
            <button type="button" className={state.lightingValue >= 72 ? "active" : ""} onClick={() => updateState({ lightingValue: 92 })}>Night</button>
          </div>
          <input type="range" min={0} max={100} className="studio-slider" aria-label="Sun lighting time of day" value={state.lightingValue} onChange={(e) => updateState({ lightingValue: Number(e.target.value) })} />
        </div>

        <button type="button" className="btn btn-primary btn-sm" onClick={() => void generateFiveViews()}>
          <SparkleIcon size={15} /><span>Photorealistic renders (5 views)</span>
        </button>

        <button type="button" className="btn btn-sm" onClick={() => setCyclesModalOpen(true)}>
          <SparkleIcon size={15} /><span>Ultra-Realistic (Blender Cycles)</span>
        </button>

        {cinematicActive && (
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => {
              cinematicRef.current = null;
              if (orbitRef.current) orbitRef.current.enabled = true;
              setCinematicActive(false);
              setStatusMsg("Cinematic preview stopped.");
            }}
          >
            Stop Camera Path
          </button>
        )}

        <AskArchMindCard placeholder='e.g. "brick", "night", or edit request' busy={askBusy} reply={askReply} onSubmit={handleAsk} />
      </>
    ) : (
      <>
        <div className="inspector-top">
          <span className="eyebrow">Interior Designer</span>
          <h2 className="serif-title">{selectedRoom?.name ?? "Room"}</h2>
          <span className="inspector-subtitle">
            <LayersIcon size={15} /><span>{activeFloor.name}</span>
          </span>
        </div>

        {/* Auto-furnish / Room-specific redesign */}
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 6 }}>
          <button type="button" className="btn btn-primary btn-sm" disabled={designBusy} onClick={() => void runInteriorDesigner(true)}>
            <SparkleIcon size={13} /><span>{designBusy ? "Designing…" : "Redesign room"}</span>
          </button>
          <button type="button" className="btn btn-sm" disabled={designBusy} onClick={() => void runInteriorDesigner(false)}>
            Furnish home
          </button>
        </div>

        {/* Colour palette recommendations */}
        <div className="inspector-section" style={{ gap: 6 }}>
          <h3 className="inspector-section-title">Colour palette</h3>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
            {palettes.map((p) => (
              <button
                key={p.key}
                type="button"
                title={p.description}
                className={`toggle-chip ${paletteKey === p.key ? "active" : ""}`}
                style={{ padding: "4px 9px", fontSize: "0.73rem" }}
                onClick={() => {
                  setPaletteKey(p.key);
                  setWallTexture(p.wall_texture);
                }}
              >
                <span style={{ width: 10, height: 10, borderRadius: 999, background: p.accent_hex, display: "inline-block" }} />
                <span>{p.name}</span>
              </button>
            ))}
          </div>
        </div>

        {/* Wall texture & false ceiling & modular kitchen */}
        <div className="field-grid">
          <label className="field-label">
            Wall texture
            <select value={wallTexture} onChange={(e) => setWallTexture(e.target.value as WallTextureDto)}>
              <option value="lime_plaster">Lime plaster</option>
              <option value="fluted_wood">Fluted wood</option>
              <option value="travertine">Travertine</option>
              <option value="linen">Woven linen</option>
              <option value="terracotta">Terracotta brick</option>
              <option value="oak">Oak panel</option>
            </select>
          </label>
          <label className="field-label">
            False ceiling
            <select value={ceilingStyle} onChange={(e) => setCeilingStyle(e.target.value as CeilingStyleDto)}>
              <option value="cove_perimeter">Cove perimeter</option>
              <option value="tray">Tray ceiling</option>
              <option value="timber_baffle">Timber baffle</option>
              <option value="flat">Flat painted</option>
            </select>
          </label>
        </div>

        {isKitchen && (
          <label className="field-label">
            Modular kitchen layout
            <select value={kitchenLayout} onChange={(e) => setKitchenLayout(e.target.value as KitchenLayoutDto)}>
              <option value="l_shape">L-Shape</option>
              <option value="u_shape">U-Shape</option>
              <option value="parallel">Parallel / Galley</option>
            </select>
          </label>
        )}

        {/* Day / Golden / Night visualization */}
        <div className="segmented-abc" role="group" aria-label="Day and night visualization">
          <button type="button" className={state.lightingValue < 28 ? "active" : ""} onClick={() => updateState({ lightingValue: 18 })}>Day</button>
          <button type="button" className={state.lightingValue >= 28 && state.lightingValue < 72 ? "active" : ""} onClick={() => updateState({ lightingValue: 56 })}>Golden</button>
          <button type="button" className={state.lightingValue >= 72 ? "active" : ""} onClick={() => updateState({ lightingValue: 92 })}>Night</button>
        </div>

        {/* Ceiling / Lighting summary */}
        {activePlan && (
          <span className="helper" style={{ fontSize: "0.72rem" }}>
            Ceiling: {activePlan.ceiling.material} (drop {activePlan.ceiling.drop_mm} mm) · {activePlan.lights.length} light fixture(s) ({activePalette.recommended_kelvin}K).
          </span>
        )}

        {/* Interactive Furniture list + move/rotate controls */}
        <div className="inspector-section" style={{ gap: 6 }}>
          <h3 className="inspector-section-title">Furniture ({roomFurniture.length})</h3>
          <div className="space-list" style={{ maxHeight: 118 }}>
            {roomFurniture.map((f, i) => (
              <button
                key={f.id}
                type="button"
                className={`space-row ${selectedFurnId === f.id ? "active" : ""}`}
                style={{ padding: "7px 10px" }}
                onClick={() => setSelectedFurnId(f.id)}
              >
                <span className="space-row-left" style={{ fontSize: "0.82rem" }}>
                  {i % 2 === 0 ? <SofaIcon size={14} /> : <CoffeeTableIcon size={14} />}
                  <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{f.label}</span>
                </span>
                <ChevronRightIcon size={13} />
              </button>
            ))}
          </div>

          {selectedFurnId && roomFurniture.some((f) => f.id === selectedFurnId) && (
            <div style={{ display: "flex", gap: 4, flexWrap: "wrap", alignItems: "center" }}>
              <button type="button" className="btn btn-sm" title="Move West 150 mm" onClick={() => mutateFurniture(selectedFurnId, { dx: -150 })}>←</button>
              <button type="button" className="btn btn-sm" title="Move North 150 mm" onClick={() => mutateFurniture(selectedFurnId, { dy: 150 })}>↑</button>
              <button type="button" className="btn btn-sm" title="Move South 150 mm" onClick={() => mutateFurniture(selectedFurnId, { dy: -150 })}>↓</button>
              <button type="button" className="btn btn-sm" title="Move East 150 mm" onClick={() => mutateFurniture(selectedFurnId, { dx: 150 })}>→</button>
              <button type="button" className="btn btn-sm" title="Rotate 90°" onClick={() => mutateFurniture(selectedFurnId, { rotate: 90 })}>↻</button>
              <button type="button" className="btn btn-sm" style={{ color: "var(--err)" }} onClick={() => { mutateFurniture(selectedFurnId, { remove: true }); setSelectedFurnId(null); }}>✕</button>
            </div>
          )}
        </div>

        <div className="inspector-spacer" />

        <AskArchMindCard placeholder='e.g. "night mode" or room edit' busy={askBusy} reply={askReply} onSubmit={handleAsk} />
      </>
    );

  return (
    <StudioShell
      activeTab={tab}
      stageMode="bleed"
      activeFloorIndex={activeFloor.index}
      inspector={expanded ? undefined : inspector}
      extraExportItems={
        <>
          <button type="button" className="popover-item" onClick={() => void handleExportGltf(true)}>
            <span>3D Binary (.glb)</span><span className="helper">Three.js</span>
          </button>
          <button type="button" className="popover-item" onClick={() => void handleExportGltf(false)}>
            <span>3D JSON (.gltf)</span><span className="helper">glTF 2.0</span>
          </button>
        </>
      }
    >
      <div className="hero-3d-shell">
        <div className="hero-3d-viewport">
          <div ref={containerRef} className="viewer-canvas" />

          {tab === "interior" && subMode === "alt" && (
            <div style={{ position: "absolute", inset: 0, background: "rgba(250, 248, 244, 0.94)", padding: "76px 24px 80px", overflowY: "auto", zIndex: 8 }}>
              <h3 className="serif-title" style={{ fontSize: "1.5rem", marginBottom: 12 }}>
                Interior Schedule — {selectedRoom?.name ?? activeFloor.name}
              </h3>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 12 }}>
                {roomFurniture.map((item) => (
                  <div key={item.id} className="panel" style={{ padding: 14 }}>
                    <strong>{item.label}</strong>
                    <span className="helper">{item.category} · rot {item.rotation_deg ?? 0}°</span>
                    <div className="kv-row" style={{ marginTop: 8 }}>
                      <span className="kv-key">W × D × H</span>
                      <span className="kv-val">{item.width_mm} × {item.depth_mm} × {item.height_mm} mm</span>
                    </div>
                  </div>
                ))}
              </div>
              {activePlan && (
                <div className="summary-card" style={{ marginTop: 14 }}>
                  <strong>Lighting &amp; False Ceiling</strong>
                  <span className="helper">{activePlan.ceiling.material} · Drop {activePlan.ceiling.drop_mm} mm · {activePlan.lights.length} fixture(s)</span>
                </div>
              )}
            </div>
          )}

          {subMode === "compare" && (
            <div style={{ position: "absolute", inset: 0, background: "rgba(250, 248, 244, 0.94)", padding: "76px 24px 24px", display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))", gap: 14, alignContent: "start", zIndex: 8 }}>
              {STUDIO_OPTIONS.filter((opt) => availableOptions.includes(opt.option)).map((opt) => {
                const target = state.modelsByOption?.[opt.option] ?? opt.model;
                return (
                  <button key={opt.option} type="button" className="panel" style={{ padding: 16, textAlign: "left", cursor: "pointer", borderColor: state.optionKey === opt.option ? "var(--accent)" : "var(--line)" }} onClick={() => { selectOption(opt.option); setSubMode("3d"); }}>
                    <span className="eyebrow">Option {opt.option}</span>
                    <h3 className="serif-title" style={{ fontSize: "1.4rem", marginTop: 4 }}>{target.project.name}</h3>
                    <p className="helper">{target.floors.length} storey(s) · {target.plot.width_mm} × {target.plot.depth_mm} mm</p>
                  </button>
                );
              })}
            </div>
          )}

          <div style={{ position: "absolute", top: 18, left: "50%", transform: "translateX(-50%)", zIndex: 12 }}>
            <div className="float-pills">
              <button type="button" className={subMode === "3d" ? "active" : ""} onClick={() => setSubMode("3d")}>3D view</button>
              <button type="button" className={subMode === "alt" ? "active" : ""} onClick={() => setSubMode("alt")}>{tab === "exterior" ? "Elevation" : "Schedule"}</button>
              <button type="button" className={subMode === "compare" ? "active" : ""} onClick={() => setSubMode("compare")}>Compare</button>
            </div>
          </div>

          <button type="button" className="float-circle-btn" style={{ position: "absolute", top: 18, right: 18, zIndex: 12 }} aria-label={expanded ? "Show inspector" : "Expand 3D stage"} onClick={() => setExpanded((v) => !v)}>
            <ExpandIcon size={16} />
          </button>

          <div style={{ position: "absolute", bottom: 18, left: 18, zIndex: 12, display: "flex", gap: 6 }}>
            {tab === "exterior" ? (
              <select aria-label="Camera preset" className="float-select-pill" value={extPreset} onChange={(e) => { const p = e.target.value as ExteriorPreset; setExtPreset(p); setWalkthrough(false); if (p === "dusk") updateState({ lightingValue: 92 }); else if (state.lightingValue > 80) updateState({ lightingValue: 56 }); }}>
                <option value="front">Front view</option>
                <option value="garden">Garden / Rear</option>
                <option value="side">Side elevation</option>
                <option value="aerial">Aerial</option>
                <option value="dusk">Night</option>
              </select>
            ) : (
              <>
                {model.floors.length > 1 && (
                  <select aria-label="Floor" className="float-select-pill" value={activeFloorIdx} onChange={(e) => { setActiveFloorIdx(Number(e.target.value)); setSelectedRoomId(""); }}>
                    {model.floors.map((f) => <option key={f.id} value={f.index}>F{f.index}</option>)}
                  </select>
                )}
                <select aria-label="Select room" className="float-select-pill" value={selectedRoom?.id ?? ""} onChange={(e) => { setSelectedRoomId(e.target.value); setSelectedFurnId(null); setWalkthrough(false); }}>
                  {interiorRooms.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
                </select>
              </>
            )}
          </div>

          <div style={{ position: "absolute", bottom: 18, left: "50%", transform: "translateX(-50%)", zIndex: 12 }}>
            <div className="dark-cam-bar" role="toolbar" aria-label="3D camera controls">
              <button type="button" title="Reset view" onClick={() => (tab === "exterior" ? moveCameraToPreset("front") : focusCameraOnRoom())}><PanIcon size={17} /></button>
              <button type="button" className={!walkthrough ? "active" : ""} title="Orbit mode" onClick={() => setWalkthrough(false)}><OrbitIcon size={17} /></button>
              <button type="button" title="Zoom closer" onClick={() => { const cam = cameraRef.current; const orb = orbitRef.current; if (cam && orb) { cam.position.lerp(orb.target, 0.2); orb.update(); } }}><ZoomIcon size={17} /></button>
              <button type="button" title="Cycle Day / Golden / Night" onClick={() => updateState({ lightingValue: state.lightingValue < 28 ? 56 : state.lightingValue < 72 ? 92 : 18 })}><SunIcon size={17} /></button>
              <button type="button" title="Save snapshot PNG" onClick={captureSnapshot}><CameraIcon size={17} /></button>
            </div>
          </div>

          {walkthrough && (
            <div className="walk-pad" aria-label="Walkthrough movement controls">
              <div className="walk-hint">Drag to look · WASD / pad</div>
              <div className="walk-grid">
                <span /><button type="button" className="btn btn-sm" onPointerDown={() => setWalkMove(1, 0)} onPointerUp={() => setWalkMove(0, 0)} onPointerLeave={() => setWalkMove(0, 0)}>▲</button><span />
                <button type="button" className="btn btn-sm" onPointerDown={() => setWalkMove(0, -1)} onPointerUp={() => setWalkMove(0, 0)} onPointerLeave={() => setWalkMove(0, 0)}>◀</button>
                <button type="button" className="btn btn-sm" onPointerDown={() => setWalkMove(-1, 0)} onPointerUp={() => setWalkMove(0, 0)} onPointerLeave={() => setWalkMove(0, 0)}>▼</button>
                <button type="button" className="btn btn-sm" onPointerDown={() => setWalkMove(0, 1)} onPointerUp={() => setWalkMove(0, 0)} onPointerLeave={() => setWalkMove(0, 0)}>▶</button>
              </div>
            </div>
          )}

          {statusMsg && (
            <div style={{ position: "absolute", top: 18, left: 18, background: "rgba(255,255,255,0.92)", padding: "6px 12px", borderRadius: 999, border: "1px solid var(--line)", fontSize: "0.78rem", zIndex: 12 }}>
              {statusMsg}
            </div>
          )}
        </div>

        <div className="hero-strip">
          <div className="thumb-strip">
            {tab === "exterior" ? (
              <>
                <button type="button" className={`thumb-card ${extPreset === "front" && state.lightingValue < 72 ? "active" : ""}`} onClick={() => { setWalkthrough(false); setSubMode("3d"); setExtPreset("front"); updateState({ lightingValue: 56 }); }}>
                  <div className="thumb-box" style={{ background: "linear-gradient(135deg, #c9b9a3, #6e6353)" }}>Live 3D</div>
                  <span className="thumb-label">Front</span>
                </button>
                <button type="button" className={`thumb-card ${extPreset === "garden" ? "active" : ""}`} onClick={() => { setWalkthrough(false); setSubMode("3d"); setExtPreset("garden"); updateState({ lightingValue: 18 }); }}>
                  <div className="thumb-box" style={{ background: "linear-gradient(135deg, #8ea07d, #3a4f38)" }}>Live 3D</div>
                  <span className="thumb-label">Garden</span>
                </button>
                <button type="button" className={`thumb-card ${extPreset === "dusk" || state.lightingValue >= 72 ? "active" : ""}`} onClick={() => { setWalkthrough(false); setSubMode("3d"); setExtPreset("dusk"); updateState({ lightingValue: 92 }); }}>
                  <div className="thumb-box" style={{ background: "linear-gradient(135deg, #323c52, #121722)" }}>Live 3D</div>
                  <span className="thumb-label">Night</span>
                </button>
              </>
            ) : (
              interiorRooms.slice(0, 4).map((r) => (
                <button key={r.id} type="button" className={`thumb-card ${selectedRoom?.id === r.id ? "active" : ""}`} onClick={() => { setWalkthrough(false); setSubMode("3d"); setSelectedRoomId(r.id); setSelectedFurnId(null); router.replace("/viewer?tab=interior"); }}>
                  <div className="thumb-box" style={{ background: `linear-gradient(135deg, ${activePalette.floor_hex}, ${activePalette.wood_hex})` }}>Live 3D</div>
                  <span className="thumb-label">{r.name}</span>
                </button>
              ))
            )}
          </div>

          <button type="button" className={`walkthrough-btn ${walkthrough ? "active" : ""}`} onClick={() => setWalkthrough((v) => !v)}>
            <WalkIcon size={19} /><span>{walkthrough ? "Exit walk" : "Walkthrough"}</span>
          </button>
        </div>
      </div>

      {renderModalOpen && (
        <div className="modal-backdrop" onClick={() => setRenderModalOpen(false)}>
          <div className="modal-card" style={{ maxWidth: 920 }} onClick={(e) => e.stopPropagation()}>
            <div className="card-head">
              <div>
                <span className="eyebrow">ILLUSTRATIVE — Depth &amp; Edge Conditioned</span>
                <h2 className="serif-title" style={{ fontSize: "1.6rem" }}>5-view geometry-locked renders</h2>
              </div>
              <button type="button" className="btn btn-sm" onClick={() => setRenderModalOpen(false)}>Close</button>
            </div>

            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", marginBottom: 10 }}>
              <div className="segmented-abc" style={{ maxWidth: 260 }}>
                <button type="button" className={renderPassTab === "stylized" ? "active" : ""} onClick={() => setRenderPassTab("stylized")}>Render</button>
                <button type="button" className={renderPassTab === "depth" ? "active" : ""} onClick={() => setRenderPassTab("depth")}>Depth pass</button>
                <button type="button" className={renderPassTab === "edge" ? "active" : ""} onClick={() => setRenderPassTab("edge")}>Edge pass</button>
              </div>
              <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                <span className={`pill ${controlnetReady ? "pill-ok" : "pill-warn"}`}>
                  {controlnetReady ? "ControlNet AI Active" : "Offline Preview Mode"}
                </span>
                <button type="button" className="btn btn-sm" onClick={() => void generateFiveViews(facadeStyle.replace("_", " "), "day")}>Day</button>
                <button type="button" className="btn btn-sm" onClick={() => void generateFiveViews(facadeStyle.replace("_", " "), "golden")}>Golden</button>
                <button type="button" className="btn btn-sm" onClick={() => void generateFiveViews(facadeStyle.replace("_", " "), "night")}>Night</button>
              </div>
            </div>

            {renderBatch?.adapter_explanation && (
              <p className="helper" style={{ marginBottom: 10, fontSize: "0.75rem" }}>
                {renderBatch.adapter_explanation}
              </p>
            )}
            {renderBusy && <div className="helper">Rendering 5 views…</div>}
            {renderBatch && (
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))", gap: 12 }}>
                {renderBatch.views.map((v) => {
                  const src =
                    renderPassTab === "depth"
                      ? v.depth_data_url
                      : renderPassTab === "edge"
                        ? v.edge_data_url
                        : v.image_data_url;
                  return (
                    <div key={v.camera_id} className="panel">
                      {src && <img src={src} alt={`${v.label} ${renderPassTab}`} style={{ width: "100%", display: "block" }} />}
                      <div style={{ padding: 10 }}>
                        <div className="card-head">
                          <strong style={{ fontSize: "0.86rem" }}>{v.label}</strong>
                          <span className={`pill ${v.alignment.passed ? "pill-ok" : "pill-warn"}`}>Lock {Math.round(v.alignment.opening_lock_score * 100)}%</span>
                        </div>
                        <span className="helper">Edge recall: {Math.round(v.alignment.edge_recall * 100)}% · ILLUSTRATIVE</span>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
            {exteriorPlan?.render_prompt && (
              <div className="summary-card" style={{ marginTop: 12 }}>
                <strong style={{ fontSize: "0.78rem" }}>Conditioned Prompt</strong>
                <span className="helper" style={{ fontSize: "0.72rem" }}>{exteriorPlan.render_prompt}</span>
              </div>
            )}
          </div>
        </div>
      )}
      <CyclesRenderModal
        open={cyclesModalOpen}
        model={model}
        materialKey={state.exteriorMaterial}
        facadeStyle={facadeStyle}
        lightingMode={lightingModeOf(state.lightingValue)}
        exteriorPlan={exteriorPlan}
        exportGlbBlob={exportGlbBlob}
        onPreviewWalkthrough={startCinematicPreview}
        onClose={() => setCyclesModalOpen(false)}
      />
    </StudioShell>
  );
}
