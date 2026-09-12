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

import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  HeroPriceChart,
  type PriceMarker,
  type PriceRow,
  type ChartRange,
  type AxisEvent,
  computeRangeReturn,
} from "./HeroPriceChart";
import { buildPriceEvents } from "./priceEventClassifier";
import { IdentityRow } from "./IdentityRow";
import { RequiredPathLede } from "./RequiredPathLede";
import { PositionStrip } from "./PositionStrip";
import { StreetConsensusCard } from "./StreetConsensusCard";
import { YourViewCard, type YourViewSummary } from "./YourViewCard";
import { AnalystVoiceLede } from "./AnalystVoiceLede";
import { YourConvictions } from "./YourConvictions";
import ChartMovesPanel from "./ChartMovesPanel";
import { SuperinvestorLine } from "./SuperinvestorLine";
import { MacroFitLine } from "./MacroFitLine";
import { YourExposure } from "../YourExposure";
import { AnalysisProgressChecklist } from "./AnalysisProgressChecklist";
import { RebasedHeroCaption } from "./RebasedHeroCaption";
import { XeBriefPanel } from "./xe/XeBriefPanel";
import type { XeUserDistribution } from "./xe/XeDriverSliders";
import { usePanelCommand } from "@/providers/PanelCommandProvider";
import { ThreeWayCompare } from "../compare/ThreeWayCompare";
import type { HoldingSnapshot } from "@/lib/signals";
import { streetRatingLabel } from "@/lib/signals";
import { useIsMobile } from "@/lib/useIsMobile";
import { useRedesign } from "@/lib/useRedesign";
import { sanePrice } from "@/lib/format";
import { getConsensusTrend, stockEvents, stockChartNarrative, type ConsensusTrendResponse } from "@/lib/client";
import type { SymbolEvent, ChartNarrativeResponse } from "@/lib/types";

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
  /** Per-run progress snapshot; when present StaleVerdictBanner renders
   *  the live 7-stage checklist + a server-anchored timer. */
  progress?: import("@/lib/client").AnalystProgressResponse | null;
  /** The user's repriced "Your View" counter-thesis (from the Valuation tab
   *  editors). When present + hasEdits, the hero shows the Your View twin. */
  yourView?: YourViewSummary | null;
  /** Jump to the Valuation tab editors (where Save lives). */
  onAdjustYourView?: () => void;
  /**
   * M0 (redesign area-nav) — render only part of the hero so the area-nav can
   * keep the identity strip persistent above the AreaNav while the rest of the
   * hero (chart … SuperinvestorLine) lives INSIDE the Brief area.
   *   "header" — the sticky identity strip + in-flight analysis progress
   *   "body"   — everything below (stale/rebase banners, chart, cards, …)
   *   "full"   — today's exact output (header + body), the DEFAULT
   * All derivation logic stays in this one component; only the JSX return
   * partitions by slot. `"full"` is byte-identical to pre-M0. No call-site
   * change is needed for the default.
   */
  slot?: "header" | "body" | "full";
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

/**
 * StickyIdentityWrapper — sticky shell for IdentityRow that publishes its
 * own rendered height as `--sticky-identity-h` on document.documentElement
 * via ResizeObserver. TabBar reads that variable so its sticky `top`
 * always sits flush below the identity strip, regardless of whether
 * IdentityRow renders on one line or wraps.
 */
function StickyIdentityWrapper({ children }: { children: React.ReactNode }) {
  const ref = React.useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const publish = () => {
      const h = Math.round(el.getBoundingClientRect().height);
      if (typeof document !== "undefined") {
        document.documentElement.style.setProperty("--sticky-identity-h", `${h}px`);
      }
    };
    publish();
    const obs = new ResizeObserver(publish);
    obs.observe(el);
    return () => {
      obs.disconnect();
      if (typeof document !== "undefined") {
        document.documentElement.style.removeProperty("--sticky-identity-h");
      }
    };
  }, []);
  return (
    <div
      ref={ref}
      style={{
        position: "relative",
        background: "var(--bg, #0a0b0d)",
        padding: "4px 0 6px",
      }}
    >
      {children}
    </div>
  );
}

/**
 * HeroAnalysisProgress — compact live-progress strip shown at the top of
 * the hero while a Lead Analyst run for this symbol is in flight. Unlike
 * StaleVerdictBanner (gated on `_stale_verdict`) this renders for ANY
 * in-flight run — including one the user arrived at via the "N running"
 * pill on a non-stale card — so the 7-stage checklist + a continuous,
 * SERVER-anchored timer are always visible during a run. The timer reads
 * `progress.started_at` (the real run start) so it doesn't reset on
 * navigation; falls back to the local `reanalysis.startedAt`.
 */
