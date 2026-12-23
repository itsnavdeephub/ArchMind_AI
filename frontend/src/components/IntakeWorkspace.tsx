"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { API_BASE } from "../lib/studioApi";
import { countBedrooms, formatInrShort } from "../lib/studioModels";
import type { RoomType } from "../types/building";
import type { ChatResponse, ChatSessionState, SummaryUpdateRequest } from "../types/intake";
import { AskArchMindCard } from "./AskArchMindCard";
import { CheckIcon, PlusIcon, SiteIcon, SparkleIcon } from "./StudioIcons";
import { useStudio, type StyleKey } from "./StudioProvider";
import { StudioShell } from "./StudioShell";
import { SummaryEditor } from "./SummaryEditor";

const STYLE_CARDS: Array<{ key: StyleKey; label: string; img: string; caption: string }> = [
  {
    key: "warm-modern",
    label: "Warm modern",
    img: "/images/style-warm-modern.jpg",
    caption: "Limestone, brick jali & timber",
  },
  {
    key: "minimal",
    label: "Minimal",
    img: "/images/style-minimal.jpg",
    caption: "Crisp plaster & steel frames",
  },
  {
    key: "traditional",
    label: "Traditional",
    img: "/images/style-traditional.jpg",
    caption: "Exposed brick & pitched eaves",
  },
];

const DEFAULT_FEATURES = ["Courtyard", "Step-free entry", "Car parking"];

const EXAMPLE_MULTI =
  "30x40 ft east-facing plot, budget around 55 lakh INR, 2 floors for a family of 4 (2 adults, 2 kids), 3 bedrooms and 2 bathrooms with study and puja room.";

