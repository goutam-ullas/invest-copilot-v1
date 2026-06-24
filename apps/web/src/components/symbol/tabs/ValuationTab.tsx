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
import { useIsMobile } from "@/lib/useIsMobile";
import type { LazySection } from "../useSymbolData";
import { AssumptionSliders } from "@/components/canvas/AssumptionSliders";
import { MethodWeightBar } from "@/components/canvas/MethodWeightBar";
import { ScenarioProbabilityDials } from "@/components/canvas/ScenarioProbabilityDials";
import { ScenarioAssumptionEditor } from "@/components/canvas/ScenarioAssumptionEditor";
import { SensitivityHeatmap } from "@/components/canvas/SensitivityHeatmap";
import { ModelDiffCard } from "@/components/chat/ModelDiffCard";
import { compareAssumptions, type CompareResult } from "@/lib/client";
import type { YourViewSummary } from "../hero/YourViewCard";
import { usePanelCommand, type WhatIfOverrides } from "@/providers/PanelCommandProvider";
import { scrollToSection } from "../SectionRail";
import { useRedesign } from "@/lib/useRedesign";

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
};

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

export function ValuationTab(props: ValuationTabProps) {
  const { data, lazyLoad, symbol, autoExpand } = props;
  const isMobile = useIsMobile();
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
  const { lastApplyWhatif, consumeApplyWhatif, lastResetView, consumeResetView, dispatch: panelDispatch } = usePanelCommand();
  const [injected, setInjected] = React.useState<WhatIfOverrides | null>(null);
  // "Reset to Dawo" (from the Your-View twin) — editorKey remounts the editor
  // block so it re-seeds at Dawo's defaults; suppressSaved makes that remount
  // ignore the persisted saved model, so reset truly goes back to Dawo's call.
  const [editorKey, setEditorKey] = React.useState(0);
  const [suppressSaved, setSuppressSaved] = React.useState(false);
  // SP2 full Lab — the latest blend result from the editors feeds the sticky
  // scenario figure beside them. The figure is ALWAYS the live scenario bars
  // (anchored per-scenario prices, so they read the published values at rest and
  // reprice as the user drags) — no time/edit-detection heuristic (that was racy
  // vs the async saved-edits re-seed), so a Reset re-seeds the editors → the bars
  // snap back to Dawo's baseline on their own.
  const [labBlend, setLabBlend] = React.useState<any>(null);
  const onLab = React.useCallback((r: any) => setLabBlend(r), []);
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
  const editsRef = React.useRef<{
    method_weights?: Record<string, number>;
    probabilities?: Record<string, number>;
    assumptions?: Record<string, Record<string, number>>;
  }>({});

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

  React.useEffect(() => {
    setSuppressSaved(false); // new symbol → drop any prior reset-suppression
    setLabBlend(null); // new symbol → figure reverts to the published scenario prices
    if (!symbol || symbol === "???") { setSavedEdits(null); editsRef.current = {}; return; }
    let cancelled = false;
    (async () => {
      try {
        const { getValuationEdits } = await import("@/lib/client");
        const e = await getValuationEdits(symbol);
        if (cancelled) return;
        if (e?.found) {
          setSavedEdits(e);
          editsRef.current = {
            method_weights: e.method_weights ?? undefined,
            probabilities: e.probabilities ?? undefined,
            assumptions: e.assumptions ?? undefined,
          };
        } else {
          setSavedEdits(null);
          editsRef.current = {};
        }
      } catch { /* no saved edits — fine */ }
    })();
    return () => { cancelled = true; };
  }, [symbol]);

  const touchEdits = React.useCallback(() => setSaveState((s) => (s === "saved" ? "idle" : s)), []);
  const captureWeights = React.useCallback((r: any) => {
    if (r?.weights_used) { editsRef.current.method_weights = r.weights_used; touchEdits(); }
  }, [touchEdits]);
  const captureProbs = React.useCallback((r: any) => {
    if (r?.probability_weights) { editsRef.current.probabilities = r.probability_weights; touchEdits(); }
  }, [touchEdits]);
  const captureAssumptions = React.useCallback((ov: Record<string, Record<string, number>>) => {
    editsRef.current.assumptions = ov && Object.keys(ov).length ? ov : undefined;
    setCmpOverrides(ov?.base ?? {});   // base case drives "Compare to Dawo"
    setCmpDiff(null);                  // edited assumptions → stale diff cleared
    touchEdits();
  }, [touchEdits]);
  const handleSaveModel = React.useCallback(async () => {
    if (!symbol || symbol === "???") return;
    setSaveState("saving");
    try {
      const { saveValuationEdits } = await import("@/lib/client");
      await saveValuationEdits(symbol, editsRef.current);
      setSaveState("saved");
      // A just-saved model un-suppresses the saved seed + refreshes savedEdits,
      // so re-opening "Adjust" after a Reset → edit → Save shows the user's saved
      // numbers (not Dawo defaults). Without this, suppressSaved stays true for
      // the rest of the symbol session and the editors keep seeding Dawo's call.
      setSuppressSaved(false);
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
      onYourViewChange({
        expected: cmpDiff.new_expected ?? null,
        dawoExpected: cmpDiff.analyst_expected ?? null,
        changed: cmpDiff.diffs ?? [],
        hasEdits: true,
        saved: saveState === "saved" || !!savedEdits?.found,
      });
    } else {
      onYourViewChange(null);
    }
  }, [cmpDiff, saveState, savedEdits, onYourViewChange]);

  // Redesign (Phase 2) — narrate the reprice into the conversation (the
  // editor→chat half of the round-trip). Gated to [data-rd="1"]; the 1.5s
  // mount window skips the load/rehydrate-driven cmpDiff so it only fires on a
  // live user gesture; deduped per rounded $ so a drag doesn't spam the log.
  const narrMountRef = React.useRef(Date.now());
  const lastNarratedRef = React.useRef<number | null>(null);
  React.useEffect(() => {
    if (typeof document === "undefined" || document.documentElement.dataset.rd !== "1") return;
    if (Date.now() - narrMountRef.current < 1500) return;
    if (!cmpDiff || cmpDiff.ok === false || cmpDiff.matches || cmpDiff.new_expected == null) return;
    const p = Math.round(cmpDiff.new_expected);
    if (lastNarratedRef.current === p) return;
    lastNarratedRef.current = p;
    const dawo = cmpDiff.analyst_expected;
    const delta = dawo != null ? p - Math.round(dawo) : null;
    const d0: any = Array.isArray(cmpDiff.diffs) ? cmpDiff.diffs[0] : null;
    const driver = d0 && (d0.label || d0.key) ? String(d0.label || d0.key).toLowerCase() : null;
    const tail = delta != null ? ` (${delta >= 0 ? "+" : ""}$${delta} vs Dawo${dawo != null ? ` $${Math.round(dawo)}` : ""})` : "";
    panelDispatch({ action: "narrate_change", symbol: symbol ?? undefined, text: `You're steering the model${driver ? ` — ${driver} changed` : ""}: your fair value $${p}${tail}.` });
  }, [cmpDiff, panelDispatch, symbol]);

  // Rehydrate Your View on reload: when saved edits load with base assumptions,
  // reprice once so the hero twin reflects the user's persisted model.
  const rehydratedRef = React.useRef(false);
  React.useEffect(() => {
    if (rehydratedRef.current || !symbol || symbol === "???") return;
    const base = savedEdits?.assumptions?.base;
    if (savedEdits?.found && base && Object.keys(base).length) {
      rehydratedRef.current = true;
      setCmpOverrides(base);
      (async () => {
        try { setCmpDiff(await compareAssumptions(symbol, base)); } catch { /* ignore */ }
      })();
    }
  }, [savedEdits, symbol]);

  // "Reset to Dawo" from the Your-View twin — clear the session compare + edits,
  // remount the editors at Dawo's defaults (ignoring any saved model), and drop
  // the twin (cmpDiff=null → the onYourViewChange effect bubbles null).
  React.useEffect(() => {
    if (!lastResetView || !symbol) return;
    if (lastResetView.symbol && lastResetView.symbol.toUpperCase() !== symbol.toUpperCase()) return;
    setCmpDiff(null);
    setCmpOverrides({});
    setInjected(null);
    editsRef.current = {};
    setSuppressSaved(true);
    setEditorKey((k) => k + 1);
    consumeResetView();
  }, [lastResetView, symbol, consumeResetView]);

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
  const bearPrice =
    scenarios?.bear?.price ??
    scenarioDetailBlended?.bear ??
    ck?.stress_summary?.min_price ??
    null;

  // Expected price + probabilities from stress_summary
  const stressSummary = ck?.stress_summary || null;
  const expectedPrice = stressSummary?.expected_price ?? null;
  const probs = stressSummary?.probability_weights;

  // Football field methods — collect what's available.
  // The "Dawo target range" row was removed: target_range.target_low/high
  // is the BLENDED outcome of bull/base/bear scenarios, so it produces
  // identical bars to the "Bull/bear scenarios" row. The blended bull/bear
  // range IS the Dawo target; showing both misled users into thinking
  // they were independent methods.
  const methods: FootballFieldMethod[] = [];
  if (typeof bullPrice === "number" && typeof bearPrice === "number") {
    methods.push({
      // The cross-method comparison anchor: Dawo's bear→bull span shown
      // alongside the Street's range + SOTP. Named as a RANGE (not "Blended")
      // so it doesn't read as a competing point vs the headline blended stat,
      // and "Dawo range" distinguishes it from the sell-side range below.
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
    const headline =
      typeof expectedPrice === "number" ? expectedPrice : typeof basePrice === "number" ? basePrice : null;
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
            {typeof expectedPrice === "number" ? "Blended fair value" : "Base-case fair value"}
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
          "We blend several valuation methods, then weight each by how well it fits this company — the chart beside this is the probability-weighted picture."}
      </p>
      <p style={{ fontSize: "0.8rem", lineHeight: 1.6, color: "var(--muted)", margin: 0 }}>
        Read on for the full methodology, then drop into the model to make it your own — the fair value recomputes as you go.
      </p>
    </div>
  );

  // SP2 full Lab — the sticky scenario figure beside the playground. ALWAYS the
  // live bars (the editing surface the odds/assumption controls drive): at rest
  // they read the published per-scenario prices; each drag reprices them via the
  // editors' anchored blend result. Expected stays Dawo's published anchor (a
  // stable reference the user's repriced scenarios move around). The Monte-Carlo
  // distribution remains the flag-off / headline view ({!rd && headlineBlock}).
  const liveFigure = (
    <ExportableChart filename={`${symbol || "valuation"}-valuation`}>
      <ScenarioBars
        bullPrice={labBlend?.per_scenario?.bull?.display_price ?? bullPrice}
        basePrice={labBlend?.per_scenario?.base?.display_price ?? basePrice}
        bearPrice={labBlend?.per_scenario?.bear?.display_price ?? bearPrice}
        bullProb={labBlend?.probability_weights?.bull ?? probs?.bull ?? scenarios?.bull?.weight ?? null}
        baseProb={labBlend?.probability_weights?.base ?? probs?.base ?? scenarios?.base?.weight ?? null}
        bearProb={labBlend?.probability_weights?.bear ?? probs?.bear ?? scenarios?.bear?.weight ?? null}
        currentPrice={price}
        expectedPrice={expectedPrice}
        bullTrigger={scenarios?.bull?.trigger}
        baseTrigger={scenarios?.base?.trigger}
        bearTrigger={scenarios?.bear?.trigger}
      />
    </ExportableChart>
  );

  // Methodology + the always-visible playground, extracted so it can sit in the
  // Lab's scrolling LEFT column (rd) or render flat (flag-off) without dupes.
  const methodologyAndPlayground = scenarioDetail?.modeling_frame ? (
    <>
      <TabSectionDivider label="Methodology" />
      <MethodologyFrame
        frame={scenarioDetail.modeling_frame}
        approachDescription={approachText}
        onAdjustWeights={rd ? undefined : (symbol ? () => setAdjustWeights((p) => !p) : undefined)}
        adjusting={rd ? true : adjustWeights}
      />
      {(rd || adjustWeights) && symbol && scenarioDetail.modeling_frame.valuation_method_weights && (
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
            onResult={(r) => { captureWeights(r); onLab(r); }}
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
            onResult={(r) => { captureProbs(r); onLab(r); }}
          />
          <ScenarioAssumptionEditor
            symbol={symbol}
            perScenarioAssumptions={scenarioDetail.per_scenario_assumptions}
            variant="inline"
            appliedOverrides={injectedApplied ?? undefined}
            savedOverrides={suppressSaved ? undefined : (savedEdits?.assumptions ?? undefined)}
            onAssumptionsChange={captureAssumptions}
            onResult={onLab}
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

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 22, padding: "16px 0 32px" }}>
      {/* SP2 full Lab — under the redesign the playground (methodology + editors)
          scrolls on the LEFT beside a sticky, live-repricing scenario figure on
          the RIGHT: drag an assumption, the chart reprices beside you. Flag-off
          renders the SAME methodology + editors flat (byte-identical), with the
          chart in its original slot below (see {!rd && headlineBlock}). */}
      {rd ? (
        <>
          {headlineStatNode}
          {isMobile ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 22 }}>
              {valuationLede}
              {headlineBlock && <div className="rd-motion">{liveFigure}</div>}
              {methodologyAndPlayground}
            </div>
          ) : (
            <div style={{ display: "grid", gridTemplateColumns: "1fr minmax(300px, 0.82fr)", gap: 28, alignItems: "start" }}>
              <div style={{ display: "flex", flexDirection: "column", gap: 22, minWidth: 0 }}>
                {valuationLede}
                {methodologyAndPlayground}
              </div>
              {headlineBlock && (
                <div className="rd-motion" style={{ position: "sticky", top: 56, alignSelf: "start", minWidth: 0 }}>
                  {liveFigure}
                </div>
              )}
            </div>
          )}
        </>
      ) : (
        methodologyAndPlayground
      )}

      {/* ─── Group 1: Headline target (flag-off original slot) ──── */}
      {/* Under the redesign this renders above the methodology (see headlineBlock
          near the top); flag-off keeps it here so the change is reversible. */}
      {!rd && headlineBlock}

      {/* 2026-05-15 — per-scenario assumptions + method prices live
          on the Thesis tab's walkthrough; cross-link suppressed since
          Methodology + headline distribution already orient the user. */}

      {/* ─── Group 2: Street consensus (WSJ-style trends) ──────── */}
      {/* What the analyst community has been doing on this name —
          ratings migration, estimate drift, beat/miss history, and
          target dispersion. Sits between Dawo's headline scenarios
          and Dawo's own sensitivities so users have Street context
          before they dive into the methodology sub-analyses. */}
      {symbol && <ConsensusTrendPanel symbol={symbol} />}
      <ConsensusDispersionCard
        dispersion={data?.consensus_dispersion}
        symbol={symbol || ""}
        gated={data?.gated}
      />

      {/* ─── Group 3: Sensitivities ───────────────────────────── */}
      {/* Named drivers first (digestible business language), abstract
          ±10% shocks second. Together: "what would change my view." */}
      {hasSensitivities && <TabSectionDivider label="Sensitivities" />}
      {hasNarrativeDrivers && (
        <NarrativeSensitivityChart
          drivers={scenarioDetail?.narrative_sensitivity}
          editable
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

      {/* Interactive sensitivity explorer — reuses canvas components */}
      {symbol && <SensitivityExplorer symbol={symbol} data={data} initiallyOpen={autoExpand} />}

      <CoverageFooter data={data} tab="valuation" />
    </div>
  );
}