function HeroAnalysisProgress({
  symbol,
  reanalysis,
  progress,
}: {
  symbol: string;
  reanalysis: { status: string; startedAt: number | null } | undefined;
  progress?: import("@/lib/client").AnalystProgressResponse | null;
}) {
  const [, setTick] = useState(0);
  useEffect(() => {
    const id = window.setInterval(() => setTick((t) => t + 1), 1000);
    return () => window.clearInterval(id);
  }, []);
  const startMs = progress?.started_at
    ? Date.parse(progress.started_at)
    : reanalysis?.startedAt ?? Date.now();
  const sec = Math.max(0, Math.floor((Date.now() - startMs) / 1000));
  const elapsed = sec < 60 ? `${sec}s` : `${Math.floor(sec / 60)}m ${sec % 60}s`;
  const checklistStatus =
    progress?.status === "failed"
      ? "failed"
      : progress?.status === "complete"
        ? "complete"
        : progress?.status === "queued"
          ? "queued"
          : "running";
  return (
    <div
      role="status"
      aria-live="polite"
      style={{
        margin: "8px 0 4px",
        padding: "14px 16px",
        background: "var(--accent-bg)",
        border: "1px solid var(--accent-border)",
        borderRadius: 10,
        display: "flex",
        flexDirection: "column",
        gap: 8,
      }}
    >
      <div style={{ fontSize: "0.9rem", fontWeight: 600, color: "var(--text)" }}>
        {`Analyzing ${symbol} · ${elapsed}`}
      </div>
      {progress ? (
        <AnalysisProgressChecklist
          currentStageIndex={progress.current_stage_index}
          completedStageIndices={progress.completed_stage_indices || []}
          status={checklistStatus}
          errorReason={progress.error_reason}
        />
      ) : (
        <div style={{ fontSize: "0.8rem", color: "var(--muted)" }}>
          Running the full Dawo Research pipeline — the page refreshes automatically when it's done.
        </div>
      )}
    </div>
  );
}

function toneForView(view?: string | null): string {
  const v = String(view || "").toUpperCase();
  if (v === "POSITIVE" || v === "BUY") return "var(--tone-good, #4ade80)";
  if (v === "NEGATIVE" || v === "SELL") return "var(--tone-bad, #f87171)";
  return "var(--tone-warn, #fbbf24)";
}

/**
 * OnboardingBriefCue — the onboarding wow (MVP M2). When a brand-new user is
 * routed into the Brief from the onboarding flow, we lead with the QUESTION
 * Dawo surfaced — NOT the verdict — because the cold-start "wow" is "Dawo found
 * the question I didn't know to ask." It frames the page that follows as the
 * read the user will use to author their first call. Research, not advice: the
 * call is the user's; Dawo supplied the evidence + keeps the record.
 *
 * Renders only when the onboarding orchestrator set `dawo_onboarding_symbol`
 * (session-scoped) to THIS symbol AND the redesign flag is on. A no-op for
 * every other entry into the Brief, so flag-off / normal opens are unchanged.
 */
