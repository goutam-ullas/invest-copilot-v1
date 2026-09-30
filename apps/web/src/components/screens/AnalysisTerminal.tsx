"use client";

import { useEffect, useState, useCallback, useRef } from "react";
import { useChat } from "@/providers/ChatProvider";
import { useAuth } from "@/providers/AuthProvider";
import { getTooltipStyle, getChartColors, getSeriesColors, getGridColors } from "../charts/theme";
import { isRedesignOn } from "@/lib/useRedesign";
import {
  portfolioXray, portfolioRiskAnalytics, portfolioFactorExposure, portfolioMetrics,
  portfolioPerformance, portfolioPositions, portfolioStressTestAll, portfolioEnrichedHoldings,
  portfolioReview, screenerLatest, earningsCalendar, portfolioEtfStrategy, portfolioRebalancing,
  getAdvisorInsights, dismissAdvisorInsight,
} from "@/lib/client";
import type { ResearchContext } from "@/lib/researchContext";
import {
  LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, Area, AreaChart,
  BarChart, Bar, CartesianGrid, ReferenceLine, Cell, Legend,
} from "recharts";
import { LoadingState } from "@/components/shared/LoadingState";
import { useFormat } from "@/lib/useFormat";
import { useIsMobile } from "@/lib/useIsMobile";
import { fmtCurrencyCompact, concentrationLabel, sectorCount as computeSectorCount } from "@/lib/format";
import { Jargon } from "@/components/shared/Jargon";
// Inline chart components moved to CopilotPanel

// Phase 7.55-F: wire the Phase E risk panels into the production Risk
// section. RiskOverviewPanel runs at the top (3-lens synthesis); the
// stress bar chart is replaced with the richer StressTestResult; MC
// and Replay are lazy-mounted behind expand buttons.
import { RiskOverviewPanel } from "@/components/analysis/RiskOverviewPanel";
import { StressTestResult } from "@/components/analysis/StressTestResult";
import { MonteCarloPanel } from "@/components/analysis/MonteCarloPanel";
import { HistoricalReplayPanel } from "@/components/analysis/HistoricalReplayPanel";
// Phase W1 — same divider component used on per-symbol tabs (P3, R2,
// S1, T) for macro-grouping. Cross-folder import is fine since the
// component is a tiny pure UI primitive.
// TabSectionDivider import retired 2026-05-19 — Risk section macro
// groupings dropped in favor of a single continuous flow.
// 2026-05-18 — Findings consolidation: single hybrid card component
// (rich layout for high-severity, compact row for medium/info) drives
// the merged section that replaces Attention + Next Steps.
import { FindingCard, type Finding } from "@/components/analysis/FindingCard";
// 2026-05-19 — Factor radar surfaces inside the embedded Exposure
// section. Sector allocation uses the inline donut + vs-S&P table
// already defined locally; AllocationCharts.SectorDonut is no longer
// imported because its appearance diverged from the rest of the
// Exposure block.
import { FactorRadar } from "@/components/portfolio/AllocationCharts";
import { Dices, History, ShieldCheck } from "lucide-react";

type Props = {
  onOpenResearch: (symbol: string, context?: ResearchContext) => void;
  onDataReady?: (data: { positions: any[]; totalValue: number; attentionItems: any[]; missingSectors: string[] }) => void;
  /**
   * 2026-05-19 — when true, renders only the diagnostic sections
   * (Performance / Exposure / Risk / Findings) without the jump-bar,
   * snapshot section, loading state, or outer scroll container. Used
   * by PortfolioScreen to embed the Analysis content as part of its
   * unified surface. Standalone usage (the legacy `#analysis` route,
   * now retired) renders the full report when this is omitted/false.
   */
  embedded?: boolean;
};

type Section = "snapshot" | "performance" | "exposure" | "risk" | "findings";

// Diagnose-first flow: Overview -> Performance -> Exposure -> Risk -> Findings.
// (Opportunities promoted to its own top-level tab 2026-05-19.)
const SECTION_LABELS: Record<Section, string> = {
  snapshot: "Overview",
  performance: "Performance",
  exposure: "Exposure",
  risk: "Risk",
  findings: "Findings",
};

/**
 * PortfolioSectionAsk — the section-level "engage & challenge Dawo" footer for
 * the read-only diagnostic sections (Performance / Exposure / Risk). Findings
 * already lets the user push back per-card (FindingCard → onInvestigate); these
 * sections were dead-ends (read a tile, no next move). This mirrors that exact
 * mechanism — both buttons send a PORTFOLIO-level prompt to the chat rail via
 * `investigate` (→ sendMessage), never a symbol-level one — using the same
 * neutral inlineToolBtn house style as the other in-section affordances. The
 * "Challenge" prompt is framed as research/second-opinion, never trade advice.
 */
export function PortfolioSectionAsk({
  ask,
  challenge,
  onAsk,
  disabled,
}: {
  /** Plain-English "explain this section" prompt. */
  ask: string;
  /** Adversarial "push back on this read" prompt. */
  challenge: string;
  onAsk: (prompt: string) => void;
  disabled?: boolean;
}) {
  return (
    <div className="inlineToolRow" style={{ marginTop: 12, marginBottom: 4 }}>
      <button
        type="button"
        className="inlineToolBtn"
        onClick={() => onAsk(ask)}
        disabled={disabled}
      >
        <span className="inlineToolLabel">Ask Dawo about this</span>
        <span className="inlineToolDesc">Talk through what this means for your portfolio</span>
      </button>
      <button
        type="button"
        className="inlineToolBtn"
        onClick={() => onAsk(challenge)}
        disabled={disabled}
      >
        <span className="inlineToolLabel">Challenge this read</span>
        <span className="inlineToolDesc">Make Dawo argue the other side and stress-test it</span>
      </button>
    </div>
  );
}


