"use client";

/**
 * ValuationTab — Phase Q (May 2026) redesign.
 *
 * Re-orders the valuation surface so the proof-of-work behind the
 * headline target is visible WITHOUT a click. Previously the
 * `ScenarioAnalysisPanel` (modeling_frame + per_scenario_assumptions +
 * per_scenario_method_prices + reconciliation_insights — the entire
 * "how we got here") lived inside a collapsed `ResearchSection`, so
 * users only saw the headline distribution + three secondary diagnostic
 * charts without the methodology that produced them.
 *
 * New tab rhythm — headline → reasoning → supporting → reference:
 *
 *   1. Headline target — Monte-Carlo distribution OR scenario bars
 *   2. How we got here — modeling frame + per-scenario assumptions
 *      + per-method prices + reconciliation (was collapsed; now top-level)
 *   3. Sensitivities — narrative drivers + ±10% tornado
 *   4. Cross-method check — football field vs sell-side + segment SOTP
 *   5. Alternative lenses — reverse DCF + segment sum-of-parts
 *      (were collapsed alongside methodology; now top-level)
 *   6. Reference metrics — PE fwd / EV/EBITDA / FCF yield / etc.
 */

import React, { useEffect } from "react";
import { ScenarioBars } from "../valuation/ScenarioBars";
import { ScenarioDistribution } from "../valuation/ScenarioDistribution";
import { ReverseDcfCard } from "../valuation/ReverseDcfCard";
import { TornadoChart } from "../valuation/TornadoChart";
import { NarrativeSensitivityChart } from "../valuation/NarrativeSensitivityChart";
import { SotpWaterfall } from "../valuation/SotpWaterfall";
import { FootballFieldChart, type FootballFieldMethod } from "../valuation/FootballFieldChart";
import { KeyMetricsGrid } from "../valuation/KeyMetricsGrid";
import { ConsensusTrendPanel } from "../valuation/ConsensusTrendPanel";
import { ConsensusDispersionCard } from "../valuation/ConsensusDispersionCard";
// 2026-05-15 IA redesign: FinancialsTab folded into Valuation & Quality
// so the methodology (headline + sensitivity + comps) sits next to the
// proof-of-quality (forensic flags + capital allocation + segments).
import { MethodologyFrame } from "../scenarios/MethodologyFrame";
import { ExportableChart } from "@/components/charts/ExportableChart";
import { approachDescription } from "../scenarios/approachHelpers";
import { CoverageFooter } from "../shared/CoverageFooter";
import { TabSectionDivider } from "./TabSectionDivider";
import type { LazySection } from "../useSymbolData";
import { AssumptionSliders } from "@/components/canvas/AssumptionSliders";
import { MethodWeightBar } from "@/components/canvas/MethodWeightBar";
import { ScenarioProbabilityDials } from "@/components/canvas/ScenarioProbabilityDials";
import { ScenarioAssumptionEditor } from "@/components/canvas/ScenarioAssumptionEditor";
import { SensitivityHeatmap } from "@/components/canvas/SensitivityHeatmap";
import { ModelDiffCard } from "@/components/chat/ModelDiffCard";
import { compareAssumptions, type CompareResult, type AssumptionDiff } from "@/lib/client";
import { SLIDERS, seedFromScenarioAssumptions } from "@/components/canvas/assumptionFields";
import type { YourViewSummary } from "../hero/YourViewCard";
import { usePanelCommand, type WhatIfOverrides } from "@/providers/PanelCommandProvider";
import { scrollToSection } from "../SectionRail";
import { useRedesign } from "@/lib/useRedesign";
import { sanePrice } from "@/lib/format";

export type ValuationTabProps = {
  data: any;
  lazyLoad?: (section: LazySection) => void;
  symbol?: string | null;
  onAskDawo?: (prompt: string) => void;
  // When the user arrives via the hero "Adjust the assumptions" CTA, open the
  // interactive editors (method weights / odds dials / sliders) on mount.
  autoExpand?: boolean;
  // Unified workspace — bubble the user's repriced "Your View" up to the hero
  // twin (null when they have no material edits / haven't compared yet).
  onYourViewChange?: (v: YourViewSummary | null) => void;
  // L3 Idea Lab — when true (only meaningful under the redesign flag), render
  // the methodology + editors as a single flat scrolling column WITHOUT the
  // tab's own internal sticky scenario chart. In the Lab the right-hand column
  // owns the live output (ThreeWayCompare + Your-View twin), so the embedded
  // distribution would be redundant. Default false → flag-off byte-identical
  // and the standalone brief Valuation section is unchanged.
  labMode?: boolean;
  // M1 (area-nav valuation-Lab consolidation) — when true (only meaningful
  // under the redesign flag), render the Brief's "How it's valued" as a READ
  // surface: the lede, the methodology FRAME (read-only, no inline editors),
  // the headline distribution + football-field + reference metrics, and an
  // "Open the Idea Lab →" entry. SUPPRESS the editor block (method weights /
  // odds / assumptions / Save / Compare) + the SensitivityExplorer — the Idea
  // Lab is the sole edit surface. Default false → flag-off byte-identical.
  readOnly?: boolean;
  // M1 — the Brief's read-only valuation calls this to open the Idea Lab
  // overlay (the editors live there now). Only wired under `readOnly`.
  onOpenLab?: () => void;
};

/** Round to 2 dp (the reprice rescale keeps cents stable). */
function round2(v: number): number {
  return Math.round(v * 100) / 100;
}

// 2026-05-16 — slimmed back to pure valuation work after promoting a
// dedicated Quality tab (financial trajectory + segments + forensics
// + management execution all moved there). The methodology rhythm here
// is now: methodology → headline → sensitivities → cross-method →
// alternatives → reference metrics. No quality content below.
function SensitivityExplorer({ symbol, data, initiallyOpen }: { symbol: string; data: any; initiallyOpen?: boolean }) {
  const [open, setOpen] = React.useState(initiallyOpen ?? false);
  const research = data?.research || {};
  const scenarios = data?.scenarios || data?.scenario_detail?.per_scenario_assumptions || {};
  const baseAssumptions = scenarios?.base || {};

  // Extract defaults from analyst's base scenario
  const defaults: Record<string, number> = {
    revenue_growth_cagr: baseAssumptions.growth_cagr ?? 0.10,
    margin_y5: baseAssumptions.margin_y5 ?? 0.20,
    wacc: 0.09 + (baseAssumptions.wacc_risk_premium_bps ?? 0) / 10000,
    terminal_growth: baseAssumptions.terminal_growth ?? 0.025,
    exit_multiple: baseAssumptions.forward_pe?.multiple ?? 18,
  };

  const originalPrice = data?.target_base ?? data?.expected_price ?? research?.target_base;

  return (
    <div style={{
      background: open ? "var(--accent-bg, var(--card))" : "var(--card)",
      border: `1px solid ${open ? "var(--accent-border, var(--border))" : "var(--border)"}`,
      borderRadius: 12,
      padding: "14px 16px",
      marginTop: 8,
      transition: "background 0.2s, border-color 0.2s",
    }}>
      <button
        type="button"
        onClick={() => setOpen(p => !p)}
        style={{
          display: "flex",
          alignItems: "center",
          gap: 10,
          width: "100%",
          background: "transparent",
          border: "none",
          cursor: "pointer",
          fontFamily: "inherit",
          padding: 0,
          textAlign: "left",
        }}
      >
        <span style={{ display: "block" }}>
          <span className="rd-display" style={{
            display: "block",
            fontSize: "0.95rem",
            fontWeight: 700,
            color: "var(--text)",
            letterSpacing: "-0.01em",
          }}>
            Play with the valuation
          </span>
          <span style={{
            display: "block",
            fontSize: "0.7rem",
            color: "var(--muted)",
            marginTop: 1,
          }}>
            Drag any assumption — Dawo recomputes the fair value live.
          </span>
        </span>
        <span style={{
          marginLeft: "auto",
          fontSize: "0.78rem",
          fontWeight: 600,
          color: open ? "var(--accent)" : "var(--muted)",
        }}>
          {open ? "▴" : "▾"}
        </span>
      </button>

      {open && (
        <div style={{ marginTop: 12 }}>
          <AssumptionSliders
            symbol={symbol}
            scenario="base"
            defaults={defaults}
            originalPrice={typeof originalPrice === "number" ? originalPrice : undefined}
          />
          <div style={{ marginTop: 12 }}>
            <SensitivityHeatmap symbol={symbol} scenario="base" />
          </div>
        </div>
      )}
    </div>
  );
}

/** A flat, breathable control-stack section for the Idea Lab's `labMode`
 *  layout (Method weights / Scenarios & catalysts / Assumptions / Scenario
 *  odds). A clear labelled header + generous vertical rhythm, full-width body.
 *  Tokens only. */
function LabSection({
  title,
  hint,
  children,
}: {
  title: string;
  hint?: string;
  children: React.ReactNode;
}) {
  return (
    // #3 — title→hint→control spacing tightened (section gap 12→10) so the
    // header sits closer to its control; denser without crowding.
    <section style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
        <span
          className="rd-display rd-sechead"
          style={{ fontSize: "0.95rem", fontWeight: 700, color: "var(--text)", letterSpacing: "-0.01em" }}
        >
          {title}
        </span>
        {hint && <span style={{ fontSize: "0.74rem", color: "var(--muted)", lineHeight: 1.5 }}>{hint}</span>}
      </div>
      {children}
    </section>
  );
}

