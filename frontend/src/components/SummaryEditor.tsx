"use client";

import { useEffect, useState } from "react";
import type { PlotSide, RoomType, VastuPreference } from "../types/building";
import type {
  ChatSessionState,
  FieldStatus,
  IntakeConflict,
  IntakeDraft,
  IntakeField,
  SummaryUpdateRequest,
} from "../types/intake";

const ALL_FIELDS: IntakeField[] = [
  "plot_size",
  "road_side",
  "budget",
  "floors",
  "family_members",
  "rooms",
  "lifestyle",
  "parking",
  "accessibility",
  "style",
  "materials",
  "vastu",
];

const EXTRA_ROOM_OPTIONS: RoomType[] = [
  "living",
  "dining",
  "kitchen",
  "study",
  "puja",
  "utility",
  "balcony",
  "courtyard",
  "storage",
  "foyer",
];

const mmToFt = (mm: number | null | undefined): string =>
  mm ? `${(mm / 304.8).toFixed(1)} ft` : "—";
const mmToM = (mm: number | null | undefined): string =>
  mm ? `${(mm / 1000).toFixed(2)} m` : "—";

function StatusBadge({ status }: { status: FieldStatus }) {
  const cls =
    status === "confirmed"
      ? "pill pill-ok"
      : status === "conflict"
        ? "pill pill-err"
        : status === "ambiguous"
          ? "pill pill-warn"
          : "pill";
  return <span className={cls}>{status}</span>;
}

interface SummaryEditorProps {
  state: ChatSessionState;
  saving: boolean;
  onSave: (patch: SummaryUpdateRequest) => Promise<void>;
}

