"use client";

import dynamic from "next/dynamic";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  API_BASE,
  type GeocodeCandidateDto,
  type GeocodeResultDto,
  type LiveWeatherDto,
  type SiteContextDto,
} from "../lib/studioApi";
import {
  areaSummary,
  formatLength,
  measurePolygonMm,
  mmToUnit,
  UNIT_LABEL,
  unitToMm,
  type PlotLengthUnit,
} from "../lib/plotUnits";
import { countBedrooms } from "../lib/studioModels";
import type { BuildingModel, PlotSide } from "../types/building";
import type { MapLayerKind, MapToolKind } from "./LeafletSiteMap";
import {
  CrosshairIcon,
  FacingIcon,
  MinusIcon,
  PlusIcon,
  PolygonIcon,
  SearchIcon,
  SiteIcon,
  SparkleIcon,
  SunIcon,
} from "./StudioIcons";
import { useStudio } from "./StudioProvider";
import { StudioShell } from "./StudioShell";

const LeafletSiteMap = dynamic(
  () => import("./LeafletSiteMap").then((m) => m.LeafletSiteMap),
  {
    ssr: false,
    loading: () => (
      <div style={{ position: "absolute", inset: 0, display: "flex", alignItems: "center", justifyContent: "center", background: "#ebe5da" }}>
        Loading interactive map…
      </div>
    ),
  },
);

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

interface SunReport {
  date_iso: string;
  samples: SunSample[];
  rooms: RoomSun[];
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
  const router = useRouter();
  const {
    state,
    activeModel,
    userEmail,
    updateState,
    updateActiveModel,
    runLayoutSolver,
  } = useStudio();

  const [mapLayer, setMapLayer] = useState<MapLayerKind>("satellite");
  const [mapTool, setMapTool] = useState<MapToolKind>("pin");
  const [plotUnit, setPlotUnit] = useState<PlotLengthUnit>("ft");
  const [searchInput, setSearchInput] = useState(state.locationLabel);
  const [candidates, setCandidates] = useState<GeocodeCandidateDto[]>([]);
  const [geocoding, setGeocoding] = useState(false);

  const [drawnPoints, setDrawnPoints] = useState<Array<[number, number]>>([]);
  const [siteContext, setSiteContext] = useState<SiteContextDto | null>(null);
  const [contextBusy, setContextBusy] = useState(false);
  const [liveWeather, setLiveWeather] = useState<LiveWeatherDto | null>(null);
  const [weatherBusy, setWeatherBusy] = useState(false);

  const [surveyWidthMm, setSurveyWidthMm] = useState(String(activeModel.plot.width_mm));
  const [surveyDepthMm, setSurveyDepthMm] = useState(String(activeModel.plot.depth_mm));
  const [northDeg, setNorthDeg] = useState(String(activeModel.plot.north_direction_deg));
  const [surveyRef, setSurveyRef] = useState("");
  const [surveyDate, setSurveyDate] = useState("");
  const [editingSurvey, setEditingSurvey] = useState(false);
  const [generating, setGenerating] = useState(false);

  const [photos, setPhotos] = useState<UploadedPhoto[]>([]);
  const [photoAuthMsg, setPhotoAuthMsg] = useState<string | null>(null);
  const [legalNotice, setLegalNotice] = useState(
    "Confirm dimensions with a survey. Map outlines are not legal boundaries.",
  );
  const fileRef = useRef<HTMLInputElement | null>(null);
  const zoomFnsRef = useRef<{ in: () => void; out: () => void } | null>(null);

  const [showSunModal, setShowSunModal] = useState(false);
  const [targetDate, setTargetDate] = useState("2026-06-21");
  const [report, setReport] = useState<SunReport | null>(null);
  const [sunBusy, setSunBusy] = useState(false);
  const [photoBusy, setPhotoBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);

  useEffect(() => {
    setSurveyWidthMm(String(activeModel.plot.width_mm));
    setSurveyDepthMm(String(activeModel.plot.depth_mm));
    setNorthDeg(String(activeModel.plot.north_direction_deg));
  }, [activeModel.plot.width_mm, activeModel.plot.depth_mm, activeModel.plot.north_direction_deg]);

  useEffect(() => {
    setSearchInput(state.locationLabel);
  }, [state.locationLabel]);

