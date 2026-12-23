"use client";

import { useMemo, useRef, useState } from "react";
import { API_BASE } from "../lib/studioApi";
import { formatInrShort } from "../lib/studioModels";
import { AskArchMindCard } from "./AskArchMindCard";
import {
  CheckIcon,
  ChevronRightIcon,
  ClockIcon,
  PencilIcon,
  PlusIcon,
  SiteIcon,
  UploadIcon,
} from "./StudioIcons";
import { useStudio } from "./StudioProvider";
import { StudioShell } from "./StudioShell";

interface CategoryDef {
  key: string;
  label: string;
  swatchStyle: React.CSSProperties;
  itemKeys: string[];
}

const BASE_CATEGORIES: CategoryDef[] = [
  {
    key: "structure",
    label: "Structure",
    swatchStyle: {
      backgroundImage: "url(/images/swatch-linen.jpg)",
      backgroundSize: "cover",
      filter: "grayscale(0.55) contrast(1.08)",
    },
    itemKeys: ["concrete", "steel", "masonry"],
  },
  {
    key: "exterior",
    label: "Exterior finishes",
    swatchStyle: { backgroundImage: "url(/images/swatch-brick.jpg)", backgroundSize: "cover" },
    itemKeys: ["plaster", "doors", "windows"],
  },
  {
    key: "interior",
    label: "Interior finishes",
    swatchStyle: { backgroundImage: "url(/images/swatch-limestone.jpg)", backgroundSize: "cover" },
    itemKeys: ["flooring", "paint"],
  },
  {
    key: "electrical",
    label: "Electrical",
    swatchStyle: { background: "linear-gradient(135deg, #5e5951, #38342f)" },
    itemKeys: [],
  },
  {
    key: "plumbing",
    label: "Plumbing",
    swatchStyle: { background: "linear-gradient(135deg, #cbd1d6, #7a8187)" },
    itemKeys: [],
  },
];

