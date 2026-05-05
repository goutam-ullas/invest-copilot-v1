"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  analystResearch, stockForensic, stockCatalysts,
  fetchEtfReference, filingSentiment, stockInsider, stockForwardModel,
  fetchPriceSnapshot, etfAnalysis, stockPriceHistory, getTaxUnrealized,
  fetchFilingRisks, fetchFilingOpportunities, fetchTranscriptSignals,
  fetchGuidanceTrajectory, fetchGuidanceTrackRecord, fetchSegments,
  fetchCatalystsPlus,
  fetchEarningsHistory,
  isAuthExpiredError,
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
  | "earnings_history";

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
  /** Phase J2 — past earnings event rows for the price-chart event-dot
   *  overlay. Lazy-loaded; null until the chart triggers `lazyLoad("earnings_history")`. */
  earningsHistory: any[] | null;
  /** Primary fetch in flight */
  loading: boolean;
  /** Trigger a lazy section fetch (idempotent) */
  lazyLoad: (section: LazySection) => void;
};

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
  const [loading, setLoading] = useState(true);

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
    ]).then(([rRes, eRes, pRes, snapRes]) => {
      if (cancelled) return;

      const resData = rRes.status === "fulfilled" ? (rRes.value as any) : null;

      const etfDetected = !!(eRes.status === "fulfilled" && eRes.value);
      setIsEtf(etfDetected);

      if (pRes.status === "fulfilled" && pRes.value) {
        const resp: any = pRes.value;
        const dates: string[] = resp.dates || [];
        const prices: number[] = resp.price_series || [];
        setPriceSeries(dates.map((d, i) => ({ date: d, close: prices[i] })));
      } else if (pRes.status === "rejected" && isAuthExpiredError(pRes.reason)) {
        // Surface auth-expiry as a distinct state. Without this, an
        // expired Supabase JWT silently leaves priceSeries=[] and the
        // chart renders "Insufficient price history" — confusing UX
        // when the real problem is a recoverable session expiry.
        setPriceSeriesError("auth");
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
        const analysisPrice: number | null = typeof stalePs.price === "number" ? stalePs.price : null;
        const analysisTs: string | null =
          stalePs.asof_ts || shaped.research?.as_of || shaped.as_of || null;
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

        // Split-ratio detection: when live/analysis lands near 1/N or N
        // for small-integer N in {2,3,5,10,20,30}, the drift is almost
        // certainly a split (forward or reverse) rather than a market
        // move. Surface the ratio so the banner can say "possible 10:1
        // split" instead of the generic "price moved 95%".
        let splitHint: string | null = null;
        if (
          priceDrift !== null && priceDrift > SCRUB_MIN_DRIFT &&
          typeof analysisPrice === "number" && analysisPrice > 0 &&
          typeof liveSnap.price === "number" && liveSnap.price > 0
        ) {
          const forwardRatio = analysisPrice / liveSnap.price; // pre/post for forward split
          const reverseRatio = liveSnap.price / analysisPrice; // pre/post for reverse split
          const CANDIDATES = [2, 3, 4, 5, 7, 10, 15, 20, 30];
          const TOLERANCE = 0.15; // within 15% of an integer ratio
          for (const n of CANDIDATES) {
            if (Math.abs(forwardRatio - n) / n <= TOLERANCE) {
              splitHint = `possible ${n}:1 forward split`;
              break;
            }
            if (Math.abs(reverseRatio - n) / n <= TOLERANCE) {
              splitHint = `possible 1:${n} reverse split`;
              break;
            }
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
                  _stale_reason: splitHint
                    ? `${splitHint}; targets above may reflect pre-split values`
                    : `price drifted ${(priceDrift * 100).toFixed(0)}% since analysis`,
                  _stale_reason_hint: splitHint ? "possible_split" : "large_drift",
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
    }
  }, [symbol, held]);

  return {
    data, isEtf, etfData, priceSeries, priceSeriesError,
    forensic, catalysts, sentiment, insider, forwardModel, taxLots,
    filingRisks, filingOpportunities, transcriptSignals,
    guidanceTrajectory, guidanceTrackRecord, segments, catalystsPlus,
    earningsHistory,
    loading, lazyLoad,
  };
}
