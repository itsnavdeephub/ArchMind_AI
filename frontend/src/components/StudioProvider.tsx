"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import {
  API_BASE,
  downloadBlobFromPost,
  isConversationalProposalPrompt,
  type CostEstimateDto,
  type EditOutcomeDto,
  type EditProposalResponseDto,
  type GenerateLayoutsRequestDto,
  type SavedProjectSummary,
  type SolveResponseDto,
  type StudioEditResponse,
  type StudioOptionDto,
  type StudioValidateResponse,
} from "../lib/studioApi";
import { EditProposalModal } from "./EditProposalModal";
import { getOption, STUDIO_OPTIONS, type OptionKey, type StudioModelOption } from "../lib/studioModels";
import { parseRatesCsv, type ImportedRate } from "../lib/takeoff";
import type { BuildingModel } from "../types/building";

export type StyleKey = "warm-modern" | "minimal" | "traditional";
export type ExteriorMaterialKey =
  | "brick"
  | "limestone"
  | "teak"
  | "basalt"
  | "sandstone"
  | "lime_plaster";
export type InteriorFinishKey = "oak" | "linen" | "stone";

export interface ManualQuoteEntry {
  categoryKey: string;
  label: string;
  amount: number;
  currency: string;
  source: string;
  date: string;
}

const STORAGE_PREFIX = "archmind_studio_state_v2_";
const RATES_KEY_PREFIX = "archmind_rates_csv_v1_";

function storageKeyFor(email: string | null): string {
  return `${STORAGE_PREFIX}${(email || "anon").toLowerCase().replace(/[^a-z0-9@._-]/g, "_")}`;
}

function ratesKeyFor(email: string | null): string {
  return `${RATES_KEY_PREFIX}${(email || "anon").toLowerCase().replace(/[^a-z0-9@._-]/g, "_")}`;
}

export interface StudioDesignState {
  optionKey: OptionKey;
  projectName: string;
  locationLabel: string;
  lat: string;
  lon: string;
  tzOffset: string;
  styleKey: StyleKey;
  mustHaves: string[];
  notes: string;
  budgetCapInr: number | null;
  residents: number;
  exteriorMaterial: ExteriorMaterialKey;
  interiorFinish: InteriorFinishKey;
  interiorStyle: string;
  lightingValue: number;
  modelsByOption: Partial<Record<OptionKey, BuildingModel>>;
  isGeneratedSet: boolean;
  activeProjectId: string | null;
}

const DEFAULT_MODELS: Record<OptionKey, BuildingModel> = {
  A: STUDIO_OPTIONS[0].model,
  B: STUDIO_OPTIONS[1].model,
  C: STUDIO_OPTIONS[2].model,
};

const INITIAL_STATE: StudioDesignState = {
  optionKey: "A",
  projectName: "Courtyard House",
  locationLabel: "Ludhiana, Punjab",
  lat: "30.9010",
  lon: "75.8573",
  tzOffset: "5.5",
  styleKey: "warm-modern",
  mustHaves: ["Courtyard", "Step-free entry", "Car parking"],
  notes: "Keep the parents' bedroom on the ground floor.",
  budgetCapInr: null,
  residents: 5,
  exteriorMaterial: "limestone",
  interiorFinish: "oak",
  interiorStyle: "Warm minimal",
  lightingValue: 68,
  modelsByOption: DEFAULT_MODELS,
  isGeneratedSet: false,
  activeProjectId: null,
};

