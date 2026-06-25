"use client";

/**
 * IdeaLab — the L3 marquee: a separate PLAY mode of the symbol artifact.
 *
 * The Brief (SymbolPage) is read; the Idea Lab is play. A two-column surface
 * that generalises the SP2 Valuation Lab from valuation-only into the full
 * methodology funnel:
 *
 *   LEFT  — the methodology control stack (top → bottom = the funnel):
 *           1. Frame      (read-only context — MethodologyFrame)
 *           2. Scenarios  (read-only narratives — ScenarioWalkthrough)
 *           3. Methods + weights · Odds · per-scenario Assumptions
 *              (the EDITORS — reused verbatim from ValuationTab via `labMode`).
 *           Light visual overrides on the agent-authored layers (frame
 *           re-weight presets, catalyst toggle/odds) + "Ask Dawo to re-frame"
 *           are L4/L5 — NOT here. Those layers render as read-only context
 *           blocks, a clear seam for the later phases.
 *
 *   RIGHT — the sticky live output (re-forms on every edit):
 *           • ThreeWayCompare (You / Dawo / Street) — the "You" curve reshapes
 *             live as the user edits the model;
 *           • the Your-View twin (YourViewCard — expected vs Dawo, what changed,
 *             Reset to Dawo + Adjust/Save).
 *
 * WIRING — nothing new. The live reprice (compareAssumptions → compute_blend),
 * the cmpDiff → YourView flow, Reset (reset_view bus), Save (saveValuationEdits),
 * and the anchoring to `stress_summary.expected_price` ALL already live inside
 * ValuationTab. The Lab owns one shared `yourView` state: ValuationTab bubbles
 * it up via onYourViewChange; ThreeWayCompare + YourViewCard consume it. So
 * editing a weight/odd/assumption on the left reprices the right with no extra
 * plumbing. The "You" view is always a labelled DELTA on Dawo's published
 * headline — never a re-derived headline.
 *
 * Flag-gated by the caller (SymbolPage only mounts this under useRedesign()).
 * Tokens only; charts via getChartColors() inside ThreeWayCompare.
 */

import React, { useMemo, useState } from "react";
import { ValuationTab } from "../tabs/ValuationTab";
import { ThreeWayCompare } from "../compare/ThreeWayCompare";
import { YourViewCard, type YourViewSummary } from "../hero/YourViewCard";
import { MethodologyFrame } from "../scenarios/MethodologyFrame";
import { ScenarioWalkthrough } from "../scenarios/ScenarioWalkthrough";
import { extractCases } from "../thesis/extractCases";
import type { BullBearCase } from "../thesis/bullBearTypes";
import { approachDescription } from "../scenarios/approachHelpers";
import { useIsMobile } from "@/lib/useIsMobile";
import type { LazySection } from "../useSymbolData";
import type { Caveat } from "@/lib/symbolTypes";

export type IdeaLabProps = {
  symbol: string;
  /** /analyst/research response (loose) — same object SymbolPage passes the brief. */
  data: any;
  lazyLoad?: (section: LazySection) => void;
  onAskDawo?: (prompt: string) => void;
  /** M5 — forward the Lab's "Your View" up to the Brief so a model edited/saved
   *  here lights the Brief hero's ThreeWayCompare "You" curve on Lab close. */
  onYourViewChange?: (v: YourViewSummary | null) => void;
};

/** A read-only context block heading + a one-line "play below" / "talk to change"
 *  seam, used for the agent-authored layers (Frame, Scenarios) whose deep edits
 *  are L4/L5. */
function LayerHeader({
  step,
  title,
  hint,
}: {
  step: string;
  title: string;
  hint?: string;
}) {
  return (
    <div style={{ display: "flex", alignItems: "baseline", gap: 10, flexWrap: "wrap", marginBottom: 8 }}>
      <span
        className="rd-num"
        style={{
          fontSize: "0.62rem",
          fontWeight: 700,
          letterSpacing: "0.04em",
          color: "var(--muted)",
          border: "1px solid var(--border)",
          borderRadius: 999,
          padding: "1px 7px",
          flexShrink: 0,
        }}
      >
        {step}
      </span>
      <span
        className="rd-display"
        style={{ fontSize: "0.92rem", fontWeight: 700, color: "var(--text)", letterSpacing: "-0.01em" }}
      >
        {title}
      </span>
      {hint && <span style={{ fontSize: "0.7rem", color: "var(--muted)" }}>{hint}</span>}
    </div>
  );
}

