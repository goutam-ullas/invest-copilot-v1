"use client";
import { getPublicRead } from "@/lib/client";

/**
 * IdeaLab — the L3 marquee: a separate PLAY mode of the symbol artifact.
 *
 * The Brief (SymbolPage) is read; the Idea Lab is play. A VERTICAL layout built
 * to the founder-approved mockup:
 *
 *   A) PINNED OUTPUT (sticky on top, full-width, COMPACT):
 *        • a comparison TRIAD — Dawo · Your · Street — three DawoCallCards in
 *          `dense` mode so they read apples-to-apples (verdict chip → fair value /
 *          consensus → $ → % → bear/base/bull rail). The Your slot is always
 *          present (a dashed placeholder until edited); the Street card (the muted
 *          sell-side consensus reference) appears only when a usable consensus
 *          exists, else the grid falls back to 2-up. Accents: Dawo blue · Your
 *          info/cyan · Street muted;
 *        • a labelled price-probability chart (the "pin" ScenarioDistribution
 *          variant — x-ticks + Low/Most-likely/High/Now + Bear/Base/Bull legend)
 *          with the Distribution/Ladder toggle anchored to its top-right corner,
 *          and — once edited — the user's client-side "Your view (est.)" density
 *          overlaid as a single accent curve;
 *        • a one-line readout — Your view · Dawo · Δ vs Dawo · Your verdict —
 *          with the Reset/Revert/Save buttons. (No "Live output…" header line.)
 *
 *   B) CONTROL STACK (full-width, below the pin) — FLAT, breathable sections,
 *      EDIT-FIRST (the editable layers lead; the read-only Frame is demoted to
 *      the bottom as reference, since it's the least-editable layer):
 *        1. Method weights — drag the blend
 *        2. Scenarios & catalysts (editable named-catalyst toggles)
 *        3. Assumptions · <scenario>
 *        4. Scenario odds
 *      Sections 1–4 are ValuationTab in `labMode` (the flat control stack);
 *        5. Frame (read-only — MethodologyFrame) is rendered HERE, below it.
 *
 *   C) "WHAT CHANGED" — the driver-by-driver "why you differ" detail
 *      (YourViewCard) lives as a collapsed-by-default expander inside the pinned
 *      output (after the chart), only once the user has edits. (It was a
 *      standalone always-open bottom panel; that duplicated the pin and was
 *      dropped in favor of this one-click expander.)
 *
 * WIRING — the ONE unified reprice lives inside ValuationTab: every edit layer
 * (method weights · scenario odds · per-scenario assumptions · catalyst odds) is
 * captured onto editsRef and reprices via a single blendValuation(reassume) that
 * composes all four; the cmpDiff → YourView flow and the anchoring to
 * `stress_summary.expected_price` are unchanged. The Lab owns one shared
 * `yourView` state: ValuationTab bubbles it up via onYourViewChange; the pin's
 * triad cards + readout + the "What changed" expander (YourViewCard) consume it. Reset (the pin's button)
 * dispatches the `reset_view` bus action and Save dispatches `save_view` — both
 * consumed by ValuationTab's existing handlers, so the persist/reset logic stays
 * in ONE place. The "You" view is always a labelled DELTA on Dawo's published
 * headline, never a re-derived headline.
 *
 * Flag-gated by the caller (SymbolPage only mounts this under useRedesign()).
 * Tokens only; the pin chart is a compact ScenarioDistribution.
 */

import React, { useEffect, useState } from "react";
import { ValuationTab } from "../tabs/ValuationTab";
import { FairValueTile } from "./FairValueTile";
import { ScenarioDistribution } from "../valuation/ScenarioDistribution";
import { ScenarioBars } from "../valuation/ScenarioBars";
import { YourViewCard, type YourViewSummary } from "../hero/YourViewCard";
import { YourConvictions } from "../hero/YourConvictions";
import { MethodologyFrame } from "../scenarios/MethodologyFrame";
import { approachDescription } from "../scenarios/approachHelpers";
import { usePanelCommand } from "@/providers/PanelCommandProvider";
import { useIsMobile } from "@/lib/useIsMobile";
import { sanePrice } from "@/lib/format";
import type { LazySection } from "../useSymbolData";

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

/** Map the price-vs-fair-value verdict to the mockup's Positive/Neutral/Negative
 *  wording. UNDERVALUED → Positive, OVERVALUED → Negative, else Neutral. */
function verdictWord(label: "UNDERVALUED" | "FAIR VALUE" | "OVERVALUED"): {
  word: string;
  color: string;
} {
  if (label === "UNDERVALUED") return { word: "Positive", color: "var(--tone-good)" };
  if (label === "OVERVALUED") return { word: "Negative", color: "var(--tone-bad)" };
  return { word: "Neutral", color: "var(--text-2)" };
}

/**
 * Resample a source density `src` (the REAL Monte Carlo's own `kde.x`/`kde.y`)
 * onto Dawo's x-grid `targetXs`, because ScenarioDistribution's overlay only
 * renders when `overlay.x.length === xs.length` (it index-merges onto Dawo's
 * grid). For each target x we linearly interpolate `src.y`; 0 outside `src.x`'s
 * range. Then rescale so the resampled peak ≈ a caller-supplied peak (Dawo's
 * `kde.y` max) — the YAxis is hidden with domain [0, dataMax], so matching peaks
 * makes both curves visible at comparable height (same approach `youKde` uses).
 *
 * LIMITATION: this CLIPS the real distribution to Dawo's x-range — if the user's
 * edits push the sim's tails outside Dawo's grid, those tails are dropped. A
 * domain-UNION (extend the shared grid to cover both) is a later follow-up.
 */