interface StudioContextValue {
  state: StudioDesignState;
  activeOption: StudioModelOption;
  activeModel: BuildingModel;
  availableOptions: OptionKey[];
  savedLabel: string;
  backendStatus: "checking" | "online" | "offline";
  extractorMode: string | null;
  canUndo: boolean;
  canRedo: boolean;
  userInitials: string;
  userEmail: string | null;
  savedProjects: SavedProjectSummary[];
  validationData: StudioValidateResponse | null;
  costEstimate: CostEstimateDto | null;
  ratesCsvText: string | null;
  importedRates: Record<string, ImportedRate>;
  manualQuotes: Record<string, ManualQuoteEntry>;
  lastEditOutcome: EditOutcomeDto | null;
  updateState: (patch: Partial<StudioDesignState>) => void;
  updateActiveModel: (nextModel: BuildingModel, label?: string) => void;
  selectOption: (option: OptionKey) => void;
  undo: () => void;
  redo: () => void;
  resetSessionState: () => void;
  setImportedRates: (rates: Record<string, ImportedRate>) => void;
  upsertManualQuote: (quote: ManualQuoteEntry) => void;
  refreshBackendValidationAndCost: (modelOverride?: BuildingModel) => Promise<void>;
  uploadRatesCsvToBackend: (file: File) => Promise<CostEstimateDto>;
  applyEditCommand: (text: string) => Promise<EditOutcomeDto>;
  proposeConversationalEdit: (text: string, lockedRoomIds?: string[]) => Promise<EditProposalResponseDto>;
  acceptPendingProposal: () => Promise<void>;
  discardPendingProposal: () => void;
  runLayoutSolver: (req: GenerateLayoutsRequestDto) => Promise<SolveResponseDto>;
  saveActiveToProject: () => Promise<{ id: string } | null>;
  loadSavedProjectIntoStudio: (projectId: string) => Promise<void>;
  refreshSavedProjects: () => Promise<void>;
  exportArtifact: (
    kind: "json" | "svg" | "pdf" | "dxf" | "report.pdf",
    floorIndex?: number,
  ) => Promise<string>;
}

const StudioContext = createContext<StudioContextValue | null>(null);