function OnboardingBriefCue({
  symbol,
  variantPerception,
}: {
  symbol: string;
  variantPerception?: string | null;
}) {
  const variant = (variantPerception || "").trim();
  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 7,
        padding: "13px 15px",
        marginBottom: 4,
        background: "var(--accent-bg, var(--card2))",
        border: "1px solid var(--accent-border, var(--border))",
        borderRadius: 12,
      }}
    >
      <span
        className="rd-sechead"
        style={{
          fontSize: "0.62rem",
          fontWeight: 700,
          letterSpacing: "0.07em",
          textTransform: "uppercase",
          color: "var(--accent-text, var(--accent))",
        }}
      >
        Your open question
      </span>
      <div className="rd-display" style={{ fontSize: "1.02rem", color: "var(--text)", lineHeight: 1.4 }}>
        Do you still hold {symbol} — or add, trim, or exit? And why?
      </div>
      <div style={{ fontSize: "0.82rem", color: "var(--text-2)", lineHeight: 1.55 }}>
        {variant ? (
          <>
            Before you decide, here&apos;s the thing Dawo thinks the Street is missing —{" "}
            the question worth sitting with. Read it, then author your call below. Dawo keeps
            the record and tells you when the facts change.
          </>
        ) : (
          <>
            Here&apos;s Dawo&apos;s read on {symbol}. Work through it, then author your call below —
            Dawo keeps the record and tells you when the facts change.
          </>
        )}
      </div>
    </div>
  );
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
  progress,
  yourView,
  onAdjustYourView,
  slot = "full",
}: SymbolHeroProps) {
  // Legibility pass 2 (S13): the price chart opens as a strip and unfolds on demand.
  const [chartOpen, setChartOpen] = useState(false);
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
  // tab reuses the same response. Tracks loading + error explicitly so
  // StreetConsensusCard can distinguish "still fetching" / "transient
  // failure" / "confirmed empty" — previously all three states fell
  // through to the same "12-month history not available" placeholder.
  const [consensusTrend, setConsensusTrend] = useState<ConsensusTrendResponse | null>(null);
  const [consensusTrendStatus, setConsensusTrendStatus] = useState<
    "loading" | "ready" | "error"
  >("loading");
  useEffect(() => {
    let cancelled = false;
    setConsensusTrendStatus("loading");
    setConsensusTrend(null);
    // Retry once on transient failure (network blip, cold backend
    // machine waking up). 800ms backoff is enough for fly-proxy to
    // route to a warm machine on second attempt.
    const fetchWithRetry = async () => {
      for (let attempt = 0; attempt < 2; attempt++) {
        try {
          const res = await getConsensusTrend(symbol);
          if (cancelled) return;
          if (res?.ok) {
            setConsensusTrend(res);
            setConsensusTrendStatus("ready");
            return;
          }
        } catch {
          /* fall through to retry */
        }
        if (attempt === 0) await new Promise((r) => setTimeout(r, 800));
      }
      if (!cancelled) setConsensusTrendStatus("error");
    };
    void fetchWithRetry();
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

  // Which single method the published triad rests on, and the spread across
  // methods. Both are written by the Lead Analyst; legacy rows lack them.
  const primaryMethod: string | null = ck?.primary_method ?? null;
  // Replaces the verdict chip on the surface. Absent on legacy rows, which
  // then fall back to the old POSITIVE/NEUTRAL/NEGATIVE label.
  const methodsVsPrice = ck?.methods_vs_price
    ?? ck?.valuation_by_method?.methods_vs_price
    ?? null;
  const valuationRange: {
    low?: number; high?: number; low_method?: string; high_method?: string;
  } | null = ck?.valuation_range ?? null;

  // Headline target = the base case from ONE consistent method.
  //
  // It used to be `expected_price` — the probability-weighted average across
  // bull/base/bear of a number that was itself a weighted blend of DCF +
  // Forward P/E + consensus + peer. Neither weighting had a stated basis, and
  // the blend measured roughly three times the error of the components it
  // averaged. A base case has to rest on a consistent method to mean
  // anything; the disagreement between methods is shown separately rather
  // than averaged into one believable-looking figure.
  //
  // `expectedPrice` is still read for legacy rows, which have no
  // per-method triad to fall back to.
  const headlineTarget: number | null = targetBase ?? expectedPrice;
  const headlineIsProbWeighted: boolean = targetBase == null && expectedPrice != null;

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
  // Floor/ceiling: discard a scale-broken stress_summary.min_price — it can
  // degrade to ~$0.01 (seen on TSLA) or a $12 band on a $500 name (AMD),
  // either of which compresses the strip scale. (Shared `sanePrice` guard.)
  const bearPrice: number | null = sanePrice(
    scenariosRaw?.bear?.price ?? ck?.stress_summary?.min_price ?? targetLow ?? null,
    price,
  );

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
  // Phase J6 — market-adjusted move attribution. Self-fetched off the widest
  // window (same as symbolEvents); enriches the existing event tooltips with
  // "what the price did" and surfaces catalyst-less / market-driven moves.
  // Soft-fails to null so the chart renders unchanged.
  const [chartNarrative, setChartNarrative] = useState<ChartNarrativeResponse | null>(null);
  useEffect(() => {
    let cancelled = false;
    setChartNarrative(null);
    // 1-year window: our classified-news coverage is a ~12-month horizon, so
    // attributing moves beyond that would falsely read as "no clear catalyst".
    stockChartNarrative(symbol, "year")
      .then((res) => { if (!cancelled && res?.ok) setChartNarrative(res); })
      .catch(() => { /* graceful — tooltips stay factual-only */ });
    return () => { cancelled = true; };
  }, [symbol]);

  const priceEvents = useMemo(() => {
    const directions: string[] = Array.isArray(guidanceTrajectory?.trajectory?.directions)
      ? guidanceTrajectory.trajectory.directions
      : Array.isArray(guidanceTrajectory?.directions)
      ? guidanceTrajectory.directions
      : [];
    const evs = buildPriceEvents(earningsHistory || null, directions);
    const ann = chartNarrative?.event_annotations || {};
    // Attach the market-adjusted reaction so the dot can render the drove/muted
    // chip + emphasis. When present the chip conveys it, so `detail` stays
    // factual (no prose append).
    return evs.map((e) => {
      const a = ann[e.date];
      if (!a) return e;
      return { ...e, reactionPct: a.reaction_pct, reactionClass: a.reaction_class };
    });
  }, [earningsHistory, guidanceTrajectory, chartNarrative]);

  // Phase J5 — broad timeline events (rating/filing/news/regulatory) for the
  // chart's annotation lane. Self-fetched (same pattern as consensusTrend)
  // off the widest window so every chart range has its markers for free.
  // Soft-fails to [] so the chart renders unchanged when the endpoint is
  // empty or unavailable.
  const [symbolEvents, setSymbolEvents] = useState<SymbolEvent[]>([]);
  useEffect(() => {
    let cancelled = false;
    setSymbolEvents([]);
    stockEvents(symbol, "year")
      .then((res) => {
        if (cancelled) return;
        if (res?.ok && Array.isArray(res.events)) setSymbolEvents(res.events);
      })
      .catch(() => { /* graceful — no markers */ });
    return () => { cancelled = true; };
  }, [symbol]);

  // Map to the chart's AxisEvent shape. Earnings are excluded here: they
  // already render as classified on-line dots via `priceEvents`, so the
  // lane carries only rating / filing / news / regulatory markers.
  const axisEvents = useMemo<AxisEvent[]>(() => {
    const ann = chartNarrative?.event_annotations || {};
    const base = symbolEvents
      .filter((e) => e.type !== "earnings")
      .map((e) => {
        const a = ann[e.date];
        // When we have a reaction class, the chip conveys "what the price did",
        // so keep the description factual; otherwise fall back to appending the
        // prose explanation.
        const description = a?.reaction_class
          ? (e.description ?? null)
          : [e.description ?? null, a?.explanation].filter(Boolean).join(" — ") || null;
        return {
          date: e.date,
          type: e.type,
          title: e.title,
          description,
          impact: (e.impact_direction as AxisEvent["impact"]) || "unknown",
          reactionPct: a?.reaction_pct ?? null,
          reactionClass: a?.reaction_class ?? null,
          url: e.url ?? null,
        };
      });
    // Significant moves with no explaining event → their own lane markers, so a
    // user can hover a price spike and learn "no public catalyst / market-driven".
    const moves: AxisEvent[] = (chartNarrative?.move_annotations || []).map((m) => ({
      date: m.date,
      type: "move",
      title: `${m.move_pct >= 0 ? "+" : ""}${m.move_pct}% move`,
      description: m.explanation,
      impact: (m.move_pct >= 0 ? "up" : "down") as AxisEvent["impact"],
    }));
    return [...base, ...moves];
  }, [symbolEvents, chartNarrative]);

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

  // ─── L1 (redesign): the brief reads as the methodology funnel ─────────
  // Under the flag the hero leads with the verdict-first OUTPUT — the 12-mo
  // price-probability distribution (the funnel's headline artifact) promoted
  // here read-only, plus an L6 trust ribbon. Flag-off = byte-identical.
  const rd = useRedesign();

  // MVP M2 — onboarding entry. When the onboarding flow routed the user into
  // THIS symbol's Brief, lead with the surfaced question (not the verdict).
  // Session-scoped + read once on mount so SSR/flag-off markup is unchanged.
  const [onboardingEntry, setOnboardingEntry] = useState(false);
  useEffect(() => {
    if (!rd) return;
    try {
      const target = sessionStorage.getItem("dawo_onboarding_symbol");
      setOnboardingEntry(!!target && target.toUpperCase() === symbol.toUpperCase());
    } catch {
      setOnboardingEntry(false);
    }
  }, [rd, symbol]);

  // XE UX Phase C2 — the user's engine-repriced distribution (bubbled up from the
  // XeBriefPanel driver sliders) → feeds the ThreeWayCompare "You" curve. Cleared
  // on symbol change.
  const [xeUserDist, setXeUserDist] = useState<XeUserDistribution | null>(null);
  useEffect(() => { setXeUserDist(null); }, [symbol]);

  // XE UX Phase B — engine what-if pre-apply from chat (apply_whatif with
  // overrides.engine). We read the shared bus WITHOUT consuming it (engine
  // overrides carry no LA deltas/scenario, so ValuationTab's injectedApplied
  // stays null and is unaffected). Re-applying the same overrides is idempotent.
  const { lastApplyWhatif } = usePanelCommand();
  const [xeApplied, setXeApplied] = useState<{ overrides: Record<string, number>; label?: string | null } | null>(null);
  // Single effect (clear-THEN-apply in one pass) so a chat what-if that already
  // targets the incoming symbol at navigation isn't nulled by a separate clear
  // effect running after it.
  useEffect(() => {
    const w = lastApplyWhatif;
    const ov = (w && w.symbol && w.symbol.toUpperCase() === symbol.toUpperCase())
      ? (w.overrides as any) : null;
    if (ov && ov.engine && ov.driverOverrides && typeof ov.driverOverrides === "object") {
      setXeApplied({ overrides: ov.driverOverrides, label: ov.label ?? null });
    } else if (ov && ov.engine && ov.driver_overrides && typeof ov.driver_overrides === "object") {
      // tolerate the raw backend shape (snake_case) if it flows through un-normalized
      setXeApplied({ overrides: ov.driver_overrides, label: ov.label ?? null });
    } else {
      setXeApplied(null);
    }
  }, [lastApplyWhatif, symbol]);

  // FIX 4 (MVP M2) — clear the onboarding question-cue session flag when the
  // user enters the read and backs out WITHOUT capturing. `dawo_onboarding_
  // symbol` makes the Brief lead with the question-cue; the orchestrator clears
  // it on commit + dismissIntro, but NOT on a plain back-out of the read — so
  // re-opening this same symbol's Brief later THIS session would re-show the
  // onboarding cue outside onboarding. On unmount, if this was an onboarding
  // entry and no commit fired for this symbol while mounted (and the flag still
  // points at us), clear it. Refs avoid stale-closure reads at unmount. The
  // in-onboarding cue is untouched while mounted; only the leak is sealed.
  const onboardingEntryRef = useRef(false);
  onboardingEntryRef.current = onboardingEntry;
  const committedHereRef = useRef(false);
  useEffect(() => {
    if (!onboardingEntry) return;
    committedHereRef.current = false;
    const onCommitted = (e: Event) => {
      const sym = String((e as CustomEvent).detail?.symbol || "").toUpperCase();
      if (sym === symbol.toUpperCase()) committedHereRef.current = true;
    };
    window.addEventListener("dawo-conviction-committed", onCommitted);
    return () => {
      window.removeEventListener("dawo-conviction-committed", onCommitted);
      // Effect cleanup also fires on symbol change; only clear on a true
      // back-out (no commit). Re-check the live session flag so we never clear
      // a flag the orchestrator has since re-pointed at another symbol.
      if (onboardingEntryRef.current && !committedHereRef.current) {
        try {
          const cur = sessionStorage.getItem("dawo_onboarding_symbol");
          if (cur && cur.toUpperCase() === symbol.toUpperCase()) {
            sessionStorage.removeItem("dawo_onboarding_symbol");
          }
        } catch {
          /* ignore */
        }
      }
    };
  }, [onboardingEntry, symbol]);

  // The Monte-Carlo distribution payload (same source the Valuation Lab
  // reads). Read-only here — the editable figure still lives in ValuationTab.
  const priceDistribution =
    data?.price_distribution ?? research?.price_distribution ?? null;

  // L6 trust ribbon — a POSITIVE, honest signal under the verdict.
  // "Reconciled" = the verdict carries a finalized expected price (it passed
  // the reconciliation gate). "N independent sources" = independent +
  // market-derived blocks from the evidence ledger. We deliberately do NOT
  // surface finalize_retries as "validated N times" — that field counts
  // REJECTIONS (higher = worse), so the framing would be backwards.
  const provenanceLedger: any = data?.evidence_provenance ?? null;
  const independentSourceCount: number | null = (() => {
    if (!provenanceLedger || typeof provenanceLedger !== "object") return null;
    const counts = provenanceLedger.counts || {};
    const indep =
      (typeof counts.independent === "number" ? counts.independent : 0) +
      (typeof counts.market_derived === "number" ? counts.market_derived : 0);
    if (indep > 0) return indep;
    // Fall back to the ledger's own independent-or-market-derived tally.
    return typeof provenanceLedger.independent_blocks === "number"
      ? provenanceLedger.independent_blocks
      : null;
  })();
  // ACC Phase 0 — best-effort count of Dawo evidence the user has in front of
  // them while authoring a conviction (brake B substrate; never blocks). We
  // use the independent-source tally when the ledger is present, else the raw
  // block count, else 0. This is a proxy for "evidence seen this session".
  const groundedSignals: number = (() => {
    if (typeof independentSourceCount === "number" && independentSourceCount > 0) {
      return independentSourceCount;
    }
    if (provenanceLedger && typeof provenanceLedger === "object") {
      const counts = provenanceLedger.counts || {};
      const total =
        (typeof counts.independent === "number" ? counts.independent : 0) +
        (typeof counts.market_derived === "number" ? counts.market_derived : 0) +
        (typeof counts.company === "number" ? counts.company : 0);
      if (total > 0) return total;
    }
    return 0;
  })();

  // Reconciliation passed iff the verdict resolved to a finalized expected
  // price (the reconciler runs as the last gate before finalize). Stale rows
  // null the targets, so suppress the ribbon there.
  const reconciled: boolean = typeof expectedPrice === "number" && !staleVerdict;
  const showTrustRibbon: boolean =
    rd && (reconciled || (independentSourceCount != null && independentSourceCount > 0));

  const trustRibbon = showTrustRibbon ? (
    <div
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: 8,
        flexWrap: "wrap",
        fontSize: "0.72rem",
        color: "var(--text-2)",
      }}
      title="This verdict cleared Dawo's reconciliation gate; sources counted are independent of the company's own narrative (sell-side, market data, news, regulators)."
    >
      {reconciled && (
        <span style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
          <span
            aria-hidden
            style={{ width: 6, height: 6, borderRadius: 999, background: "var(--tone-good)" }}
          />
          Reconciled
        </span>
      )}
      {reconciled && independentSourceCount != null && independentSourceCount > 0 && (
        <span aria-hidden style={{ color: "var(--border-strong, var(--border))" }}>·</span>
      )}
      {independentSourceCount != null && independentSourceCount > 0 && (
        <span>
          <span className="rd-num" style={{ color: "var(--text)", fontWeight: 600 }}>
            {independentSourceCount}
          </span>{" "}
          independent {independentSourceCount === 1 ? "source" : "sources"}
        </span>
      )}
    </div>
  ) : null;

  // ─── M0 (area-nav) — partition the hero into a HEADER (sticky identity +
  //     in-flight progress) and a BODY (everything below). The `slot` prop
  //     selects which to render; `"full"` (the default) renders both in the
  //     same Fragment, byte-identical to pre-M0. Only the JSX return changes;
  //     every derivation above is shared.

  // Price chart + its "what moved it" attribution panel. Same component, same
  // props — only its POSITION moves under the area-nav IA. Extracted so the
  // area-nav slots can promote it into the persistent header (above the
  // AreaNav, shared across areas) while `slot="full"` (flag-off) keeps it in
  // its ORIGINAL body position — byte-identical, even when the stale/rebased
  // banners or PositionStrip render above it.
  // Legibility pass 2 (S13): the read is the front door, so the chart opens
  // as a strip (a sparkline and one control) and unfolds on demand. The strip
  // remembers nothing: a chart is something a person opens when they want it.
  const spark = (() => {
    const rows = (priceSeries || []).slice(-130);
    const vals = rows.map((r) => Number(r.close)).filter((v) => Number.isFinite(v));
    if (vals.length < 2) return null;
    const W = 140, H = 28, lo = Math.min(...vals), hi = Math.max(...vals);
    const y = (v: number) => hi === lo ? H / 2 : H - 2 - ((v - lo) / (hi - lo)) * (H - 4);
    const pts = vals.map((v, i) => `${((i / (vals.length - 1)) * W).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
    const up = vals[vals.length - 1] >= vals[0];
    return (
      <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} aria-hidden style={{ display: "block" }}>
        <polyline fill="none" stroke={up ? "var(--tone-good)" : "var(--tone-bad)"} strokeWidth="1.5" points={pts} />
      </svg>
    );
  })();
  const chartAndMoves = chartOpen ? (
    <>
      <div style={{ display: "flex", justifyContent: "flex-end", padding: "4px 0 0" }}>
        <button type="button" onClick={() => setChartOpen(false)} data-testid="chart-hide"
                style={{ appearance: "none", background: "transparent", border: "1px solid var(--border)", color: "var(--text-2)", borderRadius: 6, fontSize: "var(--fs-app-small, 0.85rem)", padding: "3px 10px", cursor: "pointer" }}>
          hide the chart ▴
        </button>
      </div>
      {/* Row 3 — price chart (full-width on desktop, full-width on mobile
          after the two-card hierarchy redesign). */}
      <HeroPriceChart
        priceSeries={priceSeries}
        targetLow={targetLow}
        targetBase={targetBase}
        targetHigh={targetHigh}
        view={view}
        variant={isDesktop ? "primary" : undefined}
        markers={priceMarkers}
        events={priceEvents}
        axisEvents={axisEvents}
        error={priceSeriesError ?? null}
        range={chartRange}
        onRangeChange={setChartRange}
      />

      {/* Tier 3 — "What moved the stock": browsable move-attribution timeline,
          co-located under the chart it explains. Collapsed by default; renders
          nothing when there's no attribution data. */}
      <ChartMovesPanel narrative={chartNarrative} />
    </>
  ) : (
    <div data-testid="chart-strip" style={{ display: "flex", alignItems: "center", gap: 14, padding: "8px 12px", margin: "6px 0 10px", borderRadius: 10, border: "1px solid var(--border-soft)", background: "var(--card)" }}>
      {spark}
      <span style={{ fontSize: "var(--fs-app-small, 0.85rem)", color: "var(--text-2)" }}>{spark ? "the last six months" : "no price history on file"}</span>
      <button type="button" onClick={() => setChartOpen(true)} data-testid="chart-show"
              style={{ marginLeft: "auto", appearance: "none", background: "transparent", border: "1px solid var(--border)", color: "var(--accent-text, var(--accent))", borderRadius: 6, fontSize: "var(--fs-app-small, 0.85rem)", fontWeight: 600, padding: "4px 10px", cursor: "pointer" }}>
        the price chart and what moved it ▾
      </button>
    </div>
  );

  const headerNode = (
    <>
      {/* Row 1 — identity: sticky at the top of the scroll container so
          the back arrow + symbol + price stay visible from any tab,
          eliminating the need for a duplicate back affordance in the
          TabBar below. ResizeObserver tracks the actual rendered height
          and publishes it as `--sticky-identity-h` so TabBar's sticky
          top: var(--sticky-identity-h) sits flush below — regardless of
          whether IdentityRow renders on one line or wraps to two at
          narrow widths. */}
      <StickyIdentityWrapper>
        <IdentityRow
          symbol={symbol}
          name={name}
          sector={sector}
          industry={industry}
          isEtf={isEtf}
          businessModel={businessModel}
          onClose={onClose}
          price={price}
          dayChangePct={dayChangePct}
          windowChangePct={windowChangePct}
          windowLabel={windowLabel}
          high52={high52}
          low52={low52}
          marketCap={marketCap}
        />
      </StickyIdentityWrapper>

      {/* Live analysis progress — shown for ANY in-flight run on this
          symbol (including one adopted from the global "N running" pill),
          independent of the staleness gate that controls StaleVerdictBanner. */}
      {(reanalysis?.status === "queued" || reanalysis?.status === "polling") && (
        <HeroAnalysisProgress symbol={symbol} reanalysis={reanalysis} progress={progress} />
      )}

      {/* Promoted into the persistent hero (area-nav IA, slot !== "full"): the
          price chart + its "what moved it" attribution panel sit ABOVE the
          AreaNav so the live price context is shared across every area (Brief /
          Idea Lab / Street / Company / Sources). NOT inside
          StickyIdentityWrapper — this block SCROLLS; only the identity row
          stays put. Under slot="full" (flag-off) the chart stays in its
          ORIGINAL body position instead (see bodyNode), so flag-off is
          byte-identical even with the stale/rebased banners or PositionStrip
          rendering above the chart. */}
      {slot !== "full" && (
        <div
          style={{
            display: "flex",
            flexDirection: "column",
            gap: 14,
            padding: "8px 0 0",
          }}
        >
          {chartAndMoves}
        </div>
      )}
    </>
  );

  const bodyNode = (
      /* Inner column — everything below the sticky identity bar.
          Separate <div> so SymbolHero's outer is a Fragment, making
          StickyIdentityWrapper's parent SymbolPage's root (full scroll
          height) rather than a 650px-tall flex container — which would
          otherwise bound the sticky range. */
      <div
        style={{
          display: "flex",
          flexDirection: "column",
          gap: 14,
          padding: "8px 0 20px",
          borderBottom: "1px solid var(--border, rgba(255,255,255,0.08))",
        }}
      >
        {/* Phase 0 of the driver-model plan (2026-09-05): the stale-verdict
            banner left the hero with the verdict it announced. There is no
            Dawo verdict on this page any more, so nothing here can be stale
            in that sense; freshness is carried per number by its basis. */}

        {/* Phase 7.30 — rebase caption. Only renders when _rebased=true. */}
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

        NOTE (area-nav IA): under slot="header"/"body" the price chart + "what
        moved it" panel are PROMOTED into the persistent hero header (above the
        AreaNav, shared across areas) — see headerNode above. Under slot="full"
        (flag-off) they render HERE in their original position (byte-identical).
      */}
      {slot === "full" && chartAndMoves}

      {/* Row 4 — Dawo's call vs Street consensus, side-by-side on desktop,
          stacked on mobile. Replaces the prior TargetStrip / ViewRibbon /
          ViewPanel / ConsensusSparklines mix (which tangled Dawo + Street
          data on the same rails with no source labels). */}

      {/* MVP M2 — onboarding entry leads with the QUESTION, not the verdict.
          Only when the onboarding flow routed the user here (session flag).
          Sits above the analyst-voice lede so the page reads question-first. */}
      {onboardingEntry && (
        <OnboardingBriefCue symbol={symbol} variantPerception={ck?.variant_perception} />
      )}

      {/* v1.3 — the LEAD claim: what the price requires, and how unusual that
          is. Sits ABOVE the analyst-voice lede and the verdict because the
          verdict is no longer the headline: `view` is retained in the record
          (the measurement depends on it) and demoted on the surface. Renders
          nothing for a name that does not invert, or when no cohort prior
          resolves — an absent feasibility is not a passing one. */}
      <RequiredPathLede symbol={symbol} />

      {/* Analyst-voice lede — "what the Street is missing" + track record, the
          hook that frames the call as an analyst's work product. */}
      <AnalystVoiceLede symbol={symbol} variantPerception={ck?.variant_perception} />

      {/* L1 (rd) — trust ribbon directly under the verdict lede: the verdict
          cleared reconciliation + the count of independent sources behind it.
          A thin, positive trust substrate before the evidence drill-down. */}
      {trustRibbon}

      {/* Phase 4 (ship-dark, NEXT_PUBLIC_XE_BRIEF) — the Expectations-Engine
          surface: "what's priced in" + fair-value interval band + expected-
          return decomposition + trigger chips. Gated internally on the flag AND
          engine authorship (checklist.engine === 'expectations_engine:v1'), so
          it is a no-op on legacy rows / with the flag off. Numbers come from the
          locked checklist; the narrator prose is a validated layer on top. */}
      <XeBriefPanel
        checklist={ck}
        spot={price}
        symbol={symbol}
        onTriggerClick={onCatalystClick}
        onUserDistribution={setXeUserDist}
        appliedDriverOverrides={xeApplied?.overrides ?? null}
        appliedLabel={xeApplied?.label ?? null}
      />

      {/* ACC M1.A — the visible conviction RECORD + the "confident hold,
          because →" capture. Dawo gave the evidence (verdict + "what the Street
          is missing" above); now the user authors the call AND sees their own
          accumulating record. YourConvictions leads with the latest call when
          one exists (+ "Update your call" + an expandable history), else shows
          the bare capture form — the *capture* step of the Answer→Capture→
          Revisit→Compound loop, research not advice. Suppressed on a stale
          verdict (the evidence the user would be authoring against has been
          scrubbed). Renders under the redesign only.
          TODO: wire entry-context provenance — Phase 1 routes the bell/price
          entries so `triggerProvenance` reflects how the Brief was opened;
          today it best-effort defaults to 'pull'. */}
      {rd && !staleVerdict && (
        <YourConvictions
          symbol={symbol}
          triggerProvenance="pull"
          groundedSignals={groundedSignals}
          // C1 "front door -> capture": a name the user does NOT hold is a
          // research candidate -> the Would-buy/Watching/Pass vocabulary, not
          // Hold/Add/Trim/Exit. `holding` is the real position, so there is no
          // mislabel risk.
          captureMode={holding ? "held" : "candidate"}
        />
      )}

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "1fr",
          gap: isPhone ? 12 : 14,
          alignItems: "stretch",
        }}
      >
        {/* Phase 0 of the driver-model plan (2026-09-05): DawoCallCard
            (verdict + 12-month target + conviction) is retired from the
            hero. Dawo does not tell the user what the stock is worth; it
            shows what the price needs to be true and lets the user author
            the belief. The Street's number stays as one column of context. */}
        <StreetConsensusCard
          symbol={symbol}
          history={consensusTrend?.rating_history_full || []}
          currentPrice={price}
          consensusMean={sellSidePt}
          consensusLow={sellSidePtLow}
          consensusHigh={sellSidePtHigh}
          ratingTrend90d={ratingTrend90d}
          status={consensusTrendStatus}
        />
        </div>

        {/* L2 (rd) — the You/Dawo/Street ThreeWayCompare. SUPERSEDES the L1
            standalone Dawo-only distribution: that figure's Dawo curve IS this
            overlay's Dawo curve, so we never stack two distributions in the
            hero — this is the single distribution surface under the flag. It
            promotes the funnel's verdict-first OUTPUT (the price-probability
            distribution, default view) and makes variant perception concrete:
            Dawo's Monte-Carlo curve + the Street's approximate band (+ the
            user's "You" mixture once edited), a divergence callout, and a
            ladder toggle. Read-only here — the editable repricing figure still
            lives in the Valuation Lab (ValuationTab). Only when the backend
            computed something comparable and the verdict isn't stale (stale
            rows null the targets). */}
        {rd && (priceDistribution || sellSidePt != null) && !staleVerdict && (
          <ThreeWayCompare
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
            youDistributionOverride={
              xeUserDist?.hasEdits
                ? { quantiles: xeUserDist.quantiles, hasEdits: true }
                : null
            }
          />
        )}

        {/* "Your View" — the user's reworked counter-thesis, beside Dawo's call.
            Appears once they've edited the model + compared. */}
        {yourView?.hasEdits && (
          <YourViewCard symbol={symbol} yourView={yourView} currentPrice={price} onAdjust={onAdjustYourView} />
        )}
        <SuperinvestorLine
          superinvestor={data?.superinvestor}
          gated={data?.gated}
        />
        {/* Track A3 — per-symbol "macro fit" regime read (research-framed).
            Redesign-gated: flag-off = not rendered. Self-fetches + renders
            nothing on miss (no sector / no substrate). */}
        {rd && <MacroFitLine symbol={symbol} />}
        {/* The half of the verdict only this product can answer: what this name
            already is to *you*. Self-fetches and renders nothing when there is
            nothing true to say — no portfolio, or an exposure too small to be
            worth a sentence. */}
        <YourExposure symbol={symbol} />
      </div>
  );

  // `"full"` (default) = header + body in one Fragment — byte-identical to
  // pre-M0. The area-nav renders `"header"` above the AreaNav (persistent) and
  // `"body"` inside the Brief.
  if (slot === "header") return headerNode;
  if (slot === "body") return bodyNode;
  return (
    <>
      {headerNode}
      {bodyNode}
    </>
  );
}