function resampleOnto(
  targetXs: number[],
  src: { x: number[]; y: number[] },
  targetPeak: number,
): number[] | null {
  const sx = src?.x;
  const sy = src?.y;
  if (
    !Array.isArray(targetXs) || targetXs.length < 2 ||
    !Array.isArray(sx) || !Array.isArray(sy) || sx.length < 2 || sx.length !== sy.length
  ) {
    return null;
  }
  const lo = sx[0];
  const hi = sx[sx.length - 1];
  const interp = (x: number): number => {
    if (x < lo || x > hi) return 0; // outside the sim's range → 0 (the clip)
    // Binary-search the bracketing source bins, then linearly interpolate.
    let i0 = 0;
    let i1 = sx.length - 1;
    while (i1 - i0 > 1) {
      const mid = (i0 + i1) >> 1;
      if (sx[mid] <= x) i0 = mid;
      else i1 = mid;
    }
    const x0 = sx[i0];
    const x1 = sx[i1];
    const span = x1 - x0;
    if (!(span > 0)) return sy[i0] ?? 0;
    const t = (x - x0) / span;
    return (sy[i0] ?? 0) * (1 - t) + (sy[i1] ?? 0) * t;
  };
  const yRaw = targetXs.map(interp);
  const yMax = Math.max(...yRaw);
  if (!(yMax > 0) || !(targetPeak > 0)) return null;
  const k = targetPeak / yMax;
  return yRaw.map((v) => v * k);
}