export function AnalysisTerminal({ onOpenResearch, onDataReady, embedded = false }: Props) {
  const { streaming, sendMessage, clearSuggestions } = useChat();
  const { fmtDS } = useFormat();
  const { ready: authReady } = useAuth();
  const isMobile = useIsMobile();

  const [activeSection, setActiveSection] = useState<Section>("snapshot");
  const [reviewData, setReviewData] = useState<any>(null);
  const [xray, setXray] = useState<any>(null);
  const [risk, setRisk] = useState<any>(null);
  const [factors, setFactors] = useState<any>(null);
  const [metricsData, setMetricsData] = useState<any>(null);
  const [perfData, setPerfData] = useState<any>(null);
  const [positions, setPositions] = useState<any[]>([]);
  const [dataLoading, setDataLoading] = useState(true);
  const [sortCol, setSortCol] = useState<string>("weight");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [perfWindow, setPerfWindow] = useState("year");
  const [perfLoading, setPerfLoading] = useState(true);
  const [stressData, setStressData] = useState<any>(null);
  const [enrichedHoldings, setEnrichedHoldings] = useState<any[]>([]);
  const [hoveredSector, setHoveredSector] = useState<{ name: string; weight: number; x: number; y: number } | null>(null);
  const [screenerStocks, setScreenerStocks] = useState<any[]>([]);
  const [earningsItems, setEarningsItems] = useState<any[]>([]);
  const [etfStrategy, setEtfStrategy] = useState<any[]>([]);
  const [rebalancing, setRebalancing] = useState<any>(null);
  const [insights, setInsights] = useState<any[]>([]);
  const [insightsGated, setInsightsGated] = useState(false);
  const [insightsTotalCount, setInsightsTotalCount] = useState(0);
  const [expandedInsight, setExpandedInsight] = useState<number | null>(null);
  const donutRef = useRef<HTMLDivElement>(null);
  const geoDonutRef = useRef<HTMLDivElement>(null);
  const [hoveredGeo, setHoveredGeo] = useState<{ name: string; weight: number; x: number; y: number } | null>(null);
  const [dataWarming, setDataWarming] = useState(false);
  // Phase 7.55-F: lazy-mount state for the heavy interactive risk panels.
  // Default collapsed so the Analysis page doesn't fire 3 extra ~3-5s API
  // calls (Risk Overview orchestrator, Monte Carlo, Historical Replay) on
  // every load. Click the expand button to mount.
  const [showRiskOverview, setShowRiskOverview] = useState(false);
  const [showMcPanel, setShowMcPanel] = useState(false);
  const [showReplayPanel, setShowReplayPanel] = useState(false);


  // Load portfolio data progressively — show UI as soon as core data arrives.
  // Gated on authReady: on a fresh-login flow the Supabase client cache is
  // primed asynchronously after the React `ready` flag flips, so firing
  // these fetches on bare mount races the auth bootstrap and the
  // opportunities call ends up returning empty (stuck "Scanning…" state).
  useEffect(() => {
    if (!authReady) return;
    let mounted = true;

    // Core data: positions + metrics + xray (fast DB reads, needed for initial render)
    const loadCore = async () => {
      const [pos, m, x] = await Promise.allSettled([
        portfolioPositions().catch(() => null),
        portfolioMetrics().catch(() => null),
        portfolioXray().catch(() => null),
      ]);
      if (!mounted) return;
      if (pos.status === "fulfilled" && pos.value) setPositions(pos.value?.positions || []);
      if (m.status === "fulfilled" && m.value) setMetricsData(m.value);
      if (x.status === "fulfilled" && x.value) setXray(x.value?.xray || x.value);
      setDataLoading(false);
      setPerfLoading(false);
      // Trigger background retries when:
      //   (a) backend explicitly signals `data_warming` (sector_weights
      //       missing or all "Unknown" — see /portfolio/xray route), or
      //   (b) xrayHasNoSignals: a defensive fallback that catches the
      //       case where positions are seeded but signals (pe/roe/div)
      //       haven't propagated. We additionally require positions
      //       to be present — if positions are 0 the user has no
      //       portfolio yet (different empty state, not "warming").
      //   (c) `xrayVal` itself is null/undefined (call failed entirely).
      const warming = x.status === "fulfilled" && (x.value as any)?.data_warming;
      const xrayVal = x.status === "fulfilled" ? ((x.value as any)?.xray || x.value) : null;
      const haveSignals =
        Number.isFinite(xrayVal?.valuation?.pe) ||
        Number.isFinite(xrayVal?.quality?.roe) ||
        Number.isFinite(xrayVal?.income?.div_yield) ||
        // Sector data is the cheapest, fastest derived signal — if we
        // got at least one named sector with non-zero weight, the
        // pipeline has progressed past the "just got positions" state.
        (Array.isArray(xrayVal?.sector_weights) &&
          xrayVal.sector_weights.some(
            (s: any) => s?.sector && s.sector !== "Unknown" && (s.weight || s.weight_pct),
          ));
      const positionsCount = pos.status === "fulfilled" && (pos.value as any)?.positions?.length || 0;
      const xrayMissing = !xrayVal;
      const needsRetry =
        Boolean(warming) ||
        xrayMissing ||
        (positionsCount > 0 && !haveSignals);
      if (needsRetry) setDataWarming(true);
      if (needsRetry && mounted) {
        // Cap total visible warming at ~15s (was 59s). After that,
        // accept whatever data we have and let the report render —
        // individual sections degrade gracefully on missing fields,
        // and a stuck banner is worse than a partially-empty report.
        const retryDelays = [2000, 5000, 8000];
        let attempt = 0;
        const doRetry = () => {
          if (!mounted || attempt >= retryDelays.length) {
            if (mounted) setDataWarming(false);
            return;
          }
          setTimeout(() => {
            if (!mounted) return;
            Promise.allSettled([
              portfolioMetrics().catch(() => null),
              portfolioXray().catch(() => null),
              portfolioEnrichedHoldings().catch(() => null),
              portfolioReview().catch(() => null),
            ]).then((retry) => {
              if (!mounted) return;
              if (retry[0].status === "fulfilled" && retry[0].value) setMetricsData(retry[0].value);
              if (retry[1].status === "fulfilled" && retry[1].value) setXray((retry[1].value as any)?.xray || retry[1].value);
              if (retry[2].status === "fulfilled" && retry[2].value) setEnrichedHoldings((retry[2].value as any)?.holdings || []);
              if (retry[3].status === "fulfilled" && retry[3].value) setReviewData(retry[3].value);
              const stillWarming = retry[1].status === "fulfilled" && (retry[1].value as any)?.data_warming;
              const retryXray = retry[1].status === "fulfilled" ? ((retry[1].value as any)?.xray || retry[1].value) : null;
              const stillHaveSignals =
                Number.isFinite(retryXray?.valuation?.pe) ||
                Number.isFinite(retryXray?.quality?.roe) ||
                Number.isFinite(retryXray?.income?.div_yield) ||
                (Array.isArray(retryXray?.sector_weights) &&
                  retryXray.sector_weights.some(
                    (s: any) => s?.sector && s.sector !== "Unknown" && (s.weight || s.weight_pct),
                  ));
              if (stillWarming || (!stillHaveSignals && retryXray)) {
                attempt++;
                doRetry();
              } else {
                setDataWarming(false);
              }
            });
          }, retryDelays[attempt]);
        };
        doRetry();
      }
    };

    // Secondary data: loaded in background, updates UI progressively as each resolves
    const loadSecondary = () => {
      portfolioRiskAnalytics().then((d) => mounted && d && setRisk(d)).catch(() => {});
      portfolioFactorExposure().then((d) => mounted && d && setFactors(d)).catch(() => {});
      portfolioPerformance("year").then((d) => mounted && d && setPerfData(d)).catch(() => {});
      portfolioEnrichedHoldings().then((d) => mounted && d && setEnrichedHoldings(d?.holdings || [])).catch(() => {});
      portfolioReview().then((d) => mounted && d && setReviewData(d)).catch(() => {});
      screenerLatest(50).then((d) => mounted && d && setScreenerStocks(d?.results || [])).catch(() => {});
      earningsCalendar().then((d) => mounted && d && setEarningsItems(d?.items || [])).catch(() => {});
      // Stress test is slow (90s timeout) — load fully independently
      portfolioStressTestAll().then((d) => mounted && d && setStressData(d)).catch(() => {});
      // ETF strategy + rebalancing (new enrichment endpoints)
      portfolioEtfStrategy().then((d) => mounted && d?.ok && setEtfStrategy(d.etf_details || [])).catch(() => {});
      portfolioRebalancing().then((d) => mounted && d?.ok && setRebalancing(d.rebalancing)).catch(() => {});
      // 2026-05-19 — Opportunities promoted to top-nav tab; fetch retired.
      getAdvisorInsights().then((d) => {
        if (!mounted || !d) return;
        setInsights(d.insights || []);
        setInsightsTotalCount(d.count || 0);
        setInsightsGated(!!d.gated);
      }).catch(() => {});
    };

    loadCore().then(() => loadSecondary());

    return () => { mounted = false; };
  }, [authReady]);

  // Notify parent about loaded data (for Actions panel)
  useEffect(() => {
    if (!dataLoading && positions.length > 0 && onDataReady) {
      onDataReady({
        positions,
        totalValue: metricsData?.total_value || metricsData?.totalValue ||
          positions.reduce((sum: number, p: any) => sum + (p.mkt_value || 0), 0),
        attentionItems: reviewData?.review?.attention_items || [],
        missingSectors: xray?.missing_sectors || [],
      });
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dataLoading, positions, metricsData, reviewData, xray]);

  // Reload performance on window change
  useEffect(() => {
    setPerfLoading(true);
    portfolioPerformance(perfWindow)
      .then((d) => d && setPerfData(d))
      .catch(() => {})
      .finally(() => setPerfLoading(false));
  }, [perfWindow]);


  // Section refs for scroll tracking
  const scrollRef = useRef<HTMLDivElement>(null);
  const sectionRefs = useRef<Record<string, HTMLElement | null>>({});
  const setSectionRef = useCallback((id: string) => (el: HTMLElement | null) => { sectionRefs.current[id] = el; }, []);

  // IntersectionObserver for active section tracking
  useEffect(() => {
    const visibleSections = new Set<string>();
    const sectionOrder = ["snapshot", "performance", "exposure", "risk", "findings"];
    const observer = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        if (entry.isIntersecting) visibleSections.add(entry.target.id);
        else visibleSections.delete(entry.target.id);
      }
      // Pick the first visible section in DOM order
      for (const id of sectionOrder) {
        if (visibleSections.has(id)) { setActiveSection(id as Section); break; }
      }
    }, { root: scrollRef.current, rootMargin: "0px 0px -40% 0px", threshold: 0 });
    Object.values(sectionRefs.current).forEach((el) => el && observer.observe(el));
    return () => observer.disconnect();
  }, [dataLoading]);

  const scrollToSection = (id: Section) => {
    sectionRefs.current[id]?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  // Deep-link: check sessionStorage for cross-screen scroll target.
  useEffect(() => {
    const target = sessionStorage.getItem("analysis_scroll_to");
    if (!target) return;
    if (dataLoading) return;
    sessionStorage.removeItem("analysis_scroll_to");
    // Allow DOM to render the section before scrolling
    setTimeout(() => scrollToSection(target as Section), 400);
  }, [dataLoading]);

  // ── Actions ──────────────────────────────────────────────────────
  const investigate = useCallback(async (question: string) => {
    if (streaming) return;
    clearSuggestions();
    sendMessage(question);
  }, [streaming, clearSuggestions, sendMessage]);


  // ── Derived data ──────────────────────────────────────────────────
  const conc = xray?.concentration || {};
  // Use look-through concentration (ETFs decomposed into underlying stocks)
  const lookThrough = conc.look_through || {};
  const hhi = lookThrough.effective_hhi || conc.hhi || 0;
  const ltTopHoldings = lookThrough.effective_top_holdings || [];
  const hasEtfs = (xray?.sector_look_through?.etfs_decomposed?.length || 0) > 0;
  const maxSingle = ltTopHoldings.length > 0
    ? { symbol: ltTopHoldings[0].symbol, weight: ltTopHoldings[0].weight_pct }
    : (typeof conc.max_single === "object" ? conc.max_single : null);
  const topPct = maxSingle ? (maxSingle.weight > 1 ? maxSingle.weight : maxSingle.weight * 100) : 0;
  const topSym = maxSingle?.symbol || "";
  const hhiBand = concentrationLabel(hhi);
  const missingSectors = xray?.missing_sectors || [];
  const rawSW = xray?.sector_weights || [];
  const totalSW = rawSW.reduce((s: number, sw: any) => s + (sw.weight || 0), 0);
  const swIsFraction = totalSW > 0 && totalSW <= 2.0;
  const sectorWeights = rawSW.map((sw: any) => ({ ...sw, weight: swIsFraction ? sw.weight * 100 : sw.weight }));
  const var95 = risk?.portfolio_var_95 || 0;
  const tilts = factors?.tilts_json || {};
  // Use realized beta from performance as canonical source (consistent everywhere)
  let betaRaw: any = perfData?.metrics?.beta;
  if (!betaRaw) { betaRaw = tilts?.beta; if (betaRaw && typeof betaRaw === "object") betaRaw = betaRaw.portfolio ?? betaRaw.tilt ?? betaRaw.value; }
  if (!betaRaw && risk?.portfolio_beta) betaRaw = risk.portfolio_beta;
  const beta = betaRaw && !isNaN(Number(betaRaw)) ? Number(betaRaw) : null;
  const betaLowButConcentrated = Boolean(beta && beta < 0.9 && (hhiBand.label === "high" || hhiBand.label === "very high" || hhi > 1500));
  const posCount = xray?.concentration?.position_count || positions.length || 0;
  const totalValue = (metricsData?.total_value ?? metricsData?.totalValue ??
    positions.reduce((sum: number, p: any) => sum + (p.mkt_value || 0), 0)) ||
    enrichedHoldings.reduce((sum: number, h: any) => sum + (h.mkt_value || 0), 0);
  // Compute dayChange from enrichedHoldings (same as PortfolioScreen)
  const dayPL = enrichedHoldings.reduce((s: number, h: any) => {
    const price = h.price || h.mkt_price || 0;
    const pct = h.day_change_pct || 0;
    const prevPrice = pct !== 0 ? price / (1 + pct / 100) : price;
    const qty = h.qty || 0;
    return s + (price - prevPrice) * qty;
  }, 0);
  const dayPLPct = totalValue > 0 ? (dayPL / (totalValue - dayPL)) * 100 : 0;
  const totalPnl = enrichedHoldings.reduce((s: number, h: any) => s + (h.unrealized_pnl || 0), 0);
  const totalPnlPct = totalValue > Math.abs(totalPnl) ? (totalPnl / (totalValue - totalPnl)) * 100 : 0;

  // Correlation derived data
  const corrMatrix: Record<string, Record<string, number | null>> = risk?.correlation_matrix || {};
  const corrSymbols = Object.keys(corrMatrix).slice(0, 10); // Cap at 10 for readability
  const maxCorrPair = risk?.max_correlated_pair?.pair;
  const maxCorrPairSet = maxCorrPair ? new Set([`${maxCorrPair[0]}-${maxCorrPair[1]}`, `${maxCorrPair[1]}-${maxCorrPair[0]}`]) : null;

  // Sorted positions for tables.
  // Phase 7.33 — use `avg_cost_adj` when present (backend emits it
  // when a purchase_date was known and splits applied) so sort matches
  // what the user sees in the G/L column.
  const sortedPositions = [...positions].sort((a, b) => {
    const aCost = (a as any).avg_cost_adj ?? a.avg_cost ?? 0;
    const bCost = (b as any).avg_cost_adj ?? b.avg_cost ?? 0;
    const aVal = sortCol === "weight" ? (a.mkt_value || 0) / (totalValue || 1) :
      sortCol === "pnl_pct" ? ((a.mkt_price || 0) - aCost) / (aCost || 1) :
      sortCol === "mkt_value" ? (a.mkt_value || 0) :
      sortCol === "symbol" ? (a.symbol || "").localeCompare(b.symbol || "") : 0;
    const bVal = sortCol === "weight" ? (b.mkt_value || 0) / (totalValue || 1) :
      sortCol === "pnl_pct" ? ((b.mkt_price || 0) - bCost) / (bCost || 1) :
      sortCol === "mkt_value" ? (b.mkt_value || 0) :
      sortCol === "symbol" ? (b.symbol || "").localeCompare(a.symbol || "") : 0;
    if (sortCol === "symbol") return sortDir === "asc" ? (aVal as number) : -(aVal as number);
    return sortDir === "desc" ? (bVal as number) - (aVal as number) : (aVal as number) - (bVal as number);
  });

  const handleSort = (col: string) => {
    if (sortCol === col) setSortDir(sortDir === "asc" ? "desc" : "asc");
    else { setSortCol(col); setSortDir("desc"); }
  };

  // Phase 7.34/Bug 4 — use the shared compact-currency formatter so big
  // portfolios render as "$279.0B" not "$279022.7M". Was a local fmtMoney
  // that maxed out at the millions tier and forgot grouping in the
  // < $1K branch.
  const fmtMoney = (v: number) => fmtCurrencyCompact(v);
  const fmtPct = (v: number) => `${(v * 100).toFixed(1)}%`;
  const fmtPctDelta = (v: number) => { const p = (v * 100).toFixed(2); return v >= 0 ? `+${p}%` : `${p}%`; };

  // Chart house-style — read at render time (not module scope) so the
  // Editorial-Terminal redesign flag + light/dark theme resolve live.
  // Gated on the redesign flag so flag-OFF stays byte-identical to the
  // original literals; flag-ON adopts the theme-aware Editorial-Terminal
  // grid/axis/primary-series/tone tones. (Batch 3b — additive, reversible.)
  const rdOn = isRedesignOn();
  const chAxis = rdOn ? getChartColors().axis : "#888";
  const chAxisStrong = rdOn ? getChartColors().axis : "#ccc";
  const chPrimaryStroke = rdOn ? getSeriesColors().primary : "#1A8FD4";
  const chBenchStroke = rdOn ? getSeriesColors().muted : "#888";
  const chNegStroke = rdOn ? getSeriesColors().negative : "#ef4444";
  const chMutedBar = rdOn ? getSeriesColors().muted : "#6b7280";
  const chZeroRef = rdOn ? getGridColors().referenceLine : "#444";


  // ═══════════════════════════════════════════════════════════════════
  // SECTION RENDERERS (one per section of the scrollable report)
  // ═══════════════════════════════════════════════════════════════════

  // Shared computed data for sections.
  // Phase 7.34/Bug 2 — single source of truth for sector counts. Old
  // logic counted `sector_weights.length` which inflated by 1 because
  // the array contains "Unknown" — so a 7/11 portfolio displayed as
  // 11/11. computeSectorCount uses the same `11 − missing.length`
  // formula PortfolioScreen uses, so the three surfaces (this overview
  // sentence, the donut centroid, the donut tooltip) all agree.
  const sectorAgg = computeSectorCount({ sector_weights: sectorWeights, missing_sectors: missingSectors });
  const sectorCount = sectorAgg.present;
  const totalReturn = perfData?.metrics?.total_return;
  const sharpe = perfData?.metrics?.sharpe_ratio;
  const maxDD = perfData?.metrics?.max_drawdown;
  const attentionItems = reviewData?.review?.attention_items || [];
  const overallStatus = reviewData?.review?.overall_status || "unknown";
  const flaggedHoldings = enrichedHoldings.filter((h: any) => h.forensic_flag);
  const COLORS = ["#1A8FD4", "#22c55e", "#f59e0b", "#ef4444", "#8b5cf6", "#06b6d4", "#ec4899", "#14b8a6", "#f97316", "#6366f1", "#84cc16"];
  const SP500_SECTORS: Record<string, number> = {
    "Technology": 32, "Healthcare": 12, "Financial Services": 13, "Consumer Cyclical": 10,
    "Communication Services": 9, "Industrials": 8, "Consumer Defensive": 6,
    "Energy": 4, "Utilities": 2, "Real Estate": 2, "Basic Materials": 2,
  };

  // Stress chart data — backend returns { scenario, estimated_total_loss_pct (already %), benchmark_impact_pct (already %) }
  const scenarios = stressData?.scenarios || stressData?.results || [];
  const stressChartData = (Array.isArray(scenarios) ? scenarios : Object.entries(stressData?.scenarios || {}).map(([name, data]: [string, any]) => ({
    scenario: name,
    // Backend fields: estimated_total_loss_pct and benchmark_impact_pct are already in % form
    estimated_total_loss_pct: data?.estimated_total_loss_pct ?? null,
    benchmark_impact_pct: data?.benchmark_impact_pct ?? null,
    // Fallback fields from other shapes (already fraction-based, need *100)
    portfolio_impact: data?.portfolio_impact ?? null,
    benchmark_impact: data?.benchmark_impact ?? null,
  }))).map((s: any) => {
    // Determine portfolio loss % — prefer the already-% fields, then multiply fraction fields by 100
    const portPct = s.estimated_total_loss_pct ?? (s.portfolio_impact != null ? s.portfolio_impact * 100 : s.impact != null ? s.impact * 100 : 0);
    const benchPct = s.benchmark_impact_pct ?? (s.benchmark_impact != null ? s.benchmark_impact * 100 : s.sp500_impact != null ? s.sp500_impact * 100 : 15);
    return {
      name: (s.scenario || s.name || "Unknown").replace(/_/g, " ").replace(/\b\w/g, (c: string) => c.toUpperCase()),
      portfolio: -Math.abs(portPct as number),
      benchmark: -Math.abs(benchPct as number),
    };
  }).filter((s: any) => s.portfolio !== 0).slice(0, 4);

  // Performance chart data
  const perfChartData = (perfData?.dates || []).map((d: string, i: number) => ({
    label: fmtDS(d),
    portfolio: ((perfData?.portfolio_return_series?.[i] || 0) * 100),
    spy: ((perfData?.benchmarks?.SPY?.[i] || 0) * 100),
  }));

  // Drawdown data
  const drawdownData: { label: string; portfolio: number; spy: number }[] = [];
  if (perfData?.portfolio_return_series && perfData?.dates) {
    let maxPort = -Infinity, maxSpy = -Infinity;
    for (let i = 0; i < perfData.dates.length; i++) {
      const pNav = 1 + (perfData.portfolio_return_series[i] || 0);
      const sNav = 1 + (perfData.benchmarks?.SPY?.[i] || 0);
      maxPort = Math.max(maxPort, pNav);
      maxSpy = Math.max(maxSpy, sNav);
      drawdownData.push({
        label: fmtDS(perfData.dates[i]),
        portfolio: ((pNav / maxPort - 1) * 100),
        spy: ((sNav / maxSpy - 1) * 100),
      });
    }
  }

  // Monthly returns heatmap data
  const monthlyReturns: Record<string, Record<string, number>> = {};
  if (perfData?.dates && perfData?.portfolio_return_series) {
    for (let i = 0; i < perfData.dates.length; i++) {
      const d = new Date(perfData.dates[i]);
      const year = d.getFullYear().toString();
      const month = d.getMonth();
      if (!monthlyReturns[year]) monthlyReturns[year] = {};
      monthlyReturns[year][month] = perfData.portfolio_return_series[i] || 0;
    }
    const years = Object.keys(monthlyReturns).sort();
    for (const year of years) {
      const months = Object.keys(monthlyReturns[year]).map(Number).sort((a, b) => a - b);
      let prev = 0;
      for (const m of months) {
        const curr = monthlyReturns[year][m];
        monthlyReturns[year][m] = ((1 + curr) / (1 + prev) - 1) * 100;
        prev = curr;
      }
    }
  }
  const heatmapYears = Object.keys(monthlyReturns).sort().slice(-5);
  const monthNames = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  const worstScenario = stressChartData.length > 0 ? stressChartData.reduce((a: any, b: any) => a.portfolio < b.portfolio ? a : b) : null;
  // Overweight positions: use look-through effective holdings (decomposes ETFs into
  // underlying stocks) so diversified ETFs like VOO/SCHD aren't falsely flagged.
  // Falls back to raw position weights if look-through data isn't available.
  const ltTop = xray?.concentration?.look_through?.effective_top_holdings || [];
  const overweight = ltTop.length > 0
    ? ltTop
        .filter((h: any) => (h.weight_pct || 0) > 8)
        .slice(0, 5)
        .map((h: any) => ({ symbol: h.symbol, weight: (h.weight_pct || 0) / 100 }))
    : (totalValue > 0 && sortedPositions.length > 0
        ? sortedPositions.filter((p) => (p.mkt_value || 0) / totalValue > 0.15).map((p) => ({ ...p, weight: (p.mkt_value || 0) / totalValue }))
        : enrichedHoldings.filter((h: any) => (h.current_weight || 0) > 15).map((h: any) => ({ ...h, weight: (h.current_weight || 0) / 100 })));

  // ── Derived: S&P 500 last return for narrative ──
  const spReturn = perfData?.benchmarks?.SPY ? perfData.benchmarks.SPY[perfData.benchmarks.SPY.length - 1] || 0 : null;

  // ── Section: Insights ──────────────────────────────────────────
  const insightIcon = (type: string) => {
    switch (type) {
      case "portfolio_pulse": case "portfolio_all_clear":
        return <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M22 12h-4l-3 9L9 3l-3 9H2"/></svg>;
      case "goal_behind": case "goal_on_track":
        return <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>;
      case "earnings_upcoming":
        return <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><rect x="3" y="4" width="18" height="18" rx="2" ry="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>;
      case "thesis_updated":
        return <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>;
      case "forensic_flag":
        return <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>;
      case "conviction_change":
        return <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><polyline points="23 6 13.5 15.5 8.5 10.5 1 18"/><polyline points="17 6 23 6 23 12"/></svg>;
      case "action_reminder":
        return <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg>;
      case "news_sentiment":
        return <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M4 22h16a2 2 0 0 0 2-2V4a2 2 0 0 0-2-2H8a2 2 0 0 0-2 2v16a2 2 0 0 1-2 2Zm0 0a2 2 0 0 1-2-2v-9c0-1.1.9-2 2-2h2"/><path d="M18 14h-8"/><path d="M15 18h-5"/><path d="M10 6h8v4h-8V6Z"/></svg>;
      default:
        return <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>;
    }
  };

  const urgencyColor = (urgency: string) => {
    if (urgency === "act_now") return "var(--tone-bad)";
    if (urgency === "high") return "var(--tone-warn)";
    return "var(--accent)";
  };

  // 2026-05-18 — renderInsights() retired here; the feed is now its own
  // top-nav screen at #updates (see UpdatesScreen). Analysis stays focused
  // on portfolio diagnostics. The `insights` state + fetch are left in
  // place (harmless and other side-effects still consume them via
  // handleAnalysisDataReady) but no rendering happens on this screen.
  // handleDismissInsight retained in case future code paths need it but
  // is no longer wired to any UI here.

  // ── Section: Snapshot ──────────────────────────────────────────
  const renderSnapshot = () => {
    const handleDonutHover = (e: React.MouseEvent<SVGPathElement>, sector: string, weight: number) => {
      if (!donutRef.current) return;
      const rect = donutRef.current.getBoundingClientRect();
      setHoveredSector({ name: sector, weight, x: e.clientX - rect.left, y: e.clientY - rect.top });
    };

    return (
    <section className="rptSection">
      <h2 className="rptSectionTitle rd-display">Portfolio at a glance</h2>
      <p className="rptNarrative">
        {totalValue > 0 ? <>Your <strong>{fmtMoney(totalValue)}</strong> portfolio holds</> : "Your portfolio holds"} {posCount} positions across {sectorCount} of 11 sectors.
        {totalReturn != null && totalReturn < -0.02 && spReturn != null
          ? ` It's been a challenging period — you're down ${Math.abs(totalReturn * 100).toFixed(1)}%${spReturn >= 0 ? `, while the S&P 500 is up ${(spReturn * 100).toFixed(1)}%` : `, compared to the S&P 500's ${(spReturn * 100).toFixed(1)}%`}.`
          : totalReturn != null && totalReturn >= 0.02
          ? ` Your portfolio is up ${(totalReturn * 100).toFixed(1)}%${spReturn != null ? ` ${totalReturn > spReturn ? "ahead of" : "trailing"} the S&P 500's ${(spReturn * 100).toFixed(1)}%` : ""}.`
          : totalReturn != null ? ` Returns are roughly flat at ${fmtPctDelta(totalReturn)}.` : ""}
        {beta != null && beta > 1.2 ? ` Your portfolio moves ${((beta - 1) * 100).toFixed(0)}% more than the market on average, which amplifies both gains and losses.` : ""}
        {/* Phase 7.34/Bug 1 — single source of truth for HHI bands */}
        {(() => {
          const band = hhiBand;
          if (band.label === "—") return "";
          if (band.label === "very high") {
            return ` Concentration is very high — your top effective holding (${topSym}) accounts for ${topPct.toFixed(1)}% of your portfolio${hasEtfs ? " (including through ETFs)" : ""}.`;
          }
          if (band.label === "high") {
            return ` Concentration is high — your top effective holding (${topSym}) accounts for ${topPct.toFixed(1)}% of your portfolio${hasEtfs ? " (including through ETFs)" : ""}.`;
          }
          if (band.label === "moderate") {
            return ` Concentration is moderate — your top effective holding (${topSym}) accounts for ${topPct.toFixed(1)}% of your portfolio${hasEtfs ? " (including through ETFs)" : ""}.`;
          }
          return ` Concentration is low — your portfolio is well-diversified across underlying holdings.`;
        })()}
      </p>

      {/* Donut + Benchmark side-by-side */}
      <div className="rptSnapshotGrid">
        <div>
          <div className="rptChartLabel rd-sechead">Sector Allocation</div>
          <div ref={donutRef} style={{ position: "relative" }}>
            <svg viewBox="0 0 200 200" className="rptDonut">
              {(() => {
                let cumAngle = 0;
                return sectorWeights.map((s: any, i: number) => {
                  const pct = s.weight / 100;
                  const startAngle = cumAngle; cumAngle += pct * 360;
                  const r = 80, cx = 100, cy = 100;
                  const startRad = (startAngle - 90) * Math.PI / 180;
                  const endRad = (cumAngle - 90) * Math.PI / 180;
                  const largeArc = pct > 0.5 ? 1 : 0;
                  const x1 = cx + r * Math.cos(startRad), y1 = cy + r * Math.sin(startRad);
                  const x2 = cx + r * Math.cos(endRad), y2 = cy + r * Math.sin(endRad);
                  return (
                    <path key={i} d={`M ${cx} ${cy} L ${x1} ${y1} A ${r} ${r} 0 ${largeArc} 1 ${x2} ${y2} Z`}
                      fill={COLORS[i % COLORS.length]} opacity={hoveredSector?.name === s.sector ? 1 : 0.85}
                      style={{ cursor: "pointer", transition: "opacity 0.15s" }}
                      onMouseEnter={(e) => handleDonutHover(e, s.sector, s.weight)}
                      onMouseMove={(e) => handleDonutHover(e, s.sector, s.weight)}
                      onMouseLeave={() => setHoveredSector(null)}
                    />
                  );
                });
              })()}
              <circle cx="100" cy="100" r="45" fill="var(--bg)" />
              <text x="100" y="96" textAnchor="middle" fill="var(--fg)" fontSize="16" fontWeight="700">{sectorCount}</text>
              <text x="100" y="112" textAnchor="middle" fill="var(--muted)" fontSize="11">sectors</text>
            </svg>
            {hoveredSector && (
              <div className="rptDonutTooltip" style={{ left: hoveredSector.x, top: hoveredSector.y - 10 }}>
                {hoveredSector.name}: {hoveredSector.weight.toFixed(1)}%
              </div>
            )}
          </div>
          {/* Legend removed — hover tooltip + VS S&P 500 table provide sector info */}
        </div>
        {/* Compact benchmark comparison */}
        {sectorWeights.length > 0 && (
          <div>
            <div className="rptChartLabel rd-sechead">vs S&P 500</div>
            {/* Mobile review (C3): the 4-col table (381px) clipped its Delta
                column inside the 343px snapshot grid. Scroll instead of clip. */}
            <div style={{ overflowX: "auto" }}>
            <table className="anTable anTableCompact">
              <thead><tr><th className="anTh">Sector</th><th className="anTh anThRight">You</th><th className="anTh anThRight">S&P</th><th className="anTh" style={{ width: 100 }}>Delta</th></tr></thead>
              <tbody>
                {sectorWeights.map((s: any, i: number) => {
                  const spWeight = SP500_SECTORS[s.sector] || 0;
                  const diff = s.weight - spWeight;
                  return (
                    <tr key={s.sector} className="anTr">
                      <td className="anTd"><span style={{ color: COLORS[i % COLORS.length], marginRight: 6 }}>●</span>{s.sector}</td>
                      <td className="anTd anTdRight">{s.weight.toFixed(0)}%</td>
                      <td className="anTd anTdRight" style={{ color: "var(--muted)" }}>{spWeight}%</td>
                      <td className="anTd"><div style={{ display: "flex", alignItems: "center", gap: 4 }}><div style={{ width: Math.min(Math.abs(diff) * 2, 50), height: 7, borderRadius: 3, background: diff > 0 ? "var(--accent-text)" : "var(--tone-bad)", opacity: 0.7 }} /><span style={{ fontSize: "0.68rem", color: diff > 0 ? "var(--accent-text)" : "var(--tone-bad)" }}>{diff > 0 ? "+" : ""}{diff.toFixed(0)}%</span></div></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            </div>
            {missingSectors.length > 0 && (
              <div style={{ marginTop: 8, fontSize: "0.75rem", color: "var(--muted)" }}>No exposure: {missingSectors.join(", ")}</div>
            )}
          </div>
        )}
      </div>

      {/* Key metrics with interpretation */}
      <p className="rptNarrative rptMuted" style={{ marginTop: 20, marginBottom: 4 }}>
        Key portfolio characteristics at a glance:
      </p>
      <div className="rptMetricsRow">
        <div className="rptMetric">
          <span className="rptMetricLabel">YTD Return <Jargon term="ytd_return" iconOnly /></span>
          <span className={`rptMetricValue rd-num ${totalReturn != null && totalReturn >= 0 ? "anGreen" : "anRed"}`}>{totalReturn != null ? fmtPctDelta(totalReturn) : "—"}</span>
          <span className="rptMetricInterp">{totalReturn != null && spReturn != null
            ? `${Math.abs((totalReturn - spReturn) * 100).toFixed(1)}pp ${totalReturn > spReturn ? "ahead of" : "behind"} the S&P 500 (${(spReturn * 100).toFixed(1)}%)`
            : totalReturn != null ? (totalReturn >= 0 ? "Positive year-to-date" : "Negative year-to-date") : ""}</span>
        </div>
        <div className="rptMetric">
          <span className="rptMetricLabel">Beta <Jargon term="beta" iconOnly /></span>
          <span className={`rptMetricValue rd-num ${beta && beta > 1.3 ? "anRed" : ""}`}>{beta?.toFixed(2) || "—"}</span>
          <span className="rptMetricInterp">{beta
            ? (beta > 1.2 ? `${((beta - 1) * 100).toFixed(0)}% more volatile — amplifies market swings`
              : beta < 0.8 ? (betaLowButConcentrated ? `Low measured beta; concentration can dominate in stress` : `Defensive — cushions ${((1 - beta) * 100).toFixed(0)}% of market drops`)
              : "Near market volatility (1.0 = tracks market)")
            : "Measures portfolio volatility vs S&P 500"}</span>
        </div>
        <div className="rptMetric">
          <span className="rptMetricLabel">Effective Concentration <Jargon term="effective_concentration" iconOnly /></span>
          {(() => {
            // Phase 7.35 — was the user-visible bug: this orphaned block
            // (above the Risk card that Phase 7.34 already fixed) used
            // its own hardcoded 1000/1500/2500 ladder + "moderately
            // concentrated" wording. Now uses the canonical helper so
            // the same HHI value reads identically here, in the Risk
            // card below, in the Health card, and in the overview prose.
            const band = concentrationLabel(hhi);
            const cls = band.tone === "red" ? "anRed" : band.tone === "amber" ? "rptAmber" : "anGreen";
            const headline = band.label === "very high" ? "Very concentrated"
              : band.label === "high" ? "Concentrated"
              : band.label === "moderate" ? "Moderate"
              : band.label === "low" ? "Well diversified"
              : "—";
            const tail = band.label === "very high" ? "top-heavy, consider diversifying"
              : band.label === "high" ? "concentrated, consider diversifying"
              : band.label === "moderate" ? "moderately concentrated"
              : band.label === "low" ? "well-diversified across underlying holdings"
              : "no concentration data";
            const hhiTxt = hhi > 0 ? `HHI ${hhi.toLocaleString()} (look-through) — ${tail}` : tail;
            return (
              <>
                <span className={`rptMetricValue rd-num ${cls}`}>{headline}</span>
                <span className="rptMetricInterp">{hhiTxt}</span>
              </>
            );
          })()}
        </div>
        <div className="rptMetric">
          <span className="rptMetricLabel">Sharpe <Jargon term="sharpe" iconOnly /></span>
          <span className={`rptMetricValue rd-num ${sharpe != null && sharpe > 1 ? "anGreen" : sharpe != null && sharpe < 0 ? "anRed" : ""}`}>{sharpe != null ? sharpe.toFixed(2) : "—"}</span>
          <span className="rptMetricInterp">{sharpe != null ? (sharpe > 1 ? "Good risk-adjusted returns" : sharpe > 0 ? "Risk outweighs reward" : "Losing money on risk") : "Measures return per unit of risk"}</span>
        </div>
        <div className="rptMetric">
          <span className="rptMetricLabel">Max Drawdown <Jargon term="max_drawdown_perf" iconOnly /></span>
          <span className={`rptMetricValue rd-num ${maxDD != null && maxDD < -0.15 ? "anRed" : maxDD != null && maxDD < -0.08 ? "rptAmber" : ""}`}>{maxDD != null ? `${(maxDD * 100).toFixed(1)}%` : "—"}</span>
          <span className="rptMetricInterp">{maxDD != null ? (maxDD < -0.2 ? "Severe — significant peak-to-trough loss" : maxDD < -0.1 ? "Notable drawdown from peak" : "Mild — contained losses") : "Worst peak-to-trough decline"}</span>
        </div>
        <div className="rptMetric">
          <span className="rptMetricLabel">Div Yield <Jargon term="div_yield" iconOnly /></span>
          <span className="rptMetricValue rd-num">{xray?.income?.div_yield != null ? `${xray.income.div_yield.toFixed(1)}%` : "—"}</span>
          <span className="rptMetricInterp">{xray?.income?.div_yield != null ? (xray.income.div_yield > 3 ? "High income generation" : xray.income.div_yield > 1.5 ? "Moderate income" : "Low — growth-focused") : "Dividend income from holdings"}</span>
        </div>
      </div>
    </section>
  );
  };

  // ── Section: Exposure (Geography, ETF Strategy, Rebalancing) ──
  const geoWeights: { country: string; weight: number }[] = (() => {
    const raw = xray?.geography_weights;
    if (!raw) return [];
    if (Array.isArray(raw)) return raw.map((g: any) => ({ country: g.country || g.geography || "Unknown", weight: g.weight_pct || g.weight || 0 })).filter((g: any) => g.weight > 0).sort((a: any, b: any) => b.weight - a.weight);
    return Object.entries(raw).filter(([, v]) => (v as number) > 0).map(([k, v]) => ({ country: k, weight: v as number })).sort((a, b) => b.weight - a.weight);
  })();
  const assetClassWeights: { asset_class: string; weight: number }[] = (() => {
    const raw = xray?.asset_class_weights;
    if (!raw) return [];
    if (Array.isArray(raw)) return raw.map((a: any) => ({ asset_class: a.asset_class || a.type || "Unknown", weight: a.weight_pct || a.weight || 0 })).filter((a: any) => a.weight > 0).sort((a: any, b: any) => b.weight - a.weight);
    return Object.entries(raw).filter(([, v]) => (v as number) > 0).map(([k, v]) => ({ asset_class: k, weight: v as number })).sort((a, b) => b.weight - a.weight);
  })();
  const marketCapDist: { cap: string; weight: number }[] = (() => {
    const raw = xray?.market_cap_distribution;
    if (!raw) return [];
    // Backend returns either a dict {mega: 30, large: 40} or array [{cap, weight}]
    if (Array.isArray(raw)) {
      return raw.map((m: any) => ({ cap: m.cap || m.category || "Unknown", weight: m.weight_pct || m.weight || 0 })).filter((m: any) => m.weight > 0);
    }
    const capLabels: Record<string, string> = { mega: "Mega Cap", large: "Large Cap", mid: "Mid Cap", small: "Small Cap", micro: "Micro Cap" };
    return Object.entries(raw).filter(([, v]) => (v as number) > 0).map(([k, v]) => ({ cap: capLabels[k] || k, weight: v as number }));
  })();
  const themeWeights: { theme: string; weight: number }[] = (() => {
    const raw = xray?.theme_weights;
    if (!raw) return [];
    const displayTheme = (value: unknown) => {
      const label = String(value || "Unknown");
      return label.toLowerCase() === "high growth" ? "Growth style" : label;
    };
    if (Array.isArray(raw)) return raw.map((t: any) => ({ theme: displayTheme(t.theme || t.name), weight: t.weight_pct || t.weight || 0 })).filter((t: any) => t.weight > 0).sort((a: any, b: any) => b.weight - a.weight);
    return Object.entries(raw).filter(([, v]) => (v as number) > 0).map(([k, v]) => ({ theme: displayTheme(k), weight: v as number })).sort((a, b) => b.weight - a.weight);
  })();
  const etfWarnings = etfStrategy.filter((e: any) => e.strategy_warning);
  const rebalSuggestions = rebalancing?.suggestions || [];
  const qualityROE = xray?.quality?.roe;
  const benchmarkROE = xray?.benchmarks?.sp500?.roe;

  const GEO_COLORS = ["#1A8FD4", "#22c55e", "#f59e0b", "#8b5cf6", "#ef4444", "#f97316", "#ec4899", "#14b8a6"];
  const CAP_COLORS: Record<string, string> = { "Mega Cap": "#1A8FD4", "Large Cap": "#22c55e", "Mid Cap": "#f59e0b", "Small Cap": "#ef4444", "Micro Cap": "#8b5cf6" };

  const renderExposure = () => {
    const handleGeoHover = (e: React.MouseEvent<SVGPathElement>, country: string, weight: number) => {
      if (!geoDonutRef.current) return;
      const rect = geoDonutRef.current.getBoundingClientRect();
      setHoveredGeo({ name: country, weight, x: e.clientX - rect.left, y: e.clientY - rect.top });
    };

    const hasGeo = geoWeights.length > 0;
    const hasAssetClass = assetClassWeights.length > 0;
    const hasMarketCap = marketCapDist.length > 0;
    const hasThemes = themeWeights.length > 0;
    const hasEtfWarnings = etfWarnings.length > 0;
    const hasRebalancing = rebalSuggestions.length > 0;
    const hasQuality = qualityROE != null;

    // Compute international allocation percentage
    const intlPct = geoWeights
      .filter((g) => g.country.toLowerCase() !== "united states" && g.country.toLowerCase() !== "us")
      .reduce((s, g) => s + g.weight, 0);
    const usPct = 100 - intlPct;

    // Nothing to render yet
    if (!hasGeo && !hasAssetClass && !hasMarketCap && !hasThemes && !hasQuality) {
      return (
        <section className="rptSection">
          <h2 className="rptSectionTitle rd-display">{embedded ? "Exposure map" : "Exposure"}</h2>
          <p className="rptNarrative rptMuted">Exposure analysis loading...</p>
        </section>
      );
    }

    return (
      <section className="rptSection">
        <h2 className="rptSectionTitle rd-display">{embedded ? "Exposure map" : "Exposure"}</h2>
        <p className="rptNarrative">
          {hasGeo && intlPct < 5 && `Your portfolio is almost entirely US-exposed (${usPct.toFixed(0)}% domestic). A common diversification reference range is 15-20% international exposure; the right level depends on your circumstances. `}
          {hasGeo && intlPct >= 5 && intlPct < 15 && `International exposure is ${intlPct.toFixed(1)}% - below a common 15-20% diversification reference range. `}
          {hasGeo && intlPct >= 15 && `International exposure is ${intlPct.toFixed(1)}% by company domicile. Actual revenue exposure may be higher for US multinationals. `}
          {hasAssetClass && assetClassWeights.length > 1 && `${assetClassWeights[0].asset_class} dominant at ${assetClassWeights[0].weight.toFixed(0)}%. `}
          {hasMarketCap && `Market cap spread across ${marketCapDist.length} tiers.`}
        </p>

        {/* 2026-05-19 — Sector Allocation (inline donut + vs S&P 500 table,
            lifted from renderSnapshot for visual consistency with the
            other Exposure donuts) + Factor Tilt. Both originally lived
            only inside renderSnapshot, which the embedded Portfolio
            mount skips. */}
        {sectorWeights.length > 0 && (
          <div className="rptSnapshotGrid">
            <div>
              <div className="rptChartLabel rptChartLabel--title">Sector allocation</div>
              <div
                ref={donutRef}
                style={{ position: "relative" }}
                onMouseLeave={() => setHoveredSector(null)}
              >
                <svg viewBox="0 0 200 200" className="rptDonut">
                  {(() => {
                    let cumAngle = 0;
                    return sectorWeights.map((s: any, i: number) => {
                      const pct = s.weight / 100;
                      const startAngle = cumAngle; cumAngle += pct * 360;
                      const r = 80, cx = 100, cy = 100;
                      const startRad = (startAngle - 90) * Math.PI / 180;
                      const endRad = (cumAngle - 90) * Math.PI / 180;
                      const largeArc = pct > 0.5 ? 1 : 0;
                      const x1 = cx + r * Math.cos(startRad), y1 = cy + r * Math.sin(startRad);
                      const x2 = cx + r * Math.cos(endRad), y2 = cy + r * Math.sin(endRad);
                      const handleHover = (e: React.MouseEvent<SVGPathElement>) => {
                        if (!donutRef.current) return;
                        const rect = donutRef.current.getBoundingClientRect();
                        setHoveredSector({ name: s.sector, weight: s.weight, x: e.clientX - rect.left, y: e.clientY - rect.top });
                      };
                      return (
                        <path key={i} d={`M ${cx} ${cy} L ${x1} ${y1} A ${r} ${r} 0 ${largeArc} 1 ${x2} ${y2} Z`}
                          fill={COLORS[i % COLORS.length]} opacity={hoveredSector?.name === s.sector ? 1 : 0.85}
                          style={{ cursor: "pointer", transition: "opacity 0.15s" }}
                          onMouseEnter={handleHover}
                          onMouseMove={handleHover}
                        />
                      );
                    });
                  })()}
                  <circle cx="100" cy="100" r="45" fill="var(--bg)" />
                  <text x="100" y="96" textAnchor="middle" fill="var(--fg)" fontSize="16" fontWeight="700">{sectorWeights.length}</text>
                  <text x="100" y="112" textAnchor="middle" fill="var(--muted)" fontSize="11">sectors</text>
                </svg>
                {hoveredSector && (
                  <div className="rptDonutTooltip" style={{ left: hoveredSector.x, top: hoveredSector.y - 10 }}>
                    {hoveredSector.name}: {hoveredSector.weight.toFixed(1)}%
                  </div>
                )}
              </div>
            </div>
            <div>
              <div className="rptChartLabel rptChartLabel--title">vs S&amp;P 500</div>
              {/* Mobile review (C3): the 4-col table (381px) clipped its Delta
                  column inside the 343px snapshot grid. Scroll instead of clip. */}
              <div style={{ overflowX: "auto" }}>
              <table className="anTable anTableCompact">
                <thead><tr><th className="anTh">Sector</th><th className="anTh anThRight">You</th><th className="anTh anThRight">S&amp;P</th><th className="anTh" style={{ width: 100 }}>Delta</th></tr></thead>
                <tbody>
                  {sectorWeights.map((s: any, i: number) => {
                    const spWeight = SP500_SECTORS[s.sector] || 0;
                    const diff = s.weight - spWeight;
                    return (
                      <tr key={s.sector} className="anTr">
                        <td className="anTd"><span style={{ color: COLORS[i % COLORS.length], marginRight: 6 }}>●</span>{s.sector}</td>
                        <td className="anTd anTdRight">{s.weight.toFixed(0)}%</td>
                        <td className="anTd anTdRight" style={{ color: "var(--muted)" }}>{spWeight}%</td>
                        <td className="anTd"><div style={{ display: "flex", alignItems: "center", gap: 4 }}><div style={{ width: Math.min(Math.abs(diff) * 2, 50), height: 7, borderRadius: 3, background: diff > 0 ? "var(--accent-text)" : "var(--tone-bad)", opacity: 0.7 }} /><span style={{ fontSize: "0.68rem", color: diff > 0 ? "var(--accent-text)" : "var(--tone-bad)" }}>{diff > 0 ? "+" : ""}{diff.toFixed(0)}%</span></div></td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              </div>
              {missingSectors.length > 0 && (
                <div style={{ marginTop: 8, fontSize: "0.75rem", color: "var(--muted)" }}>No exposure: {missingSectors.join(", ")}</div>
              )}
            </div>
          </div>
        )}

        {/* 2026-05-19 — Factor tilt moved AFTER Geography / Asset class /
            Market cap / Themes. Its horizontal layout (radar left,
            legend right) is wider than the donut grid above, so
            putting it last avoids breaking the donut alignment. */}

        <div className="rptSnapshotGrid">
          {/* Geography donut */}
          {hasGeo && (
            <div>
              <div className="rptChartLabel rptChartLabel--title">Geography</div>
              <div ref={geoDonutRef} style={{ position: "relative" }}>
                <svg viewBox="0 0 200 200" className="rptDonut">
                  {(() => {
                    let cumAngle = 0;
                    return geoWeights.map((g, i) => {
                      const pct = g.weight / 100;
                      const startAngle = cumAngle; cumAngle += pct * 360;
                      const r = 80, cx = 100, cy = 100;
                      // Full circle (100%) can't be drawn as a single arc — use circle instead
                      if (pct >= 0.999) {
                        return (
                          <circle key={i} cx={cx} cy={cy} r={r}
                            fill={GEO_COLORS[i % GEO_COLORS.length]}
                            opacity={hoveredGeo?.name === g.country ? 1 : 0.85}
                            style={{ cursor: "pointer", transition: "opacity 0.15s" }}
                            onMouseEnter={(e) => handleGeoHover(e, g.country, g.weight)}
                            onMouseMove={(e) => handleGeoHover(e, g.country, g.weight)}
                            onMouseLeave={() => setHoveredGeo(null)}
                          />
                        );
                      }
                      const startRad = (startAngle - 90) * Math.PI / 180;
                      const endRad = (cumAngle - 90) * Math.PI / 180;
                      const largeArc = pct > 0.5 ? 1 : 0;
                      const x1 = cx + r * Math.cos(startRad), y1 = cy + r * Math.sin(startRad);
                      const x2 = cx + r * Math.cos(endRad), y2 = cy + r * Math.sin(endRad);
                      return (
                        <path key={i} d={`M ${cx} ${cy} L ${x1} ${y1} A ${r} ${r} 0 ${largeArc} 1 ${x2} ${y2} Z`}
                          fill={GEO_COLORS[i % GEO_COLORS.length]}
                          opacity={hoveredGeo?.name === g.country ? 1 : 0.85}
                          style={{ cursor: "pointer", transition: "opacity 0.15s" }}
                          onMouseEnter={(e) => handleGeoHover(e, g.country, g.weight)}
                          onMouseMove={(e) => handleGeoHover(e, g.country, g.weight)}
                          onMouseLeave={() => setHoveredGeo(null)}
                        />
                      );
                    });
                  })()}
                  <circle cx="100" cy="100" r="45" fill="var(--bg)" />
                  <text x="100" y="96" textAnchor="middle" fill="var(--fg)" fontSize="16" fontWeight="700">{intlPct.toFixed(0)}%</text>
                  <text x="100" y="113" textAnchor="middle" fill="var(--muted)" fontSize="11">int&apos;l</text>
                </svg>
                {hoveredGeo && (
                  <div className="rptDonutTooltip" style={{ left: hoveredGeo.x, top: hoveredGeo.y - 10 }}>
                    {hoveredGeo.name}: {hoveredGeo.weight.toFixed(1)}%
                  </div>
                )}
              </div>
              {/* Geography legend */}
              <div style={{ display: "flex", flexWrap: "wrap", gap: "5px 14px", marginTop: 8, fontSize: "0.8rem" }}>
                {geoWeights.slice(0, 10).map((g, i) => (
                  <span key={g.country} style={{ color: "var(--text)", opacity: 0.85 }}>
                    <span style={{ color: GEO_COLORS[i % GEO_COLORS.length] }}>●</span> {g.country} {g.weight.toFixed(1)}%
                  </span>
                ))}
                {geoWeights.length > 10 && (
                  <span style={{ color: "var(--muted)", fontStyle: "italic" }}>& {geoWeights.length - 10} more</span>
                )}
              </div>
            </div>
          )}

          {/* Right column: asset class + market cap + themes */}
          <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
            {/* Asset class breakdown */}
            {hasAssetClass && (
              <div>
                <div className="rptChartLabel rptChartLabel--title">Asset class</div>
                <div style={{ display: "flex", gap: 2, height: 24, borderRadius: 4, overflow: "hidden" }}>
                  {assetClassWeights.map((a, i) => (
                    <div key={a.asset_class} title={`${a.asset_class}: ${a.weight.toFixed(1)}%`}
                      style={{ width: `${a.weight}%`, background: COLORS[i % COLORS.length], minWidth: a.weight > 2 ? 20 : 2 }} />
                  ))}
                </div>
                <div style={{ display: "flex", flexWrap: "wrap", gap: "2px 12px", marginTop: 4, fontSize: "0.7rem" }}>
                  {assetClassWeights.map((a, i) => (
                    <span key={a.asset_class} style={{ color: "var(--muted)" }}>
                      <span style={{ color: COLORS[i % COLORS.length] }}>●</span> {a.asset_class} {a.weight.toFixed(0)}%
                    </span>
                  ))}
                </div>
              </div>
            )}

            {/* Market cap distribution */}
            {hasMarketCap && (
              <div>
                <div className="rptChartLabel rptChartLabel--title">Market cap</div>
                <div style={{ display: "flex", gap: 2, height: 24, borderRadius: 4, overflow: "hidden" }}>
                  {marketCapDist.map((m) => (
                    <div key={m.cap} title={`${m.cap}: ${m.weight.toFixed(1)}%`}
                      style={{ width: `${m.weight}%`, background: CAP_COLORS[m.cap] || "#64748b", minWidth: m.weight > 2 ? 20 : 2 }} />
                  ))}
                </div>
                <div style={{ display: "flex", flexWrap: "wrap", gap: "2px 12px", marginTop: 4, fontSize: "0.7rem" }}>
                  {marketCapDist.map((m) => (
                    <span key={m.cap} style={{ color: "var(--muted)" }}>
                      <span style={{ color: CAP_COLORS[m.cap] || "#64748b" }}>●</span> {m.cap} {m.weight.toFixed(0)}%
                    </span>
                  ))}
                </div>
              </div>
            )}

            {/* Theme tags */}
            {hasThemes && (
              <div>
                <div className="rptChartLabel rptChartLabel--title">Themes</div>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                  {themeWeights.slice(0, 8).map((t) => (
                    <span key={t.theme} style={{
                      padding: "3px 10px", borderRadius: 12, fontSize: "0.72rem", fontWeight: 500,
                      background: "var(--surface)", border: "1px solid var(--border)", color: "var(--fg)",
                    }}>
                      {t.theme} <span style={{ color: "var(--muted)" }}>{t.weight.toFixed(0)}%</span>
                    </span>
                  ))}
                </div>
              </div>
            )}

            {/* 2026-05-19 — Quality ROE/D/E block dropped from Exposure.
                Health section already surfaces Quality via its own
                MetricTile, and this stranded two-row strip didn't
                match the donut/radar visual language around it. */}
          </div>
        </div>

        {/* Factor tilt — placed last in Exposure (after the donut grid)
            because its horizontal radar+legend block is wider than
            the surrounding 2-column donuts. */}
        {Object.keys(tilts).length > 0 && (
          <div style={{ marginTop: 20 }}>
            <div className="rptChartLabel rptChartLabel--title">Factor tilt</div>
            <FactorRadar tilts={tilts as any} loading={false} bare />
          </div>
        )}

        <PortfolioSectionAsk
          ask="Explain my portfolio's exposure — sector tilts, geography, and factor tilt. Where am I more concentrated than I think?"
          challenge="Challenge my portfolio's exposure — make the case that my biggest tilt is a vulnerability, not an edge, and what would confirm it."
          onAsk={investigate}
          disabled={streaming}
        />

      </section>
    );
  };

  // ── Section: Findings (replaces Attention + Next Steps, 2026-05-18) ───
  // Single unified register. One concern → one finding. High-severity
  // items render as rich icon+paragraph cards via FindingCard; medium/info
  // items render as compact rows in the same grid. The Findings section
  // consumes the same data sources the two old functions used (look-through
  // overweight, HHI, forensic flags, ETF strategy, rebalancing, correlation,
  // upcoming earnings, factor tilt, missing sectors) — no backend change.

  // Style-bias detection (was inline in renderNextSteps).
  const factorTiltSummary = (() => {
    const keys = ["momentum", "value", "quality", "growth", "risk"] as const;
    const entries = keys.map((k) => {
      const raw = tilts[k];
      const tilt = typeof raw === "object" ? (raw?.tilt || raw?.portfolio || 0) : (raw || 0);
      return { factor: k, tilt: Number(tilt) };
    }).filter((e) => Math.abs(e.tilt) > 0.15);
    if (entries.length === 0) return null;
    return entries.reduce((a, b) => Math.abs(a.tilt) > Math.abs(b.tilt) ? a : b);
  })();

  // Upcoming earnings within 14 days (only for held symbols).
  const holdingSymbols = new Set(positions.map((p: any) => p.symbol));
  const upcomingEarnings = earningsItems.filter((e: any) => {
    if (!e.symbol || !e.report_date || !holdingSymbols.has(e.symbol)) return false;
    const days = Math.ceil((new Date(e.report_date).getTime() - Date.now()) / 86400000);
    return days >= 0 && days <= 14;
  });

  const maxCorr = risk?.max_correlation_pair;
  const maxCorrVal = risk?.max_correlation;

  // One sector_gap finding per missing sector — per-sector card with
  // Top-Rated chips collapses the previous aggregate "Missing N sectors"
  // row into the same render path.
  const sectorSuggestions = missingSectors.map((sector: string) => {
    const matches = screenerStocks
      .filter((s: any) => s.sector === sector)
      .sort((a: any, b: any) => (b.score_total || 0) - (a.score_total || 0))
      .slice(0, 2);
    return { sector, spWeight: SP500_SECTORS[sector] || 3, stocks: matches };
  });

  // Severity sort key for the unified findings list.
  const SEVERITY_RANK: Record<string, number> = { high: 0, medium: 1, info: 2 };
  const findingKey = (f: Finding) => `${f.type}-${f.symbol ?? f.title ?? ""}`;

  const findings: Finding[] = (() => {
    if (dataLoading) return [];
    const list: Finding[] = [];

    // Concentration — prefer look-through (decomposes ETFs), bucket by
    // 20%/15%/8% thresholds. One row per overweight symbol.
    const ltTop = xray?.concentration?.look_through?.effective_top_holdings || [];
    const concSource: { symbol: string; weight: number }[] = ltTop.length > 0
      ? ltTop
          .filter((h: any) => (h.weight_pct || 0) > 8)
          .slice(0, 8)
          .map((h: any) => ({ symbol: h.symbol, weight: (h.weight_pct || 0) / 100 }))
      : (totalValue > 0 && sortedPositions.length > 0
          ? sortedPositions
              .filter((p) => (p.mkt_value || 0) / totalValue > 0.08)
              .map((p) => ({ symbol: p.symbol, weight: (p.mkt_value || 0) / totalValue }))
          : enrichedHoldings
              .filter((h: any) => (h.current_weight || 0) > 8)
              .map((h: any) => ({ symbol: h.symbol, weight: (h.current_weight || 0) / 100 })));

    for (const p of concSource) {
      const wpct = p.weight * 100;
      const severity: "high" | "medium" | "info" =
        wpct >= 20 ? "high" : wpct >= 15 ? "medium" : "info";
      const dollarLoss = totalValue * p.weight * 0.30;
      const portfolioLoss = wpct * 0.30;
      list.push({
        severity,
        type: "concentration",
        symbol: p.symbol,
        title: `Concentration: ${p.symbol}`,
        description:
          `${wpct.toFixed(1)}% effective exposure${hasEtfs ? " (including through ETFs)" : ""}. ` +
          `A 30% drawdown in ${p.symbol} would translate to roughly ${fmtMoney(dollarLoss)} ` +
          `(${portfolioLoss.toFixed(1)}% of portfolio). Diagnostic — concentration level is a ` +
          `portfolio characteristic.`,
        cta: {
          label: "Analyze concentration →",
          prompt: `Analyze the concentration risk from my ${p.symbol} position. It's ${wpct.toFixed(0)}% of my portfolio across direct and ETF holdings. Quantify the drawdown sensitivity and explain how concentration interacts with my other holdings.`,
        },
      });
    }

    // HHI (look-through concentration index).
    if (hhi > 2000) {
      const severity: "high" | "medium" = hhi > 2500 ? "high" : "medium";
      list.push({
        severity,
        type: "hhi",
        title: `Effective HHI: ${hhi.toLocaleString("en-US")} (Concentrated)`,
        description:
          `Look-through HHI above 2,000 indicates concentrated exposure across underlying holdings. ` +
          `${hasEtfs ? "ETFs are decomposed into constituents for true concentration. " : "Concentration measured across all individual positions. "}` +
          `S&P 500 HHI is ~222.`,
        cta: {
          label: "Explore concentration →",
          prompt: "Explain the HHI concentration metric for my portfolio and what drives the elevated reading.",
        },
      });
    }

    // Forensic quality flags (high-severity).
    for (const h of flaggedHoldings) {
      const detail =
        h.forensic_detail === "manipulation_flag" ? "Beneish M-Score is above the manipulation-risk threshold; inspect receivables growth, margin deterioration, accruals and sales-growth inputs before relying on earnings quality." :
        h.forensic_detail === "quality_flag" ? "Piotroski F-Score is low; inspect profitability, leverage/liquidity and operating-efficiency sub-signals before relying on financial quality." :
        h.forensic_detail === "accruals_flag" ? "Accruals are elevated; inspect cash conversion and working-capital drivers before relying on reported earnings quality." :
        h.forensic_detail || "Forensic quality flag detected.";
      list.push({
        severity: "high",
        type: "forensic",
        symbol: h.symbol,
        title: `${h.symbol} — Forensic Quality Screen`,
        description: detail,
        cta: {
          label: "Deep forensic →",
          prompt: `Run a full forensic quality check on ${h.symbol}.`,
        },
      });
    }

    // ETF strategy warnings.
    for (const etf of etfWarnings) {
      list.push({
        severity: "medium",
        type: "etf_strategy",
        symbol: etf.symbol,
        title: `${etf.symbol}: ${etf.name}`,
        description: etf.strategy_warning,
        cta: {
          label: "Analyze strategy →",
          prompt: `Tell me about ${etf.symbol}'s strategy and how it affects my portfolio.`,
        },
      });
    }

    // High correlation (>0.8 pair).
    if (maxCorrVal != null && maxCorrVal > 0.8 && maxCorr) {
      const pairLabel = typeof maxCorr === "object"
        ? `${maxCorr[0]} and ${maxCorr[1]}`
        : typeof maxCorr === "string" ? maxCorr : "Two holdings";
      list.push({
        severity: "medium",
        type: "correlation",
        title: "Correlated Positions",
        description: `${pairLabel} have a ${(maxCorrVal * 100).toFixed(0)}% correlation — they move together. In a downturn both drop simultaneously, amplifying losses.`,
        cta: {
          label: "Analyze overlap →",
          prompt: "Analyze the correlation between my most correlated holdings and explain the diversification implications.",
        },
      });
    }

    // Upcoming earnings (event awareness).
    if (upcomingEarnings.length > 0) {
      list.push({
        severity: "info",
        type: "earnings",
        title: "Upcoming Earnings",
        description: `${upcomingEarnings.length} holding${upcomingEarnings.length > 1 ? "s" : ""} report${upcomingEarnings.length === 1 ? "s" : ""} earnings in the next 2 weeks:`,
        earningTags: upcomingEarnings.slice(0, 5).map((e: any) => ({
          symbol: e.symbol,
          date: e.report_date ? fmtDS(e.report_date) : null,
        })),
        cta: {
          label: "Analyze earnings risk →",
          prompt: `Analyze the earnings-event volatility for my holdings reporting soon: ${upcomingEarnings.map((e: any) => e.symbol).join(", ")}. Explain expected move magnitudes and historical post-earnings behavior.`,
        },
      });
    }

    // Factor / style tilt.
    if (factorTiltSummary) {
      const f = factorTiltSummary.factor;
      const factorContext =
        f === "growth" ? " Growth tilts tend to underperform when interest rates rise." :
        f === "momentum" ? " Momentum can reverse sharply during regime changes." :
        f === "value" ? " Value can lag in tech rallies but outperforms in downturns." :
        f === "risk" ? " You're taking more systematic risk than average." :
        f === "quality" ? " Quality bias is defensive — holds up better in downturns." : "";
      list.push({
        severity: "info",
        type: "factor_tilt",
        title: `Style Bias: ${f.charAt(0).toUpperCase() + f.slice(1)}`,
        description: `Portfolio tilts ${factorTiltSummary.tilt > 0 ? "+" : ""}${factorTiltSummary.tilt.toFixed(2)} toward ${f}.${factorContext}`,
        cta: {
          label: "Analyze factor exposure →",
          prompt: "Analyze my portfolio's factor tilts and explain the diversification implications.",
        },
      });
    }

    // Sector gaps — one per missing sector (replaces the aggregate
    // "Missing N sectors" line; sector chips render inline).
    for (const sg of sectorSuggestions) {
      list.push({
        severity: "info",
        type: "sector_gap",
        title: `${sg.sector}`,
        description: `0% exposure — S&P 500 weight is ${sg.spWeight}%.`,
        sectorChips: sg.stocks.map((s: any) => ({ symbol: s.symbol, score: s.score_total ?? null })),
        cta: {
          label: `Explore ${sg.sector} →`,
          prompt: `Research the best ${sg.sector} stocks. I currently have 0% exposure.${sg.stocks.length > 0 ? ` Consider ${sg.stocks.map((s: any) => s.symbol).join(", ")}.` : ""}`,
        },
      });
    }

    // Rebalancing (e.g., international allocation gap).
    for (const s of rebalSuggestions) {
      const title = s.type === "international_allocation" ? "International Allocation Gap" : s.type || "Rebalance Opportunity";
      const detail = s.note || `Current: ${s.current_pct?.toFixed(1)}% → Target: ${s.target_pct}%`;
      const extra = s.gap_dollars != null
        ? ` Gap: $${Math.round(s.gap_dollars).toLocaleString("en-US")}${s.recommended_etf ? ` — ${s.recommended_etf} is a category-typical fit` : ""}${s.months_to_target_via_contributions != null ? ` (~${s.months_to_target_via_contributions} months via contributions)` : ""}.`
        : "";
      list.push({
        severity: "info",
        type: "rebalancing",
        title,
        description: detail + extra,
        cta: {
          label: "Explore gap →",
          prompt: "Explain the international-diversification gap and the trade-offs of closing it.",
        },
      });
    }

    // Stable sort: high → medium → info. Within tier, insertion order is preserved.
    list.sort((a, b) => SEVERITY_RANK[a.severity] - SEVERITY_RANK[b.severity]);
    return list;
  })();

  const dedupedFindings: Finding[] = (() => {
    const seen = new Map<string, Finding>();
    for (const f of findings) {
      const k = findingKey(f);
      const prev = seen.get(k);
      if (!prev || (SEVERITY_RANK[f.severity] ?? 3) < (SEVERITY_RANK[prev.severity] ?? 3)) {
        seen.set(k, f);
      }
    }
    return [...seen.values()].sort((a, b) => (SEVERITY_RANK[a.severity] ?? 3) - (SEVERITY_RANK[b.severity] ?? 3));
  })();

  const renderFindings = () => {
    const highCount = dedupedFindings.filter((f) => f.severity === "high").length;
    const distinct = dedupedFindings.length;
    const medCount = dedupedFindings.filter((f) => f.severity === "medium").length;
    const infoCount = dedupedFindings.filter((f) => f.severity === "info").length;
    const needsAttention = dedupedFindings.filter((finding) => finding.severity !== "info");
    const priorityFindings = needsAttention.slice(0, 3);
    const deferredAttention = needsAttention.slice(3);
    const interestingInformation = dedupedFindings.filter((finding) => finding.severity === "info");
    const reviewCount = deferredAttention.length + interestingInformation.length;
    return (
      <section className="rptSection">
        <h2 className="rptSectionTitle rd-display">
          {dedupedFindings.length === 0 ? "All Clear" : "Findings"}
          {dedupedFindings.length > 0 && <span className="rptBadgeCount rd-num">{dedupedFindings.length}</span>}
        </h2>
        {dedupedFindings.length === 0 && (
          <p className="rptNarrative">All clear — no findings.</p>
        )}
        {dedupedFindings.length > 0 && (
          <p className="rptNarrative">
            {distinct} finding{distinct === 1 ? "" : "s"} surfaced from your portfolio diagnostic
            {highCount > 0 ? ` — ${highCount} high-priority` : ""}
            {medCount > 0 ? `${highCount > 0 ? "," : " —"} ${medCount} worth reviewing` : ""}
            {infoCount > 0 ? `${highCount > 0 || medCount > 0 ? "," : " —"} ${infoCount} for awareness` : ""}.
          </p>
        )}
        <div className="portfolioFindingGroupHeader">
          <h3>Needs attention</h3>
          <span>{priorityFindings.length > 0 ? "The issues most likely to change a decision" : "No immediate portfolio decision is blocked"}</span>
        </div>
        {priorityFindings.length > 0 && <div className="anAttentionGrid">
          {priorityFindings.map((f, i) => (
            <FindingCard
              key={`${findingKey(f)}-${i}`}
              finding={f}
              onInvestigate={(prompt) => investigate(prompt)}
              onOpenResearch={onOpenResearch}
              disabled={streaming}
            />
          ))}
        </div>}
        {reviewCount > 0 && (
          <details className="portfolioFindingQueue">
            <summary>
              <span>Review queue</span>
              <b>{reviewCount}</b>
              <small>Context that does not outrank the decisions above</small>
            </summary>
            {deferredAttention.length > 0 && (
              <div className="portfolioFindingQueueGroup">
                <h3>Worth reviewing</h3>
                <div className="anAttentionGrid">
                  {deferredAttention.map((f, i) => (
                    <FindingCard
                      key={`${findingKey(f)}-deferred-${i}`}
                      finding={f}
                      onInvestigate={(prompt) => investigate(prompt)}
                      onOpenResearch={onOpenResearch}
                      disabled={streaming}
                    />
                  ))}
                </div>
              </div>
            )}
            {interestingInformation.length > 0 && (
              <div className="portfolioFindingQueueGroup">
                <h3>Interesting information</h3>
                <div className="anAttentionGrid">
                  {interestingInformation.map((f, i) => (
                    <FindingCard
                      key={`${findingKey(f)}-info-${i}`}
                      finding={f}
                      onInvestigate={(prompt) => investigate(prompt)}
                      onOpenResearch={onOpenResearch}
                      disabled={streaming}
                    />
                  ))}
                </div>
              </div>
            )}
          </details>
        )}
      </section>
    );
  };

  // (Exposure section merged into Snapshot)
  // (Opportunities section retired 2026-05-19 — promoted to its own
  // top-level "Opportunities" tab.)

  // ── Section: Performance (from Performance tab — full with heatmap) ──
  const renderPerformanceSection = () => {
    const totalReturn = perfData?.metrics?.total_return;
    const sharpe = perfData?.metrics?.sharpe_ratio;
    const annualized = perfData?.metrics?.annualized_return;
    const maxDD = perfData?.metrics?.max_drawdown;
    const perfBeta = perfData?.metrics?.beta;
    const spReturnPct = spReturn != null ? (spReturn * 100) : null;
    const totalReturnPct = totalReturn != null ? (totalReturn * 100) : null;
    // Metric interpretation lookup
    const metricInterp: Record<string, string> = {
      "Total Return": totalReturnPct != null && spReturnPct != null ? `S&P 500: ${spReturnPct.toFixed(1)}%` : "",
      "Annualized": annualized != null ? (annualized > 0.1 ? "Strong annual pace" : annualized < 0 ? "Losing value over time" : "Modest growth") : "",
      "Sharpe": sharpe != null ? (sharpe < 0 ? "Risk not rewarded" : sharpe < 0.5 ? "Below average" : sharpe < 1 ? "Acceptable" : "Strong risk-adjusted") : "",
      "Sortino": (() => { const s = perfData?.metrics?.sortino_ratio; if (s == null) return ""; return s > 1.5 ? "Excellent downside-adjusted returns" : s > 1 ? "Good risk-reward on the downside" : s > 0 ? "Moderate — returns barely compensate downside risk" : "Negative — downside losses dominate returns"; })(),
      "Beta": perfBeta != null ? (perfBeta > 1.2 ? "Amplifies market moves" : perfBeta < 0.8 ? "Defensive" : "Tracks the market") : "",
      "Alpha": (() => { const a = perfData?.metrics?.alpha; if (a == null) return ""; return a > 0 ? "Excess return over benchmark" : "Underperforming benchmark"; })(),
      "Max Drawdown": maxDD != null ? "Worst peak-to-trough" : "",
      "Volatility": (() => { const v = perfData?.metrics?.volatility; if (v == null) return ""; return v > 0.25 ? "High — large daily swings" : v > 0.15 ? "Elevated fluctuations" : "Low — steady returns"; })(),
    };
    return (
    <section className="rptSection">
      <h2 className="rptSectionTitle rd-display">Performance</h2>
      {/* Narrative */}
      {totalReturn != null && (
        <p className="rptNarrative">
          Your portfolio {totalReturn >= 0 ? "returned" : "declined"} <strong>{Math.abs(totalReturn * 100).toFixed(1)}%</strong>
          {spReturnPct != null ? <>{totalReturnPct != null && totalReturnPct > spReturnPct ? ", outperforming" : ", underperforming"} the S&P 500's {spReturnPct.toFixed(1)}%</> : ""}.
          {sharpe != null && sharpe < 0 ? " The negative Sharpe ratio means you're not being compensated for the risk you're taking — consider whether your holdings match your risk tolerance." :
          sharpe != null && sharpe > 1 ? " A Sharpe above 1.0 means strong risk-adjusted returns — good compensation for volatility." : ""}
          {maxDD != null && maxDD < -0.15 ? ` Your worst drawdown of ${(maxDD * 100).toFixed(1)}% shows meaningful downside exposure.` : ""}
        </p>
      )}
      <div className="anPerfWindows">
        {["week", "month", "quarter", "ytd", "year", "3y", "all"].map((w) => (
          <button key={w} className={`anPerfWindowBtn ${perfWindow === w ? "anPerfWindowActive" : ""}`} onClick={() => setPerfWindow(w)}>
            {w === "week" ? "1W" : w === "month" ? "1M" : w === "quarter" ? "3M" : w === "ytd" ? "YTD" : w === "year" ? "1Y" : w === "3y" ? "3Y" : "All"}
          </button>
        ))}
      </div>
      {perfLoading && (
        <div className="anEmptyState">Loading performance data...</div>
      )}
      {!perfLoading && perfChartData.length === 0 && !perfData?.metrics && (
        <div className="anEmptyState">
          <div style={{ fontSize: "0.88rem", fontWeight: 600, marginBottom: 8 }}>Performance data unavailable</div>
          <div style={{ fontSize: "0.78rem", color: "var(--muted)" }}>Try a different time window or ask the Analyst to refresh your portfolio data.</div>
        </div>
      )}
      {perfChartData.length > 0 && (
        <div className="anChartWrap" style={{ marginTop: 12 }}>
          <ResponsiveContainer width="100%" height={280}>
            <LineChart data={perfChartData} margin={{ top: 10, right: 10, left: 0, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke={getChartColors().grid} />
              <XAxis dataKey="label" tick={{ fill: chAxis, fontSize: 11 }} tickLine={false} interval="preserveStartEnd" minTickGap={60} />
              <YAxis tick={{ fill: chAxis, fontSize: 11 }} tickLine={false} tickFormatter={(v: number) => `${v.toFixed(0)}%`} domain={[(dataMin: number) => Math.floor(dataMin - Math.max(Math.abs(dataMin) * 0.15, 0.5)), (dataMax: number) => Math.ceil(dataMax + Math.max(Math.abs(dataMax) * 0.15, 0.5))]} />
              <Tooltip {...getTooltipStyle()} formatter={(v: number, name: string) => [`${v.toFixed(2)}%`, name === "portfolio" ? "Portfolio" : "S&P 500"]} />
              <Legend wrapperStyle={{ fontSize: 11 }} formatter={(v: string) => v === "portfolio" ? "Portfolio" : "S&P 500"} />
              <Line type="monotone" dataKey="portfolio" stroke={chPrimaryStroke} strokeWidth={2} dot={false} name="portfolio" />
              <Line type="monotone" dataKey="spy" stroke={chBenchStroke} strokeWidth={1.5} dot={false} strokeDasharray="4 4" name="spy" />
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
      {perfData?.metrics && (
        <div className="anPerfMetrics" style={{ marginTop: 16 }}>
          {([
            ["Total Return", perfData.metrics.total_return, "pct"],
            ["Annualized", perfData.metrics.annualized_return, "pct"],
            ["Sharpe", perfData.metrics.sharpe_ratio, "negative_bad"],
            ["Sortino", perfData.metrics.sortino_ratio, "negative_bad"],
            ["Beta", perfData.metrics.beta, "neutral"],
            ["Alpha", perfData.metrics.alpha, "pct"],
            ["Max Drawdown", perfData.metrics.max_drawdown, "pct"],
            ["Volatility", perfData.metrics.volatility, "pct_abs"],
          ] as [string, number | null, string][]).map(([label, val, colorType]) => {
            let colorClass = "";
            if (val != null) {
              if (colorType === "pct") colorClass = val >= 0 ? "anGreen" : "anRed";
              else if (colorType === "negative_bad") colorClass = val < 0 ? "anRed" : "";
            }
            const isPct = colorType === "pct";
            const isPctAbs = colorType === "pct_abs";
            return (
              <div key={label} className="anPerfMetric">
                <div className="anPerfMetricLabel">{label}</div>
                <div className={`anPerfMetricValue rd-num ${colorClass}`}>
                  {val != null ? (isPct ? fmtPctDelta(val) : isPctAbs ? `${(val * 100).toFixed(1)}%` : val.toFixed(2)) : "—"}
                </div>
                {metricInterp[label] && <div className="anPerfMetricInterp">{metricInterp[label]}</div>}
              </div>
            );
          })}
        </div>
      )}
      {heatmapYears.length > 0 && (
        <div style={{ marginTop: 20 }}>
          <div className="rptChartLabel rd-sechead">Monthly Returns</div>
          <div className="anHeatmap">
            <div className="anHeatRow anHeatHeader">
              <div className="anHeatCell anHeatYearCell" />
              {monthNames.map((m) => <div key={m} className="anHeatCell anHeatMonthLabel">{m}</div>)}
            </div>
            {heatmapYears.map((year) => (
              <div key={year} className="anHeatRow">
                <div className="anHeatCell anHeatYearCell">{year}</div>
                {Array.from({ length: 12 }, (_, m) => {
                  const val = monthlyReturns[year]?.[m];
                  if (val == null) return <div key={m} className="anHeatCell anHeatEmpty">—</div>;
                  const intensity = Math.min(Math.abs(val) / 10, 1);
                  const bg = val >= 0 ? `rgba(34,197,94,${0.15 + intensity * 0.6})` : `rgba(239,68,68,${0.15 + intensity * 0.6})`;
                  return <div key={m} className="anHeatCell" style={{ background: bg }} title={`${monthNames[m]} ${year}: ${val.toFixed(1)}%`}>{val.toFixed(1)}</div>;
                })}
              </div>
            ))}
          </div>
        </div>
      )}
      <PortfolioSectionAsk
        ask="Break down my portfolio's performance — return vs the S&P 500, Sharpe, and drawdowns. Is this good or just a rising market?"
        challenge="Challenge my performance read — argue that my returns are luck or hidden risk, not skill, and what the numbers would have to show to prove it."
        onAsk={investigate}
        disabled={streaming}
      />
    </section>
  );
  };

  // ── Section: Risk (from Risk tab — quant table + charts) ──
  const riskDataAvailable = !!(var95 || risk?.portfolio_cvar_95);
  const renderRiskSection = () => (
    <section className="rptSection">
      <h2 className="rptSectionTitle rd-display">{embedded ? "Stress & risk" : "Risk"}</h2>

      {/* 2026-05-19 — TabSectionDivider macro groupings retired here.
          The two competing uppercase systems (TabSectionDivider for
          macro groups + rptChartLabel for chart titles) fragmented
          the section. Risk now reads as one continuous flow; chart
          titles use the .rptChartLabel--title modifier. */}

      {/* Phase 7.55-F: 3-lens synthesis (stress + Monte Carlo + replay)
          lazy-mounted behind a button. Auto-fetching on every Analysis
          page load was adding ~5s of API time (orchestrator runs stress
          + MC + replay in parallel). One click to opt in. */}
      {showRiskOverview ? (
        <div style={{ marginBottom: 16 }}>
          <RiskOverviewPanel />
        </div>
      ) : (
        <button
          type="button"
          className="inlineToolBtn"
          onClick={() => setShowRiskOverview(true)}
          disabled={streaming}
          style={{ marginBottom: 12 }}
        >
          <span className="inlineToolLabel" style={{ display: "inline-flex", alignItems: "center", gap: 7 }}>
            <ShieldCheck size={15} aria-hidden="true" /> Synthesize risk overview
          </span>
          <span className="inlineToolDesc">One-click summary across stress test, Monte Carlo, and historical replay</span>
        </button>
      )}

      <p className="rptNarrative">
        {worstScenario
          ? <>In the worst stress scenario (<strong>{worstScenario.name.toLowerCase()}</strong>), your portfolio would lose {Math.abs(worstScenario.portfolio).toFixed(0)}%{totalValue > 0 ? <> — that{"\u2019"}s roughly {fmtMoney(totalValue * Math.abs(worstScenario.portfolio) / 100)} of your current value</> : ""}, compared to {Math.abs(worstScenario.benchmark).toFixed(0)}% for the S&P 500.</>
          : "Stress test scenarios are loading or unavailable."}
        {var95 ? ` On a normal bad day (1-in-20), you could lose up to ${(var95 * 100).toFixed(1)}%${totalValue > 0 ? ` (${fmtMoney(totalValue * var95)})` : ""}.` : ""}
        {beta && beta > 1.2 ? ` Your portfolio amplifies market moves by ${((beta - 1) * 100).toFixed(0)}%, so market downturns hit harder.` : ""}
        {beta && beta < 0.8 ? (betaLowButConcentrated ? ` The measured beta is low, but concentration risk can still dominate in a real tech or AI-capex stress.` : ` Your portfolio is defensive — it moves less than the market, cushioning downturns but also limiting upside.`) : ""}
      </p>
      {!riskDataAvailable && (
        <div className="rptCallout rptCalloutInfo">
          Risk metrics like VaR and CVaR require sufficient price history to calculate. These will populate as your portfolio ages or when market data becomes available.
        </div>
      )}
      {/* All-scenarios at-a-glance bar chart. Restored 2026-04-29 after
          the StressTestResult per-scenario tabs alone lost the
          comparative side-by-side view. The bar chart answers "which
          scenarios hurt me most?" in one glance; StressTestResult
          (below) gives the per-scenario deep dive. Same stressData
          source — no extra fetch. */}
      {stressChartData.length > 0 && (
        <div className="anChartWrap" style={{ marginBottom: 16 }}>
          <div className="rptChartLabel rptChartLabel--title">Stress scenarios</div>
          <p className="rptNarrative rptMuted" style={{ marginBottom: 8 }}>
            Portfolio loss vs S&P 500 across all scenarios. Larger bars = more vulnerability.
          </p>
          <ResponsiveContainer width="100%" height={isMobile ? 260 : 320}>
            <BarChart
              data={stressChartData}
              layout="vertical"
              /* Phase 12.1 — was margin.left=120 which reserved 120px of dead
                 space on the LEFT of every plot, leaving bars squeezed
                 against the right edge on mobile (≤375px the bars had only
                 ~70px of width). YAxis width already reserves room for the
                 scenario labels — no extra left margin needed. */
              margin={{ top: 5, right: isMobile ? 16 : 40, left: 0, bottom: 5 }}
            >
              <CartesianGrid strokeDasharray="3 3" stroke={getChartColors().grid} horizontal={false} />
              <XAxis type="number" tick={{ fill: chAxis, fontSize: 11 }} tickFormatter={(v: number) => `${v.toFixed(0)}%`} />
              <YAxis type="category" dataKey="name" tick={{ fill: chAxisStrong, fontSize: isMobile ? 10 : 11 }} width={isMobile ? 88 : 110} />
              <Tooltip cursor={false} {...getTooltipStyle()} formatter={(v: number, name: string) => [`${v.toFixed(1)}%`, name === "portfolio" ? "Your Portfolio" : "S&P 500"]} />
              <Legend wrapperStyle={{ fontSize: 11 }} payload={[{ value: "Your Portfolio", type: "rect", color: chNegStroke }, { value: "S&P 500", type: "rect", color: chMutedBar }]} />
              {/* @ts-expect-error recharts cursor prop accepts object but conflicts with React SVG cursor type */}
              <Bar dataKey="portfolio" name="portfolio" radius={[0, 4, 4, 0]} cursor={{ fill: 'transparent' }}>{stressChartData.map((_: any, i: number) => <Cell key={i} fill={chNegStroke} fillOpacity={0.85} />)}</Bar>
              {/* @ts-expect-error recharts cursor prop accepts object but conflicts with React SVG cursor type */}
              <Bar dataKey="benchmark" name="benchmark" radius={[0, 4, 4, 0]} cursor={{ fill: 'transparent' }}>{stressChartData.map((_: any, i: number) => <Cell key={i} fill={chMutedBar} fillOpacity={0.5} />)}</Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}

      {/* Phase 7.55-F: per-scenario deep dive with factor attribution,
          bond/cash/intl driver notes, and InfoTooltip glossary. Same
          stressData — no extra fetch. */}
      {stressData?.scenarios && (
        <div style={{ marginBottom: 16 }}>
          <StressTestResult
            data={stressData}
            onOpenResearch={onOpenResearch}
            onAskDawo={(q) => investigate(q)}
          />
        </div>
      )}


      {/* Risk Metric Cards — 2x2 grid.
          Phase E2 (2026-05-15) — the verbose 2-3-sentence
          riskMetricCardExplain paragraphs were duplicating the
          definitions that now live in the glossary tooltips. Replaced
          with one-line user-data-specific interpretations (Mode 2)
          or a 2-3 word status (Mode 1). Hover the (?) icon on each
          label for the full definition + thresholds. */}
      <div className="riskMetricCards">
        <div className="riskMetricCard">
          <div className="riskMetricCardLabel">Value at Risk (95%) <Jargon term="var_95" iconOnly /></div>
          <div className="riskMetricCardValue rd-num">{var95 ? `${(var95*100).toFixed(2)}%` : "—"}</div>
          <div className="riskMetricCardExplain">
            {var95 && totalValue
              ? `~${fmtCurrencyCompact(totalValue * var95)} on a typical bad day`
              : var95
              ? "Your normal worst-case daily loss"
              : "Needs more price history"}
          </div>
        </div>
        <div className="riskMetricCard">
          <div className="riskMetricCardLabel">Conditional VaR (95%) <Jargon term="cvar_95" iconOnly /></div>
          <div className="riskMetricCardValue rd-num">{risk?.portfolio_cvar_95 ? `${(risk.portfolio_cvar_95*100).toFixed(2)}%` : "—"}</div>
          <div className="riskMetricCardExplain">
            {risk?.portfolio_cvar_95 && totalValue
              ? `~${fmtCurrencyCompact(totalValue * risk.portfolio_cvar_95)} on a tail day (worst 5%)`
              : risk?.portfolio_cvar_95
              ? "Average loss in the worst 5% of days"
              : "Needs more price history"}
          </div>
        </div>
        <div className="riskMetricCard">
          <div className="riskMetricCardLabel">Portfolio Beta <Jargon term="beta" iconOnly /></div>
          <div className={`riskMetricCardValue rd-num ${beta && beta > 1.3 ? "anRed" : ""}`}>{beta?.toFixed(2) || "—"}</div>
          <div className="riskMetricCardExplain">
            {beta
              ? (beta > 1
                  ? `${((beta - 1) * 100).toFixed(0)}% more volatile than the market`
                  : beta < 1
                  ? betaLowButConcentrated
                    ? "Low measured beta; concentrated equity risk"
                    : `${((1 - beta) * 100).toFixed(0)}% less volatile than the market`
                  : "Moves with the market")
              : "Sensitivity to the S&P 500"}
          </div>
        </div>
        <div className="riskMetricCard">
          <div className="riskMetricCardLabel">Effective Concentration <Jargon term="hhi_lookthrough" iconOnly /></div>
          {(() => {
            // Phase 7.34/Bug 1 — single source of truth for HHI bands.
            // Phase E2 — verbose definition prose moved to glossary
            // tooltip. Inline shows just the band label as a short
            // status line.
            const band = concentrationLabel(hhi);
            const cls = band.tone === "red" ? "anRed" : band.tone === "amber" ? "rptAmber" : "anGreen";
            const status = band.label === "very high" ? "Very concentrated"
              : band.label === "high" ? "Concentrated"
              : band.label === "moderate" ? "Moderately concentrated"
              : band.label === "low" ? "Well-diversified"
              : "—";
            return (
              <>
                <div className={`riskMetricCardValue rd-num ${cls}`}>{hhi > 0 ? hhi.toLocaleString() : "—"}</div>
                <div className="riskMetricCardExplain">{status}</div>
              </>
            );
          })()}
        </div>
      </div>
      {/* Diversification Ratio — Phase E2: collapsed long prose into
          a single interpretation line. Cross-reference to HHI moved
          inline (a single line) only when both metrics are in tension. */}
      {risk?.diversification_ratio != null && (
        <div className="riskMetricCard" style={{ marginTop: 12 }}>
          <div className="riskMetricCardLabel">Diversification Ratio <Jargon term="diversification_ratio" iconOnly /></div>
          <div className="riskMetricCardValue rd-num">{risk.diversification_ratio.toFixed(2)}</div>
          <div className="riskMetricCardExplain">
            {risk.diversification_ratio > 1.3
              ? `Risk ${((1 - 1/risk.diversification_ratio) * 100).toFixed(0)}% lower than holding each stock in isolation`
              : "Holdings move closely together — limited diversification benefit"}
            {hhi > 2000 && risk.diversification_ratio > 1.3 && (
              <span style={{ display: 'block', marginTop: 4, color: 'var(--accent)', fontStyle: 'italic', fontSize: "0.74rem" }}>
                Note: HHI shows concentration but behavior is uncorrelated — both signals matter.
              </span>
            )}
          </div>
        </div>
      )}
      {/* Drawdown Chart — full width.
          Phase E3 — generic definition moved to glossary tooltip on
          the chart label. The chart itself communicates the user's
          actual drawdown path. */}
      {drawdownData.length > 0 && (
        <div style={{ marginTop: 24 }}>
          <div className="rptChartLabel rptChartLabel--title" style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <span>Drawdown</span>
            <Jargon term="max_drawdown_perf" iconOnly />
          </div>
          <div className="anChartWrap">
            <ResponsiveContainer width="100%" height={280}>
              <AreaChart data={drawdownData} margin={{ top: 5, right: 10, left: 0, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke={getChartColors().grid} />
                <XAxis dataKey="label" tick={{ fill: chAxis, fontSize: 11 }} tickLine={false} interval="preserveStartEnd" minTickGap={60} />
                <YAxis tick={{ fill: chAxis, fontSize: 11 }} tickLine={false} tickFormatter={(v: number) => `${v.toFixed(0)}%`} />
                <ReferenceLine y={0} stroke={chZeroRef} />
                <Tooltip {...getTooltipStyle()} />
                <Legend wrapperStyle={{ fontSize: 11 }} formatter={(v: string) => v === "portfolio" ? "Portfolio" : "S&P 500"} />
                <Area type="monotone" dataKey="portfolio" stroke={chNegStroke} fill={chNegStroke} fillOpacity={0.15} strokeWidth={1.5} name="portfolio" />
                <Area type="monotone" dataKey="spy" stroke={chBenchStroke} fill="transparent" strokeWidth={1} strokeDasharray="4 4" name="spy" />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      {/* Correlation — Most Correlated Pair + Heatmap */}
      {risk?.max_correlated_pair && (
        <div style={{ marginTop: 24 }}>
          <div className="rptChartLabel rptChartLabel--title" style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <span>Most correlated pair</span>
            <Jargon term="correlation" iconOnly />
          </div>
          <div className="anCorrelationHighlight">
            <div>
              <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 4 }}>Most correlated pair</div>
              <span className="anCorrSymbols">{risk.max_correlated_pair.pair?.[0]} ↔ {risk.max_correlated_pair.pair?.[1]}</span>
              <div className="riskExplainText" style={{ marginTop: 4, marginBottom: 0 }}>
                {risk.max_correlated_pair.correlation > 0.9 ? "These move almost identically — holding both adds virtually no diversification. Consider reducing one." :
                 risk.max_correlated_pair.correlation > 0.7 ? "Highly correlated — they tend to rise and fall together, limiting diversification benefit." :
                 risk.max_correlated_pair.correlation > 0.4 ? "Moderately correlated — some diversification benefit when held together." :
                 "Low correlation — good diversification between these positions."}
              </div>
            </div>
            <span className="anCorrValue rd-num">{risk.max_correlated_pair.correlation?.toFixed(2)}</span>
          </div>
        </div>
      )}
      {/* Correlation Heatmap */}
      {corrSymbols.length > 2 && (
        <>
          <p className="rptNarrative rptMuted" style={{ marginBottom: 8, marginTop: risk?.max_correlated_pair ? 12 : 24 }}>
            Shows how your holdings move together. <span style={{ color: "var(--tone-good)" }}>Green</span> = low correlation (good diversification). <span style={{ color: "var(--tone-bad)" }}>Red</span> = high correlation (move together, amplifying risk).
          </p>
          {!risk?.max_correlated_pair && <div className="rptChartLabel rptChartLabel--title">Correlation matrix</div>}
          <div className="anCorrGrid" style={{ gridTemplateColumns: `60px repeat(${corrSymbols.length}, 1fr)` }}>
            <div className="anCorrCell" />
            {corrSymbols.map((s: string) => <div key={`h-${s}`} className="anCorrCell anCorrHeader">{s}</div>)}
            {corrSymbols.map((row: string) => (
              <div key={`row-${row}`} style={{ display: "contents" }}>
                <div className="anCorrCell anCorrRowLabel">{row}</div>
                {corrSymbols.map((col: string) => {
                  const val = corrMatrix[row]?.[col] ?? corrMatrix[col]?.[row] ?? null;
                  const isHighlight = !!(maxCorrPairSet?.has(`${row}-${col}`) || maxCorrPairSet?.has(`${col}-${row}`));
                  const bg = row === col ? "rgba(51,136,204,0.15)"
                    : val != null && val > 0.7 ? `rgba(239,68,68,${0.1 + Math.min(val, 1) * 0.4})`
                    : val != null && val > 0.4 ? `rgba(245,158,11,${0.1 + val * 0.3})`
                    : val != null ? `rgba(34,197,94,${0.15 + (1 - val) * 0.15})` : "transparent";
                  return (
                    <div key={`${row}-${col}`} className={`anCorrCell${isHighlight ? " anCorrCellHighlight" : ""}`} style={{ background: bg }}>
                      {val != null ? (row === col ? "1.00" : val.toFixed(2)) : "—"}
                    </div>
                  );
                })}
              </div>
            ))}
          </div>
          <div className="anCorrLegend">
            <span><span className="anCorrLegendDot" style={{ background: "rgba(34,197,94,0.5)" }} /> Low (&lt;0.4)</span>
            <span><span className="anCorrLegendDot" style={{ background: "rgba(245,158,11,0.4)" }} /> Moderate (0.4–0.7)</span>
            <span><span className="anCorrLegendDot" style={{ background: "rgba(239,68,68,0.5)" }} /> High (&gt;0.7)</span>
          </div>
          <div className="inlineToolRow" style={{ marginTop: 8 }}>
            <button className="inlineToolBtn" onClick={() => investigate("Show me the full correlation analysis of my portfolio")} disabled={streaming}>
              <span className="inlineToolLabel">Correlation Deep Dive</span>
              <span className="inlineToolDesc">Analyze how your holdings move together and find hidden risk clusters</span>
            </button>
          </div>
        </>
      )}

      {/* Phase W1 — Monte Carlo + Historical Replay relocated to the
          "Correlation + deep dives" group as the trailing lazy-mounted
          deep-dive panels. Were previously interleaved with the
          stress-test cards above; now sit at the end of the section
          where they read as opt-in deeper analysis. */}
      <div className="inlineToolRow" style={{ marginTop: 16, marginBottom: 16 }}>
        {!showMcPanel && (
          <button
            type="button"
            className="inlineToolBtn"
            onClick={() => setShowMcPanel(true)}
            disabled={streaming}
          >
            <span className="inlineToolLabel" style={{ display: "inline-flex", alignItems: "center", gap: 7 }}>
              <Dices size={15} aria-hidden="true" /> Open interactive Monte Carlo
            </span>
            <span className="inlineToolDesc">Probabilistic 6-month range with horizon, sims, and rebalance toggles</span>
          </button>
        )}
        {!showReplayPanel && (
          <button
            type="button"
            className="inlineToolBtn"
            onClick={() => setShowReplayPanel(true)}
            disabled={streaming}
          >
            <span className="inlineToolLabel" style={{ display: "inline-flex", alignItems: "center", gap: 7 }}>
              <History size={15} aria-hidden="true" /> Open Historical Replay
            </span>
            <span className="inlineToolDesc">Pick any of 13 events (2008, COVID, dot-com…) or a custom date range</span>
          </button>
        )}
      </div>
      {showMcPanel && (
        <div style={{ marginBottom: 16 }}>
          <MonteCarloPanel
            onAskDawo={(q) => investigate(q)}
            onClose={() => setShowMcPanel(false)}
          />
        </div>
      )}
      {showReplayPanel && (
        <div style={{ marginBottom: 16 }}>
          <HistoricalReplayPanel onOpenResearch={onOpenResearch} />
        </div>
      )}
      <PortfolioSectionAsk
        ask="Walk me through my portfolio's risk profile — VaR, beta, and the stress scenarios. What should I actually be worried about?"
        challenge="Challenge my portfolio's risk picture — where might these risk metrics understate the real danger, and what tail risk am I not seeing?"
        onAsk={investigate}
        disabled={streaming}
      />
    </section>
  );

  // Old "Worth investigating" section + its derivations were merged
  // into Findings (renderFindings, above) on 2026-05-18.

  // ═══════════════════════════════════════════════════════════════════
  // RENDER — Single scrollable Intelligence Report
  //
  // When `embedded` is true (PortfolioScreen is mounting us as the
  // middle sections of its unified surface), skip the jump-bar,
  // snapshot section, loading state, and outer scroll wrapper —
  // PortfolioScreen owns all of that. Its priorities workspace already
  // ranks the actionable findings, so embedded mode returns only the two
  // deeper verification sections. The standalone Analysis screen keeps the
  // full findings engine below.
  // ═══════════════════════════════════════════════════════════════════
  if (embedded) {
    if (dataLoading) return null;
    // 2026-05-19 — Performance section retired here. Its metrics +
    // monthly heatmap moved into PortfolioScreen Overview (rendered
    // by <PerformanceSection />) so PerformanceChart and the metric
    // tiles sit together as one continuous "Overview" surface.
    return (
      <>
        <div id="exposure" ref={setSectionRef("exposure")}>{renderExposure()}</div>
        <div id="risk" ref={setSectionRef("risk")}>{renderRiskSection()}</div>
      </>
    );
  }

  return (
    <div className="anRoot">
      {/* ── Section Jump Bar ──────────────────────────── */}
      <div className="anJumpBar">
        {(Object.keys(SECTION_LABELS) as Section[]).map((s) => (
          <button
            key={s}
            className={`anJumpBtn ${activeSection === s ? "anJumpBtnActive" : ""}`}
            onClick={() => scrollToSection(s)}
          >
            {SECTION_LABELS[s]}
          </button>
        ))}
      </div>

      {/* ── Intelligence Report (all sections) ────────── */}
      <div className="anContent" ref={scrollRef}>
        {dataWarming && !dataLoading && (
          <div className="dataWarmingBanner">
            <span className="dataWarmingSpinner" />
            Setting up your portfolio data… Some metrics may take a moment to appear.
          </div>
        )}
        {dataLoading ? (
          <LoadingState message="Analyzing your portfolio..." variant="screen" showProgress />
        ) : (
          <div className="anReport">
            {/* 2026-05-18 — advisor-insights surface moved to the dedicated
                Updates screen (#updates). This screen stays focused on
                portfolio diagnostics. */}
            {/* These render functions return JSX for each section */}
            <div id="snapshot" ref={setSectionRef("snapshot")}>{renderSnapshot()}</div>
            <div id="findings" ref={setSectionRef("findings")}>{renderFindings()}</div>
            <div id="performance" ref={setSectionRef("performance")}>{renderPerformanceSection()}</div>
            <div id="exposure" ref={setSectionRef("exposure")}>{renderExposure()}</div>
            <div id="risk" ref={setSectionRef("risk")}>{renderRiskSection()}</div>
          </div>
        )}
      </div>
    </div>
  );
}