export function IdeaLab({ symbol, data, lazyLoad, onAskDawo, onYourViewChange }: IdeaLabProps) {
  const isMobile = useIsMobile();

  // The single shared "Your View" state — ValuationTab's editors bubble it up,
  // the right column (ThreeWayCompare + twin) consumes it. This is the whole
  // live-reprice bridge: no extra round-trips beyond ValuationTab's own.
  const [yourView, setYourView] = useState<YourViewSummary | null>(null);

  const research = data?.research || {};
  const ck = research?.checklist_json || data?.checklist_json || {};
  const narrative = data?.narrative || {};
  const scenarioDetail = data?.scenario_detail || null;
  const modelingFrame = scenarioDetail?.modeling_frame ?? null;

  // ─── Right-column live-output inputs (mirror SymbolHero's derivation; the
  //     hero is the canonical source. Anchor: stress_summary.expected_price,
  //     never re-derived). ──────────────────────────────────────────────────
  const price: number | null =
    data?.price_snapshot?.price ??
    research?.price_snapshot?.price ??
    data?.price_snapshot?.close ??
    research?.price_snapshot?.close ??
    null;

  const priceDistribution =
    data?.price_distribution ?? research?.price_distribution ?? null;

  const scenariosRaw = data?.scenarios || ck?.scenarios || {};
  const tr: any = data?.target_range || research?.target_range || null;
  const expectedPrice: number | null = tr?.expected ?? ck?.expected_price ?? null;

  const targetBase: number | null =
    scenariosRaw?.base?.price ?? tr?.target_base ?? ck?.target_base ?? null;
  const targetHigh: number | null =
    scenariosRaw?.bull?.price ?? tr?.target_high ?? ck?.target_high ?? null;
  // Bear floor mirrors the hero (discard degenerate ~$0 stress mins).
  const rawBear: number | null =
    scenariosRaw?.bear?.price ?? ck?.stress_summary?.min_price ?? tr?.target_low ?? ck?.target_low ?? null;
  const bearPrice: number | null =
    rawBear != null && typeof price === "number" && price > 0 && rawBear < price * 0.1
      ? null
      : rawBear;

  const sellSidePt: number | null = ck?.sell_side_pt ?? null;
  const sellSidePtLow: number | null = ck?.sell_side_pt_low ?? null;
  const sellSidePtHigh: number | null = ck?.sell_side_pt_high ?? null;

  const staleVerdict: boolean = Boolean(research?._stale_verdict);

  // Read-only scenario narratives (the same shape ScenariosTab feeds the
  // walkthrough — bull/base/bear cases + caveats).
  const bullCases: BullBearCase[] = useMemo(
    () => extractCases(ck?.bull_champion, narrative?.bull_cases),
    [ck?.bull_champion, narrative?.bull_cases],
  );
  const bearCases: BullBearCase[] = useMemo(
    () => extractCases(ck?.adversarial_challenge, narrative?.bear_cases),
    [ck?.adversarial_challenge, narrative?.bear_cases],
  );
  const baseCases: BullBearCase[] = useMemo(
    () => extractCases(null, narrative?.base_cases),
    [narrative?.base_cases],
  );
  const caveats: Caveat[] | null = Array.isArray(ck?.caveats) ? ck.caveats : null;

  const approachText = approachDescription(
    ck?.canonical_targets?.source || ck?.triad_source || null,
    !!expectedPrice,
  );

  const hasScenarios =
    !!scenarioDetail ||
    !!scenariosRaw?.bull?.price ||
    !!scenariosRaw?.base?.price ||
    !!scenariosRaw?.bear?.price ||
    bullCases.length > 0 ||
    bearCases.length > 0 ||
    baseCases.length > 0;

  // The Lab only has something to play with when the symbol carries a modeling
  // frame (the editors seed off `valuation_method_weights`). Legacy/ETF/IPO
  // rows lack it → render a graceful empty state (the caller still shows the
  // toggle, but the Lab is honest that there's no model to play).
  if (!modelingFrame) {
    return (
      <div
        className="rd-motion"
        style={{
          margin: "16px 0",
          padding: "20px 22px",
          background: "var(--card)",
          border: "1px solid var(--border)",
          borderRadius: 12,
          color: "var(--text-2)",
          fontSize: "0.85rem",
          lineHeight: 1.55,
        }}
      >
        <div className="rd-display" style={{ fontSize: "0.95rem", fontWeight: 700, color: "var(--text)", marginBottom: 6 }}>
          No model to play with yet
        </div>
        Dawo hasn&rsquo;t built a full valuation model for {symbol} (this happens on legacy, ETF or
        newly-listed names). Switch back to the Brief to read what we do have.
      </div>
    );
  }

  // Your-view vs Dawo delta for the compact pinned readout.
  const youDelta =
    yourView?.hasEdits &&
    yourView.expected != null &&
    yourView.dawoExpected != null &&
    yourView.dawoExpected !== 0
      ? ((yourView.expected - yourView.dawoExpected) / Math.abs(yourView.dawoExpected)) * 100
      : null;

  // The PINNED output — the price-probability chart (You overlaid on Dawo) + a
  // compact "your view" readout. Sticks to the top of the Lab so the live result
  // stays visible while you edit the controls below. Full-width → the chart gets
  // room (vs the old cramped right column). The deeper "what changed" detail
  // drops below the controls (`belowDetail`).
  const pinnedOutput = (
    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      <ThreeWayCompare
        compact
        symbol={symbol}
        currentPrice={price}
        distribution={priceDistribution}
        targetLow={bearPrice}
        targetBase={targetBase}
        targetHigh={targetHigh}
        expectedPrice={expectedPrice}
        streetMean={sellSidePt}
        streetLow={sellSidePtLow}
        streetHigh={sellSidePtHigh}
        streetDispersion={ck?.sell_side_dispersion ?? null}
        variantPerception={ck?.variant_perception ?? null}
        yourView={yourView}
      />
      {yourView?.hasEdits && yourView.expected != null && (
        <div style={{ display: "flex", alignItems: "baseline", gap: 12, flexWrap: "wrap", fontSize: "0.78rem", color: "var(--text-2)" }}>
          <span>Your view <b className="rd-num" style={{ color: "var(--accent)", fontSize: "0.95rem" }}>${Math.round(yourView.expected)}</b></span>
          {yourView.dawoExpected != null && (
            <span>· Dawo <b className="rd-num">${Math.round(yourView.dawoExpected)}</b></span>
          )}
          {youDelta != null && (
            <span>· <span className="rd-num" style={{ fontWeight: 600, color: youDelta > 0.5 ? "var(--tone-good)" : youDelta < -0.5 ? "var(--tone-bad)" : "var(--muted)" }}>{youDelta >= 0 ? "+" : ""}{youDelta.toFixed(1)}%</span> vs Dawo</span>
          )}
        </div>
      )}
    </div>
  );

  // The detail that drops BELOW the controls — the full "what changed vs Dawo"
  // twin + Reset/Save (when edited), or the empty-state hint.
  const belowDetail = yourView?.hasEdits ? (
    <YourViewCard symbol={symbol} yourView={yourView} currentPrice={price} />
  ) : (
    <div
      style={{
        padding: "12px 14px",
        background: "var(--card)",
        border: "1px dashed var(--border)",
        borderRadius: 10,
        fontSize: "0.74rem",
        color: "var(--muted)",
        lineHeight: 1.5,
      }}
    >
      Edit a method weight, the bull/base/bear odds, or any assumption above — your repriced fair
      value (the &ldquo;You&rdquo; curve at the top) appears here, with what changed versus Dawo
      and the option to save it.
    </div>
  );

  // The control stack — read-only context layers, then the editors. The editors
  // are ValuationTab in `labMode` (single flat column; the brief's own internal
  // sticky chart is dropped since this Lab's right column is the live output).
  const controlStack = (
    <div style={{ display: "flex", flexDirection: "column", gap: 22, minWidth: 0 }}>
      {/* L1 Frame — read-only context (light overrides + Ask-Dawo re-frame = L4/L5). */}
      <section>
        <LayerHeader step="1" title="Frame" hint="the business archetype & method mix Dawo chose" />
        <MethodologyFrame frame={modelingFrame} approachDescription={approachText} />
      </section>

      {/* L3 Scenarios — read-only narratives (catalyst toggle/odds + Ask-Dawo
          build-a-scenario = L4/L5; the numbers are editable in the editors below). */}
      {hasScenarios && (
        <section>
          <LayerHeader step="2" title="Scenarios" hint="bull · base · bear — Dawo's catalysts & evidence" />
          <ScenarioWalkthrough
            bullCases={bullCases}
            bearCases={bearCases}
            baseCases={baseCases}
            scenarioDetail={scenarioDetail}
            legacyScenarios={data?.scenarios || null}
            checklist={ck}
            currentPrice={price}
            variantPerception={ck?.variant_perception}
            caveats={caveats}
            symbol={symbol}
          />
        </section>
      )}

      {/* L2/L4/L5 — the editable layers: method weights · odds · per-scenario
          assumptions. Reused verbatim from the brief's Valuation Lab. */}
      <section>
        <LayerHeader
          step="3"
          title="Build your view"
          hint="drag the weights, odds & assumptions — the output reprices live"
        />
        <ValuationTab
          data={data}
          lazyLoad={lazyLoad}
          symbol={symbol}
          onAskDawo={onAskDawo}
          autoExpand
          labMode
          onYourViewChange={(v) => { setYourView(v); onYourViewChange?.(v); }}
        />
      </section>
    </div>
  );

  return (
    <div className="rd-motion" style={{ padding: "4px 0 32px" }}>
      {/* Vertical layout: the live output is PINNED on top (full-width — the
          price-probability chart gets room), the control stack runs full-width
          below it, and the detailed "what changed" sits at the bottom. On desktop
          the output sticks as you scroll/edit; on mobile it just leads (same
          shape, no stickiness). Replaces the old cramped controls|output 2-col. */}
      {isMobile ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 22 }}>
          {pinnedOutput}
          {controlStack}
          {belowDetail}
        </div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 22 }}>
          <div
            style={{
              position: "sticky",
              top: 56,
              zIndex: 2,
              background: "var(--bg)",
              paddingBottom: 12,
              borderBottom: "1px solid var(--border-soft, var(--border))",
            }}
          >
            {pinnedOutput}
          </div>
          {controlStack}
          {belowDetail}
        </div>
      )}
    </div>
  );
}
