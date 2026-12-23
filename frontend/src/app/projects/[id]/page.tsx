"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { useStudio } from "../../../components/StudioProvider";
import { StudioShell } from "../../../components/StudioShell";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "";

interface ProjectDetail {
  project: {
    id: string;
    name: string;
    review_status: string;
    review_note: string | null;
    reviewer_email: string | null;
    latest_version: number;
    latitude_deg: number | null;
    longitude_deg: number | null;
    privacy: {
      share_location_exact: boolean;
      share_photos_public: boolean;
      retain_photos: boolean;
      location_precision: string;
    };
  };
  versions: Array<{ version: number; author: string; summary: string; created_at: string }>;
  photos: Array<{ id: string; filename: string; size_bytes: number; caption: string | null }>;
}

export default function ProjectDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const { loadSavedProjectIntoStudio } = useStudio();
  const projectId = params.id;

  const [detail, setDetail] = useState<ProjectDetail | null>(null);
  const [editText, setEditText] = useState("");
  const [editMsg, setEditMsg] = useState<string | null>(null);
  const [reviewStatus, setReviewStatus] = useState("in_review");
  const [reviewNote, setReviewNote] = useState("");
  const [fromV, setFromV] = useState(1);
  const [toV, setToV] = useState(1);
  const [comparison, setComparison] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const res = await fetch(`${API_BASE}/api/projects/${projectId}`, { credentials: "include" });
      if (res.status === 401) {
        router.push("/login");
        return;
      }
      if (!res.ok) throw new Error(`Failed to load project (${res.status})`);
      const data = (await res.json()) as ProjectDetail;
      setDetail(data);
      setReviewStatus(data.project.review_status);
      setReviewNote(data.project.review_note ?? "");
      setToV(data.project.latest_version);
      setFromV(Math.max(1, data.project.latest_version - 1));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load project.");
    }
  }, [projectId, router]);

  useEffect(() => {
    void load();
  }, [load]);

  const submitEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editText.trim()) return;
    setBusy(true);
    setError(null);
    setEditMsg(null);
    try {
      const res = await fetch(`${API_BASE}/api/projects/${projectId}/versions/edit`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ edit_text: editText }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail ?? `Edit failed (${res.status})`);
      setEditMsg(`[${data.outcome.status}] ${data.outcome.message}`);
      setEditText("");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Edit request failed.");
    } finally {
      setBusy(false);
    }
  };

  const runCompare = async () => {
    setError(null);
    const res = await fetch(`${API_BASE}/api/projects/${projectId}/compare?from_v=${fromV}&to_v=${toV}`, {
      credentials: "include",
    });
    if (!res.ok) {
      setError("Could not compare versions.");
      return;
    }
    setComparison((await res.json()) as Record<string, unknown>);
  };

  const saveReview = async () => {
    setError(null);
    const res = await fetch(`${API_BASE}/api/projects/${projectId}/review`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "include",
      body: JSON.stringify({ review_status: reviewStatus, review_note: reviewNote || null }),
    });
    if (!res.ok) {
      setError("Could not update review status.");
      return;
    }
    await load();
  };

  const updatePrivacy = async (patch: Record<string, unknown>) => {
    setError(null);
    const res = await fetch(`${API_BASE}/api/projects/${projectId}/privacy`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      credentials: "include",
      body: JSON.stringify(patch),
    });
    if (!res.ok) {
      setError("Could not update privacy settings.");
      return;
    }
    await load();
  };

  const uploadPhoto = async (file: File | undefined) => {
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    const res = await fetch(`${API_BASE}/api/projects/${projectId}/photos`, {
      method: "POST",
      credentials: "include",
      body: form,
    });
    if (!res.ok) {
      const body = await res.json();
      setError(body.detail ?? "Photo upload failed.");
      return;
    }
    await load();
  };

  const deletePhoto = async (pid: string) => {
    await fetch(`${API_BASE}/api/projects/${projectId}/photos/${pid}`, {
      method: "DELETE",
      credentials: "include",
    });
    await load();
  };

  const deleteProject = async () => {
    const res = await fetch(`${API_BASE}/api/projects/${projectId}`, {
      method: "DELETE",
      credentials: "include",
    });
    if (res.ok) router.push("/projects");
  };

  if (!detail) {
    return (
      <StudioShell activeTab="account" stageMode="padded">
        <div className="panel" style={{ padding: 20 }}>Loading project…</div>
      </StudioShell>
    );
  }

  return (
    <StudioShell
      activeTab="account"
      stageMode="padded"
      extraExportItems={
        <a
          href={`${API_BASE}/api/projects/${projectId}/report.pdf?version=${detail.project.latest_version}`}
          className="popover-item"
        >
          <span>Download Project PDF</span>
          <span className="helper">v{detail.project.latest_version}</span>
        </a>
      }
    >
      <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: 16, flexWrap: "wrap", marginBottom: 20 }}>
        <div>
          <span className="eyebrow">Project Detail · v{detail.project.latest_version}</span>
          <h1 className="serif-heading" style={{ marginTop: 4 }}>{detail.project.name}</h1>
          <p className="stage-lead">
            Review status: <strong>{detail.project.review_status}</strong> · Location precision: {detail.project.privacy.location_precision}
          </p>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <Link href="/projects" className="btn btn-sm">← All Projects</Link>
          <button
            type="button"
            className="btn btn-sm"
            onClick={async () => {
              try {
                await loadSavedProjectIntoStudio(projectId);
                router.push("/plan");
              } catch (err) {
                setError(err instanceof Error ? err.message : "Could not open in studio.");
              }
            }}
          >
            Open in Studio
          </button>
          <a
            href={`${API_BASE}/api/projects/${projectId}/report.pdf?version=${detail.project.latest_version}`}
            className="btn btn-sm btn-primary"
          >
            Download PDF Report
          </a>
        </div>
      </div>

      {error && <div className="error-banner" role="alert" style={{ marginBottom: 14 }}>{error}</div>}
      {editMsg && <div className="pill pill-ok" style={{ alignSelf: "flex-start", marginBottom: 14 }}>{editMsg}</div>}

      <div className="workspace-grid">
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <section className="panel">
            <div className="panel-header"><h2>Apply Typed Edit Command</h2></div>
            <form onSubmit={submitEdit} style={{ padding: 14, display: "flex", gap: 8 }}>
              <input
                type="text"
                className="studio-input"
                placeholder='e.g. "make the kitchen 2 feet wider"'
                value={editText}
                onChange={(e) => setEditText(e.target.value)}
              />
              <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>Apply</button>
            </form>
            <div style={{ padding: "0 14px 14px", display: "flex", flexDirection: "column", gap: 6 }}>
              {detail.versions.map((v) => (
                <div key={v.version} className="summary-card" style={{ padding: "8px 10px" }}>
                  <div className="card-head">
                    <strong>v{v.version}</strong>
                    <span className="helper">{v.author}</span>
                  </div>
                  <span className="helper">{v.summary}</span>
                </div>
              ))}
            </div>
          </section>

          <section className="panel">
            <div className="panel-header">
              <h2>Compare Versions</h2>
              <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                <select className="studio-select" style={{ width: 68, padding: "4px 6px" }} value={fromV} onChange={(e) => setFromV(Number(e.target.value))}>
                  {detail.versions.map((v) => <option key={v.version} value={v.version}>v{v.version}</option>)}
                </select>
                <span>→</span>
                <select className="studio-select" style={{ width: 68, padding: "4px 6px" }} value={toV} onChange={(e) => setToV(Number(e.target.value))}>
                  {detail.versions.map((v) => <option key={v.version} value={v.version}>v{v.version}</option>)}
                </select>
                <button type="button" className="btn btn-sm" onClick={() => void runCompare()}>Compare</button>
              </div>
            </div>
            {comparison && (
              <div style={{ padding: 14 }}>
                <pre className="json-box">{JSON.stringify(comparison, null, 2)}</pre>
              </div>
            )}
          </section>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <section className="panel">
            <div className="panel-header"><h2>Architect / Engineer Review Status</h2></div>
            <div style={{ padding: 14, display: "flex", flexDirection: "column", gap: 10 }}>
              <label className="field-label">
                Status
                <select value={reviewStatus} onChange={(e) => setReviewStatus(e.target.value)}>
                  <option value="draft">Draft</option>
                  <option value="in_review">In Review</option>
                  <option value="changes_requested">Changes Requested</option>
                  <option value="approved">Approved</option>
                </select>
              </label>
              <label className="field-label">
                Review note
                <input type="text" value={reviewNote} onChange={(e) => setReviewNote(e.target.value)} placeholder="Comments for architect / engineer..." />
              </label>
              <button type="button" className="btn btn-primary btn-sm" onClick={() => void saveReview()}>
                Save review status
              </button>
            </div>
          </section>

          <section className="panel">
            <div className="panel-header"><h2>Privacy Controls (Location &amp; Photos)</h2></div>
            <div style={{ padding: 14, display: "flex", flexDirection: "column", gap: 10 }}>
              <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: "0.86rem" }}>
                <input
                  type="checkbox"
                  checked={detail.project.privacy.share_location_exact}
                  onChange={(e) => void updatePrivacy({ share_location_exact: e.target.checked })}
                />
                Show exact coordinates (off = blurred to ~1 km)
              </label>
              <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: "0.86rem" }}>
                <input
                  type="checkbox"
                  checked={detail.project.privacy.retain_photos}
                  onChange={(e) => void updatePrivacy({ retain_photos: e.target.checked })}
                />
                Retain uploaded site photos (turning off purges stored files)
              </label>
              <span className="helper">
                Stored location: {detail.project.latitude_deg ?? "—"}, {detail.project.longitude_deg ?? "—"}
              </span>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                <button type="button" className="btn btn-sm" onClick={() => void updatePrivacy({ clear_location: true })}>
                  Clear location
                </button>
                <button type="button" className="btn btn-sm" style={{ color: "var(--err)" }} onClick={() => void deleteProject()}>
                  Delete project &amp; all data
                </button>
              </div>
              <input
                type="file"
                accept="image/jpeg,image/png,image/webp"
                disabled={!detail.project.privacy.retain_photos}
                onChange={(e) => void uploadPhoto(e.target.files?.[0])}
              />
              {detail.photos.map((ph) => (
                <div key={ph.id} className="card-head">
                  <span className="helper">{ph.filename} ({Math.round(ph.size_bytes / 1024)} KB)</span>
                  <button type="button" className="btn btn-sm" onClick={() => void deletePhoto(ph.id)}>Delete</button>
                </div>
              ))}
            </div>
          </section>
        </div>
      </div>
    </StudioShell>
  );
}
