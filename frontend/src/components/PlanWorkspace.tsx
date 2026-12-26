"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { API_BASE, isConversationalProposalPrompt, type ArchitecturalEvaluationDto } from "../lib/studioApi";
import {
  mm2ToM2,
  mmToM,
  polygonAreaMm2,
  polygonBoundsMm,
  polygonCentroidMm,
  STUDIO_OPTIONS,
  type OptionKey,
} from "../lib/studioModels";
import { buildBuildingScene, modelToThree } from "../three/sceneBuilder";
import type { BuildingModel, Floor, Point2D, Room } from "../types/building";
import { AskArchMindCard } from "./AskArchMindCard";
import { IntelligenceModal } from "./IntelligenceModal";
import {
  ChevronRightIcon,
  CursorIcon,
  DoorToolIcon,
  ExpandIcon,
  LayersIcon,
  MeasureToolIcon,
  MinusIcon,
  PlusIcon,
  roomIconFor,
  SofaIcon,
  WallToolIcon,
  WindowToolIcon,
} from "./StudioIcons";
import { useStudio } from "./StudioProvider";
import { StudioShell } from "./StudioShell";

type PlanViewMode = "2d" | "3d" | "compare";
type DraftTool = "select" | "wall" | "door" | "window" | "furniture" | "measure";

function roomFill(room: Room, selected: boolean): string {
  if (selected) return "#e2ead9";
  if (room.is_exterior) return "#ece8de";
  switch (room.room_type) {
    case "bathroom":
    case "toilet":
    case "utility":
      return "#e6ecec";
    case "bedroom":
    case "master_bedroom":
      return "#f4ede1";
    case "kitchen":
      return "#f2ebe0";
    default:
      return "#faf7f2";
  }
}

function FloorPlan3DCutaway({ model, floorIndex }: { model: BuildingModel; floorIndex: number }) {
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const container = ref.current;
    if (!container) return;
    const w = container.clientWidth || 720;
    const h = container.clientHeight || 520;
    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0xfaf8f4);

    const camera = new THREE.PerspectiveCamera(42, w / h, 0.1, 120);
    const renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance" });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
    renderer.setSize(w, h);
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFShadowMap;
    renderer.shadowMap.autoUpdate = false;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.05;
    container.innerHTML = "";
    container.appendChild(renderer.domElement);

    scene.add(new THREE.HemisphereLight(0xfffaf0, 0xc9beaa, 0.95));
    const sun = new THREE.DirectionalLight(0xfff0d4, 1.25);
    sun.position.set(16, 26, 14);
    sun.castShadow = true;
    sun.shadow.mapSize.set(1024, 1024);
    scene.add(sun);

    const built = buildBuildingScene(model);
    built.roofGroup.visible = false;
    built.materials.wallExterior.color.setHex(0xeae3d6);
    built.materials.wallInterior.color.setHex(0xdfd6c7);
    built.materials.plot.color.setHex(0xf3efe7);
    built.floorGroups.forEach((grp, idx) => {
      grp.visible = idx <= floorIndex;
    });
    scene.add(built.root);
    renderer.shadowMap.needsUpdate = true;

    const orbit = new OrbitControls(camera, renderer.domElement);
    orbit.enableDamping = true;
    orbit.dampingFactor = 0.08;
    orbit.maxPolarAngle = Math.PI / 2 - 0.12;
    const center = modelToThree(model.plot.width_mm / 2, model.plot.depth_mm / 2, floorIndex * 3000 + 800);
    const span = Math.max(model.plot.width_mm, model.plot.depth_mm) * 0.00145;
    camera.position.set(center.x + span * 0.18, Math.max(15, span * 1.12), center.z + span * 0.72);
    orbit.target.copy(center);
    orbit.update();

    const onResize = () => {
      const nw = container.clientWidth || 720;
      const nh = container.clientHeight || 520;
      camera.aspect = nw / nh;
      camera.updateProjectionMatrix();
      renderer.setSize(nw, nh);
    };
    window.addEventListener("resize", onResize);

    let raf = 0;
    const animate = () => {
      raf = requestAnimationFrame(animate);
      orbit.update();
      renderer.render(scene, camera);
    };
    raf = requestAnimationFrame(animate);

    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", onResize);
      orbit.dispose();
      built.dispose();
      renderer.dispose();
    };
  }, [model, floorIndex]);

  return <div ref={ref} style={{ position: "absolute", inset: 0 }} />;
}

