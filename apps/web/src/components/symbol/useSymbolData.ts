"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useAnalysisRuns } from "@/providers/AnalysisRunsProvider";
import {
  analystResearch, stockForensic, stockCatalysts,
  fetchEtfReference, filingSentiment, stockInsider, stockForwardModel,
  fetchPriceSnapshot, etfAnalysis, stockPriceHistory, getTaxUnrealized,
  fetchFilingRisks, fetchFilingOpportunities, fetchTranscriptSignals,
  fetchGuidanceTrajectory, fetchGuidanceTrackRecord, fetchSegments,
  fetchCatalystsPlus, fetchFinancialsHistory,
  fetchEarningsHistory,
  fetchRecentSplit,
  triggerSymbolReanalysis,
  analystProgress,
  isAuthExpiredError,
  type AnalystProgressResponse,
} from "@/lib/client";
import type {
  ForensicSignalsResponse, CatalystItem, FilingSentimentResponse,
  EtfAnalysisResponse, UnrealizedGainEntry,
} from "@/lib/types";

export type LazySection =
  | "forensic"
  | "catalysts"
  | "sentiment"
  | "insider"
  | "forward"
  | "tax_lots"
  | "filing_risks"
  | "filing_opportunities"
  | "transcript_signals"
  | "guidance_trajectory"
  | "guidance_track_record"
  | "segments"
  | "catalysts_plus"
  | "earnings_history"
  | "financials_history";

export type SymbolData = {
  /** Primary research payload from analystResearch */
  data: any | null;
  /** Detected as ETF via fetchEtfReference */
  isEtf: boolean;
  /** ETF analysis (auto-fetched when isEtf) */
  etfData: EtfAnalysisResponse | null;
  /** Price history series for the chart (everyone gets it) */
  priceSeries: Array<{ date: string; close: number }>;
  /** When the price-history fetch fails distinctly from "no data": flags
   *  an expired-session 401 so the chart can show a re-auth prompt instead
   *  of "Insufficient price history" (the default empty-state message). */
  priceSeriesError: "auth" | null;
  /** Lazy-loaded: forensic signals */
  forensic: ForensicSignalsResponse | null;
  /** Lazy-loaded: upcoming catalysts */
  catalysts: CatalystItem[];
  /** Lazy-loaded: filing sentiment */
  sentiment: FilingSentimentResponse | null;
  /** Lazy-loaded: insider activity */
  insider: any | null;
  /** Lazy-loaded: forward model */
  forwardModel: any | null;
  /** Lazy-loaded (held only): tax lots for this symbol */
  taxLots: UnrealizedGainEntry[];
  /** Phase 7 PR3 additions */
  filingRisks: any | null;
  filingOpportunities: any | null;
  transcriptSignals: any | null;
  guidanceTrajectory: any | null;
  guidanceTrackRecord: any | null;
  segments: any | null;
  catalystsPlus: any | null;
  financialsHistory: any | null;
  /** Phase J2 — past earnings event rows for the price-chart event-dot
   *  overlay. Lazy-loaded; null until the chart triggers `lazyLoad("earnings_history")`. */
  earningsHistory: any[] | null;
  /** Primary fetch in flight */
  loading: boolean;
  /** Trigger a lazy section fetch (idempotent) */
  lazyLoad: (section: LazySection) => void;
  /** State of an in-flight reanalyse triggered by the user. Drives the
   *  StaleVerdictBanner state machine (queued → polling → ready/timeout). */
  reanalysis: {
    /** "idle" — no reanalyse has been triggered.
     *  "queued" — POST succeeded; waiting for first poll.
     *  "polling" — polls in flight; spinner UI.
     *  "ready" — fresh row arrived; brief success state before idle.
     *  "timeout" — 10 min elapsed without a new row.
     *  "blocked" — backend refused (e.g. starter quota). */
    status: "idle" | "queued" | "polling" | "ready" | "timeout" | "blocked";
    /** When the user clicked Reanalyse (ms epoch). */
    startedAt: number | null;
    /** Run ID returned by the enqueue (null when status === "idle"). */
    runId: string | null;
    /** Reason string for blocked / timeout states. */
    error: string | null;
  };
  /** Imperatively trigger a reanalyse + start polling for the result. */
  triggerReanalysis: () => Promise<void>;
  /** 2026-05-20 Phase B — per-run progress snapshot. Populated while
   *  reanalysis.status ∈ {queued, polling} and the backend has a row
   *  in analyst_run_progress (i.e. the run was instrumented). null for
   *  pre-Phase-B runs or when the row hasn't materialised yet — in
   *  which case the AnalysisProgressPanel falls back to the simple
   *  spinner. */
  progress: AnalystProgressResponse | null;
};