  const loadPhotos = useCallback(async () => {
    setPhotoAuthMsg(null);
    const url =
      state.activeProjectId && userEmail
        ? `${API_BASE}/api/projects/${encodeURIComponent(state.activeProjectId)}/photos`
        : `${API_BASE}/api/site/photos`;
    try {
      const res = await fetch(url, { credentials: "include" });
      if (res.status === 401) {
        setPhotos([]);
        setPhotoAuthMsg("Sign in to upload private site photos.");
        return;
      }
      if (!res.ok) return;
      const payload = await res.json();
      const rows = (Array.isArray(payload) ? payload : payload.photos ?? []) as Array<{
        id: string;
        filename: string;
      }>;
      const prefix =
        state.activeProjectId && userEmail
          ? `${API_BASE}/api/projects/${encodeURIComponent(state.activeProjectId)}/photos`
          : `${API_BASE}/api/site/photos`;
      setPhotos(rows.map((r) => ({ id: r.id, filename: r.filename, url: `${prefix}/${encodeURIComponent(r.id)}` })));
    } catch {
      /* backend offline */
    }
  }, [state.activeProjectId, userEmail]);

  useEffect(() => {
    void loadPhotos();
    fetch(`${API_BASE}/api/site/notice`)
      .then((res) => (res.ok ? res.json() : null))
      .then((d: { notice?: string } | null) => {
        if (d?.notice) setLegalNotice(d.notice);
      })
      .catch(() => {});
  }, [loadPhotos]);

  const roadSide = activeModel.plot.road_side;
  const widthMmNum = Math.max(3000, Number.parseInt(surveyWidthMm, 10) || activeModel.plot.width_mm);
  const depthMmNum = Math.max(3000, Number.parseInt(surveyDepthMm, 10) || activeModel.plot.depth_mm);
  const areaInfo = useMemo(() => areaSummary(widthMmNum, depthMmNum), [widthMmNum, depthMmNum]);
  const latNum = Number.parseFloat(state.lat) || 30.901;
  const lonNum = Number.parseFloat(state.lon) || 75.8573;

  const drawnMetrics = useMemo(() => measurePolygonMm(drawnPoints), [drawnPoints]);

  // Step 1: Real property geocoding with candidate list (up to 5 results)
  const handleGeocode = async (e: React.FormEvent) => {
    e.preventDefault();
    const q = searchInput.trim();
    if (!q) return;
    setError(null);
    setInfoMsg(null);
    setGeocoding(true);
    try {
      const res = await fetch(`${API_BASE}/api/site/geocode?q=${encodeURIComponent(q)}`);
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error((body as { detail?: string }).detail ?? `Geocode failed (${res.status})`);
      }
      const data = (await res.json()) as GeocodeResultDto;
      const list = data.candidates && data.candidates.length > 0
        ? data.candidates
        : [{ display_name: data.display_name, latitude_deg: data.latitude_deg, longitude_deg: data.longitude_deg, place_type: "place" }];
      setCandidates(list);
      if (list.length === 1) {
        pickCandidate(list[0]);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Geocoding failed.");
    } finally {
      setGeocoding(false);
    }
  };

  const pickCandidate = (c: GeocodeCandidateDto) => {
    setCandidates([]);
    setDrawnPoints([]);
    setSiteContext(null);
    setLiveWeather(null);
    updateState({
      locationLabel: c.display_name.split(",").slice(0, 2).join(",").trim(),
      lat: c.latitude_deg.toFixed(6),
      lon: c.longitude_deg.toFixed(6),
    });
    setInfoMsg(`Moved pin to ${c.latitude_deg.toFixed(4)}, ${c.longitude_deg.toFixed(4)}. Click "Detect roads & buildings" next.`);
  };

