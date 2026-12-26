"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import { API_BASE } from "../lib/studioApi";
import { STUDIO_OPTIONS } from "../lib/studioModels";
import {
  ArchMindLogo,
  BriefIcon,
  CampusIcon,
  ChevronDownIcon,
  CloudCheckIcon,
  CostsIcon,
  ExportArrowIcon,
  ExteriorIcon,
  GearIcon,
  InteriorIcon,
  PlanIcon,
  RedoIcon,
  SiteIcon,
  UndoIcon,
} from "./StudioIcons";
import { useStudio } from "./StudioProvider";

export type StudioTab = "brief" | "site" | "plan" | "exterior" | "interior" | "costs" | "masterplan" | "account";

interface StudioShellProps {
  activeTab: StudioTab;
  stageMode?: "padded" | "bleed";
  inspector?: ReactNode;
  activeFloorIndex?: number;
  extraExportItems?: ReactNode;
  projectTitleOverride?: string;
  onSaveOverride?: () => Promise<void> | void;
  onExportOverride?: () => Promise<void> | void;
  children: ReactNode;
}

const NAV_ITEMS: Array<{ tab: StudioTab; label: string; href: string; icon: ReactNode }> = [
  { tab: "brief", label: "Brief", href: "/", icon: <BriefIcon size={20} /> },
  { tab: "site", label: "Site", href: "/site", icon: <SiteIcon size={20} /> },
  { tab: "plan", label: "Plan", href: "/plan", icon: <PlanIcon size={20} /> },
  { tab: "exterior", label: "Exterior", href: "/viewer?tab=exterior", icon: <ExteriorIcon size={20} /> },
  { tab: "interior", label: "Interior", href: "/viewer?tab=interior", icon: <InteriorIcon size={20} /> },
  { tab: "costs", label: "Costs", href: "/costs", icon: <CostsIcon size={20} /> },
  { tab: "masterplan", label: "Campus", href: "/masterplan", icon: <CampusIcon size={20} /> },
];

