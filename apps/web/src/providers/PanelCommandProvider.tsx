"use client";

import { createContext, useCallback, useContext, useRef, useState, type ReactNode } from "react";

// ─── Types ──────────────────────────────────────────────────────────

export type PanelScreen = "portfolio" | "opportunities" | "symbol";
export type PortfolioSection = "overview" | "health" | "exposure" | "risk" | "findings" | "holdings";
export type OpportunitiesSection = "ideas" | "saved" | "sectors" | "macro";
export type SymbolTab = "thesis" | "valuation" | "quality" | "catalysts";

export type HighlightTarget =
  | { type: "holding_row"; symbols: string[] }
  | { type: "opportunity_card"; symbols: string[] }
  | { type: "section"; id: string };

/** What the user is currently reading on the symbol board — the "what's the
 *  conversation about" bus. A scroll-spy on the board writes it; the chat rail
 *  reads it to tailor quick-chips and ground its answers in the on-screen
 *  section. Null when not on a symbol board. */
export type ActiveResearchContext = {
  symbol: string;
  tab: SymbolTab;
  sectionId: string;
  sectionLabel: string;
};

// ─── Canvas panel types ─────────────────────────────────────────────

/** NL what-if overrides plumbed from the copilot `whatif_valuation` result so
 *  the ValuationPanel can mount with the change PRE-APPLIED (Phase 5). All
 *  optional — absent → the panel behaves exactly as before. */
export type WhatIfOverrides = {
  /** Which scenario the clause reshapes. */
  scenario?: "bear" | "base" | "bull";
  /** Assumption deltas keyed by slider paramKey (revenue_growth_cagr,
   *  margin_y5, wacc_override, terminal_growth, exit_multiple). */
  deltas?: Record<string, number>;
  /** Optional method-weight overrides {dcf, forward_pe, peer, consensus_pt, peg}. */
  weights?: Record<string, number> | null;
  /** Optional scenario-probability overrides {bull, base, bear}. */
  probabilities?: Record<string, number> | null;
  /** Provenance label, e.g. "your what-if: datacenter growth stalls". */
  label?: string;
  /** XE UX Phase B — engine what-if. When `engine` is true, `driverOverrides`
   *  carry ABSOLUTE engine driver targets (growth_y1|growth_2_5|margin|terminal|
   *  wacc) that the Brief's XE driver sliders pre-apply via apply_whatif. `deltas`
   *  is empty for the engine path (the engine has no LA scenario/method space).
   *  Absent/false → the classic LA scenario path is unchanged. */
  engine?: boolean;
  driverOverrides?: Record<string, number> | null;
};

export type CanvasPanel = {
  id: string;
  type: string;
  tool: string;
  data: any;
  symbol?: string;
  title: string;
  minimized: boolean;
  ts: number;
  /** Phase 5 — NL what-if overrides to pre-apply when this panel is a
   *  valuation surface opened from a `whatif_valuation` result. */
  whatif?: WhatIfOverrides;
};

const MAX_CANVAS_PANELS = 8;
const MAX_PINS = 3;

// ─── Command types ──────────────────────────────────────────────────