  // Step 5: Real OpenStreetMap Overpass surrounding buildings & road detection
  const detectSiteContext = async () => {
    setError(null);
    setInfoMsg(null);
    setContextBusy(true);
    try {
      const res = await fetch(`${API_BASE}/api/site/context?lat=${latNum.toFixed(6)}&lon=${lonNum.toFixed(6)}&radius_m=80`);
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error((body as { detail?: string }).detail ?? `Context lookup failed (${res.status})`);
      }
      const ctx = (await res.json()) as SiteContextDto;
      setSiteContext(ctx);
      setInfoMsg(ctx.summary);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Overpass site context unreachable.");
    } finally {
      setContextBusy(false);
    }
  };

  // Step 6: Real Open-Meteo weather, elevation & prevailing wind + Solar analysis
  const fetchWeather = async () => {
    setWeatherBusy(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/site/weather?lat=${latNum.toFixed(6)}&lon=${lonNum.toFixed(6)}`);
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error((body as { detail?: string }).detail ?? `Weather API failed (${res.status})`);
      }
      setLiveWeather((await res.json()) as LiveWeatherDto);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Weather API unreachable.");
    } finally {
      setWeatherBusy(false);
    }
  };

  const computeSunPath = async (dateOverride?: string) => {
    const useDate = dateOverride ?? targetDate;
    setError(null);
    setSunBusy(true);
    try {
      const res = await fetch(`${API_BASE}/api/site/sun-path`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          model: activeModel,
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
      setSunBusy(false);
    }
  };

  // Step 7: Generate location-aware design via OR-Tools CP-SAT
  const generateLocationAwareDesign = async (roadOverride?: PlotSide) => {
    const targetRoad = roadOverride ?? roadSide;
    setError(null);
    setInfoMsg(null);
    setGenerating(true);
    try {
      const extraRoomTypes: Array<"courtyard" | "puja" | "study" | "balcony" | "utility"> = [];
      for (const item of state.mustHaves) {
        const low = item.toLowerCase();
        if (low.includes("courtyard") && !extraRoomTypes.includes("courtyard")) extraRoomTypes.push("courtyard");
        if ((low.includes("puja") || low.includes("pooja")) && !extraRoomTypes.includes("puja")) extraRoomTypes.push("puja");
        if ((low.includes("study") || low.includes("office")) && !extraRoomTypes.includes("study")) extraRoomTypes.push("study");
        if (low.includes("balcony") && !extraRoomTypes.includes("balcony")) extraRoomTypes.push("balcony");
        if (low.includes("utility") && !extraRoomTypes.includes("utility")) extraRoomTypes.push("utility");
      }
      const normNorth = (((Number.parseFloat(northDeg) || 0) % 360) + 360) % 360;
      const res = await runLayoutSolver({
        project_name: state.projectName,
        plot_width_mm: widthMmNum,
        plot_depth_mm: depthMmNum,
        road_side: targetRoad,
        north_direction_deg: normNorth,
        max_floors: Math.min(2, Math.max(1, activeModel.floors.length)),
        bedrooms: Math.max(1, countBedrooms(activeModel)),
        bathrooms: 2,
        family_size: Math.max(1, state.residents),
        parking_spaces: state.mustHaves.some((f) => f.toLowerCase().includes("parking")) ? 1 : 0,
        accessible_ground_floor: state.mustHaves.some((f) => f.toLowerCase().includes("step-free")),
        vastu_preference: "moderate",
        style: state.styleKey,
        extra_room_types: extraRoomTypes,
        num_layouts: 3,
        max_total_seconds: 25,
        location_label: state.locationLabel,
        latitude_deg: latNum,
        longitude_deg: lonNum,
        elevation_m: liveWeather?.elevation_m ?? null,
        prevailing_wind_sector: liveWeather?.prevailing_sector ?? null,
        neighbor_shadow_sides: siteContext?.neighbor_shadow_sides ?? [],
        survey_reference: surveyRef.trim() || null,
        survey_date: surveyDate || null,
      });
      if (res.layouts.length > 0) {
        setEditingSurvey(false);
        router.push("/plan");
      } else {
        setError(`No valid layout fit ${widthMmNum} × ${depthMmNum} mm: ${res.explanation}`);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to generate location-aware layout.");
    } finally {
      setGenerating(false);
    }
  };

  const applyRoadSide = (nextRoad: PlotSide) => {
    updateActiveModel(
      { ...activeModel, plot: { ...activeModel.plot, road_side: nextRoad } },
      `Road side: ${nextRoad}`,
    );
  };

  const handlePhotoUpload = async (file: File | undefined) => {
    if (!file) return;
    setError(null);
    setPhotoBusy(true);
    const form = new FormData();
    form.append("file", file);
    form.append("caption", `${state.locationLabel} frontage`);
    const url =
      state.activeProjectId && userEmail
        ? `${API_BASE}/api/projects/${encodeURIComponent(state.activeProjectId)}/photos`
        : `${API_BASE}/api/site/photos`;
    try {
      const res = await fetch(url, { method: "POST", credentials: "include", body: form });
      if (res.status === 401) {
        router.push("/login");
        return;
      }
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error((body as { detail?: string }).detail ?? `Upload failed (${res.status})`);
      }
      await loadPhotos();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Photo upload failed.");
    } finally {
      setPhotoBusy(false);
    }
  };

  const above = (report?.samples ?? []).filter((s) => s.is_above_horizon);
  const pathPoints = above
    .map((s) => polarToXY(s.azimuth_deg, s.altitude_deg, 100))
    .map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`)
    .join(" ");

  const inspector = (
    <>
      <div className="inspector-top">
        <span className="eyebrow">Location Intelligence</span>
        <h2 className="serif-title">Project site</h2>
        <span className="inspector-subtitle">
          <SiteIcon size={15} />
          <span>{state.locationLabel}</span>
        </span>
      </div>

      {error && <div className="error-banner" role="alert">{error}</div>}
      {infoMsg && <div className="conflict-banner" style={{ fontSize: "0.78rem" }}>{infoMsg}</div>}

      {/* Step 5: Surrounding buildings & road detector */}
      <div className="inspector-section">
        <div className="card-head">
          <h3 className="inspector-section-title">Surroundings</h3>
          <button type="button" className="btn btn-sm" disabled={contextBusy} onClick={() => void detectSiteContext()}>
            {contextBusy ? "Scanning…" : "Detect roads & buildings"}
          </button>
        </div>
        {siteContext ? (
          <div className="summary-card" style={{ padding: "8px 10px", fontSize: "0.78rem", gap: 4 }}>
            <div>
              <strong>{siteContext.buildings.length}</strong> buildings · <strong>{siteContext.roads.length}</strong> roads (80 m)
            </div>
            {siteContext.detected_road_side && (
              <div className="card-head">
                <span className="helper">
                  Nearest road: <strong>{siteContext.detected_road_side.toUpperCase()}</strong> ({siteContext.nearest_road_distance_m} m)
                </span>
                <button type="button" className="btn btn-sm" onClick={() => applyRoadSide(siteContext.detected_road_side!)}>
                  Apply
                </button>
              </div>
            )}
            {siteContext.neighbor_shadow_sides.length > 0 && (
              <span className="helper">
                Shadowing neighbors: {siteContext.neighbor_shadow_sides.map((s) => s.toUpperCase()).join(", ")}
              </span>
            )}
          </div>
        ) : (
          <span className="helper">Scan OpenStreetMap buildings &amp; nearest abutting road.</span>
        )}
      </div>

      {/* Step 4: Verified survey dimensions (enter in ft, m, yd/gaj, or mm — stored in exact mm) */}
      <div className="inspector-section" style={{ gap: 7 }}>
        <div className="card-head">
          <h3 className="inspector-section-title">Survey dimensions</h3>
          <button type="button" className="btn btn-sm btn-ghost" style={{ color: "var(--accent)" }} onClick={() => setEditingSurvey((v) => !v)}>
            {editingSurvey ? "Done" : `Edit ${UNIT_LABEL[plotUnit]}`}
          </button>
        </div>

        <div className="segmented-abc" role="group" aria-label="Plot measurement unit" style={{ gridTemplateColumns: "repeat(4, 1fr)" }}>
          {(["ft", "m", "yd", "mm"] as PlotLengthUnit[]).map((u) => (
            <button key={u} type="button" className={plotUnit === u ? "active" : ""} style={{ fontSize: "0.72rem", padding: "4px 2px" }} onClick={() => setPlotUnit(u)}>
              {u === "yd" ? "yd/gaj" : u}
            </button>
          ))}
        </div>

        {editingSurvey ? (
          <div className="field-grid">
            <label className="field-label">
              Frontage ({UNIT_LABEL[plotUnit]})
              <input
                type="number"
                step={plotUnit === "mm" ? 100 : plotUnit === "m" ? 0.1 : 0.5}
                min={plotUnit === "mm" ? 3000 : plotUnit === "m" ? 3 : plotUnit === "yd" ? 3.3 : 10}
                value={plotUnit === "mm" ? widthMmNum : Number(mmToUnit(widthMmNum, plotUnit).toFixed(plotUnit === "m" ? 2 : 1))}
                onChange={(e) => {
                  const v = Number.parseFloat(e.target.value);
                  if (Number.isFinite(v) && v > 0) setSurveyWidthMm(String(unitToMm(v, plotUnit)));
                }}
              />
            </label>
            <label className="field-label">
              Depth ({UNIT_LABEL[plotUnit]})
              <input
                type="number"
                step={plotUnit === "mm" ? 100 : plotUnit === "m" ? 0.1 : 0.5}
                min={plotUnit === "mm" ? 3000 : plotUnit === "m" ? 3 : plotUnit === "yd" ? 3.3 : 10}
                value={plotUnit === "mm" ? depthMmNum : Number(mmToUnit(depthMmNum, plotUnit).toFixed(plotUnit === "m" ? 2 : 1))}
                onChange={(e) => {
                  const v = Number.parseFloat(e.target.value);
                  if (Number.isFinite(v) && v > 0) setSurveyDepthMm(String(unitToMm(v, plotUnit)));
                }}
              />
            </label>
            <label className="field-label">
              True North (°)
              <input type="number" min={0} max={359} value={northDeg} onChange={(e) => setNorthDeg(e.target.value)} />
            </label>
            <label className="field-label">
              UTC Offset (h)
              <input type="number" step="0.5" value={state.tzOffset} onChange={(e) => updateState({ tzOffset: e.target.value })} />
            </label>
            <label className="field-label">
              Survey Ref
              <input type="text" placeholder="e.g. SRV-2026-04" value={surveyRef} onChange={(e) => setSurveyRef(e.target.value)} />
            </label>
            <label className="field-label">
              Survey Date
              <input type="date" value={surveyDate} onChange={(e) => setSurveyDate(e.target.value)} />
            </label>
          </div>
        ) : (
          <div className="kv-list">
            <div className="kv-row">
              <span className="kv-key">Frontage</span>
              <span className="kv-val">{formatLength(widthMmNum, plotUnit)} ({formatLength(widthMmNum, plotUnit === "m" ? "ft" : "m")})</span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Depth</span>
              <span className="kv-val">{formatLength(depthMmNum, plotUnit)} ({formatLength(depthMmNum, plotUnit === "m" ? "ft" : "m")})</span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Plot area</span>
              <span className="kv-val">{areaInfo.areaSqFt.toLocaleString("en-IN")} sq ft · {areaInfo.areaSqYd} sq yd</span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Local / metric</span>
              <span className="kv-val">{areaInfo.areaMarla} marla · {areaInfo.areaM2} m²</span>
            </div>
            <div className="kv-row">
              <span className="kv-key">Coordinates</span>
              <span className="kv-val">{latNum.toFixed(4)}, {lonNum.toFixed(4)}</span>
            </div>
          </div>
        )}
      </div>

      {/* Road side & Step 6: Weather & Sun */}
      <div className="inspector-section">
        <div className="card-head">
          <h3 className="inspector-section-title">Orientation &amp; climate</h3>
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => {
              setShowSunModal(true);
              if (!report) void computeSunPath("2026-06-21");
              if (!liveWeather) void fetchWeather();
            }}
          >
            <SunIcon size={14} />
            <span>Sun &amp; weather</span>
          </button>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <span style={{ width: 34, height: 34, borderRadius: 999, border: "1px solid var(--line-strong)", display: "inline-flex", alignItems: "center", justifyContent: "center", color: "var(--terracotta)" }}>
            <FacingIcon size={15} />
          </span>
          <select className="studio-select" aria-label="Front road direction" value={roadSide} onChange={(e) => applyRoadSide(e.target.value as PlotSide)}>
            <option value="south">South road</option>
            <option value="north">North road</option>
            <option value="east">East road</option>
            <option value="west">West road</option>
          </select>
        </div>
        {liveWeather && (
          <span className="helper" style={{ fontSize: "0.75rem" }}>
            Elev: {liveWeather.elevation_m ?? "—"} m · Wind: {liveWeather.prevailing_sector ?? "—"} ({liveWeather.avg_wind_speed_ms ?? "—"} m/s) · {liveWeather.temp_min_c ?? "—"}–{liveWeather.temp_max_c ?? "—"}°C
          </span>
        )}
      </div>

      {/* Private Site Photos */}
      <div className="inspector-section">
        <h3 className="inspector-section-title">Site photos ({photos.length})</h3>
        {photoAuthMsg && <span className="helper">{photoAuthMsg}</span>}
        <div className="inspo-strip">
          {photos.slice(0, 2).map((p) => (
            <div key={p.id} className="inspo-tile" title={p.filename}>
              <img src={p.url} alt={p.filename} />
            </div>
          ))}
          <button type="button" className="inspo-add" disabled={photoBusy} aria-label="Upload site photo" onClick={() => fileRef.current?.click()}>
            {photoBusy ? "…" : <PlusIcon size={20} />}
          </button>
          <input ref={fileRef} type="file" accept="image/jpeg,image/png,image/webp" hidden onChange={(e) => void handlePhotoUpload(e.target.files?.[0])} />
        </div>
        <span className="helper" style={{ fontStyle: "italic", fontSize: "0.72rem" }}>{legalNotice}</span>
      </div>

      <div className="inspector-spacer" />

      {/* Step 7: Generate location-aware design */}
      <button type="button" className="btn btn-primary btn-block" disabled={generating} onClick={() => void generateLocationAwareDesign()}>
        <SparkleIcon size={16} />
        <span>{generating ? "Generating…" : "Generate location-aware design →"}</span>
      </button>
    </>
  );

  return (
    <StudioShell activeTab="site" stageMode="bleed" inspector={inspector}>
      <div className="site-stage-wrap">
        <LeafletSiteMap
          lat={latNum}
          lon={lonNum}
          layer={mapLayer}
          tool={mapTool}
          drawnPoints={drawnPoints}
          siteContext={siteContext}
          plotWidthMm={widthMmNum}
          plotDepthMm={depthMmNum}
          unit={plotUnit}
          onPinMove={(newLat, newLon) => updateState({ lat: String(newLat), lon: String(newLon) })}
          onAddPolygonPoint={(la, lo) => setDrawnPoints((prev) => [...prev, [la, lo]])}
          onMapReady={(zi, zo) => {
            zoomFnsRef.current = { in: zi, out: zo };
          }}
        />

        {/* Step 1: Search bar + candidate dropdown */}
        <div style={{ position: "absolute", top: 18, left: 18, zIndex: 450, minWidth: 270, maxWidth: "calc(100% - 290px)" }}>
          <form
            onSubmit={(e) => void handleGeocode(e)}
            style={{
              display: "flex",
              alignItems: "center",
              gap: 8,
              background: "rgba(255,255,255,0.96)",
              padding: "8px 12px 8px 14px",
              borderRadius: 999,
              border: "1px solid var(--line)",
              boxShadow: "var(--shadow-float)",
            }}
          >
            <SearchIcon size={16} />
            <input
              aria-label="Search property or city"
              placeholder="Search property, street, city…"
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              style={{ border: "none", background: "transparent", outline: "none", fontSize: "0.9rem", fontWeight: 500, flex: 1, minWidth: 0 }}
            />
            <button type="submit" disabled={geocoding} className="icon-btn" style={{ width: 26, height: 26 }} title="Search property">
              {geocoding ? "…" : <CrosshairIcon size={16} />}
            </button>
          </form>

          {candidates.length > 0 && (
            <div className="popover-menu left" style={{ width: "100%", marginTop: 4 }}>
              <div className="popover-label">Select matching property</div>
              {candidates.map((c, idx) => (
                <button key={idx} type="button" className="popover-item" onClick={() => pickCandidate(c)}>
                  <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{c.display_name}</span>
                </button>
              ))}
            </div>
          )}
        </div>

        {/* Layer Switcher: Map / Satellite / Terrain */}
        <div style={{ position: "absolute", top: 18, right: 18, display: "flex", flexDirection: "column", alignItems: "flex-end", gap: 10, zIndex: 450 }}>
          <div className="float-pills">
            <button type="button" className={mapLayer === "map" ? "active" : ""} onClick={() => setMapLayer("map")}>Map</button>
            <button type="button" className={mapLayer === "satellite" ? "active" : ""} onClick={() => setMapLayer("satellite")}>Satellite</button>
            <button type="button" className={mapLayer === "terrain" ? "active" : ""} onClick={() => setMapLayer("terrain")}>Terrain</button>
          </div>

          <button type="button" className="float-circle-btn" title={`True North: ${northDeg}°`} onClick={() => setEditingSurvey(true)} style={{ fontSize: "0.72rem", fontWeight: 700, flexDirection: "column", gap: 0, lineHeight: 1 }}>
            <span>N</span><span>▲</span>
          </button>

          <div style={{ display: "flex", flexDirection: "column", background: "rgba(255,255,255,0.95)", border: "1px solid var(--line)", borderRadius: 999, boxShadow: "var(--shadow-float)", overflow: "hidden" }}>
            <button type="button" className="icon-btn" aria-label="Zoom in" onClick={() => zoomFnsRef.current?.in()}><PlusIcon size={16} /></button>
            <button type="button" className="icon-btn" aria-label="Zoom out" onClick={() => zoomFnsRef.current?.out()}><MinusIcon size={16} /></button>
          </div>
        </div>

        {/* Polygon drawing helper pill */}
        {mapTool === "plot" && (
          <div style={{ position: "absolute", bottom: 72, left: "50%", transform: "translateX(-50%)", zIndex: 450, display: "flex", alignItems: "center", gap: 8, background: "rgba(255,255,255,0.95)", border: "1px solid var(--line)", borderRadius: 999, padding: "5px 12px", boxShadow: "var(--shadow-soft)", fontSize: "0.78rem" }}>
            <span>
              {drawnPoints.length === 0
                ? `Click map corners to measure plot in ${UNIT_LABEL[plotUnit]} (reference only)`
                : drawnPoints.length >= 3 && drawnMetrics
                  ? `~${formatLength(drawnMetrics.widthMm, plotUnit)} × ${formatLength(drawnMetrics.depthMm, plotUnit)} · ${drawnMetrics.areaSqFt.toLocaleString("en-IN")} sq ft · ${drawnMetrics.areaSqYd} sq yd · ${drawnMetrics.areaMarla} marla`
                  : `${drawnPoints.length} pt(s)` + (drawnMetrics ? ` · edge ${formatLength(drawnMetrics.widthMm, plotUnit)}` : "")}
            </span>
            {drawnPoints.length > 0 && (
              <>
                <button type="button" className="btn btn-sm" onClick={() => setDrawnPoints((p) => p.slice(0, -1))}>Undo</button>
                <button type="button" className="btn btn-sm" onClick={() => setDrawnPoints([])}>Clear</button>
              </>
            )}
            {drawnPoints.length >= 3 && drawnMetrics && (
              <button
                type="button"
                className="btn btn-sm btn-primary"
                onClick={() => {
                  setSurveyWidthMm(String(drawnMetrics.widthMm));
                  setSurveyDepthMm(String(drawnMetrics.depthMm));
                  setEditingSurvey(true);
                  setInfoMsg(`Copied ~${formatLength(drawnMetrics.widthMm, plotUnit)} × ${formatLength(drawnMetrics.depthMm, plotUnit)} (${drawnMetrics.areaSqYd} sq yd / ${drawnMetrics.areaMarla} marla) — confirm with licensed surveyor!`);
                }}
              >
                Use map measurements
              </button>
            )}
          </div>
        )}

        {/* Mode Toolbar */}
        <div style={{ position: "absolute", bottom: 22, left: "50%", transform: "translateX(-50%)", zIndex: 450 }}>
          <div className="float-pills">
            <button type="button" className={mapTool === "pin" ? "active" : ""} onClick={() => setMapTool("pin")}>
              <SiteIcon size={15} /><span>Drag pin</span>
            </button>
            <button type="button" className={mapTool === "plot" ? "active" : ""} onClick={() => setMapTool("plot")}>
              <PolygonIcon size={15} /><span>Draw plot</span>
            </button>
            <button
              type="button"
              className={mapTool === "facing" ? "active" : ""}
              onClick={() => {
                setMapTool("facing");
                const next = ROAD_ORDER[(ROAD_ORDER.indexOf(roadSide) + 1) % ROAD_ORDER.length];
                applyRoadSide(next);
              }}
            >
              <FacingIcon size={15} /><span>Facing</span>
            </button>
          </div>
        </div>
      </div>

      {/* Weather, Elevation, Wind & Solar Analysis Modal */}
      {showSunModal && (
        <div className="modal-backdrop" onClick={() => setShowSunModal(false)}>
          <div className="modal-card" style={{ maxWidth: 680 }} onClick={(e) => e.stopPropagation()}>
            <div className="card-head">
              <div>
                <span className="eyebrow">Sunlight, Weather &amp; Orientation</span>
                <h2 className="serif-title" style={{ fontSize: "1.6rem" }}>{state.locationLabel}</h2>
              </div>
              <button type="button" className="btn btn-sm" onClick={() => setShowSunModal(false)}>Close</button>
            </div>

            {error && <div className="error-banner">{error}</div>}

            <div className="summary-card">
              <div className="card-head">
                <strong style={{ fontSize: "0.86rem" }}>Live Weather &amp; Terrain Elevation</strong>
                <button type="button" className="btn btn-sm" disabled={weatherBusy} onClick={() => void fetchWeather()}>
                  {weatherBusy ? "Loading…" : "Refresh Open-Meteo"}
                </button>
              </div>
              {liveWeather ? (
                <div className="kv-list">
                  <div className="kv-row"><span className="kv-key">Elevation</span><span className="kv-val">{liveWeather.elevation_m ?? "—"} m</span></div>
                  <div className="kv-row"><span className="kv-key">Prevailing wind (7-day vector mean)</span><span className="kv-val">{liveWeather.prevailing_sector ?? "—"} ({liveWeather.prevailing_from_deg ?? "—"}°, {liveWeather.avg_wind_speed_ms ?? "—"} m/s)</span></div>
                  <div className="kv-row"><span className="kv-key">Temp range</span><span className="kv-val">{liveWeather.temp_min_c ?? "—"}°C – {liveWeather.temp_max_c ?? "—"}°C</span></div>
                  <span className="helper" style={{ fontSize: "0.71rem" }}>Source: {liveWeather.source} · {liveWeather.license}</span>
                </div>
              ) : (
                <span className="helper">Click Refresh Open-Meteo to load real site elevation, wind direction, and temperature.</span>
              )}
            </div>

            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <button type="button" className="btn btn-sm" onClick={() => { setTargetDate("2026-06-21"); void computeSunPath("2026-06-21"); }}>Summer (Jun 21)</button>
              <button type="button" className="btn btn-sm" onClick={() => { setTargetDate("2026-12-21"); void computeSunPath("2026-12-21"); }}>Winter (Dec 21)</button>
              <input type="date" className="studio-input" style={{ width: 160, padding: "4px 8px" }} value={targetDate} onChange={(e) => setTargetDate(e.target.value)} />
              <button type="button" className="btn btn-sm btn-primary" disabled={sunBusy} onClick={() => void computeSunPath()}>
                {sunBusy ? "Computing…" : "Compute"}
              </button>
            </div>

            <svg viewBox="-130 -130 260 260" style={{ width: "100%", maxWidth: 240, margin: "0 auto", display: "block" }}>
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
              {liveWeather?.prevailing_from_deg !== null && liveWeather?.prevailing_from_deg !== undefined && (() => {
                const rad = (liveWeather.prevailing_from_deg * Math.PI) / 180;
                return <line x1={92 * Math.sin(rad)} y1={-92 * Math.cos(rad)} x2="0" y2="0" stroke="#123c2d" strokeWidth="2.5" strokeDasharray="5,3" />;
              })()}
            </svg>

            {report && (
              <div style={{ display: "flex", flexDirection: "column", gap: 6, maxHeight: 180, overflowY: "auto" }}>
                {report.rooms.map((r) => (
                  <div key={r.room_id} className="summary-card" style={{ padding: "8px 10px" }}>
                    <div className="card-head">
                      <strong style={{ fontSize: "0.84rem" }}>F{r.floor_index} · {r.room_name}</strong>
                      <span className="pill">{Math.round(r.sunlit_fraction * 100)}% sunlit</span>
                    </div>
                    <span className="helper">{r.summary}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </StudioShell>
  );
}
