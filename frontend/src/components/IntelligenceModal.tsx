"use client";

import type { ArchitecturalEvaluationDto, DimensionReportDto } from "../lib/studioApi";

interface IntelligenceModalProps {
  report: ArchitecturalEvaluationDto | null;
  busy: boolean;
  error: string | null;
  onClose: () => void;
  onRerun: () => void;
}

function statusPillClass(status: DimensionReportDto["status"]): string {
  if (status === "good") return "pill pill-ok";
  if (status === "fail") return "pill pill-err";
  if (status === "warning") return "pill pill-warn";
  return "pill pill-neutral";
}

function barColor(dim: DimensionReportDto): string {
  if (dim.status === "good") return "#123c2d";
  if (dim.status === "warning") return "#b7791f";
  if (dim.status === "fail") return "#9c2b2b";
  return "#bdb5a6";
}

export function IntelligenceModal({
  report,
  busy,
  error,
  onClose,
  onRerun,
}: IntelligenceModalProps) {
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div
        className="modal-card"
        style={{ maxWidth: 820 }}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="card-head">
          <div>
            <span className="eyebrow">Architectural Intelligence Engine</span>
            <h2 className="serif-title" style={{ fontSize: "1.65rem" }}>
              11-dimension livability evaluation
            </h2>
          </div>
          <div style={{ display: "flex", gap: 6 }}>
            <button type="button" className="btn btn-sm" disabled={busy} onClick={onRerun}>
              {busy ? "Evaluating…" : "Re-evaluate"}
            </button>
            <button type="button" className="btn btn-sm" onClick={onClose}>
              Close
            </button>
          </div>
        </div>

        {error && <div className="error-banner">{error}</div>}
        {busy && !report && <div className="helper">Running solar, ventilation, privacy, clearance, stair, accessibility, bylaw, and cost checks…</div>}

        {report && (
          <>
            <div
              className="summary-card"
              style={{
                flexDirection: "row",
                alignItems: "center",
                justifyContent: "space-between",
                flexWrap: "wrap",
                gap: 12,
                background: report.critical_issues.length > 0 ? "#fff7f7" : "var(--surface-muted)",
                borderColor: report.critical_issues.length > 0 ? "#e9baba" : "var(--line)",
              }}
            >
              <div>
                <div className="helper">Overall Livability Score ({report.scored_dimensions} scored · {report.unverified_dimensions} unverified)</div>
                <div style={{ display: "flex", alignItems: "baseline", gap: 10 }}>
                  <span className="budget-hero-num" style={{ margin: 0 }}>
                    {report.overall_score !== null ? `${report.overall_score}/100` : "UNVERIFIED"}
                  </span>
                  <span className={report.overall_score !== null && report.overall_score >= 75 ? "pill pill-ok" : "pill pill-warn"}>
                    Grade {report.overall_grade}
                  </span>
                </div>
              </div>
              {report.critical_issues.length > 0 && (
                <span className="pill pill-err">
                  {report.critical_issues.length} critical issue(s)
                </span>
              )}
            </div>

            {report.critical_issues.length > 0 && (
              <div className="conflict-banner" style={{ background: "var(--err-soft)", borderColor: "var(--err-border)", color: "var(--err)" }}>
                <strong>Critical defects requiring fix</strong>
                <ul>
                  {report.critical_issues.map((msg, i) => (
                    <li key={i}>{msg}</li>
                  ))}
                </ul>
              </div>
            )}

            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(230px, 1fr))", gap: 10 }}>
              {report.dimensions.map((dim) => (
                <div key={dim.key} className="summary-card" style={{ gap: 7 }}>
                  <div className="card-head">
                    <strong style={{ fontSize: "0.86rem" }}>{dim.label}</strong>
                    <span className={statusPillClass(dim.status)}>
                      {dim.score !== null ? `${dim.score}` : dim.status.replace("_", " ").toUpperCase()}
                    </span>
                  </div>
                  <div style={{ height: 6, borderRadius: 999, background: "#e9e3d7", overflow: "hidden" }}>
                    <div
                      style={{
                        height: "100%",
                        width: `${dim.score ?? 0}%`,
                        background: barColor(dim),
                        transition: "width 0.2s ease",
                      }}
                    />
                  </div>
                  <span className="helper" style={{ fontSize: "0.76rem" }}>{dim.summary}</span>
                  {dim.findings.slice(0, 2).map((f, idx) => (
                    <div key={idx} style={{ fontSize: "0.72rem", color: f.severity === "critical" ? "var(--err)" : "var(--ink-secondary)" }}>
                      • <strong>{f.title}:</strong> {f.message}
                    </div>
                  ))}
                </div>
              ))}
            </div>

            {report.recommendations.length > 0 && (
              <div className="summary-card">
                <strong style={{ fontSize: "0.86rem" }}>Top recommendations</strong>
                <ul style={{ margin: "4px 0 0", paddingLeft: 18, fontSize: "0.8rem", color: "var(--ink-secondary)" }}>
                  {report.recommendations.slice(0, 5).map((rec, i) => (
                    <li key={i}>{rec}</li>
                  ))}
                </ul>
              </div>
            )}

            <div className="helper" style={{ borderTop: "1px solid var(--line)", paddingTop: 10, fontSize: "0.72rem" }}>
              {report.disclaimer}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