export function IntakeWorkspace() {
  const router = useRouter();
  const {
    state,
    activeModel,
    updateState,
    updateActiveModel,
    runLayoutSolver,
  } = useStudio();
  const [viewMode, setViewMode] = useState<"preferences" | "chat">("preferences");
  const [addingFeature, setAddingFeature] = useState(false);
  const [newFeatureText, setNewFeatureText] = useState("");
  const [customFeatures, setCustomFeatures] = useState<string[]>([]);
  const [inspoUrls, setInspoUrls] = useState<string[]>([
    "/images/inspo-courtyard.jpg",
    "/images/inspo-jali.jpg",
  ]);
  const inspoInputRef = useRef<HTMLInputElement | null>(null);

  const [session, setSession] = useState<ChatSessionState | null>(null);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [solving, setSolving] = useState(false);
  const [solveMsg, setSolveMsg] = useState<string | null>(null);
  const [reqJsonModal, setReqJsonModal] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [askReply, setAskReply] = useState<string | null>(null);
  const logRef = useRef<HTMLDivElement | null>(null);

  const startSession = useCallback(async () => {
    setError(null);
    setLoading(true);
    try {
      const res = await fetch(`${API_BASE}/api/chat/sessions`, { method: "POST" });
      if (!res.ok) throw new Error(`Failed to start session (${res.status})`);
      const data = (await res.json()) as ChatResponse;
      setSession(data.state);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not reach backend API.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void startSession();
  }, [startSession]);

  useEffect(() => {
    if (logRef.current) {
      logRef.current.scrollTop = logRef.current.scrollHeight;
    }
  }, [session?.messages?.length]);

  const syncDraftIntoStudio = (d: ChatSessionState["draft"]) => {
    if (!d) return;
    const patch: Partial<typeof state> = {};
    if (typeof d.budget_limit === "number" && d.budget_limit > 0) patch.budgetCapInr = d.budget_limit;
    if (typeof d.family_size === "number" && d.family_size > 0) patch.residents = d.family_size;
    if (Object.keys(patch).length > 0) updateState(patch);

    if (d.plot_width_mm && d.plot_depth_mm) {
      updateActiveModel(
        {
          ...activeModel,
          plot: {
            ...activeModel.plot,
            width_mm: d.plot_width_mm,
            depth_mm: d.plot_depth_mm,
            road_side: d.road_side ?? activeModel.plot.road_side,
          },
        },
        "Brief plot synced",
      );
    }
  };

  const sendMessage = async (textOverride?: string, fromAskCard = false) => {
    const message = (textOverride ?? input).trim();
    if (!message || loading) return;
    setError(null);
    setLoading(true);
    if (!fromAskCard) setInput("");
    try {
      const postChat = (sid: string | null) =>
        fetch(`${API_BASE}/api/chat`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ session_id: sid, message }),
        });

      let res = await postChat(session?.session_id ?? null);
      // Auto-recover if backend restarted and the old in-memory session_id expired.
      if (res.status === 404 && session?.session_id) {
        res = await postChat(null);
      }
      if (!res.ok) {
        const ct = res.headers.get("content-type") ?? "";
        const hint = ct.includes("text/html")
          ? "Proxy hit another service instead of FastAPI — start ArchMind with ./deploy/start_local.sh."
          : `Chat request failed (${res.status})`;
        throw new Error(hint);
      }
      const data = (await res.json()) as ChatResponse;
      setSession(data.state);
      syncDraftIntoStudio(data.state.draft);
      if (fromAskCard) {
        setAskReply(data.assistant_message || "Updated your structured brief.");
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Could not reach backend API.";
      if (fromAskCard) {
        setAskReply(msg);
      } else {
        setError(msg);
        setInput(message);
      }
    } finally {
      setLoading(false);
    }
  };

  const handleSummarySave = async (patch: SummaryUpdateRequest) => {
    if (!session) return;
    setError(null);
    setSaving(true);
    try {
      const res = await fetch(
        `${API_BASE}/api/chat/sessions/${encodeURIComponent(session.session_id)}/summary`,
        {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(patch),
        },
      );
      if (!res.ok) throw new Error(`Summary update failed (${res.status})`);
      const data = (await res.json()) as ChatResponse;
      setSession(data.state);
      syncDraftIntoStudio(data.state.draft);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update summary.");
    } finally {
      setSaving(false);
    }
  };

  const fetchCanonicalRequirements = async () => {
    if (!session) return;
    setError(null);
    try {
      const res = await fetch(
        `${API_BASE}/api/chat/sessions/${encodeURIComponent(session.session_id)}/requirements`,
      );
      const body = await res.json();
      setReqJsonModal(JSON.stringify(body, null, 2));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not fetch requirements.");
    }
  };

  const handleGenerateLayouts = async () => {
    setError(null);
    setSolveMsg(null);
    setSolving(true);
    try {
      const d = session?.draft ?? {};
      const extraRooms: RoomType[] = [];
      if (state.mustHaves.some((f) => f.toLowerCase().includes("courtyard"))) extraRooms.push("courtyard");
      if (state.mustHaves.some((f) => f.toLowerCase().includes("puja"))) extraRooms.push("puja");
      if (state.mustHaves.some((f) => f.toLowerCase().includes("study"))) extraRooms.push("study");
      for (const item of d.room_program ?? []) {
        if (!extraRooms.includes(item.room_type)) extraRooms.push(item.room_type);
      }

      const resp = await runLayoutSolver({
        project_name: state.projectName,
        plot_width_mm: d.plot_width_mm ?? activeModel.plot.width_mm,
        plot_depth_mm: d.plot_depth_mm ?? activeModel.plot.depth_mm,
        road_side: d.road_side ?? activeModel.plot.road_side,
        north_direction_deg: activeModel.plot.north_direction_deg,
        max_floors: Math.min(2, Math.max(1, d.max_floors ?? activeModel.floors.length)),
        bedrooms: Math.max(1, d.bedrooms ?? countBedrooms(activeModel)),
        bathrooms: Math.max(1, d.bathrooms ?? 2),
        family_size: Math.max(1, d.family_size ?? state.residents),
        parking_spaces:
          d.parking_spaces ??
          (state.mustHaves.some((f) => f.toLowerCase().includes("parking")) ? 1 : 0),
        accessible_ground_floor:
          d.accessible_ground_floor ??
          state.mustHaves.some((f) => f.toLowerCase().includes("step-free")),
        vastu_preference: d.vastu_preference ?? "moderate",
        style: state.styleKey,
        extra_room_types: extraRooms,
        num_layouts: 3,
        max_total_seconds: 25,
      });

      if (resp.layouts.length > 0) {
        setSolveMsg(
          `Generated ${resp.layouts.length} valid layout option(s) in ${(resp.elapsed_ms / 1000).toFixed(1)}s using OR-Tools CP-SAT!`,
        );
        router.push("/plan");
      } else {
        setSolveMsg(`No feasible layout found: ${resp.explanation}`);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "OR-Tools layout solver request failed.");
    } finally {
      setSolving(false);
    }
  };

  const toggleFeature = (label: string) => {
    const exists = state.mustHaves.includes(label);
    const next = exists
      ? state.mustHaves.filter((f) => f !== label)
      : [...state.mustHaves, label];
    updateState({ mustHaves: next });
  };

  const addCustomFeature = () => {
    const cleaned = newFeatureText.trim();
    if (!cleaned) return;
    if (!DEFAULT_FEATURES.includes(cleaned) && !customFeatures.includes(cleaned)) {
      setCustomFeatures((prev) => [...prev, cleaned]);
    }
    if (!state.mustHaves.includes(cleaned)) {
      updateState({ mustHaves: [...state.mustHaves, cleaned] });
    }
    setNewFeatureText("");
    setAddingFeature(false);
  };

  const handleInspoPick = async (file: File | undefined) => {
    if (!file) return;
    const localUrl = URL.createObjectURL(file);
    setInspoUrls((prev) => [...prev, localUrl]);
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("caption", "Brief inspiration reference");
      await fetch(`${API_BASE}/api/site/photos`, { method: "POST", body: form });
    } catch {
      /* local preview remains */
    }
  };

  const allFeatures = [...DEFAULT_FEATURES, ...customFeatures];
  const storeys = session?.draft?.max_floors ?? activeModel.floors.length;
  const bedrooms = session?.draft?.bedrooms ?? countBedrooms(activeModel);
  const residents = session?.draft?.family_size ?? state.residents;
  const budgetLabel = state.budgetCapInr ? `${formatInrShort(state.budgetCapInr)}` : "UNVERIFIED";

  const inspector = (
    <>
      <div className="inspector-top">
        <span className="eyebrow">Summary</span>
        <h2 className="serif-title">{state.projectName}</h2>
        <span className="inspector-subtitle">
          <SiteIcon size={15} />
          <span>{state.locationLabel}</span>
        </span>
      </div>

      <div className="inspector-section">
        <h3 className="inspector-section-title">Project details</h3>
        <div className="kv-list">
          <div className="kv-row">
            <span className="kv-key">Property</span>
            <span className="kv-val">House</span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Storeys</span>
            <span className="kv-val">{storeys}</span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Bedrooms</span>
            <span className="kv-val">{bedrooms}</span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Residents</span>
            <span className="kv-val">{residents}</span>
          </div>
          <div className="kv-row">
            <span className="kv-key">Budget cap</span>
            <span className="kv-val" title="Preliminary user budget — not cost-verified">
              {budgetLabel}
            </span>
          </div>
        </div>
      </div>

      <div className="inspector-section">
        <h3 className="inspector-section-title">Inspiration</h3>
        <div className="inspo-strip">
          {inspoUrls.slice(-2).map((src, i) => (
            <div key={`${src}-${i}`} className="inspo-tile">
              <img src={src} alt={`Illustrative inspiration reference ${i + 1}`} />
            </div>
          ))}
          <button
            type="button"
            className="inspo-add"
            aria-label="Add inspiration image"
            onClick={() => inspoInputRef.current?.click()}
          >
            <PlusIcon size={22} />
          </button>
          <input
            ref={inspoInputRef}
            type="file"
            accept="image/jpeg,image/png,image/webp"
            hidden
            onChange={(e) => void handleInspoPick(e.target.files?.[0])}
          />
        </div>
        <span className="helper" style={{ fontSize: "0.72rem" }}>
          Illustrative mood references only.
        </span>
      </div>

      <div className="inspector-spacer" />

      <AskArchMindCard
        placeholder="Describe your ideal home..."
        busy={loading}
        reply={askReply}
        onSubmit={(text) => sendMessage(text, true)}
      />
    </>
  );

  return (
    <StudioShell activeTab="brief" stageMode="padded" inspector={inspector}>
      <div
        style={{
          display: "flex",
          alignItems: "flex-start",
          justifyContent: "space-between",
          gap: 16,
          flexWrap: "wrap",
        }}
      >
        <div>
          <span className="eyebrow">Project Brief</span>
          <h1 className="serif-heading" style={{ marginTop: 4 }}>
            Design preferences
          </h1>
          <p className="stage-lead">
            Choose a style and the features you want to keep.
          </p>
        </div>

        <div className="float-pills" style={{ boxShadow: "var(--shadow-soft)" }}>
          <button
            type="button"
            className={viewMode === "preferences" ? "active" : ""}
            onClick={() => setViewMode("preferences")}
          >
            Preferences
          </button>
          <button
            type="button"
            className={viewMode === "chat" ? "active" : ""}
            onClick={() => setViewMode("chat")}
          >
            12-field Chat
          </button>
        </div>
      </div>

      {solveMsg && (
        <div className="conflict-banner" style={{ marginTop: 14 }}>
          {solveMsg}
        </div>
      )}
      {error && (
        <div className="error-banner" role="alert" style={{ marginTop: 14 }}>
          {error}
        </div>
      )}

      {viewMode === "preferences" ? (
        <div style={{ display: "flex", flexDirection: "column", flex: 1 }}>
          <div className="style-grid">
            {STYLE_CARDS.map((card) => {
              const active = state.styleKey === card.key;
              return (
                <button
                  key={card.key}
                  type="button"
                  className={`style-card ${active ? "active" : ""}`}
                  onClick={() => updateState({ styleKey: card.key })}
                  aria-pressed={active}
                >
                  <div className="style-card-img-wrap">
                    <img src={card.img} alt={`${card.label} illustrative style reference`} />
                    {active && (
                      <span className="style-check-badge" aria-hidden="true">
                        <CheckIcon size={16} />
                      </span>
                    )}
                  </div>
                  <div className="style-radio-row">
                    <span className="radio-dot" />
                    <span>{card.label}</span>
                  </div>
                </button>
              );
            })}
          </div>
          <span className="helper" style={{ marginTop: 8 }}>
            Style thumbnails are illustrative references; actual floor plans and 3D views come from the canonical BuildingModel JSON.
          </span>

          <section style={{ marginTop: 28 }}>
            <h2 style={{ margin: 0, fontSize: "1.1rem", fontWeight: 650 }}>Must-haves</h2>
            <div className="musthave-chips">
              {allFeatures.map((feat) => {
                const active = state.mustHaves.includes(feat);
                return (
                  <button
                    key={feat}
                    type="button"
                    className={`toggle-chip ${active ? "active" : ""}`}
                    onClick={() => toggleFeature(feat)}
                  >
                    {active && <CheckIcon size={14} />}
                    <span>{feat}</span>
                  </button>
                );
              })}

              {addingFeature ? (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    addCustomFeature();
                  }}
                  style={{ display: "inline-flex", gap: 6 }}
                >
                  <input
                    autoFocus
                    className="studio-input"
                    style={{ width: 150, padding: "5px 10px", borderRadius: 999 }}
                    placeholder="e.g. Puja room"
                    value={newFeatureText}
                    onChange={(e) => setNewFeatureText(e.target.value)}
                  />
                  <button type="submit" className="btn btn-sm btn-primary">
                    Add
                  </button>
                </form>
              ) : (
                <button
                  type="button"
                  className="toggle-chip"
                  onClick={() => setAddingFeature(true)}
                >
                  <PlusIcon size={14} />
                  <span>Add feature</span>
                </button>
              )}
            </div>
          </section>

          <section style={{ marginTop: 24 }}>
            <h2 style={{ margin: "0 0 8px", fontSize: "1.1rem", fontWeight: 650 }}>
              Additional notes
            </h2>
            <textarea
              className="studio-input"
              rows={3}
              style={{ borderRadius: 12, padding: "13px 15px", fontSize: "0.95rem", resize: "vertical" }}
              value={state.notes}
              onChange={(e) => updateState({ notes: e.target.value })}
              placeholder="Any specific room placements, accessibility needs, or family priorities..."
            />
          </section>

          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              flexWrap: "wrap",
              gap: 10,
              marginTop: "auto",
              paddingTop: 28,
            }}
          >
            <button type="button" className="btn" onClick={() => setViewMode("chat")}>
              Open 12-field chat
            </button>
            <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
              <button
                type="button"
                className="btn"
                disabled={solving}
                onClick={() => void handleGenerateLayouts()}
              >
                <SparkleIcon size={16} />
                <span>{solving ? "Solving (OR-Tools)…" : "Generate 3 layouts"}</span>
              </button>
              <Link href="/site" className="btn btn-primary" style={{ padding: "11px 22px" }}>
                Select site →
              </Link>
            </div>
          </div>
        </div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 14, marginTop: 20 }}>
          <div className="workspace-grid">
            <section className="panel" aria-label="Requirements Chat">
              <div className="panel-header">
                <h2>Design Brief Chat</h2>
                <div style={{ display: "flex", gap: 6 }}>
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={!session}
                    onClick={() => void fetchCanonicalRequirements()}
                  >
                    Requirements JSON
                  </button>
                  <button type="button" className="btn btn-sm" onClick={() => void startSession()}>
                    New session
                  </button>
                </div>
              </div>
              <div className="chat-log" ref={logRef}>
                {(session?.messages ?? []).map((msg, idx) => (
                  <div
                    key={`${msg.timestamp}-${idx}`}
                    className={`bubble ${msg.role === "user" ? "bubble-user" : "bubble-assistant"}`}
                  >
                    {msg.content}
                  </div>
                ))}
                {loading && <div className="bubble bubble-assistant">Updating structured brief…</div>}
              </div>
              {session && (session.messages?.length ?? 0) <= 1 && (
                <div style={{ padding: "0 14px 10px" }}>
                  <button
                    type="button"
                    className="chip-btn"
                    onClick={() => void sendMessage(EXAMPLE_MULTI)}
                  >
                    Try multi-answer example
                  </button>
                </div>
              )}
              <form
                className="composer"
                onSubmit={(e) => {
                  e.preventDefault();
                  void sendMessage();
                }}
              >
                <textarea
                  aria-label="Message"
                  placeholder="Share plot size, road side, budget, floors, family, rooms, style, materials, parking, accessibility, Vastu..."
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault();
                      void sendMessage();
                    }
                  }}
                />
                <button type="submit" className="btn btn-primary" disabled={loading || !input.trim()}>
                  Send
                </button>
              </form>
            </section>

            {session ? (
              <SummaryEditor state={session} saving={saving} onSave={handleSummarySave} />
            ) : (
              <section className="panel">
                <div className="panel-header">
                  <h2>Live Summary</h2>
                </div>
                <div className="summary-body">
                  <span className="helper">Initializing intake session…</span>
                </div>
              </section>
            )}
          </div>
        </div>
      )}

      {reqJsonModal && (
        <div className="modal-backdrop" onClick={() => setReqJsonModal(null)}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <div className="card-head">
              <h2 className="serif-title" style={{ fontSize: "1.45rem" }}>
                GET /api/chat/sessions/…/requirements
              </h2>
              <button type="button" className="btn btn-sm" onClick={() => setReqJsonModal(null)}>
                Close
              </button>
            </div>
            <pre className="json-box">{reqJsonModal}</pre>
          </div>
        </div>
      )}
    </StudioShell>
  );
}