export function IdeaLab({ symbol, data, lazyLoad, onAskDawo, onYourViewChange }: IdeaLabProps) {
  const isMobile = useIsMobile();
  const { dispatch } = usePanelCommand();

  // The single shared "Your View" state — ValuationTab's editors bubble it up,
  // the pin (twin cards + readout) + the bottom twin consume it. This is the
  // whole live-reprice bridge: one unified blendValuation inside ValuationTab.
  // Register item 8, decided 2026-09-12: the driver read LEADS. When a name has
  // an active structure, this tile's headline is the driver read at trend (every
  // line on its own trend) and the spine's market-anchored prior moves to the
  // rail line beneath it. Without a read the tile shows the prior as before.
  const [driverRead, setDriverRead] = React.useState<{ atTrend: number; bar: number | null; label: string | null; unit: string } | null>(null);
  React.useEffect(() => {
    let alive = true;
    setDriverRead(null);
    try {
      Promise.resolve(getPublicRead(symbol)).then((r) => {
        if (!alive || !r?.ok || r.price?.at_trend == null || r.price?.extreme) return;
        const parts = r.expectations?.sentence?.parts;
        setDriverRead({ atTrend: r.price.at_trend, bar: parts?.bar ?? null, label: parts?.label ?? null, unit: parts?.unit || "pct" });
      }).catch(() => undefined);
    } catch { /* the tile stands without it */ }
    return () => { alive = false; };
  }, [symbol]);
  const driverAtTrend = driverRead?.atTrend ?? null;
  const [yourView, setYourView] = useState<YourViewSummary | null>(null);
  // Pin chart mode — the price-probability Distribution (default) or the
  // bull/base/bear target Ladder. Lifted here so the toggle lives in the pin
  // header (the old ThreeWayCompare owned it).
  const [pinMode, setPinMode] = useState<"distribution" | "ladder">("distribution");
  // Batch 1 (the wedge) — the "Record your call" capture at the bottom of the
  // control stack is a collapsed card by default; it AUTO-EXPANDS once the user
  // saves their reworked model (the strongest "I have a view" signal). The user
  // can still toggle it open/closed manually before/after that.
  const [recordCallOpen, setRecordCallOpen] = useState(false);
  // Auto-expand the capture once the model is saved. Keyed on the Lab's own
  // save lifecycle (yourView.saveState === "saved", threaded from ValuationTab).
  // One-way: opening on save; manual toggling stays intact afterward (we don't
  // re-close it). Reset to collapsed when the symbol changes (fresh Lab).
  const labSaved = yourView?.saveState === "saved";
  useEffect(() => {
    if (labSaved) setRecordCallOpen(true);
  }, [labSaved]);
  useEffect(() => {
    setRecordCallOpen(false);
  }, [symbol]);

  const research = data?.research || {};
  const ck = research?.checklist_json || data?.checklist_json || {};
  const scenarioDetail = data?.scenario_detail || null;
  const modelingFrame = scenarioDetail?.modeling_frame ?? null;

  // ─── Pin live-output inputs (mirror SymbolHero's derivation; the hero is the
  //     canonical source. The published Dawo headline is target_range.expected
  //     (the prob-weighted blend), NOT stress_summary.expected_price). ─────────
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
  // Bear floor/ceiling mirrors the hero (discard scale-broken stress mins vs spot).
  const bearPrice: number | null = sanePrice(
    scenariosRaw?.bear?.price ?? ck?.stress_summary?.min_price ?? tr?.target_low ?? ck?.target_low ?? null,
    price,
  );

  const approachText = approachDescription(
    ck?.canonical_targets?.source || ck?.triad_source || null,
    !!expectedPrice,
  );

  // ─── Dawo-card inputs (mirror SymbolHero's derivation EXACTLY; the hero is the
  //     canonical source of truth for what the user sees as "Dawo's fair value").
  //     The published headline is `target_range.expected` (the probability-
  //     weighted blend of the bear/base/bull rail) when present, else the DCF
  //     base case — NEVER `ck.stress_summary.expected_price`, which is the
  //     intermediate run_scenario_stress figure (it diverges from the published
  //     blend — e.g. NVDA $340 vs published $315, AAPL a sub-bear $130). Using
  //     the same resolution here makes the Lab's Dawo card byte-match the Brief's,
  //     and ValuationTab anchors the reprice/readout to the SAME number so
  //     "Your vs Dawo" stays internally consistent. ───────────────────────────
  const view: string = research?.view ?? ck?.view ?? "NEUTRAL";
  const conviction: number | null = research?.conviction ?? ck?.conviction ?? null;
  const headlineTarget: number | null = expectedPrice ?? targetBase;
  const headlineIsProbWeighted: boolean = expectedPrice != null;
  const dawoUpsidePct: number | null =
    typeof price === "number" && price > 0 && typeof headlineTarget === "number"
      ? ((headlineTarget - price) / price) * 100
      : null;

  // ─── Street-card inputs (the third, muted reference twin) ───────────────────
  // A compact apples-to-apples anchor: the sell-side consensus mean ($) +
  // low/high as the bear/base/bull rail, with the verdict chip derived from
  // consensus-vs-price (UNDERVALUED/FAIR/OVERVALUED) exactly like the Dawo/Your
  // cards. Rendered ONLY when `ck.sell_side_pt` is a usable positive number; else
  // the grid gracefully falls back to the 2-card layout. This is the lightweight
  // comparison anchor — the DEEP Street module (ratings/estimates/dispersion)
  // stays in the Street area, unchanged. Mirrors SymbolHero's `ck.sell_side_pt`
  // (+ low/high) resolution so it byte-matches the Brief hero's Street figure.
  const streetMean: number | null =
    typeof ck?.sell_side_pt === "number" && Number.isFinite(ck.sell_side_pt) && ck.sell_side_pt > 0
      ? ck.sell_side_pt
      : null;
  const streetLow: number | null =
    typeof ck?.sell_side_pt_low === "number" && Number.isFinite(ck.sell_side_pt_low) ? ck.sell_side_pt_low : null;
  const streetHigh: number | null =
    typeof ck?.sell_side_pt_high === "number" && Number.isFinite(ck.sell_side_pt_high) ? ck.sell_side_pt_high : null;
  const hasStreet = streetMean != null;
  const streetUpsidePct: number | null =
    hasStreet && typeof price === "number" && price > 0
      ? ((streetMean! - price) / price) * 100
      : null;
  // Verdict chip from consensus vs price (same UNDERVALUED/FAIR/OVERVALUED → view
  // mapping the Your card uses below: DawoCallCard's `view` prop is POSITIVE/
  // NEUTRAL/NEGATIVE, which `viewTone` re-labels to UNDERVALUED/FAIR/OVERVALUED).
  const streetVerdictLabel: string = "FAIR VALUE";   // no verdict word (driver-model plan, Phase 4)
  const streetView: string =
    streetVerdictLabel === "UNDERVALUED" ? "POSITIVE" : streetVerdictLabel === "OVERVALUED" ? "NEGATIVE" : "NEUTRAL";
  // Analyst-count header note: prefer the canonical `sell_side_count`, else sum
  // whatever buy/hold/sell counts are present, else a plain "Consensus" label.
  const streetAnalystCount: number | null = (() => {
    const direct = ck?.sell_side_count ?? ck?.analyst_count;
    if (typeof direct === "number" && Number.isFinite(direct) && direct > 0) return Math.round(direct);
    const parts = [ck?.buy_count, ck?.hold_count, ck?.sell_count].filter(
      (v): v is number => typeof v === "number" && Number.isFinite(v),
    );
    const sum = parts.reduce((a, b) => a + b, 0);
    return parts.length && sum > 0 ? sum : null;
  })();
  const streetHeaderNote = streetAnalystCount != null ? `${streetAnalystCount} analysts` : "Consensus";

  // The Lab only has something to play with when the symbol carries a modeling
  // frame (the editors seed off `valuation_method_weights`). Legacy/ETF/IPO
  // rows lack it → render a graceful empty state.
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

  const hasEdits = Boolean(yourView?.hasEdits && yourView?.expected != null);

  // Your-view vs Dawo delta + verdict for the compact pinned readout.
  const youDelta =
    hasEdits &&
    yourView!.expected != null &&
    yourView!.dawoExpected != null &&
    yourView!.dawoExpected !== 0
      ? ((yourView!.expected! - yourView!.dawoExpected!) / Math.abs(yourView!.dawoExpected!)) * 100
      : null;
  const yourVerdict = hasEdits
    ? { color: "var(--tone-info, #22d3ee)", word: "your model" }
    : null;
  const saveState = yourView?.saveState ?? "idle";

  // ─── Dual reset controls (founder decision) ──────────────────────────────
  // A saved model is active (rehydrated/just-saved, not yet "Reset to Dawo"-ed).
  const hasSavedModel = Boolean(yourView?.savedModelActive);
  // The current view DIFFERS from the saved model — i.e. there are unsaved edits
  // on top of it. When a saved model is active but the view matches it, there's
  // nothing to revert. (`viewMatchesSaved` is threaded from ValuationTab.)
  const viewDiffersFromSaved = hasSavedModel && !yourView?.viewMatchesSaved;
  // The view DIFFERS from Dawo whenever the user has any live edits (a saved
  // model loaded counts — it's a delta on Dawo) → "Reset to Dawo" is offered.
  const viewDiffersFromDawo = hasEdits;

  // ─── Your-card inputs (the repriced twin). The expected moves on any edit;
  //     the ladder (bear/base/bull) moves only for scenarios the user edited —
  //     driver-only edits leave it null, so we fall back to Dawo's ladder so the
  //     rail still renders with the moved expected. ──────────────────────────
  const yourExpected = hasEdits ? yourView!.expected : null;
  const yourVerdictLabel: string = "FAIR VALUE";
  const yourView_view =
    yourVerdictLabel === "UNDERVALUED" ? "POSITIVE" : yourVerdictLabel === "OVERVALUED" ? "NEGATIVE" : "NEUTRAL";
  const yourBear = (yourView?.bear ?? null) ?? bearPrice;
  const yourBase = (yourView?.base ?? null) ?? targetBase;
  const yourBull = (yourView?.bull ?? null) ?? targetHigh;
  const yourUpsidePct =
    hasEdits && typeof price === "number" && price > 0 && typeof yourExpected === "number"
      ? ((yourExpected - price) / price) * 100
      : null;

  // ─── #2 — the user's distribution overlay (client-side approximation) ──────
  // The server Monte-Carlo can't re-run per keystroke, so approximate the user's
  // density as a Gaussian scenario-mixture on Dawo's OWN x-grid: for each
  // scenario s ∈ {bear, base, bull} with the user's repriced price p_s and weight
  // w_s (their effective odds, else 0.25/0.5/0.25), add w_s·exp(−½·((x−p_s)/σ)²)
  // with bandwidth σ = max((yourBull−yourBear)·0.12, p_base·0.05, 1). Then
  // rescale the whole curve so its max ≈ Dawo's kde.y max (the YAxis is hidden
  // with domain [0, dataMax], so matching peaks makes both visible at comparable
  // height). Only when the user has edits + Dawo has a usable grid.
  const youKde: { x: number[]; y: number[] } | null = (() => {
    if (!hasEdits) return null;
    const dawoX: number[] | undefined = priceDistribution?.kde?.x;
    const dawoYArr: number[] | undefined = priceDistribution?.kde?.y;
    if (!Array.isArray(dawoX) || dawoX.length < 2 || !Array.isArray(dawoYArr) || dawoYArr.length !== dawoX.length) {
      return null;
    }
    const pBear = typeof yourBear === "number" && Number.isFinite(yourBear) ? yourBear : null;
    const pBase = typeof yourBase === "number" && Number.isFinite(yourBase) ? yourBase : null;
    const pBull = typeof yourBull === "number" && Number.isFinite(yourBull) ? yourBull : null;
    if (pBear == null && pBase == null && pBull == null) return null;

    // Effective scenario weights — the user's threaded odds, else 0.25/0.5/0.25.
    const od = yourView?.probabilities;
    const wBear = od && Number.isFinite(od.bear) ? od.bear : 0.25;
    const wBase = od && Number.isFinite(od.base) ? od.base : 0.5;
    const wBull = od && Number.isFinite(od.bull) ? od.bull : 0.25;

    // Bandwidth — wide enough to read as a curve, anchored to the user's spread.
    const spread =
      pBull != null && pBear != null ? (pBull - pBear) * 0.12 : null;
    const baseSig = pBase != null ? pBase * 0.05 : null;
    const sigma = Math.max(spread ?? 0, baseSig ?? 0, 1);

    const comps: Array<{ p: number; w: number }> = [];
    if (pBear != null) comps.push({ p: pBear, w: wBear });
    if (pBase != null) comps.push({ p: pBase, w: wBase });
    if (pBull != null) comps.push({ p: pBull, w: wBull });
    if (!comps.length) return null;

    const yRaw = dawoX.map((x) => {
      let v = 0;
      for (const c of comps) {
        const z = (x - c.p) / sigma;
        v += c.w * Math.exp(-0.5 * z * z);
      }
      return v;
    });
    // Rescale so the user-curve peak ≈ Dawo's peak (shared hidden YAxis).
    const youMax = Math.max(...yRaw);
    const dawoMax = Math.max(...dawoYArr);
    if (!(youMax > 0) || !(dawoMax > 0)) return null;
    const k = dawoMax / youMax;
    return { x: dawoX, y: yRaw.map((v) => v * k) };
  })();

  // ─── A) PINNED OUTPUT ─────────────────────────────────────────────────────
  // Two side-by-side cards (Dawo's view | Your view) using the brief's
  // DawoCallCard template (dense + shared "Fair value" label), a labelled
  // price-probability chart (the "pin" variant) with the Distribution/Ladder
  // toggle anchored top-right and — once edited — the user's "Your view (est.)"
  // density overlaid, and a one-line readout + Reset/Save.
  const distributionAvailable =
    !!priceDistribution &&
    Array.isArray(priceDistribution?.kde?.x) &&
    priceDistribution.kde.x.length >= 2;

  // ─── Choose the overlay: real sim (solid) vs client estimate (dashed) ──────
  // Once the user runs the on-demand Monte Carlo and it's still FRESH (not stale
  // after a later edit), overlay the REAL curve — resampled onto Dawo's grid (the
  // overlay REQUIRES Dawo's kde.x length) and rescaled to Dawo's peak — as a SOLID
  // "Your simulation · N paths" accent. Otherwise, while there are edits, keep the
  // dashed client-side "Your view (est.)". No edits → no overlay.
  const userSim = yourView?.userSim ?? null;
  const dawoKdeX: number[] | null = Array.isArray(priceDistribution?.kde?.x) ? priceDistribution.kde.x : null;
  const dawoKdeYMax: number | null =
    Array.isArray(priceDistribution?.kde?.y) && priceDistribution.kde.y.length
      ? Math.max(...priceDistribution.kde.y)
      : null;
  const simOverlay: { x: number[]; y: number[]; label?: string } | null = (() => {
    if (!userSim || userSim.stale || !dawoKdeX || dawoKdeYMax == null) return null;
    const y = resampleOnto(dawoKdeX, userSim.kde, dawoKdeYMax);
    if (!y) return null;
    return {
      x: dawoKdeX,
      y,
      label: `Your simulation · ${userSim.samplesCount.toLocaleString()} paths`,
    };
  })();
  // Real fresh sim → solid; else the dashed estimate (when edited); else nothing.
  const chosenOverlay = simOverlay ?? (hasEdits ? youKde : null);
  const overlayIsDashed = simOverlay == null; // estimate is provisional (dashed)

  const pinChart =
    pinMode === "distribution" && distributionAvailable ? (
      // #1 — the "pin" variant = compact card sizing WITH the legible labels
      // restored (x-axis price ticks, Low/Most-likely/High/Now reference labels,
      // Bear/Base/Bull anchor legend) and a taller plot to fit them. #2 — when
      // the user has edits, overlay either the REAL "Your simulation" curve
      // (solid, after Run simulation) or the client-side "Your view (est.)"
      // estimate (dashed, while dragging) as a single accent curve + mini-legend.
      <ScenarioDistribution
        variant="pin"
        distribution={priceDistribution}
        currentPrice={price}
        bullPrice={targetHigh}
        basePrice={targetBase}
        bearPrice={bearPrice}
        overlay={chosenOverlay}
        overlayDashed={overlayIsDashed}
      />
    ) : (
      // Ladder mode (or distribution unavailable) — a compact bull/base/bear
      // bar set so the pin never shows an empty hole.
      <ScenarioBars
        bullPrice={targetHigh}
        basePrice={targetBase}
        bearPrice={bearPrice}
        currentPrice={price}
        expectedPrice={expectedPrice}
      />
    );

  // #4 — the Distribution/Ladder toggle, relocated onto the chart's top-right
  // corner (it used to live in the now-deleted header line). Small + tokenized;
  // absolutely positioned by the chart wrapper below.
  const chartModeToggle = distributionAvailable ? (
    <div
      style={{
        position: "absolute",
        top: 8,
        right: 8,
        zIndex: 3,
        display: "inline-flex",
        gap: 2,
        border: "1px solid var(--border)",
        borderRadius: 6,
        padding: 2,
        background: "var(--card2, var(--card))",
      }}
    >
      {(["distribution", "ladder"] as const).map((m) => (
        <button
          key={m}
          type="button"
          onClick={() => setPinMode(m)}
          style={{
            fontSize: "0.66rem",
            fontWeight: 600,
            textTransform: "capitalize",
            color: pinMode === m ? "var(--text)" : "var(--muted)",
            background: pinMode === m ? "var(--card, var(--card2))" : "transparent",
            border: "none",
            borderRadius: 4,
            padding: "2px 8px",
            cursor: "pointer",
            fontFamily: "inherit",
          }}
        >
          {m}
        </button>
      ))}
    </div>
  ) : null;

  // ─── "Run simulation" button — the on-demand REAL Monte Carlo ──────────────
  // The live overlay above is a client-side ESTIMATE; this button fires the
  // server Monte Carlo over the user's edited assumptions, swapping the dashed
  // estimate for a SOLID "Your simulation · N paths" curve. Anchored BOTTOM-RIGHT
  // of the chart wrapper: the Distribution/Ladder toggle owns the top-right, the
  // percentile ref-labels sit along the top, and the Bear/Base/Bull legend is
  // bottom-CENTER — bottom-right clears all three. Shown only in distribution
  // mode + when Dawo has a usable distribution + once the user has edits. States:
  //   • simLoading       → "Simulating…" (disabled, pulsing)
  //   • no sim OR stale  → "Run simulation" (enabled)
  //   • fresh sim        → "✓ Simulated" (quiet, disabled)
  const simLoading = !!yourView?.simLoading;
  const simIsFresh = !!userSim && !userSim.stale;
  const simButtonEnabled = hasEdits && !simLoading && (!userSim || userSim.stale);
  const simButton =
    pinMode === "distribution" && distributionAvailable && hasEdits ? (
      <button
        type="button"
        onClick={() => simButtonEnabled && dispatch({ action: "run_simulation", symbol })}
        disabled={!simButtonEnabled}
        title={
          simLoading
            ? "Running the Monte Carlo over your edited assumptions…"
            : simIsFresh
              ? "Your simulation is current — edit a slider to run it again"
              : "Run a real Monte Carlo over your edited assumptions (replaces the live estimate)"
        }
        style={{
          position: "absolute",
          bottom: 8,
          right: 8,
          zIndex: 3,
          display: "inline-flex",
          alignItems: "center",
          gap: 6,
          fontSize: "0.68rem",
          fontWeight: 600,
          fontFamily: "inherit",
          color: simIsFresh ? "var(--muted)" : simLoading ? "var(--accent)" : "var(--accent)",
          background: simIsFresh ? "var(--card2, var(--card))" : "var(--accent-bg, var(--card2))",
          border: `1px solid ${simIsFresh ? "var(--border)" : "var(--accent-border, var(--border))"}`,
          borderRadius: 7,
          padding: "4px 10px",
          cursor: simButtonEnabled ? "pointer" : "default",
          opacity: simLoading ? 0.8 : 1,
        }}
      >
        {simLoading ? (
          <>
            {/* Scoped, reduced-motion-safe pulse for the loading dot (the @media
                rule disables the animation; the dot stays visible, just static).
                Kept inline so this lives entirely in IdeaLab — no globals.css. */}
            <style>{`
              @keyframes ideaSimPulse { 0%,100% { opacity: 0.35; } 50% { opacity: 1; } }
              .rd-sim-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--accent); display: inline-block; animation: ideaSimPulse 1s ease-in-out infinite; }
              @media (prefers-reduced-motion: reduce) { .rd-sim-dot { animation: none; } }
            `}</style>
            <span className="rd-sim-dot" aria-hidden />
            Simulating…
          </>
        ) : simIsFresh ? (
          "✓ Simulated"
        ) : (
          "Run simulation"
        )}
      </button>
    ) : null;

  const scrollOutput = (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      {/* #5 — the "Live output — stays pinned…" header line was removed (it wasted
          prime vertical space and is now redundant). The twin cards lead; the
          Distribution/Ladder toggle moved onto the chart (#4). */}

      {/* The comparison triad — Dawo · Your · Street — three compact DawoCallCards
          so the call reads apples-to-apples (verdict chip → fair value/consensus →
          $ → % → bear/base/bull rail). Order is always Dawo | Your(or placeholder)
          | Street so the layout is stable as edits land. The Your slot is always
          present (a dashed placeholder until the user edits) and the Street card
          appears only when a usable consensus exists — when it's absent the grid
          gracefully drops to the 2-up Dawo | Your layout. 3-up on desktop, all
          stacked on mobile. Accents: Dawo blue · Your info/cyan · Street muted. */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: isMobile ? "1fr" : hasStreet ? "1fr 1fr 1fr" : "1fr 1fr",
          gap: 10,
          alignItems: "stretch",
        }}
      >
        {/* #3 — both twins are dense (single-line row 1) and show the SAME
            "Fair value" label so they read apples-to-apples: verdict chip →
            "Fair value" → $price → upside% → bear/base/bull rail. */}
        <FairValueTile
          symbol={symbol}
          view={view}
          conviction={conviction}
          currentPrice={price}
          baseTargetPrice={driverAtTrend ?? headlineTarget}
          baseScenarioPrice={targetBase}
          isBlended={headlineIsProbWeighted}
          bearPrice={bearPrice}
          bullPrice={targetHigh}
          upsidePct={driverAtTrend != null ? (price ? driverAtTrend / price - 1 : null) : dawoUpsidePct}
          viewLabel={driverAtTrend != null ? "Dawo's read" : "Dawo's view"}
          accentColor="dawo"
          dense
          fairValueLabel="Fair value"
          headerNote={driverAtTrend != null
            ? <span data-testid="published-number-note" style={{ fontSize: "0.62rem", fontWeight: 700, letterSpacing: "0.06em", textTransform: "uppercase", color: "var(--accent-text, var(--accent))" }}>the driver read</span>
            : undefined}
          railNote={driverAtTrend != null
            ? <span data-testid="driver-led-rail">
                At trend, every line on its own
                {driverRead?.bar != null && driverRead.label ? <> · the price needs {driverRead.unit === "ratio" ? `${(driverRead.bar * 100).toFixed(1)}%` : `${driverRead.bar >= 0 ? "+" : ""}${(driverRead.bar * 100).toFixed(0)}%`} on {driverRead.label}</> : null}
                {headlineTarget != null ? <> · the market-anchored prior {`$${headlineTarget.toLocaleString(undefined, { maximumFractionDigits: 0 })}`}</> : null}
              </span>
            : undefined}
        />
        {hasEdits ? (
          <FairValueTile
            symbol={symbol}
            view={yourView_view}
            conviction={null}
            currentPrice={price}
            baseTargetPrice={yourExpected}
            baseScenarioPrice={yourBase}
            isBlended={false}
            bearPrice={yourBear}
            bullPrice={yourBull}
            upsidePct={yourUpsidePct}
            viewLabel="Your view"
            viewLinkHref={null}
            accentColor="you"
            dense
            fairValueLabel="Fair value"
            // Header parity — a muted "Your model" chip mirrors Dawo's conviction
            // chip so the two card headers are structurally symmetric.
            headerNote={
              <span
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  fontSize: "0.6rem",
                  fontWeight: 700,
                  color: "var(--text-2)",
                  padding: "2px 7px",
                  borderRadius: 4,
                  background: "var(--card2, var(--card))",
                  border: "1px solid var(--border)",
                  letterSpacing: "0.06em",
                  whiteSpace: "nowrap",
                  textTransform: "uppercase",
                }}
              >
                Your model
              </span>
            }
          />
        ) : (
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              textAlign: "center",
              padding: "16px 18px",
              border: "1px dashed var(--border)",
              borderRadius: 12,
              color: "var(--muted)",
              fontSize: "0.78rem",
              lineHeight: 1.5,
              minHeight: 96,
            }}
          >
            Edit any layer below to build your view — it appears here against Dawo&rsquo;s.
          </div>
        )}
        {/* Street — the third, muted reference twin: the sell-side consensus mean
            ($) with low/high as its bear/base/bull rail. Same dense apples-to-
            apples template (verdict chip → "Consensus" → $ → % → rail). No
            conviction (consensus has none) and no thesis link (it's external).
            Rendered only when a usable consensus exists; else the grid stays 2-up. */}
        {hasStreet && (
          <FairValueTile
            symbol={symbol}
            view={streetView}
            conviction={null}
            currentPrice={price}
            baseTargetPrice={streetMean}
            baseScenarioPrice={streetMean}
            isBlended={false}
            bearPrice={streetLow}
            bullPrice={streetHigh}
            upsidePct={streetUpsidePct}
            viewLabel="Street"
            viewLinkHref={null}
            accentColor="street"
            dense
            fairValueLabel="Consensus"
            // Muted analyst-count note (mirrors Dawo's conviction-chip slot) so the
            // three card headers stay structurally symmetric.
            headerNote={
              <span
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  fontSize: "0.6rem",
                  fontWeight: 700,
                  color: "var(--muted)",
                  padding: "2px 7px",
                  borderRadius: 4,
                  background: "var(--card2, var(--card))",
                  border: "1px solid var(--border)",
                  letterSpacing: "0.06em",
                  whiteSpace: "nowrap",
                  textTransform: "uppercase",
                }}
              >
                {streetHeaderNote}
              </span>
            }
          />
        )}
      </div>

      {/* The price-probability chart (Dawo's distribution + the user's overlay
          when edited), with the Distribution/Ladder toggle anchored top-right and
          the "Run simulation" button bottom-left (so they never collide). */}
      <div style={{ position: "relative" }}>
        {chartModeToggle}
        {pinChart}
        {simButton}
      </div>

      {/* "What changed" — the driver-by-driver "why you differ" detail, now a
          collapsed-by-default expander (it was a standalone always-open bottom
          panel that duplicated the pin's Your card + readout). Reuses YourViewCard
          INSIDE the <details> so the breakdown is one click away, not a permanent
          second copy. Only once the user has edits. */}
      {hasEdits && (
        <details className="rd-motion" style={{ marginTop: 2 }}>
          <summary
            style={{
              cursor: "pointer",
              listStyle: "none",
              fontSize: "0.74rem",
              fontWeight: 600,
              color: "var(--text-2)",
              padding: "6px 0",
              userSelect: "none",
            }}
          >
            What changed — your drivers vs Dawo ▾
          </summary>
          <YourViewCard symbol={symbol} yourView={yourView!} currentPrice={price} />
        </details>
      )}
    </div>
  );

  // The PINNED strip — the ONLY sticky part of the output. The cards + chart
  // above scroll away as you edit; this thin live-output row (Your view · Dawo ·
  // Δ · verdict + Reset/Save) stays pinned so the headline + actions are always
  // in view while you work the controls below.
  const pinnedStrip = (
    <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
      {/* One-line readout + Reset / Save. Before any edit, the readout is muted
          ("edit below…") but the buttons still anchor the strip. */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 12,
          flexWrap: "wrap",
          fontSize: "0.78rem",
          color: "var(--text-2)",
          paddingTop: 2,
        }}
      >
        {hasEdits && yourView!.expected != null ? (
          <div style={{ display: "flex", alignItems: "baseline", gap: 10, flexWrap: "wrap", minWidth: 0 }}>
            <span>
              Your view{" "}
              <b className="rd-num" style={{ color: "var(--accent)", fontSize: "0.95rem" }}>
                ${Math.round(yourView!.expected!)}
              </b>
            </span>
            {yourView!.dawoExpected != null && (
              <span>
                · Dawo <b className="rd-num">${Math.round(yourView!.dawoExpected!)}</b>
              </span>
            )}
            {youDelta != null && (
              <span>
                ·{" "}
                <span
                  className="rd-num"
                  style={{
                    fontWeight: 600,
                    color:
                      youDelta > 0.5 ? "var(--tone-good)" : youDelta < -0.5 ? "var(--tone-bad)" : "var(--muted)",
                  }}
                >
                  {youDelta >= 0 ? "+" : ""}
                  {youDelta.toFixed(1)}%
                </span>{" "}
                vs Dawo
              </span>
            )}
            {yourVerdict && (
              <span>
                · Your verdict{" "}
                <b style={{ color: yourVerdict.color }}>{yourVerdict.word}</b>
              </span>
            )}
          </div>
        ) : (
          <span style={{ color: "var(--muted)" }}>
            Edit any layer below — your repriced view appears here against Dawo&rsquo;s.
          </span>
        )}

        {/* Reset controls + Save — anchored to the pin. The founder decision:
            offer TWO distinct resets when a saved model is active. Both are
            quiet secondaries (let them wrap at narrow widths via the strip's
            flexWrap); Save is the primary accent.
              • "Revert to saved" (revert_to_saved bus) — drop only the unsaved
                session edits, return to the user's saved model. Shown only when
                a saved model is active AND the view differs from it.
              • "Reset to Dawo" (reset_view bus) — clear EVERYTHING (unsaved edits
                AND the saved model for this session) → Dawo's published call.
                Shown whenever the view differs from Dawo (any live edit). */}
        <div style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          {hasSavedModel && viewDiffersFromSaved && (
            <button
              type="button"
              onClick={() => dispatch({ action: "revert_to_saved", symbol })}
              title={
                yourView?.savedExpected != null
                  ? `Discard your unsaved edits and return to your saved model ($${Math.round(yourView.savedExpected)})`
                  : "Discard your unsaved edits and return to your saved model"
              }
              style={{
                fontSize: "0.72rem",
                fontWeight: 600,
                color: "var(--muted)",
                background: "transparent",
                border: "1px solid var(--border)",
                borderRadius: 7,
                padding: "5px 11px",
                cursor: "pointer",
                fontFamily: "inherit",
                whiteSpace: "nowrap",
              }}
            >
              Revert to saved
            </button>
          )}
          <button
            type="button"
            onClick={() => dispatch({ action: "reset_view", symbol })}
            disabled={!viewDiffersFromDawo}
            title="Clear everything — unsaved edits and your saved model for this session — back to Dawo's published call"
            style={{
              fontSize: "0.72rem",
              fontWeight: 600,
              color: viewDiffersFromDawo ? "var(--muted)" : "var(--border-strong, var(--muted))",
              background: "transparent",
              border: "1px solid var(--border)",
              borderRadius: 7,
              padding: "5px 11px",
              cursor: viewDiffersFromDawo ? "pointer" : "default",
              opacity: viewDiffersFromDawo ? 1 : 0.5,
              fontFamily: "inherit",
              whiteSpace: "nowrap",
            }}
          >
            Reset to Dawo
          </button>
          <button
            type="button"
            onClick={() => dispatch({ action: "save_view", symbol })}
            disabled={!hasEdits || saveState === "saving"}
            title="Save your reworked model to your account"
            style={{
              fontSize: "0.72rem",
              fontWeight: 600,
              color: saveState === "saved" ? "var(--tone-good)" : "#fff",
              background: saveState === "saved" ? "var(--tone-good-bg, var(--accent))" : "var(--accent)",
              border: `1px solid ${saveState === "saved" ? "var(--tone-good-border, var(--accent))" : "var(--accent)"}`,
              borderRadius: 7,
              padding: "5px 12px",
              cursor: !hasEdits || saveState === "saving" ? "default" : "pointer",
              opacity: !hasEdits ? 0.5 : saveState === "saving" ? 0.7 : 1,
              fontFamily: "inherit",
              whiteSpace: "nowrap",
            }}
          >
            {saveState === "saving" ? "Saving…" : saveState === "saved" ? "✓ Saved" : "Save my model"}
          </button>
        </div>
      </div>
      {saveState === "error" && (
        <div style={{ fontSize: "0.7rem", color: "var(--tone-bad)" }}>Couldn&rsquo;t save — try again.</div>
      )}
    </div>
  );

  // A thin "edit below → reprices live" hint between the pin and the controls.
  const editHint = (
    <div
      style={{
        fontSize: "0.74rem",
        color: "var(--muted)",
        display: "flex",
        alignItems: "center",
        gap: 6,
      }}
    >
      <span aria-hidden>↓</span>
      <span>Edit any layer — the panel above reprices live.</span>
    </div>
  );

  // ─── Batch 1 — "Record your call" card (collapsed → expands inline) ────────
  // `groundedSignals` proxy: a user who reprices in the Lab engaged deeply, so
  // mirror the hero's "evidence seen" substrate with the count of layers they
  // edited (yourView.changed), floored at 3 so it's never 0 (a deliberate
  // reprice is always a considered conviction). The sub copy connects their
  // repriced number to Dawo's so the "make it a call?" prompt is grounded.
  const editedLayerCount = Array.isArray(yourView?.changed) ? yourView!.changed.length : 0;
  const recordGroundedSignals = Math.max(editedLayerCount, 3);
  const recordSub = (() => {
    const yv = hasEdits && typeof yourView?.expected === "number" ? yourView!.expected : null;
    const dv =
      typeof yourView?.dawoExpected === "number"
        ? yourView!.dawoExpected
        : typeof headlineTarget === "number"
          ? headlineTarget
          : null;
    if (yv != null && dv != null) {
      return `Your reworked view lands at $${Math.round(yv)} vs Dawo's $${Math.round(dv)}. Author the call — Dawo keeps the record and tells you if the facts change.`;
    }
    return "You've reworked the model — turn it into a call you can stand behind. Dawo keeps the record and tells you if the facts change.";
  })();

  const recordCallCard = (
    <section
      className="rd-motion"
      style={{
        background: "var(--card)",
        border: "1px solid var(--border-strong, var(--border))",
        borderRadius: 12,
        overflow: "hidden",
      }}
    >
      {/* Header / toggle — "You've built your own view — make it a call?" The
          whole header is the button that expands the inline capture form. */}
      <button
        type="button"
        onClick={() => setRecordCallOpen((v) => !v)}
        aria-expanded={recordCallOpen}
        style={{
          width: "100%",
          display: "flex",
          alignItems: "flex-start",
          gap: 12,
          textAlign: "left",
          background: "transparent",
          border: "none",
          padding: "14px 16px",
          cursor: "pointer",
          fontFamily: "inherit",
        }}
      >
        <div style={{ display: "flex", flexDirection: "column", gap: 3, minWidth: 0, flex: 1 }}>
          <span
            className="rd-display rd-sechead"
            style={{ fontSize: "0.95rem", fontWeight: 700, color: "var(--text)", letterSpacing: "-0.01em" }}
          >
            You&rsquo;ve built your own view — make it a call?
          </span>
          <span style={{ fontSize: "0.76rem", color: "var(--muted)", lineHeight: 1.5 }}>
            {recordSub}
          </span>
        </div>
        <span
          style={{
            flexShrink: 0,
            display: "inline-flex",
            alignItems: "center",
            gap: 6,
            fontSize: "0.78rem",
            fontWeight: 600,
            color: "var(--accent-text, var(--accent))",
            whiteSpace: "nowrap",
            marginTop: 1,
          }}
        >
          Record your call {recordCallOpen ? "▴" : "→"}
        </span>
      </button>

      {/* The inline capture — the EXACT hero record + form, so a call logged
          here accumulates into the same record and the hero ⇄ Lab stay in sync.
          `triggerProvenance="pull"` keeps the price-trim nudge off (a reprice is
          a considered conviction); the grounded-signals proxy reflects the depth
          of the Lab engagement. */}
      {recordCallOpen && (
        <div
          style={{
            padding: "0 16px 16px",
            borderTop: "1px solid var(--border-soft, var(--border))",
            paddingTop: 14,
          }}
        >
          <YourConvictions
            symbol={symbol}
            triggerProvenance="pull"
            groundedSignals={recordGroundedSignals}
          />
        </div>
      )}
    </section>
  );

  // ─── B) CONTROL STACK ─────────────────────────────────────────────────────
  // Frame (read) rendered here, then the flat editable sections (Method weights
  // → Scenarios & catalysts → Assumptions → Scenario odds) from ValuationTab's
  // labMode. The methodology narratives still live in the Brief's Why section —
  // the editable "Scenarios & catalysts" replaces the read-only walkthrough here.
  const controlStack = (
    // #3 — tighter inter-section rhythm (gap 28→20): the stack is denser without
    // feeling cramped, recovering vertical space the founder flagged.
    <div style={{ display: "flex", flexDirection: "column", gap: 20, minWidth: 0 }}>
      {/* The editable funnel FIRST (edit-first playground) — method weights ·
          catalysts · assumptions · odds. ValuationTab in labMode renders these as
          flat labelled sections and reuses its OWN reprice/Compare/save handlers
          (Reset/Save dispatch up to it via the bus from the pin). */}
      <ValuationTab
        data={data}
        lazyLoad={lazyLoad}
        symbol={symbol}
        onAskDawo={onAskDawo}
        autoExpand
        labMode
        onYourViewChange={(v) => {
          setYourView(v);
          onYourViewChange?.(v);
        }}
      />

      {/* Frame — read-only context, demoted to the BOTTOM. It's the least-editable
          layer (just light overrides + Ask-Dawo re-frame), so it sits below the
          editable sections as reference; keeping the controls directly under the
          pinned output makes the Lab read edit-first. */}
      {/* #3 — Frame uses the SAME section/title rhythm as the LabSections above
          (gap 10 / title-block gap 2 / `rd-display rd-sechead` title) so all five
          sections read as one consistent, parallel stack. */}
      <section style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
          <span
            className="rd-display rd-sechead"
            style={{ fontSize: "0.95rem", fontWeight: 700, color: "var(--text)", letterSpacing: "-0.01em" }}
          >
            Frame
          </span>
          <span style={{ fontSize: "0.74rem", color: "var(--muted)", lineHeight: 1.5 }}>
            🔒 Dawo&rsquo;s framing · re-frame via chat
          </span>
        </div>
        {/* #6 — hide the Frame's read-only "Method weights" bar in the Lab: the
            editable "Method weights — drag the blend" control above (ValuationTab
            labMode) renders the same weights, so the read-only bar is redundant. */}
        <MethodologyFrame frame={modelingFrame} approachDescription={approachText} hideWeights />
      </section>

      {/* ─── Batch 1 (the wedge) — "Record your call" ───────────────────────────
          The Lab lets the user reprice their OWN model; this closes the loop by
          letting them author a STANCE on it. A collapsed card by default that
          expands inline (and AUTO-expands once they "Save my model" — the
          strongest "I have a view" signal). Reuses the EXACT hero capture
          (YourConvictions → ConvictionCapture), so a call logged here lands in
          the same record and the hero ⇄ Lab stay in sync (via the
          `dawo-conviction-committed` broadcast the capture already fires).
          Research-not-advice: the USER authors the call; Dawo keeps the record.
          `triggerProvenance="pull"` — a deliberate reprice is a CONSIDERED
          conviction, never a price trigger (keeps the price-trim nudge OFF). */}
      {recordCallCard}
    </div>
  );

  // ─── C) The deep "why you differ" detail moved UP into `scrollOutput` as a
  //     collapsed-by-default "What changed" expander (after the chart), so it's
  //     one click away instead of an always-open bottom panel duplicating the
  //     pin. The standalone bottom `belowDetail` panel was removed. ───────────

  return (
    // #1 — right gutter: the Lab content (3-up triad cards, the full-width
    // method-weight bar with its right-aligned $ contributions, the "Blended
    // fair value … matches analyst base" line) used to clip at the board
    // column's right edge because this zone carries ZERO horizontal padding.
    // Add a symmetric horizontal gutter (a touch more on the right) so nothing
    // reaches the edge. Scoped to the Lab outer container only — the Brief
    // renders in a different SymbolPage branch (activeArea==="brief") and is
    // unaffected. All inner elements are width:100% of THIS padded box (no
    // negative margins escape it), so they now sit inside the gutter too.
    <div className="rd-motion" style={{ padding: "4px 18px 32px 14px" }}>
      {/* Vertical layout: the comparison triad + chart (`scrollOutput`) lead but
          scroll away as you edit; ONLY the thin live-output strip (`pinnedStrip`
          — Your view · Dawo · Δ · verdict + Reset/Save) stays pinned, so editing
          gets the vertical space while the headline + actions stay in view. The
          "what changed" detail now lives as a collapsed expander inside
          `scrollOutput` (after the chart); the control stack runs full-width
          below. On mobile nothing sticks (same shape, just leads). */}
      {isMobile ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
          {scrollOutput}
          {pinnedStrip}
          {editHint}
          {controlStack}
        </div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
          {scrollOutput}
          <div
            style={{
              position: "sticky",
              top: 56,
              zIndex: 2,
              background: "var(--bg)",
              paddingTop: 8,
              paddingBottom: 10,
              borderBottom: "1px solid var(--border-soft, var(--border))",
            }}
          >
            {pinnedStrip}
          </div>
          {editHint}
          {controlStack}
        </div>
      )}
    </div>
  );
}