const REANALYSE_POLL_INTERVAL_MS = 20_000;
const REANALYSE_TIMEOUT_MS = 10 * 60 * 1000;

/**
 * Consolidated data hook for SymbolCard. Replaces the two separate effects
 * in StockResearchCardV2 and HoldingDetailV2.
 *
 * On mount (parallel): analystResearch, fetchEtfReference, stockPriceHistory.
 * On ETF detected: auto-fetches etfAnalysis.
 * Lazy sections fire once each via lazyLoad() on IntersectionObserver hits.
 */
export function useSymbolData(symbol: string, held: boolean): SymbolData {
  const [data, setData] = useState<any | null>(null);
  const [isEtf, setIsEtf] = useState(false);
  const [etfData, setEtfData] = useState<EtfAnalysisResponse | null>(null);
  const [priceSeries, setPriceSeries] = useState<Array<{ date: string; close: number }>>([]);
  const [priceSeriesError, setPriceSeriesError] = useState<"auth" | null>(null);
  const [forensic, setForensic] = useState<ForensicSignalsResponse | null>(null);
  const [catalysts, setCatalysts] = useState<CatalystItem[]>([]);
  const [sentiment, setSentiment] = useState<FilingSentimentResponse | null>(null);
  const [insider, setInsider] = useState<any | null>(null);
  const [forwardModel, setForwardModel] = useState<any | null>(null);
  const [taxLots, setTaxLots] = useState<UnrealizedGainEntry[]>([]);
  const [filingRisks, setFilingRisks] = useState<any | null>(null);
  const [filingOpportunities, setFilingOpportunities] = useState<any | null>(null);
  const [transcriptSignals, setTranscriptSignals] = useState<any | null>(null);
  const [guidanceTrajectory, setGuidanceTrajectory] = useState<any | null>(null);
  const [guidanceTrackRecord, setGuidanceTrackRecord] = useState<any | null>(null);
  const [segments, setSegments] = useState<any | null>(null);
  const [catalystsPlus, setCatalystsPlus] = useState<any | null>(null);
  const [earningsHistory, setEarningsHistory] = useState<any[] | null>(null);
  const [financialsHistory, setFinancialsHistory] = useState<any | null>(null);
  const [loading, setLoading] = useState(true);

  // Reanalyse state machine. Idle until the user clicks Reanalyse, then
  // queued → polling → (ready | timeout | blocked).
  const [reanalysis, setReanalysis] = useState<SymbolData["reanalysis"]>({
    status: "idle",
    startedAt: null,
    runId: null,
    error: null,
  });
  // Stash the run_ts at the moment Reanalyse was clicked so the polling
  // loop can detect "freshness" by comparing against this baseline. A
  // ref (not state) so updates inside setInterval don't restart it.
  const reanalysisBaselineRunTs = useRef<string | null>(null);

  // 2026-05-20 Phase B — per-run progress snapshot for the stage
  // checklist. Polled in parallel with the research-freshness poll
  // while reanalysis.status is queued/polling.
  const [progress, setProgress] = useState<AnalystProgressResponse | null>(null);

  // 2026-05-25 — the global "N analyses running" tracker. When the user
  // lands on a symbol whose run is already in flight (e.g. they clicked
  // the running pill), there's no `{status:"pending"}` response to seed
  // the progress UI — a stale card is served instead. Cross-reference the
  // active-runs list so we can adopt that run and drive the live
  // checklist + a SERVER-anchored timer (fixes the timer resetting on
  // every navigation and the missing stage steps).
  const { activeRuns } = useAnalysisRuns();
  const activeRunForSymbol = useMemo(
    () => activeRuns.find((r) => (r.symbol || "").toUpperCase() === symbol.toUpperCase()) || null,
    [activeRuns, symbol],
  );

  // Track which lazy fetches have been triggered (symbol-scoped)
  const fetched = useRef<Set<string>>(new Set());

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    fetched.current.clear();
    // reset lazy state for new symbol
    setForensic(null);
    setCatalysts([]);
    setSentiment(null);
    setInsider(null);
    setForwardModel(null);
    setTaxLots([]);
    setEtfData(null);
    setPriceSeries([]);
    setPriceSeriesError(null);
    setFilingRisks(null);
    setFilingOpportunities(null);
    setTranscriptSignals(null);
    setGuidanceTrajectory(null);
    setGuidanceTrackRecord(null);
    setSegments(null);
    setCatalystsPlus(null);
    setEarningsHistory(null);
    setFinancialsHistory(null);

    // Phase 7.24/Bug 2 — always fetch a FRESH price_snapshot in parallel
    // with the research payload. The research row carries `price_snapshot.price`
    // from when the LA ran (could be hours/days stale); the user sees a
    // different number on Holdings (which reads live `mkt_price`). Fetching
    // the live snapshot lets the hero display the current price while
    // preserving the analysis-time price for "as-of" microcopy.
    Promise.allSettled([
      analystResearch(symbol),
      fetchEtfReference(symbol),
      stockPriceHistory(symbol),
      fetchPriceSnapshot(symbol),
    ]).then(async ([rRes, eRes, pRes, snapRes]) => {
      if (cancelled) return;

      const resData = rRes.status === "fulfilled" ? (rRes.value as any) : null;

      const etfDetected = !!(eRes.status === "fulfilled" && eRes.value);
      setIsEtf(etfDetected);

      if (pRes.status === "fulfilled" && pRes.value) {
        const resp: any = pRes.value;
        const dates: string[] = resp.dates || [];
        const prices: number[] = resp.price_series || [];
        const spyReturns: (number | null)[] = resp.spy_return_series || [];
        const volumes: (number | null)[] = resp.volume_series || [];
        if (dates.length > 0) {
          setPriceSeries(
            dates.map((d, i) => ({
              date: d,
              close: prices[i],
              // Surface SPY return % so the chart can render an SPY
              // benchmark overlay. null when the backend couldn't pair
              // the date with a SPY row.
              spyReturn: typeof spyReturns[i] === "number" ? spyReturns[i] : null,
              // Daily volume for the Vol toggle. null when thin data.
              volume: typeof volumes[i] === "number" ? volumes[i] : null,
            })),
          );
        } else {
          // Backend returned 200 but no rows (e.g. cold-start race for a
          // freshly-seeded demo symbol, or transient market_data outage).
          // Retry once after 2s before showing "Insufficient price history".
          console.warn(`[priceSeries] empty response for ${symbol}; retrying in 2s`);
          setTimeout(async () => {
            if (cancelled) return;
            try {
              const retry = await stockPriceHistory(symbol);
              if (cancelled || !retry) return;
              const retryDates: string[] = (retry as any).dates || [];
              const retryPrices: number[] = (retry as any).price_series || [];
              const retrySpy: (number | null)[] = (retry as any).spy_return_series || [];
              if (retryDates.length > 0) {
                setPriceSeries(retryDates.map((d, i) => ({
                  date: d,
                  close: retryPrices[i],
                  spyReturn: typeof retrySpy[i] === "number" ? retrySpy[i] : null,
                })));
              } else {
                console.warn(`[priceSeries] retry still empty for ${symbol}`);
              }
            } catch (e) {
              console.warn(`[priceSeries] retry threw for ${symbol}:`, e);
            }
          }, 2000);
        }
      } else if (pRes.status === "rejected" && isAuthExpiredError(pRes.reason)) {
        // Surface auth-expiry as a distinct state. Without this, an
        // expired Supabase JWT silently leaves priceSeries=[] and the
        // chart renders "Insufficient price history" — confusing UX
        // when the real problem is a recoverable session expiry.
        setPriceSeriesError("auth");
      } else if (pRes.status === "rejected") {
        // Non-auth rejection (network blip, transient 5xx, plan-limit
        // 403 → null sentinel handled above). Log to console so
        // devtools shows the real reason instead of the silent
        // "Insufficient price history" fallback. Retry once.
        console.warn(`[priceSeries] fetch failed for ${symbol}:`, pRes.reason);
        setTimeout(async () => {
          if (cancelled) return;
          try {
            const retry = await stockPriceHistory(symbol);
            if (cancelled || !retry) return;
            const retryDates: string[] = (retry as any).dates || [];
            const retryPrices: number[] = (retry as any).price_series || [];
            const retrySpy: (number | null)[] = (retry as any).spy_return_series || [];
            const retryVol: (number | null)[] = (retry as any).volume_series || [];
            if (retryDates.length > 0) {
              setPriceSeries(retryDates.map((d, i) => ({
                date: d,
                close: retryPrices[i],
                spyReturn: typeof retrySpy[i] === "number" ? retrySpy[i] : null,
                volume: typeof retryVol[i] === "number" ? retryVol[i] : null,
              })));
            }
          } catch (e) {
            if (isAuthExpiredError(e)) {
              setPriceSeriesError("auth");
            } else {
              console.warn(`[priceSeries] retry failed for ${symbol}:`, e);
            }
          }
        }, 2000);
      } else if (pRes.status === "fulfilled" && !pRes.value) {
        // Sentinel-null (plan-limit 403) — the chart isn't behind a
        // plan gate, so this shouldn't normally fire. Log + retry in
        // case it's a transient session-state bug.
        console.warn(`[priceSeries] null response for ${symbol} (plan-limit sentinel?)`);
        setTimeout(async () => {
          if (cancelled) return;
          try {
            const retry = await stockPriceHistory(symbol);
            if (cancelled || !retry) return;
            const retryDates: string[] = (retry as any).dates || [];
            const retryPrices: number[] = (retry as any).price_series || [];
            const retrySpy: (number | null)[] = (retry as any).spy_return_series || [];
            const retryVol: (number | null)[] = (retry as any).volume_series || [];
            if (retryDates.length > 0) {
              setPriceSeries(retryDates.map((d, i) => ({
                date: d,
                close: retryPrices[i],
                spyReturn: typeof retrySpy[i] === "number" ? retrySpy[i] : null,
                volume: typeof retryVol[i] === "number" ? retryVol[i] : null,
              })));
            }
          } catch {}
        }, 2000);
      }

      // Merge the live price_snapshot on top of the research row's stale copy
      // so `research.price_snapshot.price` reflects CURRENT price everywhere
      // it's read downstream. Preserve the stale value under
      // `analysis_price` + `analysis_ts` so the hero can show a
      // "price at analysis" microcopy when drift is material.
      let shaped: any = resData;
      const liveSnap = snapRes.status === "fulfilled" && (snapRes.value as any)?.ok
        ? (snapRes.value as any).price_snapshot
        : null;
      if (shaped && liveSnap && typeof liveSnap.price === "number") {
        const stalePs: any = shaped.price_snapshot || shaped.research?.price_snapshot || {};
        // Phase Q6 (2026-05-13) — the backend `_refresh_price_snapshot_
        // live` overlay now writes `analysis_price` + `analysis_ts`
        // directly onto the snapshot at read time. Prefer those when
        // present; fall back to deriving them from `stalePs.price` /
        // `asof_ts` for older response shapes. Pre-Q6 the client-side
        // derivation overwrote whatever the backend supplied (because
        // `stalePs.price` was the stale value back then), which
        // defeats the new overlay if not guarded.
        const analysisPrice: number | null =
          typeof stalePs.analysis_price === "number"
            ? stalePs.analysis_price
            : typeof stalePs.price === "number"
              ? stalePs.price
              : null;
        const analysisTs: string | null =
          stalePs.analysis_ts ||
          stalePs.asof_ts ||
          shaped.research?.as_of ||
          shaped.as_of ||
          null;
        const mergedPs: any = {
          ...stalePs,
          ...liveSnap,
          analysis_price: analysisPrice,
          analysis_ts: analysisTs,
        };
        // Phase 7.24/Bug 9 — market_cap reconciliation. The research row's
        // stored market_cap was captured when the LA ran; if the live quote
        // has moved materially since (stock split, large drawdown, big
        // rally), the stale mkt_cap no longer reconciles with the displayed
        // price. If the live endpoint didn't supply its own market_cap and
        // the price has drifted >15% from the analysis-time price, drop
        // mkt_cap rather than show a value the user can't square with the
        // price (NFLX $76 + $326B → implied 4.2B shares vs real 430M).
        const liveHasMktCap = typeof liveSnap.market_cap === "number" && liveSnap.market_cap > 0;
        let priceDrift: number | null = null;
        if (typeof analysisPrice === "number" && analysisPrice > 0 && typeof liveSnap.price === "number") {
          priceDrift = Math.abs((liveSnap.price - analysisPrice) / analysisPrice);
        }
        if (!liveHasMktCap && priceDrift !== null && priceDrift > 0.15) {
          mergedPs.market_cap = null;
        }
        // Phase 7.30 — three-tier drift handling. Previous logic did a
        // binary "drift > 5% → null everything + show alarm banner",
        // which over-corrected for normal market volatility: a 6%
        // intraday move shouldn't invalidate a week-old analysis whose
        // fair-value estimates, scenario catalysts, and risk factors
        // all remain valid. Only upside% and the view label need to be
        // re-anchored against live price.
        //
        //   ≤ 5%   → do nothing. Hero already recomputes upside vs live.
        //   5-40%  → REBASE. Keep targets/scenarios/thesis intact. Flag
        //            `_rebased=true` so the hero recomputes the view
        //            label against live price and shows a quiet caption
        //            noting the rebase. No alarm banner.
        //   > 40%  → SCRUB. At this magnitude a split/restatement/
        //            structural break is likely; keeping targets would
        //            publish nonsense (BKNG $4206 target on a $186
        //            post-split price). Keeps the old StaleVerdictBanner
        //            behavior. Split-ratio detection adds a reason hint.
        const REBASE_MIN_DRIFT = 0.05;
        const SCRUB_MIN_DRIFT = 0.40;

        // Split detection: previously a pure ratio heuristic — any 2x
        // price move tripped a confident "possible 1:2 reverse split"
        // assertion (e.g. AMD's $207 → $421 rally on 2026-05-06 was
        // misclassified as a split because reverseRatio = 2.03 fell in
        // the ±15% band). Now anchored to the `stock_splits` table
        // (populated by splits_engine from FMP). If the DB confirms a
        // split since `analysisTs`, surface the actual ratio. Otherwise
        // surface a neutral "large price move" reason.
        let splitHint: string | null = null;
        let splitConfirmed = false;
        if (
          priceDrift !== null && priceDrift > SCRUB_MIN_DRIFT &&
          typeof analysisPrice === "number" && analysisPrice > 0 &&
          typeof liveSnap.price === "number" && liveSnap.price > 0
        ) {
          try {
            const splitInfo = await fetchRecentSplit(symbol, analysisTs);
            if (splitInfo?.has_split && splitInfo.ratio_label) {
              splitConfirmed = true;
              const direction = (splitInfo.factor ?? 1) >= 1 ? "forward" : "reverse";
              splitHint = `${splitInfo.ratio_label} ${direction} split on ${splitInfo.split_date}`;
            }
          } catch {
            // DB lookup failed — fall through to neutral wording (no
            // false-positive split assertion).
          }
        }

        if (priceDrift !== null && priceDrift > SCRUB_MIN_DRIFT) {
          // ── Tier 3 — full scrub. Splits, restatements, or structural
          // breaks. Targets really aren't comparable; publish nothing
          // rather than something misleading.
          if (shaped && typeof shaped === "object") {
            const scrub = (ck: any) => {
              if (!ck || typeof ck !== "object") return ck;
              const out: any = { ...ck };
              for (const key of [
                "target_low", "target_base", "target_high", "expected_price",
                "per_scenario_blended_prices", "per_scenario_method_prices",
                "sell_side_pt", "sell_side_pt_low", "sell_side_pt_high",
                "canonical_targets",
                // The per-method valuation and its spread are prices too. They
                // arrived after this list was written, and without them a
                // scrubbed row would null every other figure while the method
                // breakdown kept rendering pre-split ones.
                "valuation_by_method", "valuation_range", "primary_method",
                "scenarios", "scenario_detail", "stress_summary",
              ]) {
                if (key in out) out[key] = null;
              }
              return out;
            };
            shaped = {
              ...shaped,
              target_range: null,
              upside_pct: null,
              scenarios: null,
              scenario_detail: null,
            };
            if (shaped.research && typeof shaped.research === "object") {
              shaped = {
                ...shaped,
                research: {
                  ...shaped.research,
                  target_range: null,
                  upside_pct: null,
                  checklist_json: scrub(shaped.research.checklist_json),
                  _stale_verdict: true,
                  _stale_reason: splitConfirmed && splitHint
                    ? `${splitHint}; targets above reflect pre-split values`
                    : `large price move (${priceDrift > 0 ? "+" : ""}${(priceDrift * 100).toFixed(0)}% since analysis)`,
                  _stale_reason_hint: splitConfirmed ? "confirmed_split" : "large_drift",
                },
                checklist_json: scrub(shaped.checklist_json),
              };
            } else {
              shaped = { ...shaped, checklist_json: scrub(shaped.checklist_json) };
            }
          }
        } else if (priceDrift !== null && priceDrift > REBASE_MIN_DRIFT) {
          // ── Tier 2 — rebase only. Targets/scenarios/thesis all stay.
          // Hero will recompute upside + view label against live price;
          // RebasedHeroCaption surfaces a subtle "rebased" microcopy.
          if (shaped && typeof shaped === "object" && shaped.research) {
            shaped = {
              ...shaped,
              research: {
                ...shaped.research,
                _rebased: true,
                _rebase_drift: priceDrift,
              },
            };
          }
        }
        // Tier 1 (≤ 5%) — no flag, no change. Hero's existing
        // upside-vs-live recomputation handles everything.
        shaped = { ...shaped, price_snapshot: mergedPs };
        if (shaped.research) {
          shaped = { ...shaped, research: { ...shaped.research, price_snapshot: mergedPs } };
        }
      }
      setData(shaped);
      setLoading(false);

      // Phase A (2026-05-20) — when the backend returns
      // `{status: "pending", run_id}` the LA pipeline is running for
      // this symbol but no row exists yet. Seed the reanalysis state
      // machine so the existing polling effect picks it up and the
      // page transitions from "Analyzing…" to the fresh research card
      // automatically (no manual refresh). The polling loop's
      // "fresh" check already handles the cold-start case where the
      // baseline run_ts is null.
      if (
        shaped &&
        typeof shaped === "object" &&
        (shaped as any).status === "pending"
      ) {
        reanalysisBaselineRunTs.current = null;
        setReanalysis({
          status: "polling",
          startedAt: Date.now(),
          runId: (shaped as any).run_id ?? null,
          error: null,
        });
      }

      // Auto-fetch ETF analysis when this is an ETF
      if (etfDetected && !fetched.current.has("etf_overview")) {
        fetched.current.add("etf_overview");
        etfAnalysis(symbol).then((e) => { if (!cancelled) setEtfData(e); }).catch(() => {});
      }
    });

    return () => { cancelled = true; };
  }, [symbol]);

  const lazyLoad = useCallback((section: LazySection) => {
    if (fetched.current.has(section)) return;
    fetched.current.add(section);
    switch (section) {
      case "forensic":
        stockForensic(symbol).then(setForensic).catch(() => {});
        break;
      case "catalysts":
        stockCatalysts(symbol).then((c) => setCatalysts(Array.isArray(c) ? c : [])).catch(() => {});
        break;
      case "sentiment":
        filingSentiment(symbol).then(setSentiment).catch(() => {});
        break;
      case "insider":
        stockInsider(symbol).then(setInsider).catch(() => {});
        break;
      case "forward":
        stockForwardModel(symbol).then(setForwardModel).catch(() => {});
        break;
      case "tax_lots":
        if (!held) return;
        getTaxUnrealized().then((resp) => {
          const lots = Array.isArray(resp) ? resp : (resp as any)?.lots || [];
          setTaxLots(lots.filter((l: any) => l.symbol === symbol));
        }).catch(() => {});
        break;
      case "filing_risks":
        fetchFilingRisks(symbol).then(setFilingRisks).catch(() => setFilingRisks(null));
        break;
      case "filing_opportunities":
        fetchFilingOpportunities(symbol).then(setFilingOpportunities).catch(() => setFilingOpportunities(null));
        break;
      case "transcript_signals":
        fetchTranscriptSignals(symbol).then(setTranscriptSignals).catch(() => setTranscriptSignals(null));
        break;
      case "guidance_trajectory":
        fetchGuidanceTrajectory(symbol, 4).then(setGuidanceTrajectory).catch(() => setGuidanceTrajectory(null));
        break;
      case "guidance_track_record":
        fetchGuidanceTrackRecord(symbol, 8).then(setGuidanceTrackRecord).catch(() => setGuidanceTrackRecord(null));
        break;
      case "segments":
        fetchSegments(symbol, 4).then(setSegments).catch(() => setSegments(null));
        break;
      case "catalysts_plus":
        fetchCatalystsPlus(symbol, 180).then(setCatalystsPlus).catch(() => setCatalystsPlus(null));
        break;
      case "earnings_history":
        fetchEarningsHistory(symbol)
          .then((rows) => setEarningsHistory(Array.isArray(rows) ? rows : []))
          .catch(() => setEarningsHistory([]));
        break;
      case "financials_history":
        fetchFinancialsHistory(symbol, 8)
          .then(setFinancialsHistory)
          .catch(() => setFinancialsHistory(null));
        break;
    }
  }, [symbol, held]);

  // Reset the reanalyse state machine when the user navigates between
  // symbols — we don't want a stale "polling" badge on the new symbol.
  useEffect(() => {
    setReanalysis({ status: "idle", startedAt: null, runId: null, error: null });
    reanalysisBaselineRunTs.current = null;
    setProgress(null);
  }, [symbol]);

  // Adopt an in-flight run discovered via the global active-runs tracker
  // (the "N running" pill). Anchors the elapsed/timeout clock to the
  // SERVER `started_at` so it's continuous across navigation, and
  // baselines on the currently-shown row's run_ts so the freshness poll
  // only flips to "ready" when a strictly newer analysis lands (not on
  // the stale card already on screen). No-op once we're already tracking
  // this run or the page has reached a terminal state.
  useEffect(() => {
    if (!activeRunForSymbol) return;
    // Wait for the initial research fetch so the baseline run_ts reflects
    // the card currently on screen — otherwise the freshness poll would
    // see a null baseline and immediately treat the stale card as "fresh".
    if (!data) return;
    const startedMs = activeRunForSymbol.started_at
      ? Date.parse(activeRunForSymbol.started_at)
      : Date.now();
    if (reanalysisBaselineRunTs.current == null) {
      reanalysisBaselineRunTs.current = (data as any)?.research?.run_ts ?? null;
    }
    setReanalysis((prev) => {
      if (prev.status === "ready" || prev.status === "timeout" || prev.status === "blocked") return prev;
      if (prev.runId === activeRunForSymbol.run_id && prev.status === "polling") {
        return prev.startedAt === startedMs ? prev : { ...prev, startedAt: startedMs };
      }
      return { status: "polling", startedAt: startedMs, runId: activeRunForSymbol.run_id, error: null };
    });
  }, [activeRunForSymbol, symbol, data]);

  // Poll for fresh analysis after a reanalyse enqueue. Fires every 20s
  // while status ∈ {queued, polling}; bails on a fresher run_ts (success)
  // or after the 10-min timeout. Cleans up on unmount + symbol change.
  useEffect(() => {
    if (reanalysis.status !== "queued" && reanalysis.status !== "polling") return;
    if (!reanalysis.startedAt) return;
    let cancelled = false;
    const poll = async () => {
      if (cancelled) return;
      // Timeout check first — give the user a manual escape hatch.
      if (Date.now() - (reanalysis.startedAt ?? 0) >= REANALYSE_TIMEOUT_MS) {
        setReanalysis((prev) => ({
          ...prev,
          status: "timeout",
          error: "Analysis still running after 10 minutes. Refresh the page in a few minutes.",
        }));
        return;
      }
      try {
        // 2026-05-20 Phase B — parallel-fetch research + progress so the
        // stage checklist updates on every poll without an extra
        // round-trip. analystProgress returns null on 404, so a run
        // pre-dating the Phase B instrumentation gracefully falls back
        // to the simple spinner without breaking the poll loop.
        const progressPromise = reanalysis.runId
          ? analystProgress(reanalysis.runId).catch(() => null)
          : Promise.resolve<AnalystProgressResponse | null>(null);
        const [fresh, prog] = await Promise.all([
          analystResearch(symbol),
          progressPromise,
        ]) as [any, AnalystProgressResponse | null];
        if (cancelled) return;
        if (prog) setProgress(prog);
        const newTs: string | null = fresh?.research?.run_ts ?? null;
        const baseline = reanalysisBaselineRunTs.current;
        // A fresh row arrived if either:
        //   (a) we had a baseline and the new row is strictly newer, OR
        //   (b) we had no baseline (cold start) and a row exists at all.
        const isFresh =
          (baseline && newTs && newTs > baseline) ||
          (!baseline && newTs);
        if (isFresh) {
          setData(fresh);
          setReanalysis({
            status: "ready",
            startedAt: reanalysis.startedAt,
            runId: reanalysis.runId,
            error: null,
          });
          // Auto-clear the "ready" state after 4s so the banner dismisses.
          setTimeout(() => {
            if (!cancelled) {
              setReanalysis((prev) =>
                prev.status === "ready"
                  ? { status: "idle", startedAt: null, runId: null, error: null }
                  : prev
              );
            }
          }, 4_000);
          return;
        }
        // Still waiting — flip queued → polling on the first round.
        if (!cancelled) {
          setReanalysis((prev) =>
            prev.status === "queued" ? { ...prev, status: "polling" } : prev
          );
        }
      } catch {
        // Single-poll failure is non-fatal; keep polling.
      }
    };
    // Fire one poll immediately then every interval.
    poll();
    const id = setInterval(poll, REANALYSE_POLL_INTERVAL_MS);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [reanalysis.status, reanalysis.startedAt, reanalysis.runId, symbol]);

  const triggerReanalysis = useCallback(async () => {
    // Capture baseline BEFORE the network call so a slow POST can't race
    // with a backend write under the same run_ts.
    const baseline: string | null = data?.research?.run_ts ?? null;
    reanalysisBaselineRunTs.current = baseline;
    setReanalysis({
      status: "queued",
      startedAt: Date.now(),
      runId: null,
      error: null,
    });
    try {
      const resp = await triggerSymbolReanalysis(symbol);
      if (resp?.status === "blocked") {
        setReanalysis({
          status: "blocked",
          startedAt: null,
          runId: null,
          error: resp.reason || "blocked",
        });
        return;
      }
      // status === "ready" (cache hit) → we already have a row; refetch
      // to surface it. status === "pending" → start polling.
      if (resp?.status === "ready") {
        try {
          const fresh: any = await analystResearch(symbol);
          setData(fresh);
        } catch {}
        setReanalysis((prev) => ({ ...prev, status: "ready", runId: resp.run_id ?? null }));
        setTimeout(() => {
          setReanalysis((prev) =>
            prev.status === "ready"
              ? { status: "idle", startedAt: null, runId: null, error: null }
              : prev
          );
        }, 3_000);
        return;
      }
      setReanalysis((prev) => ({
        ...prev,
        runId: resp?.run_id ?? null,
      }));
    } catch (e: any) {
      setReanalysis({
        status: "blocked",
        startedAt: null,
        runId: null,
        error: e?.message || "Failed to enqueue reanalysis",
      });
    }
  }, [symbol, data?.research?.run_ts]);

  return {
    data, isEtf, etfData, priceSeries, priceSeriesError,
    forensic, catalysts, sentiment, insider, forwardModel, taxLots,
    filingRisks, filingOpportunities, transcriptSignals,
    guidanceTrajectory, guidanceTrackRecord, segments, catalystsPlus,
    earningsHistory,
    financialsHistory,
    loading, lazyLoad,
    reanalysis, triggerReanalysis,
    progress,
  };
}
