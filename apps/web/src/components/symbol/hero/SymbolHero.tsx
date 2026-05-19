"use client";

/**
 * SymbolHero — Phase 7.1 above-the-fold for the per-symbol page.
 *
 * Stacked-row layout (replaces the earlier 3-column compass grid):
 *
 *   Row 1   IdentityRow      — ticker · name · sector · actions (held)
 *   Row 2   MarketStateRow   — price · day change · 52w rail · mkt cap
 *   Row 2b  PositionStrip    — held only: shares · value · P&L · weight
 *   Row 3   Price chart │ ViewPanel   — 2-col split
 *   Row 4   TargetStrip     — full-width spine: Bear→Now→Base→Cons→Str
 *
 * Pulls all numeric inputs from the loose `/analyst/research` shape,
 * degrading to "—" when a field is null. The compass is gone; target
 * strip + ViewGauge carry the signature-visual load per Phase 7.1.
 */

import React, { useEffect, useMemo, useState } from "react";
import {
  HeroPriceChart,
  type PriceMarker,
  type PriceRow,
  type ChartRange,
  computeRangeReturn,
} from "./HeroPriceChart";
import { buildPriceEvents } from "./priceEventClassifier";
import { IdentityRow } from "./IdentityRow";
import { MarketStateRow } from "./MarketStateRow";
import { PositionStrip } from "./PositionStrip";
import { ViewPanel } from "./ViewPanel";
import { ViewRibbon } from "./ViewRibbon";
// Phase V1 — NextCatalystChip merged into ViewRibbon as inline chip.
// Component file kept for the mobile path's ViewPanel which still
// references it.
import { TargetStrip } from "./TargetStrip";
import { ConsensusSparklines } from "./ConsensusSparklines";
import { StaleVerdictBanner } from "./StaleVerdictBanner";
import { RebasedHeroCaption } from "./RebasedHeroCaption";
import { FramingNote } from "./FramingNote";
import type { HoldingSnapshot } from "@/lib/signals";
import { streetRatingLabel } from "@/lib/signals";
import { useIsMobile } from "@/lib/useIsMobile";
import { getConsensusTrend, type ConsensusTrendResponse } from "@/lib/client";

export type SymbolHeroProps = {
  symbol: string;
  /** /analyst/research response (loose — extracted below). */
  data: any;
  /** Price history for the left-column chart. */
  priceSeries: PriceRow[];
  /** User's position, when held. Drives PositionStrip + action buttons. */
  holding?: HoldingSnapshot | null;
  /** Pass-through to the catalyst pill click. */
  onCatalystClick?: () => void;
  /** Refresh portfolio after edit/delete (PositionActions). */
  onRefresh?: () => void;
  /** Dismiss the slide-over after delete (PositionActions). */
  onClose?: () => void;
  /** Phase J2 — past earnings rows (lazy `earnings_history`) for chart event dots. */
  earningsHistory?: any[] | null;
  /** Phase J2 — guidance trajectory (lazy `guidance_trajectory`) paired with
   *  earnings rows index-wise to surface `raise/cut` dots. */
  guidanceTrajectory?: any | null;
  /** When the price-history fetch hit a recoverable auth-expiry, surfaces
   *  a re-auth prompt in the chart instead of the empty-state message. */
  priceSeriesError?: "auth" | null;
  /** Reanalyse state machine (queued → polling → ready/timeout). When
   *  provided, StaleVerdictBanner subscribes to it so the user sees live
   *  progress instead of a stuck "Refresh queued" toast. */
  reanalysis?: {
    status: "idle" | "queued" | "polling" | "ready" | "timeout" | "blocked";
    startedAt: number | null;
    runId: string | null;
    error: string | null;
  };
  /** Imperative reanalyse trigger from useSymbolData. When provided,
   *  StaleVerdictBanner uses it (instead of calling the API directly)
   *  so polling can pick up the result and refresh the page in place. */
  triggerReanalysis?: () => Promise<void>;
};