export function PlanWorkspace() {
  const {
    state,
    activeOption,
    activeModel,
    availableOptions,
    validationData,
    ratesCsvText,
    selectOption,
    applyEditCommand,
    proposeConversationalEdit,
    exportArtifact,
  } = useStudio();
  const model = activeModel;

  const [viewMode, setViewMode] = useState<PlanViewMode>("2d");
  const [floorIndex, setFloorIndex] = useState(0);
  const [activeTool, setActiveTool] = useState<DraftTool>("select");
  const [zoom, setZoom] = useState(1);
  const [selectedRoomId, setSelectedRoomId] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [showRulesModal, setShowRulesModal] = useState(false);
  const [showIntelModal, setShowIntelModal] = useState(false);
  const [intelReport, setIntelReport] = useState<ArchitecturalEvaluationDto | null>(null);
  const [intelBusy, setIntelBusy] = useState(false);
  const [intelError, setIntelError] = useState<string | null>(null);
  const [measurePts, setMeasurePts] = useState<Point2D[]>([]);
  const [editBusy, setEditBusy] = useState(false);
  const [editReply, setEditReply] = useState<string | null>(null);

  const floor: Floor = useMemo(
    () => model.floors.find((f) => f.index === floorIndex) ?? model.floors[0],
    [model, floorIndex],
  );

  const floorRooms = floor.rooms ?? [];
  const floorWalls = floor.walls ?? [];
  const floorDoors = floor.doors ?? [];
  const floorWindows = floor.windows ?? [];
  const floorFurniture = floor.furniture ?? [];

  useEffect(() => {
    setFloorIndex(0);
    setSelectedRoomId((model.floors[0]?.rooms ?? [])[0]?.id ?? null);
    setMeasurePts([]);
  }, [model.project.id]);

  const selectedRoom = floorRooms.find((r) => r.id === selectedRoomId) ?? null;

  const padMm = 1400;
  const vbW = model.plot.width_mm + padMm * 2;
  const vbH = model.plot.depth_mm + padMm * 2;
  const toSvgY = (yMm: number) => model.plot.depth_mm - yMm;

  const wallById = useMemo(
    () => new Map(floorWalls.map((w) => [w.id, w])),
    [floorWalls],
  );

  const runIntelligenceEval = async () => {
    setIntelError(null);
    setIntelBusy(true);
    try {
      const res = await fetch(`${API_BASE}/api/studio/evaluate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          model,
          latitude_deg: Number.parseFloat(state.lat) || 30.901,
          longitude_deg: Number.parseFloat(state.lon) || 75.8573,
          timezone_offset_hours: Number.parseFloat(state.tzOffset) || 5.5,
          budget_limit: state.budgetCapInr ?? undefined,
          rates_csv_text: ratesCsvText ?? undefined,
        }),
      });
      if (!res.ok) throw new Error(`Evaluation failed (${res.status})`);
      setIntelReport((await res.json()) as ArchitecturalEvaluationDto);
    } catch (err) {
      setIntelError(err instanceof Error ? err.message : "Could not reach /api/studio/evaluate.");
    } finally {
      setIntelBusy(false);
    }
  };

  const runEdit = async (text: string) => {
    setEditBusy(true);
    setEditReply(null);
    try {
      if (isConversationalProposalPrompt(text)) {
        const prop = await proposeConversationalEdit(text);
        setEditReply(`[preview · ${prop.status}] ${prop.summary}`);
      } else {
        const outcome = await applyEditCommand(text);
        setEditReply(`[${outcome.status}] ${outcome.message}`);
      }
    } catch (err) {
      setEditReply(err instanceof Error ? err.message : "Could not reach edit API.");
    } finally {
      setEditBusy(false);
    }
  };

  const handleSvgMeasureClick = (e: React.MouseEvent<SVGSVGElement>) => {
    if (activeTool !== "measure") return;
    const svg = e.currentTarget;
    const ctm = svg.getScreenCTM();
    if (!ctm) return;
    // Exact inverse SVG screen CTM accounts for preserveAspectRatio letterboxing (Bug 2 fix)!
    const pt = svg.createSVGPoint();
    pt.x = e.clientX;
    pt.y = e.clientY;
    const local = pt.matrixTransform(ctm.inverse());
    const xMm = Math.round(local.x);
    const yMm = Math.round(model.plot.depth_mm - local.y);
    setMeasurePts((prev) => (prev.length >= 2 ? [{ x: xMm, y: yMm }] : [...prev, { x: xMm, y: yMm }]));
  };

  const measuredMm =
    measurePts.length === 2
      ? Math.round(Math.hypot(measurePts[1].x - measurePts[0].x, measurePts[1].y - measurePts[0].y))
      : null;

  const toolReadout = (() => {
    if (activeTool === "wall") return `${floorWalls.length} walls on ${floor.name}`;
    if (activeTool === "door") return `${floorDoors.length} doors (click Ask ArchMind to resize or add)`;
    if (activeTool === "window") return `${floorWindows.length} windows`;
    if (activeTool === "furniture") return `${floorFurniture.length} furniture items`;
    if (activeTool === "measure") {
      return measuredMm !== null
        ? `Measured distance: ${measuredMm} mm (${(measuredMm / 1000).toFixed(2)} m / ${(measuredMm / 304.8).toFixed(1)} ft)`
        : "Click two points on the plan to measure in mm";
    }
    return null;
  })();

  const rulesSummary = validationData?.rules.summary;
  const geomValid = validationData?.validation.is_valid ?? true;

  const inspector = (
    <>
      <div className="inspector-top">
        <div className="card-head">
          <span className="eyebrow">Floor Plan</span>
          <button
            type="button"
            className={`pill ${
              !geomValid || (rulesSummary?.failed ?? 0) > 0
                ? "pill-err"
                : (rulesSummary?.unverified ?? 0) > 0
                  ? "pill-warn"
                  : "pill-ok"
            }`}
            style={{ cursor: "pointer" }}
            onClick={() => setShowRulesModal(true)}
          >
            {rulesSummary
              ? `${rulesSummary.passed}P · ${rulesSummary.failed}F · ${rulesSummary.unverified}U`
              : "Check rules"}
          </button>
        </div>
        <h2 className="serif-title">{floor.name}</h2>
        <span className="inspector-subtitle">
          <LayersIcon size={15} />
          <span>
            {model.floors.length} {model.floors.length === 1 ? "storey" : "storeys"} · {mmToM(model.plot.width_mm)} × {mmToM(model.plot.depth_mm)} m
          </span>
        </span>
      </div>

      <div className="inspector-section">
        <h3 className="inspector-section-title">Layout options</h3>
        <div className="segmented-abc" role="group" aria-label="Layout options">
          {(["A", "B", "C"] as OptionKey[]).map((opt) => {
            const enabled = availableOptions.includes(opt);
            return (
              <button
                key={opt}
                type="button"
                disabled={!enabled}
                className={state.optionKey === opt ? "active" : ""}
                onClick={() => selectOption(opt)}
                title={enabled ? `Option ${opt}` : `Not generated`}
              >
                {opt}
              </button>
            );
          })}
        </div>
        <span className="helper">{activeOption.subtitle}</span>
      </div>

      <div className="inspector-section" style={{ flex: 1, minHeight: 0 }}>
        <h3 className="inspector-section-title">Spaces</h3>
        <div className="space-list" style={{ maxHeight: 205 }}>
          {floorRooms.map((room) => {
            const areaM2 = mm2ToM2(polygonAreaMm2(room.polygon));
            const active = selectedRoom?.id === room.id;
            return (
              <button
                key={room.id}
                type="button"
                className={`space-row ${active ? "active" : ""}`}
                onClick={() => setSelectedRoomId(room.id)}
              >
                <span className="space-row-left">
                  {roomIconFor(room.room_type)}
                  <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                    {room.name}
                  </span>
                </span>
                <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                  <span className="space-row-meta">{areaM2.toFixed(1)} m²</span>
                  <ChevronRightIcon size={15} />
                </span>
              </button>
            );
          })}
        </div>
      </div>

      {selectedRoom && (
        <div className="summary-card" style={{ padding: "8px 11px" }}>
          <div className="card-head">
            <strong style={{ fontSize: "0.84rem" }}>{selectedRoom.name}</strong>
            <span className="pill pill-accent">
              {mm2ToM2(polygonAreaMm2(selectedRoom.polygon)).toFixed(1)} m²
            </span>
          </div>
          {(() => {
            const b = polygonBoundsMm(selectedRoom.polygon);
            return (
              <span className="helper">
                {b.width} × {b.height} mm ({mmToM(b.width)} × {mmToM(b.height)} m)
              </span>
            );
          })()}
        </div>
      )}

      <AskArchMindCard
        placeholder='e.g. "make the kitchen 2 feet wider"'
        busy={editBusy}
        reply={editReply}
        onSubmit={runEdit}
      />

      <button
        type="button"
        className="btn btn-sm"
        onClick={() => {
          setShowIntelModal(true);
          void runIntelligenceEval();
        }}
      >
        {intelReport?.overall_score !== null && intelReport?.overall_score !== undefined
          ? `Livability score: ${intelReport.overall_score}/100 (Grade ${intelReport.overall_grade})`
          : "Run 11-point design score"}
      </button>

      <Link href="/viewer?tab=exterior" className="btn btn-primary btn-block">
        View exterior →
      </Link>
    </>
  );

  return (
    <StudioShell
      activeTab="plan"
      stageMode="bleed"
      activeFloorIndex={floor.index}
      inspector={expanded ? undefined : inspector}
    >
      <div className="plan-canvas-wrap">
        <div
          style={{
            position: "absolute",
            top: 18,
            left: 18,
            right: 18,
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            zIndex: 10,
            pointerEvents: "none",
          }}
        >
          <select
            aria-label="Select floor"
            className="float-select-pill"
            style={{ pointerEvents: "auto" }}
            value={floorIndex}
            onChange={(e) => setFloorIndex(Number(e.target.value))}
          >
            {model.floors.map((f) => (
              <option key={f.id} value={f.index}>
                {f.name}
              </option>
            ))}
          </select>

          <div className="float-pills" style={{ pointerEvents: "auto" }}>
            <button
              type="button"
              className={viewMode === "2d" ? "active" : ""}
              onClick={() => setViewMode("2d")}
            >
              2D plan
            </button>
            <button
              type="button"
              className={viewMode === "3d" ? "active" : ""}
              onClick={() => setViewMode("3d")}
            >
              3D plan
            </button>
            <button
              type="button"
              className={viewMode === "compare" ? "active" : ""}
              onClick={() => setViewMode("compare")}
            >
              Compare
            </button>
          </div>

          <button
            type="button"
            className="float-circle-btn"
            style={{ pointerEvents: "auto" }}
            aria-label={expanded ? "Show inspector" : "Expand canvas"}
            onClick={() => setExpanded((v) => !v)}
          >
            <ExpandIcon size={16} />
          </button>
        </div>

        {toolReadout && viewMode === "2d" && (
          <div
            style={{
              position: "absolute",
              top: 66,
              left: "50%",
              transform: "translateX(-50%)",
              background: "rgba(255,255,255,0.94)",
              border: "1px solid var(--line)",
              borderRadius: 999,
              padding: "5px 14px",
              fontSize: "0.78rem",
              fontWeight: 600,
              color: "var(--accent)",
              boxShadow: "var(--shadow-soft)",
              zIndex: 10,
            }}
          >
            {toolReadout}
          </div>
        )}

        {viewMode === "2d" && (
          <div
            style={{
              flex: 1,
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              padding: "76px 24px 86px",
              overflow: "auto",
            }}
          >
            <svg
              id="archmind-plan-svg"
              viewBox={`${-padMm} ${-padMm} ${vbW} ${vbH}`}
              onClick={handleSvgMeasureClick}
              style={{
                width: `${Math.round(92 * zoom)}%`,
                maxWidth: 920 * zoom,
                height: "auto",
                maxHeight: "75vh",
                cursor: activeTool === "measure" ? "crosshair" : "default",
              }}
            >
              <rect
                x={0}
                y={0}
                width={model.plot.width_mm}
                height={model.plot.depth_mm}
                fill="#ffffff"
                stroke="#c9c1b2"
                strokeWidth={35}
                strokeDasharray="180,120"
              />

              {floorRooms.map((room) => {
                const pts = room.polygon.map((p) => `${p.x},${toSvgY(p.y)}`).join(" ");
                const isSel = selectedRoom?.id === room.id;
                const c = polygonCentroidMm(room.polygon);
                const areaM2 = mm2ToM2(polygonAreaMm2(room.polygon));
                return (
                  <g
                    key={room.id}
                    style={{ cursor: activeTool === "measure" ? "crosshair" : "pointer" }}
                    onClick={(ev) => {
                      if (activeTool === "measure") return;
                      ev.stopPropagation();
                      setSelectedRoomId(room.id);
                    }}
                  >
                    <polygon
                      points={pts}
                      fill={roomFill(room, isSel)}
                      stroke={isSel ? "#123c2d" : "#d4cdc0"}
                      strokeWidth={isSel ? 55 : 22}
                    />
                    <text
                      x={c.x}
                      y={toSvgY(c.y) - 100}
                      textAnchor="middle"
                      fontSize={360}
                      fontWeight={600}
                      fill={isSel ? "#123c2d" : "#1a221e"}
                    >
                      {room.name}
                    </text>
                    <text
                      x={c.x}
                      y={toSvgY(c.y) + 290}
                      textAnchor="middle"
                      fontSize={250}
                      fill="#68726c"
                    >
                      {areaM2.toFixed(1)} m²
                    </text>
                    {isSel &&
                      room.polygon.map((pt, i) => (
                        <circle
                          key={i}
                          cx={pt.x}
                          cy={toSvgY(pt.y)}
                          r={140}
                          fill="#ffffff"
                          stroke="#123c2d"
                          strokeWidth={45}
                        />
                      ))}
                  </g>
                );
              })}

              {activeTool !== "wall" &&
                floorFurniture.map((item) => (
                  <g
                    key={item.id}
                    transform={`translate(${item.position.x}, ${toSvgY(item.position.y)}) rotate(${-(item.rotation_deg ?? 0)})`}
                    opacity={activeTool === "furniture" ? 1 : 0.72}
                  >
                    <rect
                      x={-item.width_mm / 2}
                      y={-item.depth_mm / 2}
                      width={item.width_mm}
                      height={item.depth_mm}
                      rx={60}
                      fill={activeTool === "furniture" ? "#d3e0c9" : "#e8e1d3"}
                      stroke={activeTool === "furniture" ? "#123c2d" : "#8a7e6b"}
                      strokeWidth={28}
                    />
                  </g>
                ))}

              {floorWalls.map((w) => (
                <line
                  key={w.id}
                  x1={w.start.x}
                  y1={toSvgY(w.start.y)}
                  x2={w.end.x}
                  y2={toSvgY(w.end.y)}
                  stroke={activeTool === "wall" ? "#123c2d" : "#2f3330"}
                  strokeWidth={w.thickness_mm}
                  strokeLinecap="square"
                />
              ))}

              {floorDoors.map((d) => {
                const w = wallById.get(d.wall_id);
                if (!w) return null;
                const dx = w.end.x - w.start.x;
                const dy = w.end.y - w.start.y;
                const L = Math.hypot(dx, dy) || 1;
                const ux = dx / L;
                const uy = dy / L;
                const p0x = w.start.x + ux * d.offset_mm;
                const p0y = w.start.y + uy * d.offset_mm;
                const p1x = p0x + ux * d.width_mm;
                const p1y = p0y + uy * d.width_mm;
                return (
                  <g key={d.id}>
                    <line
                      x1={p0x}
                      y1={toSvgY(p0y)}
                      x2={p1x}
                      y2={toSvgY(p1y)}
                      stroke="#faf8f4"
                      strokeWidth={w.thickness_mm + 35}
                    />
                    <line
                      x1={p0x}
                      y1={toSvgY(p0y)}
                      x2={p0x - uy * d.width_mm * 0.85}
                      y2={toSvgY(p0y + ux * d.width_mm * 0.85)}
                      stroke={activeTool === "door" ? "#b45f2d" : "#7c5230"}
                      strokeWidth={activeTool === "door" ? 85 : 50}
                    />
                  </g>
                );
              })}

              {floorWindows.map((win) => {
                const w = wallById.get(win.wall_id);
                if (!w) return null;
                const dx = w.end.x - w.start.x;
                const dy = w.end.y - w.start.y;
                const L = Math.hypot(dx, dy) || 1;
                const ux = dx / L;
                const uy = dy / L;
                const p0x = w.start.x + ux * win.offset_mm;
                const p0y = w.start.y + uy * win.offset_mm;
                const p1x = p0x + ux * win.width_mm;
                const p1y = p0y + uy * win.width_mm;
                return (
                  <g key={win.id}>
                    <line
                      x1={p0x}
                      y1={toSvgY(p0y)}
                      x2={p1x}
                      y2={toSvgY(p1y)}
                      stroke="#ffffff"
                      strokeWidth={w.thickness_mm + 20}
                    />
                    <line
                      x1={p0x}
                      y1={toSvgY(p0y)}
                      x2={p1x}
                      y2={toSvgY(p1y)}
                      stroke={activeTool === "window" ? "#b45f2d" : "#4b7b8f"}
                      strokeWidth={activeTool === "window" ? 110 : 75}
                    />
                  </g>
                );
              })}

              {measurePts.length > 0 && (
                <g>
                  {measurePts.map((pt, i) => (
                    <circle key={i} cx={pt.x} cy={toSvgY(pt.y)} r={160} fill="#b45f2d" />
                  ))}
                  {measurePts.length === 2 && (
                    <>
                      <line
                        x1={measurePts[0].x}
                        y1={toSvgY(measurePts[0].y)}
                        x2={measurePts[1].x}
                        y2={toSvgY(measurePts[1].y)}
                        stroke="#b45f2d"
                        strokeWidth={60}
                        strokeDasharray="180,100"
                      />
                      <text
                        x={(measurePts[0].x + measurePts[1].x) / 2}
                        y={(toSvgY(measurePts[0].y) + toSvgY(measurePts[1].y)) / 2 - 220}
                        textAnchor="middle"
                        fontSize={360}
                        fontWeight={700}
                        fill="#b45f2d"
                      >
                        {measuredMm} mm
                      </text>
                    </>
                  )}
                </g>
              )}

              <text x={model.plot.width_mm / 2} y={model.plot.depth_mm + 680} textAnchor="middle" fontSize={360} fontWeight={600} fill="#434d47">
                {model.plot.width_mm} mm ({mmToM(model.plot.width_mm)} m)
              </text>
              <text
                x={-680}
                y={model.plot.depth_mm / 2}
                textAnchor="middle"
                fontSize={360}
                fontWeight={600}
                fill="#434d47"
                transform={`rotate(-90, -680, ${model.plot.depth_mm / 2})`}
              >
                {model.plot.depth_mm} mm ({mmToM(model.plot.depth_mm)} m)
              </text>

              <g transform={`translate(${model.plot.width_mm + 650}, 200)`}>
                <circle r={420} fill="#ffffff" stroke="#1a221e" strokeWidth={30} />
                <path d="M0,-280 L130,180 L0,90 L-130,180 Z" fill="#123c2d" />
                <text y={-490} textAnchor="middle" fontSize={320} fontWeight={700} fill="#1a221e">N</text>
              </g>
            </svg>
          </div>
        )}

        {viewMode === "3d" && <FloorPlan3DCutaway model={model} floorIndex={floor.index} />}

        {viewMode === "compare" && (
          <div
            style={{
              flex: 1,
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(230px, 1fr))",
              gap: 16,
              padding: "82px 24px 86px",
              alignContent: "start",
            }}
          >
            {STUDIO_OPTIONS.filter((opt) => availableOptions.includes(opt.option)).map((opt) => {
              const targetModel = state.modelsByOption?.[opt.option] ?? opt.model;
              const area = targetModel.floors.reduce(
                (acc, f) =>
                  acc +
                  (f.rooms ?? [])
                    .filter((r) => !r.is_exterior)
                    .reduce((s, r) => s + mm2ToM2(polygonAreaMm2(r.polygon)), 0),
                0,
              );
              const doors = targetModel.floors.reduce((s, f) => s + (f.doors ?? []).length, 0);
              const windows = targetModel.floors.reduce((s, f) => s + (f.windows ?? []).length, 0);
              const active = state.optionKey === opt.option;
              return (
                <button
                  key={opt.option}
                  type="button"
                  onClick={() => {
                    selectOption(opt.option);
                    setViewMode("2d");
                  }}
                  className="panel"
                  style={{
                    textAlign: "left",
                    padding: 18,
                    cursor: "pointer",
                    borderColor: active ? "var(--accent)" : "var(--line)",
                    boxShadow: active ? "0 0 0 2px var(--accent-soft)" : "var(--shadow-soft)",
                  }}
                >
                  <div className="card-head">
                    <span className="eyebrow">Option {opt.option}</span>
                    {active && <span className="pill pill-ok">Active</span>}
                  </div>
                  <h3 className="serif-title" style={{ fontSize: "1.45rem", marginTop: 4 }}>
                    {targetModel.project.name}
                  </h3>
                  <div className="kv-list" style={{ marginTop: 10 }}>
                    <div className="kv-row">
                      <span className="kv-key">Plot</span>
                      <span className="kv-val">{mmToM(targetModel.plot.width_mm)} × {mmToM(targetModel.plot.depth_mm)} m</span>
                    </div>
                    <div className="kv-row">
                      <span className="kv-key">Storeys</span>
                      <span className="kv-val">{targetModel.floors.length}</span>
                    </div>
                    <div className="kv-row">
                      <span className="kv-key">Enclosed area</span>
                      <span className="kv-val">{area.toFixed(1)} m²</span>
                    </div>
                    <div className="kv-row">
                      <span className="kv-key">Doors / Windows</span>
                      <span className="kv-val">{doors} / {windows}</span>
                    </div>
                  </div>
                </button>
              );
            })}
          </div>
        )}

        <div style={{ position: "absolute", bottom: 18, left: "50%", transform: "translateX(-50%)", zIndex: 10 }}>
          <div className="drafting-toolbar" role="toolbar" aria-label="Inspection tools">
            <button type="button" className={activeTool === "select" ? "active" : ""} title="Select space" onClick={() => setActiveTool("select")}>
              <CursorIcon size={17} />
            </button>
            <button type="button" className={activeTool === "wall" ? "active" : ""} title="Inspect walls" onClick={() => setActiveTool("wall")}>
              <WallToolIcon size={17} />
            </button>
            <button type="button" className={activeTool === "door" ? "active" : ""} title="Inspect doors" onClick={() => setActiveTool("door")}>
              <DoorToolIcon size={17} />
            </button>
            <button type="button" className={activeTool === "window" ? "active" : ""} title="Inspect windows" onClick={() => setActiveTool("window")}>
              <WindowToolIcon size={17} />
            </button>
            <button type="button" className={activeTool === "furniture" ? "active" : ""} title="Inspect furniture" onClick={() => setActiveTool("furniture")}>
              <SofaIcon size={17} />
            </button>
            <button
              type="button"
              className={activeTool === "measure" ? "active" : ""}
              title="Measure distance in mm"
              onClick={() => {
                setActiveTool("measure");
                setMeasurePts([]);
              }}
            >
              <MeasureToolIcon size={17} />
            </button>
          </div>
        </div>

        {viewMode === "2d" && (
          <div
            style={{
              position: "absolute",
              bottom: 18,
              right: 18,
              display: "inline-flex",
              alignItems: "center",
              background: "rgba(255,255,255,0.95)",
              border: "1px solid var(--line)",
              borderRadius: 999,
              boxShadow: "var(--shadow-float)",
              padding: "2px 4px",
              zIndex: 10,
            }}
          >
            <button type="button" className="icon-btn" aria-label="Zoom out" onClick={() => setZoom((z) => Math.max(0.65, Number((z - 0.15).toFixed(2))))}>
              <MinusIcon size={15} />
            </button>
            <button type="button" className="icon-btn" aria-label="Zoom in" onClick={() => setZoom((z) => Math.min(1.8, Number((z + 0.15).toFixed(2))))}>
              <PlusIcon size={15} />
            </button>
          </div>
        )}
      </div>

      {showIntelModal && (
        <IntelligenceModal
          report={intelReport}
          busy={intelBusy}
          error={intelError}
          onClose={() => setShowIntelModal(false)}
          onRerun={() => void runIntelligenceEval()}
        />
      )}

      {/* Live Validation & YAML Bylaw Rules Modal */}
      {showRulesModal && (
        <div className="modal-backdrop" onClick={() => setShowRulesModal(false)}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <div className="card-head">
              <div>
                <span className="eyebrow">Live Compliance Check</span>
                <h2 className="serif-title" style={{ fontSize: "1.55rem" }}>
                  Validation &amp; bylaw rules
                </h2>
              </div>
              <div style={{ display: "flex", gap: 6 }}>
                <button type="button" className="btn btn-sm" onClick={() => void exportArtifact("dxf").catch((err) => setEditReply(err instanceof Error ? err.message : "Export blocked"))}>
                  Export DXF
                </button>
                <button type="button" className="btn btn-sm" onClick={() => void exportArtifact("pdf").catch((err) => setEditReply(err instanceof Error ? err.message : "Export blocked"))}>
                  Export PDF
                </button>
                <button type="button" className="btn btn-sm" onClick={() => setShowRulesModal(false)}>
                  Close
                </button>
              </div>
            </div>

            {validationData ? (
              <>
                <div className={`summary-card ${validationData.validation.is_valid ? "status-confirmed" : "status-conflict"}`}>
                  <div className="card-head">
                    <span className="card-title">Geometry &amp; Reachability</span>
                    <span className={`pill ${validationData.validation.is_valid ? "pill-ok" : "pill-err"}`}>
                      {validationData.validation.is_valid ? "VALID" : `${validationData.validation.issues.length} issue(s)`}
                    </span>
                  </div>
                  {validationData.validation.issues.length === 0 ? (
                    <span className="helper">No room overlaps, inside buildable envelope, all rooms reachable via doors/stairs.</span>
                  ) : (
                    validationData.validation.issues.map((iss, i) => (
                      <div key={i} className="helper" style={{ color: "var(--err)" }}>
                        [{iss.code}] {iss.message}
                      </div>
                    ))
                  )}
                </div>

                <div className="helper">
                  Bylaw file: <strong>{validationData.bylaws_file}</strong> ({validationData.rules.summary.passed} pass, {validationData.rules.summary.failed} fail, {validationData.rules.summary.unverified} unverified)
                </div>

                <div style={{ display: "flex", flexDirection: "column", gap: 6, maxHeight: 300, overflowY: "auto" }}>
                  {validationData.rules.results.map((r) => (
                    <div key={r.rule_id} className="summary-card" style={{ padding: "8px 10px" }}>
                      <div className="card-head">
                        <strong style={{ fontSize: "0.84rem" }}>{r.rule_id}</strong>
                        <span
                          className={`pill ${
                            r.status === "pass"
                              ? "pill-ok"
                              : r.status === "fail"
                                ? "pill-err"
                                : "pill-warn"
                          }`}
                        >
                          {r.status.toUpperCase()}
                        </span>
                      </div>
                      <span className="helper">{r.message}</span>
                      {(r.source_document || r.clause) && (
                        <span className="helper" style={{ fontSize: "0.71rem" }}>
                          {r.source_document ?? ""} {r.clause ? `· ${r.clause}` : ""} {r.date_checked ? `· ${r.date_checked}` : ""}
                        </span>
                      )}
                    </div>
                  ))}
                </div>
              </>
            ) : (
              <span className="helper">Backend validation not loaded yet — run ./deploy/start_local.sh.</span>
            )}
          </div>
        </div>
      )}
    </StudioShell>
  );
}