export type PanelCommand =
  // `amount` (optional) threads a dollar figure to a destination screen — used
  // by the Deploy wedge chat trigger to route into `#deploy` pre-filled with
  // the user's "I have $X" amount. `"deploy"` is accepted as a navigate target
  // (AppLayout's consume effect maps it to the rd-gated Deploy surface).
  | { action: "navigate"; screen: PanelScreen | "deploy"; section?: PortfolioSection | OpportunitiesSection; tab?: SymbolTab; symbol?: string; amount?: number }
  | { action: "highlight"; targets: HighlightTarget[]; durationMs?: number }
  | { action: "scroll_to"; target: { type: "section" | "holding" | "opportunity"; id: string } }
  | { action: "show_result"; tool: string; result: any; symbol?: string }
  | { action: "push_panel"; panel: Omit<CanvasPanel, "minimized" | "ts"> }
  | { action: "remove_panel"; id: string }
  | { action: "minimize_panel"; id: string }
  | { action: "focus_panel"; id: string }
  // Single-focus "working surface" (the conversation-driven whiteboard):
  // focus_artifact promotes one tool result into the right panel as the
  // single thing the conversation is currently about; clear_focus returns
  // the panel to its normal navigated views.
  | { action: "focus_artifact"; panel: Omit<CanvasPanel, "minimized" | "ts"> }
  // Agent-initiated promotion (PR2). Unlike focus_artifact (immediate, user
  // wins), a proposal is *vetoable* — AppLayout honors it only if the user
  // hasn't explicitly opened a symbol board ("don't steal focus").
  | { action: "propose_focus"; panel: Omit<CanvasPanel, "minimized" | "ts"> }
  // Route a chat what-if/compare INTO an already-open brief (instead of a
  // competing canvas): the brief's Valuation section subscribes and pre-applies
  // the overrides into its live editors. The "chat + brief as one whole" path.
  | { action: "apply_whatif"; symbol: string; overrides: WhatIfOverrides }
  // Editor → chat echo (redesign Phase 0): a visual control (slider/dial/chip)
  // dispatches a one-line narration so the conversation log faithfully records
  // gesture-driven changes — the reverse of apply_whatif. "Touching is talking
  // to Dawo." Consumed by the chat rail, which appends it as a Dawo line.
  | { action: "narrate_change"; text: string; symbol?: string }
  // "Reset to Dawo" — clear EVERYTHING (unsaved edits AND the saved model for
  // this session), back to Dawo's published call. The brief's Valuation section
  // subscribes and reverts its editors to Dawo's call. The persisted saved model
  // is NOT deleted — a reload re-rehydrates it.
  | { action: "reset_view"; symbol?: string }
  // "Revert to saved" — drop ONLY the unsaved session edits and return to the
  // user's saved model (when one exists). The brief's Valuation section
  // subscribes and re-seeds its editors from the saved model (clearing the
  // reset-suppression guard so the saved model is allowed back). Distinct from
  // reset_view, which clears the saved model too.
  | { action: "revert_to_saved"; symbol?: string }
  // "Save my model" — persist the user's reworked valuation. The Idea Lab's
  // pinned output dispatches this; the brief's Valuation section subscribes and
  // calls its existing save handler (the reprice/persist logic stays in ONE
  // place — ValuationTab). Mirrors reset_view.
  | { action: "save_view"; symbol?: string }
  // "Run simulation" — fire the REAL server Monte Carlo over the user's edited
  // assumptions (the live pin shows a client-side estimate; this swaps it for the
  // real curve on demand). The Idea Lab's chart button dispatches this; the
  // brief's Valuation section subscribes, calls runMonteCarlo off its live
  // editsRef, and bubbles the result up via onYourViewChange. Carries no payload
  // (ValuationTab reads its own editsRef). Mirrors reset_view.
  | { action: "run_simulation"; symbol?: string }
  | { action: "clear_focus" }
  // Pin strip (PR3) — keep a few artifacts a click away from refocusing.
  | { action: "pin_artifact"; panel: Omit<CanvasPanel, "minimized" | "ts"> }
  | { action: "unpin_artifact"; id: string }
  | { action: "dismiss_active" }
  | { action: "clear_panels" }
  | { action: "clear" };

