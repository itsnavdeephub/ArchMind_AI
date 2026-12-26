"use client";

import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import {
  API_BASE,
  type DevelopmentTypeDto,
  type SiteDevelopmentModelDto,
  type SiteDevResponseDto,
  type SiteMetricsSummaryDto,
} from "../lib/studioApi";
import { StudioShell } from "./StudioShell";

const MM = 0.001;

function rectBounds(pts: Array<{ x: number; y: number }>) {
  const xs = pts.map((p) => p.x);
  const ys = pts.map((p) => p.y);
  return { x0: Math.min(...xs), y0: Math.min(...ys), x1: Math.max(...xs), y1: Math.max(...ys) };
}

export function MasterplanWorkspace() {
  const [name, setName] = useState("Greenview Residency");
  const [devType, setDevType] = useState<DevelopmentTypeDto>("housing_society");
  const [widthM, setWidthM] = useState(90);
  const [depthM, setDepthM] = useState(75);
  const [numBlocks, setNumBlocks] = useState(4);
  const [floorsPerBlock, setFloorsPerBlock] = useState(8);
  const [stiltFloors, setStiltFloors] = useState(1);
  const [includeClub, setIncludeClub] = useState(true);
  const [includeBasement, setIncludeBasement] = useState(false);

  const [viewMode, setViewMode] = useState<"2d" | "3d">("2d");
  const [layers, setLayers] = useState({
    roads: true,
    fire: true,
    parks: true,
    parking: true,
    water: true,
    sewer: true,
    storm: false,
  });

  const [model, setModel] = useState<SiteDevelopmentModelDto | null>(null);
  const [metrics, setMetrics] = useState<SiteMetricsSummaryDto | null>(null);
  const [masterplanId, setMasterplanId] = useState<string | null>(null);
  const [saveMsg, setSaveMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const canvasRef = useRef<HTMLDivElement | null>(null);

  const generate = async () => {
    setBusy(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/studio/site-dev/generate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: name.trim() || "Campus Masterplan",
          development_type: devType,
          width_mm: Math.round(widthM * 1000),
          depth_mm: Math.round(depthM * 1000),
          num_blocks: numBlocks,
          floors_per_block: floorsPerBlock,
          stilt_or_podium_floors: stiltFloors,
          include_clubhouse: includeClub,
          include_basement_parking: includeBasement,
        }),
      });
      if (!res.ok) throw new Error(`Site-dev API failed (${res.status})`);
      const data = (await res.json()) as SiteDevResponseDto;
      setModel(data.model);
      setMetrics(data.metrics);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not generate masterplan.");
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    void generate();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Build live 3D Three.js campus massing view when in 3D mode.
  useEffect(() => {
    if (viewMode !== "3d" || !model || !canvasRef.current) return;
    const container = canvasRef.current;
    const w = container.clientWidth || 800;
    const h = container.clientHeight || 540;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0xeef2f4);
    const camera = new THREE.PerspectiveCamera(46, w / h, 0.5, 600);
    const siteW = model.width_mm * MM;
    const siteD = model.depth_mm * MM;
    camera.position.set(siteW * 0.9, Math.max(siteW, siteD) * 0.65, siteD * 0.95);

    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
    renderer.setSize(w, h);
    renderer.shadowMap.enabled = true;
    container.innerHTML = "";
    container.appendChild(renderer.domElement);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.target.set(siteW / 2, 4, -siteD / 2);
    controls.enableDamping = true;
    controls.update();

    scene.add(new THREE.HemisphereLight(0xffffff, 0xb8b2a6, 0.9));
    const sun = new THREE.DirectionalLight(0xfff1d6, 1.25);
    sun.position.set(siteW * 0.8, 90, siteD * 0.7);
    sun.castShadow = true;
    scene.add(sun);

    const to3 = (xMm: number, yMm: number, zMm = 0) => new THREE.Vector3(xMm * MM, zMm * MM, -yMm * MM);

    // Site ground slab
    const ground = new THREE.Mesh(
      new THREE.BoxGeometry(siteW, 0.4, siteD),
      new THREE.MeshStandardMaterial({ color: 0xdfe3da, roughness: 0.95 }),
    );
    ground.position.copy(to3(model.width_mm / 2, model.depth_mm / 2, -200));
    ground.receiveShadow = true;
    scene.add(ground);

    // Roads
    if (layers.roads) {
      const roadMat = new THREE.MeshStandardMaterial({ color: 0x4b5563, roughness: 0.92 });
      for (const r of model.roads) {
        for (let i = 0; i < r.centerline_mm.length - 1; i++) {
          const a = r.centerline_mm[i];
          const b = r.centerline_mm[i + 1];
          const dx = b.x - a.x;
          const dy = b.y - a.y;
          const len = Math.hypot(dx, dy);
          if (len < 10) continue;
          const seg = new THREE.Mesh(new THREE.BoxGeometry(len * MM, 0.12, r.width_mm * MM), roadMat);
          seg.position.copy(to3((a.x + b.x) / 2, (a.y + b.y) / 2, 60));
          seg.rotation.y = Math.atan2(dy, dx);
          seg.receiveShadow = true;
          scene.add(seg);
        }
      }
    }

    // Parks & low-poly trees
    if (layers.parks) {
      const parkMat = new THREE.MeshStandardMaterial({ color: 0x7ba063, roughness: 0.95 });
      const trunkMat = new THREE.MeshStandardMaterial({ color: 0x6b4b34 });
      const leafMat = new THREE.MeshStandardMaterial({ color: 0x4d733f });
      for (const p of model.open_spaces) {
        const b = rectBounds(p.polygon_mm);
        const mesh = new THREE.Mesh(new THREE.BoxGeometry((b.x1 - b.x0) * MM, 0.18, (b.y1 - b.y0) * MM), parkMat);
        mesh.position.copy(to3((b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2, 90));
        scene.add(mesh);
        for (const t of p.tree_positions_mm) {
          const trunk = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.3, 3.0, 6), trunkMat);
          trunk.position.copy(to3(t.x, t.y, 1500));
          const crown = new THREE.Mesh(new THREE.IcosahedronGeometry(1.9, 1), leafMat);
          crown.position.copy(to3(t.x, t.y, 4200));
          scene.add(trunk, crown);
        }
      }
    }

    // Parking apron
    if (layers.parking) {
      const pkMat = new THREE.MeshStandardMaterial({ color: 0x8b8e92, roughness: 0.9 });
      for (const pk of model.parking_zones) {
        if (pk.kind !== "surface_visitor") continue;
        const b = rectBounds(pk.polygon_mm);
        const mesh = new THREE.Mesh(new THREE.BoxGeometry((b.x1 - b.x0) * MM, 0.16, (b.y1 - b.y0) * MM), pkMat);
        mesh.position.copy(to3((b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2, 80));
        scene.add(mesh);
      }
    }

    // Multi-storey buildings + rooftop lift/stair cores
    for (const blk of model.buildings) {
      const b = rectBounds(blk.footprint_mm);
      const bw = (b.x1 - b.x0) * MM;
      const bd = (b.y1 - b.y0) * MM;
      const bh = blk.height_mm * MM;
      const color =
        blk.kind === "commercial_block"
          ? 0x627c92
          : blk.kind === "amenity_clubhouse"
            ? 0xc4956b
            : blk.kind === "mixed_use_block"
              ? 0xa49681
              : 0xe6dfd3;
      const tower = new THREE.Mesh(
        new THREE.BoxGeometry(bw, bh, bd),
        new THREE.MeshStandardMaterial({ color, roughness: 0.72 }),
      );
      tower.position.copy(to3((b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2, blk.height_mm / 2));
      tower.castShadow = true;
      tower.receiveShadow = true;
      scene.add(tower);

      // Floor-plate slab bands
      const bandMat = new THREE.MeshStandardMaterial({ color: 0x3b444d, roughness: 0.6 });
      for (let f = 1; f < blk.total_floors; f++) {
        const band = new THREE.Mesh(new THREE.BoxGeometry(bw + 0.18, 0.22, bd + 0.18), bandMat);
        band.position.copy(to3((b.x0 + b.x1) / 2, (b.y0 + b.y1) / 2, f * blk.floor_to_floor_height_mm));
        scene.add(band);
      }

      // Vertical core overrun (lifts & stair headroom)
      const cb = rectBounds(blk.vertical_core.footprint_mm);
      const coreMesh = new THREE.Mesh(
        new THREE.BoxGeometry((cb.x1 - cb.x0) * MM, 2.8, (cb.y1 - cb.y0) * MM),
        new THREE.MeshStandardMaterial({ color: 0x2f3b44, roughness: 0.75 }),
      );
      coreMesh.position.copy(to3((cb.x0 + cb.x1) / 2, (cb.y0 + cb.y1) / 2, blk.height_mm + 1400));
      scene.add(coreMesh);
    }

    // Swimming pool amenity
    for (const am of model.amenities) {
      if (am.kind === "swimming_pool") {
        const pool = new THREE.Mesh(
          new THREE.BoxGeometry(11, 0.28, 6.5),
          new THREE.MeshStandardMaterial({ color: 0x3ea4c8, roughness: 0.2 }),
        );
        pool.position.copy(to3(am.position_mm.x, am.position_mm.y, 180));
        scene.add(pool);
      }
    }

    // Elevated utility overlays when toggled
    const pipeColors: Record<string, number> = {
      water_supply: 0x2563eb,
      sewerage: 0xb45309,
      stormwater_drainage: 0x0d9488,
    };
    for (const p of model.utilities.pipes) {
      if (p.network === "water_supply" && !layers.water) continue;
      if (p.network === "sewerage" && !layers.sewer) continue;
      if (p.network === "stormwater_drainage" && !layers.storm) continue;
      const pts = p.points_mm.map((pt) => to3(pt.x, pt.y, 450));
      const line = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(pts),
        new THREE.LineBasicMaterial({ color: pipeColors[p.network] ?? 0x333333 }),
      );
      scene.add(line);
    }

    let raf = 0;
    const loop = () => {
      raf = requestAnimationFrame(loop);
      controls.update();
      renderer.render(scene, camera);
    };
    loop();

    const onResize = () => {
      const nw = container.clientWidth || 800;
      const nh = container.clientHeight || 540;
      camera.aspect = nw / nh;
      camera.updateProjectionMatrix();
      renderer.setSize(nw, nh);
    };
    window.addEventListener("resize", onResize);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", onResize);
      controls.dispose();
      renderer.dispose();
    };
  }, [viewMode, model, layers]);

  const exportJson = () => {
    if (!model) return;
    const blob = new Blob([JSON.stringify({ model, metrics }, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${model.site_id}_masterplan.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const saveMasterplanToCloud = async () => {
    if (!model) return;
    setError(null);
    setSaveMsg(null);
    try {
      const res = await fetch(`${API_BASE}/api/masterplans`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          id: masterplanId,
          name: model.name,
          development_type: model.development_type,
          model,
          metrics,
        }),
      });
      if (res.status === 401) {
        setError("Sign in first to save masterplans.");
        return;
      }
      if (!res.ok) throw new Error(`Save failed (${res.status})`);
      const saved = (await res.json()) as { id: string };
      setMasterplanId(saved.id);
      setSaveMsg(`Saved masterplan "${model.name}" (${saved.id}).`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save masterplan.");
    }
  };

  const inspector = (
    <>
      <div className="inspector-top">
        <span className="eyebrow">Masterplan Studio</span>
        <h2 className="serif-title">Site Development</h2>
        <span className="helper">Multi-building societies &amp; commercial campuses (no 2-floor limit).</span>
      </div>

      <div className="field-grid">
        <label className="field-label" style={{ gridColumn: "1 / -1" }}>
          Project name
          <input value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <label className="field-label" style={{ gridColumn: "1 / -1" }}>
          Development type
          <select value={devType} onChange={(e) => setDevType(e.target.value as DevelopmentTypeDto)}>
            <option value="housing_society">Housing Society (Apartments)</option>
            <option value="commercial_complex">Commercial Complex</option>
            <option value="mixed_use">Mixed-Use (Retail + Residential)</option>
          </select>
        </label>
        <label className="field-label">
          Site width (m)
          <input type="number" min={30} max={500} value={widthM} onChange={(e) => setWidthM(Number(e.target.value) || 60)} />
        </label>
        <label className="field-label">
          Site depth (m)
          <input type="number" min={30} max={500} value={depthM} onChange={(e) => setDepthM(Number(e.target.value) || 60)} />
        </label>
        <label className="field-label">
          Building blocks
          <input type="number" min={1} max={8} value={numBlocks} onChange={(e) => setNumBlocks(Math.max(1, Math.min(8, Number(e.target.value) || 1)))} />
        </label>
        <label className="field-label">
          Floors / block
          <input type="number" min={2} max={25} value={floorsPerBlock} onChange={(e) => setFloorsPerBlock(Math.max(2, Math.min(25, Number(e.target.value) || 4)))} />
        </label>
        <label className="field-label" style={{ gridColumn: "1 / -1" }}>
          Stilt / podium levels
          <input type="number" min={0} max={4} value={stiltFloors} onChange={(e) => setStiltFloors(Math.max(0, Math.min(4, Number(e.target.value) || 0)))} />
        </label>
      </div>

      <div style={{ display: "flex", gap: 10, flexWrap: "wrap", fontSize: "0.76rem" }}>
        <label style={{ display: "flex", alignItems: "center", gap: 5 }}>
          <input type="checkbox" checked={includeClub} onChange={(e) => setIncludeClub(e.target.checked)} />
          <span>Clubhouse</span>
        </label>
        <label style={{ display: "flex", alignItems: "center", gap: 5 }}>
          <input type="checkbox" checked={includeBasement} onChange={(e) => setIncludeBasement(e.target.checked)} />
          <span>Basement parking</span>
        </label>
      </div>

      <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={() => void generate()}>
        {busy ? "Generating…" : "Generate masterplan"}
      </button>

      {/* Network & Layer Toggles */}
      <div className="inspector-section" style={{ gap: 5 }}>
        <h3 className="inspector-section-title">Masterplan layers</h3>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 4, fontSize: "0.74rem" }}>
          {(
            [
              ["roads", "Internal roads"],
              ["fire", "Fire loop"],
              ["parks", "Parks & trees"],
              ["parking", "Parking zones"],
              ["water", "Water supply"],
              ["sewer", "Sewer / STP"],
              ["storm", "Stormwater"],
            ] as const
          ).map(([k, lbl]) => (
            <label key={k} style={{ display: "flex", alignItems: "center", gap: 5, cursor: "pointer" }}>
              <input
                type="checkbox"
                checked={layers[k]}
                onChange={(e) => setLayers((prev) => ({ ...prev, [k]: e.target.checked }))}
              />
              <span>{lbl}</span>
            </label>
          ))}
        </div>
      </div>

      {metrics && (
        <div className="summary-card" style={{ padding: "10px 12px", fontSize: "0.74rem", display: "grid", gap: 4 }}>
          <div className="card-head">
            <strong>Site Metrics (UNVERIFIED)</strong>
            <span className={`pill ${metrics.is_valid ? "pill-ok" : "pill-err"}`}>
              {metrics.is_valid ? "VALID" : "ISSUES"}
            </span>
          </div>
          <div className="kv-row"><span className="kv-key">Total BUA / FAR</span><span className="kv-val">{metrics.total_bua_sqm.toLocaleString()} m² · {metrics.far_fsi}</span></div>
          <div className="kv-row"><span className="kv-key">Coverage / Open</span><span className="kv-val">{metrics.ground_coverage_pct}% / {metrics.open_space_pct}%</span></div>
          <div className="kv-row"><span className="kv-key">Units / Occupants</span><span className="kv-val">{metrics.total_units} / {metrics.total_estimated_occupants}</span></div>
          <div className="kv-row"><span className="kv-key">Lifts / Shared stairs</span><span className="kv-val">{metrics.total_lifts} / {metrics.total_shared_stairs}</span></div>
          <div className="kv-row"><span className="kv-key">Parking bays (est.)</span><span className="kv-val">{metrics.total_parking_bays}</span></div>
          <div className="kv-row"><span className="kv-key">Water / Sewage</span><span className="kv-val">{metrics.water_demand_kld} / {metrics.sewage_load_kld} kLD</span></div>
        </div>
      )}

      {saveMsg && <span className="helper" style={{ color: "var(--accent)" }}>{saveMsg}</span>}
      {error && <span className="helper" style={{ color: "var(--err)" }}>{error}</span>}

      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 6 }}>
        <button type="button" className="btn btn-sm" disabled={!model} onClick={() => void saveMasterplanToCloud()}>
          Save campus
        </button>
        <button type="button" className="btn btn-sm" disabled={!model} onClick={exportJson}>
          Export JSON
        </button>
      </div>
    </>
  );

  return (
    <StudioShell
      activeTab="masterplan"
      stageMode="bleed"
      inspector={inspector}
      projectTitleOverride={model?.name ?? name}
      onSaveOverride={saveMasterplanToCloud}
      onExportOverride={exportJson}
    >
      <div className="hero-3d-shell">
        <div className="hero-3d-viewport" style={{ background: "#faf8f4" }}>
          <div style={{ position: "absolute", top: 16, left: "50%", transform: "translateX(-50%)", zIndex: 12 }}>
            <div className="float-pills">
              <button type="button" className={viewMode === "2d" ? "active" : ""} onClick={() => setViewMode("2d")}>2D Masterplan</button>
              <button type="button" className={viewMode === "3d" ? "active" : ""} onClick={() => setViewMode("3d")}>3D Campus</button>
            </div>
          </div>

          {viewMode === "3d" ? (
            <div ref={canvasRef} className="viewer-canvas" />
          ) : (
            model && (
              <svg
                viewBox={`-4000 -4000 ${model.width_mm + 8000} ${model.depth_mm + 8000}`}
                style={{ width: "100%", height: "100%", display: "block" }}
                aria-label="Site masterplan SVG"
              >
                {/* Plot boundary */}
                <rect x={0} y={0} width={model.width_mm} height={model.depth_mm} fill="#f2f1eb" stroke="#2c3e32" strokeWidth={400} />

                {/* Internal roads */}
                {layers.roads && model.roads.map((r) => (
                  <polyline
                    key={r.id}
                    points={r.centerline_mm.map((p) => `${p.x},${model.depth_mm - p.y}`).join(" ")}
                    fill="none"
                    stroke="#6b7280"
                    strokeWidth={r.width_mm}
                    strokeLinejoin="round"
                    opacity={0.75}
                  />
                ))}

                {/* Emergency fire loop */}
                {layers.fire && (
                  <>
                    <polyline
                      points={model.emergency_access.loop_points_mm.map((p) => `${p.x},${model.depth_mm - p.y}`).join(" ")}
                      fill="none"
                      stroke="#dc2626"
                      strokeWidth={360}
                      strokeDasharray="1400,900"
                    />
                    {model.emergency_access.hydrant_positions_mm.map((h, i) => (
                      <circle key={i} cx={h.x} cy={model.depth_mm - h.y} r={900} fill="#dc2626" />
                    ))}
                  </>
                )}

                {/* Community parks */}
                {layers.parks && model.open_spaces.map((op) => {
                  const b = rectBounds(op.polygon_mm);
                  return (
                    <g key={op.id}>
                      <rect x={b.x0} y={model.depth_mm - b.y1} width={b.x1 - b.x0} height={b.y1 - b.y0} fill="#c4dbb0" stroke="#4f7743" strokeWidth={200} />
                      <text x={(b.x0 + b.x1) / 2} y={model.depth_mm - (b.y0 + b.y1) / 2} fontSize={1800} textAnchor="middle" fill="#234224" fontWeight="600">
                        {op.name}
                      </text>
                      {op.tree_positions_mm.map((t, ti) => (
                        <circle key={ti} cx={t.x} cy={model.depth_mm - t.y} r={1100} fill="#5c8a47" opacity={0.78} />
                      ))}
                    </g>
                  );
                })}

                {/* Surface visitor parking */}
                {layers.parking && model.parking_zones.filter((pk) => pk.kind === "surface_visitor").map((pk) => {
                  const b = rectBounds(pk.polygon_mm);
                  return (
                    <g key={pk.id}>
                      <rect x={b.x0} y={model.depth_mm - b.y1} width={b.x1 - b.x0} height={b.y1 - b.y0} fill="#cbd5e1" stroke="#475569" strokeWidth={180} />
                      <text x={(b.x0 + b.x1) / 2} y={model.depth_mm - (b.y0 + b.y1) / 2 + 500} fontSize={1200} textAnchor="middle" fill="#1e293b">
                        Parking ({pk.estimated_car_bays} bays)
                      </text>
                    </g>
                  );
                })}

                {/* Buildings + Lift/Stair Vertical Cores */}
                {model.buildings.map((blk) => {
                  const b = rectBounds(blk.footprint_mm);
                  const cb = rectBounds(blk.vertical_core.footprint_mm);
                  const fill = blk.kind === "commercial_block" ? "#9cb5c9" : blk.kind === "amenity_clubhouse" ? "#e0c3a4" : "#ece5d8";
                  return (
                    <g key={blk.id}>
                      <rect x={b.x0} y={model.depth_mm - b.y1} width={b.x1 - b.x0} height={b.y1 - b.y0} fill={fill} stroke="#1f2933" strokeWidth={280} />
                      <rect x={cb.x0} y={model.depth_mm - cb.y1} width={cb.x1 - cb.x0} height={cb.y1 - cb.y0} fill="#334155" opacity={0.85} />
                      <text x={(b.x0 + b.x1) / 2} y={model.depth_mm - b.y1 + 2600} fontSize={1700} textAnchor="middle" fill="#111827" fontWeight="700">
                        {blk.name} ({blk.total_floors}F)
                      </text>
                      <text x={(cb.x0 + cb.x1) / 2} y={model.depth_mm - (cb.y0 + cb.y1) / 2 + 450} fontSize={1000} textAnchor="middle" fill="#f8fafc">
                        {blk.vertical_core.lift_count}L / {blk.vertical_core.stair_count}S
                      </text>
                    </g>
                  );
                })}

                {/* Utility networks */}
                {model.utilities.pipes.map((p) => {
                  if (p.network === "water_supply" && !layers.water) return null;
                  if (p.network === "sewerage" && !layers.sewer) return null;
                  if (p.network === "stormwater_drainage" && !layers.storm) return null;
                  const stroke = p.network === "water_supply" ? "#2563eb" : p.network === "sewerage" ? "#b45309" : "#0d9488";
                  return (
                    <polyline
                      key={p.id}
                      points={p.points_mm.map((pt) => `${pt.x},${model.depth_mm - pt.y}`).join(" ")}
                      fill="none"
                      stroke={stroke}
                      strokeWidth={340}
                      opacity={0.88}
                    />
                  );
                })}

                {/* Utility nodes */}
                {model.utilities.nodes.map((n) => {
                  if (n.network === "water_supply" && !layers.water) return null;
                  if (n.network === "sewerage" && !layers.sewer) return null;
                  if (n.network === "stormwater_drainage" && !layers.storm) return null;
                  const fill = n.network === "water_supply" ? "#1d4ed8" : n.network === "sewerage" ? "#92400e" : "#0f766e";
                  return <circle key={n.id} cx={n.position_mm.x} cy={model.depth_mm - n.position_mm.y} r={850} fill={fill} />;
                })}

                {/* Amenities markers */}
                {model.amenities.map((am) => (
                  <g key={am.id}>
                    <rect x={am.position_mm.x - 1000} y={model.depth_mm - am.position_mm.y - 1000} width={2000} height={2000} rx={350} fill={am.kind === "swimming_pool" ? "#38bdf8" : "#14532d"} opacity={0.85} />
                    <text x={am.position_mm.x} y={model.depth_mm - am.position_mm.y + 2400} fontSize={950} textAnchor="middle" fill="#14532d">{am.kind.replace("_", " ")}</text>
                  </g>
                ))}

                {/* North arrow */}
                <g transform={`translate(${model.width_mm + 1600}, 2000)`}>
                  <polygon points="0,-1600 -700,800 0,300 700,800" fill="#1f2933" />
                  <text x={0} y={2400} fontSize={1400} textAnchor="middle" fill="#1f2933" fontWeight="700">N</text>
                </g>

                {/* Dimension scale labels */}
                <text x={model.width_mm / 2} y={model.depth_mm + 2400} fontSize={1700} textAnchor="middle" fill="#334155">
                  Site: {(model.width_mm / 1000).toFixed(0)} m × {(model.depth_mm / 1000).toFixed(0)} m · Legend: Blue=Water · Amber=Sewer · Red dashed=Fire loop
                </text>
              </svg>
            )
          )}
        </div>
      </div>
    </StudioShell>
  );
}
