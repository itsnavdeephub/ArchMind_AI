"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { API_BASE } from "../lib/studioApi";
import { mm2ToSqFt, mmToFt, mmToM } from "../lib/studioModels";
import type { BuildingModel, PlotSide } from "../types/building";
import {
  CrosshairIcon,
  FacingIcon,
  MinusIcon,
  PlusIcon,
  PolygonIcon,
  SearchIcon,
  SiteIcon,
  SunIcon,
} from "./StudioIcons";
import { useStudio } from "./StudioProvider";
import { StudioShell } from "./StudioShell";

interface SunSample {
  timestamp_local: string;
  azimuth_deg: number;
  altitude_deg: number;
  is_above_horizon: boolean;
}

interface RoomSun {
  room_id: string;
  room_name: string;
  floor_index: number;
  sunlit_fraction: number;
  summary: string;
}

interface WindData {
  source: string;
  license: string;
  status: "VERIFIED" | "UNVERIFIED";
  prevailing_from_deg: number | null;
  prevailing_sector: string | null;
  avg_speed_ms: number | null;
}

interface SunReport {
  date_iso: string;
  samples: SunSample[];
  rooms: RoomSun[];
  wind: WindData;
  legal_boundary_notice: string;
}

interface UploadedPhoto {
  id: string;
  filename: string;
  url: string;
}

function polarToXY(azimuthDeg: number, altitudeDeg: number, rMax: number) {
  const r = rMax * Math.max(0, 1 - altitudeDeg / 90);
  const rad = (azimuthDeg * Math.PI) / 180;
  return { x: r * Math.sin(rad), y: -r * Math.cos(rad) };
}

const ROAD_ORDER: PlotSide[] = ["south", "west", "north", "east"];