type PanelCommandContextValue = {
  activeHighlights: HighlightTarget[];
  pinnedResult: { tool: string; result: any; symbol?: string } | null;
  canvasPanels: CanvasPanel[];
  /** The single tool artifact currently promoted to the right panel, or null. */
  focusArtifact: CanvasPanel | null;
  /** Artifacts the user pinned for quick refocus (max MAX_PINS). */
  pinnedArtifacts: CanvasPanel[];
  /** Pending agent promotion awaiting AppLayout's don't-steal-focus check. */
  lastFocusProposal: CanvasPanel | null;
  lastNavigate: (PanelCommand & { action: "navigate" }) | null;
  lastScrollTo: (PanelCommand & { action: "scroll_to" }) | null;
  /** A chat what-if/compare to pre-apply into the open brief's editors, or null. */
  lastApplyWhatif: (PanelCommand & { action: "apply_whatif" }) | null;
  /** A "Reset to Dawo" signal for the brief's Valuation editors, or null. */
  lastResetView: (PanelCommand & { action: "reset_view" }) | null;
  /** A "Revert to saved" signal for the brief's Valuation editors, or null. */
  lastRevertToSaved: (PanelCommand & { action: "revert_to_saved" }) | null;
  /** A "Save my model" signal for the brief's Valuation editors, or null. */
  lastSaveView: (PanelCommand & { action: "save_view" }) | null;
  /** A "Run simulation" signal for the brief's Valuation editors, or null. */
  lastRunSimulation: (PanelCommand & { action: "run_simulation" }) | null;
  /** A one-line gesture narration to append to the chat log, or null. */
  lastNarration: { text: string; symbol?: string; ts: number } | null;
  /** The board section the user is currently reading (scroll-spy), or null. */
  activeContext: ActiveResearchContext | null;
  setActiveContext: (c: ActiveResearchContext | null) => void;
  dispatch: (cmd: PanelCommand) => void;
  isHighlighted: (type: HighlightTarget["type"], key: string) => boolean;
  consumeNavigate: () => void;
  consumeScrollTo: () => void;
  consumeFocusProposal: () => void;
  consumeApplyWhatif: () => void;
  consumeResetView: () => void;
  consumeRevertToSaved: () => void;
  consumeSaveView: () => void;
  consumeRunSimulation: () => void;
  consumeNarration: () => void;
};

const PanelCommandContext = createContext<PanelCommandContextValue>({
  activeHighlights: [],
  pinnedResult: null,
  canvasPanels: [],
  focusArtifact: null,
  pinnedArtifacts: [],
  lastFocusProposal: null,
  lastNavigate: null,
  lastScrollTo: null,
  lastApplyWhatif: null,
  lastResetView: null,
  lastRevertToSaved: null,
  lastSaveView: null,
  lastRunSimulation: null,
  lastNarration: null,
  activeContext: null,
  setActiveContext: () => {},
  dispatch: () => {},
  isHighlighted: () => false,
  consumeNavigate: () => {},
  consumeScrollTo: () => {},
  consumeFocusProposal: () => {},
  consumeApplyWhatif: () => {},
  consumeResetView: () => {},
  consumeRevertToSaved: () => {},
  consumeSaveView: () => {},
  consumeRunSimulation: () => {},
  consumeNarration: () => {},
});

export function usePanelCommand() {
  return useContext(PanelCommandContext);
}

// ─── Provider ───────────────────────────────────────────────────────

const DEFAULT_HIGHLIGHT_MS = 4000;