// Phase 7.38 — the range-first hero is a desktop-only experience. On
// narrow screens the full-width chart + TargetStrip + ViewRibbon stack
// would dominate at the cost of the mobile user's thumb-reach real
// estate. Keep the 1.6fr|1fr grid (chart + ViewPanel) on mobile as a
// proven fallback until we've validated a small-screen redesign.
const DESKTOP_BREAKPOINT_PX = 768;

function useIsDesktop(): boolean {
  const [isDesktop, setIsDesktop] = useState(false);
  useEffect(() => {
    if (typeof window === "undefined") return;
    const mq = window.matchMedia(`(min-width: ${DESKTOP_BREAKPOINT_PX}px)`);
    const update = () => setIsDesktop(mq.matches);
    update();
    mq.addEventListener("change", update);
    return () => mq.removeEventListener("change", update);
  }, []);
  return isDesktop;
}

function toneForView(view?: string | null): string {
  const v = String(view || "").toUpperCase();
  if (v === "POSITIVE" || v === "BUY") return "var(--tone-good, #4ade80)";
  if (v === "NEGATIVE" || v === "SELL") return "var(--tone-bad, #f87171)";
  return "var(--tone-warn, #fbbf24)";
}

export function SymbolHero({
  symbol,
  data,
  priceSeries,
  holding,
  onCatalystClick,
  onRefresh,
  onClose,
  earningsHistory,
  guidanceTrajectory,
  priceSeriesError,
  reanalysis,
  triggerReanalysis,
}: SymbolHeroProps) {
  const research = data?.research || {};
  const ck = research?.checklist_json || data?.checklist_json || {};

  // Identity
  const name: string | null = research?.name || holding?.company_name || null;
  const sector: string | null = research?.sector || holding?.sector || null;
  const industry: string | null = research?.industry || null;
  const isEtf: boolean = Boolean(research?.is_etf || data?.is_etf);

  // Market state
  // Phase 7.24/Bug 2 — live-price cascade. Prefer the quote injected by
  // useSymbolData from /engines/price-snapshot (real-time Finnhub/FMP hit)
  // over `holding.mkt_price` (populated by broker sync / portfolio ingestion
  // and can lag by hours). If we picked `holding.mkt_price` first the
  // displayed number would differ depending on whether the user entered
  // this page from Portfolio (holding present) vs Research (holding null)
  // — same URL, same stock, two numbers. Always show the live snapshot.
  // `holding.mkt_price` stays available as a last-resort fallback for when
  // the live endpoint is unreachable.
  const livePrice: number | null =
    data?.price_snapshot?.price ??
    research?.price_snapshot?.price ??
    data?.price_snapshot?.close ??
    research?.price_snapshot?.close ??
    (typeof holding?.mkt_price === "number" ? holding.mkt_price : null) ??
    null;
  const price: number | null = livePrice;
  // Analysis-time price (from when the LA ran) — preserved by useSymbolData so
  // we can show "Analyzed at $X (N hours ago)" microcopy when drift is material.
  const analysisPrice: number | null =
    data?.price_snapshot?.analysis_price ??
    research?.price_snapshot?.analysis_price ??
    null;
  const analysisTs: string | null =
    data?.price_snapshot?.analysis_ts ??
    research?.price_snapshot?.analysis_ts ??
    research?.as_of ??
    null;
  const dayChangePct: number | null =
    data?.price_snapshot?.change_pct_1d ??
    research?.price_snapshot?.change_pct_1d ??
    holding?.day_change_pct ??
    null;
  const high52: number | null = research?.price_snapshot?.["52w_high"] ?? null;
  const low52: number | null = research?.price_snapshot?.["52w_low"] ?? null;
  const marketCap: number | null = research?.price_snapshot?.market_cap ?? null;

  // 2026-05-15 — chart range lifted from HeroPriceChart so MarketStateRow
  // can show a window-matched return (e.g. "+35% 1Y" instead of just
  // "today's change"). When the user clicks 1M / 3M / 6M / 1Y / 5Y on
  // the chart, the percentage next to the price updates to match.
  const [chartRange, setChartRange] = useState<ChartRange>("1y");
  const windowChangePct: number | null = useMemo(
    () => computeRangeReturn(priceSeries, chartRange),
    [priceSeries, chartRange],
  );
  const windowLabel: string = chartRange.toUpperCase(); // "1Y", "3M", etc.

  // 90-day rating-trend badge for the TargetStrip consensus marker.
  // Fires one /engines/consensus-trend/{symbol} call per symbol page;
  // backend cache is 5 min so the ConsensusTrendPanel on the Valuation
  // tab reuses the same response.
  const [consensusTrend, setConsensusTrend] = useState<ConsensusTrendResponse | null>(null);
  useEffect(() => {
    let cancelled = false;
    getConsensusTrend(symbol)
      .then((res) => {
        if (!cancelled && res?.ok) setConsensusTrend(res);
      })
      .catch(() => {
        /* silent — badge just doesn't render */
      });
    return () => {
      cancelled = true;
    };
  }, [symbol]);

  const ratingTrend90d = useMemo(() => {
    const hist = consensusTrend?.rating_history || [];
    if (hist.length < 3) return null;
    const past = hist[0]; // 3 months ago
    const current = hist[2]; // current
    if (past.partial) return null;
    const totalOf = (s: typeof past) =>
      (s.strong_buy || 0) + (s.buy || 0) + (s.hold || 0) + (s.sell || 0) + (s.strong_sell || 0);
    const pastTotal = totalOf(past);
    const curTotal = totalOf(current);
    if (pastTotal < 5 || curTotal < 5) return null;
    const buyShare = (s: typeof past) => ((s.strong_buy || 0) + (s.buy || 0)) / totalOf(s);
    const deltaPp = (buyShare(current) - buyShare(past)) * 100;
    if (Math.abs(deltaPp) < 0.5) return null;
    const labelBefore = streetRatingLabel(past.consensus_rating).toUpperCase();
    const labelAfter = streetRatingLabel(current.consensus_rating).toUpperCase();
    const changed = labelBefore !== labelAfter && labelBefore !== "—" && labelAfter !== "—";
    return {
      delta_pp: deltaPp,
      label_before: changed ? labelBefore : null,
      label_after: changed ? labelAfter : null,
    };
  }, [consensusTrend]);

  // Dawo call
  const serverView: string = research?.analyst_view || research?.view || "NEUTRAL";
  const conviction: number | null = research?.conviction ?? null;

  // Targets — Dawo-first cascade.
  // Phase 7.2: the headline "Dawo target" is `target_range.expected` when
  // present — a probability-weighted blend of bull/base/bear from the
  // reconciled verdict. Legacy rows (flag-off, pre-2026-04-19) don't have
  // `expected` and fall through to the DCF base case.
  // NEVER fall through to `ck.sell_side_pt` — that's consensus, and
  // masquerading it as Dawo's base produced the UBER contradiction
  // ("NEGATIVE + $105 BASE + +50% upside" with BASE and CONSENSUS
  // pinned at the same point).
  const scenariosRaw = data?.scenarios || ck?.scenarios || {};
  const tr: any = data?.target_range || research?.target_range || null;

  // Prob-weighted expected price (Phase 7.2 headline) — null on legacy rows.
  const expectedPrice: number | null =
    tr?.expected ?? ck?.expected_price ?? null;

  // Phase 7.2c — triad source label ("segment_weighted" = SOTP, "aggregate_dcf"
  // = single-company DCF fallback). Legacy rows lack this — ViewPanel
  // degrades to "DCF base" in that case.
  const triadSource: string | null = ck?.triad_source ?? null;

  // Phase 7.7d — modeling_frame.business_model (surfaced in IdentityRow).
  // Legacy rows + ETFs lack scenario_detail entirely, so the pill is hidden.
  const businessModel: string | null =
    data?.scenario_detail?.modeling_frame?.business_model ??
    ck?.modeling_frame?.business_model ?? null;

  // DCF scenarios (bear / base / bull) — used for the strip markers.
  const targetLow: number | null =
    scenariosRaw?.bear?.price ?? tr?.target_low ?? ck?.target_low ?? null;
  const targetBase: number | null =
    scenariosRaw?.base?.price ?? tr?.target_base ?? ck?.target_base ?? null;
  const targetHigh: number | null =
    scenariosRaw?.bull?.price ?? tr?.target_high ?? ck?.target_high ?? null;

  // Headline target = expected_price when available, else DCF base case.
  // The label in ViewPanel reflects which one we're showing.
  const headlineTarget: number | null = expectedPrice ?? targetBase;
  const headlineIsProbWeighted: boolean = expectedPrice != null;

  // Upside — Phase 7.24/Bug 2: always recompute against LIVE `price` so the
  // displayed upside stays consistent with the displayed price. Server
  // `upside_pct` is computed against the analysis-time price and drifts once
  // the stock moves — re-anchor it here. Falls back to server when live
  // price is unavailable (e.g. zombie row with no snapshot).
  const serverUpside =
    typeof data?.upside_pct === "number"
      ? data.upside_pct
      : typeof research?.upside_pct === "number"
      ? research.upside_pct
      : null;
  const upsidePct: number | null =
    typeof price === "number" && price > 0 && typeof headlineTarget === "number"
      ? ((headlineTarget - price) / price) * 100
      : serverUpside != null
      ? serverUpside * 100
      : null;

  // Phase 7.30 — rebase the view label against live price when drift is
  // material (5-40% tier). The underlying scenarios + thesis + targets all
  // remain valid; only the POSITIVE/NEUTRAL/NEGATIVE classification needs
  // to be re-anchored so it agrees with the upside the user sees on-screen.
  // ±10% band mirrors the composer's original classification threshold.
  //
  // At rebase tier (5-40%), the server-side `view` was computed when the
  // LA ran and has drifted out of sync with the live price. Example: LA
  // ran at $100 with base target $120 → +20% → POSITIVE. Price rallied
  // to $118 → live upside +1.7% → should now read NEUTRAL. Keeping the
  // old POSITIVE label alongside a +1.7% upside reads as broken.
  // Tier 3 (scrub) nulls `target_range` + `upside_pct`, so `upsidePct`
  // is null there and no rebase fires.
  const rebased: boolean = Boolean(research?._rebased);
  const rebaseDrift: number | null =
    typeof research?._rebase_drift === "number" ? research._rebase_drift : null;
  const view: string = (() => {
    if (!rebased || typeof upsidePct !== "number" || !Number.isFinite(upsidePct)) {
      return serverView;
    }
    const frac = upsidePct / 100;
    if (frac >= 0.10) return "POSITIVE";
    if (frac <= -0.10) return "NEGATIVE";
    return "NEUTRAL";
  })();

  // Bear price for the target strip.
  // Floor: discard any value less than 10% of current price — stress_summary.min_price
  // can degrade to ~$0.01 (seen on TSLA) and compresses the strip scale.
  const rawBear: number | null =
    scenariosRaw?.bear?.price ?? ck?.stress_summary?.min_price ?? targetLow ?? null;
  const bearPrice: number | null =
    rawBear != null && typeof price === "number" && price > 0 && rawBear < price * 0.1
      ? null
      : rawBear;

  // Consensus — read ONLY ck fields, not the scenario fallback, so the Consensus
  // marker on the strip is distinct from the Base (Dawo) marker.
  const sellSidePt: number | null = ck?.sell_side_pt ?? null;
  const sellSidePtHigh: number | null = ck?.sell_side_pt_high ?? null;
  // Phase 7.7g — street low added to the strip now that the Who Sees What
  // panel is retired; all four consensus markers (low/mean/high) live on
  // the target spine along with bear/base/now.
  const sellSidePtLow: number | null = ck?.sell_side_pt_low ?? null;

  // Phase H1 — discrete labeled price markers for the chart. Replaces the
  // legacy 3-color band tinting with 5-8 specific reference prices. The
  // .filter(Number.isFinite) at the end is what handles _stale_verdict
  // scrubbing for free: when scrub logic nulls bear/base/bull/consensus,
  // those markers just fall out of the array.
  //
  // Phase M1 — only the Dawo target stays solid + thick (it's the call).
  // Bear/Bull are paired scenario edges, both dashed in their tone color,
  // so they read symmetrically. Street lo/hi are color-coded (red / green)
  // to show the analyst-sample bracketing intuitively; Consensus stays
  // gray-dashed as the center-of-sample anchor.
  const priceMarkers: PriceMarker[] = ([
    { id: "low52",     value: low52,         label: "52w low",   tone: "muted",   style: "dash" },
    { id: "bear",      value: bearPrice,     label: "Bear",      tone: "bad",     style: "dash" },
    { id: "streetLo",  value: sellSidePtLow, label: "Street lo", tone: "bad",     style: "dot" },
    { id: "consensus", value: sellSidePt,    label: "Consensus", tone: "muted",   style: "dash" },
    { id: "base",      value: headlineTarget,label: "Target",
      // 2026-05-17 — color the Target marker by live upside, not a
      // hardcoded "good". Aligns with the ±10% bands the rebased view
      // uses (POSITIVE / NEUTRAL / NEGATIVE in SymbolHero:257), so a
      // green Target reads "fresh upside" and a red one reads "current
      // price has exceeded our base case" rather than always-green.
      tone: (
        typeof upsidePct === "number" && Number.isFinite(upsidePct)
          ? upsidePct >= 10 ? "good"
            : upsidePct <= -10 ? "bad"
            : "warn"
          : "good"
      ) as PriceMarker["tone"],
      style: "solid", thick: true },
    { id: "streetHi",  value: sellSidePtHigh,label: "Street hi", tone: "good",    style: "dot" },
    { id: "bull",      value: targetHigh,    label: "Bull",      tone: "good",    style: "dash" },
    { id: "high52",    value: high52,        label: "52w high",  tone: "muted",   style: "dash" },
  ] as PriceMarker[]).filter((m) => typeof m.value === "number" && Number.isFinite(m.value));

  // Phase J2 — past catalyst events for the chart dot overlay. Combines
  // earnings_events rows (beat/miss/in-line) with guidance_trajectory
  // directions (raise/cut) by index alignment. Returns [] when neither
  // is loaded — chart renders without dots.
  const priceEvents = useMemo(() => {
    const directions: string[] = Array.isArray(guidanceTrajectory?.trajectory?.directions)
      ? guidanceTrajectory.trajectory.directions
      : Array.isArray(guidanceTrajectory?.directions)
      ? guidanceTrajectory.directions
      : [];
    return buildPriceEvents(earningsHistory || null, directions);
  }, [earningsHistory, guidanceTrajectory]);

  // Phase 7.25/B5 — consensus provenance. `sell_side_meta` is the
  // canonical shape once B8 aggregates; `ck.sell_side` is the legacy
  // field some rows carry. analyst_count + fetched_at make the
  // Consensus marker on the strip auditable ("17 analysts as of 2026-04-15").
  const consensusMeta = (() => {
    const meta = ck?.sell_side_meta || ck?.sell_side || null;
    if (!meta || typeof meta !== "object") return null;
    return {
      analyst_count: meta.analyst_count ?? null,
      as_of: meta.fetched_at ?? meta.as_of ?? null,
      provider: meta.provider ?? null,
      // Phase 7.27/I3 — bucket distribution (buy/hold/sell counts).
      // Optional on legacy rows; TargetStrip tooltip silently drops
      // this section when all counts are zero or missing.
      buy_count: meta.buy_count ?? null,
      hold_count: meta.hold_count ?? null,
      sell_count: meta.sell_count ?? null,
    };
  })();

  // Next catalyst — the chip previously showed "Upcoming" as a
  // fallback when the LA-authored title was empty, which left the
  // user staring at "Next in 7 days / Upcoming" with no idea what.
  // Phase 7.39 — richer fallback cascade:
  //   1. ck.catalysts[0].title  (explicit LA-authored)
  //   2. ck.catalysts[0].description
  //   3. Synthesized from ck.catalysts[0].type enum
  //      ("earnings" → "Earnings release", etc.)
  //   4. "Scheduled event" — generic but not gibberish
  const timeToCatalystDays: number | null = ck?.time_to_catalyst_days ?? null;
  const PLACEHOLDER_TITLES = new Set(["upcoming", "tbd", "pending", "n/a", "—", ""]);
  const firstCat = Array.isArray(ck?.catalysts) && ck.catalysts.length > 0
    ? ck.catalysts[0]
    : null;
  const rawCatalystTitle: string | null =
    firstCat?.title ?? firstCat?.description ?? null;
  const catalystType: string = String(firstCat?.type || "").toLowerCase();
  const TYPE_TO_LABEL: Record<string, string> = {
    earnings: "Earnings release",
    analyst_day: "Analyst day",
    investor_day: "Investor day",
    product_launch: "Product launch",
    product: "Product launch",
    regulatory: "Regulatory decision",
    regulatory_decision: "Regulatory decision",
    contract_renewal: "Contract renewal",
    capital_raise: "Capital raise",
    guidance: "Guidance update",
    management: "Management update",
    event: "Scheduled event",
    other: "Scheduled event",
  };
  const synthesizedTitle: string | null = catalystType
    ? TYPE_TO_LABEL[catalystType] || null
    : null;
  const nextCatalystTitle: string | null =
    rawCatalystTitle && !PLACEHOLDER_TITLES.has(rawCatalystTitle.trim().toLowerCase())
      ? rawCatalystTitle
      : synthesizedTitle;

  const viewColor = toneForView(view);

  // Phase 7.24/Bug 10 — drive the stale banner from the flag useSymbolData
  // sets when price has drifted materially since the LA last ran. When
  // _stale_verdict is true, the target_range / upside / scenarios fields
  // on the research payload have been nulled by the merge step so the
  // downstream components render missing-data placeholders. The banner
  // surfaces the REASON explicitly so users don't stare at an empty card.
  const staleVerdict: boolean = Boolean(research?._stale_verdict);
  const staleReasonHint: string | null = research?._stale_reason_hint ?? null;
  const staleReasonText: string | null = research?._stale_reason ?? null;

  // Phase 7.38 — gate the range-first desktop hero via viewport width.
  // Mobile falls through to the Phase 7 chart+ViewPanel grid.
  const isDesktop = useIsDesktop();
  // Phase R1 (2026-05-13) — sub-tablet phone breakpoint. The existing
  // `isDesktop` flips at 768px; below that the 2-col chart|ViewPanel
  // grid kicks in. At <640px (true phones) the right column's 260px
  // minWidth forces horizontal scroll, so we collapse to a single
  // column where the chart sits above the ViewPanel.
  const isPhone = useIsMobile();

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 14,
        padding: "16px 0 20px",
        borderBottom: "1px solid var(--border, rgba(255,255,255,0.08))",
      }}
    >
      {/* Phase 7.36 — framing note above the hero. Sets expectations
          (research, not predictions) before the directional view is
          shown. Collapsed after first session-load via sessionStorage. */}
      <FramingNote />

      {staleVerdict && typeof price === "number" && typeof analysisPrice === "number" && (
        <StaleVerdictBanner
          symbol={symbol}
          livePrice={price}
          analysisPrice={analysisPrice}
          analysisTs={analysisTs}
          reasonHint={staleReasonHint}
          reasonText={staleReasonText}
          reanalysis={reanalysis}
          triggerReanalysis={triggerReanalysis}
        />
      )}

      {/* Row 1 — identity */}
      <IdentityRow
        symbol={symbol}
        name={name}
        sector={sector}
        industry={industry}
        isEtf={isEtf}
        businessModel={businessModel}
        holding={holding}
        onRefresh={onRefresh}
        onClose={onClose}
      />

      {/* Row 2 — market state */}
      <MarketStateRow
        price={price}
        dayChangePct={dayChangePct}
        // 2026-05-15 — pass the chart range's return + label so the
        // percentage next to the price tracks the chart range (1M/3M/
        // 6M/1Y/5Y). Falls back to dayChangePct + "TODAY" when the
        // series doesn't have enough history for the window.
        windowChangePct={windowChangePct}
        windowLabel={windowLabel}
        high52={high52}
        low52={low52}
        marketCap={marketCap}
        analysisPrice={analysisPrice}
        analysisTs={analysisTs}
      />

      {/* Phase 7.30 — rebase caption (middle tier). Only renders when the
          research row is marked _rebased (5-40% drift). Full-scrub tier
          uses StaleVerdictBanner above instead; sub-5% drift stays silent. */}
      {rebased && !staleVerdict && typeof price === "number" && typeof analysisPrice === "number" && rebaseDrift !== null && (
        <RebasedHeroCaption
          symbol={symbol}
          livePrice={price}
          analysisPrice={analysisPrice}
          analysisTs={analysisTs}
          driftFrac={rebaseDrift}
        />
      )}

      {/* Row 2b — held position (conditional) */}
      {holding && holding.qty != null && <PositionStrip holding={holding} />}

      {/*
        Phase 7.38 — RANGE-FIRST hero (desktop).

        The old layout led with the ViewPanel pill ("POSITIVE +85%
        upside") as the dominant visual on Row 3 and buried the
        scenario range (TargetStrip) on Row 4 as a secondary spine.
        That ordering trains users to read the point estimate as the
        headline and reinforces a crystal-ball framing.

        New ordering (desktop, ≥ 768px):
          • Row 3 — chart FULL WIDTH with stronger scenario-band tints
          • Row 4 — TargetStrip (unchanged, but now the visual hero
                     below the chart)
          • Row 5 — ViewRibbon: compact single-row directional call
                     + conviction + target + methodology. Click
                     opens methodology popover so depth isn't lost.
          • Row 6 — NextCatalystChip

        Mobile (< 768px) keeps the proven 2-column grid (chart + old
        ViewPanel) — gated until we validate a small-screen redesign.
      */}
      {isDesktop ? (
        <>
          {/* Row 3 (desktop) — chart full-width with discrete labeled
              markers for 52w-low, bear, now, consensus, base, street-hi,
              bull, 52w-high (Phase H1). targetLow/Base/High kept on the
              call for backward-compat with any downstream marker
              extension; the markers prop takes precedence. */}
          <HeroPriceChart
            priceSeries={priceSeries}
            targetLow={targetLow}
            targetBase={targetBase}
            targetHigh={targetHigh}
            view={view}
            variant="primary"
            markers={priceMarkers}
            events={priceEvents}
            error={priceSeriesError ?? null}
            range={chartRange}
            onRangeChange={setChartRange}
          />

          {/* Row 4 — target strip spine. Promoted to primary visual. */}
          <TargetStrip
            currentPrice={price}
            bearPrice={bearPrice}
            targetPrice={headlineTarget}
            bullPrice={targetHigh}
            consensusPrice={sellSidePt}
            streetLowPrice={sellSidePtLow}
            streetHighPrice={sellSidePtHigh}
            consensusMeta={consensusMeta}
            ratingTrend90d={ratingTrend90d}
            viewColor={viewColor}
          />

          {/* Row 4b — three compact sparklines surfacing the historical
              sell-side migration data (target $, consensus rating, buy
              share) above-the-fold. Self-hides when <3 history rows. */}
          {consensusTrend?.rating_history_full && consensusTrend.rating_history_full.length >= 3 && (
            <ConsensusSparklines
              symbol={symbol}
              history={consensusTrend.rating_history_full}
            />
          )}

          {/* Row 5 — compact research-view ribbon (view + conviction +
              target + upside + methodology, single row, click for
              popover with the full ViewPanel methodology breakdown). */}
          <ViewRibbon
            view={view}
            conviction={conviction}
            baseTargetPrice={headlineTarget}
            upsidePct={upsidePct}
            targetIsProbWeighted={headlineIsProbWeighted}
            triadSource={triadSource}
            // Phase M2 — richer popover content (method weights bar +
            // probability-weighted blend table). Graceful absence when
            // any of these is null/empty.
            methodWeights={ck?.modeling_frame?.valuation_method_weights}
            methodLimits={ck?.modeling_frame?.method_limits}
            scenarioBlendedPrices={
              ck?.scenario_detail?.per_scenario_blended_prices ??
              ck?.per_scenario_blended_prices ?? {
                bear: bearPrice,
                base: targetBase,
                bull: targetHigh,
              }
            }
            scenarioProbs={
              ck?.scenario_probabilities ??
              ck?.stress_summary?.probability_weights
            }
            expectedPrice={expectedPrice}
            // Phase V1 — next catalyst chip merged into the ribbon
            // (was a standalone NextCatalystChip row below).
            timeToCatalystDays={timeToCatalystDays}
            nextCatalystTitle={nextCatalystTitle}
            onCatalystClick={onCatalystClick}
          />
        </>
      ) : (
        <>
          {/* Row 3 (tablet/mobile) — chart + ViewPanel.
              - Tablet (640-767px): 2-col grid (chart 1.6fr | ViewPanel 1fr)
              - Phone (<640px): stacked single column. Pre-Phase-R1
                the 260px minWidth on the right column forced
                horizontal scroll on phones; now collapses cleanly. */}
          <div
            style={{
              display: "grid",
              gridTemplateColumns: isPhone
                ? "1fr"
                : "minmax(0, 1.6fr) minmax(260px, 1fr)",
              gap: isPhone ? 14 : 16,
              alignItems: "stretch",
            }}
          >
            <div style={{ minWidth: 0, display: "flex", flexDirection: "column" }}>
              <HeroPriceChart
                priceSeries={priceSeries}
                targetLow={targetLow}
                targetBase={targetBase}
                targetHigh={targetHigh}
                view={view}
                markers={priceMarkers}
                events={priceEvents}
                error={priceSeriesError ?? null}
                range={chartRange}
                onRangeChange={setChartRange}
              />
            </div>
            <div
              style={{
                display: "flex",
                flexDirection: "column",
                justifyContent: "flex-start",
                alignSelf: "stretch",
                minWidth: 0,
              }}
            >
              <ViewPanel
                view={view}
                conviction={conviction}
                baseTargetPrice={headlineTarget}
                targetIsProbWeighted={headlineIsProbWeighted}
                triadSource={triadSource}
                upsidePct={upsidePct}
                timeToCatalystDays={timeToCatalystDays}
                nextCatalystTitle={nextCatalystTitle}
                onCatalystClick={onCatalystClick}
              />
            </div>
          </div>

          {/* Row 4 — target strip (mobile keeps secondary spine position). */}
          <TargetStrip
            currentPrice={price}
            bearPrice={bearPrice}
            targetPrice={headlineTarget}
            bullPrice={targetHigh}
            consensusPrice={sellSidePt}
            streetLowPrice={sellSidePtLow}
            streetHighPrice={sellSidePtHigh}
            consensusMeta={consensusMeta}
            ratingTrend90d={ratingTrend90d}
            viewColor={viewColor}
          />

          {/* Row 4b — Street consensus sparklines (mobile). */}
          {consensusTrend?.rating_history_full && consensusTrend.rating_history_full.length >= 3 && (
            <ConsensusSparklines
              symbol={symbol}
              history={consensusTrend.rating_history_full}
            />
          )}
        </>
      )}
    </div>
  );
}