export function StudioProvider({ children }: { children: ReactNode }) {
  const [past, setPast] = useState<StudioDesignState[]>([]);
  const [state, setState] = useState<StudioDesignState>(INITIAL_STATE);
  const [future, setFuture] = useState<StudioDesignState[]>([]);
  const [savedLabel, setSavedLabel] = useState("Checking API…");
  const [backendStatus, setBackendStatus] = useState<"checking" | "online" | "offline">("checking");
  const [extractorMode, setExtractorMode] = useState<string | null>(null);
  const [userInitials, setUserInitials] = useState("AM");
  const [userEmail, setUserEmail] = useState<string | null>(null);
  const [savedProjects, setSavedProjects] = useState<SavedProjectSummary[]>([]);
  const [validationData, setValidationData] = useState<StudioValidateResponse | null>(null);
  const [costEstimate, setCostEstimate] = useState<CostEstimateDto | null>(null);
  const [ratesCsvText, setRatesCsvText] = useState<string | null>(null);
  const [importedRates, setImportedRates] = useState<Record<string, ImportedRate>>({});
  const [manualQuotes, setManualQuotes] = useState<Record<string, ManualQuoteEntry>>({});
  const [lastEditOutcome, setLastEditOutcome] = useState<EditOutcomeDto | null>(null);
  const [pendingProposal, setPendingProposal] = useState<EditProposalResponseDto | null>(null);
  const [proposalBusy, setProposalBusy] = useState(false);
  const [proposalError, setProposalError] = useState<string | null>(null);
  const [storageUserKey, setStorageUserKey] = useState<string>("anon");
  const [hydrated, setHydrated] = useState(false);

  // Clear all private state whenever user logs out or switches accounts (Bug 2 fix).
  const resetSessionState = useCallback(() => {
    setPast([]);
    setFuture([]);
    setState(INITIAL_STATE);
    setSavedProjects([]);
    setManualQuotes({});
    setImportedRates({});
    setRatesCsvText(null);
    setLastEditOutcome(null);
    setPendingProposal(null);
    setProposalError(null);
    setUserEmail(null);
    setUserInitials("AM");
    setStorageUserKey("anon");
    try {
      window.localStorage.removeItem("archmind_studio_state_v1");
      window.localStorage.removeItem(storageKeyFor("anon"));
      window.localStorage.removeItem(ratesKeyFor("anon"));
    } catch {
      /* ignore */
    }
  }, []);

  // Restore studio state scoped by active account key (never leaks across users!).
  useEffect(() => {
    try {
      // Drop legacy unscoped v1 key so old account notes cannot leak to new users.
      window.localStorage.removeItem("archmind_studio_state_v1");
      const raw = window.localStorage.getItem(storageKeyFor(storageUserKey));
      if (raw) {
        const parsed = JSON.parse(raw) as Partial<StudioDesignState>;
        setState((prev) => ({
          ...prev,
          ...parsed,
          modelsByOption:
            parsed.modelsByOption && Object.keys(parsed.modelsByOption).length > 0
              ? parsed.modelsByOption
              : prev.modelsByOption,
        }));
      }
      const savedRates = window.localStorage.getItem(ratesKeyFor(storageUserKey));
      if (savedRates) {
        setRatesCsvText(savedRates);
        setImportedRates(parseRatesCsv(savedRates));
      } else {
        setRatesCsvText(null);
        setImportedRates({});
      }
    } catch {
      /* ignore corrupt storage */
    } finally {
      setHydrated(true);
    }
  }, [storageUserKey]);

  // Persist state & imported CSV rates scoped by user key.
  useEffect(() => {
    if (!hydrated) return;
    try {
      window.localStorage.setItem(storageKeyFor(storageUserKey), JSON.stringify(state));
      if (ratesCsvText) window.localStorage.setItem(ratesKeyFor(storageUserKey), ratesCsvText);
      else window.localStorage.removeItem(ratesKeyFor(storageUserKey));
    } catch {
      /* ignore quota errors */
    }
  }, [state, ratesCsvText, storageUserKey, hydrated]);

  const safeModels = state.modelsByOption ?? DEFAULT_MODELS;
  const availableOptions = useMemo<OptionKey[]>(() => {
    const keys: OptionKey[] = ["A", "B", "C"];
    if (!state.isGeneratedSet) return keys;
    const present = keys.filter((k) => Boolean(safeModels[k]?.floors && safeModels[k]?.plot));
    return present.length > 0 ? present : ["A"];
  }, [safeModels, state.isGeneratedSet]);

  const activeModel =
    safeModels[state.optionKey] ??
    safeModels[availableOptions[0]] ??
    DEFAULT_MODELS.A;
  const activeOption = useMemo<StudioModelOption>(() => {
    const base = getOption(state.optionKey);
    const floorsCount = activeModel?.floors?.length ?? base.model.floors.length;
    const plotW = activeModel?.plot?.width_mm ?? base.model.plot.width_mm;
    const plotD = activeModel?.plot?.depth_mm ?? base.model.plot.depth_mm;
    return {
      ...base,
      model: activeModel,
      subtitle: `${floorsCount} ${floorsCount === 1 ? "storey" : "storeys"} · ${(plotW / 1000).toFixed(1).replace(/\.0$/, "")} × ${(plotD / 1000).toFixed(1).replace(/\.0$/, "")} m`,
    };
  }, [state.optionKey, activeModel]);

  const refreshSavedProjects = useCallback(async () => {
    try {
      const meRes = await fetch(`${API_BASE}/api/auth/me`, { credentials: "include" });
      if (!meRes.ok) {
        if (userEmail !== null || storageUserKey !== "anon") {
          resetSessionState();
        }
        return;
      }
      const meData = await meRes.json();
      const nextEmail = meData.user.email as string;
      const name = (meData.user.display_name || nextEmail || "AM") as string;
      const parts = name.trim().split(/\s+/);
      setUserInitials(
        (parts.length >= 2 ? `${parts[0][0]}${parts[1][0]}` : name.slice(0, 2)).toUpperCase(),
      );
      if (userEmail && userEmail !== nextEmail) {
        // Account changed in same browser — wipe previous account's live state!
        setPast([]);
        setFuture([]);
        setState(INITIAL_STATE);
        setManualQuotes({});
        setLastEditOutcome(null);
        setPendingProposal(null);
      }
      setUserEmail(nextEmail);
      setStorageUserKey(nextEmail.toLowerCase());

      const listRes = await fetch(`${API_BASE}/api/projects`, { credentials: "include" });
      if (listRes.ok) {
        setSavedProjects((await listRes.json()) as SavedProjectSummary[]);
      }
    } catch {
      /* unauthenticated or offline */
    }
  }, [userEmail, storageUserKey, resetSessionState]);

  // Boot: check /api/health, load live canonical fixtures from /api/studio/options, check user auth.
  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const healthRes = await fetch(`${API_BASE}/api/health`);
        if (!healthRes.ok) throw new Error("Health check failed");
        const health = (await healthRes.json()) as { status: string; extractor_mode: string };
        if (!active) return;
        setBackendStatus("online");
        setExtractorMode(health.extractor_mode);
        setSavedLabel("API Live");

        const optRes = await fetch(`${API_BASE}/api/studio/options`);
        if (optRes.ok && active) {
          const data = (await optRes.json()) as { options?: StudioOptionDto[] };
          const nextModels: Record<OptionKey, BuildingModel> = { ...DEFAULT_MODELS };
          for (const item of data.options ?? []) {
            if (
              (item.option === "A" || item.option === "B" || item.option === "C") &&
              item.model?.floors &&
              item.model?.plot
            ) {
              nextModels[item.option] = item.model;
            }
          }
          setState((prev) =>
            prev.activeProjectId || prev.isGeneratedSet
              ? prev
              : { ...prev, modelsByOption: nextModels, isGeneratedSet: false },
          );
        }
        await refreshSavedProjects();
      } catch {
        if (!active) return;
        setBackendStatus("offline");
        setSavedLabel("Local only");
      }
    })();
    return () => {
      active = false;
    };
  }, [refreshSavedProjects]);

  const refreshBackendValidationAndCost = useCallback(
    async (modelOverride?: BuildingModel) => {
      const target = modelOverride ?? activeModel;
      try {
        const [valRes, costRes] = await Promise.all([
          fetch(`${API_BASE}/api/studio/validate`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ model: target }),
          }),
          fetch(`${API_BASE}/api/studio/cost`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              model: target,
              rates_csv_text: ratesCsvText,
            }),
          }),
        ]);
        if (valRes.ok) {
          setValidationData((await valRes.json()) as StudioValidateResponse);
        }
        if (costRes.ok) {
          setCostEstimate((await costRes.json()) as CostEstimateDto);
        }
        setBackendStatus("online");
      } catch {
        setBackendStatus("offline");
      }
    },
    [activeModel, ratesCsvText],
  );

  // Re-evaluate rules & costs automatically whenever the active canonical BuildingModel changes.
  useEffect(() => {
    void refreshBackendValidationAndCost(activeModel);
  }, [activeModel, ratesCsvText, refreshBackendValidationAndCost]);

  const updateState = useCallback((patch: Partial<StudioDesignState>) => {
    setState((prev) => {
      setPast((p) => [...p.slice(-24), prev]);
      setFuture([]);
      return { ...prev, ...patch };
    });
    setSavedLabel("Synced");
  }, []);

  const updateActiveModel = useCallback((nextModel: BuildingModel, label = "Model updated") => {
    if (!nextModel?.floors || !nextModel?.plot) return;
    setState((prev) => {
      setPast((p) => [...p.slice(-24), prev]);
      setFuture([]);
      return {
        ...prev,
        modelsByOption: {
          ...(prev.modelsByOption ?? DEFAULT_MODELS),
          [prev.optionKey]: nextModel,
        },
      };
    });
    setSavedLabel(label);
  }, []);

  const selectOption = useCallback((optionKey: OptionKey) => {
    const opt = getOption(optionKey);
    updateState({
      optionKey,
      projectName: opt.title,
      activeProjectId: null,
    });
  }, [updateState]);

  const undo = useCallback(() => {
    // If editing a saved authenticated project, also roll back the DB version snapshot!
    if (state.activeProjectId && userEmail) {
      fetch(`${API_BASE}/api/projects/${encodeURIComponent(state.activeProjectId)}/undo`, {
        method: "POST",
        credentials: "include",
      })
        .then(async (res) => {
          if (res.ok) {
            const data = (await res.json()) as {
              project: { latest_version: number };
              version: { model: BuildingModel };
            };
            setState((cur) => {
              setFuture((f) => [cur, ...f.slice(0, 24)]);
              return {
                ...cur,
                modelsByOption: {
                  ...(cur.modelsByOption ?? DEFAULT_MODELS),
                  [cur.optionKey]: data.version.model,
                },
              };
            });
            setSavedLabel(`Undid to v${data.project.latest_version}`);
            void refreshSavedProjects();
            return;
          }
          // Fall back to local undo stack if already at v1 in DB.
          setPast((prevPast) => {
            if (prevPast.length === 0) return prevPast;
            const previous = prevPast[prevPast.length - 1];
            setState((cur) => {
              setFuture((f) => [cur, ...f.slice(0, 24)]);
              return previous;
            });
            return prevPast.slice(0, -1);
          });
        })
        .catch(() => {});
      return;
    }

    setPast((prevPast) => {
      if (prevPast.length === 0) return prevPast;
      const previous = prevPast[prevPast.length - 1];
      setState((cur) => {
        setFuture((f) => [cur, ...f.slice(0, 24)]);
        return previous;
      });
      return prevPast.slice(0, -1);
    });
  }, [state.activeProjectId, userEmail, refreshSavedProjects]);

  const redo = useCallback(() => {
    setFuture((prevFuture) => {
      if (prevFuture.length === 0) return prevFuture;
      const next = prevFuture[0];
      setState((cur) => {
        setPast((p) => [...p.slice(-24), cur]);
        return next;
      });
      return prevFuture.slice(1);
    });
  }, []);

  const uploadRatesCsvToBackend = useCallback(
    async (file: File): Promise<CostEstimateDto> => {
      const text = await file.text();
      setRatesCsvText(text);
      setImportedRates(parseRatesCsv(text));

      const form = new FormData();
      form.append("model_json", JSON.stringify(activeModel));
      form.append("file", file);
      const res = await fetch(`${API_BASE}/api/studio/cost/upload-csv`, {
        method: "POST",
        body: form,
      });
      if (!res.ok) {
        const body = await res.text();
        throw new Error(`CSV rate check failed (${res.status}): ${body.slice(0, 180)}`);
      }
      const estimate = (await res.json()) as CostEstimateDto;
      setCostEstimate(estimate);
      setSavedLabel("Rates imported");
      return estimate;
    },
    [activeModel],
  );

  const upsertManualQuote = useCallback((quote: ManualQuoteEntry) => {
    setManualQuotes((prev) => ({ ...prev, [quote.categoryKey]: quote }));
    setSavedLabel("Quote saved");
  }, []);

  const applyEditCommand = useCallback(
    async (editText: string): Promise<EditOutcomeDto> => {
      // If editing a saved authenticated project, persist directly to project version history!
      if (state.activeProjectId && userEmail) {
        const projRes = await fetch(
          `${API_BASE}/api/projects/${encodeURIComponent(state.activeProjectId)}/versions/edit`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            credentials: "include",
            body: JSON.stringify({ edit_text: editText }),
          },
        );
        if (projRes.ok) {
          const projData = (await projRes.json()) as {
            outcome: EditOutcomeDto;
            saved_version: number | null;
          };
          setLastEditOutcome(projData.outcome);
          if (projData.saved_version) {
            const verRes = await fetch(
              `${API_BASE}/api/projects/${encodeURIComponent(state.activeProjectId)}/versions/${projData.saved_version}`,
              { credentials: "include" },
            );
            if (verRes.ok) {
              const ver = (await verRes.json()) as { model: BuildingModel };
              updateActiveModel(ver.model, `Saved v${projData.saved_version}`);
            }
          }
          return projData.outcome;
        }
      }

      const res = await fetch(`${API_BASE}/api/studio/edit`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ model: activeModel, edit_text: editText }),
      });
      if (!res.ok) {
        const body = await res.text();
        throw new Error(`Edit API error (${res.status}): ${body.slice(0, 180)}`);
      }
      const data = (await res.json()) as StudioEditResponse;
      setLastEditOutcome(data.outcome);
      if (data.outcome.status === "applied") {
        updateActiveModel(data.model, "Edit applied");
      }
      return data.outcome;
    },
    [state.activeProjectId, userEmail, activeModel, updateActiveModel],
  );

  const proposeConversationalEdit = useCallback(
    async (text: string, lockedRoomIds: string[] = []): Promise<EditProposalResponseDto> => {
      setProposalBusy(true);
      setProposalError(null);
      try {
        const res = await fetch(`${API_BASE}/api/studio/edit/propose`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            model: activeModel,
            message: text,
            locked_room_ids: lockedRoomIds,
            budget_limit_inr: state.budgetCapInr ?? undefined,
            rates_csv_text: ratesCsvText ?? undefined,
          }),
        });
        if (!res.ok) {
          const body = await res.text();
          throw new Error(`Proposal API error (${res.status}): ${body.slice(0, 180)}`);
        }
        const prop = (await res.json()) as EditProposalResponseDto;
        setPendingProposal(prop);
        return prop;
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Could not reach /api/studio/edit/propose.";
        setProposalError(msg);
        throw err;
      } finally {
        setProposalBusy(false);
      }
    },
    [activeModel, state.budgetCapInr, ratesCsvText],
  );

  const acceptPendingProposal = useCallback(async () => {
    if (!pendingProposal?.proposed_model) return;
    setProposalBusy(true);
    setProposalError(null);
    try {
      const res = await fetch(`${API_BASE}/api/studio/edit/accept`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          proposed_model: pendingProposal.proposed_model,
          summary: pendingProposal.summary,
          original_message: pendingProposal.original_message,
        }),
      });
      if (!res.ok) {
        const body = await res.text();
        throw new Error(`Could not accept proposal (${res.status}): ${body.slice(0, 180)}`);
      }
      const data = (await res.json()) as { model: BuildingModel; version: number };
      // Persist accepted AI edit directly into saved project DB so DB & UI match!
      if (state.activeProjectId && userEmail) {
        const dbRes = await fetch(
          `${API_BASE}/api/projects/${encodeURIComponent(state.activeProjectId)}/versions`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            credentials: "include",
            body: JSON.stringify({
              name: state.projectName,
              model: data.model,
              summary: pendingProposal.summary,
            }),
          },
        );
        if (dbRes.ok) {
          const saved = (await dbRes.json()) as { project: { latest_version: number } };
          updateActiveModel(data.model, `Saved v${saved.project.latest_version}`);
          setPendingProposal(null);
          setSavedLabel(`Saved v${saved.project.latest_version}`);
          await refreshSavedProjects();
          return;
        }
      }
      updateActiveModel(data.model, `Accepted v${data.version}`);
      setPendingProposal(null);
      setSavedLabel(`Applied v${data.version}`);
    } catch (err) {
      setProposalError(err instanceof Error ? err.message : "Could not accept proposal.");
    } finally {
      setProposalBusy(false);
    }
  }, [pendingProposal, state.activeProjectId, state.projectName, userEmail, updateActiveModel, refreshSavedProjects]);

  const discardPendingProposal = useCallback(() => {
    setPendingProposal(null);
    setProposalError(null);
  }, []);

  // Expose helper check on context users via import of isConversationalProposalPrompt
  void isConversationalProposalPrompt;

  const runLayoutSolver = useCallback(
    async (req: GenerateLayoutsRequestDto): Promise<SolveResponseDto> => {
      const res = await fetch(`${API_BASE}/api/studio/generate-layouts`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(req),
      });
      if (!res.ok) {
        const body = await res.text();
        throw new Error(`Solver error (${res.status}): ${body.slice(0, 200)}`);
      }
      const data = (await res.json()) as SolveResponseDto;
      if (data.layouts.length > 0) {
        setState((prev) => {
          setPast((p) => [...p.slice(-24), prev]);
          setFuture([]);
          // NEVER retain sample-house fallbacks inside generated layout slots (Bug 1 fix)!
          const generatedModels: Partial<Record<OptionKey, BuildingModel>> = {};
          const keys: OptionKey[] = ["A", "B", "C"];
          data.layouts.forEach((lay, i) => {
            if (keys[i] && lay.building_model) {
              generatedModels[keys[i]] = lay.building_model;
            }
          });
          return {
            ...prev,
            optionKey: "A",
            projectName: req.project_name || prev.projectName,
            modelsByOption: generatedModels,
            isGeneratedSet: true,
            activeProjectId: null,
          };
        });
        setSavedLabel(`Generated ${data.layouts.length} layout(s)`);
      }
      return data;
    },
    [],
  );

  const saveActiveToProject = useCallback(async (): Promise<{ id: string } | null> => {
    const brief = {
      styleKey: state.styleKey,
      mustHaves: state.mustHaves,
      notes: state.notes,
      budgetCapInr: state.budgetCapInr,
      residents: state.residents,
      locationLabel: state.locationLabel,
      exteriorMaterial: state.exteriorMaterial,
      interiorFinish: state.interiorFinish,
      interiorStyle: state.interiorStyle,
      lightingValue: state.lightingValue,
    };
    // Deduplicate saves: update existing project ID by adding a new version!
    if (state.activeProjectId && userEmail) {
      const updRes = await fetch(
        `${API_BASE}/api/projects/${encodeURIComponent(state.activeProjectId)}/versions`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          credentials: "include",
          body: JSON.stringify({
            name: state.projectName,
            model: activeModel,
            summary: "Saved studio revision",
            brief,
          }),
        },
      );
      if (updRes.status === 401) return null;
      if (updRes.ok) {
        const upd = (await updRes.json()) as { project: { id: string; latest_version: number } };
        setSavedLabel(`Saved v${upd.project.latest_version}`);
        await refreshSavedProjects();
        return { id: upd.project.id };
      }
    }
    const res = await fetch(`${API_BASE}/api/projects`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "include",
      body: JSON.stringify({
        name: state.projectName,
        template_key: getOption(state.optionKey).templateKey,
        custom_model: activeModel,
        latitude_deg: Number.isFinite(Number(state.lat)) ? Number(state.lat) : null,
        longitude_deg: Number.isFinite(Number(state.lon)) ? Number(state.lon) : null,
        share_location_exact: false,
        retain_photos: true,
        brief,
      }),
    });
    if (res.status === 401) return null;
    if (!res.ok) {
      const body = await res.text();
      throw new Error(`Could not save project (${res.status}): ${body.slice(0, 180)}`);
    }
    const created = (await res.json()) as { id: string };
    updateState({ activeProjectId: created.id });
    setSavedLabel("Saved to cloud");
    await refreshSavedProjects();
    return { id: created.id };
  }, [state, activeModel, userEmail, updateState, refreshSavedProjects]);

  const loadSavedProjectIntoStudio = useCallback(async (projectId: string) => {
    const res = await fetch(`${API_BASE}/api/projects/${encodeURIComponent(projectId)}`, {
      credentials: "include",
    });
    if (!res.ok) throw new Error(`Failed to load project (${res.status})`);
    const data = (await res.json()) as {
      project: {
        id: string;
        name: string;
        latest_version: number;
        latitude_deg: number | null;
        longitude_deg: number | null;
        brief?: Partial<StudioDesignState> | null;
      };
      latest: { model: BuildingModel };
    };
    const brief = data.project.brief ?? {};
    setState((prev) => {
      setPast((p) => [...p.slice(-24), prev]);
      setFuture([]);
      return {
        ...prev,
        ...brief,
        projectName: data.project.name,
        activeProjectId: data.project.id,
        lat: data.project.latitude_deg !== null ? String(data.project.latitude_deg) : prev.lat,
        lon: data.project.longitude_deg !== null ? String(data.project.longitude_deg) : prev.lon,
        modelsByOption: {
          ...(prev.modelsByOption ?? DEFAULT_MODELS),
          [prev.optionKey]: data.latest.model,
        },
      };
    });
    setSavedLabel(`Loaded v${data.project.latest_version}`);
  }, []);

  const exportArtifact = useCallback(
    async (
      kind: "json" | "svg" | "pdf" | "dxf" | "report.pdf",
      floorIndex = 0,
    ): Promise<string> => {
      if (kind === "json") {
        const blob = new Blob([JSON.stringify(activeModel, null, 2)], {
          type: "application/json",
        });
        const fname = `${activeModel.project.id}.json`;
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = fname;
        a.click();
        URL.revokeObjectURL(url);
        return fname;
      }
      if (kind === "svg") {
        return downloadBlobFromPost(
          "/api/studio/export/svg",
          { model: activeModel, floor_index: floorIndex },
          `${activeModel.project.id}_f${floorIndex}.svg`,
        );
      }
      if (kind === "pdf") {
        return downloadBlobFromPost(
          "/api/studio/export/pdf",
          { model: activeModel },
          `${activeModel.project.id}_plans.pdf`,
        );
      }
      if (kind === "dxf") {
        return downloadBlobFromPost(
          "/api/studio/export/dxf",
          { model: activeModel },
          `${activeModel.project.id}.dxf`,
        );
      }
      return downloadBlobFromPost(
        "/api/studio/export/report.pdf",
        { model: activeModel, version: 1, review_status: "draft" },
        `${activeModel.project.id}_report.pdf`,
      );
    },
    [activeModel],
  );

  const value = useMemo<StudioContextValue>(
    () => ({
      state,
      activeOption,
      activeModel,
      availableOptions,
      savedLabel,
      backendStatus,
      extractorMode,
      canUndo: past.length > 0,
      canRedo: future.length > 0,
      userInitials,
      userEmail,
      savedProjects,
      validationData,
      costEstimate,
      ratesCsvText,
      importedRates,
      manualQuotes,
      lastEditOutcome,
      updateState,
      updateActiveModel,
      selectOption,
      undo,
      redo,
      resetSessionState,
      setImportedRates,
      upsertManualQuote,
      refreshBackendValidationAndCost,
      uploadRatesCsvToBackend,
      applyEditCommand,
      proposeConversationalEdit,
      acceptPendingProposal,
      discardPendingProposal,
      runLayoutSolver,
      saveActiveToProject,
      loadSavedProjectIntoStudio,
      refreshSavedProjects,
      exportArtifact,
    }),
    [
      state,
      activeOption,
      activeModel,
      availableOptions,
      savedLabel,
      backendStatus,
      extractorMode,
      past.length,
      future.length,
      userInitials,
      userEmail,
      savedProjects,
      validationData,
      costEstimate,
      ratesCsvText,
      importedRates,
      manualQuotes,
      lastEditOutcome,
      updateState,
      updateActiveModel,
      selectOption,
      undo,
      redo,
      resetSessionState,
      upsertManualQuote,
      refreshBackendValidationAndCost,
      uploadRatesCsvToBackend,
      applyEditCommand,
      proposeConversationalEdit,
      acceptPendingProposal,
      discardPendingProposal,
      runLayoutSolver,
      saveActiveToProject,
      loadSavedProjectIntoStudio,
      refreshSavedProjects,
      exportArtifact,
    ],
  );

  return (
    <StudioContext.Provider value={value}>
      {children}
      <EditProposalModal
        proposal={pendingProposal}
        busy={proposalBusy}
        error={proposalError}
        onAccept={acceptPendingProposal}
        onDiscard={discardPendingProposal}
      />
    </StudioContext.Provider>
  );
}

export function useStudio(): StudioContextValue {
  const ctx = useContext(StudioContext);
  if (!ctx) throw new Error("useStudio must be used inside StudioProvider");
  return ctx;
}
