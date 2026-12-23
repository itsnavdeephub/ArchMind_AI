"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { useStudio } from "../../components/StudioProvider";
import { StudioShell } from "../../components/StudioShell";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "";

interface ProjectItem {
  id: string;
  name: string;
  review_status: string;
  latest_version: number;
  updated_at: string;
  privacy: { location_precision: string; retain_photos: boolean };
}

export default function ProjectsPage() {
  const router = useRouter();
  const { saveActiveToProject, refreshSavedProjects } = useStudio();
  const [userEmail, setUserEmail] = useState<string | null>(null);
  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [name, setName] = useState("Courtyard House");
  const [templateKey, setTemplateKey] = useState("courtyard_l_shape");
  const [lat, setLat] = useState("");
  const [lon, setLon] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const meRes = await fetch(`${API_BASE}/api/auth/me`, { credentials: "include" });
      if (meRes.status === 401) {
        router.push("/login");
        return;
      }
      const meData = await meRes.json();
      setUserEmail(meData.user.email);
      const listRes = await fetch(`${API_BASE}/api/projects`, { credentials: "include" });
      if (!listRes.ok) throw new Error("Failed to load projects.");
      setProjects((await listRes.json()) as ProjectItem[]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load projects.");
    }
  }, [router]);

  useEffect(() => {
    void load();
  }, [load]);

  const createProject = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const res = await fetch(`${API_BASE}/api/projects`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          name,
          template_key: templateKey,
          latitude_deg: lat ? Number.parseFloat(lat) : null,
          longitude_deg: lon ? Number.parseFloat(lon) : null,
          share_location_exact: false,
          retain_photos: true,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail ?? `Create failed (${res.status})`);
      router.push(`/projects/${data.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create project.");
    } finally {
      setBusy(false);
    }
  };

  const logout = async () => {
    await fetch(`${API_BASE}/api/auth/logout`, { method: "POST", credentials: "include" });
    await refreshSavedProjects();
    router.push("/login");
  };

  const saveCurrentDesign = async () => {
    setError(null);
    setBusy(true);
    try {
      const created = await saveActiveToProject();
      if (created) router.push(`/projects/${created.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save studio design.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <StudioShell activeTab="account" stageMode="padded">
      <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: 16, flexWrap: "wrap", marginBottom: 22 }}>
        <div>
          <span className="eyebrow">Workspace</span>
          <h1 className="serif-heading" style={{ marginTop: 4 }}>Saved projects</h1>
          <p className="stage-lead">{userEmail ? `Signed in as ${userEmail}` : "Loading account…"}</p>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button type="button" className="btn btn-sm btn-primary" disabled={busy} onClick={() => void saveCurrentDesign()}>
            Save active studio design
          </button>
          <button type="button" className="btn btn-sm" onClick={() => void logout()}>
            Log out
          </button>
        </div>
      </div>

      {error && <div className="error-banner" role="alert" style={{ marginBottom: 16 }}>{error}</div>}

      <div className="workspace-grid">
        <section className="panel">
          <div className="panel-header"><h2>Create New Project</h2></div>
          <form onSubmit={createProject} style={{ padding: 18, display: "flex", flexDirection: "column", gap: 12 }}>
            <label className="field-label">
              Project Name
              <input type="text" required value={name} onChange={(e) => setName(e.target.value)} />
            </label>
            <label className="field-label">
              Starter Layout Template
              <select value={templateKey} onChange={(e) => setTemplateKey(e.target.value)}>
                <option value="courtyard_l_shape">Courtyard L-Shape (2 floors, 15×18 m)</option>
                <option value="family_3bhk">Family 3BHK (2 floors, 12×15 m)</option>
                <option value="compact_1bhk">Compact 1BHK (1 floor, 9×12 m)</option>
              </select>
            </label>
            <div className="field-grid">
              <label className="field-label">
                Optional Latitude (°)
                <input type="number" step="0.0001" value={lat} onChange={(e) => setLat(e.target.value)} placeholder="Blurred by default" />
              </label>
              <label className="field-label">
                Optional Longitude (°)
                <input type="number" step="0.0001" value={lon} onChange={(e) => setLon(e.target.value)} placeholder="Blurred by default" />
              </label>
            </div>
            <button type="submit" className="btn btn-primary" disabled={busy}>
              {busy ? "Creating…" : "Create project & open workspace"}
            </button>
          </form>
        </section>

        <section className="panel">
          <div className="panel-header"><h2>Your Projects ({projects.length})</h2></div>
          <div style={{ padding: 18, display: "flex", flexDirection: "column", gap: 10 }}>
            {projects.length === 0 ? (
              <span className="helper">
                No saved projects yet. Create one on the left to apply typed edit commands, compare versions, manage privacy, and download your PDF report.
              </span>
            ) : (
              projects.map((p) => (
                <div key={p.id} className="summary-card">
                  <div className="card-head">
                    <strong>{p.name}</strong>
                    <span className="pill pill-accent">{p.review_status}</span>
                  </div>
                  <div className="card-head">
                    <span className="helper">
                      Latest: v{p.latest_version} · Location: {p.privacy.location_precision}
                    </span>
                    <Link href={`/projects/${p.id}`} className="btn btn-sm btn-primary">
                      Open →
                    </Link>
                  </div>
                </div>
              ))
            )}
          </div>
        </section>
      </div>
    </StudioShell>
  );
}