export function SummaryEditor({ state, saving, onSave }: SummaryEditorProps) {
  const draft: IntakeDraft = state.draft ?? {};
  const fieldStatus = (state.field_status ?? {}) as Partial<Record<IntakeField, FieldStatus>>;
  const ambiguityNotes = (state.ambiguity_notes ?? {}) as Partial<Record<IntakeField, string>>;
  const unresolved: IntakeConflict[] = (state.conflicts ?? []).filter((c) => !c.resolved);

  const [showJson, setShowJson] = useState(false);

  // Local form state synced cleanly whenever server state updates.
  const [widthMm, setWidthMm] = useState("");
  const [depthMm, setDepthMm] = useState("");
  const [roadSide, setRoadSide] = useState<string>("");
  const [budgetLimit, setBudgetLimit] = useState("");
  const [budgetCurrency, setBudgetCurrency] = useState("INR");
  const [floors, setFloors] = useState("");
  const [familySize, setFamilySize] = useState("");
  const [familyProfile, setFamilyProfile] = useState("");
  const [bedrooms, setBedrooms] = useState("");
  const [bathrooms, setBathrooms] = useState("");
  const [lifestyleText, setLifestyleText] = useState("");
  const [parkingSpaces, setParkingSpaces] = useState("");
  const [parkingNotes, setParkingNotes] = useState("");
  const [accessible, setAccessible] = useState(false);
  const [accessNotes, setAccessNotes] = useState("");
  const [style, setStyle] = useState("");
  const [materialsText, setMaterialsText] = useState("");
  const [vastu, setVastu] = useState<string>("");
  const [orientationText, setOrientationText] = useState("");

  useEffect(() => {
    setWidthMm(draft.plot_width_mm ? String(draft.plot_width_mm) : "");
    setDepthMm(draft.plot_depth_mm ? String(draft.plot_depth_mm) : "");
    setRoadSide(draft.road_side ?? "");
    setBudgetLimit(draft.budget_limit ? String(draft.budget_limit) : "");
    setBudgetCurrency(draft.budget_currency ?? "INR");
    setFloors(draft.max_floors ? String(draft.max_floors) : "");
    setFamilySize(draft.family_size ? String(draft.family_size) : "");
    setFamilyProfile(draft.family_profile ?? "");
    setBedrooms(draft.bedrooms !== null && draft.bedrooms !== undefined ? String(draft.bedrooms) : "");
    setBathrooms(draft.bathrooms ? String(draft.bathrooms) : "");
    setLifestyleText((draft.lifestyle_notes ?? []).join(", "));
    setParkingSpaces(
      draft.parking_spaces !== null && draft.parking_spaces !== undefined
        ? String(draft.parking_spaces)
        : "",
    );
    setParkingNotes(draft.parking_notes ?? "");
    setAccessible(Boolean(draft.accessible_ground_floor));
    setAccessNotes((draft.accessibility_notes ?? []).join(", "));
    setStyle(draft.architectural_style ?? "");
    setMaterialsText((draft.preferred_materials ?? []).join(", "));
    setVastu(draft.vastu_preference ?? "");
    setOrientationText((draft.orientation_notes ?? []).join(", "));
  }, [state]);

  const statusOf = (f: IntakeField): FieldStatus => fieldStatus[f] ?? "missing";
  const cardCls = (f: IntakeField) => `summary-card status-${statusOf(f)}`;
  const splitList = (raw: string) =>
    raw
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);

  const selectedExtraRooms: RoomType[] = (draft.room_program ?? []).map((r) => r.room_type);

  const toggleExtraRoom = async (roomType: RoomType) => {
    const next = selectedExtraRooms.includes(roomType)
      ? selectedExtraRooms.filter((r) => r !== roomType)
      : [...selectedExtraRooms, roomType];
    await onSave({ extra_room_types: next });
  };

  const confirmedCount = ALL_FIELDS.filter((f) => statusOf(f) === "confirmed").length;

  return (
    <section className="panel" aria-label="Live Editable Summary">
      <div className="panel-header">
        <h2>Live Summary ({confirmedCount}/12)</h2>
        <button type="button" className="btn btn-sm" onClick={() => setShowJson((v) => !v)}>
          {showJson ? "Hide JSON" : "View JSON"}
        </button>
      </div>

      <div className="summary-body">
        {unresolved.length > 0 && (
          <div className="conflict-banner" role="alert">
            <strong>{unresolved.length} unresolved conflict(s)</strong>
            <ul>
              {unresolved.map((c, idx) => (
                <li key={`${c.field}-${idx}`}>
                  <strong>{c.field.replace("_", " ")}:</strong> {c.description}
                  {c.previous_value || c.new_value
                    ? ` (had "${c.previous_value ?? "—"}" vs "${c.new_value ?? "—"}")`
                    : ""}
                </li>
              ))}
            </ul>
          </div>
        )}

        {showJson ? (
          <pre className="json-box">
            {JSON.stringify(
              {
                plot_brief: {
                  width_mm: draft.plot_width_mm ?? null,
                  depth_mm: draft.plot_depth_mm ?? null,
                  road_side: draft.road_side ?? null,
                  secondary_road_sides: draft.secondary_road_sides ?? [],
                },
                canonical_requirements: state.canonical_requirements ?? null,
                draft,
                field_status: fieldStatus,
                conflicts: state.conflicts ?? [],
              },
              null,
              2,
            )}
          </pre>
        ) : (
          <>
            {/* 1. Plot size */}
            <div className={cardCls("plot_size")}>
              <div className="card-head">
                <span className="card-title">Plot Size (mm)</span>
                <StatusBadge status={statusOf("plot_size")} />
              </div>
              <div className="field-grid">
                <label className="field-label">
                  Width (mm)
                  <input
                    type="number"
                    min={1}
                    value={widthMm}
                    onChange={(e) => setWidthMm(e.target.value)}
                    placeholder="e.g. 9144"
                  />
                </label>
                <label className="field-label">
                  Depth (mm)
                  <input
                    type="number"
                    min={1}
                    value={depthMm}
                    onChange={(e) => setDepthMm(e.target.value)}
                    placeholder="e.g. 12192"
                  />
                </label>
              </div>
              <div className="card-head">
                <span className="helper">
                  {mmToM(draft.plot_width_mm)} × {mmToM(draft.plot_depth_mm)} ({mmToFt(draft.plot_width_mm)} × {mmToFt(draft.plot_depth_mm)})
                </span>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={saving || !widthMm || !depthMm}
                  onClick={() =>
                    onSave({
                      plot_width_mm: Number.parseInt(widthMm, 10),
                      plot_depth_mm: Number.parseInt(depthMm, 10),
                      resolve_conflict_fields: ["plot_size"],
                    })
                  }
                >
                  Save
                </button>
              </div>
              {ambiguityNotes.plot_size && (
                <span className="helper helper-warn">{ambiguityNotes.plot_size}</span>
              )}
            </div>

            {/* 2. Road side */}
            <div className={cardCls("road_side")}>
              <div className="card-head">
                <span className="card-title">Road Side</span>
                <StatusBadge status={statusOf("road_side")} />
              </div>
              <div className="card-head">
                <label className="field-label" style={{ flex: 1 }}>
                  Primary frontage
                  <select
                    value={roadSide}
                    onChange={(e) => setRoadSide(e.target.value)}
                  >
                    <option value="">Select…</option>
                    <option value="north">North</option>
                    <option value="south">South</option>
                    <option value="east">East</option>
                    <option value="west">West</option>
                  </select>
                </label>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={saving || !roadSide}
                  onClick={() =>
                    onSave({
                      road_side: roadSide as PlotSide,
                      resolve_conflict_fields: ["road_side"],
                    })
                  }
                >
                  Save
                </button>
              </div>
            </div>

            {/* 3. Budget */}
            <div className={cardCls("budget")}>
              <div className="card-head">
                <span className="card-title">Budget</span>
                <StatusBadge status={statusOf("budget")} />
              </div>
              <div className="field-grid">
                <label className="field-label">
                  Ceiling (whole units)
                  <input
                    type="number"
                    min={1}
                    value={budgetLimit}
                    onChange={(e) => setBudgetLimit(e.target.value)}
                    placeholder="e.g. 5000000"
                  />
                </label>
                <label className="field-label">
                  Currency (ISO)
                  <select
                    value={budgetCurrency}
                    onChange={(e) => setBudgetCurrency(e.target.value)}
                  >
                    <option value="INR">INR</option>
                    <option value="USD">USD</option>
                    <option value="EUR">EUR</option>
                    <option value="GBP">GBP</option>
                  </select>
                </label>
              </div>
              <div className="card-head">
                <span className="helper">
                  {draft.budget_source_ref?.status === "UNVERIFIED"
                    ? "UNVERIFIED — preliminary user budget, not cost-verified."
                    : draft.budget_note ?? "No prices invented until cost data is loaded."}
                </span>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={saving || !budgetLimit}
                  onClick={() =>
                    onSave({
                      budget_limit: Number.parseInt(budgetLimit, 10),
                      budget_currency: budgetCurrency,
                      resolve_conflict_fields: ["budget"],
                    })
                  }
                >
                  Save
                </button>
              </div>
              {ambiguityNotes.budget && (
                <span className="helper helper-warn">{ambiguityNotes.budget}</span>
              )}
            </div>

            {/* 4. Floors & 5. Family */}
            <div className={cardCls("floors")}>
              <div className="card-head">
                <span className="card-title">Floors (v1 max: 2)</span>
                <StatusBadge status={statusOf("floors")} />
              </div>
              <div className="card-head">
                <label className="field-label" style={{ flex: 1 }}>
                  Max floors
                  <select value={floors} onChange={(e) => setFloors(e.target.value)}>
                    <option value="">Select…</option>
                    <option value="1">1 floor</option>
                    <option value="2">2 floors</option>
                  </select>
                </label>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={saving || !floors}
                  onClick={() =>
                    onSave({
                      max_floors: Number.parseInt(floors, 10),
                      resolve_conflict_fields: ["floors"],
                    })
                  }
                >
                  Save
                </button>
              </div>
            </div>

            <div className={cardCls("family_members")}>
              <div className="card-head">
                <span className="card-title">Family Members</span>
                <StatusBadge status={statusOf("family_members")} />
              </div>
              <div className="field-grid">
                <label className="field-label">
                  Count
                  <input
                    type="number"
                    min={1}
                    value={familySize}
                    onChange={(e) => setFamilySize(e.target.value)}
                    placeholder="e.g. 4"
                  />
                </label>
                <label className="field-label">
                  Profile note
                  <input
                    type="text"
                    value={familyProfile}
                    onChange={(e) => setFamilyProfile(e.target.value)}
                    placeholder="e.g. 2 adults, 2 kids"
                  />
                </label>
              </div>
              <div style={{ display: "flex", justifyContent: "flex-end" }}>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={saving || !familySize}
                  onClick={() =>
                    onSave({
                      family_size: Number.parseInt(familySize, 10),
                      family_profile: familyProfile || null,
                      resolve_conflict_fields: ["family_members"],
                    })
                  }
                >
                  Save
                </button>
              </div>
            </div>

            {/* 6. Rooms */}
            <div className={cardCls("rooms")}>
              <div className="card-head">
                <span className="card-title">Rooms</span>
                <StatusBadge status={statusOf("rooms")} />
              </div>
              <div className="field-grid">
                <label className="field-label">
                  Bedrooms
                  <input
                    type="number"
                    min={0}
                    value={bedrooms}
                    onChange={(e) => setBedrooms(e.target.value)}
                  />
                </label>
                <label className="field-label">
                  Bathrooms
                  <input
                    type="number"
                    min={1}
                    value={bathrooms}
                    onChange={(e) => setBathrooms(e.target.value)}
                  />
                </label>
              </div>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                {EXTRA_ROOM_OPTIONS.map((rt) => {
                  const active = selectedExtraRooms.includes(rt);
                  return (
                    <button
                      key={rt}
                      type="button"
                      className={active ? "pill pill-accent" : "chip-btn"}
                      disabled={saving}
                      onClick={() => toggleExtraRoom(rt)}
                    >
                      {rt}
                    </button>
                  );
                })}
              </div>
              <div style={{ display: "flex", justifyContent: "flex-end" }}>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={saving || bedrooms === "" || !bathrooms}
                  onClick={() =>
                    onSave({
                      bedrooms: Number.parseInt(bedrooms, 10),
                      bathrooms: Number.parseInt(bathrooms, 10),
                      resolve_conflict_fields: ["rooms"],
                    })
                  }
                >
                  Save
                </button>
              </div>
              {ambiguityNotes.rooms && (
                <span className="helper helper-warn">{ambiguityNotes.rooms}</span>
              )}
            </div>

            {/* 7. Lifestyle */}
            <div className={cardCls("lifestyle")}>
              <div className="card-head">
                <span className="card-title">Lifestyle</span>
                <StatusBadge status={statusOf("lifestyle")} />
              </div>
              <div className="card-head">
                <input
                  type="text"
                  style={{ flex: 1, padding: "6px 8px", borderRadius: 7, border: "1px solid var(--line)" }}
                  value={lifestyleText}
                  onChange={(e) => setLifestyleText(e.target.value)}
                  placeholder="work from home, hosting guests, gardening..."
                />
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={saving || !lifestyleText.trim()}
                  onClick={() => onSave({ lifestyle_notes: splitList(lifestyleText) })}
                >
                  Save
                </button>
              </div>
            </div>

            {/* 8. Parking */}
            <div className={cardCls("parking")}>
              <div className="card-head">
                <span className="card-title">Parking</span>
                <StatusBadge status={statusOf("parking")} />
              </div>
              <div className="field-grid">
                <label className="field-label">
                  Car spaces
                  <input
                    type="number"
                    min={0}
                    value={parkingSpaces}
                    onChange={(e) => setParkingSpaces(e.target.value)}
                  />
                </label>
                <label className="field-label">
                  Notes
                  <input
                    type="text"
                    value={parkingNotes}
                    onChange={(e) => setParkingNotes(e.target.value)}
                    placeholder="EV charger, covered..."
                  />
                </label>
              </div>
              <div style={{ display: "flex", justifyContent: "flex-end" }}>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={saving || parkingSpaces === ""}
                  onClick={() =>
                    onSave({
                      parking_spaces: Number.parseInt(parkingSpaces, 10),
                      parking_notes: parkingNotes || null,
                      resolve_conflict_fields: ["parking"],
                    })
                  }
                >
                  Save
                </button>
              </div>
            </div>

            {/* 9. Accessibility */}
            <div className={cardCls("accessibility")}>
              <div className="card-head">
                <span className="card-title">Accessibility</span>
                <StatusBadge status={statusOf("accessibility")} />
              </div>
              <div className="card-head">
                <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: "0.84rem" }}>
                  <input
                    type="checkbox"
                    checked={accessible}
                    onChange={(e) => setAccessible(e.target.checked)}
                  />
                  Accessible ground floor
                </label>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={saving}
                  onClick={() =>
                    onSave({
                      accessible_ground_floor: accessible,
                      accessibility_notes: splitList(accessNotes),
                      resolve_conflict_fields: ["accessibility"],
                    })
                  }
                >
                  Save
                </button>
              </div>
              <input
                type="text"
                style={{ width: "100%", padding: "6px 8px", borderRadius: 7, border: "1px solid var(--line)" }}
                value={accessNotes}
                onChange={(e) => setAccessNotes(e.target.value)}
                placeholder="ramp, wider doors, grab bars..."
              />
            </div>

            {/* 10. Style */}
            <div className={cardCls("style")}>
              <div className="card-head">
                <span className="card-title">Architectural Style</span>
                <StatusBadge status={statusOf("style")} />
              </div>
              <div className="card-head">
                <input
                  type="text"
                  style={{ flex: 1, padding: "6px 8px", borderRadius: 7, border: "1px solid var(--line)" }}
                  value={style}
                  onChange={(e) => setStyle(e.target.value)}
                  placeholder="modern minimalist, traditional courtyard..."
                />
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={saving || !style.trim()}
                  onClick={() => onSave({ architectural_style: style.trim() })}
                >
                  Save
                </button>
              </div>
            </div>

            {/* 11. Materials */}
            <div className={cardCls("materials")}>
              <div className="card-head">
                <span className="card-title">Preferred Materials</span>
                <StatusBadge status={statusOf("materials")} />
              </div>
              <div className="card-head">
                <input
                  type="text"
                  style={{ flex: 1, padding: "6px 8px", borderRadius: 7, border: "1px solid var(--line)" }}
                  value={materialsText}
                  onChange={(e) => setMaterialsText(e.target.value)}
                  placeholder="RCC frame, exposed brick, terracotta tiles..."
                />
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={saving || !materialsText.trim()}
                  onClick={() => onSave({ preferred_materials: splitList(materialsText) })}
                >
                  Save
                </button>
              </div>
            </div>

            {/* 12. Vastu */}
            <div className={cardCls("vastu")}>
              <div className="card-head">
                <span className="card-title">Vastu Preference</span>
                <StatusBadge status={statusOf("vastu")} />
              </div>
              <div className="field-grid">
                <label className="field-label">
                  Level
                  <select value={vastu} onChange={(e) => setVastu(e.target.value)}>
                    <option value="">Select…</option>
                    <option value="strict">Strict</option>
                    <option value="moderate">Moderate</option>
                    <option value="none">None</option>
                    <option value="undecided">Undecided</option>
                  </select>
                </label>
                <label className="field-label">
                  Orientation notes
                  <input
                    type="text"
                    value={orientationText}
                    onChange={(e) => setOrientationText(e.target.value)}
                    placeholder="kitchen in south-east..."
                  />
                </label>
              </div>
              <div style={{ display: "flex", justifyContent: "flex-end" }}>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={saving || !vastu}
                  onClick={() =>
                    onSave({
                      vastu_preference: vastu as VastuPreference,
                      orientation_notes: splitList(orientationText),
                      resolve_conflict_fields: ["vastu"],
                    })
                  }
                >
                  Save
                </button>
              </div>
            </div>
          </>
        )}
      </div>
    </section>
  );
}
