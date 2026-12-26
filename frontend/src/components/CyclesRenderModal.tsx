"use client";

import { useEffect, useState } from "react";
import {
  cancelCyclesJob,
  cyclesArtifactUrl,
  downloadCyclesBundleZip,
  fetchCyclesStatus,
  planCyclesScene,
  pollCyclesJob,
  startCyclesJob,
  type CyclesDeviceDto,
  type CyclesJobRecordDto,
  type CyclesQualityPresetDto,
  type CyclesRenderModeDto,
  type CyclesRenderRequestDto,
  type CyclesResolutionPresetDto,
  type CyclesStatusDto,
  type CyclesWalkthroughPlanDto,
  type CyclesWalkthroughPresetDto,
  type ExteriorDesignPlanDto,
} from "../lib/studioApi";
import type { BuildingModel } from "../types/building";

interface CyclesRenderModalProps {
  open: boolean;
  model: BuildingModel;
  materialKey: string;
  facadeStyle: string;
  lightingMode: "day" | "golden" | "night";
  exteriorPlan: ExteriorDesignPlanDto | null;
  exportGlbBlob: () => Promise<Blob | null>;
  onPreviewWalkthrough: (plan: CyclesWalkthroughPlanDto) => void;
  onClose: () => void;
}

const CAMERA_OPTIONS = [
  { id: "front_hero", label: "Street Hero (1.65 m)" },
  { id: "three_quarter_hero", label: "3/4 Architectural Hero" },
  { id: "dusk_facade", label: "Golden / Dusk Facade" },
  { id: "rear_garden", label: "Rear / Courtyard View" },
  { id: "aerial_overview", label: "Aerial Drone Overview" },
  { id: "interior_living", label: "Interior Living View" },
];

const QUALITY_BOUNCES: Record<
  Exclude<CyclesQualityPresetDto, "custom">,
  { samples: number; max: number; diff: number; gloss: number; trans: number; threshold: number }
> = {
  draft: { samples: 64, max: 8, diff: 4, gloss: 4, trans: 6, threshold: 0.03 },
  studio: { samples: 256, max: 12, diff: 6, gloss: 6, trans: 8, threshold: 0.015 },
  print: { samples: 512, max: 16, diff: 8, gloss: 8, trans: 12, threshold: 0.008 },
};

const RES_MAP: Record<Exclude<CyclesResolutionPresetDto, "custom">, [number, number]> = {
  "1080p": [1920, 1080],
  "4k": [3840, 2160],
  "5k": [5120, 2880],
};