export function ValuationTab(props: ValuationTabProps) {
  const { data, lazyLoad, symbol, autoExpand, labMode, readOnly, onOpenLab } = props;
  // Redesign: lead with the interactive playground (the scenario distribution /
  // bars), with the methodology framing moved BELOW it as evidence-on-demand.
  const rd = useRedesign();
  // Interactive Valuation Phase 1 — inline editable method weights toggled
  // from the read-only MethodologyFrame's "Adjust →" affordance. Opens on
  // mount when the user arrived via the hero "Adjust the assumptions" CTA.
  const [adjustWeights, setAdjustWeights] = React.useState(autoExpand ?? false);

  // Chat ↔ brief "one whole": a what-if/compare run in chat (while this brief
  // is open) routes its overrides HERE via the command bus instead of spawning
  // a competing canvas. We pre-apply them into the live editors, expand the
  // editor block, and scroll this section into view.
  const { lastApplyWhatif, consumeApplyWhatif, lastResetView, consumeResetView, lastRevertToSaved, consumeRevertToSaved, lastSaveView, consumeSaveView, lastRunSimulation, consumeRunSimulation } = usePanelCommand();
  const [injected, setInjected] = React.useState<WhatIfOverrides | null>(null);
  // "Reset to Dawo" (from the Your-View twin) — editorKey remounts the editor
  // block so it re-seeds at Dawo's defaults; suppressSaved makes that remount
  // ignore the persisted saved model, so reset truly goes back to Dawo's call.
  const [editorKey, setEditorKey] = React.useState(0);
  const [suppressSaved, setSuppressSaved] = React.useState(false);
  // Sticky "reset this session" guard — once the user hits the pin's "Reset to
  // Dawo" on a symbol with a SAVED model, the saved model must NOT re-seed for
  // the rest of the session (no re-rehydrate). Setting `savedEdits` to a sentinel
  // + remounting the editors isn't enough on its own: the saved-edits load effect
  // (or a still-in-flight fetch) can re-run/resolve and refill `editsRef` +
  // `savedEdits`, which re-lights the Your view. This ref blocks that load path
  // entirely. Cleared ONLY when the symbol changes (the load effect resets it),
  // so a full page reload (fresh mount) correctly re-rehydrates the persisted
  // model — exactly the desired behaviour.
  const sessionResetRef = React.useRef(false);
  // "Reset to Dawo" hard guard — after a reset, the remounted editors fire their
  // mount-blends with Dawo-seeded weights/probabilities (MethodWeightBar /
  // ScenarioProbabilityDials call onResult on mount), which re-populate editsRef
  // with Dawo-equal weights+probs and bump the reprice. That repriced expected
  // should map to the Dawo anchor (matches:true → no Your twin), but a non-unit
  // rescale ratio on legacy rows can leave it a hair outside tolerance and
  // re-light a spurious "Your $X≈Dawo" card. This ref forces the unified reprice
  // to hard-null the Your view until the user makes a GENUINE edit (a real
  // assumption/catalyst override, or a weights/odds change away from Dawo).
  // Set by reset_view; cleared the moment a real edit is detected, on revert, or
  // on a symbol change.
  const forceDawoRef = React.useRef(false);
  React.useEffect(() => {
    if (!lastApplyWhatif || !symbol) return;
    if (lastApplyWhatif.symbol?.toUpperCase() !== symbol.toUpperCase()) return;
    setInjected(lastApplyWhatif.overrides || null);
    setAdjustWeights(true);
    consumeApplyWhatif();
    // Let the editor block mount/expand before scrolling it into view.
    requestAnimationFrame(() => scrollToSection("valuation"));
  }, [lastApplyWhatif, symbol, consumeApplyWhatif]);
  // Map the injected what-if into the editors' "applied" props (same shape the
  // canvas ValuationPanel builds from `panel.whatif`). Injected wins over the
  // user's persisted saved edits while a chat what-if is live.
  const injectedApplied =
    injected?.deltas && injected?.scenario && Object.keys(injected.deltas).length > 0
      ? { scenario: injected.scenario, deltas: injected.deltas, label: injected.label }
      : null;

  // "Save my model" — persist the user's reworked valuation (method weights /
  // scenario odds / per-scenario assumptions) to their account; rehydrate the
  // editors on return. Capture is read off each editor's live blend result;
  // assumptions come via ScenarioAssumptionEditor's onAssumptionsChange.
  const [savedEdits, setSavedEdits] = React.useState<{
    found?: boolean;
    method_weights?: Record<string, number> | null;
    probabilities?: Record<string, number> | null;
    assumptions?: Record<string, Record<string, number>> | null;
  } | null>(null);
  const [saveState, setSaveState] = React.useState<"idle" | "saving" | "saved" | "error">("idle");
  // Idea Lab dual-reset — whether a persisted saved model is ACTIVE this session
  // (rehydrated on load or just saved). Cleared by "Reset to Dawo" (which
  // suppresses the saved model for the session); a reload re-rehydrates it.
  // Drives the pin's "Revert to saved" affordance (threaded via onYourViewChange).
  const [savedModelActive, setSavedModelActive] = React.useState(false);
  // The saved model's repriced expected fair value (the Revert target) — captured
  // by repricing the saved payload once on load, so the pin can show it and the
  // "view matches saved" check can compare the live expected against it.
  const [savedExpected, setSavedExpected] = React.useState<number | null>(null);
  const editsRef = React.useRef<{
    method_weights?: Record<string, number>;
    probabilities?: Record<string, number>;
    assumptions?: Record<string, Record<string, number>>;
    // Catalyst layer (Idea Lab unification) — {driver_name: probability 0-1}.
    // NOT persisted via saveValuationEdits (the catalyst overlay is a session
    // overlay on the blend, not a stored model input); kept on editsRef so the
    // unified reprice composes it with weights/odds/assumptions.
    driver_overrides?: Record<string, number>;
  }>({});

  // Edit-version counter — bumped by EVERY capture so the unified labMode
  // reprice effect re-fires (refs don't trigger React effects, and stringifying
  // editsRef each render is unreliable). The single source of "something
  // changed" for the Idea Lab's one pinned reprice.
  const [editsVersion, bumpEdits] = React.useReducer((x: number) => x + 1, 0);

  // ─── Idea Lab "Run simulation" — the REAL on-demand server Monte Carlo ────
  // The live pin shows a client-side ESTIMATE of the user's distribution while
  // they drag (a Gaussian scenario-mixture). The chart "Run simulation" button
  // dispatches `run_simulation` on the bus; we fire runMonteCarlo off the SAME
  // editsRef the live blend uses (so the real curve is consistent with the cards'
  // repriced bear/base/bull) and swap the estimate for the real curve.
  // `atEditsVersion` stamps the editsVersion the sim ran at — when editsVersion
  // advances past it, the sim is STALE (the user edited again) → the pin reverts
  // to the dashed estimate and the button re-enables. Cleared on reset/revert/
  // symbol-change so a stale sim from a prior model never lingers.
  const [userSim, setUserSim] = React.useState<{
    kde: { x: number[]; y: number[] };
    samplesCount: number;
    expected: number | null;
    atEditsVersion: number;
  } | null>(null);
  const [simLoading, setSimLoading] = React.useState(false);
  const [simError, setSimError] = React.useState<string | null>(null);
  // Guards the latest in-flight sim request so a slow earlier request can't
  // overwrite a newer one (mirrors savedExpectedReqRef).
  const simReqRef = React.useRef(0);

  // "Compare to Dawo" — diff the user's edited base-case assumptions against
  // Dawo's base and reprice in-app (same engine as the Excel round-trip, no
  // download). Driven by the base overrides captured from the editor below.
  const [cmpOverrides, setCmpOverrides] = React.useState<Record<string, number>>({});
  const [cmpDiff, setCmpDiff] = React.useState<CompareResult | null>(null);
  const [comparing, setComparing] = React.useState(false);
  const runCompare = React.useCallback(async () => {
    if (!symbol || symbol === "???" || comparing) return;
    setComparing(true);
    try {
      setCmpDiff(await compareAssumptions(symbol, cmpOverrides));
    } catch {
      setCmpDiff(null);
    } finally {
      setComparing(false);
    }
  }, [symbol, comparing, cmpOverrides]);

  // ─── Idea Lab (labMode) — the ONE unified live reprice ───────────────────
  // Every edit layer (method weights · scenario odds · per-scenario assumptions
  // · catalyst odds) is captured onto `editsRef` and bumps `editsVersion`. This
  // effect debounces a SINGLE blendValuation(mode:"reassume") off the FULL
  // editsRef so the backend composes weights + odds + assumptions and adds the
  // catalyst EV delta — one composed `display_expected_price` + per-scenario
  // `display_price`. The result is shaped into the SAME `cmpDiff` (CompareResult)
  // the downstream onYourViewChange flow already consumes, with the repriced
  // ladder (bear/base/bull) attached. Anchored at stress_summary.expected_price
  // via the backend's persisted-price ratio (no edits → matches:true → Your ==
  // Dawo). Gated to `rd && labMode` so the non-lab manual Compare path + the
  // read-only Brief valuation stay byte-identical.
  React.useEffect(() => {
    if (!(rd && labMode)) return;
    if (!symbol || symbol === "???") return;
    const e = editsRef.current;
    const hasWeights = !!(e.method_weights && Object.keys(e.method_weights).length);
    const hasProbs = !!(e.probabilities && Object.keys(e.probabilities).length);
    const hasAssumptions = !!(e.assumptions && Object.keys(e.assumptions).length);
    const hasDrivers = !!(e.driver_overrides && Object.keys(e.driver_overrides).length);
    if (!hasWeights && !hasProbs && !hasAssumptions && !hasDrivers) {
      setCmpDiff(null); // back to no-edit → drop the Your-View twin
      return;
    }
    // "Reset to Dawo" hard guard — after a reset, the remounted editors re-emit
    // Dawo-seeded weights/odds onto editsRef. Until the user makes a GENUINE
    // edit, force the Your view to null so Reset truly lands (and STAYS) on the
    // Dawo placeholder. The first real edit clears the guard and reprices.
    if (forceDawoRef.current) {
      if (!editsAreGenuine()) {
        setCmpDiff(null);
        return;
      }
      forceDawoRef.current = false; // a genuine edit after reset → resume normal reprice
    }
    // Build the reassume scenarios payload from the captured per-scenario
    // assumption overrides (only the scenarios the user actually edited).
    const scenarios: Record<string, { assumption_overrides: Record<string, number> }> = {};
    if (e.assumptions) {
      for (const scen of ["bear", "base", "bull"] as const) {
        const ov = e.assumptions[scen];
        if (ov && Object.keys(ov).length) scenarios[scen] = { assumption_overrides: ov };
      }
    }
    let cancelled = false;
    const t = setTimeout(() => {
      (async () => {
        try {
          const { blendValuation } = await import("@/lib/client");
          const r = await blendValuation(symbol, {
            mode: "reassume",
            methodWeights: hasWeights ? e.method_weights : undefined,
            probabilities: hasProbs ? e.probabilities : undefined,
            scenarios: Object.keys(scenarios).length ? scenarios : undefined,
            driverOverrides: hasDrivers ? e.driver_overrides : undefined,
          });
          if (cancelled) return;
          if (r?.ok === false) return; // keep last good diff on a soft failure
          const rawExp = r.display_expected_price ?? null;
          const anchor = expectedPriceRef.current;        // published Dawo headline
          const baseline = blendBaselineRef.current;       // no-edit blend baseline
          // Rescale the repriced expected onto the DISPLAYED Dawo anchor so a
          // no-edit reprice lands EXACTLY on the published headline (matches:true)
          // and every edit's delta reads against the number the user sees. When
          // the baseline isn't loaded (or is degenerate) the ratio is 1.0.
          const ratio =
            typeof anchor === "number" && typeof baseline === "number" && baseline > 0
              ? anchor / baseline
              : 1.0;
          const exp = rawExp != null ? round2(rawExp * ratio) : null;
          const ps = r.per_scenario || {};
          // matches = the repriced expected is (within rounding noise) the
          // displayed Dawo anchor → no material edit → drop the Your twin. A
          // small relative tolerance (0.1% of the anchor, ≥1¢) absorbs the
          // rescale/round float noise without swallowing a real edit.
          const matchTol = anchor != null ? Math.max(0.01, Math.abs(anchor) * 0.001) : 0.01;
          setCmpDiff({
            ok: true,
            symbol,
            matches: anchor != null && exp != null ? Math.abs(exp - anchor) < matchTol : false,
            analyst_expected: anchor,
            new_expected: exp,
            diffs: buildDiffsFromEdits(),
            // Repriced ladder for the Your card's bear/base/bull rail. Null for
            // scenarios the user didn't move (driver-only edits) → the Your card
            // falls back to Dawo's ladder + the moved expected.
            your_bear: ps.bear?.display_price ?? null,
            your_base: ps.base?.display_price ?? null,
            your_bull: ps.bull?.display_price ?? null,
          } as CompareResult);
        } catch { /* keep last diff */ }
      })();
    }, 420);
    return () => { cancelled = true; clearTimeout(t); };
    // editsVersion (not the ref) is the dependency — every capture bumps it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rd, labMode, symbol, editsVersion]);

  React.useEffect(() => {
    setSuppressSaved(false); // new symbol → drop any prior reset-suppression
    sessionResetRef.current = false; // new symbol → a fresh session, rehydration allowed again
    setSavedModelActive(false); // new symbol → no saved model active until it (re)loads
    setSavedExpected(null);
    if (!symbol || symbol === "???") { setSavedEdits(null); editsRef.current = {}; return; }
    let cancelled = false;
    (async () => {
      try {
        const { getValuationEdits } = await import("@/lib/client");
        const e = await getValuationEdits(symbol);
        if (cancelled || sessionResetRef.current) return; // session was reset → never re-seed the saved model
        if (e?.found) {
          setSavedEdits(e);
          setSavedModelActive(true); // a persisted saved model is active this session
          editsRef.current = {
            method_weights: e.method_weights ?? undefined,
            probabilities: e.probabilities ?? undefined,
            assumptions: e.assumptions ?? undefined,
          };
          // Idea Lab — a loaded saved model should light the pin on open, so
          // fire the unified reprice off the rehydrated editsRef. (Non-lab uses
          // the separate compareAssumptions rehydrate below; harmless there.)
          bumpEdits();
        } else {
          setSavedEdits(null);
          editsRef.current = {};
        }
      } catch { /* no saved edits — fine */ }
    })();
    return () => { cancelled = true; };
  }, [symbol]);

  // Idea Lab dual-reset — reprice the saved-model payload once to record its
  // expected fair value (the "Revert to saved" target). Anchored onto the
  // displayed Dawo headline by the same ratio the live reprice uses, so the
  // saved expected here byte-matches what the pin renders for the saved model.
  // Re-runs whenever a saved model (re)loads or is re-saved (savedEdits.found).
  const savedExpectedReqRef = React.useRef(0);
  React.useEffect(() => {
    if (!(rd && labMode) || !symbol || symbol === "???") return;
    const sav = savedEdits;
    if (!sav?.found) { setSavedExpected(null); return; }
    const myId = ++savedExpectedReqRef.current;
    let cancelled = false;
    (async () => {
      try {
        const { blendValuation } = await import("@/lib/client");
        const scenarios: Record<string, { assumption_overrides: Record<string, number> }> = {};
        if (sav.assumptions) {
          for (const scen of ["bear", "base", "bull"] as const) {
            const ov = sav.assumptions[scen];
            if (ov && Object.keys(ov).length) scenarios[scen] = { assumption_overrides: ov };
          }
        }
        const r = await blendValuation(symbol, {
          mode: "reassume",
          methodWeights: sav.method_weights ?? undefined,
          probabilities: sav.probabilities ?? undefined,
          scenarios: Object.keys(scenarios).length ? scenarios : undefined,
        });
        if (cancelled || myId !== savedExpectedReqRef.current) return;
        const rawExp = r?.display_expected_price ?? null;
        const anchor = expectedPriceRef.current;
        const baseline = blendBaselineRef.current;
        const ratio =
          typeof anchor === "number" && typeof baseline === "number" && baseline > 0
            ? anchor / baseline
            : 1.0;
        setSavedExpected(rawExp != null ? round2(rawExp * ratio) : null);
      } catch { /* leave savedExpected null — Revert still works (re-seeds editsRef) */ }
    })();
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rd, labMode, symbol, savedEdits]);

  const touchEdits = React.useCallback(() => setSaveState((s) => (s === "saved" ? "idle" : s)), []);
  const captureWeights = React.useCallback((r: any) => {
    if (r?.weights_used) { editsRef.current.method_weights = r.weights_used; touchEdits(); bumpEdits(); }
  }, [touchEdits]);
  const captureProbs = React.useCallback((r: any) => {
    if (r?.probability_weights) { editsRef.current.probabilities = r.probability_weights; touchEdits(); bumpEdits(); }
  }, [touchEdits]);
  const captureAssumptions = React.useCallback((ov: Record<string, Record<string, number>>) => {
    editsRef.current.assumptions = ov && Object.keys(ov).length ? ov : undefined;
    setCmpOverrides(ov?.base ?? {});   // base case drives the non-lab "Compare to Dawo"
    setCmpDiff(null);                  // edited assumptions → stale diff cleared
    touchEdits();
    bumpEdits();
  }, [touchEdits]);
  // Catalyst layer (Idea Lab unification) — the named-driver likelihood map from
  // NarrativeSensitivityChart (only-changed odds). Writes editsRef so the
  // unified reprice composes it on top of the blend; empty → cleared.
  const captureDriverOverrides = React.useCallback((ov: Record<string, number>) => {
    editsRef.current.driver_overrides = ov && Object.keys(ov).length ? ov : undefined;
    touchEdits();
    bumpEdits();
  }, [touchEdits]);

  // Anchor + Dawo-seed refs for the unified labMode reprice. The reprice effect
  // is declared ABOVE the data derivations (it only needs `editsRef`), so these
  // refs bridge the values it reads (anchor expected price + Dawo's base-case
  // assumption seeds) without a TDZ on the later consts. Populated by an effect
  // once the derivations run; read inside the debounced reprice + buildDiffs.
  const expectedPriceRef = React.useRef<number | null>(null);
  const baselineSeedsRef = React.useRef<Record<string, number> | null>(null);
  // Dawo's canonical method weights + scenario odds, so the reprice can tell a
  // GENUINE user edit apart from the editors' Dawo-seeded mount-emits (which
  // re-populate editsRef with weights/probs EQUAL to Dawo after a remount). Used
  // by `editsAreGenuine()` to keep "Reset to Dawo" landing on the placeholder.
  const dawoWeightsRef = React.useRef<Record<string, number> | null>(null);
  const dawoProbsRef = React.useRef<Record<string, number> | null>(null);

  // Whether editsRef holds a REAL departure from Dawo (vs only Dawo-equal
  // weights/odds re-emitted by remounted editors). True if: any per-scenario
  // assumption override, any catalyst driver override, OR weights/odds that
  // differ from Dawo's canonical vectors beyond a tiny tolerance. Drives the
  // post-reset hard-null guard (forceDawoRef) so a no-edit reset shows the Dawo
  // placeholder and STAYS there.
  const editsAreGenuine = React.useCallback((): boolean => {
    const e = editsRef.current;
    if (e.assumptions && Object.keys(e.assumptions).length) return true;
    if (e.driver_overrides && Object.keys(e.driver_overrides).length) return true;
    const diffMap = (
      cur: Record<string, number> | undefined,
      dawo: Record<string, number> | null,
    ): boolean => {
      if (!cur || !Object.keys(cur).length) return false;
      if (!dawo) return true; // can't prove it equals Dawo → treat as genuine
      for (const k of Object.keys(cur)) {
        if (Math.abs((cur[k] ?? 0) - (dawo[k] ?? 0)) > 1e-4) return true;
      }
      return false;
    };
    if (diffMap(e.method_weights, dawoWeightsRef.current)) return true;
    if (diffMap(e.probabilities, dawoProbsRef.current)) return true;
    return false;
  }, []);

  // buildDiffsFromEdits — blendValuation (unlike compareAssumptions) doesn't
  // return per-assumption diffs, so reconstruct the "why you differ" table from
  // the captured base-case assumption overrides vs Dawo's seed values. Keyed by
  // the shared SLIDERS contract (paramKey ↔ slider key ↔ label) so the labels +
  // %-formatting match the editor. Catalyst-odds + weight/probability layers are
  // summarized by the pin readout, not this table.
  const buildDiffsFromEdits = React.useCallback((): AssumptionDiff[] => {
    const e = editsRef.current;
    const baseOv = e.assumptions?.base;
    const seeds = baselineSeedsRef.current;
    if (!baseOv || !seeds) return [];
    const out: AssumptionDiff[] = [];
    for (const sl of SLIDERS) {
      const yourVal = baseOv[sl.paramKey];
      if (yourVal == null || !Number.isFinite(yourVal)) continue;
      const dawoVal = seeds[sl.key];
      if (dawoVal == null) continue;
      if (Math.abs(yourVal - dawoVal) < 1e-9) continue;
      out.push({
        key: sl.paramKey,
        label: sl.label,
        analyst_value: dawoVal,
        your_value: yourVal,
        is_pct: sl.paramKey !== "exit_multiple",
        direction: yourVal > dawoVal ? "higher" : "lower",
      });
    }
    return out;
  }, []);
  const handleSaveModel = React.useCallback(async () => {
    if (!symbol || symbol === "???") return;
    setSaveState("saving");
    try {
      const { saveValuationEdits } = await import("@/lib/client");
      // Persist only the stored model inputs — the catalyst `driver_overrides`
      // is a session overlay on the blend, not a saved input.
      await saveValuationEdits(symbol, {
        assumptions: editsRef.current.assumptions,
        method_weights: editsRef.current.method_weights,
        probabilities: editsRef.current.probabilities,
      });
      setSaveState("saved");
      // A just-saved model un-suppresses the saved seed + refreshes savedEdits,
      // so re-opening "Adjust" after a Reset → edit → Save shows the user's saved
      // numbers (not Dawo defaults). Without this, suppressSaved stays true for
      // the rest of the symbol session and the editors keep seeding Dawo's call.
      setSuppressSaved(false);
      sessionResetRef.current = false; // a fresh save un-suppresses the saved model for the session
      setSavedModelActive(true);       // a saved model is now active → pin can offer "Revert to saved"
      setSavedEdits({
        found: true,
        method_weights: editsRef.current.method_weights ?? null,
        probabilities: editsRef.current.probabilities ?? null,
        assumptions: editsRef.current.assumptions ?? null,
      });
    } catch { setSaveState("error"); }
  }, [symbol]);

  // Unified workspace — bubble "Your View" to the hero twin. Driven by the
  // Compare-to-Dawo result (the user's repriced model). Null when no material
  // edit, so the twin only appears once the user has made the call their own.
  const onYourViewChange = props.onYourViewChange;
  React.useEffect(() => {
    if (!onYourViewChange) return;
    if (cmpDiff && cmpDiff.ok !== false && cmpDiff.new_expected != null && !cmpDiff.matches) {
      // "view matches saved" — the live expected equals the saved model's
      // expected (within rounding noise) → the user has NO unsaved edits on top
      // of the saved model, so the pin hides "Revert to saved". A small relative
      // tolerance absorbs the rescale/round float noise (same basis as matchTol).
      const liveExp = cmpDiff.new_expected;
      const viewMatchesSaved =
        savedModelActive && savedExpected != null && liveExp != null
          ? Math.abs(liveExp - savedExpected) < Math.max(0.01, Math.abs(savedExpected) * 0.001)
          : false;
      // Effective scenario probabilities used in THIS repriced blend — the
      // user's edited odds (captured onto editsRef) when present, else Dawo's
      // baseline (stress_summary weights → scenario weights). Normalized so the
      // pin's mixture weights sum to 1. Threaded so the Idea Lab pin can weight
      // its client-side "Your view (est.)" overlay. Falls back to the pin's
      // 0.25/0.5/0.25 only if every channel is missing.
      const effectiveProbabilities = (() => {
        const edited = editsRef.current.probabilities;
        const raw =
          edited && Object.keys(edited).length
            ? { bear: edited.bear, base: edited.base, bull: edited.bull }
            : {
                bear: probs?.bear ?? scenarios?.bear?.weight,
                base: probs?.base ?? scenarios?.base?.weight,
                bull: probs?.bull ?? scenarios?.bull?.weight,
              };
        const b = Number(raw.bear), m = Number(raw.base), u = Number(raw.bull);
        const total = (Number.isFinite(b) ? b : 0) + (Number.isFinite(m) ? m : 0) + (Number.isFinite(u) ? u : 0);
        if (!(total > 0)) return undefined;
        return { bear: b / total, base: m / total, bull: u / total };
      })();
      // Idea Lab "Run simulation" — the real on-demand Monte Carlo. STALE once
      // the user edited past the version the sim ran at (editsVersion advanced),
      // so the pin reverts to the dashed estimate + re-enables the button.
      const simStale = !!userSim && userSim.atEditsVersion !== editsVersion;
      onYourViewChange({
        expected: cmpDiff.new_expected ?? null,
        dawoExpected: cmpDiff.analyst_expected ?? null,
        changed: cmpDiff.diffs ?? [],
        hasEdits: true,
        saved: saveState === "saved" || !!savedEdits?.found,
        saveState,
        userSim: userSim
          ? {
              kde: userSim.kde,
              samplesCount: userSim.samplesCount,
              expected: userSim.expected,
              stale: simStale,
            }
          : null,
        simLoading,
        // Repriced ladder (Idea Lab unified blend) — null on the non-lab
        // compareAssumptions path (which doesn't return per-scenario prices),
        // so the Your card falls back to Dawo's ladder there too.
        bear: cmpDiff.your_bear ?? null,
        base: cmpDiff.your_base ?? null,
        bull: cmpDiff.your_bull ?? null,
        // Idea Lab dual-reset — thread the saved-model state to the pin so it can
        // offer "Revert to saved" (active model + unsaved edits) alongside
        // "Reset to Dawo".
        savedModelActive,
        savedExpected,
        viewMatchesSaved,
        probabilities: effectiveProbabilities,
      });
    } else {
      onYourViewChange(null);
    }
  }, [cmpDiff, saveState, savedEdits, savedModelActive, savedExpected, onYourViewChange, userSim, simLoading, editsVersion]);

  // (Editor→chat narration removed — repricing a slider no longer posts a chat
  // message; it cluttered the conversation. The reprice already shows live in
  // the editors' readouts + the hero "Your view" twin.)

  // Rehydrate Your View on reload: when saved edits load with base assumptions,
  // reprice once so the hero twin reflects the user's persisted model. In the
  // Idea Lab (labMode) the unified blend effect already reprices off the
  // rehydrated editsRef (the savedEdits-load effect bumps editsVersion), so skip
  // this compareAssumptions path there to avoid a competing cmpDiff write.
  const rehydratedRef = React.useRef(false);
  React.useEffect(() => {
    if (rd && labMode) return;
    if (rehydratedRef.current || !symbol || symbol === "???") return;
    const base = savedEdits?.assumptions?.base;
    if (savedEdits?.found && base && Object.keys(base).length) {
      rehydratedRef.current = true;
      setCmpOverrides(base);
      (async () => {
        try { setCmpDiff(await compareAssumptions(symbol, base)); } catch { /* ignore */ }
      })();
    }
  }, [savedEdits, symbol, rd, labMode]);

  // "Reset to Dawo" from the Your-View twin / Idea Lab pin — clear the session
  // compare + edits, remount the editors at Dawo's defaults (ignoring any saved
  // model), and drop the twin (cmpDiff=null → the onYourViewChange effect bubbles
  // null). When a SAVED model is rehydrated, clearing `editsRef`/`cmpDiff` alone
  // isn't enough: the remounted editors would re-seed off `savedEdits` and the
  // savedEdits-load `bumpEdits()` (or a still-in-flight fetch) could refill the
  // session → the Your view re-rehydrates a moment after Reset. So the Reset has
  // to STICK for the rest of the session:
  //   • `sessionResetRef = true` — the sticky guard: the saved-edits load effect
  //     refuses to re-seed `editsRef`/`savedEdits` while it's set (cleared only on
  //     a symbol change). This is what stops the re-rehydrate.
  //   • `savedEdits = {found:false}` — a sentinel, NOT null: editors seed Dawo
  //     (suppressSaved) AND there's no "null → re-fetch" trigger.
  //   • `rehydratedRef.current = true` — keep the non-lab compareAssumptions
  //     rehydrate guard CLOSED so it can't re-fire this session either.
  // The persisted row is untouched (no save/delete) — a full page reload mounts
  // fresh, clears the guard on the `[symbol]` load, and re-rehydrates the model.
  React.useEffect(() => {
    if (!lastResetView || !symbol) return;
    if (lastResetView.symbol && lastResetView.symbol.toUpperCase() !== symbol.toUpperCase()) return;
    sessionResetRef.current = true; // sticky: block any saved-model re-seed for the rest of this session
    forceDawoRef.current = true;    // hard guard: ignore the editors' Dawo-seeded mount-emits until a real edit
    setCmpDiff(null);
    setCmpOverrides({});
    setInjected(null);
    setSavedEdits({ found: false }); // sentinel (not null) → editors seed Dawo, no re-fetch trigger
    setSavedModelActive(false);      // the saved model is suppressed for the session → no "Revert to saved"
    setSavedExpected(null);
    rehydratedRef.current = true;    // keep the non-lab rehydrate guard CLOSED (don't re-fire this session)
    editsRef.current = {};
    bumpEdits();
    setSuppressSaved(true);
    setEditorKey((k) => k + 1);
    consumeResetView();
  }, [lastResetView, symbol, consumeResetView]);

  // "Revert to saved" from the Idea Lab pin — drop ONLY the unsaved session edits
  // and return to the user's saved model (the inverse of Reset to Dawo, which
  // clears the saved model too). Re-seed editsRef from the in-memory savedEdits
  // payload, CLEAR the reset-suppression guards so the saved model is allowed
  // back, remount the editors at the saved numbers, and reprice. Only meaningful
  // while a saved model is active (the pin only shows the button then).
  React.useEffect(() => {
    if (!lastRevertToSaved || !symbol) return;
    if (lastRevertToSaved.symbol && lastRevertToSaved.symbol.toUpperCase() !== symbol.toUpperCase()) return;
    consumeRevertToSaved();
    const sav = savedEdits;
    if (!sav?.found) return; // nothing to revert to
    // Drop the reset/suppression guards so the saved model re-seeds the editors.
    sessionResetRef.current = false;
    forceDawoRef.current = false;
    setSuppressSaved(false);
    setInjected(null);          // a stale chat what-if must not override the saved seed
    setCmpDiff(null);           // cleared; the reprice below relights the saved view
    rehydratedRef.current = false;
    // Re-seed editsRef from the saved payload (drops any unsaved driver/edit layer).
    editsRef.current = {
      method_weights: sav.method_weights ?? undefined,
      probabilities: sav.probabilities ?? undefined,
      assumptions: sav.assumptions ?? undefined,
    };
    setSavedModelActive(true);
    bumpEdits();                // fire the unified reprice off the rehydrated editsRef
    setEditorKey((k) => k + 1); // remount editors so they re-seed from savedOverrides
  }, [lastRevertToSaved, symbol, consumeRevertToSaved, savedEdits]);

  // "Save my model" from the Idea Lab's pinned output — mirrors reset_view. The
  // pin's Save button dispatches `save_view`; we run the SAME handleSaveModel
  // that the inline button used to (reprice/persist logic stays in one place,
  // off the live `editsRef`). The saved state bubbles up via onYourViewChange.
  React.useEffect(() => {
    if (!lastSaveView || !symbol) return;
    if (lastSaveView.symbol && lastSaveView.symbol.toUpperCase() !== symbol.toUpperCase()) return;
    consumeSaveView();
    void handleSaveModel();
  }, [lastSaveView, symbol, consumeSaveView, handleSaveModel]);

  // "Run simulation" from the Idea Lab pin — fire the REAL server Monte Carlo
  // over the user's edited assumptions (the live overlay is just a client-side
  // estimate). Reads the SAME editsRef payload the live blendValuation uses, so
  // the real distribution is consistent with the cards' repriced bear/base/bull.
  // On success, stamp the sim at the CURRENT editsVersion (stale tracking); on
  // failure, set simError but leave any prior userSim. Only fires when there are
  // genuine edits (the pin only shows the button then, but guard anyway).
  const handleRunSimulation = React.useCallback(async () => {
    if (!symbol || symbol === "???") return;
    const e = editsRef.current;
    const hasWeights = !!(e.method_weights && Object.keys(e.method_weights).length);
    const hasProbs = !!(e.probabilities && Object.keys(e.probabilities).length);
    const hasAssumptions = !!(e.assumptions && Object.keys(e.assumptions).length);
    const hasDrivers = !!(e.driver_overrides && Object.keys(e.driver_overrides).length);
    if (!hasWeights && !hasProbs && !hasAssumptions && !hasDrivers) return;
    // Stamp the version we're simulating BEFORE the await, so a concurrent edit
    // during the request marks the result stale on arrival (atEditsVersion < live).
    const atVersion = editsVersion;
    const myId = ++simReqRef.current;
    setSimLoading(true);
    setSimError(null);
    try {
      const { runMonteCarlo } = await import("@/lib/client");
      const scenarios: Record<string, { assumption_overrides: Record<string, number> }> = {};
      if (e.assumptions) {
        for (const scen of ["bear", "base", "bull"] as const) {
          const ov = e.assumptions[scen];
          if (ov && Object.keys(ov).length) scenarios[scen] = { assumption_overrides: ov };
        }
      }
      const res = await runMonteCarlo(symbol, {
        methodWeights: hasWeights ? e.method_weights : undefined,
        probabilities: hasProbs ? e.probabilities : undefined,
        scenarios: Object.keys(scenarios).length ? scenarios : undefined,
        driverOverrides: hasDrivers ? e.driver_overrides : undefined,
      });
      if (myId !== simReqRef.current) return; // a newer sim superseded this one
      if (res?.ok && res.distribution?.kde) {
        setUserSim({
          kde: res.distribution.kde,
          samplesCount: res.distribution.samples_count,
          expected: res.expected_price ?? res.distribution.mean ?? null,
          atEditsVersion: atVersion,
        });
      } else {
        setSimError(res?.reason || res?.error || "Simulation unavailable.");
      }
    } catch {
      if (myId === simReqRef.current) setSimError("Couldn't run the simulation — try again.");
    } finally {
      if (myId === simReqRef.current) setSimLoading(false);
    }
  }, [symbol, editsVersion]);

  React.useEffect(() => {
    if (!lastRunSimulation || !symbol) return;
    if (lastRunSimulation.symbol && lastRunSimulation.symbol.toUpperCase() !== symbol.toUpperCase()) return;
    consumeRunSimulation();
    void handleRunSimulation();
  }, [lastRunSimulation, symbol, consumeRunSimulation, handleRunSimulation]);

  // Clear the on-demand sim when the model is reset or reverted to the saved
  // model (a stale sim from a prior model must not linger as a solid curve). The
  // reset_view / revert_to_saved handlers above set cmpDiff/editsRef; mirror them
  // here off the same bus signals so userSim drops in lockstep.
  React.useEffect(() => {
    if (!lastResetView) return;
    setUserSim(null);
    setSimError(null);
  }, [lastResetView]);
  React.useEffect(() => {
    if (!lastRevertToSaved) return;
    setUserSim(null);
    setSimError(null);
  }, [lastRevertToSaved]);
  // Symbol change — drop any sim (the [symbol] load effect resets the rest).
  React.useEffect(() => {
    setUserSim(null);
    setSimError(null);
    setSimLoading(false);
  }, [symbol]);

  const research = data?.research || {};
  const ck = research?.checklist_json || data?.checklist_json || {};
  const scenarios = data?.scenarios || {};
  const price: number | null =
    research?.price_snapshot?.price ?? data?.price_snapshot?.price ?? null;

  // Phase 7.7f — when the Phase 7.5+ scenario_detail is present,
  // `data.scenarios` is frequently empty (the blended prices live on
  // `scenario_detail.per_scenario_blended_prices` instead). Fall through
  // so the probability-weighted-outcomes chart has data to render
  // whenever the scenario analysis panel does. Otherwise ScenarioBars
  // degrades to a DataGapBand — and users would wonder why the sibling
  // ScenarioAnalysisPanel has prices and ScenarioBars doesn't.
  const scenarioDetailBlended = data?.scenario_detail?.per_scenario_blended_prices || null;
  const bullPrice = scenarios?.bull?.price ?? scenarioDetailBlended?.bull ?? null;
  const basePrice = scenarios?.base?.price ?? scenarioDetailBlended?.base ?? null;
  // Floor/ceiling guard: `stress_summary.min_price` can degrade to a scale-broken
  // ~$0–15 band (AMD bug) and compress the strip; sanePrice nulls it vs spot.
  const bearPrice =
    sanePrice(
      scenarios?.bear?.price ??
        scenarioDetailBlended?.bear ??
        ck?.stress_summary?.min_price ??
        null,
      price,
    );

  // Expected price + probabilities from stress_summary (same scale guard).
  const stressSummary = ck?.stress_summary || null;
  const expectedPrice = sanePrice(stressSummary?.expected_price ?? null, price);
  const probs = stressSummary?.probability_weights;

  // ── PUBLISHED Dawo headline (the reprice/readout anchor) ──────────────────
  // The number the user sees as "Dawo's fair value" everywhere (Brief hero, Lab
  // pin, the "Dawo $X" readout) is `target_range.expected` — the probability-
  // weighted blend of the bear/base/bull rail — falling back to the DCF base
  // case on legacy rows. This is DISTINCT from `stress_summary.expected_price`
  // (the intermediate run_scenario_stress figure above), which diverges from the
  // published blend (e.g. NVDA $340 vs $315, AAPL a sub-bear $130). The unified
  // labMode reprice anchors `cmpDiff.analyst_expected` HERE so the readout's
  // "Dawo $X" and the Your-vs-Dawo delta match the Brief's Dawo card exactly.
  // (Mirrors SymbolHero/IdeaLab's `headlineTarget = expectedPrice ?? targetBase`
  // EXACTLY — same base-case fallback cascade — so the readout's "Dawo $X"
  // byte-matches the Lab's Dawo card headline on legacy rows too.)
  const tr: any = data?.target_range || research?.target_range || null;
  const scenariosRaw = data?.scenarios || ck?.scenarios || {};
  const dawoTargetBase: number | null =
    scenariosRaw?.base?.price ?? tr?.target_base ?? ck?.target_base ?? basePrice ?? null;
  const dawoHeadline: number | null =
    tr?.expected ?? ck?.expected_price ?? dawoTargetBase ?? null;

  // Football field methods — collect what's available.
  // The "Dawo target range" row was removed: target_range.target_low/high
  // is the BLENDED outcome of bull/base/bear scenarios, so it produces
  // identical bars to the "Bull/bear scenarios" row. The blended bull/bear
  // range IS the Dawo target; showing both misled users into thinking
  // they were independent methods.
  const methods: FootballFieldMethod[] = [];

  // Each method as its own bar. This chart exists to show where methods
  // disagree, and it was being handed a single aggregate span — the bear-to-bull
  // range of a number that was itself a weighted blend of DCF + Forward P/E +
  // consensus + peer. That hid exactly what the chart is for: on the audited
  // MSFT run the DCF and the forward multiple sat 44% apart, and one bar could
  // not say so.
  const byMethod: any[] = ck?.valuation_by_method?.methods ?? [];
  const METHOD_NAMES: Record<string, string> = {
    dcf: "DCF",
    forward_pe: "Forward P/E",
    peer: "Peer multiples",
    segment_sotp: "Sum of the parts",
    peg: "Growth-adjusted P/E",
    reverse_dcf: "Reverse DCF",
  };
  for (const m of byMethod) {
    // `consensus_pt` is the Street, already drawn as its own bar below.
    if (!m || m.family === "consensus_pt") continue;
    const bs = m.by_scenario || {};
    const pts = [bs.bear, bs.base, bs.bull].filter(
      (v: any) => typeof v === "number" && Number.isFinite(v) && v > 0
    ) as number[];
    if (!pts.length) continue;
    methods.push({
      name: m.label || METHOD_NAMES[m.family] || m.family,
      low: Math.min(...pts),
      high: Math.max(...pts),
      confidence: m.track_record?.measured ? "high" : "medium",
    });
  }

  // Legacy rows carry no per-method breakdown; fall back to the single span.
  if (!methods.length && typeof bullPrice === "number" && typeof bearPrice === "number") {
    methods.push({
      name: "Dawo range (bull–bear)",
      low: bearPrice,
      high: bullPrice,
      confidence: "high",
    });
  }
  if (typeof ck?.sell_side_pt_low === "number" && typeof ck?.sell_side_pt_high === "number") {
    methods.push({
      name: "Sell-side consensus",
      low: ck.sell_side_pt_low,
      high: ck.sell_side_pt_high,
      confidence: ck?.sell_side_dispersion < 0.4 ? "high" : "medium",
    });
  }
  const segModelImplied = ck?.segment_model?.implied_price;
  if (typeof segModelImplied === "number" && typeof price === "number") {
    // render segment SOTP as a narrow band centered on implied with ±10%
    methods.push({
      name: "Segment sum-of-parts",
      low: segModelImplied * 0.9,
      high: segModelImplied * 1.1,
      confidence: "medium",
    });
  }

  // Key metrics from signals / valuation blocks
  const valuation = ck?.valuation || {};
  const valMetrics = ck?.valuation_metrics || {};

  // 2026-05-15 IA redesign — `scenarioDetail` is now owned by the
  // Scenarios tab's walkthrough; this tab no longer renders the
  // ScenarioAnalysisPanel (modeling frame + per-scenario assumptions +
  // per-method prices) to avoid duplicating that content with the new
  // ScenarioCard expandable per-scenario view.
  const scenarioDetail = data?.scenario_detail || null;

  // Keep the unified-reprice anchor + Dawo's base-case seeds fresh in refs so
  // the (earlier-declared) labMode reprice effect + buildDiffsFromEdits can read
  // them without a TDZ on these consts. Anchor = the PUBLISHED Dawo headline
  // (`dawoHeadline`, the Brief's number), NOT stress_summary.expected_price, so
  // the readout's "Dawo $X" and the Your-vs-Dawo delta match the Brief exactly.
  React.useEffect(() => {
    expectedPriceRef.current = typeof dawoHeadline === "number" ? dawoHeadline : null;
    baselineSeedsRef.current = seedFromScenarioAssumptions(
      scenarioDetail?.per_scenario_assumptions?.base,
    );
    // Dawo's NORMALIZED method weights + scenario odds (sum→1), mirroring the
    // editors' canonical() so `editsAreGenuine()` can compare the editors'
    // Dawo-seeded mount-emits to these and recognise them as "not a real edit".
    const normalize = (obj: Record<string, number> | null | undefined): Record<string, number> | null => {
      if (!obj) return null;
      let total = 0;
      for (const k of Object.keys(obj)) {
        const v = Number(obj[k]);
        if (Number.isFinite(v) && v > 0) total += v;
      }
      if (total <= 0) return null;
      const out: Record<string, number> = {};
      for (const k of Object.keys(obj)) {
        const v = Number(obj[k]);
        out[k] = Number.isFinite(v) && v > 0 ? v / total : 0;
      }
      return out;
    };
    dawoWeightsRef.current = normalize(
      scenarioDetail?.modeling_frame?.valuation_method_weights as Record<string, number> | undefined,
    );
    dawoProbsRef.current = normalize({
      bull: probs?.bull ?? scenarios?.bull?.weight ?? 0,
      base: probs?.base ?? scenarios?.base?.weight ?? 0,
      bear: probs?.bear ?? scenarios?.bear?.weight ?? 0,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dawoHeadline, scenarioDetail, probs, scenarios]);

  // No-edit blend baseline — the backend's `display_expected_price` with NO
  // overrides is the canonical Dawo blend the reprice is relative to. For the
  // primary case it equals the published headline exactly (NVDA $315.30 both);
  // on legacy rows where `target_range.expected` is null the published headline
  // is the base case while the blend rolls up slightly differently, so we
  // rescale the repriced expected by (publishedHeadline / blendBaseline) → a
  // no-edit reprice maps EXACTLY onto the displayed Dawo (matches:true) and
  // every edit's delta reads against the number the user sees. Fetched once per
  // symbol (labMode only); null until loaded → no rescale (ratio 1.0).
  const blendBaselineRef = React.useRef<number | null>(null);
  React.useEffect(() => {
    blendBaselineRef.current = null;
    if (!(rd && labMode) || !symbol || symbol === "???") return;
    let cancelled = false;
    (async () => {
      try {
        const { blendValuation } = await import("@/lib/client");
        const r = await blendValuation(symbol, { mode: "reassume" });
        if (cancelled) return;
        const b = r?.display_expected_price;
        blendBaselineRef.current = typeof b === "number" ? b : null;
      } catch { /* no baseline → reprice stays unscaled (ratio 1.0) */ }
    })();
    return () => { cancelled = true; };
  }, [rd, labMode, symbol]);

  // Phase L follow-up — ThreeViewsPanel removed from the Valuation tab.
  // The Dawo / Consensus / Street upside%s + targets it surfaced were
  // already shown on the always-visible TargetStrip directly above the
  // tab content (in SymbolHero), making the rings pure duplication and
  // taking ~280px above the fold for nothing.

  // Macro-group conditional flags. Each group's divider renders only
  // when its group has at least one panel that will produce visible
  // content — avoids orphan dividers on legacy / ETF rows.
  const hasHeadline =
    typeof bullPrice === "number" ||
    typeof basePrice === "number" ||
    typeof bearPrice === "number";
  const hasNarrativeDrivers =
    Array.isArray(scenarioDetail?.narrative_sensitivity) &&
    scenarioDetail.narrative_sensitivity.length > 0;
  const hasSensitivities = hasNarrativeDrivers || !!ck?.sensitivity_analysis;
  const hasCrossCheck = methods.length >= 1;
  const hasModelingFrame = !!scenarioDetail;
  const hasAlternativeLenses = !!ck?.reverse_dcf || !!ck?.segment_model;
  const hasKeyMetrics =
    !!valuation || !!valMetrics || !!research?.price_snapshot;

  // 2026-05-15 — Methodology section restored at top of Valuation tab.
  // This carries the LA's modeling frame (business model, primary value
  // drivers, method weights, method limits, modeling rationale) that
  // was previously inside ScenarioAnalysisPanel. The retired panel left
  // a gap; mounting MethodologyFrame here re-instates the "how do we
  // value this company?" context that the Thesis tab's compact
  // MethodologySummary links to via "Full methodology →".
  const triadSource: string | null =
    ck?.canonical_targets?.source || ck?.triad_source || null;
  const approachText = approachDescription(triadSource, !!expectedPrice);

  // ─── Headline target (the interactive playground centerpiece) ─────────
  // The probability-weighted bull/base/bear picture IS the valuation answer.
  // Prefer the Monte Carlo density chart when present; fall back to discrete
  // bull/base/bear bars. Held in a const so the redesign can render it ABOVE
  // the methodology (playground-first); flag-off keeps it in its original slot.
  const headlineBlock = hasHeadline ? (
    <ExportableChart filename={`${symbol || "valuation"}-valuation`}>
      {data?.price_distribution ? (
        <ScenarioDistribution
          distribution={data.price_distribution}
          currentPrice={price}
          bullPrice={bullPrice}
          basePrice={basePrice}
          bearPrice={bearPrice}
        />
      ) : (
        <ScenarioBars
          bullPrice={bullPrice}
          basePrice={basePrice}
          bearPrice={bearPrice}
          bullProb={probs?.bull ?? scenarios?.bull?.weight ?? null}
          baseProb={probs?.base ?? scenarios?.base?.weight ?? null}
          bearProb={probs?.bear ?? scenarios?.bear?.weight ?? null}
          currentPrice={price}
          expectedPrice={expectedPrice}
          bullTrigger={scenarios?.bull?.trigger}
          baseTrigger={scenarios?.base?.trigger}
          bearTrigger={scenarios?.bear?.trigger}
        />
      )}
    </ExportableChart>
  ) : null;

  // The Lab's verdict-first claim (rd only): the blended fair value + upside,
  // rendered above the grid where the playground (left) sits beside the live
  // scenario figure (right).
  const headlineStatNode = (() => {
    // Use the PUBLISHED Dawo headline (`dawoHeadline` = tr.expected ?? ck.expected_price
    // ?? base) so this "Blended fair value" matches the Call's DawoCallCard + the Brief
    // hero — NOT `expectedPrice` (= stress_summary.expected_price), the intermediate
    // stress figure that diverges (NVDA $340 vs the published $315).
    const blended = tr?.expected ?? ck?.expected_price ?? null;
    const headline =
      typeof dawoHeadline === "number" ? dawoHeadline : typeof basePrice === "number" ? basePrice : null;
    if (headline == null || typeof price !== "number" || price <= 0) return null;
    const up = ((headline - price) / price) * 100;
    const good = up >= 0;
    return (
      <div
        className="rd-pane rd-motion"
        style={{ display: "flex", alignItems: "baseline", gap: 14, flexWrap: "wrap", padding: "13px 16px" }}
      >
        <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
          <span
            className="rd-sechead"
            style={{ fontSize: "0.62rem", fontWeight: 700, letterSpacing: "0.06em", textTransform: "uppercase", color: "var(--muted)" }}
          >
            {blended != null ? "Blended fair value" : "Base-case fair value"}
          </span>
          <span
            className="rd-display rd-num"
            style={{ fontSize: "1.55rem", fontWeight: 700, color: "var(--text)", letterSpacing: "-0.01em" }}
          >
            ${headline.toFixed(2)}
          </span>
        </div>
        <span className="rd-num" style={{ fontSize: "0.95rem", fontWeight: 600, color: good ? "var(--tone-good)" : "var(--tone-bad)" }}>
          {good ? "+" : ""}{up.toFixed(0)}%
          <span style={{ color: "var(--muted)", fontWeight: 400 }}> vs ${price.toFixed(2)} now</span>
        </span>
      </div>
    );
  })();

  const valuationLede = (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <p style={{ fontSize: "0.95rem", lineHeight: 1.6, color: "var(--text)", margin: 0 }}>
        {approachText ||
          "We blend several valuation methods, then weight each by how well it fits this company — the headline fair value is the probability-weighted result."}
      </p>
      {/* Pointer to the methodology that follows. The "make it your own /
          reprices live" invitation lives once, in the "Build your own view"
          card (openLabEntry) below the frame — not duplicated here. */}
      <p style={{ fontSize: "0.8rem", lineHeight: 1.6, color: "var(--muted)", margin: 0 }}>
        Below: the full methodology, the sensitivities and the cross-method checks behind that number.
      </p>
    </div>
  );

  // M1 — "Open the Idea Lab →" entry shown in the Brief's read-only valuation
  // (the editors moved to the Lab). Rendered just below the read-only frame.
  const openLabEntry = readOnly && onOpenLab ? (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        gap: 12,
        flexWrap: "wrap",
        padding: "13px 16px",
        background: "var(--accent-bg, var(--card2))",
        border: "1px solid var(--accent-border, var(--border))",
        borderRadius: 10,
      }}
    >
      <div style={{ minWidth: 0, flex: "1 1 220px" }}>
        <div className="rd-display" style={{ fontSize: "0.92rem", fontWeight: 700, color: "var(--text)", letterSpacing: "-0.01em" }}>
          Build your own view
        </div>
        <div style={{ fontSize: "0.74rem", color: "var(--muted)", marginTop: 2, lineHeight: 1.5 }}>
          Drag the method weights, scenario odds and assumptions — the fair value reprices live.
        </div>
      </div>
      <button
        type="button"
        onClick={onOpenLab}
        title="Open Your View — the interactive valuation playground"
        style={{
          display: "inline-flex", alignItems: "center", gap: 6, flexShrink: 0,
          background: "var(--accent)", color: "#fff",
          border: "1px solid var(--accent)", borderRadius: 8,
          padding: "7px 14px", fontSize: "0.82rem", fontWeight: 600,
          cursor: "pointer", fontFamily: "inherit",
        }}
      >
        Open Your View
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"><line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/></svg>
      </button>
    </div>
  ) : null;

  // Methodology + the always-visible playground, extracted so it can sit in the
  // Lab's scrolling LEFT column (rd) or render flat (flag-off) without dupes.
  // M1 — under `readOnly` (the Brief), the editor block + inline "Adjust"
  // affordance are suppressed; the frame renders pure-read with an "Open the
  // Idea Lab →" entry beneath it (the Lab is the sole edit surface).
  const methodologyAndPlayground = scenarioDetail?.modeling_frame ? (
    <>
      <TabSectionDivider label="Methodology" />
      <MethodologyFrame
        frame={scenarioDetail.modeling_frame}
        approachDescription={approachText}
        onAdjustWeights={readOnly ? undefined : (rd ? undefined : (symbol ? () => setAdjustWeights((p) => !p) : undefined))}
        adjusting={readOnly ? false : (rd ? true : adjustWeights)}
      />
      {openLabEntry}
      {!readOnly && (rd || adjustWeights) && symbol && scenarioDetail.modeling_frame.valuation_method_weights && (
        <div
          key={editorKey}
          style={{
            padding: rd ? "12px 18px 14px" : "4px 18px 14px",
            background: "var(--card)",
            border: "1px solid var(--border)",
            borderRadius: 10,
            marginTop: rd ? 4 : -12,
          }}
        >
          {rd && (
            <div style={{ marginBottom: 10 }}>
              <span className="rd-sechead" style={{ fontSize: "0.72rem", fontWeight: 700, letterSpacing: "0.03em", color: "var(--text-2)" }}>
                Play with the valuation — drag any assumption; the chart beside this reprices
              </span>
            </div>
          )}
          <MethodWeightBar
            symbol={symbol}
            analystWeights={
              scenarioDetail.modeling_frame.valuation_method_weights as Record<string, number>
            }
            methodLimits={scenarioDetail.modeling_frame.method_limits}
            variant="inline"
            appliedWeights={injected?.weights ?? (suppressSaved ? undefined : savedEdits?.method_weights) ?? undefined}
            onResult={captureWeights}
          />
          <ScenarioProbabilityDials
            symbol={symbol}
            analystProbabilities={{
              bull: probs?.bull ?? scenarios?.bull?.weight ?? null,
              base: probs?.base ?? scenarios?.base?.weight ?? null,
              bear: probs?.bear ?? scenarios?.bear?.weight ?? null,
            }}
            variant="inline"
            appliedProbabilities={injected?.probabilities ?? (suppressSaved ? undefined : savedEdits?.probabilities) ?? undefined}
            onResult={captureProbs}
          />
          <ScenarioAssumptionEditor
            symbol={symbol}
            perScenarioAssumptions={scenarioDetail.per_scenario_assumptions}
            variant="inline"
            appliedOverrides={injectedApplied ?? undefined}
            savedOverrides={suppressSaved ? undefined : (savedEdits?.assumptions ?? undefined)}
            onAssumptionsChange={captureAssumptions}
          />

          <div style={{ display: "flex", alignItems: "center", gap: 10, marginTop: 14, paddingTop: 12, borderTop: "1px solid var(--border-soft, var(--border))" }}>
            <button
              type="button"
              onClick={handleSaveModel}
              disabled={saveState === "saving"}
              style={{
                fontSize: "0.74rem", fontWeight: 600,
                color: saveState === "saved" ? "var(--tone-good)" : "var(--accent)",
                background: "var(--accent-bg, var(--card2))",
                border: `1px solid ${saveState === "saved" ? "var(--tone-good-border, var(--border))" : "var(--accent-border, var(--border))"}`,
                borderRadius: 7, padding: "5px 12px",
                cursor: saveState === "saving" ? "default" : "pointer",
                opacity: saveState === "saving" ? 0.6 : 1, fontFamily: "inherit",
              }}
            >
              {saveState === "saving" ? "Saving…" : saveState === "saved" ? "✓ Saved" : "Save my model"}
            </button>
            {Object.keys(cmpOverrides).length > 0 && (
              <button
                type="button"
                onClick={runCompare}
                disabled={comparing}
                title="Diff your edited assumptions against Dawo's base case and reprice — no spreadsheet needed"
                style={{
                  fontSize: "0.74rem", fontWeight: 600,
                  color: "var(--accent)",
                  background: "var(--accent-bg, var(--card2))",
                  border: "1px solid var(--accent-border, var(--border))",
                  borderRadius: 7, padding: "5px 12px",
                  cursor: comparing ? "default" : "pointer",
                  opacity: comparing ? 0.6 : 1, fontFamily: "inherit",
                }}
              >
                {comparing ? "Comparing…" : "Compare to Dawo"}
              </button>
            )}
            <span style={{ fontSize: "0.68rem", color: "var(--muted)" }}>
              {saveState === "error"
                ? "Couldn't save — try again."
                : savedEdits?.found
                  ? "Your saved model is loaded — it reopens with your numbers."
                  : "Keeps your weights, odds & assumptions on your account."}
            </span>
          </div>
          {cmpDiff && (
            <div style={{ marginTop: 12 }}>
              <ModelDiffCard result={cmpDiff} />
            </div>
          )}
        </div>
      )}
    </>
  ) : null;

  // ─── Idea Lab (labMode) — the FLAT control stack ─────────────────────────
  // The mockup's breathable, full-width labelled sections in funnel order:
  //   Method weights → Scenarios & catalysts → Assumptions → Scenario odds.
  // It reuses the SAME editors + capture callbacks + seeding as the bundled
  // editor block above (so the reprice/Compare flow is identical), just laid
  // out as separate sections. The Frame (read) is rendered by IdeaLab ABOVE
  // this; Save/Reset moved to IdeaLab's pin (via the save_view/reset_view bus),
  // so there's no inline Save row here. The "what changed" diff renders below
  // the whole stack in IdeaLab (YourViewCard), not inline.
  const labControlSections =
    rd && labMode && symbol && scenarioDetail?.modeling_frame?.valuation_method_weights ? (
      // #3 — tighter inter-section rhythm (gap 28→20) to match IdeaLab's stack.
      <div key={editorKey} style={{ display: "flex", flexDirection: "column", gap: 20 }}>
        {/* 2 · Method weights. Title is parallel with the others (one noun
            phrase); the "reprices live" tail is dropped — the global hint above
            the stack already says it once. */}
        <LabSection
          title="Method weights"
          hint="Trade weight between the methods Dawo blended — DCF · Forward P/E · peer · sell-side."
        >
          <MethodWeightBar
            symbol={symbol}
            analystWeights={scenarioDetail.modeling_frame.valuation_method_weights as Record<string, number>}
            methodLimits={scenarioDetail.modeling_frame.method_limits}
            variant="inline"
            appliedWeights={injected?.weights ?? (suppressSaved ? undefined : savedEdits?.method_weights) ?? undefined}
            onResult={captureWeights}
          />
        </LabSection>

        {/* 3 · Scenarios & catalysts — the editable named-catalyst toggles. The
            bear/base/bull selector lives at the top of the Assumptions section
            below (it drives which scenario's numbers you edit). */}
        {hasNarrativeDrivers && (
          <LabSection
            title="Scenarios & catalysts"
            hint="Toggle the named catalysts Dawo modelled and reset their likelihood."
          >
            {/* Idea Lab — `silent` suppresses this chart's own driverCompare +
                inline readout (the pin is the single readout); the catalyst odds
                bubble up via onDriverOverridesChange into the unified reprice. */}
            <NarrativeSensitivityChart
              drivers={scenarioDetail?.narrative_sensitivity}
              editable
              silent
              symbol={symbol ?? undefined}
              publishedExpected={expectedPrice}
              onDriverOverridesChange={captureDriverOverrides}
            />
          </LabSection>
        )}

        {/* 4 · Assumptions · <selected scenario> — per-scenario numerical
            sliders. The bear/base/bull selector at its top picks the scenario. */}
        <LabSection
          title="Assumptions"
          hint="Pick a scenario, then edit its numbers — growth, margin, WACC, terminal growth, exit multiple."
        >
          <ScenarioAssumptionEditor
            symbol={symbol}
            perScenarioAssumptions={scenarioDetail.per_scenario_assumptions}
            variant="inline"
            appliedOverrides={injectedApplied ?? undefined}
            savedOverrides={suppressSaved ? undefined : (savedEdits?.assumptions ?? undefined)}
            onAssumptionsChange={captureAssumptions}
          />
        </LabSection>

        {/* 5 · Scenario odds — the bull/base/bear probability sliders */}
        <LabSection
          title="Scenario odds"
          hint="Reshape how likely each scenario is — the bars always re-sum to 100%."
        >
          <ScenarioProbabilityDials
            symbol={symbol}
            analystProbabilities={{
              bull: probs?.bull ?? scenarios?.bull?.weight ?? null,
              base: probs?.base ?? scenarios?.base?.weight ?? null,
              bear: probs?.bear ?? scenarios?.bear?.weight ?? null,
            }}
            variant="inline"
            appliedProbabilities={injected?.probabilities ?? (suppressSaved ? undefined : savedEdits?.probabilities) ?? undefined}
            onResult={captureProbs}
          />
        </LabSection>
      </div>
    ) : null;

  // ─── Idea Lab early return — render ONLY the flat control stack ───────────
  // In labMode the Lab owns the chrome: IdeaLab renders the pinned output (with
  // Reset/Save) + the Frame above, and the YourViewCard "what changed" below.
  // So this tab renders just the editable funnel sections — none of the read
  // surfaces (lede / methodology frame / consensus / tornado / football field /
  // reference metrics / sensitivity explorer / coverage footer). Those belong
  // to the Brief & Street areas, not the playground.
  if (rd && labMode) {
    return (
      // #3 — tighter rhythm (gap 28→20) consistent with the inner section stack.
      <div style={{ display: "flex", flexDirection: "column", gap: 20, padding: "4px 0 8px" }}>
        {labControlSections}
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 22, padding: "16px 0 32px" }}>
      {/* SP2 full Lab — under the redesign the playground (methodology + editors)
          scrolls on the LEFT beside a sticky, live-repricing scenario figure on
          the RIGHT: drag an assumption, the chart reprices beside you. Flag-off
          renders the SAME methodology + editors flat (byte-identical), with the
          chart in its original slot below (see {!rd && headlineBlock}).
          NOTE: the Idea Lab (`rd && labMode`) is handled by the early return
          ABOVE — it renders only the flat control stack. */}
      {rd ? (
        // Read surface (the Brief's "How it's valued") — ONE flowing column, no
        // sticky-figure 2-col. Nothing here is editable (the Idea Lab is the sole
        // edit surface). The price-probability DISTRIBUTION is intentionally NOT
        // rendered here under the redesign — the Brief's Call owns it (the hero
        // ThreeWayCompare) and the Idea Lab owns the editable pin, so we never
        // stack a second distribution. The read leads with the compact fair-value
        // stat → lede → methodology (+ Open the Lab). The discrete distribution
        // chart (headlineBlock) stays flag-off only (see {!rd && headlineBlock}).
        <>
          {headlineStatNode}
          <div style={{ display: "flex", flexDirection: "column", gap: 22 }}>
            {valuationLede}
            {methodologyAndPlayground}
          </div>
        </>
      ) : (
        methodologyAndPlayground
      )}

      {/* ─── Group 1: Headline target (flag-off original slot) ──── */}
      {/* Flag-off ONLY — the discrete distribution / bull-base-bear bars render
          here in their original slot (byte-identical to pre-redesign). Under the
          redesign this is suppressed entirely: the Brief's Call (hero
          ThreeWayCompare) and the Idea Lab pin own the distribution, so "How it's
          valued" never stacks a second one. */}
      {!rd && headlineBlock}

      {/* 2026-05-15 — per-scenario assumptions + method prices live
          on the Thesis tab's walkthrough; cross-link suppressed since
          Methodology + headline distribution already orient the user. */}

      {/* ─── Group 2: Street consensus (WSJ-style trends) ──────── */}
      {/* What the analyst community has been doing on this name —
          ratings migration, estimate drift, beat/miss history, and
          target dispersion. Sits between Dawo's headline scenarios
          and Dawo's own sensitivities so users have Street context
          before they dive into the methodology sub-analyses.

          M3 (area-nav IA) — under `readOnly` (the rd Brief's read-only
          "How it's valued") these MOVE to the consolidated Street area, so
          the Brief no longer duplicates the consensus. Suppressed only there:
          flag-off (readOnly unset → still renders here, byte-identical) and
          the Idea Lab (labMode, readOnly unset → unchanged) keep them. */}
      {!readOnly && symbol && <ConsensusTrendPanel symbol={symbol} />}
      {!readOnly && (
        <ConsensusDispersionCard
          dispersion={data?.consensus_dispersion}
          symbol={symbol || ""}
          gated={data?.gated}
        />
      )}

      {/* ─── Group 3: Sensitivities ───────────────────────────── */}
      {/* Named drivers first (digestible business language), abstract
          ±10% shocks second. Together: "what would change my view." */}
      {hasSensitivities && <TabSectionDivider label="Sensitivities" />}
      {hasNarrativeDrivers && (
        // M1 (Brief read-only) — the catalyst-odds likelihood sliders + EV
        // "your view" overlay are an IN-PLACE editor, so they must NOT appear
        // in the read-only Brief. Pass `editable={!readOnly}`: the Brief
        // (readOnly) renders the static ranked-driver list (bars + magnitudes
        // + tooltips, no sliders); the Idea Lab (labMode) and flag-off keep the
        // editable catalyst-odds exactly as today (readOnly is unset there).
        <NarrativeSensitivityChart
          drivers={scenarioDetail?.narrative_sensitivity}
          editable={!readOnly}
          symbol={symbol ?? undefined}
          publishedExpected={expectedPrice}
        />
      )}
      {(ck?.sensitivity_analysis || hasNarrativeDrivers) && (
        <TornadoChart
          sensitivity={ck?.sensitivity_analysis}
          modelingFrame={scenarioDetail?.modeling_frame}
          hasNarrativeDrivers={hasNarrativeDrivers}
        />
      )}

      {/* ─── Group 4: Cross-method check ──────────────────────── */}
      {/* Football field with rows that add NEW information beyond the
          headline bull/bear bars. */}
      {hasCrossCheck && <TabSectionDivider label="Cross-method check" />}
      {hasCrossCheck && (
        <ExportableChart filename={`${symbol || "valuation"}-comps`}>
          <FootballFieldChart methods={methods} currentPrice={price} />
        </ExportableChart>
      )}

      {/* ─── Group 5: Alternative lenses (PROMOTED from collapsed) ─── */}
      {/* Reverse DCF (what growth does the market price imply?) +
          Segment sum-of-parts. Previously hidden under the same
          "Methodology & assumptions" expander. Visible by default
          when present so users can sanity-check the headline against
          a market-implied or segment-decomposed read. */}
      {hasAlternativeLenses && <TabSectionDivider label="Alternative lenses" />}
      {ck?.reverse_dcf && <ReverseDcfCard reverseDcf={ck.reverse_dcf} />}
      {ck?.segment_model && <SotpWaterfall segmentModel={ck.segment_model} />}

      {/* ─── Group 6: Reference metrics ───────────────────────── */}
      {hasKeyMetrics && <TabSectionDivider label="Reference metrics" />}
      <KeyMetricsGrid
        peFwd={valuation?.pe_fwd ?? valMetrics?.pe_fwd}
        evEbitda={valuation?.ev_ebitda ?? valMetrics?.ev_ebitda}
        fcfYield={valuation?.fcf_yield ?? valMetrics?.fcf_yield}
        pegRatio={valuation?.peg_ratio ?? valMetrics?.peg_ratio}
        beta={research?.price_snapshot?.beta ?? valMetrics?.beta}
        marketCap={research?.price_snapshot?.market_cap ?? valMetrics?.market_cap}
        high52={research?.price_snapshot?.["52w_high"]}
        low52={research?.price_snapshot?.["52w_low"]}
        divYield={research?.price_snapshot?.div_yield ?? valMetrics?.div_yield}
        asOf={research?.as_of ?? research?.price_snapshot?.asof_ts}
        source={research?.price_snapshot?.source || "FMP / Finnhub"}
        onAskDawo={props.onAskDawo}
        symbol={symbol || undefined}
      />

      {/* Interactive sensitivity explorer — reuses canvas components. M1 —
          suppressed under `readOnly` (the Brief's read surface): this is an
          editor, so it belongs to the Idea Lab, not the read-only valuation. */}
      {!readOnly && symbol && <SensitivityExplorer symbol={symbol} data={data} initiallyOpen={autoExpand} />}

      <CoverageFooter data={data} tab="valuation" />
    </div>
  );
}