export function PanelCommandProvider({ children }: { children: ReactNode }) {
  const [activeHighlights, setActiveHighlights] = useState<HighlightTarget[]>([]);
  const [pinnedResult, setPinnedResult] = useState<{ tool: string; result: any; symbol?: string } | null>(null);
  const [canvasPanels, setCanvasPanels] = useState<CanvasPanel[]>([]);
  const [focusArtifact, setFocusArtifact] = useState<CanvasPanel | null>(null);
  const [pinnedArtifacts, setPinnedArtifacts] = useState<CanvasPanel[]>([]);
  const [lastFocusProposal, setLastFocusProposal] = useState<CanvasPanel | null>(null);
  const [lastNavigate, setLastNavigate] = useState<(PanelCommand & { action: "navigate" }) | null>(null);
  const [lastScrollTo, setLastScrollTo] = useState<(PanelCommand & { action: "scroll_to" }) | null>(null);
  const [lastApplyWhatif, setLastApplyWhatif] = useState<(PanelCommand & { action: "apply_whatif" }) | null>(null);
  const [lastResetView, setLastResetView] = useState<(PanelCommand & { action: "reset_view" }) | null>(null);
  const [lastRevertToSaved, setLastRevertToSaved] = useState<(PanelCommand & { action: "revert_to_saved" }) | null>(null);
  const [lastSaveView, setLastSaveView] = useState<(PanelCommand & { action: "save_view" }) | null>(null);
  const [lastRunSimulation, setLastRunSimulation] = useState<(PanelCommand & { action: "run_simulation" }) | null>(null);
  const [lastNarration, setLastNarration] = useState<{ text: string; symbol?: string; ts: number } | null>(null);
  const [activeContext, setActiveContext] = useState<ActiveResearchContext | null>(null);
  const highlightTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const userScrollingRef = useRef(false);
  const scrollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Track user scrolling to avoid hijacking scroll position
  if (typeof window !== "undefined") {
    // Passive listener set once via ref guard
    const scrollListenerRef = useRef(false);
    if (!scrollListenerRef.current) {
      scrollListenerRef.current = true;
      window.addEventListener("scroll", () => {
        userScrollingRef.current = true;
        if (scrollTimerRef.current) clearTimeout(scrollTimerRef.current);
        scrollTimerRef.current = setTimeout(() => { userScrollingRef.current = false; }, 500);
      }, { passive: true, capture: true });
    }
  }

  const dispatch = useCallback((cmd: PanelCommand) => {
    switch (cmd.action) {
      case "navigate":
        setLastNavigate(cmd);
        break;

      case "highlight": {
        if (highlightTimerRef.current) clearTimeout(highlightTimerRef.current);
        setActiveHighlights(cmd.targets);
        highlightTimerRef.current = setTimeout(() => {
          setActiveHighlights([]);
          highlightTimerRef.current = null;
        }, cmd.durationMs ?? DEFAULT_HIGHLIGHT_MS);
        break;
      }

      case "scroll_to":
        if (!userScrollingRef.current) {
          setLastScrollTo(cmd);
        }
        break;

      case "show_result":
        setPinnedResult({ tool: cmd.tool, result: cmd.result, symbol: cmd.symbol });
        break;

      case "push_panel": {
        const newPanel: CanvasPanel = {
          ...cmd.panel,
          minimized: false,
          ts: Date.now(),
        };
        setCanvasPanels(prev => {
          const existing = prev.findIndex(p => p.id === newPanel.id);
          if (existing >= 0) {
            const updated = [...prev];
            updated[existing] = { ...newPanel, minimized: false };
            return updated;
          }
          let next = [newPanel, ...prev];
          // When at capacity, minimize the oldest panel instead of dropping it
          if (next.length > MAX_CANVAS_PANELS) {
            const oldest = next[next.length - 1];
            next[next.length - 1] = { ...oldest, minimized: true };
          }
          return next;
        });
        break;
      }

      case "remove_panel":
        setCanvasPanels(prev => prev.filter(p => p.id !== cmd.id));
        break;

      case "minimize_panel":
        setCanvasPanels(prev =>
          prev.map(p => p.id === cmd.id ? { ...p, minimized: !p.minimized } : p)
        );
        break;

      case "focus_panel":
        setCanvasPanels(prev =>
          prev.map(p => p.id === cmd.id ? { ...p, minimized: false } : p)
        );
        break;

      case "focus_artifact":
        setFocusArtifact({ ...cmd.panel, minimized: false, ts: Date.now() });
        break;

      case "propose_focus":
        setLastFocusProposal({ ...cmd.panel, minimized: false, ts: Date.now() });
        break;

      case "apply_whatif":
        setLastApplyWhatif({ ...cmd });
        break;

      case "reset_view":
        setLastResetView({ ...cmd });
        break;

      case "revert_to_saved":
        setLastRevertToSaved({ ...cmd });
        break;

      case "save_view":
        setLastSaveView({ ...cmd });
        break;

      case "run_simulation":
        setLastRunSimulation({ ...cmd });
        break;

      case "narrate_change":
        setLastNarration({ text: cmd.text, symbol: cmd.symbol, ts: Date.now() });
        break;

      case "clear_focus":
        setFocusArtifact(null);
        break;

      case "pin_artifact": {
        const pinned: CanvasPanel = { ...cmd.panel, minimized: false, ts: Date.now() };
        setPinnedArtifacts(prev => {
          if (prev.some(p => p.id === pinned.id)) return prev; // already pinned
          const next = [...prev, pinned];
          return next.length > MAX_PINS ? next.slice(next.length - MAX_PINS) : next;
        });
        break;
      }

      case "unpin_artifact":
        setPinnedArtifacts(prev => prev.filter(p => p.id !== cmd.id));
        break;

      case "dismiss_active":
        // Move all active (non-minimized) panels to the dock — don't delete them
        setCanvasPanels(prev =>
          prev.map(p => p.minimized ? p : { ...p, minimized: true })
        );
        break;

      case "clear_panels":
        setCanvasPanels([]);
        break;

      case "clear":
        if (highlightTimerRef.current) clearTimeout(highlightTimerRef.current);
        setActiveHighlights([]);
        setPinnedResult(null);
        setCanvasPanels([]);
        setFocusArtifact(null);
        setPinnedArtifacts([]);
        setLastFocusProposal(null);
        setLastNavigate(null);
        setLastScrollTo(null);
        setLastResetView(null);
        setLastRevertToSaved(null);
        setLastSaveView(null);
        setLastRunSimulation(null);
        setLastNarration(null);
        break;
    }
  }, []);

  const isHighlighted = useCallback((type: HighlightTarget["type"], key: string): boolean => {
    for (const h of activeHighlights) {
      if (h.type !== type) continue;
      if (h.type === "holding_row" || h.type === "opportunity_card") {
        if ((h as any).symbols.includes(key)) return true;
      }
      if (h.type === "section") {
        if ((h as any).id === key) return true;
      }
    }
    return false;
  }, [activeHighlights]);

  const consumeNavigate = useCallback(() => setLastNavigate(null), []);
  const consumeScrollTo = useCallback(() => setLastScrollTo(null), []);
  const consumeFocusProposal = useCallback(() => setLastFocusProposal(null), []);
  const consumeApplyWhatif = useCallback(() => setLastApplyWhatif(null), []);
  const consumeResetView = useCallback(() => setLastResetView(null), []);
  const consumeRevertToSaved = useCallback(() => setLastRevertToSaved(null), []);
  const consumeSaveView = useCallback(() => setLastSaveView(null), []);
  const consumeRunSimulation = useCallback(() => setLastRunSimulation(null), []);
  const consumeNarration = useCallback(() => setLastNarration(null), []);

  return (
    <PanelCommandContext.Provider value={{
      activeHighlights,
      pinnedResult,
      canvasPanels,
      focusArtifact,
      pinnedArtifacts,
      lastFocusProposal,
      lastNavigate,
      lastScrollTo,
      lastApplyWhatif,
      lastResetView,
      lastRevertToSaved,
      lastSaveView,
      lastRunSimulation,
      lastNarration,
      activeContext,
      setActiveContext,
      dispatch,
      isHighlighted,
      consumeNavigate,
      consumeScrollTo,
      consumeFocusProposal,
      consumeApplyWhatif,
      consumeResetView,
      consumeRevertToSaved,
      consumeSaveView,
      consumeRunSimulation,
      consumeNarration,
    }}>
      {children}
    </PanelCommandContext.Provider>
  );
}