export function CyclesRenderModal({
  open,
  model,
  materialKey,
  facadeStyle,
  lightingMode,
  exteriorPlan,
  exportGlbBlob,
  onPreviewWalkthrough,
  onClose,
}: CyclesRenderModalProps) {
  const [status, setStatus] = useState<CyclesStatusDto | null>(null);
  const [mode, setMode] = useState<CyclesRenderModeDto>("still");
  const [cameraId, setCameraId] = useState("front_hero");
  const [resolution, setResolution] = useState<CyclesResolutionPresetDto>("4k");
  const [quality, setQuality] = useState<CyclesQualityPresetDto>("studio");
  const [samples, setSamples] = useState(256);
  const [maxBounces, setMaxBounces] = useState(12);
  const [diffuseBounces, setDiffuseBounces] = useState(6);
  const [glossyBounces, setGlossyBounces] = useState(6);
  const [transmissionBounces, setTransmissionBounces] = useState(8);
  const [glassIor, setGlassIor] = useState(1.52);
  const [glassRoughness, setGlassRoughness] = useState(0.03);
  const [useDenoising, setUseDenoising] = useState(true);
  const [viewTransform, setViewTransform] = useState<"AgX" | "Filmic">("AgX");
  const [device, setDevice] = useState<CyclesDeviceDto>("CPU");
  const [lighting, setLighting] = useState<"day" | "golden" | "night">(lightingMode);
  const [walkPreset, setWalkPreset] = useState<CyclesWalkthroughPresetDto>("street_approach");
  const [walkDuration, setWalkDuration] = useState(8);
  const [walkFps, setWalkFps] = useState(24);
  const [includeNeighbors, setIncludeNeighbors] = useState(true);

  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [activeJob, setActiveJob] = useState<CyclesJobRecordDto | null>(null);

  useEffect(() => {
    setLighting(lightingMode);
  }, [lightingMode]);

  useEffect(() => {
    if (!open) return;
    fetchCyclesStatus()
      .then((d) => {
        setStatus(d);
        setDevice(d.default_device);
      })
      .catch(() => setStatus(null));
  }, [open]);

  useEffect(() => {
    if (!activeJob || (activeJob.status !== "queued" && activeJob.status !== "running")) return;
    const timer = window.setInterval(() => {
      pollCyclesJob(activeJob.job_id)
        .then((next) => setActiveJob(next))
        .catch(() => {});
    }, 1500);
    return () => window.clearInterval(timer);
  }, [activeJob]);

  if (!open) return null;

  const applyQuality = (q: CyclesQualityPresetDto) => {
    setQuality(q);
    if (q !== "custom") {
      const p = QUALITY_BOUNCES[q];
      setSamples(p.samples);
      setMaxBounces(p.max);
      setDiffuseBounces(p.diff);
      setGlossyBounces(p.gloss);
      setTransmissionBounces(p.trans);
    }
  };

  const buildRequest = (): CyclesRenderRequestDto => {
    const [w, h] = resolution === "custom" ? [3840, 2160] : RES_MAP[resolution];
    return {
      model,
      mode,
      camera_id: cameraId,
      walkthrough_preset: walkPreset,
      walkthrough_duration_sec: walkDuration,
      walkthrough_fps: walkFps,
      settings: {
        quality_preset: quality,
        resolution_preset: resolution,
        width_px: w,
        height_px: h,
        samples,
        adaptive_sampling: true,
        adaptive_threshold: quality !== "custom" ? QUALITY_BOUNCES[quality].threshold : 0.015,
        use_denoising: useDenoising,
        denoiser: useDenoising ? (device === "OPTIX" ? "OPTIX" : "OPENIMAGEDENOISE") : "NONE",
        max_bounces: maxBounces,
        diffuse_bounces: diffuseBounces,
        glossy_bounces: glossyBounces,
        transmission_bounces: transmissionBounces,
        transparent_max_bounces: transmissionBounces,
        volume_bounces: quality === "draft" ? 0 : 2,
        sample_clamp_indirect: 10.0,
        glass_ior: glassIor,
        glass_roughness: glassRoughness,
        reflection_strength: 1.0,
        view_transform: viewTransform,
        look: viewTransform === "AgX" ? "AgX - Medium High Contrast" : "Medium High Contrast",
        exposure_ev: 0.0,
        lighting_mode: lighting,
        device,
        cpu_threads: 0,
        material_key: materialKey,
        facade_style: facadeStyle,
        include_street_context: true,
        include_illustrative_neighbors: includeNeighbors,
        stamp_illustrative_watermark: true,
      },
      exterior_plan: exteriorPlan ? (exteriorPlan as unknown as Record<string, unknown>) : null,
      allow_unvalidated_draft: true,
    };
  };

  const handleDownloadBundle = async () => {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const glb = await exportGlbBlob();
      const filename = await downloadCyclesBundleZip(buildRequest(), glb);
      setMessage(
        `Downloaded ${filename}${glb ? " (includes canonical model.glb + exterior_decor)" : " (canonical JSON geometry)"}. Run ./run_render.sh with Blender 3.6+/4.x.`,
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not export Cycles bundle.");
    } finally {
      setBusy(false);
    }
  };

  const handleRunLive = async () => {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const glb = await exportGlbBlob();
      const job = await startCyclesJob(buildRequest(), glb);
      setActiveJob(job);
      setMessage(`Started Blender Cycles job ${job.job_id}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start Cycles job.");
    } finally {
      setBusy(false);
    }
  };

  const handlePreviewSpline = async () => {
    setBusy(true);
    setError(null);
    try {
      const req = { ...buildRequest(), mode: "walkthrough" as const };
      const spec = await planCyclesScene(req);
      if (spec.walkthrough) {
        onPreviewWalkthrough(spec.walkthrough);
        onClose();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not generate camera path.");
    } finally {
      setBusy(false);
    }
  };

  const blenderReady = Boolean(status?.blender_installed);

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card" style={{ maxWidth: 820 }} onClick={(e) => e.stopPropagation()}>
        <div className="card-head">
          <div>
            <span className="eyebrow">Ultra-Realistic Mode · Blender Cycles</span>
            <h2 className="serif-title" style={{ fontSize: "1.55rem" }}>
              Path-Traced GI, Reflections &amp; Walkthroughs
            </h2>
          </div>
          <button type="button" className="btn btn-sm" onClick={onClose}>
            Close
          </button>
        </div>

        {/* Honest engine availability banner */}
        <div
          className="summary-card"
          style={{
            marginBottom: 12,
            borderColor: blenderReady ? "var(--ok)" : "var(--warn)",
            background: blenderReady ? "rgba(28, 72, 54, 0.06)" : "rgba(180, 120, 40, 0.08)",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
            <strong style={{ fontSize: "0.84rem" }}>
              {blenderReady
                ? `Blender Cycles Ready (${status?.blender_version ?? "detected"})`
                : "Blender Not Installed on Server — Bundle Export Ready"}
            </strong>
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              <span className={`pill ${blenderReady ? "pill-ok" : "pill-warn"}`}>
                {blenderReady ? "Live Render Enabled" : "Export .zip Bundle"}
              </span>
              <span className={`pill ${status?.ffmpeg_installed ? "pill-ok" : "pill-warn"}`}>
                {status?.ffmpeg_installed ? "ffmpeg MP4 Ready" : "ffmpeg Missing"}
              </span>
              {status && <span className="pill">{status.cpu_cores} CPU cores</span>}
            </div>
          </div>
          <p className="helper" style={{ marginTop: 6, fontSize: "0.75rem" }}>
            {status?.install_hint ?? "Checking server capabilities…"} Outputs are labeled{" "}
            <strong>ILLUSTRATIVE</strong> — never a construction drawing.
          </p>
        </div>

        {/* Render mode */}
        <div className="segmented-abc" style={{ marginBottom: 12 }}>
          <button type="button" className={mode === "still" ? "active" : ""} onClick={() => setMode("still")}>
            High-Res Still
          </button>
          <button type="button" className={mode === "multi_view" ? "active" : ""} onClick={() => setMode("multi_view")}>
            All 6 Views
          </button>
          <button type="button" className={mode === "walkthrough" ? "active" : ""} onClick={() => setMode("walkthrough")}>
            Cinematic Walkthrough
          </button>
        </div>

        <div className="field-grid" style={{ gap: 10 }}>
          {mode === "still" && (
            <label className="field-label">
              Camera rig
              <select value={cameraId} onChange={(e) => setCameraId(e.target.value)}>
                {CAMERA_OPTIONS.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.label}
                  </option>
                ))}
              </select>
            </label>
          )}

          {mode === "walkthrough" && (
            <>
              <label className="field-label">
                Walkthrough path
                <select value={walkPreset} onChange={(e) => setWalkPreset(e.target.value as CyclesWalkthroughPresetDto)}>
                  <option value="street_approach">Street Approach Push-In</option>
                  <option value="golden_orbit">Golden Hour Orbit</option>
                  <option value="interior_dolly">Interior Living Dolly</option>
                  <option value="full_showcase">Full Architectural Showcase</option>
                </select>
              </label>
              <label className="field-label">
                Duration (s) / FPS
                <div style={{ display: "flex", gap: 6 }}>
                  <input
                    type="number"
                    min={2}
                    max={30}
                    value={walkDuration}
                    onChange={(e) => setWalkDuration(Math.max(2, Math.min(30, Number(e.target.value))))}
                    style={{ width: "50%" }}
                  />
                  <select value={walkFps} onChange={(e) => setWalkFps(Number(e.target.value))} style={{ width: "50%" }}>
                    <option value={24}>24 fps</option>
                    <option value={30}>30 fps</option>
                    <option value={60}>60 fps</option>
                  </select>
                </div>
              </label>
            </>
          )}

          <label className="field-label">
            Resolution
            <select value={resolution} onChange={(e) => setResolution(e.target.value as CyclesResolutionPresetDto)}>
              <option value="1080p">Full HD (1920 × 1080)</option>
              <option value="4k">4K UHD (3840 × 2160)</option>
              <option value="5k">5K Print (5120 × 2880)</option>
            </select>
          </label>

          <label className="field-label">
            GI Quality preset
            <select value={quality} onChange={(e) => applyQuality(e.target.value as CyclesQualityPresetDto)}>
              <option value="draft">Draft (64 spp · 8 bounces)</option>
              <option value="studio">Studio (256 spp · 12 bounces)</option>
              <option value="print">Print (512 spp · 16 bounces)</option>
              <option value="custom">Custom</option>
            </select>
          </label>

          <label className="field-label">
            Lighting (Nishita Sky)
            <select value={lighting} onChange={(e) => setLighting(e.target.value as "day" | "golden" | "night")}>
              <option value="day">Daylight (42° sun)</option>
              <option value="golden">Golden Hour (14° sun + warm interior)</option>
              <option value="night">Night / Dusk (interior practicals)</option>
            </select>
          </label>

          <label className="field-label">
            Color management
            <select value={viewTransform} onChange={(e) => setViewTransform(e.target.value as "AgX" | "Filmic")}>
              <option value="AgX">AgX (Blender 4.x)</option>
              <option value="Filmic">Filmic (Blender 3.6 fallback)</option>
            </select>
          </label>

          <label className="field-label">
            Samples per pixel
            <input
              type="number"
              min={8}
              max={2048}
              value={samples}
              onChange={(e) => {
                setQuality("custom");
                setSamples(Math.max(8, Math.min(2048, Number(e.target.value))));
              }}
            />
          </label>

          <label className="field-label">
            Compute device
            <select value={device} onChange={(e) => setDevice(e.target.value as CyclesDeviceDto)}>
              {(status?.supported_devices ?? ["CPU"]).map((dev) => (
                <option key={dev} value={dev}>
                  {dev === "CPU" ? "CPU (Safe Default)" : dev}
                </option>
              ))}
            </select>
          </label>

          <label className="field-label">
            GI Bounces (Max / Diff / Gloss / Trans)
            <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 4 }}>
              <input type="number" min={2} max={32} value={maxBounces} title="Max bounces" onChange={(e) => { setQuality("custom"); setMaxBounces(Number(e.target.value)); }} />
              <input type="number" min={0} max={16} value={diffuseBounces} title="Diffuse GI bounces" onChange={(e) => { setQuality("custom"); setDiffuseBounces(Number(e.target.value)); }} />
              <input type="number" min={0} max={16} value={glossyBounces} title="Glossy reflection bounces" onChange={(e) => { setQuality("custom"); setGlossyBounces(Number(e.target.value)); }} />
              <input type="number" min={0} max={16} value={transmissionBounces} title="Glass transmission bounces" onChange={(e) => { setQuality("custom"); setTransmissionBounces(Number(e.target.value)); }} />
            </div>
          </label>

          <label className="field-label">
            Ray-Traced Glass (IOR / Roughness)
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 6 }}>
              <input type="number" step={0.01} min={1.0} max={2.5} value={glassIor} onChange={(e) => setGlassIor(Number(e.target.value))} />
              <input type="number" step={0.01} min={0.0} max={0.5} value={glassRoughness} onChange={(e) => setGlassRoughness(Number(e.target.value))} />
            </div>
          </label>
        </div>

        <div style={{ display: "flex", gap: 16, flexWrap: "wrap", marginTop: 10, fontSize: "0.78rem" }}>
          <label style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
            <input type="checkbox" checked={useDenoising} onChange={(e) => setUseDenoising(e.target.checked)} />
            <span>OpenImageDenoise (albedo + normal)</span>
          </label>
          <label style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
            <input type="checkbox" checked={includeNeighbors} onChange={(e) => setIncludeNeighbors(e.target.checked)} />
            <span>Include illustrative neighboring masses</span>
          </label>
        </div>

        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 16 }}>
          <button type="button" className="btn btn-primary" disabled={busy || !blenderReady} onClick={() => void handleRunLive()}>
            {blenderReady ? "Render with Blender Cycles" : "Blender Not Installed"}
          </button>
          <button type="button" className="btn" disabled={busy} onClick={() => void handleDownloadBundle()}>
            Download Cycles Bundle (.zip)
          </button>
          <button type="button" className="btn" disabled={busy} onClick={() => void handlePreviewSpline()}>
            Preview Camera Path (Live 3D)
          </button>
        </div>

        {message && (
          <p className="helper" style={{ marginTop: 10, color: "var(--ok)", fontSize: "0.76rem" }}>
            {message}
          </p>
        )}
        {error && (
          <p className="helper" style={{ marginTop: 10, color: "var(--err)", fontSize: "0.76rem" }}>
            {error}
          </p>
        )}

        {activeJob && (
          <div className="summary-card" style={{ marginTop: 14 }}>
            <div className="card-head">
              <strong>
                Job {activeJob.job_id} — {activeJob.status.toUpperCase()} ({Math.round(activeJob.progress_pct)}%)
              </strong>
              {(activeJob.status === "queued" || activeJob.status === "running") && (
                <button type="button" className="btn btn-sm" onClick={() => void cancelCyclesJob(activeJob.job_id).then(setActiveJob)}>
                  Cancel
                </button>
              )}
            </div>
            {activeJob.error_message && <p className="helper" style={{ color: "var(--err)" }}>{activeJob.error_message}</p>}
            {activeJob.artifacts.length > 0 && (
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 10, marginTop: 8 }}>
                {activeJob.artifacts.map((name) => {
                  const url = cyclesArtifactUrl(activeJob.job_id, name);
                  if (name.endsWith(".mp4")) {
                    return <video key={name} controls src={url} style={{ width: "100%", borderRadius: 8 }} />;
                  }
                  if (name.endsWith(".png")) {
                    return (
                      <a key={name} href={url} target="_blank" rel="noreferrer" className="panel" style={{ overflow: "hidden" }}>
                        <img src={url} alt={name} style={{ width: "100%", display: "block" }} />
                        <span className="helper" style={{ display: "block", padding: 6 }}>{name}</span>
                      </a>
                    );
                  }
                  return (
                    <a key={name} href={url} download={name} className="btn btn-sm">
                      Download {name}
                    </a>
                  );
                })}
              </div>
            )}
            {activeJob.log_tail && (
              <pre style={{ marginTop: 8, maxHeight: 120, overflow: "auto", fontSize: "0.7rem", background: "#181a1c", color: "#d7dde2", padding: 8, borderRadius: 6 }}>
                {activeJob.log_tail}
              </pre>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