export function CostsWorkspace() {
  const {
    state,
    activeOption,
    activeModel,
    costEstimate,
    manualQuotes,
    updateState,
    uploadRatesCsvToBackend,
    upsertManualQuote,
    refreshBackendValidationAndCost,
  } = useStudio();

  const fileRef = useRef<HTMLInputElement | null>(null);
  const [extraCategories, setExtraCategories] = useState<CategoryDef[]>([]);
  const [addingCat, setAddingCat] = useState(false);
  const [newCatName, setNewCatName] = useState("");
  const [selectedCat, setSelectedCat] = useState<CategoryDef | null>(null);
  const [editingBudget, setEditingBudget] = useState(false);
  const [budgetDraft, setBudgetDraft] = useState(state.budgetCapInr ? String(state.budgetCapInr) : "");
  const [quoteAmount, setQuoteAmount] = useState("");
  const [quoteSource, setQuoteSource] = useState("");
  const [importNote, setImportNote] = useState<string | null>(null);
  const [importErr, setImportErr] = useState<string | null>(null);
  const [askReply, setAskReply] = useState<string | null>(null);

  // Authoritative backend calculation ONLY — never compute diverging client-side quantities!
  const backendLines = useMemo(
    () => new Map((costEstimate?.items ?? []).map((li) => [li.item_key, li])),
    [costEstimate],
  );
  const categories = [...BASE_CATEGORIES, ...extraCategories];

  const getStatus = (cat: CategoryDef): { added: boolean; note: string } => {
    if (manualQuotes[cat.key]) {
      return {
        added: true,
        note: `₹${manualQuotes[cat.key].amount.toLocaleString("en-IN")} (${manualQuotes[cat.key].source})`,
      };
    }
    if (cat.itemKeys.length > 0 && costEstimate) {
      const verifiedCount = cat.itemKeys.filter(
        (k) => backendLines.get(k)?.status === "VERIFIED",
      ).length;
      if (verifiedCount === cat.itemKeys.length) {
        return { added: true, note: "Verified CSV rates loaded via API" };
      }
      if (verifiedCount > 0) {
        return { added: false, note: `${verifiedCount}/${cat.itemKeys.length} rates verified` };
      }
    }
    return { added: false, note: "UNVERIFIED — no dated quote loaded" };
  };

  const pendingCount = categories.filter((c) => !getStatus(c).added).length;

  const handleImportCsv = async (file: File | undefined) => {
    if (!file) return;
    setImportErr(null);
    setImportNote(null);
    try {
      const est = await uploadRatesCsvToBackend(file);
      const verified = est.items.filter((l) => l.status === "VERIFIED").length;
      const total = est.items.length;
      setImportNote(
        `Backend evaluated ${file.name}: ${verified}/${total} verified item(s).` +
          (est.total_expected !== null
            ? ` Range: ${est.currency ?? "INR"} ${Math.round(est.total_low ?? 0).toLocaleString("en-IN")} – ${Math.round(est.total_expected).toLocaleString("en-IN")} – ${Math.round(est.total_high ?? 0).toLocaleString("en-IN")}.`
            : " Remaining rates stay UNVERIFIED."),
      );
    } catch (err) {
      setImportErr(err instanceof Error ? err.message : "Failed to upload CSV rates.");
    }
  };

  const saveBudget = () => {
    const cleaned = Number(budgetDraft.replace(/[^0-9]/g, ""));
    if (Number.isFinite(cleaned) && cleaned > 0) {
      updateState({ budgetCapInr: cleaned });
    }
    setEditingBudget(false);
  };

  const addCategory = () => {
    const name = newCatName.trim();
    if (!name) return;
    setExtraCategories((prev) => [
      ...prev,
      {
        key: `custom_${Date.now()}`,
        label: name,
        swatchStyle: { background: "linear-gradient(135deg, #c9b99b, #7d6d53)" },
        itemKeys: [],
      },
    ]);
    setNewCatName("");
    setAddingCat(false);
  };

  const hasVerifiedTotals = costEstimate && costEstimate.total_expected !== null && costEstimate.total_expected > 0;
  const flooringQty = backendLines.get("flooring")?.quantity;

  const inspector = (
    <>
      <div className="inspector-top">
        <span className="eyebrow">Budget</span>
        <h2 className="serif-title">{state.projectName}</h2>
        <span className="inspector-subtitle">
          <SiteIcon size={15} />
          <span>{state.locationLabel}</span>
        </span>
      </div>

      <div className="inspector-section" style={{ borderBottom: "1px solid var(--line)", paddingBottom: 18 }}>
        <div className="card-head">
          <h3 className="inspector-section-title">Budget cap</h3>
          <button
            type="button"
            className="icon-btn"
            aria-label="Edit budget cap"
            onClick={() => {
              setBudgetDraft(state.budgetCapInr ? String(state.budgetCapInr) : "");
              setEditingBudget((v) => !v);
            }}
          >
            <PencilIcon size={16} />
          </button>
        </div>
        {editingBudget ? (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              saveBudget();
            }}
            style={{ display: "flex", gap: 6 }}
          >
            <input
              type="number"
              className="studio-input"
              placeholder="INR e.g. 6000000"
              value={budgetDraft}
              onChange={(e) => setBudgetDraft(e.target.value)}
            />
            <button type="submit" className="btn btn-sm btn-primary">
              Save
            </button>
          </form>
        ) : (
          <div className="budget-hero-num">
            {state.budgetCapInr ? formatInrShort(state.budgetCapInr) : "Not set"}
          </div>
        )}
        {hasVerifiedTotals && costEstimate ? (
          <span className="helper">
            CSV Expected: <strong>{costEstimate.currency ?? "INR"} {Math.round(costEstimate.total_expected!).toLocaleString("en-IN")}</strong>
            {" "}(Low {Math.round(costEstimate.total_low ?? 0).toLocaleString("en-IN")} / High {Math.round(costEstimate.total_high ?? 0).toLocaleString("en-IN")})
          </span>
        ) : (
          <span className="helper">
            User ceiling (UNVERIFIED until dated quotes added).
          </span>
        )}
      </div>

      <div className="inspector-section" style={{ borderBottom: "1px solid var(--line)", paddingBottom: 18 }}>
        <h3 className="inspector-section-title">Estimate status</h3>
        <div style={{ display: "inline-flex", alignItems: "center", gap: 8, fontSize: "0.92rem", color: "var(--ink-secondary)" }}>
          <ClockIcon size={17} style={{ color: "var(--warn)" }} />
          <span>
            {pendingCount === 0
              ? "All categories quoted"
              : `${pendingCount} ${pendingCount === 1 ? "quote" : "quotes"} pending`}
          </span>
        </div>
      </div>

      <div className="inspector-section">
        <h3 className="inspector-section-title">Excluded</h3>
        <div style={{ display: "flex", flexDirection: "column", gap: 8, fontSize: "0.9rem", color: "var(--ink-secondary)" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <span aria-hidden="true">⊖</span>
            <span>Land purchase</span>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <span aria-hidden="true">⊖</span>
            <span>Loose furniture</span>
          </div>
        </div>
      </div>

      <div className="inspector-spacer" />

      <AskArchMindCard
        placeholder="Find ways to save..."
        reply={askReply}
        onSubmit={(prompt) => {
          if (!costEstimate) {
            setAskReply("Backend cost engine unavailable — start ./deploy/start_local.sh to calculate authoritative quantities.");
            return;
          }
          setAskReply(
            `Query "${prompt}": ${flooringQty?.toFixed(1) ?? "—"} m² enclosed flooring across ${activeModel.floors.length} storey(s), ${costEstimate.assumptions.length} backend assumption(s). Import a dated SOR/market CSV to get low/expected/high totals.`,
          );
        }}
      />
    </>
  );

  return (
    <StudioShell activeTab="costs" stageMode="padded" inspector={inspector}>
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
          <span className="eyebrow">Costs</span>
          <h1 className="serif-heading" style={{ marginTop: 4 }}>
            Project estimate
          </h1>
          <p className="stage-lead">
            Authoritative backend quantity takeoff ({costEstimate ? costEstimate.rate_file : "waiting for API"}).
          </p>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <a href={`${API_BASE}/api/studio/rates-template`} className="btn btn-sm">
            CSV template
          </a>
          <button type="button" className="btn" onClick={() => fileRef.current?.click()}>
            <UploadIcon size={16} />
            <span>Import rates</span>
          </button>
          <input
            ref={fileRef}
            type="file"
            accept=".csv,text/csv"
            hidden
            onChange={(e) => void handleImportCsv(e.target.files?.[0])}
          />
        </div>
      </div>

      {!costEstimate && (
        <div className="conflict-banner" style={{ marginTop: 14, display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10 }}>
          <span>Backend cost engine not yet loaded — no client-side estimates are substituted.</span>
          <button type="button" className="btn btn-sm" onClick={() => void refreshBackendValidationAndCost()}>
            Retry API
          </button>
        </div>
      )}
      {importNote && <div className="conflict-banner" style={{ marginTop: 14 }}>{importNote}</div>}
      {importErr && <div className="error-banner" style={{ marginTop: 14 }}>{importErr}</div>}

      <div className="costs-banner">
        <img src="/images/costs-banner.jpg" alt="Architectural material palette detail" />
      </div>

      <table className="costs-table" aria-label="Work categories and quote status">
        <thead>
          <tr>
            <th>Work category</th>
            <th>Quote status</th>
            <th style={{ textAlign: "right" }}>Action</th>
          </tr>
        </thead>
        <tbody>
          {categories.map((cat) => {
            const st = getStatus(cat);
            return (
              <tr key={cat.key}>
                <td>
                  <div className="cost-cat-cell">
                    <span className="cost-swatch" style={cat.swatchStyle} />
                    <span>{cat.label}</span>
                  </div>
                </td>
                <td>
                  {st.added ? (
                    <span className="pill pill-ok">
                      <CheckIcon size={13} />
                      <span>Added</span>
                    </span>
                  ) : (
                    <span className="pill pill-warn" title={st.note}>
                      <ClockIcon size={13} />
                      <span>Pending</span>
                    </span>
                  )}
                </td>
                <td style={{ textAlign: "right" }}>
                  <button
                    type="button"
                    className="btn btn-sm btn-ghost"
                    style={{ fontWeight: 650 }}
                    onClick={() => {
                      setSelectedCat(cat);
                      setQuoteAmount(manualQuotes[cat.key] ? String(manualQuotes[cat.key].amount) : "");
                      setQuoteSource(manualQuotes[cat.key]?.source ?? "");
                    }}
                  >
                    {st.added ? (
                      <>
                        <span>View quote</span>
                        <ChevronRightIcon size={14} />
                      </>
                    ) : (
                      <>
                        <PlusIcon size={14} />
                        <span>Add quote</span>
                      </>
                    )}
                  </button>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>

      <div style={{ marginTop: 16 }}>
        {addingCat ? (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              addCategory();
            }}
            style={{ display: "inline-flex", gap: 8 }}
          >
            <input
              autoFocus
              className="studio-input"
              style={{ width: 220 }}
              placeholder="e.g. Landscaping"
              value={newCatName}
              onChange={(e) => setNewCatName(e.target.value)}
            />
            <button type="submit" className="btn btn-sm btn-primary">Add</button>
            <button type="button" className="btn btn-sm" onClick={() => setAddingCat(false)}>Cancel</button>
          </form>
        ) : (
          <button type="button" className="btn btn-ghost" style={{ paddingLeft: 2, fontWeight: 650 }} onClick={() => setAddingCat(true)}>
            <PlusIcon size={16} />
            <span>Add category</span>
          </button>
        )}
      </div>

      {selectedCat && (
        <div className="modal-backdrop" onClick={() => setSelectedCat(null)}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <div className="card-head">
              <div>
                <span className="eyebrow">Work Category</span>
                <h2 className="serif-title" style={{ fontSize: "1.6rem" }}>{selectedCat.label}</h2>
              </div>
              <button type="button" className="btn btn-sm" onClick={() => setSelectedCat(null)}>Close</button>
            </div>

            {selectedCat.itemKeys.length > 0 && (
              <div>
                <h3 className="inspector-section-title" style={{ marginBottom: 8 }}>
                  Authoritative Backend Takeoff ({activeOption.title})
                </h3>
                {costEstimate ? (
                  <div className="kv-list">
                    {selectedCat.itemKeys.map((k) => {
                      const be = backendLines.get(k);
                      if (!be) return null;
                      return (
                        <div key={k} className="kv-row">
                          <div style={{ paddingRight: 10 }}>
                            <div style={{ fontWeight: 600 }}>{be.label}</div>
                            <div className="helper">{be.formula_summary}</div>
                          </div>
                          <div style={{ textAlign: "right" }}>
                            <div className="kv-val">{be.quantity} {be.unit}</div>
                            <span className="helper">
                              {be.status === "VERIFIED" && be.cost_expected !== null
                                ? `${be.currency ?? "INR"} ${Math.round(be.cost_expected).toLocaleString("en-IN")} (${be.effective_date})`
                                : "Rate: UNVERIFIED"}
                            </span>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <span className="helper">Start backend API to compute exact quantities from BuildingModel.</span>
                )}
              </div>
            )}

            <form
              onSubmit={(e) => {
                e.preventDefault();
                const amt = Number(quoteAmount);
                if (!Number.isFinite(amt) || amt <= 0) return;
                upsertManualQuote({
                  categoryKey: selectedCat.key,
                  label: selectedCat.label,
                  amount: amt,
                  currency: "INR",
                  source: quoteSource.trim() || "Manual user quote",
                  date: new Date().toISOString().slice(0, 10),
                });
                setSelectedCat(null);
              }}
              style={{ display: "flex", flexDirection: "column", gap: 10, paddingTop: 6 }}
            >
              <h3 className="inspector-section-title">Record local quote (INR)</h3>
              <div className="field-grid">
                <label className="field-label">
                  Amount (INR)
                  <input type="number" min={1} required value={quoteAmount} onChange={(e) => setQuoteAmount(e.target.value)} placeholder="e.g. 1850000" />
                </label>
                <label className="field-label">
                  Source / Contractor &amp; date
                  <input type="text" required value={quoteSource} onChange={(e) => setQuoteSource(e.target.value)} placeholder="e.g. Local contractor quote Dec 2026" />
                </label>
              </div>
              <div style={{ display: "flex", justifyContent: "flex-end" }}>
                <button type="submit" className="btn btn-primary btn-sm">Save quote</button>
              </div>
            </form>

            {costEstimate && (
              <div className="helper" style={{ borderTop: "1px solid var(--line)", paddingTop: 10 }}>
                {costEstimate.assumptions.join(" ")}
              </div>
            )}
          </div>
        </div>
      )}
    </StudioShell>
  );
}