export function StudioShell({
  activeTab,
  stageMode = "padded",
  inspector,
  activeFloorIndex = 0,
  extraExportItems,
  projectTitleOverride,
  onSaveOverride,
  onExportOverride,
  children,
}: StudioShellProps) {
  const pathname = usePathname();
  const router = useRouter();
  const {
    state,
    savedLabel,
    backendStatus,
    extractorMode,
    canUndo,
    canRedo,
    userInitials,
    userEmail,
    savedProjects,
    availableOptions,
    selectOption,
    undo,
    redo,
    exportArtifact,
    saveActiveToProject,
    loadSavedProjectIntoStudio,
    refreshSavedProjects,
    refreshBackendValidationAndCost,
    resetSessionState,
  } = useStudio();

  const [projectMenuOpen, setProjectMenuOpen] = useState(false);
  const [exportMenuOpen, setExportMenuOpen] = useState(false);
  const [gearMenuOpen, setGearMenuOpen] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [busyExport, setBusyExport] = useState(false);

  const showToast = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast((cur) => (cur === msg ? null : cur)), 3600);
  };

  const closeMenus = () => {
    setProjectMenuOpen(false);
    setExportMenuOpen(false);
    setGearMenuOpen(false);
  };

  const handleExport = async (kind: "json" | "svg" | "pdf" | "dxf" | "report.pdf") => {
    closeMenus();
    setBusyExport(true);
    try {
      const fname = await exportArtifact(kind, activeFloorIndex);
      showToast(`Downloaded ${fname}`);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Export failed.");
    } finally {
      setBusyExport(false);
    }
  };

  const handleSaveCloud = async () => {
    closeMenus();
    if (onSaveOverride) {
      await onSaveOverride();
      return;
    }
    try {
      const saved = await saveActiveToProject();
      if (!saved) {
        showToast("Sign in first to save projects.");
        router.push("/login");
        return;
      }
      showToast("Saved active design to your Projects!");
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Could not save project.");
    }
  };

  const handleLogout = async () => {
    closeMenus();
    await fetch(`${API_BASE}/api/auth/logout`, { method: "POST", credentials: "include" });
    resetSessionState();
    showToast("Signed out and cleared local session.");
    router.push("/login");
  };

  return (
    <div className="studio-shell" onClick={closeMenus}>
      <header className="studio-topbar" onClick={(e) => e.stopPropagation()}>
        <div className="topbar-left">
          <Link href="/" className="studio-brand" onClick={closeMenus}>
            <ArchMindLogo size={28} />
            <span>ArchMind</span>
          </Link>
          <span className="topbar-divider" />
          <div className="breadcrumb-wrap">
            <Link href="/projects" className="breadcrumb-link" onClick={closeMenus}>
              Projects
            </Link>
            <span>/</span>
            <button
              type="button"
              className="breadcrumb-trigger"
              onClick={() => {
                setProjectMenuOpen((v) => !v);
                setExportMenuOpen(false);
                setGearMenuOpen(false);
              }}
              aria-expanded={projectMenuOpen}
            >
              <span>{projectTitleOverride ?? state.projectName}</span>
              <ChevronDownIcon size={15} />
            </button>

            {projectMenuOpen && (
              <div className="popover-menu left" role="menu">
                <div className="popover-label">
                  {state.isGeneratedSet ? "Generated Layouts (Live API)" : "Concept Options (Live API)"}
                </div>
                {STUDIO_OPTIONS.filter((opt) => availableOptions.includes(opt.option)).map((opt) => {
                  const target = state.modelsByOption?.[opt.option] ?? opt.model;
                  return (
                    <button
                      key={opt.option}
                      type="button"
                      className={`popover-item ${state.optionKey === opt.option && !state.activeProjectId ? "active" : ""}`}
                      onClick={() => {
                        selectOption(opt.option);
                        setProjectMenuOpen(false);
                      }}
                    >
                      <span>
                        <strong>{opt.option}</strong> · {target.project.name}
                      </span>
                      <span className="helper">{target.floors.length}F</span>
                    </button>
                  );
                })}
                {savedProjects.length > 0 && (
                  <>
                    <div className="popover-sep" />
                    <div className="popover-label">Your Saved Projects</div>
                    {savedProjects.slice(0, 5).map((p) => (
                      <button
                        key={p.id}
                        type="button"
                        className={`popover-item ${state.activeProjectId === p.id ? "active" : ""}`}
                        onClick={async () => {
                          closeMenus();
                          try {
                            await loadSavedProjectIntoStudio(p.id);
                            showToast(`Loaded "${p.name}" into studio`);
                          } catch (err) {
                            showToast(err instanceof Error ? err.message : "Load failed");
                          }
                        }}
                      >
                        <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                          {p.name}
                        </span>
                        <span className="helper">v{p.latest_version}</span>
                      </button>
                    ))}
                  </>
                )}
                <div className="popover-sep" />
                <button type="button" className="popover-item" onClick={() => void handleSaveCloud()}>
                  <span>Save active design to Projects</span>
                  <span className="helper">+</span>
                </button>
                <Link href="/projects" className="popover-item" onClick={closeMenus}>
                  <span>Manage all projects</span>
                  <span className="helper">→</span>
                </Link>
              </div>
            )}
          </div>
        </div>

        <div className="topbar-right">
          <span
            className="saved-indicator"
            title={
              backendStatus === "online"
                ? `Connected to FastAPI (${extractorMode ?? "rule_based"})`
                : "Backend API offline — run ./deploy/start_local.sh"
            }
            style={{ cursor: "pointer" }}
            onClick={() => void refreshBackendValidationAndCost().then(() => showToast("Re-checked rules & cost from API."))}
          >
            <span
              style={{
                width: 8,
                height: 8,
                borderRadius: 999,
                background:
                  backendStatus === "online"
                    ? "#1f6f4a"
                    : backendStatus === "offline"
                      ? "#a42d2d"
                      : "#9a5b0a",
              }}
            />
            <CloudCheckIcon size={16} />
            <span>{savedLabel}</span>
          </span>
          <button
            type="button"
            className="icon-btn"
            aria-label="Undo"
            title="Undo last change"
            disabled={!canUndo}
            onClick={undo}
          >
            <UndoIcon size={18} />
          </button>
          <button
            type="button"
            className="icon-btn"
            aria-label="Redo"
            title="Redo change"
            disabled={!canRedo}
            onClick={redo}
          >
            <RedoIcon size={18} />
          </button>

          <div className="export-wrap">
            <button
              type="button"
              className="btn-export"
              disabled={busyExport}
              onClick={() => {
                if (onExportOverride) {
                  closeMenus();
                  void onExportOverride();
                  return;
                }
                setExportMenuOpen((v) => !v);
                setProjectMenuOpen(false);
                setGearMenuOpen(false);
              }}
            >
              <span>{busyExport ? "Exporting…" : "Export"}</span>
              <ExportArrowIcon size={16} />
            </button>

            {exportMenuOpen && (
              <div className="popover-menu" role="menu">
                <div className="popover-label">Live Backend Exports</div>
                <button type="button" className="popover-item" onClick={() => void handleExport("report.pdf")}>
                  <span>Full Concept Report (.pdf)</span>
                  <span className="helper">All</span>
                </button>
                <button type="button" className="popover-item" onClick={() => void handleExport("svg")}>
                  <span>Floor Plan (.svg)</span>
                  <span className="helper">F{activeFloorIndex}</span>
                </button>
                <button type="button" className="popover-item" onClick={() => void handleExport("pdf")}>
                  <span>Vector Plan Sheet (.pdf)</span>
                  <span className="helper">A3</span>
                </button>
                <button type="button" className="popover-item" onClick={() => void handleExport("dxf")}>
                  <span>CAD Drawing (.dxf)</span>
                  <span className="helper">R2010</span>
                </button>
                <div className="popover-sep" />
                <button type="button" className="popover-item" onClick={() => void handleExport("json")}>
                  <span>BuildingModel JSON</span>
                  <span className="helper">mm</span>
                </button>
                {extraExportItems}
              </div>
            )}
          </div>

          <Link
            href={userEmail ? "/projects" : "/login"}
            className="avatar-circle"
            title={userEmail ? `Signed in as ${userEmail}` : "Sign in or create account"}
          >
            {userInitials}
          </Link>
        </div>
      </header>

      <div className={`studio-body ${inspector ? "" : "no-inspector"}`}>
        <aside className="studio-rail" aria-label="Workspace navigation" onClick={(e) => e.stopPropagation()}>
          <nav className="rail-nav">
            {NAV_ITEMS.map((item) => {
              const isActive =
                activeTab === item.tab || (item.tab === "brief" && pathname === "/brief");
              return (
                <Link
                  key={item.tab}
                  href={item.href}
                  className={`rail-item ${isActive ? "active" : ""}`}
                  aria-current={isActive ? "page" : undefined}
                >
                  {item.icon}
                  <span>{item.label}</span>
                </Link>
              );
            })}
          </nav>

          <div className="rail-gear-wrap">
            <button
              type="button"
              className={`rail-item ${gearMenuOpen ? "active" : ""}`}
              aria-label="Settings and account"
              onClick={() => {
                setGearMenuOpen((v) => !v);
                setProjectMenuOpen(false);
                setExportMenuOpen(false);
              }}
            >
              <GearIcon size={20} />
            </button>

            {gearMenuOpen && (
              <div className="popover-menu left" style={{ top: "auto", bottom: 48 }}>
                <div className="popover-label">Backend &amp; Account</div>
                <div className="popover-item" style={{ cursor: "default" }}>
                  <span>API Status</span>
                  <span className={`pill ${backendStatus === "online" ? "pill-ok" : "pill-warn"}`}>
                    {backendStatus}
                  </span>
                </div>
                <button
                  type="button"
                  className="popover-item"
                  onClick={() => {
                    closeMenus();
                    void refreshBackendValidationAndCost().then(() =>
                      showToast("Refreshed validation, rules & costs."),
                    );
                  }}
                >
                  <span>Re-run rules &amp; cost</span>
                  <span className="helper">↻</span>
                </button>
                <button type="button" className="popover-item" onClick={() => void handleSaveCloud()}>
                  <span>Save to Projects</span>
                  <span className="helper">+</span>
                </button>
                <Link href="/projects" className="popover-item" onClick={closeMenus}>
                  Saved projects &amp; review
                </Link>
                {userEmail ? (
                  <button type="button" className="popover-item" style={{ color: "var(--err)" }} onClick={() => void handleLogout()}>
                    Log out ({userEmail})
                  </button>
                ) : (
                  <Link href="/login" className="popover-item" onClick={closeMenus}>
                    Sign in / Sign up
                  </Link>
                )}
              </div>
            )}
          </div>
        </aside>

        <main className={`studio-stage ${stageMode}`}>{children}</main>

        {inspector && (
          <aside className="studio-inspector" aria-label="Inspector">
            {inspector}
          </aside>
        )}
      </div>

      {toast && (
        <div
          role="status"
          style={{
            position: "fixed",
            bottom: 20,
            left: "50%",
            transform: "translateX(-50%)",
            background: "#1a221e",
            color: "#ffffff",
            padding: "9px 18px",
            borderRadius: 999,
            fontSize: "0.84rem",
            fontWeight: 500,
            boxShadow: "0 10px 28px rgba(0,0,0,0.22)",
            zIndex: 90,
          }}
        >
          {toast}
        </div>
      )}
    </div>
  );
}
