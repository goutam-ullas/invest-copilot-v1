"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  analystResearch, stockForensic, stockCatalysts,
  fetchEtfReference, filingSentiment, stockInsider, stockForwardModel,
  fetchPriceSnapshot, etfAnalysis, stockPriceHistory, getTaxUnrealized,
  fetchFilingRisks, fetchFilingOpportunities, fetchTranscriptSignals,
  fetchGuidanceTrajectory, fetchGuidanceTrackRecord, fetchSegments,
  fetchCatalystsPlus,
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
  | "catalysts_plus";

export type SymbolData = {
  /** Primary research payload from analystResearch */
  data: any | null;
  /** Detected as ETF via fetchEtfReference */
  isEtf: boolean;
  /** ETF analysis (auto-fetched when isEtf) */
  etfData: EtfAnalysisResponse | null;
  /** Price history series for the chart (everyone gets it) */
  priceSeries: Array<{ date: string; close: number }>;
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
    setFilingRisks(null);
    setFilingOpportunities(null);
    setTranscriptSignals(null);
    setGuidanceTrajectory(null);
    setGuidanceTrackRecord(null);
    setSegments(null);
    setCatalystsPlus(null);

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
        // Phase 7.24 sub-bug — target_range reconciliation. BKNG's latest
        // analyst_research row has target_base=$4206 from pre-split
        // analysis, but live price is now $186 (post-split / data
        // correction). Recomputing upside_pct = $4206 / $186 yields 2145%,
        // which then lights up the hero as a "strong buy" against reality.
        // When price drift is extreme (>40%), the whole verdict was
        // composed against a different price regime and its target/upside
        // are not comparable to today's quote. Null them out on the
        // snapshot so downstream readers (SymbolHero, TargetStrip,
        // ScenarioBar) fall through to their missing-data placeholders
        // instead of publishing nonsense.
        // Phase 7.24/Bug 10 — drift threshold is 5%, not 40%. The earlier
        // threshold made the hero 'work' for splits but still published
        // nonsense upsides at ±10-35% drift. 5% is roughly the band the
        // LA itself uses to classify POSITIVE/NEGATIVE/NEUTRAL views —
        // past that, the verdict's targets aren't comparable to today's
        // price regardless of whether a split happened. The StaleVerdictBanner
        // explains the suppression and offers a one-click re-analysis.
        if (priceDrift !== null && priceDrift > 0.05) {
          if (shaped && typeof shaped === "object") {
            // Phase 7.24/Bug 10 hotfix — previous version only nulled the
            // top-level target_range + upside_pct. SymbolHero reads via a
            // cascade (scenarios.bear.price ?? tr.target_low ?? ck.target_low)
            // so stale checklist_json targets and scenario blended prices
            // both leaked through when target_range was nulled. Blanket-null
            // every target field on every path the hero reads from.
            const scrub = (ck: any) => {
              if (!ck || typeof ck !== "object") return ck;
              const out: any = { ...ck };
              for (const key of [
                "target_low", "target_base", "target_high", "expected_price",
                "per_scenario_blended_prices", "per_scenario_method_prices",
                "sell_side_pt", "sell_side_pt_low", "sell_side_pt_high",
                "canonical_targets",
                // Phase 7.24/Bug 10 hotfix #2 — SymbolHero also reads
                //   scenariosRaw = data.scenarios || ck.scenarios
                //   targetBase = scenariosRaw?.base?.price ?? ...
                //   rawBear = scenariosRaw?.bear?.price ?? ck.stress_summary?.min_price
                // The previous scrub missed both — BKNG showed
                //   base $5377.98 / bull $5871 / bear $2421 / +2795.9%
                // because ck.scenarios still carried those values. Null them
                // everywhere the cascade can pick them up.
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
                  _stale_reason: `price drifted ${(priceDrift * 100).toFixed(0)}% since analysis`,
                },
                checklist_json: scrub(shaped.checklist_json),
              };
            } else {
              shaped = { ...shaped, checklist_json: scrub(shaped.checklist_json) };
            }
          }
        }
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
    }
  }, [symbol, held]);

  return {
    data, isEtf, etfData, priceSeries,
    forensic, catalysts, sentiment, insider, forwardModel, taxLots,
    filingRisks, filingOpportunities, transcriptSignals,
    guidanceTrajectory, guidanceTrackRecord, segments, catalystsPlus,
    loading, lazyLoad,
  };
}
