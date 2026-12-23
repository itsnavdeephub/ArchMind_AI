"use client";

import type { EditProposalResponseDto } from "../lib/studioApi";

interface EditProposalModalProps {
  proposal: EditProposalResponseDto | null;
  busy?: boolean;
  error?: string | null;
  onAccept: () => Promise<void> | void;
  onDiscard: () => void;
}

function fmtInr(val: number | null | undefined): string {
  if (val === null || val === undefined || Number.isNaN(val)) return "—";
  const sign = val < 0 ? "-" : "";
  const abs = Math.abs(val);
  if (abs >= 100_000) return `${sign}₹${(abs / 100_000).toFixed(2)} L`;
  return `${sign}₹${abs.toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
}

function fmtDelta(val: number | null | undefined): string {
  if (val === null || val === undefined) return "—";
  if (Math.abs(val) < 1) return "₹0";
  return `${val > 0 ? "+" : ""}${fmtInr(val)}`;
}

export function EditProposalModal({
  proposal,
  busy = false,
  error = null,
  onAccept,
  onDiscard,
}: EditProposalModalProps) {
  if (!proposal && !busy && !error) return null;

  const statusPill =
    proposal?.status === "ready"
      ? { cls: "pill-ok", text: "READY TO APPLY" }
      : proposal?.status === "ready_with_conflicts"
        ? { cls: "pill-warn", text: "REVIEW CONFLICTS" }
        : { cls: "pill-err", text: "BLOCKED" };

  const expBefore = proposal?.cost_before?.total_expected ?? null;
  const expAfter = proposal?.cost_after?.total_expected ?? null;
  const expDelta = proposal?.cost_diff?.total_expected_delta ?? null;

  return (
    <div className="modal-backdrop" onClick={onDiscard}>
      <div
        className="modal-card"
        style={{ maxWidth: 780, maxHeight: "90vh", overflowY: "auto" }}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="card-head">
          <div>
            <span className="eyebrow">Proposal Preview · Not Yet Applied</span>
            <h2 className="serif-title" style={{ fontSize: "1.55rem" }}>
              Review proposed changes
            </h2>
          </div>
          {proposal && <span className={`pill ${statusPill.cls}`}>{statusPill.text}</span>}
        </div>

        {busy && <div className="helper">Analyzing constraints, preserving locks &amp; computing cost delta…</div>}
        {error && (
          <div className="summary-card status-conflict">
            <span className="helper" style={{ color: "var(--err)" }}>{error}</span>
          </div>
        )}

        {proposal && (
          <>
            <div className="summary-card" style={{ padding: "10px 12px" }}>
              <span className="helper" style={{ fontSize: "0.78rem" }}>
                <strong>Request:</strong> “{proposal.original_message}”
              </span>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginTop: 8 }}>
                {proposal.parsed_clauses.map((c, idx) => (
                  <span
                    key={idx}
                    className={`pill ${
                      c.kind === "unsupported"
                        ? "pill-warn"
                        : c.kind === "lock_room"
                          ? "pill-ok"
                          : ""
                    }`}
                    style={{ fontSize: "0.72rem" }}
                  >
                    {c.summary}
                  </span>
                ))}
              </div>
            </div>

            {/* Cost comparison BEFORE vs AFTER */}
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
                gap: 10,
                marginTop: 10,
              }}
            >
              <div className="panel" style={{ padding: "10px 12px" }}>
                <span className="helper">Current expected</span>
                <div className="serif-title" style={{ fontSize: "1.3rem" }}>{fmtInr(expBefore)}</div>
                <span className="helper" style={{ fontSize: "0.69rem" }}>
                  {fmtInr(proposal.cost_before?.total_low)} – {fmtInr(proposal.cost_before?.total_high)}
                </span>
              </div>
              <div className="panel" style={{ padding: "10px 12px" }}>
                <span className="helper">Proposed expected</span>
                <div className="serif-title" style={{ fontSize: "1.3rem" }}>{fmtInr(expAfter)}</div>
                <span className="helper" style={{ fontSize: "0.69rem" }}>
                  {fmtInr(proposal.cost_after?.total_low)} – {fmtInr(proposal.cost_after?.total_high)}
                </span>
              </div>
              <div className="panel" style={{ padding: "10px 12px" }}>
                <span className="helper">Cost difference (Δ)</span>
                <div
                  className="serif-title"
                  style={{
                    fontSize: "1.3rem",
                    color:
                      expDelta === null
                        ? "inherit"
                        : expDelta > 0
                          ? "var(--warn, #9a5b0a)"
                          : "var(--accent)",
                  }}
                >
                  {fmtDelta(expDelta)}
                </div>
                {proposal.budget_limit_inr !== null && (
                  <span className="helper" style={{ fontSize: "0.69rem" }}>
                    Cap {fmtInr(proposal.budget_limit_inr)} ·{" "}
                    {proposal.budget_status === "exceeds_budget"
                      ? `Over by ${fmtInr(proposal.budget_delta_inr)}`
                      : proposal.budget_status === "unverified"
                        ? "UNVERIFIED rates"
                        : "Within cap"}
                  </span>
                )}
              </div>
            </div>

            {proposal.cost_after?.has_unverified_rates && (
              <div className="helper" style={{ fontSize: "0.71rem", marginTop: 4 }}>
                Cost preview uses UNVERIFIED template rates — upload local vendor quotes in Costs for binding figures.
              </div>
            )}

            {/* Locked & Preserved Rooms */}
            {proposal.preserved_locked_rooms.length > 0 && (
              <div className="summary-card status-confirmed" style={{ marginTop: 10, padding: "8px 12px" }}>
                <strong style={{ fontSize: "0.8rem" }}>Locked rooms preserved unchanged</strong>
                <span className="helper" style={{ fontSize: "0.74rem" }}>
                  Verified identical geometry: {proposal.preserved_locked_rooms.join(", ")}
                </span>
              </div>
            )}

            {/* Conflicts & Warnings */}
            {proposal.conflicts.length > 0 && (
              <div style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 10 }}>
                <strong style={{ fontSize: "0.82rem" }}>Conflicts &amp; notes ({proposal.conflicts.length})</strong>
                {proposal.conflicts.map((cf, i) => (
                  <div
                    key={i}
                    className={`summary-card ${cf.severity === "critical" ? "status-conflict" : ""}`}
                    style={{ padding: "8px 10px" }}
                  >
                    <div className="card-head">
                      <strong style={{ fontSize: "0.78rem" }}>{cf.code}</strong>
                      <span
                        className={`pill ${
                          cf.severity === "critical"
                            ? "pill-err"
                            : cf.severity === "warning"
                              ? "pill-warn"
                              : ""
                        }`}
                        style={{ fontSize: "0.66rem" }}
                      >
                        {cf.severity.toUpperCase()}
                      </span>
                    </div>
                    <span className="helper" style={{ fontSize: "0.75rem" }}>{cf.message}</span>
                    {cf.resolution_hint && (
                      <span className="helper" style={{ fontSize: "0.7rem", opacity: 0.85 }}>
                        Tip: {cf.resolution_hint}
                      </span>
                    )}
                  </div>
                ))}
              </div>
            )}

            {/* Proposed Geometry & Rule Changes */}
            {proposal.geometry_changes.length > 0 && (
              <div style={{ marginTop: 10 }}>
                <strong style={{ fontSize: "0.82rem" }}>Geometry changes ({proposal.geometry_changes.length})</strong>
                <ul style={{ margin: "4px 0 0 18px", padding: 0, fontSize: "0.77rem", lineHeight: 1.45 }}>
                  {proposal.geometry_changes.map((g, i) => (
                    <li key={i}>{g}</li>
                  ))}
                </ul>
              </div>
            )}

            {/* Item-level Cost Delta Table */}
            {(proposal.cost_diff?.cost_changes.length ?? 0) > 0 && (
              <div style={{ marginTop: 10, maxHeight: 160, overflowY: "auto" }}>
                <strong style={{ fontSize: "0.82rem" }}>Itemized quantity &amp; cost changes</strong>
                <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.74rem", marginTop: 4 }}>
                  <thead>
                    <tr style={{ textAlign: "left", borderBottom: "1px solid var(--line)" }}>
                      <th style={{ padding: "4px 6px" }}>Item</th>
                      <th style={{ padding: "4px 6px" }}>Qty Δ</th>
                      <th style={{ padding: "4px 6px", textAlign: "right" }}>Expected Δ</th>
                    </tr>
                  </thead>
                  <tbody>
                    {proposal.cost_diff!.cost_changes.map((cd) => (
                      <tr key={cd.item_key} style={{ borderBottom: "1px solid rgba(0,0,0,0.05)" }}>
                        <td style={{ padding: "4px 6px" }}>{cd.item_key.replace(/_/g, " ")}</td>
                        <td style={{ padding: "4px 6px" }}>
                          {cd.qty_delta > 0 ? "+" : ""}
                          {cd.qty_delta.toFixed(2)} {cd.unit}
                        </td>
                        <td style={{ padding: "4px 6px", textAlign: "right" }}>{fmtDelta(cd.expected_delta)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {/* Footer actions */}
            <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 14 }}>
              <button type="button" className="btn btn-sm" onClick={onDiscard}>
                Discard &amp; keep current
              </button>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={!proposal.can_accept || !proposal.proposed_model || busy}
                onClick={() => void onAccept()}
              >
                {proposal.status === "ready_with_conflicts"
                  ? "Accept changes anyway"
                  : "Accept & apply changes"}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