export function SiteWorkspace() {
  const { state, activeModel, updateState, updateActiveModel } = useStudio();

  const [mapStyle, setMapStyle] = useState<"map" | "satellite">("satellite");
  const [mapTool, setMapTool] = useState<"pin" | "plot" | "facing">("plot");
  const [zoomSpan, setZoomSpan] = useState(0.0022);
  const [searchInput, setSearchInput] = useState(state.locationLabel);

  const [surveyWidthMm, setSurveyWidthMm] = useState(String(activeModel.plot.width_mm));
  const [surveyDepthMm, setSurveyDepthMm] = useState(String(activeModel.plot.depth_mm));
  const [northDeg, setNorthDeg] = useState(String(activeModel.plot.north_direction_deg));
  const [editingSurvey, setEditingSurvey] = useState(false);

  const [photos, setPhotos] = useState<UploadedPhoto[]>([]);
  const [legalNotice, setLegalNotice] = useState(
    "Confirm dimensions with a survey. Map outlines are not legal boundaries.",
  );
  const fileRef = useRef<HTMLInputElement | null>(null);

  const [showSunModal, setShowSunModal] = useState(false);
  const [targetDate, setTargetDate] = useState("2026-06-21");
  const [report, setReport] = useState<SunReport | null>(null);
  const [busy, setBusy] = useState(false);
  const [photoBusy, setPhotoBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setSurveyWidthMm(String(activeModel.plot.width_mm));
    setSurveyDepthMm(String(activeModel.plot.depth_mm));
    setNorthDeg(String(activeModel.plot.north_direction_deg));
  }, [activeModel.plot.width_mm, activeModel.plot.depth_mm, activeModel.plot.north_direction_deg]);

  // Load persisted site photos & legal notice from FastAPI on mount.
  useEffect(() => {
    fetch(`${API_BASE}/api/site/photos`)
      .then((res) => (res.ok ? res.json() : []))
      .then((rows: Array<{ id: string; filename: string }>) => {
        if (!Array.isArray(rows)) return;
        setPhotos(
          rows.map((r) => ({
            id: r.id,
            filename: r.filename,
            url: `${API_BASE}/api/site/photos/${encodeURIComponent(r.id)}`,
          })),
        );
      })
      .catch(() => {
        /* backend offline */
      });

    fetch(`${API_BASE}/api/site/notice`)
      .then((res) => (res.ok ? res.json() : null))
      .then((data: { notice?: string } | null) => {
        if (data?.notice) setLegalNotice(data.notice);
      })
      .catch(() => {});
  }, []);

  const roadSide = activeModel.plot.road_side;
  const widthMmNum = Math.max(1000, Number.parseInt(surveyWidthMm, 10) || activeModel.plot.width_mm);
  const depthMmNum = Math.max(1000, Number.parseInt(surveyDepthMm, 10) || activeModel.plot.depth_mm);
  const areaSqFt = Math.round(mm2ToSqFt(widthMmNum * depthMmNum));

  const latNum = Number.parseFloat(state.lat) || 30.901;
  const lonNum = Number.parseFloat(state.lon) || 75.8573;
  const bbox = `${(lonNum - zoomSpan * 1.3).toFixed(5)},${(latNum - zoomSpan).toFixed(5)},${(lonNum + zoomSpan * 1.3).toFixed(5)},${(latNum + zoomSpan).toFixed(5)}`;
  const osmUrl = `https://www.openstreetmap.org/export/embed.html?bbox=${encodeURIComponent(bbox)}&layer=mapnik&marker=${latNum.toFixed(5)},${lonNum.toFixed(5)}`;

  const commitSurveyToModel = (overrides?: Partial<BuildingModel["plot"]>) => {
    const nextW = overrides?.width_mm ?? widthMmNum;
    const nextD = overrides?.depth_mm ?? depthMmNum;
    const nextNorth = overrides?.north_direction_deg ?? (Number.parseFloat(northDeg) || 0);
    const nextRoad = overrides?.road_side ?? roadSide;
    updateActiveModel(
      {
        ...activeModel,
        plot: {
          ...activeModel.plot,
          width_mm: nextW,
          depth_mm: nextD,
          north_direction_deg: nextNorth,
          road_side: nextRoad,
        },
      },
      "Survey updated",
    );
  };

  const computeSunPath = async (dateOverride?: string) => {
    const useDate = dateOverride ?? targetDate;
    setError(null);
    setBusy(true);
    try {
      const overriddenModel: BuildingModel = {
        ...activeModel,
        plot: {
          ...activeModel.plot,
          width_mm: widthMmNum,
          depth_mm: depthMmNum,
          road_side: roadSide,
          north_direction_deg: Number.parseFloat(northDeg) || 0,
        },
      };
      const res = await fetch(`${API_BASE}/api/site/sun-path`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          model: overriddenModel,
          latitude_deg: latNum,
          longitude_deg: lonNum,
          timezone_offset_hours: Number.parseFloat(state.tzOffset) || 5.5,
          target_date: useDate,
        }),
      });
      if (!res.ok) throw new Error(`Sun path failed (${res.status})`);
      setReport((await res.json()) as SunReport);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not reach sun-path API.");
    } finally {
      setBusy(false);
    }
  };

  const handlePhotoUpload = async (file: File | undefined) => {
    if (!file) return;
    setError(null);
    setPhotoBusy(true);
    const form = new FormData();
    form.append("file", file);
    form.append("caption", `${state.locationLabel} frontage`);
    try {
      const res = await fetch(`${API_BASE}/api/site/photos`, { method: "POST", body: form });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error((body as { detail?: string }).detail ?? `Upload failed (${res.status})`);
      }
      const uploaded = (await res.json()) as { id: string; filename: string };
      setPhotos((prev) => [
        {
          id: uploaded.id,
          filename: uploaded.filename,
          url: `${API_BASE}/api/site/photos/${encodeURIComponent(uploaded.id)}`,
        },
        ...prev,
      ]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Photo upload failed.");
    } finally {
      setPhotoBusy(false);
    }
  };

  const cycleFacing = () => {
    const idx = ROAD_ORDER.indexOf(roadSide);
    const next = ROAD_ORDER[(idx + 1) % ROAD_ORDER.length];
    commitSurveyToModel({ road_side: next });
  };

  const aspect = Math.max(0.55, Math.min(1.6, widthMmNum / depthMmNum));
  const overlayH = 220;
  const overlayW = Math.round(overlayH * aspect);
  const roadLabel = roadSide.charAt(0).toUpperCase() + roadSide.slice(1);

  const above = (report?.samples ?? []).filter((s) => s.is_above_horizon);
  const pathPoints = above
    .map((s) => polarToXY(s.azimuth_deg, s.altitude_deg, 100))
    .map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`)
    .join(" ");

  const inspector = (
    <>
      <div className="inspector-top">
        <span className="eyebrow">Site</span>
        <h2 className="serif-title">Project location</h2>
        <span className="inspector-subtitle">
          <SiteIcon size={15} />
          <span>{state.locationLabel}</span>
        </span>
      </div>

      {error && <div className="error-banner" role="alert">{error}</div>}

      <div className="inspector-section">
        <div className="card-head">
          <h3 className="inspector-section-title">Plot details</h3>
          <button
            type="button"
            className="btn btn-sm btn-ghost"
            style={{ color: "var(--accent)" }}
            onClick={() => {
              if (editingSurvey) {
                commitSurveyToModel();
                setEditingSurvey(false);
              } else {
                setEditingSurvey(true);
              }
            }}
          >
            {editingSurvey ? "Save mm" : "Edit mm"}
          </button>
        </div>

        {editingSurvey ? (
          <div className="field-grid">
            <label className="field-label">
              Width (mm)
              <input
                type="number"
                min={1000}
                value={surveyWidthMm}
                onChange={(e) => setSurveyWidthMm(e.target.value)}
              />
            </label>
            <label className="field-label">
              Depth (mm)
              <input
                type="number"
                min={1000}
                value={surveyDepthMm}
                onChange={(e) => setSurveyDepthMm(e.target.value)}
              />
            </label>
            <label className="field-label">
              Latitude (°)
              <input
                type="number"
                step="0.0001"
                value={state.lat}
                onChange={(e) => updateState({ lat: e.target.value })}
              />
            </label>
            <label className="field-label">
              Longitude (°)
              <input
                type="number"
                step="0.0001"
                value={state.lon}
                onChange={(e) => updateState({ lon: e.target.value })}
              />
            </label>
            <label className="field-label">
              True North (°)
              <input
                type="number"
                min={0}
                max={359}
                value={northDeg}
                onChange={(e) => setNorthDeg(e.target.value)}
              />
            </label>
            <label className="field-label">
              UTC Offset (h)
              <input
                type="number"
                step="0.5"
                value={state.tzOffset}
                onChange={(e) => updateState({ tzOffset: e.target.value })}
              />
            </label>
          </div>
        ) : (
          <div className="kv-list">
            <div className="kv-row">
              <span className="kv-key">Frontage</span>
              <span className="kv-val" title={`${widthMmNum} mm`}>
                {Math.round(Number(mmToFt(widthMmNum)))} ft · {mmToM(widthMmNum)} m
              </span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Depth</span>
              <span className="kv-val" title={`${depthMmNum} mm`}>
                {Math.round(Number(mmToFt(depthMmNum)))} ft · {mmToM(depthMmNum)} m
              </span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Plot area</span>
              <span className="kv-val">{areaSqFt.toLocaleString("en-IN")} sq ft</span>
            </div>
          </div>
        )}
      </div>

      <div className="inspector-section">
        <h3 className="inspector-section-title">Front direction</h3>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <button
            type="button"
            title="Rotate front direction"
            onClick={cycleFacing}
            style={{
              width: 38,
              height: 38,
              borderRadius: 999,
              border: "1.5px solid var(--line-strong)",
              background: "var(--surface)",
              display: "inline-flex",
              alignItems: "center",
              justifyContent: "center",
              color: "var(--terracotta)",
              flexShrink: 0,
              cursor: "pointer",
            }}
          >
            <FacingIcon size={17} />
          </button>
          <select
            className="studio-select"
            aria-label="Front road direction"
            value={roadSide}
            onChange={(e) => commitSurveyToModel({ road_side: e.target.value as PlotSide })}
          >
            <option value="south">South</option>
            <option value="north">North</option>
            <option value="east">East</option>
            <option value="west">West</option>
          </select>
        </div>
      </div>

      <div className="inspector-section">
        <div className="card-head">
          <h3 className="inspector-section-title">Site photos ({photos.length})</h3>
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => {
              setShowSunModal(true);
              if (!report) void computeSunPath("2026-06-21");
            }}
          >
            <SunIcon size={14} />
            <span>Sun &amp; wind</span>
          </button>
        </div>
        <div className="inspo-strip">
          {photos.slice(0, 2).map((p) => (
            <div key={p.id} className="inspo-tile" title={p.filename}>
              <img src={p.url} alt={p.filename} />
            </div>
          ))}
          {photos.length === 0 && (
            <>
              <div className="inspo-tile">
                <img src="/images/inspo-courtyard.jpg" alt="Illustrative site preview" style={{ opacity: 0.65 }} />
              </div>
              <div className="inspo-tile">
                <img src="/images/style-warm-modern.jpg" alt="Illustrative frontage preview" style={{ opacity: 0.65 }} />
              </div>
            </>
          )}
          <button
            type="button"
            className="inspo-add"
            disabled={photoBusy}
            aria-label="Upload site photo"
            onClick={() => fileRef.current?.click()}
          >
            {photoBusy ? "…" : <PlusIcon size={22} />}
          </button>
          <input
            ref={fileRef}
            type="file"
            accept="image/jpeg,image/png,image/webp"
            hidden
            onChange={(e) => void handlePhotoUpload(e.target.files?.[0])}
          />
        </div>
        <span className="helper" style={{ fontStyle: "italic" }}>
          {legalNotice}
        </span>
      </div>

      <div className="inspector-spacer" />

      <Link href="/plan" className="btn btn-primary btn-block">
        Continue to plan →
      </Link>
    </>
  );

  return (
    <StudioShell activeTab="site" stageMode="bleed" inspector={inspector}>
      <div className="site-stage-wrap">
        <iframe
          title="OpenStreetMap reference map (not a legal boundary)"
          src={osmUrl}
          className={`site-map-frame ${mapStyle === "satellite" ? "sat-mode" : ""}`}
        />

        {mapTool !== "pin" && (
          <div className="site-plot-overlay" style={{ width: overlayW, height: overlayH }}>
            <span className="plot-corner" style={{ top: -6, left: -6 }} />
            <span className="plot-corner" style={{ top: -6, right: -6 }} />
            <span className="plot-corner" style={{ bottom: -6, left: -6 }} />
            <span className="plot-corner" style={{ bottom: -6, right: -6 }} />
            <span style={{ color: "var(--terracotta)" }}>
              <SiteIcon size={32} />
            </span>
            <span className="plot-pin-label">
              {mapTool === "facing" ? `Facing ${roadLabel}` : "Selected plot"}
            </span>
            <span className="helper" style={{ background: "rgba(255,255,255,0.88)", padding: "2px 8px", borderRadius: 999, fontSize: "0.7rem" }}>
              {widthMmNum} × {depthMmNum} mm (survey)
            </span>
          </div>
        )}

        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (searchInput.trim()) updateState({ locationLabel: searchInput.trim() });
          }}
          style={{
            position: "absolute",
            top: 18,
            left: 18,
            display: "inline-flex",
            alignItems: "center",
            gap: 8,
            background: "rgba(255,255,255,0.95)",
            padding: "8px 12px 8px 14px",
            borderRadius: 999,
            border: "1px solid var(--line)",
            boxShadow: "var(--shadow-float)",
            minWidth: 260,
            maxWidth: "calc(100% - 210px)",
          }}
        >
          <SearchIcon size={16} />
          <input
            aria-label="Location label"
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            style={{
              border: "none",
              background: "transparent",
              outline: "none",
              fontSize: "0.9rem",
              fontWeight: 500,
              flex: 1,
              minWidth: 0,
            }}
          />
          <button
            type="button"
            aria-label="Edit coordinates"
            className="icon-btn"
            style={{ width: 26, height: 26 }}
            onClick={() => setEditingSurvey(true)}
          >
            <CrosshairIcon size={16} />
          </button>
        </form>

        <div style={{ position: "absolute", top: 18, right: 18, display: "flex", flexDirection: "column", alignItems: "flex-end", gap: 10 }}>
          <div className="float-pills">
            <button
              type="button"
              className={mapStyle === "map" ? "active" : ""}
              onClick={() => setMapStyle("map")}
            >
              Map
            </button>
            <button
              type="button"
              className={mapStyle === "satellite" ? "active" : ""}
              onClick={() => setMapStyle("satellite")}
            >
              Satellite
            </button>
          </div>

          <button
            type="button"
            className="float-circle-btn"
            title={`True North bearing: ${northDeg}°`}
            onClick={() => setEditingSurvey(true)}
            style={{ fontSize: "0.72rem", fontWeight: 700, flexDirection: "column", gap: 0, lineHeight: 1 }}
          >
            <span>N</span>
            <span>▲</span>
          </button>

          <div
            style={{
              display: "flex",
              flexDirection: "column",
              background: "rgba(255,255,255,0.94)",
              border: "1px solid var(--line)",
              borderRadius: 999,
              boxShadow: "var(--shadow-float)",
              overflow: "hidden",
            }}
          >
            <button
              type="button"
              className="icon-btn"
              aria-label="Zoom in"
              onClick={() => setZoomSpan((z) => Math.max(0.0008, z * 0.72))}
            >
              <PlusIcon size={16} />
            </button>
            <button
              type="button"
              className="icon-btn"
              aria-label="Zoom out"
              onClick={() => setZoomSpan((z) => Math.min(0.02, z * 1.4))}
            >
              <MinusIcon size={16} />
            </button>
          </div>
        </div>

        <div style={{ position: "absolute", bottom: 20, left: "50%", transform: "translateX(-50%)" }}>
          <div className="float-pills">
            <button
              type="button"
              className={mapTool === "pin" ? "active" : ""}
              onClick={() => setMapTool("pin")}
            >
              <SiteIcon size={15} />
              <span>Drop pin</span>
            </button>
            <button
              type="button"
              className={mapTool === "plot" ? "active" : ""}
              onClick={() => setMapTool("plot")}
            >
              <PolygonIcon size={15} />
              <span>Draw plot</span>
            </button>
            <button
              type="button"
              className={mapTool === "facing" ? "active" : ""}
              onClick={() => {
                setMapTool("facing");
                cycleFacing();
              }}
            >
              <FacingIcon size={15} />
              <span>Facing</span>
            </button>
          </div>
        </div>
      </div>

      {showSunModal && (
        <div className="modal-backdrop" onClick={() => setShowSunModal(false)}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <div className="card-head">
              <div>
                <span className="eyebrow">Site Analysis</span>
                <h2 className="serif-title" style={{ fontSize: "1.6rem" }}>
                  Sun path &amp; prevailing wind
                </h2>
              </div>
              <button type="button" className="btn btn-sm" onClick={() => setShowSunModal(false)}>
                Close
              </button>
            </div>

            {error && <div className="error-banner">{error}</div>}

            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => {
                  setTargetDate("2026-06-21");
                  void computeSunPath("2026-06-21");
                }}
              >
                Summer (Jun 21)
              </button>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => {
                  setTargetDate("2026-12-21");
                  void computeSunPath("2026-12-21");
                }}
              >
                Winter (Dec 21)
              </button>
              <input
                type="date"
                className="studio-input"
                style={{ width: 160, padding: "4px 8px" }}
                value={targetDate}
                onChange={(e) => setTargetDate(e.target.value)}
              />
              <button
                type="button"
                className="btn btn-sm btn-primary"
                disabled={busy}
                onClick={() => void computeSunPath()}
              >
                {busy ? "Computing…" : "Compute"}
              </button>
            </div>

            <svg viewBox="-130 -130 260 260" style={{ width: "100%", maxWidth: 260, margin: "0 auto", display: "block" }}>
              <circle cx="0" cy="0" r="100" fill="#faf8f4" stroke="#1a221e" strokeWidth="1.2" />
              <circle cx="0" cy="0" r="66.7" fill="none" stroke="#d4cdc0" strokeDasharray="3,3" />
              <circle cx="0" cy="0" r="33.3" fill="none" stroke="#d4cdc0" strokeDasharray="3,3" />
              <line x1="-100" y1="0" x2="100" y2="0" stroke="#e4dfd5" />
              <line x1="0" y1="-100" x2="0" y2="100" stroke="#e4dfd5" />
              <text x="0" y="-108" textAnchor="middle" fontSize="11" fontWeight="700" fill="#1a221e">N</text>
              <text x="110" y="4" textAnchor="middle" fontSize="10" fill="#68726c">E</text>
              <text x="0" y="116" textAnchor="middle" fontSize="10" fill="#68726c">S</text>
              <text x="-110" y="4" textAnchor="middle" fontSize="10" fill="#68726c">W</text>
              {pathPoints && <polyline fill="none" stroke="#b45f2d" strokeWidth="3" points={pathPoints} />}
            </svg>

            {report ? (
              <>
                <div className={`summary-card ${report.wind.status === "VERIFIED" ? "status-confirmed" : "status-ambiguous"}`}>
                  <div className="card-head">
                    <span className="card-title">Prevailing Wind</span>
                    <span className={`pill ${report.wind.status === "VERIFIED" ? "pill-ok" : "pill-warn"}`}>
                      {report.wind.status}
                    </span>
                  </div>
                  <span className="helper">
                    {report.wind.prevailing_sector
                      ? `From ${report.wind.prevailing_sector} (${report.wind.prevailing_from_deg}°)`
                      : "No licensed weather wind record loaded yet."}
                    {" · "}Source: {report.wind.source} ({report.wind.license})
                  </span>
                </div>

                <div style={{ display: "flex", flexDirection: "column", gap: 6, maxHeight: 200, overflowY: "auto" }}>
                  {report.rooms.map((r) => (
                    <div key={r.room_id} className="summary-card" style={{ padding: "8px 10px" }}>
                      <div className="card-head">
                        <strong style={{ fontSize: "0.84rem" }}>
                          F{r.floor_index} · {r.room_name}
                        </strong>
                        <span className="pill">{Math.round(r.sunlit_fraction * 100)}% sunlit</span>
                      </div>
                      <span className="helper">{r.summary}</span>
                    </div>
                  ))}
                </div>
              </>
            ) : (
              <span className="helper" style={{ textAlign: "center" }}>
                Click Compute to calculate solar geometry from the canonical BuildingModel.
              </span>
            )}
          </div>
        </div>
      )}
    </StudioShell>
  );
}
