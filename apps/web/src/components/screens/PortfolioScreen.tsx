"use client";

import { CoverageTable } from "@/components/portfolio/CoverageTable";
import { useEffect, useState, useMemo, useRef, useCallback } from "react";
import {
  portfolioMetrics, portfolioEnrichedHoldings, portfolioPositions,
  portfolioRiskAnalytics, portfolioFactorExposure,
  portfolioXray, portfolioImportCsv, portfolioPerformance,
  clearApiCache, getTaxUnrealized,
  fetchGoals, brokerConnections, fetchMorningBrief,
  getExaminedConvictions, getOpenQuestions, preloadTaxCostMap,
} from "@/lib/client";
import type { EnrichedHolding, MorningBrief } from "@/lib/types";
import { useRedesign } from "@/lib/useRedesign";
import { ConvictionCapture } from "@/components/symbol/hero/ConvictionCapture";
import { supabase } from "@/lib/supabase";
import { WhatMovedYou } from "@/components/portfolio/WhatMovedYou";
import { RevisitTriggerCenter } from "@/components/portfolio/RevisitTriggerCenter";
import { SectionNav } from "@/components/nav/SectionNav";
import { VIEW_TITLES } from "@/components/views/viewTitles";
import { PerformanceChart } from "@/components/portfolio/PerformanceChart";
import { MetricTile } from "@/components/shared/MetricTile";
import { SectorDonut, AssetClassDonut, GeographyDonut, FactorRadar } from "@/components/portfolio/AllocationCharts";
import { Disclaimer } from "@/components/shared/Disclaimer";
import { LoadingState } from "@/components/shared/LoadingState";
import { ScrollHint } from "@/components/shared/ScrollHint";
import CsvUploadModal from "@/app/portfolio/CsvUploadModal";
import AccountCreateModal from "@/components/portfolio/AccountCreateModal";
import AccountCards, { type AccountSummary } from "@/components/portfolio/AccountCards";
import { useAuth } from "@/providers/AuthProvider";
import { useChat } from "@/providers/ChatProvider";
import { usePanelCommand } from "@/providers/PanelCommandProvider";
import { trackEvent } from "@/providers/PostHogProvider";
import type { ResearchContext } from "@/lib/researchContext";
import { WelcomeCard } from "@/components/onboarding/WelcomeCard";
import { ManualConcentrationCheck } from "@/components/activation/ManualConcentrationCheck";
import { AnalysisTerminal, PortfolioSectionAsk } from "@/components/screens/AnalysisTerminal";
import { PerformanceSection } from "@/components/portfolio/PerformanceSection";
import { concentrationLabel, sectorCount as computeSectorCount } from "@/lib/format";
import { requestTaxCostMapFocus, TAX_COST_MAP_HASH } from "@/lib/taxCostFocus";
import { buildWorkspaceOrganization, rankByWorkspacePriority, type WorkspaceDecisionCandidate, type WorkspaceHealthMetricId, type WorkspaceRead } from "@/lib/workspaceOrganizer";
import { applyDecisionPreferences, applyHealthPreferences, useWorkspacePreferences } from "@/lib/useWorkspacePreferences";
import { clearDemoHandoff, readDemoHandoff, type DemoHandoff } from "@/lib/demoHandoff";
import { InsightFeedback } from "@/components/insights/InsightFeedback";
import { rememberDecisionWorkspace } from "@/lib/decisionWorkspace";

type Props = {
  onOpenResearch: (symbol: string, context?: ResearchContext) => void;
  onOpenHoldingDetail?: (symbol: string, holdingData?: any) => void;
  onUploadCSV?: () => void;
  // 2026-05-17 — passed through from AppLayout so the new-user
  // WelcomeCard can trigger the same SlideOver/broker-connect flows
  // the TopNav already exposes. Optional so existing callers don't
  // break; when unset the WelcomeCard's "Set goal" / "Connect" CTAs
  // hash-navigate as a fallback.
  onSetGoal?: () => void;
  onConnectBroker?: () => void;
  // 2026-05-19 — Portfolio is now the unified diagnostic surface. The
  // ActionsPanel data feed that AnalysisTerminal used to populate
  // (positions / totalValue / attentionItems / missingSectors) now
  // flows through Portfolio. We thread the callback to the embedded
  // <AnalysisTerminal embedded /> so the contract stays the same.
  onAnalysisDataReady?: (data: { positions: any[]; totalValue: number; attentionItems: any[]; missingSectors: string[] }) => void;
  onOpenTaxCostMap?: () => void;
};

type SortKey = "weight" | "pnl" | "dayChange" | "value" | "symbol" | "qty";
type SortDir = "asc" | "desc";
// 2026-05-19 — Portfolio + Analysis merged; the jump-bar covers the
// full diagnostic flow. "exposure" / "risk" / "findings" resolve to
// divs rendered by <AnalysisTerminal embedded /> (by id, not ref) so
// we don't need refs for them here.
type SectionId =
  | "overview"
  | "health"
  | "exposure"
  | "risk"
  | "findings"
  | "holdings";
type HoldingsView = "all" | "day";

// 2026-05-17 — detect the auto-loaded sample portfolio by content. The
// `sampleActive` localStorage flag is per-browser, so a user logging in
// on a 2nd device sees the same server-side rows but no flag → wrongly
// counted as a real portfolio. Symbol-set match is cross-device-safe.
const SAMPLE_PORTFOLIO_SYMBOLS = ["AAPL", "MSFT", "GOOGL", "NVDA", "AMZN", "TSLA", "JPM"];
function isSampleHoldings(holdings: { symbol: string }[]): boolean {
  if (!holdings || holdings.length !== SAMPLE_PORTFOLIO_SYMBOLS.length) return false;
  const symSet = new Set(holdings.map((h) => (h?.symbol || "").toUpperCase()));
  return SAMPLE_PORTFOLIO_SYMBOLS.every((s) => symSet.has(s));
}

function portfolioPositionItems(value: any): any[] {
  return Array.isArray(value?.items) ? value.items : Array.isArray(value?.positions) ? value.positions : [];
}

function holdingsFromPositions(items: any[]): EnrichedHolding[] {
  const total = items.reduce((sum, p) => sum + Number(p?.mkt_value || 0), 0);
  return items
    .filter((p) => p?.symbol)
    .map((p) => ({
      symbol: String(p.symbol).toUpperCase(),
      qty: p.qty ?? null,
      avg_cost: p.avg_cost ?? null,
      mkt_price: p.mkt_price ?? p.price ?? null,
      price: p.price ?? p.mkt_price ?? null,
      mkt_value: p.mkt_value ?? null,
      current_weight: p.current_weight ?? (total > 0 && p.mkt_value != null ? (Number(p.mkt_value) / total) * 100 : null),
      day_change_pct: p.day_change_pct ?? null,
      covered: false,
    }));
}

function mergePositionOverlay(enriched: EnrichedHolding[], posItems: any[]): EnrichedHolding[] {
  if (!posItems.length) return enriched;
  const posMap = new Map<string, any>();
  for (const p of posItems) {
    if (p.symbol) posMap.set(String(p.symbol).toUpperCase(), p);
  }
  return enriched.map((h) => {
    const pos = posMap.get(h.symbol?.toUpperCase());
    if (!pos) return h;
    return {
      ...h,
      day_change_pct: pos.day_change_pct ?? h.day_change_pct ?? null,
      price: pos.price ?? pos.mkt_price ?? h.price ?? h.mkt_price ?? null,
      avg_cost: h.avg_cost ?? pos.avg_cost ?? null,
      mkt_value: h.mkt_value ?? pos.mkt_value ?? null,
      mkt_price: h.mkt_price ?? pos.mkt_price ?? pos.price ?? null,
    };
  });
}

function compactMoney(v: number | null | undefined): string {
  const n = Number(v || 0);
  if (!Number.isFinite(n) || n <= 0) return "$0";
  if (n >= 1_000_000) return `$${(n / 1_000_000).toFixed(n >= 10_000_000 ? 0 : 1)}M`;
  if (n >= 1_000) return `$${(n / 1_000).toFixed(n >= 100_000 ? 0 : 1)}k`;
  return `$${n.toFixed(0)}`;
}

function pct(v: number | null | undefined, digits = 1): string {
  const n = Number(v);
  return Number.isFinite(n) ? `${n.toFixed(digits)}%` : "—";
}

function holdingWeightPct(h: EnrichedHolding | undefined, totalValue: number): number {
  if (!h) return 0;
  const direct = Number(h.current_weight);
  if (Number.isFinite(direct) && direct > 0) return direct;
  const value = Number(h.mkt_value);
  return totalValue > 0 && Number.isFinite(value) ? (value / totalValue) * 100 : 0;
}

function topHolding(holdings: EnrichedHolding[], totalValue: number): EnrichedHolding | undefined {
  return [...holdings].sort((a, b) => holdingWeightPct(b, totalValue) - holdingWeightPct(a, totalValue))[0];
}

function topEffectiveExposure(holdings: EnrichedHolding[], totalValue: number, concentration: any) {
  const lookThrough = concentration?.look_through || {};
  const effectiveTop = Array.isArray(lookThrough?.effective_top_holdings) ? lookThrough.effective_top_holdings[0] : null;
  if (effectiveTop?.symbol && Number.isFinite(Number(effectiveTop.weight_pct))) {
    return {
      symbol: String(effectiveTop.symbol).toUpperCase(),
      weight: Number(effectiveTop.weight_pct),
      basis: "effective exposure",
    };
  }
  const maxSingle = concentration?.max_single;
  if (maxSingle?.symbol && Number.isFinite(Number(maxSingle.weight))) {
    const rawWeight = Number(maxSingle.weight);
    return {
      symbol: String(maxSingle.symbol).toUpperCase(),
      weight: rawWeight > 1 ? rawWeight : rawWeight * 100,
      basis: "largest holding",
    };
  }
  const top = topHolding(holdings, totalValue);
  return top
    ? { symbol: top.symbol, weight: holdingWeightPct(top, totalValue), basis: "direct holding" }
    : null;
}

function PortfolioDecisionHeader({
  holdings,
  totalValue,
  concentration,
  taxSplitBySymbol,
  isDemo,
  onOpenResearch,
  onAsk,
  onOpenTaxCostMap,
}: {
  holdings: EnrichedHolding[];
  totalValue: number;
  concentration?: any;
  taxSplitBySymbol?: Record<string, { st: number; lt: number }>;
  isDemo: boolean;
  onOpenResearch: Props["onOpenResearch"];
  onAsk: (prompt: string) => void;
  onOpenTaxCostMap?: () => void;
}) {
  const top = topHolding(holdings, totalValue);
  const exposure = topEffectiveExposure(holdings, totalValue, concentration);
  const bySymbol = new Map(holdings.map((h) => [(h.symbol || "").toUpperCase(), h]));
  const aiSymbols = ["NVDA", "TSM", "AVGO", "MSFT", "GOOGL", "META", "AMZN"];
  const aiWeight = aiSymbols.reduce((sum, sym) => sum + Number(bySymbol.get(sym)?.current_weight || 0), 0);
  const focusHolding = (isDemo ? bySymbol.get("NVDA") : undefined)
    || (exposure?.symbol ? bySymbol.get(exposure.symbol) : undefined)
    || top;
  const focusSymbol = focusHolding?.symbol || exposure?.symbol;
  const exposureMatchesFocus = Boolean(exposure && exposure.symbol === focusSymbol);
  const focusWeight = exposureMatchesFocus && exposure ? exposure.weight : holdingWeightPct(focusHolding, totalValue);
  const topWeight = holdingWeightPct(top, totalValue);
  const demoFeaturedRead = Boolean(isDemo && focusSymbol && top?.symbol && focusSymbol !== top.symbol);
  const taxSplit = focusSymbol ? taxSplitBySymbol?.[focusSymbol] : undefined;
  const hasTaxLots = Boolean(taxSplit && (taxSplit.st !== 0 || taxSplit.lt !== 0));
  const focusBasis = exposureMatchesFocus && exposure ? exposure.basis : "direct holding";
  useEffect(() => {
    if (!top || !focusSymbol) return;
    try {
      trackEvent("portfolio_decision_header_viewed", {
        mode: isDemo ? "demo" : "real",
        holdings: holdings.length,
        total_value: Math.round(totalValue || 0),
        largest_symbol: top.symbol,
        largest_weight_pct: topWeight,
        focus_symbol: focusSymbol,
        focus_weight_pct: focusWeight,
        ai_infrastructure_weight_pct: Number(aiWeight || 0),
      });
    } catch { /* ignore analytics failures */ }
  }, [holdings.length, totalValue, top?.symbol, topWeight, focusSymbol, focusWeight, aiWeight, isDemo]);
  if (!top || !focusSymbol) return null;
  const openRead = () => {
    try {
      trackEvent("portfolio_decision_header_open_read", {
        mode: isDemo ? "demo" : "real",
        symbol: focusSymbol,
        weight_pct: focusWeight,
        source: isDemo ? "portfolio_first_demo" : "portfolio_first",
      });
    } catch { /* ignore analytics failures */ }
    onOpenResearch(focusSymbol, {
      source: "holding",
      channel: isDemo ? "demo_decision_header" : "portfolio_decision_header",
      channel_reason: isDemo
        ? "Featured live read in the sample portfolio"
        : "Largest portfolio exposure",
      qty: focusHolding?.qty ?? undefined,
      avg_cost: focusHolding?.avg_cost ?? undefined,
      mkt_value: focusHolding?.mkt_value ?? undefined,
      unrealized_pnl: focusHolding?.unrealized_pnl ?? undefined,
      weight_pct: focusWeight,
      portfolio_tags: [isDemo ? "demo" : "real", "concentration", "tax-cost-map"],
    });
  };
  const openTaxCostMap = () => {
    try {
      trackEvent("portfolio_decision_header_open_tax_cost_map", {
        mode: isDemo ? "demo" : "real",
        source: isDemo ? "portfolio_first_demo" : "portfolio_first",
        largest_symbol: top.symbol,
        largest_weight_pct: topWeight,
        focus_symbol: focusSymbol,
        focus_weight_pct: focusWeight,
      });
    } catch { /* ignore analytics failures */ }
    if (top?.symbol) {
      void preloadTaxCostMap({ symbol: top.symbol });
    }
    if (onOpenTaxCostMap) {
      onOpenTaxCostMap();
      return;
    }
    requestTaxCostMapFocus();
    window.location.hash = TAX_COST_MAP_HASH;
  };
  const askPrompt = isDemo
    ? "What is the first decision this demo portfolio should inspect, and why?"
    : `What is the first decision my portfolio should inspect, starting with ${focusSymbol} at ${pct(focusWeight)}?`;
  const effectivePhrase = focusBasis === "effective exposure" ? "effective exposure" : "position";
  const realText = focusWeight >= 20
    ? `${focusSymbol} is your largest ${effectivePhrase} at ${pct(focusWeight)}. Dawo starts from that exposure, opens the ticker read to show what the price assumes, and keeps the tax-cost map in view before you decide whether to change the position.`
    : `${focusSymbol} is the first position to inspect because it can move the portfolio the most. Dawo links the holding to the sourced read, then to the tax-cost map if you choose to test a change.`;

  return (
    <section className="portfolioDecisionHeader" aria-label={isDemo ? "Demo portfolio decision path" : "Portfolio decision path"}>
      <div className="portfolioDecisionCopy">
        <h2 className="portfolioDecisionTitle rd-display">
          {isDemo
            ? "Start with the portfolio, then drill into the name that matters."
            : `Start with ${focusSymbol}, then decide with the math in front of you.`}
        </h2>
        <p className="portfolioDecisionText">
          {isDemo
            ? "This sample portfolio is concentrated in AI infrastructure. Dawo starts from exposure, then shows what the key ticker price assumes, what evidence supports each driver, and what a tax-aware cost map would show."
            : realText}
        </p>
        <div className="portfolioDecisionActions">
          <button type="button" className="portfolioDecisionPrimary" onClick={openRead}>
            Open {focusSymbol} read
          </button>
          <button type="button" className="portfolioDecisionSecondary" onClick={openTaxCostMap}>
            See tax-cost map
          </button>
          <button type="button" className="portfolioDecisionSecondary" onClick={() => {
            try { trackEvent("portfolio_decision_header_ask", { mode: isDemo ? "demo" : "real", source: isDemo ? "portfolio_first_demo" : "portfolio_first", focus_symbol: focusSymbol }); } catch { /* ignore analytics failures */ }
            onAsk(askPrompt);
          }}>
            Ask Dawo
          </button>
        </div>
      </div>
      <div className="portfolioDecisionFacts" aria-label={isDemo ? "Demo portfolio facts" : "Portfolio decision facts"}>
        <div className="portfolioDecisionFact">
          <span>Portfolio</span>
          <strong className="rd-num">{compactMoney(totalValue)}</strong>
          <em>{holdings.length} positions</em>
        </div>
        <div className="portfolioDecisionFact portfolioDecisionFactWarn">
          <span>{exposure?.basis === "effective exposure" && exposure.symbol === top.symbol ? "Top effective exposure" : "Largest position"}</span>
          <strong>{top.symbol} <b className="rd-num">{pct(topWeight)}</b></strong>
          <em>{compactMoney(top.mkt_value)}</em>
        </div>
        <div className="portfolioDecisionFact">
          <span>{demoFeaturedRead ? "Featured read" : isDemo ? "AI infrastructure lens" : "Tax-cost map"}</span>
          <strong className="rd-num">{demoFeaturedRead ? `${focusSymbol} ${pct(focusWeight)}` : isDemo ? pct(aiWeight) : hasTaxLots ? "Ready" : "Check lots"}</strong>
          <em>
            {demoFeaturedRead
              ? `AI lens: ${pct(aiWeight)} in ${aiSymbols.filter((s) => bySymbol.has(s)).slice(0, 5).join(", ")}`
              : isDemo
              ? `direct holdings in ${aiSymbols.filter((s) => bySymbol.has(s)).slice(0, 5).join(", ")}`
              : hasTaxLots ? "short/long-term lots are available" : "uses transactions when available"}
          </em>
        </div>
      </div>
    </section>
  );
}

function PortfolioDailyBriefPreview({
  isDemo,
  holdingsCount,
  onAsk,
}: {
  isDemo: boolean;
  holdingsCount: number;
  onAsk: (prompt: string) => void;
}) {
  const [brief, setBrief] = useState<MorningBrief | null>(null);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    let alive = true;
    fetchMorningBrief()
      .then((next) => {
        if (alive) setBrief(next);
      })
      .catch(() => {
        if (alive) setBrief(null);
      })
      .finally(() => {
        if (alive) setLoaded(true);
      });
    return () => {
      alive = false;
    };
  }, []);

  if (!loaded) return null;

  const hasPortfolioBrief = Boolean(brief?.ok && !brief.empty && !brief.skipped && !brief.market_only);
  const fallbackHeadline = holdingsCount > 0
    ? isDemo
      ? "The sample portfolio brief is ready to inspect."
      : "Today's portfolio brief is preparing from your latest holdings."
    : "Your daily brief appears after you add holdings.";
  const recap = hasPortfolioBrief ? brief?.portfolio_recap : null;
  const mover = Array.isArray(recap?.top_movers) ? recap.top_movers[0] : null;
  const thesis = hasPortfolioBrief ? brief?.thesis_dashboard : null;
  const atRisk = Array.isArray(thesis)
    ? thesis.filter((t) => t.status === "threatened" || t.status === "watch").length
    : 0;
  const headline = hasPortfolioBrief
    ? (brief?.narrative?.headline || "").trim()
      || (atRisk
        ? `${atRisk} ${atRisk === 1 ? "holding needs" : "holdings need"} a closer look.`
        : "Nothing major needs your attention right now.")
    : fallbackHeadline;
  const dayChangePct = typeof recap?.day_change_pct === "number" ? recap.day_change_pct : null;
  const pulse = hasPortfolioBrief ? (brief?.pulse || "steady") : "steady";
  const pulseLabel = pulse === "attention" ? "Needs review" : pulse === "strong" ? "Constructive" : "Steady";
  const openBrief = () => {
    try {
      trackEvent("portfolio_daily_brief_opened", {
        mode: isDemo ? "demo" : "real",
        pulse,
        at_risk: atRisk,
        has_mover: Boolean(mover?.symbol),
      });
    } catch { /* ignore analytics failures */ }
    window.location.hash = "updates";
  };
  const askBrief = () => {
    try {
      trackEvent("portfolio_daily_brief_ask", {
        mode: isDemo ? "demo" : "real",
        pulse,
        at_risk: atRisk,
      });
    } catch { /* ignore analytics failures */ }
    onAsk("Summarize my daily brief. What changed, what matters, and what should I inspect first?");
  };

  return (
    <section className="portfolioDailyBriefPreview" aria-label="Daily brief preview">
      <div className="portfolioDailyBriefMain">
        <div className="portfolioDailyBriefKicker">
          <span className={`portfolioDailyBriefDot portfolioDailyBriefDot-${pulse}`} />
          <span>Daily brief</span>
          {isDemo && <em>sample portfolio</em>}
        </div>
        <div className="portfolioDailyBriefHeadline rd-display">{headline}</div>
        <div className="portfolioDailyBriefMeta">
          {!hasPortfolioBrief && holdingsCount > 0 && (
            <span>{holdingsCount} holdings</span>
          )}
          {dayChangePct != null && (
            <span className="rd-num">{dayChangePct >= 0 ? "+" : ""}{dayChangePct.toFixed(1)}% portfolio</span>
          )}
          {mover?.symbol && (
            <span>
              <b className="rd-display">{mover.symbol}</b>
              {typeof mover.change_pct === "number" && (
                <> <span className="rd-num">{mover.change_pct >= 0 ? "+" : ""}{mover.change_pct.toFixed(1)}%</span></>
              )}
            </span>
          )}
          <span>{atRisk ? `${atRisk} to review` : pulseLabel}</span>
        </div>
      </div>
      <div className="portfolioDailyBriefActions">
        <button type="button" className="portfolioDailyBriefPrimary" onClick={openBrief}>
          Open brief
        </button>
        <button type="button" className="portfolioDailyBriefSecondary" onClick={askBrief}>
          Ask Dawo
        </button>
      </div>
    </section>
  );
}

// Plain words for what each section shows. "Overview" said nothing about a
// block that is mostly the performance chart; "Exposure" is a term this
// customer has heard without necessarily knowing, and "Breakdown" is the same
// idea in a word nobody has to be taught.
// FINDINGS LEADS (2026-08-31). The screen opened on a wall of quant readouts —
// Sharpe, Sortino, beta, alpha, drawdown — with no "so what". Those are what a
// professional interprets and a self-directed investor stares at, and nothing
// among them can become a decision. What can is a finding: a sentence with a
// size. So the findings come first and the metrics follow as the evidence
// behind them. Nothing is deleted; the order changes.
const SECTIONS: { id: SectionId; label: string }[] = [
  // The menu follows the order the sections render in: the performance
  // block, health, then the holdings (2026-09-07: the coverage table, which
  // of these have you decided about), then the findings and the diagnostics
  // behind them.
  { id: "overview", label: "What changed" },
  { id: "health", label: "What matters" },
  { id: "holdings", label: "Holdings & reads" },
  { id: "findings", label: "Open questions" },
  { id: "exposure", label: "Exposure map" },
  { id: "risk", label: "Stress & risk" },
];

export function PortfolioScreen({ onOpenResearch, onOpenHoldingDetail, onUploadCSV, onSetGoal, onConnectBroker, onAnalysisDataReady, onOpenTaxCostMap, holdingsOnly }: Props & { holdingsOnly?: boolean }) {
  const { planTier, isDemoSession } = useAuth();
  const { sendMessage: _chatSend, toggleChatDrawer } = useChat();
  const { isHighlighted: panelHighlighted } = usePanelCommand();
  const {
    preferences,
    pinHealthMetric,
    clearHealthMetricPin,
    selectDecisionCandidate,
    pinDecisionCandidate,
    unpinDecisionCandidate,
    hideDecisionCandidate,
    showAllDecisionCandidates,
  } = useWorkspacePreferences();
  const askDawo = useCallback((prompt: string) => {
    toggleChatDrawer();
    _chatSend(prompt, { screen: "portfolio" });
  }, [_chatSend, toggleChatDrawer]);
  const [metrics, setMetrics] = useState<any>(null);
  const [holdings, setHoldings] = useState<EnrichedHolding[]>([]);
  const [risk, setRisk] = useState<any>(null);
  const [factors, setFactors] = useState<any>(null);
  const [xray, setXray] = useState<any>(null);
  const [perfData, setPerfData] = useState<any>(null);
  // 2026-05-19 — Window-shared perfData. PerformanceChart fires
  // onPerfDataLoaded after each fetch (initial + window change). We
  // prefer this over `perfData` (which only fetches at window="year")
  // so the metric tiles in PerformanceSection reflect whatever window
  // the user picked. Falls back to `perfData` on first paint before
  // the chart's first load resolves.
  const [livePerfData, setLivePerfData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [metricsReady, setMetricsReady] = useState(false);
  const [sortKey, setSortKey] = useState<SortKey>("weight");
  const [expandedRow, setExpandedRow] = useState<string | null>(null);
  const [sortDir, setSortDir] = useState<SortDir>("desc");
  const [searchQuery, setSearchQuery] = useState("");
  const [activeSection, setActiveSection] = useState<SectionId>("overview");
  const [holdingsView, setHoldingsView] = useState<HoldingsView>("all");

  // Add position form + CSV import + account filter
  const [showAddForm, setShowAddForm] = useState(false);
  const [showCsvImport, setShowCsvImport] = useState(false);
  const [showManualCheck, setShowManualCheck] = useState(false);
  const [demoHandoff, setDemoHandoff] = useState<DemoHandoff | null>(null);
  const [loadingSample, setLoadingSample] = useState(false);
  const [sampleError, setSampleError] = useState<string | null>(null);
  // 2026-05-17 — user-scope the sample-portfolio flags so a user who
  // deletes their account and creates a new one on the same browser
  // doesn't inherit the stale "auto-load already done" flag.
  const [userId, setUserId] = useState<string | null>(null);
  // 2026-05-17 — track whether the current holdings came from the auto-loaded
  // sample so we can render a "Sample portfolio — replace with yours" banner
  // above the holdings view until the user imports real data.
  //
  // CRITICAL: initialize to `false` on BOTH server and client. Reading
  // localStorage in the useState initializer caused an SSR/client
  // hydration mismatch (server rendered false, client rendered true if
  // the flag was set) → Next.js threw → error boundary surfaced
  // "Something went wrong". Sync from localStorage in a useEffect
  // instead — runs only after hydration.
  const [sampleActive, setSampleActive] = useState<boolean>(false);
  const [accounts, setAccounts] = useState<string[]>([]);
  const [accountTypeMap, setAccountTypeMap] = useState<Record<string, string>>({});
  const [accountNameMap, setAccountNameMap] = useState<Record<string, string>>({});
  const [selectedAccount, _setSelectedAccount] = useState<string | null>(null);
  const setSelectedAccount = useCallback((acct: string | null) => {
    _setSelectedAccount(acct);
    // Share with Dawo chat so advisor has account context
    if (typeof window !== "undefined") {
      if (acct) localStorage.setItem("dawo_selected_account", acct);
      else localStorage.removeItem("dawo_selected_account");
    }
  }, []);
  const [showAccountCreate, setShowAccountCreate] = useState(false);
  const [accountSummaries, setAccountSummaries] = useState<AccountSummary[]>([]);
  const isPro = planTier === "pro" || planTier === "investor" || planTier === "advisor";
  const [addSymbol, setAddSymbol] = useState("");
  const [addQty, setAddQty] = useState("");
  const [addCost, setAddCost] = useState("");
  // Inline edit/delete state
  const [editingSymbol, setEditingSymbol] = useState<string | null>(null);
  const [editQty, setEditQty] = useState("");
  const [editCost, setEditCost] = useState("");
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);
  const [dataWarming, setDataWarming] = useState(false);
  const [addingSaving, setAddingSaving] = useState(false);
  // Bulk edit state
  const [bulkEditMode, setBulkEditMode] = useState(false);
  const [bulkEdits, setBulkEdits] = useState<Record<string, { qty: string; avgCost: string }>>({});
  const [bulkSaving, setBulkSaving] = useState(false);
  // Toast notification
  const [toastMsg, setToastMsg] = useState<string | null>(null);
  const [taxSplitBySymbol, setTaxSplitBySymbol] = useState<Record<string, { st: number; lt: number }>>({});
  const toastTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    if (!isDemoSession) setDemoHandoff(readDemoHandoff());
  }, [isDemoSession]);

  const dismissDemoHandoff = useCallback(() => {
    clearDemoHandoff();
    setDemoHandoff(null);
  }, []);

  const demoHandoffNotice = !holdingsOnly && !isDemoSession && demoHandoff ? (
    <section className="portfolioDemoHandoff" aria-label="Continue from demo">
      <div>
        <strong>Now make the decision yours.</strong>
        <span>
          {demoHandoff.decision?.symbol
            ? `You were examining ${demoHandoff.decision.symbol}${demoHandoff.decision.targetWeight != null ? ` at a ${(demoHandoff.decision.targetWeight * 100).toFixed(0)}% target` : ""}. Add your holdings to rebuild that question with your exposure, tax lots, and research.`
            : "The demo showed the workflow. Add your holdings to rebuild the exposure, research, tax cost, and watch conditions with your data."}
        </span>
      </div>
      <div className="portfolioDemoHandoffActions">
        <button type="button" onClick={() => setShowCsvImport(true)}>Import holdings</button>
        <button type="button" className="portfolioDemoHandoffDismiss" onClick={dismissDemoHandoff} aria-label="Dismiss demo handoff">Dismiss</button>
      </div>
    </section>
  ) : null;

  // ── Conviction surface (ACC / wedge — Batch 1) ──────────────────────────
  // Flag-gated (redesign): when off, none of the conviction UI mounts and the
  // page renders byte-identical to before. The per-holding lens REPORTS status
  // (your view / open question / no view yet) — it is a calm STATUS surface,
  // never an action queue or a nag. The user authors the conviction; Dawo
  // supplies evidence + keeps the record. Research, not advice.
  const rd = useRedesign();
  // symbol → lens status. "authored" wins, then "revisit" (firing), then
  // "open" (a surfaced open question), else "none" (calm, not a nag).
  type ConvictionStatus = "authored" | "revisit" | "open" | "none";
  const [convictionBySymbol, setConvictionBySymbol] = useState<Record<string, { status: ConvictionStatus; action?: string }>>({});
  // Which row's inline "Record your view" capture form is open (row-expand).
  const [captureOpenSymbol, setCaptureOpenSymbol] = useState<string | null>(null);
  // The set of held symbols drives the per-symbol examined-conviction fetch.
  // Memoized to a stable comma-key so the effect only re-runs when the actual
  // symbol set changes (not on every metric/price re-render).
  const heldSymbolsKey = useMemo(
    () => Array.from(new Set(holdings.map((h) => (h.symbol || "").toUpperCase()).filter(Boolean))).sort().join(","),
    [holdings],
  );

  // Section refs for scroll-to and the active-section tracker. After the
  // 2026-05-19 Portfolio+Analysis merge, the embedded AnalysisTerminal
  // owns the divs for performance/exposure/risk/findings — we look
  // those up by `document.getElementById(id)` since AnalysisTerminal
  // attaches its own internal refs.
  const overviewRef = useRef<HTMLElement>(null);
  const healthRef = useRef<HTMLElement>(null);
  const holdingsRef = useRef<HTMLElement>(null);
  const coverageRef = useRef<HTMLElement | null>(null);   // the holdings coverage table on the tab
  const stickyHeaderRef = useRef<HTMLDivElement>(null);
  // Root of THIS PortfolioScreen instance. PortfolioScreen is mounted in
  // multiple AppLayout containers (desktop + a display:none mobile zone), so
  // section lookups must be scoped here — a global document.getElementById can
  // resolve to a hidden instance's #exposure/#risk/#findings and the scroll
  // would silently no-op.
  const rootRef = useRef<HTMLDivElement>(null);
  // Mobile: the section tabs share one row with the title and scroll
  // horizontally, so keep the scroll-spy active tab in view.
  const sectionTabsRef = useRef<HTMLDivElement>(null);
  const scrollToSection = (id: SectionId) => {
    // Overview/Health/Holdings have local refs; Exposure/Risk/Findings are
    // rendered by the embedded <AnalysisTerminal> and resolve by id only once
    // it has finished its own data load. The previous hand-rolled
    // findScrollParent + scrollTo assumed a specific scroll container, which the
    // left-rail relayout changed — so those three tabs silently no-op'd. Use
    // native scrollIntoView (the browser finds the real scrollable ancestor
    // itself) and offset the landing via CSS scroll-margin-top. Retry briefly so
    // a click during the embedded sections' load still lands once they mount.
    const ownedRefs: Partial<Record<SectionId, React.RefObject<HTMLElement | null>>> = {
      overview: overviewRef,
      health: healthRef,
      holdings: holdingsOnly ? holdingsRef : coverageRef,   // the visible one: the coverage table on the tab, the editing table in Positions
    };
    let attempts = 0;
    const go = () => {
      // Scope the id lookup to THIS instance's root (not global) so we never
      // target a hidden duplicate. Retry briefly while the embedded
      // <AnalysisTerminal> sections mount.
      const el: HTMLElement | null =
        ownedRefs[id]?.current ??
        (rootRef.current?.querySelector<HTMLElement>(`#${id}`) ?? null);
      if (!el) {
        if (attempts++ < 20) requestAnimationFrame(go);
        return;
      }
      el.scrollIntoView({ behavior: "smooth", block: "start" });
    };
    go();
  };

  // Resolve userId from supabase session — used to namespace the
  // sample-portfolio + welcome-card localStorage flags so a user who
  // deleted their account and signed up fresh on the same browser
  // gets a clean onboarding (rather than inheriting the previous
  // user's "auto-load already done" flag).
  useEffect(() => {
    let cancelled = false;
    supabase.auth.getSession().then(({ data }) => {
      const uid = data?.session?.user?.id;
      if (!cancelled && uid) setUserId(uid);
    }).catch(() => {});
    return () => { cancelled = true; };
  }, []);

  // Active-section tracking. Mixed source: Portfolio owns refs for
  // overview/health/holdings; embedded AnalysisTerminal contributes
  // findings/exposure/risk via scoped id lookups.
  useEffect(() => {
    const q = (sel: string) => rootRef.current?.querySelector<HTMLElement>(sel) ?? null;
    const sectionEls = (): { id: SectionId; el: HTMLElement | null }[] => [
      { id: "overview", el: overviewRef.current },
      { id: "health", el: healthRef.current },
      { id: "holdings", el: coverageRef.current ?? holdingsRef.current },
      { id: "findings", el: q("#findings") },
      { id: "exposure", el: q("#exposure") },
      { id: "risk", el: q("#risk") },
    ];
    const getScrollParents = (el: HTMLElement | null): HTMLElement[] => {
      const parents: HTMLElement[] = [];
      let p = el?.parentElement ?? null;
      while (p) {
        const style = getComputedStyle(p);
        if (/(auto|scroll|overlay)/.test(style.overflowY)) parents.push(p);
        p = p.parentElement;
      }
      return parents;
    };
    let raf = 0;
    const updateActiveSection = () => {
      raf = 0;
      const stickyBottom = stickyHeaderRef.current?.getBoundingClientRect().bottom ?? 0;
      const offset = Math.max(88, stickyBottom + 10);
      const entries = sectionEls();
      let active: SectionId = "overview";
      for (let i = entries.length - 1; i >= 0; i--) {
        const el = entries[i].el;
        if (el && el.offsetParent !== null && el.getBoundingClientRect().height > 0) {
          if (el.getBoundingClientRect().top <= offset) {
            active = entries[i].id;
            break;
          }
        }
      }
      setActiveSection(active);
    };
    const scheduleActiveSectionUpdate = () => {
      if (raf || typeof window === "undefined") return;
      raf = window.requestAnimationFrame(updateActiveSection);
    };
    const scrollParents = getScrollParents(rootRef.current);
    scrollParents.forEach((el) => el.addEventListener("scroll", scheduleActiveSectionUpdate, { passive: true }));
    window.addEventListener("scroll", scheduleActiveSectionUpdate, { passive: true, capture: true });
    window.addEventListener("resize", scheduleActiveSectionUpdate, { passive: true });
    const observer = rootRef.current ? new MutationObserver(scheduleActiveSectionUpdate) : null;
    observer?.observe(rootRef.current!, { childList: true, subtree: true });
    scheduleActiveSectionUpdate();
    return () => {
      if (raf) window.cancelAnimationFrame(raf);
      observer?.disconnect();
      scrollParents.forEach((el) => el.removeEventListener("scroll", scheduleActiveSectionUpdate));
      window.removeEventListener("scroll", scheduleActiveSectionUpdate, { capture: true } as EventListenerOptions);
      window.removeEventListener("resize", scheduleActiveSectionUpdate);
    };
  }, [loading]);

  // Keep the scroll-spy active tab centered in the horizontally-scrollable
  // mobile tab strip so the user always sees which section they're in.
  useEffect(() => {
    const nav = sectionTabsRef.current;
    if (!nav) return;
    // `.sectionNavItemActive` since the jump bar became the shared SectionNav.
    // The old selector was `.portfolioSectionTabActive`, which stopped matching
    // anything the moment the markup changed — leaving the strip silently
    // failing to centre the active section on mobile, with nothing to notice.
    const active = nav.querySelector<HTMLElement>(".sectionNavItemActive");
    if (!active) return;
    // The scroll container is now the ScrollHint wrapper (the nav's parent),
    // not the nav itself — scroll THAT so the active pill stays centered.
    const scroller = (nav.parentElement as HTMLElement | null) ?? nav;
    const target = active.offsetLeft - scroller.clientWidth / 2 + active.clientWidth / 2;
    scroller.scrollTo({ left: Math.max(0, target), behavior: "smooth" });
  }, [activeSection]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setDataWarming(false);
    const acct = selectedAccount || undefined;
    (async () => {
      try {
        // Fetch accounts list (non-blocking, only on first load)
        if (!selectedAccount) {
          import("@/lib/client").then(({ portfolioAccounts }) =>
            portfolioAccounts().then(r => {
              const raw = r?.accounts || [];
              if (!cancelled) {
                setAccounts(raw.map((a: any) => typeof a === "string" ? a : a.account_id).filter(Boolean));
                const typeMap: Record<string, string> = {};
                const nameMap: Record<string, string> = {};
                for (const a of raw) {
                  if (a && typeof a === "object" && a.account_id) {
                    typeMap[a.account_id] = a.account_type || "taxable";
                    if (a.client_name) nameMap[a.account_id] = a.client_name;
                  }
                }
                setAccountTypeMap(typeMap);
                setAccountNameMap(nameMap);
                // Store full account summaries for AccountCards
                const summaries: AccountSummary[] = raw
                  .filter((a: any) => a && typeof a === "object" && a.account_id)
                  .map((a: any) => ({
                    account_id: a.account_id,
                    client_name: a.client_name,
                    account_type: a.account_type || "taxable",
                    tax_classification: a.tax_classification,
                  }));
                setAccountSummaries(summaries);
              }
            }).catch(() => {})
          );
        }

        // Non-blocking: load tax lot split for ST/LT display (Pro only)
        if (isPro) {
          getTaxUnrealized().then(r => {
            if (cancelled || !r?.positions) return;
            const bySymbol: Record<string, { st: number; lt: number }> = {};
            for (const lot of r.positions) {
              const sym = lot.symbol;
              if (!bySymbol[sym]) bySymbol[sym] = { st: 0, lt: 0 };
              if (lot.term === "short") bySymbol[sym].st += lot.total_gain;
              else bySymbol[sym].lt += lot.total_gain;
            }
            setTaxSplitBySymbol(bySymbol);
          }).catch(() => {});
        }

        const metricsPromise = portfolioMetrics(undefined, acct);
        const enrichedPromise = portfolioEnrichedHoldings(acct);
        const positionsPromise = portfolioPositions(acct);
        const secondaryPromise = Promise.allSettled([
          portfolioRiskAnalytics(acct).catch(() => null),
          portfolioFactorExposure(acct).catch(() => null),
          portfolioXray(acct).catch(() => null),
          portfolioPerformance("year").catch(() => null),
        ]);

        const coreResults = await Promise.allSettled([
          metricsPromise,
          enrichedPromise,
        ]);
        if (cancelled) return;
        if (coreResults[0].status === "fulfilled") setMetrics(coreResults[0].value);
        setMetricsReady(true);

        // Merge enriched holdings with positions day_change data. The positions
        // endpoint returns `positions`; older UI code only looked for `items`,
        // leaving the page blank when the deeper coverage call timed out.
        let enriched: EnrichedHolding[] = [];
        if (coreResults[1].status === "fulfilled") {
          enriched = coreResults[1].value?.holdings || coreResults[1].value || [];
        }
        setHoldings(enriched);
        if (enriched.length > 0) setLoading(false);

        positionsPromise
          .then((value) => {
            if (cancelled) return;
            const posItems = portfolioPositionItems(value);
            if (posItems.length > 0) {
              setHoldings((prev) => {
                const base = prev.length > 0 ? prev : holdingsFromPositions(posItems);
                return mergePositionOverlay(base, posItems);
              });
            }
            setLoading(false);
          })
          .catch(() => {
            if (!cancelled) setLoading(false);
          });

        if (enriched.length === 0) {
          window.setTimeout(() => {
            if (!cancelled) setLoading(false);
          }, 8000);
        }

        secondaryPromise.then(results => {
          if (cancelled) return;

          if (results[0].status === "fulfilled" && results[0].value) setRisk(results[0].value);
          if (results[1].status === "fulfilled" && results[1].value) setFactors(results[1].value);
          if (results[3].status === "fulfilled" && results[3].value) setPerfData(results[3].value);

          // Determine if we need background retries.
          // Trigger when:
          //   (a) backend explicitly signals data_warming (sector_weights
          //       missing or all "Unknown" — see /portfolio/xray route)
          //   (b) xray call failed entirely (null result)
          //   (c) we have positions but no signals AND no sector data —
          //       i.e. signals haven't propagated for the seeded portfolio
          // Avoids the previous fragile heuristic that triggered whenever
          // pe/roe/div_yield were ALL falsy, which false-positives for any
          // portfolio of zero-yield positions and held the warming banner
          // for the full 59s retry window.
          const needsWarmup = results[2].status === "fulfilled" && (results[2].value as any)?.data_warming;
          const factorsMissing = !(results[1].status === "fulfilled" && (results[1].value as any)?.tilts_json);
          const perfMissing = !(results[3].status === "fulfilled" && results[3].value);

          if (results[2].status === "fulfilled" && results[2].value) {
            setXray(results[2].value?.xray || results[2].value);
          }

          const xrayVal: any = results[2].status === "fulfilled" ? (results[2].value?.xray || results[2].value) : null;
          const xrayMissing = !xrayVal;
          const haveSignals =
            Number.isFinite(xrayVal?.valuation?.pe) ||
            Number.isFinite(xrayVal?.quality?.roe) ||
            Number.isFinite(xrayVal?.income?.div_yield) ||
            (Array.isArray(xrayVal?.sector_weights) &&
              xrayVal.sector_weights.some(
                (s: any) => s?.sector && s.sector !== "Unknown" && (s.weight || s.weight_pct),
              ));

          // 2026-05-17 — show the warming banner ONLY when the xray data
          // (the primary content of Portfolio Health) is missing. Factors
          // + perf are slower-loading secondary data; they get retried in
          // the background but don't block the warming banner from
          // dismissing once xray is good. Previously the banner could
          // stay up for ~70s while perf history caught up, even though
          // the Portfolio Health tiles already had real data.
          const xrayIncomplete = xrayMissing || (!haveSignals && !!xrayVal);
          const needsRetry = Boolean(needsWarmup) || xrayIncomplete || factorsMissing || perfMissing;
          if (xrayIncomplete) setDataWarming(true);

          if (needsRetry && !cancelled) {
            // Shorter retry window now that xray data lands fast after
            // the unit fix (no more 30-45s aggregation lag). Backoff up
            // to ~25s — enough for any transient backend hiccup.
            const retryDelays = [2000, 4000, 8000, 12000];
            let attempt = 0;
            const doRetry = () => {
              if (cancelled || attempt >= retryDelays.length) {
                if (!cancelled) setDataWarming(false);
                return;
              }
              setTimeout(() => {
                if (cancelled) return;
                Promise.allSettled([
                  portfolioMetrics(undefined, acct),
                  portfolioEnrichedHoldings(acct),
                  portfolioXray(acct).catch(() => null),
                  portfolioRiskAnalytics(acct).catch(() => null),
                  portfolioFactorExposure(acct).catch(() => null),
                  portfolioPerformance("year").catch(() => null),
                ]).then(retry => {
                  if (cancelled) return;
                  if (retry[0].status === "fulfilled") { setMetrics(retry[0].value); setMetricsReady(true); }
                  if (retry[1].status === "fulfilled") {
                    const h = retry[1].value?.holdings || [];
                    if (h.length > 0) setHoldings((prev) => mergePositionOverlay(h, prev));
                  }
                  // 2026-05-17 — only overwrite xray when the retry returned
                  // RICHER data than we already have. Previously the retry
                  // always called `setXray(retry value || warming flag)`, so
                  // an in-flight retry that returned `{data_warming: true}`
                  // (no xray payload yet) would clobber a previously-good
                  // xray state, making Valuation + Quality + Concentration
                  // tiles disappear seconds after they first appeared.
                  if (retry[2].status === "fulfilled" && retry[2].value) {
                    const candidate = (retry[2].value as any)?.xray || retry[2].value;
                    const candidateHasSignals =
                      Number.isFinite(candidate?.valuation?.pe) ||
                      Number.isFinite(candidate?.quality?.roe) ||
                      Number.isFinite(candidate?.income?.div_yield) ||
                      (Array.isArray(candidate?.sector_weights) &&
                        candidate.sector_weights.some(
                          (s: any) => s?.sector && s.sector !== "Unknown" && (s.weight || s.weight_pct),
                        ));
                    // Accept the retry value when (a) it has signals, or
                    // (b) we have no existing xray yet (better than nothing).
                    // Skip the overwrite when retry is degraded but we
                    // already have a good xray cached in component state.
                    setXray((prev: any) => (candidateHasSignals || !prev) ? candidate : prev);
                  }
                  if (retry[3].status === "fulfilled" && retry[3].value) setRisk(retry[3].value);
                  if (retry[4].status === "fulfilled" && retry[4].value) setFactors(retry[4].value);
                  if (retry[5].status === "fulfilled" && retry[5].value) setPerfData(retry[5].value);

                  // Check if still warming or data incomplete
                  const stillWarming = (retry[2].status === "fulfilled" && (retry[2].value as any)?.data_warming);
                  const retryXray = retry[2].status === "fulfilled" ? ((retry[2].value as any)?.xray || retry[2].value) : null;
                  const stillHaveSignals =
                    Number.isFinite(retryXray?.valuation?.pe) ||
                    Number.isFinite(retryXray?.quality?.roe) ||
                    Number.isFinite(retryXray?.income?.div_yield) ||
                    (Array.isArray(retryXray?.sector_weights) &&
                      retryXray.sector_weights.some(
                        (s: any) => s?.sector && s.sector !== "Unknown" && (s.weight || s.weight_pct),
                      ));
                  const stillXrayIncomplete = !stillHaveSignals;
                  const stillMissingFactors = !(retry[4].status === "fulfilled" && (retry[4].value as any)?.tilts_json);
                  const stillMissingPerf = !(retry[5].status === "fulfilled" && retry[5].value);
                  // 2026-05-17 — dismiss the warming banner as soon as
                  // xray is complete; factors + perf retry silently in
                  // the background but don't block UX. Previously the
                  // banner stayed up for ~70s waiting on perf history.
                  if (!stillXrayIncomplete) setDataWarming(false);
                  if (stillWarming || stillXrayIncomplete || stillMissingFactors || stillMissingPerf) {
                    attempt++;
                    doRetry();
                  }
                });
              }, retryDelays[attempt]);
            };
            doRetry();
          }
        }).catch(() => {
          if (!cancelled) setDataWarming(false);
        });
      } catch {
        if (!cancelled) {
          setMetricsReady(true);
          setLoading(false);
        }
      }
    })();
    return () => { cancelled = true; };
  }, [selectedAccount]);

  // Lightweight re-fetch after add/edit/delete — avoids full page reload
  const refreshHoldings = useCallback(async () => {
    const acct = selectedAccount || undefined;
    try {
      const results = await Promise.allSettled([
        portfolioMetrics(undefined, acct),
        portfolioEnrichedHoldings(acct),
        portfolioPositions(acct),
        portfolioXray(acct).catch(() => null),
      ]);
      if (results[0].status === "fulfilled") { setMetrics(results[0].value); setMetricsReady(true); }
      let enriched: EnrichedHolding[] = [];
      if (results[1].status === "fulfilled") {
        enriched = results[1].value?.holdings || results[1].value || [];
      }
      let posItems: any[] = [];
      if (results[2].status === "fulfilled") {
        posItems = portfolioPositionItems(results[2].value);
      }
      if (enriched.length === 0 && posItems.length > 0) enriched = holdingsFromPositions(posItems);
      enriched = mergePositionOverlay(enriched, posItems);
      setHoldings(enriched);
      if (results[3].status === "fulfilled" && results[3].value) setXray(results[3].value?.xray || results[3].value);
    } catch { /* fail silently — data will refresh on next load */ }
  }, [selectedAccount]);

  // Toast notification helper
  const showToast = useCallback((msg: string) => {
    setToastMsg(msg);
    if (toastTimer.current) clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToastMsg(null), 3000);
  }, []);

  // Computed values
  const totalValue = metrics?.total_value || metrics?.totalValue || 0;
  const totalPnl = holdings.reduce((s, h) => s + (h.unrealized_pnl || 0), 0);
  const dayChange = holdings.reduce((s, h) => {
    const price = h.price || h.mkt_price || 0;
    const pct = h.day_change_pct || 0;
    const prevPrice = pct !== 0 ? price / (1 + pct / 100) : price;
    const qty = h.qty || 0;
    return s + (price - prevPrice) * qty;
  }, 0);
  const dayChangePct = totalValue > 0 ? (dayChange / (totalValue - dayChange)) * 100 : 0;

  const concentration = xray?.concentration || {};
  const missingSectors = xray?.missing_sectors || [];
  const factorTilts = factors?.tilts_json || factors || {};
  // Cascading beta lookup: performance metrics → factor tilts → risk analytics → xray → fallback null
  let betaRaw: any = perfData?.metrics?.beta;
  if (!betaRaw) { betaRaw = factorTilts?.beta; if (betaRaw && typeof betaRaw === "object") betaRaw = betaRaw.portfolio ?? betaRaw.tilt ?? betaRaw.value; }
  if (!betaRaw && risk?.portfolio_beta) betaRaw = risk.portfolio_beta;
  if (!betaRaw && xray?.risk_profile?.beta) betaRaw = xray.risk_profile.beta;
  const beta = betaRaw && !isNaN(Number(betaRaw)) ? Number(betaRaw) : null;

  // Sort + filter
  const handleSort = (key: SortKey) => {
    if (key === sortKey) setSortDir(sortDir === "desc" ? "asc" : "desc");
    else { setSortKey(key); setSortDir("desc"); }
  };

  const filtered = useMemo(() => {
    if (!searchQuery.trim()) return holdings;
    const q = searchQuery.toLowerCase();
    return holdings.filter(h =>
      h.symbol?.toLowerCase().includes(q) ||
      h.sector?.toLowerCase().includes(q) ||
      h.industry?.toLowerCase().includes(q)
    );
  }, [holdings, searchQuery]);

  const sorted = useMemo(() => {
    const mult = sortDir === "desc" ? -1 : 1;
    return [...filtered].sort((a, b) => {
      let av = 0, bv = 0;
      switch (sortKey) {
        case "symbol": return mult * (a.symbol || "").localeCompare(b.symbol || "");
        case "weight": av = a.current_weight || 0; bv = b.current_weight || 0; break;
        case "pnl": av = a.unrealized_pnl || 0; bv = b.unrealized_pnl || 0; break;
        case "dayChange": av = a.day_change_pct || 0; bv = b.day_change_pct || 0; break;
        case "value": av = a.mkt_value || 0; bv = b.mkt_value || 0; break;
        case "qty": av = a.qty || 0; bv = b.qty || 0; break;
      }
      return (av - bv) * mult;
    });
  }, [filtered, sortKey, sortDir]);

  // Sector breakdown for donut — prefer xray look-through sectors over holdings-level
  const sectorEntries = useMemo(() => {
    const xraySectors = xray?.sector_weights || [];
    // Use xray sector_weights (look-through decomposed) if available and not all Unknown
    if (xraySectors.length > 0 && !xraySectors.every((s: any) => s.sector === "Unknown")) {
      return xraySectors
        .filter((s: any) => s.sector && s.sector !== "Unknown")
        .sort((a: any, b: any) => (b.weight || 0) - (a.weight || 0))
        .map((s: any) => ({ sector: s.sector, weight: (s.weight || 0) / 100 }));
    }
    // Fallback: compute from enriched holdings
    const sectors: Record<string, number> = {};
    for (const h of holdings) {
      const s = h.sector || "Unknown";
      if (s === "Unknown") continue;
      sectors[s] = (sectors[s] || 0) + ((h.current_weight || 0) / 100);
    }
    return Object.entries(sectors)
      .sort((a, b) => b[1] - a[1])
      .map(([sector, weight]) => ({ sector, weight }));
  }, [holdings, xray]);

  const onHoldingClick = (h: EnrichedHolding) => {
    if (holdingsOnly) {
      // In Positions view, toggle inline expansion
      setExpandedRow(prev => prev === h.symbol ? null : h.symbol);
    } else if (onOpenHoldingDetail) {
      onOpenHoldingDetail(h.symbol, h);
    } else {
      onOpenResearch(h.symbol);
    }
  };

  const handleAddPosition = async () => {
    if (!addSymbol.trim() || !addQty) return;
    if (!/^[A-Z0-9.]{1,12}$/i.test(addSymbol.trim())) { showToast("Invalid symbol format"); return; }
    setAddingSaving(true);
    try {
      const { addPosition } = await import("@/lib/client");
      await addPosition(addSymbol.trim(), parseFloat(addQty), parseFloat(addCost) || 0);
      const sym = addSymbol.trim();
      setShowAddForm(false);
      setAddSymbol("");
      setAddQty("");
      setAddCost("");
      showToast(`Added ${sym}`);
      await refreshHoldings();
    } catch (e: any) { showToast(`Failed to add: ${e?.message || "Unknown error"}`); }
    finally { setAddingSaving(false); }
  };

  const handleExport = async () => {
    try {
      const { exportPortfolioCsv } = await import("@/lib/client");
      await exportPortfolioCsv();
    } catch { alert("Failed to export"); }
  };

  const handleExportMemo = async () => {
    try {
      const { exportPortfolioMemo } = await import("@/lib/client");
      await exportPortfolioMemo();
    } catch (e: any) {
      alert(
        e?.status === 403 ? "Portfolio review export is a Pro feature."
        : e?.status === 404 ? "No portfolio to export yet."
        : "Failed to export",
      );
    }
  };

  const handleInlineEdit = (h: EnrichedHolding) => {
    setEditingSymbol(h.symbol);
    setEditQty(String(h.qty || 0));
    setEditCost(String(h.avg_cost || 0));
    setConfirmDelete(null);
  };

  const handleInlineSave = async () => {
    if (!editingSymbol) return;
    try {
      const { updatePosition } = await import("@/lib/client");
      await updatePosition(editingSymbol, {
        qty: parseFloat(editQty) || 0,
        avg_cost: parseFloat(editCost) || 0,
      });
      const sym = editingSymbol;
      setEditingSymbol(null);
      showToast(`Updated ${sym}`);
      await refreshHoldings();
    } catch (e: any) { showToast(`Failed to update: ${e?.message || "Unknown error"}`); }
  };

  const handleInlineDelete = async (symbol: string) => {
    try {
      const { deletePosition } = await import("@/lib/client");
      await deletePosition(symbol);
      setConfirmDelete(null);
      showToast(`Removed ${symbol}`);
      await refreshHoldings();
    } catch (e: any) { showToast(`Failed to remove: ${e?.message || "Unknown error"}`); }
  };

  // Bulk edit handlers
  const enterBulkEdit = () => {
    const edits: Record<string, { qty: string; avgCost: string }> = {};
    for (const h of holdings) {
      edits[h.symbol] = { qty: String(h.qty || 0), avgCost: String(h.avg_cost || 0) };
    }
    setBulkEdits(edits);
    setBulkEditMode(true);
    setEditingSymbol(null);
    setConfirmDelete(null);
  };

  const handleBulkSave = async () => {
    setBulkSaving(true);
    try {
      const { updatePosition } = await import("@/lib/client");
      const changed = Object.entries(bulkEdits).filter(([sym, edit]) => {
        const h = holdings.find(x => x.symbol === sym);
        return h && (String(h.qty || 0) !== edit.qty || String(h.avg_cost || 0) !== edit.avgCost);
      });
      if (changed.length === 0) { showToast("No changes to save"); setBulkEditMode(false); setBulkEdits({}); return; }
      const results = await Promise.allSettled(
        changed.map(([sym, edit]) =>
          updatePosition(sym, { qty: parseFloat(edit.qty) || 0, avg_cost: parseFloat(edit.avgCost) || 0 })
        )
      );
      const succeeded = results.filter(r => r.status === "fulfilled").length;
      const failed = results.filter(r => r.status === "rejected").length;
      showToast(`Updated ${succeeded} position${succeeded !== 1 ? "s" : ""}${failed ? `, ${failed} failed` : ""}`);
      setBulkEditMode(false);
      setBulkEdits({});
      await refreshHoldings();
    } catch (e: any) { showToast(`Bulk save failed: ${e?.message || "Unknown error"}`); }
    finally { setBulkSaving(false); }
  };

  // ── Sample portfolio: auto-load on first visit + banner state ────────
  // 2026-05-17 — CRITICAL: these hooks MUST stay above the early LoadingState
  // return. React's Rules of Hooks require hook count to be stable across
  // renders; placing these effects after the early return caused "Rendered more
  // hooks than during the previous render" — the initial render returned before
  // they fired, subsequent renders (with data loaded) ran them all.
  //
  // Auto-load: silent CSV import of mega-cap sample for brand-new users
  // landing with 0 holdings (non-demo). Fires once per user thanks to
  // the user-scoped `dawo_autoload_sample_done_{userId}` localStorage
  // flag (2026-05-17 — was a global key, now per-user so account
  // deletion + recreation on the same browser gets a fresh onboarding).
  useEffect(() => {
    if (typeof window === "undefined") return;
    if (!userId) return; // wait for session resolution
    if (isDemoSession) return;
    if (loading || metricsReady === false) return;
    if (holdings.length > 0) return;
    if (loadingSample) return;
    if (localStorage.getItem(`dawo_autoload_sample_done_${userId}`) === "1") return;
    loadSamplePortfolio(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [userId, isDemoSession, loading, metricsReady, holdings.length, loadingSample]);

  // Post-mount sync of sampleActive from localStorage. Separate from the
  // useState initializer to avoid SSR/client hydration mismatch. Keyed
  // by userId so it doesn't bleed across account switches on the same browser.
  useEffect(() => {
    if (!userId) return;
    try {
      if (localStorage.getItem(`dawo_sample_active_${userId}`) === "1") {
        setSampleActive(true);
      }
    } catch {}
  }, [userId]);

  // Clear the sample-active flag when a real (non-sample) import lands.
  useEffect(() => {
    const onImport = () => {
      try {
        if (userId) localStorage.removeItem(`dawo_sample_active_${userId}`);
      } catch {}
      setSampleActive(false);
    };
    window.addEventListener("portfolio-real-imported", onImport);
    return () => window.removeEventListener("portfolio-real-imported", onImport);
  }, [userId]);

  // Refetch holdings whenever any import lands (CSV via AppLayout,
  // CSV via PortfolioScreen, transactions, etc.). Without this listener
  // the table only updated on SWR's natural refresh cycle, which made
  // it look like nothing happened after the modal closed.
  useEffect(() => {
    const onPortfolioImported = () => {
      refreshHoldings().catch(() => {});
    };
    window.addEventListener("portfolio-imported", onPortfolioImported);
    return () => window.removeEventListener("portfolio-imported", onPortfolioImported);
  }, [refreshHoldings]);

  // ── Build the per-holding conviction-status map (the lens) ──────────────
  // One join across two reads: GET /open-questions (held positions with no
  // fresh authored conviction → "open") and per-symbol GET /examined-conviction
  // (the user's authored calls → "authored"; an unresolved firing revisit →
  // "revisit"). Anything not covered stays "none" (calm — not red, not a nag).
  // Refetches on the `dawo-conviction-committed` window event so the lens flips
  // live after a capture from the row-expand (or anywhere else in the app).
  const loadConvictionStatus = useCallback(async () => {
    if (!rd) return;
    const symbols = heldSymbolsKey ? heldSymbolsKey.split(",") : [];
    if (symbols.length === 0) {
      setConvictionBySymbol({});
      return;
    }
    // Which held symbols are "open questions" (held, no fresh authored view).
    let openSet = new Set<string>();
    try {
      const oq = await getOpenQuestions();
      if (oq?.ok && Array.isArray(oq.open)) {
        openSet = new Set(oq.open.map((p) => (p.symbol || "").toUpperCase()));
      }
    } catch {
      /* graceful — open questions just won't tag rows */
    }
    // Per-symbol authored calls. authored wins; a firing (unresolved) revisit
    // condition surfaces as "revisit". Best-effort + tolerant of failures.
    const next: Record<string, { status: ConvictionStatus; action?: string }> = {};
    await Promise.all(
      symbols.map(async (sym) => {
        try {
          const res = await getExaminedConvictions(sym);
          const latest = res?.ok && Array.isArray(res.convictions) ? res.convictions[0] : null;
          if (latest) {
            // A revisit condition that has resolved with a fired/changed outcome
            // reads as "revisit firing"; an authored-but-unresolved call reads
            // as the user's standing view.
            const fired = latest.resolved_outcome === "condition_fired";
            next[sym] = fired
              ? { status: "revisit", action: latest.stance_action }
              : { status: "authored", action: latest.stance_action };
          } else if (openSet.has(sym)) {
            next[sym] = { status: "open" };
          } else {
            next[sym] = { status: "none" };
          }
        } catch {
          next[sym] = openSet.has(sym) ? { status: "open" } : { status: "none" };
        }
      }),
    );
    setConvictionBySymbol(next);
  }, [rd, heldSymbolsKey]);

  useEffect(() => {
    void loadConvictionStatus();
  }, [loadConvictionStatus]);

  // Live sync — a capture anywhere (row-expand here, the Brief, the Idea Lab)
  // broadcasts `dawo-conviction-committed`; re-derive the lens so the row flips
  // to "Your view: … · authored" without a reload. Also refreshes the ACC strip.
  useEffect(() => {
    if (!rd) return;
    const onCommitted = () => {
      void loadConvictionStatus();
    };
    window.addEventListener("dawo-conviction-committed", onCommitted);
    return () => window.removeEventListener("dawo-conviction-committed", onCommitted);
  }, [rd, loadConvictionStatus]);

  if (loading && !metricsReady) {
    return (
      <LoadingState
        message={isDemoSession ? "Preparing the sample portfolio..." : "Loading portfolio data..."}
        variant="screen"
        showProgress
      />
    );
  }

  const sortIndicator = (key: SortKey) => {
    if (sortKey !== key) return "";
    return sortDir === "desc" ? " ▾" : " ▴";
  };

  // Analytical label helper — regulatory-safe framing.
  //
  // 2026-05-17 — use the analyst VIEW (POSITIVE/NEGATIVE/NEUTRAL → Buy/
  // Sell/Hold) so the holdings badge matches the per-symbol page's
  // hero badge exactly. Previously the helper also looked at
  // `analyst_action` (BUY/SELL/HOLD from user_recommendations /
  // analyst_rankings), which is a portfolio-trade signal — and it was
  // overriding the valuation view when the two disagreed. Example:
  // GOOGL had view=NEUTRAL (fresh LA v1) but action=SELL (stale
  // rankings), so holdings showed "Sell" while per-symbol showed
  // "Hold". Pass empty action so analyticalLabel takes the view path.

  // Health scorecard data — prefer look-through (ETF-decomposed) over position-level
  const lookThrough = (concentration as any).look_through || {};
  const hhi = lookThrough.effective_hhi || concentration.hhi || 0;
  const hhiDataAvailable = !!(lookThrough.effective_hhi || concentration.hhi);
  // Phase 7.34/Bug 1 — single source of truth for the HHI band. Three
  // surfaces previously labeled the same value three different ways
  // (here, AnalysisTerminal overview prose, AnalysisTerminal risk card).
  // `concentrationLabel` from lib/format uses the canonical 1500/2500
  // thresholds (DOJ/FTC merger guidelines mapped to portfolio space).
  const hhiBand = concentrationLabel(hhi);
  const hhiStatus: "good" | "caution" | "concern" = !hhiDataAvailable
    ? "caution"
    : hhiBand.tone === "good"
    ? "good"
    : hhiBand.tone === "amber"
    ? "caution"
    : "concern";
  const ltTop = lookThrough.effective_top_holdings;
  const maxSingle = ltTop?.length
    ? { symbol: ltTop[0].symbol, weight: ltTop[0].weight_pct }
    : concentration.max_single;
  const maxSingleStr = typeof maxSingle === "object" && maxSingle
    ? `${maxSingle.symbol} at ${maxSingle.weight > 1 ? maxSingle.weight.toFixed(1) : (maxSingle.weight * 100).toFixed(1)}%`
    : "";

  // Phase 7.34/Bug 2 — single source of truth for sector counts. Helper
  // also filters Unknown from the missing list defensively (backend
  // already does, but the safety net protects against shape drift).
  const sectorAgg = computeSectorCount({
    sector_weights: xray?.sector_weights as any,
    missing_sectors: xray?.missing_sectors as any,
  });
  const missCount = sectorAgg.missing.length;
  const missStatus = missCount <= 1 ? "good" as const : missCount <= 3 ? "caution" as const : "concern" as const;

  const portfolioPe = xray?.valuation?.pe;
  const benchmarkPe = xray?.benchmarks?.pe_fwd || 21.5;
  const peStatus = portfolioPe
    ? (Math.abs(portfolioPe - benchmarkPe) / benchmarkPe < 0.2 ? "good" as const : "caution" as const)
    : "caution" as const;

  const betaNum = beta ? Number(beta) : null;
  const betaStatus = betaNum
    ? (betaNum >= 0.8 && betaNum <= 1.3 ? "good" as const : betaNum > 2 ? "concern" as const : "caution" as const)
    : "caution" as const;
  const betaLowButConcentrated = Boolean(
    betaNum && betaNum < 0.9 && (hhiBand.label === "high" || hhiBand.label === "very high" || hhi > 1500),
  );

  // Quality fallback chain: ROE → EBITDA margin → quality_score
  const roeRaw = xray?.quality?.roe;
  const roe = roeRaw != null && isFinite(roeRaw) && roeRaw !== 0 ? roeRaw : null;
  const ebitdaMargin = xray?.quality?.ebitda_margin || null;
  const qualityScore = xray?.style?.quality_score || null;

  const qualityValue = roe && ebitdaMargin && ebitdaMargin > 0
    ? `ROE: ${roe.toFixed(1)}%\nMargin: ${ebitdaMargin.toFixed(1)}%`
    : roe
      ? `ROE: ${roe.toFixed(1)}%`
      : ebitdaMargin
        ? `Margin: ${ebitdaMargin.toFixed(0)}%`
        : qualityScore
          ? `Score: ${qualityScore.toFixed(0)}/100`
          : "—";
  const qualityStatus = roe
    ? (roe > 15 ? "good" as const : roe > 10 ? "caution" as const : "concern" as const)
    : ebitdaMargin
      ? (ebitdaMargin > 20 ? "good" as const : ebitdaMargin > 15 ? "caution" as const : "concern" as const)
      : qualityScore
        ? (qualityScore > 60 ? "good" as const : qualityScore > 40 ? "caution" as const : "concern" as const)
        : "caution" as const;
  const qualityStatusLabel = roe
    ? (roe > 20 ? "Excellent" : roe > 15 ? "Strong" : roe > 10 ? "Moderate" : "Weak")
    : ebitdaMargin
      ? (ebitdaMargin > 25 ? "Excellent" : ebitdaMargin > 20 ? "Strong" : ebitdaMargin > 15 ? "Moderate" : "Thin")
      : qualityScore
        ? (qualityScore > 70 ? "Strong" : qualityScore > 50 ? "Moderate" : "Weak")
        : "No data";

  // Geography — compute international % from xray data
  const geoWeights: { country: string; weight_pct: number }[] = (() => {
    const raw = xray?.geography_weights;
    if (!raw) return [];
    if (Array.isArray(raw)) return raw.filter((g: any) => (g.weight_pct || g.weight || 0) > 0).map((g: any) => ({ country: g.country || g.geography || "Unknown", weight_pct: g.weight_pct || g.weight || 0 }));
    return Object.entries(raw).filter(([, v]) => (v as number) > 0).map(([k, v]) => ({ country: k, weight_pct: v as number }));
  })();
  const intlPct = geoWeights
    .filter((g) => g.country.toLowerCase() !== "united states" && g.country.toLowerCase() !== "us")
    .reduce((s, g) => s + g.weight_pct, 0);
  const hasGeoData = geoWeights.length > 0;
  const geoStatus = !hasGeoData ? "caution" as const : intlPct >= 15 ? "good" as const : intlPct >= 5 ? "caution" as const : "concern" as const;

  // Risk fallback: use xray risk_profile when VaR unavailable
  // Backend returns vol_1y/drawdown_1y as decimals (e.g. 0.42 = 42%)
  const xrayVolRaw = xray?.risk_profile?.vol_1y;
  const xrayDDRaw = xray?.risk_profile?.drawdown_1y;
  const xrayVol = xrayVolRaw ? xrayVolRaw * 100 : null;
  const xrayDD = xrayDDRaw ? xrayDDRaw * 100 : null;

  // Top sector for concentration card — use xray sector_weights directly
  const topSectorFromXray = (xray?.sector_weights || [])
    .filter((s: any) => s.sector && s.sector !== "Unknown")
    .sort((a: any, b: any) => (b.weight || 0) - (a.weight || 0))[0] || null;
  const topSector = topSectorFromXray
    ? { sector: topSectorFromXray.sector, weight: (topSectorFromXray.weight || 0) / 100 }
    : sectorEntries.length > 0 ? sectorEntries[0] : null;
  const topSectorPct = topSectorFromXray
    ? topSectorFromXray.weight.toFixed(1)
    : topSector ? (topSector.weight * 100).toFixed(1) : null;

  const var95 = risk?.portfolio_var_95 || 0;
  const varStatus = var95 < 0.03 ? "good" as const : var95 < 0.05 ? "caution" as const : "concern" as const;
  const workspace = buildWorkspaceOrganization({
    holdings,
    totalValue,
    xray,
    risk,
    taxLotsBySymbol: taxSplitBySymbol,
  });
  const rawDecisionCandidates = workspace.decisions.candidates;
  const decisionCandidates = applyDecisionPreferences(rawDecisionCandidates, preferences);
  const hiddenDecisionCandidateCount = (() => {
    const availableIds = new Set(rawDecisionCandidates.map((candidate) => candidate.id));
    return preferences.hiddenDecisionCandidateIds.filter((id) => availableIds.has(id)).length;
  })();
  const activeDecisionCandidate =
    decisionCandidates.find((candidate) => candidate.id === preferences.activeDecisionCandidateId)
    ?? decisionCandidates[0]
    ?? null;
  const maxSingleWeightPct = typeof maxSingle === "object" && maxSingle
    ? (Number(maxSingle.weight) > 1 ? Number(maxSingle.weight) : Number(maxSingle.weight) * 100)
    : null;
  const capitalInFocus = activeDecisionCandidate?.dollarValue
    ?? (activeDecisionCandidate?.weightPct != null ? totalValue * activeDecisionCandidate.weightPct / 100 : null);
  const largestHoldingForImpact = topHolding(holdings, totalValue);
  const largestPositionDollars = maxSingleWeightPct != null && totalValue > 0
    ? totalValue * maxSingleWeightPct / 100
    : Number(largestHoldingForImpact?.mkt_value) || null;
  const largestPositionLabel = maxSingleStr || (largestHoldingForImpact
    ? `${largestHoldingForImpact.symbol} at ${holdingWeightPct(largestHoldingForImpact, totalValue).toFixed(1)}%`
    : "Position value will appear when holdings are ready");
  const dailyDownsideDollars = var95 > 0 && totalValue > 0 ? var95 * totalValue : null;
  const healthPriorities = applyHealthPreferences(workspace.portfolio.healthMetrics, preferences);
  const leadHealthMetric = healthPriorities[0] ?? workspace.portfolio.lead;
  const healthMetricTiles = rankByWorkspacePriority([
    {
      id: "concentration" as WorkspaceHealthMetricId,
      node: (
        <MetricTile
          key="concentration"
          label="Portfolio concentration"
          value={hhi ? `Score: ${hhi.toLocaleString()}` : "—"}
          status={hhiStatus}
          // Phase 7.34/Bug 1 — single source of truth for the band label.
          // Was: hhi>2500 "very concentrated" / >1500 "concentrated" / >1000 "moderate" / else "well diversified".
          statusLabel={!hhiDataAvailable
            ? "Pending"
            : hhiBand.label === "very high"
            ? "Very concentrated"
            : hhiBand.label === "high"
            ? "Concentrated"
            : hhiBand.label === "moderate"
            ? "Moderate"
            : "Well diversified"}
          benchmark={`S&P 500: ~50`}
          term="hhi_lookthrough"
          explanation={maxSingleStr
            ? `Top underlying: ${maxSingleStr}.${ltTop?.length ? ` Top 5: ${ltTop.slice(0, 5).map((t: any) => `${t.symbol} ${t.weight_pct.toFixed(1)}%`).join(", ")}.` : ` Top 5 hold ${(concentration.top_5_weight || 0).toFixed(1)}%.`}${topSectorPct && Number(topSectorPct) > 40 ? ` ${topSector!.sector} is ${topSectorPct}% of portfolio.` : ""}`
            : "Computing concentration metrics — refresh in a moment."}
        />
      ),
    },
    {
      id: "sector_coverage" as WorkspaceHealthMetricId,
      node: (
        <MetricTile
          key="sector_coverage"
          label="Sector coverage"
          value={`${sectorAgg.present}/${sectorAgg.total} sectors`}
          // 2026-05-17 — when present===0 (e.g. xray sector_weights
          // empty because backend enrichment hasn't run yet), the
          // previous `missCount === 0 ? "Full coverage"` evaluated
          // true, painting "0/11 sectors / Full coverage" (a
          // contradiction). Treat present===0 as a pending state.
          status={sectorAgg.present === 0 ? "caution" as const : missStatus}
          statusLabel={sectorAgg.present === 0
            ? "Pending"
            : missCount === 0 ? "Full coverage" : `Missing ${missCount}`}
          term="sector_coverage"
          explanation={(() => {
            if (sectorAgg.present === 0) {
              return "Sector data is being computed — refresh in a moment.";
            }
            // Show which sectors ARE covered (top weights) so the tile
            // isn't asymmetric (previously only listed what's missing).
            const top = sectorEntries.slice(0, 4)
              .map((s: { sector: string; weight: number }) =>
                `${s.sector} ${(s.weight * 100).toFixed(0)}%`)
              .join(", ");
            const covered = top
              ? `Covered: ${top}${sectorEntries.length > 4 ? ` +${sectorEntries.length - 4} more` : ""}.`
              : "";
            const missing = missCount > 0
              ? ` Missing: ${sectorAgg.missing.slice(0, 4).join(", ")}${missCount > 4 ? ` +${missCount - 4} more` : ""}.`
              : " Exposure across all 11 GICS sectors.";
            return `${covered}${missing}`;
          })()}
        />
      ),
    },
    {
      id: "valuation" as WorkspaceHealthMetricId,
      node: (
        <MetricTile
          key="valuation"
          label="Valuation"
          value={portfolioPe ? `P/E: ${portfolioPe.toFixed(1)}` : "—"}
          status={peStatus}
          statusLabel={portfolioPe ? (portfolioPe > benchmarkPe * 1.2 ? "Premium" : portfolioPe < benchmarkPe * 0.8 ? "Discount" : "Fair") : "No data"}
          benchmark={`S&P 500: ${benchmarkPe}`}
          term="pe_ttm"
          explanation={portfolioPe
            ? portfolioPe > benchmarkPe
              ? `Paying a ${((portfolioPe / benchmarkPe - 1) * 100).toFixed(0)}% premium to the market`
              : `Trading at a ${((1 - portfolioPe / benchmarkPe) * 100).toFixed(0)}% discount to the market`
            : "Computing valuation — refresh in a moment."}
        />
      ),
    },
    {
      id: "beta" as WorkspaceHealthMetricId,
      node: (
        <MetricTile
          key="beta"
          label="Beta"
          value={betaNum ? `${betaNum.toFixed(2)}×` : "—"}
          status={betaStatus}
          statusLabel={betaNum ? (betaNum > 1.5 ? "High volatility" : betaNum > 1.1 ? "Above market" : betaNum >= 0.9 ? "Market-like" : betaLowButConcentrated ? "Low measured beta" : "Defensive") : "No data"}
          benchmark="Market: 1.00×"
          term="beta"
          explanation={betaNum
            ? betaLowButConcentrated
              ? `Measured daily beta implies ~${(betaNum * 10).toFixed(0)}% for a 10% S&P move, but concentration can dominate in a stress.`
              : `If S&P drops 10%, expect a ~${(betaNum * 10).toFixed(0)}% drop`
            : "No data yet"}
        />
      ),
    },
    {
      id: "quality" as WorkspaceHealthMetricId,
      node: (
        <MetricTile
          key="quality"
          label="Quality"
          value={qualityValue}
          status={qualityStatus}
          statusLabel={qualityStatusLabel}
          benchmark={roe ? "Strong: >15% ROE" : ebitdaMargin ? "Strong: >20% margin" : qualityScore ? "Strong: >60/100" : "—"}
          term={roe ? "roe" : ebitdaMargin ? "ebitda_margin" : "quality_income_composite"}
          explanation={roe
            ? `Weighted avg ROE: ${roe.toFixed(1)}%`
            : ebitdaMargin
              ? `Weighted avg EBITDA margin: ${ebitdaMargin.toFixed(0)}%`
              : qualityScore
                ? `Composite score: ${qualityScore.toFixed(0)}/100`
                : "Computing quality metrics — refresh in a moment."}
        />
      ),
    },
    {
      id: "risk" as WorkspaceHealthMetricId,
      node: (
        <MetricTile
          key="risk"
          label="Risk"
          value={var95
            ? `VaR: ${(var95 * 100).toFixed(1)}%`
            : xrayVol
              ? `Vol: ${xrayVol.toFixed(0)}%`
              : "—"}
          status={var95
            ? varStatus
            : xrayVol
              ? (xrayVol > 30 ? "concern" as const : xrayVol > 20 ? "caution" as const : "good" as const)
              : "caution" as const}
          statusLabel={var95
            ? (var95 > 0.05 ? "Elevated" : var95 > 0.03 ? "Moderate" : "Contained")
            : xrayVol
              ? (xrayVol > 30 ? "High volatility" : xrayVol > 20 ? "Above average" : "Moderate")
              : "Pending"}
          term={var95 ? "var_95" : "volatility"}
          explanation={var95 && totalValue
            ? `Up to ~$${Math.round(var95 * totalValue).toLocaleString("en-US")} on a typical bad day`
            : xrayVol
              ? `${xrayVol.toFixed(1)}% annualized swings${xrayDD ? `; max drawdown ${xrayDD.toFixed(1)}%` : ""}`
              : "Risk analytics require sufficient price history."}
        />
      ),
    },
  ], healthPriorities);

  // ── Empty state for new users with no holdings ────────────────────────
  // `auto` flag distinguishes the silent first-visit preload from the
  // user clicking "Try a sample portfolio". Both end up writing the
  // same rows; both set `dawo_autoload_sample_done` so a user who
  // clears + revisits isn't surprised by a silent re-import.
  async function loadSamplePortfolio(auto: boolean = false) {
    setSampleError(null);
    setLoadingSample(true);
    try {
      // Curated mega-cap sample (~$10K notional each, 7 holdings, cross-sector)
      const csv =
        "symbol,quantity,avg_cost_usd\n" +
        "AAPL,50,200\n" +
        "MSFT,25,400\n" +
        "GOOGL,60,170\n" +
        "NVDA,80,120\n" +
        "AMZN,55,185\n" +
        "TSLA,40,250\n" +
        "JPM,50,200\n";
      const blob = new Blob([csv], { type: "text/csv" });
      const file = new File([blob], "dawo-sample-portfolio.csv", { type: "text/csv" });
      const res = await portfolioImportCsv(file, undefined, "replace");
      if (!res?.ok) {
        throw new Error(res?.error || "Sample import failed");
      }
      try {
        if (userId) {
          localStorage.setItem(`dawo_sample_active_${userId}`, "1");
          localStorage.setItem(`dawo_autoload_sample_done_${userId}`, "1");
        }
      } catch {}
      setSampleActive(true);
      clearApiCache();
      // 2026-05-20 — await the refresh before clearing loadingSample so
      // the button stays in its loading state until holdings actually
      // populate. Previously we dispatched portfolio-imported and exited
      // immediately, which (a) flashed the empty state back if the
      // refresh fetch returned 0 briefly, and (b) handed off to an
      // AppLayout remount that discarded local state mid-flow.
      await refreshHoldings().catch(() => {});
      window.dispatchEvent(new Event("portfolio-imported"));
    } catch (e: any) {
      setSampleError(e?.message || "Couldn't load sample portfolio");
    } finally {
      setLoadingSample(false);
    }
  }

  if (!loading && holdings.length === 0) {
    return (
      <div className="portfolioScreen">
        {demoHandoffNotice}
        {/* 2026-05-17 — defensive WelcomeCard render. If the auto-load
            sample-portfolio effect didn't fire (network error, API
            failure, transient state mismatch) the user still gets the
            unified onboarding checklist above the bare empty state.
            Suppressed in demo sessions per the existing convention. */}
        {!isDemoSession && (
          <WelcomeCard
            hasRealPortfolio={false}
            onOpenGoalSheet={() => {
              if (onSetGoal) onSetGoal();
              else window.location.hash = "goal";
            }}
            onOpenCsvImport={() => setShowCsvImport(true)}
            onOpenQuickCheck={() => setShowManualCheck(true)}
          />
        )}
        <div className="portfolioEmptyState">
          <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="var(--accent)" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
            <path d="M21 12V7H5a2 2 0 0 1 0-4h14v4" /><path d="M3 5v14a2 2 0 0 0 2 2h16v-5" /><path d="M18 12a2 2 0 0 0 0 4h4v-4Z" />
          </svg>
          <h2 className="portfolioEmptyTitle">No holdings yet</h2>
          <p className="portfolioEmptyDesc">
            Import your portfolio to see what you actually own, what each price needs, and what any change would cost.
          </p>
          <div className="portfolioEmptyActions">
            <button className="portfolioEmptyBtn portfolioEmptyBtnPrimary" onClick={() => setShowManualCheck((open) => !open)}>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M3 3v18h18"/><path d="m19 9-5 5-4-4-4 4"/></svg>
              {showManualCheck ? "Hide quick check" : "Run quick check"}
            </button>
            <button
              className="portfolioEmptyBtn portfolioEmptyBtnSecondary"
              onClick={() => loadSamplePortfolio(false)}
              disabled={loadingSample}
            >
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="12" cy="12" r="10"/><path d="M8 12h8M12 8v8"/></svg>
              {loadingSample ? "Loading sample..." : "Try a sample portfolio"}
            </button>
            <button className="portfolioEmptyBtn portfolioEmptyBtnSecondary" onClick={() => setShowCsvImport(true)}>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>
              Upload screenshot or CSV
            </button>
            <button className="portfolioEmptyBtn portfolioEmptyBtnSecondary" onClick={() => {
              // The layout's handler runs the pre-connect trust screen and
              // the SnapTrade redirect. The hash was a dead end: nothing
              // ever handled "#connect", so this button did nothing.
              if (onConnectBroker) onConnectBroker(); else window.location.hash = "connect";
            }}>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>
              Connect Broker
            </button>
          </div>
          <p className="portfolioEmptySampleHint">
            Sample loads 7 mega-caps (AAPL, MSFT, GOOGL, NVDA, AMZN, TSLA, JPM) so you can explore Dawo immediately. You can replace it later from the top bar.
            Got real holdings? Drop screenshots from your brokerage app — we&apos;ll extract positions automatically.
          </p>
          {sampleError && (
            <div className="portfolioEmptyError">{sampleError}</div>
          )}
          {showManualCheck && (
            <div className="portfolioManualCheckInline">
              <ManualConcentrationCheck
                variant="app"
                onUseData={() => setShowCsvImport(true)}
              />
            </div>
          )}
        </div>
        {showCsvImport && (
          <CsvUploadModal
            busy={false}
            onUpload={async (file: File, mode?: string, accountId?: string | null) => {
              const response = await portfolioImportCsv(file, accountId ?? undefined, mode);
              dismissDemoHandoff();
              clearApiCache();
              window.dispatchEvent(new Event("portfolio-imported"));
              // Real (user-driven) import — clears the sample-active flag so
              // the SAMPLE banner stops showing.
              window.dispatchEvent(new Event("portfolio-real-imported"));
              return response;
            }}
            onClose={() => setShowCsvImport(false)}
          />
        )}
      </div>
    );
  }

  const renderHoldingRow = (h: EnrichedHolding) => {
            const price = h.price || h.mkt_price || 0;
            const dayPct = h.day_change_pct;
            const hasDayChange = dayPct != null;
            const dayDollar = price && hasDayChange ? price - price / (1 + (dayPct || 0) / 100) : 0;
            const pnl = h.unrealized_pnl || 0;
            const pnlPct = h.unrealized_pnl_pct || 0;
            const weight = h.current_weight || 0;
            const assetClass = h.asset_class || "";
            const isNonEquity = assetClass && assetClass !== "Equities" && assetClass !== "equity";
            const isEditing = editingSymbol === h.symbol;
            const isBulk = bulkEditMode;

            // ── Bulk edit row ──
            if (isBulk) {
              return (
                <div key={h.symbol} className="htRow htBulkEditRow">
                  <div className="htCellSymbol">
                    <span className="htSymbol">{h.symbol}</span>
                    <span className="htSector">{h.sector || ""}</span>
                  </div>
                  <div className="htCellPrice">
                    <span className="htPrice rd-num">${price.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span>
                  </div>
                  <div className="htCellQty">
                    <input className="htEditInputInline" type="number"
                      value={bulkEdits[h.symbol]?.qty ?? ""}
                      onChange={e => setBulkEdits(prev => ({ ...prev, [h.symbol]: { ...prev[h.symbol], qty: e.target.value } }))}
                      placeholder="Shares" />
                  </div>
                  <div className="htCellNum">
                    <input className="htEditInputInline" type="number" step="0.01"
                      value={bulkEdits[h.symbol]?.avgCost ?? ""}
                      onChange={e => setBulkEdits(prev => ({ ...prev, [h.symbol]: { ...prev[h.symbol], avgCost: e.target.value } }))}
                      placeholder="Avg cost" />
                  </div>
                  <div className="htCellNum">
                    <span className="htWeight rd-num">{weight.toFixed(1)}%</span>
                  </div>
                  <div className="htCellVerdict" />
                  <div className="htCellActions" />
                </div>
              );
            }

            // ── Single inline edit row ──
            if (isEditing) {
              return (
                <div key={h.symbol} className="htRow htEditFullRow">
                  <div className="htCellSymbol">
                    <span className="htSymbol">{h.symbol}</span>
                    <span className="htSector">{h.sector || ""}</span>
                  </div>
                  <div className="htCellPrice">
                    <span className="htPrice rd-num">${price.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span>
                  </div>
                  <div className="htCellQty">
                    <input className="htEditInputInline" type="number" value={editQty}
                      onChange={e => setEditQty(e.target.value)} placeholder="Shares"
                      autoFocus />
                  </div>
                  <div className="htCellNum">
                    <input className="htEditInputInline" type="number" step="0.01" value={editCost}
                      onChange={e => setEditCost(e.target.value)} placeholder="Avg cost" />
                  </div>
                  <div className="htCellNum">
                    <span className="htWeight rd-num">{weight.toFixed(1)}%</span>
                  </div>
                  <div className="htCellVerdict" />
                  <div className="htCellActions" onClick={e => e.stopPropagation()}>
                    <div className="htActionBtns" style={{ opacity: 1 }}>
                      <button className="htEditSave" onClick={handleInlineSave}>Save</button>
                      <button className="htEditCancel" onClick={() => setEditingSymbol(null)}>Cancel</button>
                    </div>
                  </div>
                </div>
              );
            }

            // ── Normal row ──
            return (
              <div key={h.symbol}>
              <div className={`htRow${panelHighlighted("holding_row", h.symbol) ? " htRowHighlighted" : ""}`} data-tour="holdings" data-symbol={h.symbol} onClick={() => onHoldingClick(h)}>
                <div className="htCellSymbol">
                  <span className="htSymbol">{h.symbol}</span>
                  <span className="htSector">
                    {h.sector || ""}
                    {isNonEquity && <span className="htAssetClassPill">{assetClass}</span>}
                    {h.forensic_flag && " · \u26A0"}
                  </span>
                </div>

                <div className="htCellPrice">
                  <span className="htPrice rd-num">${price.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span>
                  <span className={`htDayChange rd-num ${hasDayChange ? ((dayPct || 0) >= 0 ? "positive" : "negative") : ""}`}>
                    {hasDayChange ? `${(dayPct || 0) >= 0 ? "+" : ""}${(dayPct || 0).toFixed(2)}%` : "\u2014"}
                  </span>
                  {h.avg_cost ? <span className="htAvgCost rd-num">Avg ${h.avg_cost.toFixed(2)}</span> : null}
                </div>

                <div className="htCellQty">
                  <span className="htQtyValue rd-num">{(h.qty || 0).toLocaleString(undefined, { maximumFractionDigits: 2 })}</span>
                </div>

                <div className="htCellNum">
                  <span className="htValue rd-num">${(h.mkt_value || 0).toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>
                  {h.avg_cost && h.qty ? <span className="htCostBasis rd-num">Cost ${(h.avg_cost * h.qty).toLocaleString(undefined, { maximumFractionDigits: 0 })}</span> : null}
                </div>

                <div className="htCellNum">
                  {holdingsView === "day" ? (
                    <>
                      <span className={`htPnl rd-num ${dayDollar >= 0 ? "positive" : "negative"}`}>
                        {dayDollar >= 0 ? "+$" : "-$"}{Math.abs(dayDollar * (h.qty || 0)).toLocaleString(undefined, { maximumFractionDigits: 0 })}
                      </span>
                      <span className={`htPnlPct rd-num ${(dayPct || 0) >= 0 ? "positive" : "negative"}`}>
                        {hasDayChange ? `${(dayPct || 0) >= 0 ? "+" : ""}${(dayPct || 0).toFixed(2)}%` : "\u2014"}
                      </span>
                    </>
                  ) : (
                    <>
                      <span className={`htPnl rd-num ${pnl >= 0 ? "positive" : "negative"}`}>
                        {pnl >= 0 ? "+$" : "-$"}{Math.abs(pnl).toLocaleString(undefined, { maximumFractionDigits: 0 })}
                      </span>
                      <span className={`htPnlPct rd-num ${pnlPct >= 0 ? "positive" : "negative"}`}>
                        {pnlPct >= 0 ? "+" : ""}{pnlPct.toFixed(1)}%
                      </span>
                      {isPro && taxSplitBySymbol[h.symbol] && (taxSplitBySymbol[h.symbol].st !== 0 || taxSplitBySymbol[h.symbol].lt !== 0) && (
                        <span className="rd-num" style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 1 }}>
                          {taxSplitBySymbol[h.symbol].st !== 0 && (
                            <span style={{ color: "var(--tone-warn)" }}>ST {taxSplitBySymbol[h.symbol].st >= 0 ? "+" : ""}{Math.round(taxSplitBySymbol[h.symbol].st).toLocaleString()}</span>
                          )}
                          {taxSplitBySymbol[h.symbol].st !== 0 && taxSplitBySymbol[h.symbol].lt !== 0 && " / "}
                          {taxSplitBySymbol[h.symbol].lt !== 0 && (
                            <span style={{ color: "var(--tone-good)" }}>LT {taxSplitBySymbol[h.symbol].lt >= 0 ? "+" : ""}{Math.round(taxSplitBySymbol[h.symbol].lt).toLocaleString()}</span>
                          )}
                        </span>
                      )}
                    </>
                  )}
                </div>

                <div className="htCellNum">
                  <span className="htWeight rd-num">{weight.toFixed(1)}%</span>
                </div>

                <div className="htCellVerdict" />

                {/* Inline actions */}
                <div className="htCellActions" onClick={e => e.stopPropagation()}>
                  {confirmDelete === h.symbol ? (
                    <div className="htConfirmDelete">
                      <span className="htConfirmLabel">Remove?</span>
                      <button className="htConfirmYes" onClick={() => handleInlineDelete(h.symbol)}>Yes</button>
                      <button className="htConfirmNo" onClick={() => setConfirmDelete(null)}>No</button>
                    </div>
                  ) : (
                    <div className="htActionBtns">
                      <button className="htActionBtn" title={`Ask Dawo about ${h.symbol}`} onClick={() => askDawo(`Deep dive on ${h.symbol}. How does it look in my portfolio at ${weight.toFixed(1)}%?`)}>
                        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>
                      </button>
                      <button className="htActionBtn htEditBtn" title="Edit position" onClick={() => handleInlineEdit(h)}>
                        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/></svg>
                      </button>
                      <button className="htActionBtn htRemoveBtn" title="Remove position" onClick={() => setConfirmDelete(h.symbol)}>
                        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/></svg>
                      </button>
                    </div>
                  )}
                </div>
              </div>
              {/* Expanded detail row — inline peek at key metrics */}
              {expandedRow === h.symbol && (() => {
                const a = h as any;
                const captureOpen = rd && captureOpenSymbol === h.symbol;
                const hasView = rd && convictionBySymbol[h.symbol]?.status === "authored";
                return (
                <div style={{
                  padding: "10px 16px",
                  background: "var(--card2, var(--card))",
                  borderBottom: "1px solid var(--border)",
                  display: "flex",
                  flexDirection: "column",
                  gap: 10,
                }} onClick={e => e.stopPropagation()}>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "center" }}>
                    {a.pe_fwd != null && <MiniMetric label="P/E" value={Number(a.pe_fwd).toFixed(1)} />}
                    {a.fcf_yield != null && <MiniMetric label="FCF Yield" value={`${(Number(a.fcf_yield) * 100).toFixed(1)}%`} />}
                    {a.revenue_growth != null && <MiniMetric label="Growth" value={`${(Number(a.revenue_growth) * 100).toFixed(0)}%`} />}
                    {a.ebitda_margin != null && <MiniMetric label="Margin" value={`${Number(a.ebitda_margin).toFixed(0)}%`} />}
                    {a.beta != null && <MiniMetric label="Beta" value={Number(a.beta).toFixed(2)} />}
                    {a.piotroski_f != null && <MiniMetric label="Piotroski" value={String(a.piotroski_f)} />}
                    <div style={{ marginLeft: "auto", display: "flex", gap: 6 }}>
                      {/* Capture entry — available, not pushed. A deliberate
                          portfolio capture is "considered" → provenance "pull". */}
                      {rd && (
                        <button
                          type="button"
                          onClick={(e) => { e.stopPropagation(); setCaptureOpenSymbol(captureOpen ? null : h.symbol); }}
                          style={{ padding: "3px 10px", borderRadius: 5, fontSize: "0.68rem", fontWeight: 600, border: `1px solid ${captureOpen ? "var(--border)" : "var(--accent)"}`, background: captureOpen ? "transparent" : "var(--accent-bg)", color: captureOpen ? "var(--text-2)" : "var(--accent)", cursor: "pointer", fontFamily: "inherit" }}
                        >{captureOpen ? "Close" : hasView ? "Update your view" : "Make your call →"}</button>
                      )}
                      <button
                        type="button"
                        onClick={(e) => { e.stopPropagation(); onOpenResearch(h.symbol); }}
                        style={{ padding: "3px 10px", borderRadius: 5, fontSize: "0.68rem", fontWeight: 600, border: "1px solid var(--accent)", background: "var(--accent-bg)", color: "var(--accent)", cursor: "pointer", fontFamily: "inherit" }}
                      >Open Board →</button>
                      <button
                        type="button"
                        onClick={(e) => { e.stopPropagation(); askDawo(`Deep dive on ${h.symbol}`); }}
                        style={{ padding: "3px 10px", borderRadius: 5, fontSize: "0.68rem", fontWeight: 500, border: "1px solid var(--border)", background: "transparent", color: "var(--text-2)", cursor: "pointer", fontFamily: "inherit" }}
                      >Ask Dawo</button>
                    </div>
                  </div>
                  {/* Inline "Record your view" — the user authors the call; on save
                      it broadcasts dawo-conviction-committed → the lens flips live. */}
                  {captureOpen && (
                    <ConvictionCapture
                      symbol={h.symbol}
                      triggerProvenance="pull"
                      onSaved={() => setCaptureOpenSymbol(null)}
                    />
                  )}
                </div>
                );
              })()}
              </div>
            );
  };

  const hasPortfolioForDecisionHeader = holdings.length > 0;
  const hasRealPortfolio = !sampleActive && !isSampleHoldings(holdings) && hasPortfolioForDecisionHeader;
  const showDecisionHeader = !holdingsOnly && (isDemoSession || hasPortfolioForDecisionHeader);
  const handleDecisionCandidateSelect = (candidate: WorkspaceDecisionCandidate) => {
    selectDecisionCandidate(candidate.id);
    const portfolioScope = candidate.type === "theme_cluster" || candidate.type === "risk_driver" || candidate.type === "whole_mix";
    rememberDecisionWorkspace({
      candidateId: candidate.id,
      candidateType: candidate.type,
      title: candidate.title,
      question: candidate.insight?.headline ?? candidate.reason,
      symbols: candidate.symbols,
      symbol: portfolioScope ? null : candidate.symbol ?? candidate.symbols[0] ?? null,
      action: portfolioScope ? "reshape" : null,
      currentWeight: candidate.weightPct != null ? candidate.weightPct / 100 : null,
    });
    try {
      trackEvent("portfolio_decision_candidate_selected", {
        id: candidate.id,
        type: candidate.type,
        action: candidate.action,
        symbol: candidate.symbol ?? null,
        score: candidate.score,
        mode: isDemoSession ? "demo" : "real",
      });
    } catch { /* ignore analytics failures */ }
    if (candidate.type === "research_gap" && candidate.symbol) {
      onOpenResearch(candidate.symbol, {
        source: "holding",
        channel: "portfolio_decision_queue",
        channel_reason: candidate.reason,
        portfolio_tags: ["decision-candidate", "research-gap"],
      });
      return;
    }
    if (typeof window !== "undefined") {
      window.location.hash = "strategy";
    }
  };
  const openDecisionCandidateInPlan = (candidate: WorkspaceDecisionCandidate) => {
    selectDecisionCandidate(candidate.id);
    const portfolioScope = candidate.type === "theme_cluster" || candidate.type === "risk_driver" || candidate.type === "whole_mix";
    rememberDecisionWorkspace({
      candidateId: candidate.id,
      candidateType: candidate.type,
      title: candidate.title,
      question: candidate.insight?.headline ?? candidate.reason,
      symbols: candidate.symbols,
      symbol: portfolioScope ? null : candidate.symbol ?? candidate.symbols[0] ?? null,
      action: portfolioScope ? "reshape" : null,
      currentWeight: candidate.weightPct != null ? candidate.weightPct / 100 : null,
    });
    try {
      trackEvent("portfolio_active_decision_opened_in_plan", {
        id: candidate.id,
        type: candidate.type,
        symbol: candidate.symbol ?? null,
        mode: isDemoSession ? "demo" : "real",
      });
    } catch { /* ignore analytics failures */ }
    if (typeof window !== "undefined") {
      window.location.hash = "strategy";
    }
  };
  const askDecisionCandidate = (candidate: WorkspaceDecisionCandidate) => {
    askDawo(`Why is this portfolio decision worth reviewing first?\n\nDecision: ${candidate.title}\nReason: ${candidate.reason}\nUse my holdings, research coverage, risk, related exposure, and tax context. Research only, not advice.`);
  };

  return (
    <div className="portfolioScreen" ref={rootRef}>
      {demoHandoffNotice}
      {!holdingsOnly && !isDemoSession && (
        <WelcomeCard
          hasRealPortfolio={hasRealPortfolio}
          onOpenGoalSheet={() => {
            if (onSetGoal) onSetGoal();
            else window.location.hash = "goal";
          }}
          onOpenCsvImport={() => setShowCsvImport(true)}
          onOpenQuickCheck={() => setShowManualCheck(true)}
        />
      )}

      {!holdingsOnly && !isDemoSession && showManualCheck && (
        <div className="portfolioManualCheckInline">
          <ManualConcentrationCheck
            variant="app"
            onOpenTaxCostMap={holdings.length > 0 ? onOpenTaxCostMap : undefined}
            onUseData={() => setShowCsvImport(true)}
          />
        </div>
      )}

      {/* ══════════════════════════════════════════
          STICKY HEADER: Summary + Section Tabs
          ══════════════════════════════════════════ */}
      <div className="tabStickyHeader portfolioStickyHeader" ref={stickyHeaderRef} data-tour="portfolio">
        <div className="portfolioTabRow">
          {/* The view title now lives inside SectionNav, to its sections' left —
              which is the shape every tab shares. Positions keeps its own,
              because a flat holdings list has no sections to sit beside. */}
          {holdingsOnly && (
            <span className="viewHeaderTitle rd-display">Positions</span>
          )}
          {!holdingsOnly && (
            /* ScrollHint owns the horizontal scroll + fades the right edge so
               Risk / Findings don't hide offscreen on mobile with no affordance
               (mobile review). The nav is a non-scrolling flex child; its mobile
               overflow-x is dropped in CSS to avoid a double-scroll. */
            <ScrollHint className="portfolioSectionTabsScroller" fadeColor="var(--bg)">
              {/* A plain div, not a <nav>: SectionNav renders its own, and two
                  nested navs is both wrong markup and two things for a screen
                  reader to announce. This wrapper exists only to carry the ref
                  the scroll-spy centres against. */}
              <div className="portfolioSectionTabs" ref={sectionTabsRef}>
                <SectionNav
                  title={holdingsOnly ? VIEW_TITLES.positions : VIEW_TITLES.portfolio}
                  active={activeSection}
                  onSelect={(id) => { setActiveSection(id as SectionId); scrollToSection(id as SectionId); }}
                  items={SECTIONS.map((sec) => ({ key: sec.id, label: sec.label }))}
                />
              </div>
            </ScrollHint>
          )}
          {/* Portfolio value/P&L now lives always-on atop the chat panel (desktop)
              and in the mobile TopNav — see AppLayout headerMetrics (2026-06-16). */}
          {/* Account filter: dropdown fallback for mobile when multi-account.
              Phase Q-demo (2026-05-15) — hidden in demo mode to remove
              the noisy "Primary / DEMO - hash / + Add" picker. */}
          {accounts.length > 1 && !isDemoSession && (
            <select
              className="accountFilter accountFilterMobile"
              value={selectedAccount || ""}
              onChange={e => {
                if (e.target.value === "__add__") {
                  setShowAccountCreate(true);
                } else {
                  setSelectedAccount(e.target.value || null);
                }
              }}
            >
              <option value="">All accounts</option>
              {accounts.map(a => (
                <option key={a} value={a}>{a === "primary" ? "Primary" : (accountNameMap[a] || a)}</option>
              ))}
              {isPro && <option value="__add__">＋ Add Account</option>}
            </select>
          )}
        </div>
      </div>

      {/* ── Account Cards — multi-account only, desktop ──
          Phase Q-demo (2026-05-15) — hidden entirely in demo mode.
          The demo backend creates BOTH a "Primary" placeholder and a
          "DEMO - <hash>" account, so accounts.length is always 2 here.
          The multi-account switcher adds friction to a first-time
          user who's just trying to evaluate the product; in demo the
	          sample 9-stock portfolio IS the only thing that matters. */}
      {accounts.length > 1 && !isDemoSession && (
        <div className="accountCardsDesktop" style={{ padding: "0 0 4px" }}>
          <AccountCards
            accounts={accountSummaries}
            selectedAccount={selectedAccount}
            onSelect={setSelectedAccount}
            onAdd={() => setShowAccountCreate(true)}
            isPro={isPro}
            aggregateValue={metrics?.total_value}
            aggregateHoldings={holdings.length}
          />
        </div>
      )}

      {showDecisionHeader && (
        <>
          <RevisitTriggerCenter compact />
          <PortfolioDecisionInbox
            candidates={decisionCandidates}
            activeId={activeDecisionCandidate?.id ?? null}
            pinnedIds={preferences.pinnedDecisionCandidateIds}
            hiddenCount={hiddenDecisionCandidateCount}
            onSelect={handleDecisionCandidateSelect}
            onPin={(candidate) => pinDecisionCandidate(candidate.id)}
            onUnpin={(candidate) => unpinDecisionCandidate(candidate.id)}
            onHide={(candidate) => hideDecisionCandidate(candidate.id)}
            onRestore={showAllDecisionCandidates}
            onOpenResearch={onOpenResearch}
            onAsk={askDecisionCandidate}
          />
          {activeDecisionCandidate && (
            <PortfolioActiveDecisionLens
              candidate={activeDecisionCandidate}
              holdings={holdings}
              totalValue={totalValue}
              taxSplitBySymbol={taxSplitBySymbol}
              onOpenPlan={() => openDecisionCandidateInPlan(activeDecisionCandidate)}
              onOpenResearch={onOpenResearch}
            />
          )}
          <PortfolioDecisionHeader
            holdings={holdings}
            totalValue={totalValue}
            concentration={concentration}
            taxSplitBySymbol={taxSplitBySymbol}
            isDemo={isDemoSession}
            onOpenResearch={onOpenResearch}
            onAsk={askDawo}
            onOpenTaxCostMap={onOpenTaxCostMap}
          />
          <PortfolioDailyBriefPreview
            isDemo={isDemoSession}
            holdingsCount={holdings.length}
            onAsk={askDawo}
          />
        </>
      )}

      {/* Data warming banner — below sticky header so it's never overlapped */}
      {!holdingsOnly && dataWarming && (
        <div className="dataWarmingBanner">
          <span className="dataWarmingSpinner" />
          {isDemoSession
            ? "Preparing sample reads, health, and holdings… The portfolio will fill in momentarily."
            : "Setting up your portfolio data… Some metrics may take a moment to appear."}
        </div>
      )}

      {/* All non-holdings sections — hidden when holdingsOnly */}
      {!holdingsOnly && <>

      {/* The ACC strip is gone from this tab (2026-08-26). "Make your first
          call · 0 of 8 holdings" said the same thing as Today's "8 holdings you
          have not recorded a view on", and Today is where that belongs — it is
          the surface that asks whether anything you decided has stopped being
          true. Two places asking for the same first decision is one place too
          many, and this tab opens on the performance chart instead. */}

      <section className="strategySection portfolioOverviewSection portfolioScrollAnchor" ref={overviewRef}>
        <h2 className="strategySectionTitle rd-display">What changed</h2>
        <PerformanceChart
          onUploadCSV={onUploadCSV}
          // 2026-05-19 — keep PerformanceSection's tiles in sync with
          // the chart's window. PerformanceChart fires this each time
          // its `load()` resolves; PortfolioScreen stores the payload
          // in `livePerfData` and threads it to PerformanceSection.
          onPerfDataLoaded={setLivePerfData}
        />
        {/* 2026-05-19 — Performance metrics + monthly heatmap moved
            inline here (was a separate "Performance" section). The
            sparkline duplication is gone — PerformanceChart owns the
            visualization, PerformanceSection owns the numbers.
            divYield comes from xray.income (was on Snapshot's Key
            Metrics row pre-merge). */}
        {/* Why the line did what it did. A symbol page already explains its own
            chart; the portfolio chart offered a line and nothing else, so the
            most common question anyone has looking at it had no answer on the
            screen. */}
        <WhatMovedYou />

        <PerformanceSection
          perfData={livePerfData ?? perfData}
          divYield={xray?.income?.div_yield ?? null}
          totalValue={totalValue}
          onAskDawo={askDawo}
        />
      </section>

      {/* 2026-06-14 — "Research worth a look" teaser moved to the Today surface
          (#updates), its daily home. Portfolio stays focused on holdings. */}

      {/* ══════════════════════════════════════════
          SECTION 3: WHAT MATTERS SCORECARD
          ══════════════════════════════════════════ */}
      <section className="strategySection portfolioScrollAnchor" ref={healthRef}>
        <h2 className="strategySectionTitle rd-display">What matters</h2>
        <WorkspaceReadPanel
          read={workspace.read}
          onAsk={() => askDawo(`${workspace.read.question}\n\nUse my portfolio, current research coverage, risk metrics, and planning context to explain what I should understand next. Research only, not advice.`)}
        />
        <div className="portfolioImpactSummary" aria-label="Portfolio impact in dollars">
          <div>
            <span>Capital in focus</span>
            <strong className="rd-num">{capitalInFocus != null ? compactMoney(capitalInFocus) : "—"}</strong>
            <p>{activeDecisionCandidate?.title ?? "Choose a decision to see the capital affected"}</p>
          </div>
          <div>
            <span>Largest position</span>
            <strong className="rd-num">{largestPositionDollars != null ? compactMoney(largestPositionDollars) : "—"}</strong>
            <p>{largestPositionLabel}</p>
          </div>
          <div>
            <span>Typical bad-day estimate</span>
            <strong className="rd-num">{dailyDownsideDollars != null ? compactMoney(dailyDownsideDollars) : "—"}</strong>
            <p>{dailyDownsideDollars != null ? "At current portfolio value" : "Waiting for enough price history"}</p>
          </div>
        </div>
        <details className="portfolioMeasurementDetails">
          <summary>
            <span>How Dawo measured this</span>
            <b>{healthMetricTiles.length} diagnostics</b>
          </summary>
          <div className="portfolioMeasurementDetailsBody">
            <div className="portfolioMeasurementLead">
              <p>Dawo leads with {leadHealthMetric.id.replace("_", " ")} because {leadHealthMetric.reason}</p>
              <button
                type="button"
                onClick={() => {
                  if (preferences.pinnedHealthMetric === leadHealthMetric.id) clearHealthMetricPin();
                  else pinHealthMetric(leadHealthMetric.id);
                }}
              >
                {preferences.pinnedHealthMetric === leadHealthMetric.id ? "Let Dawo choose" : "Keep this first"}
              </button>
            </div>
            <div className="healthScorecard">
              {healthMetricTiles.map((item) => item.node)}
            </div>
            <p className="portfolioMeasurementMethod">
              VaR and correlation use daily close history. When that is unavailable, Dawo uses one-year volatility and drawdown. Low measured beta is not treated as defensive when concentration is high.
            </p>
          </div>
        </details>
        {/* CTA plan 2b — the Health scorecard was a dead-end (read six tiles,
            no next move). Mount the same Ask/Challenge footer the diagnostic
            sections use, with a portfolio-health-level prompt. rd-gated;
            research/second-opinion framing, never trade advice. */}
        {rd && (
          <PortfolioSectionAsk
            ask="What stands out in my portfolio's health — concentration, valuation, quality, risk?"
            challenge="Push back on Dawo's read of my portfolio health."
            onAsk={askDawo}
          />
        )}
      </section>

      <section id="holdings-coverage" ref={coverageRef} className="strategySection portfolioScrollAnchor">
        <h2 className="strategySectionTitle rd-display">Holdings &amp; reads</h2>
        <CoverageTable onOpen={(sym) => onOpenResearch?.(sym)} fallbackHoldings={holdings} isDemo={isDemoSession} />
      </section>

      {/* ══════════════════════════════════════════
          DIAGNOSTIC BLOCK (Performance / Exposure / Risk / Findings)
          ─────────────────────────────────────────────────────────
          2026-05-19 — Portfolio + Analysis merged. AnalysisTerminal
          renders in `embedded` mode here, contributing the four
          diagnostic sections without its own jump-bar or snapshot.
          Each div carries an id ("performance", "exposure", "risk",
          "findings") so this screen's active-section tracker can pick
          them up and the jump-bar can scroll to them.
          The old Portfolio Allocation section is gone — its donuts
          live inside AnalysisTerminal's Exposure section, which is
          materially the same view.
          ══════════════════════════════════════════ */}
      <AnalysisTerminal
        embedded
        onOpenResearch={onOpenResearch}
        onDataReady={onAnalysisDataReady}
      />
      {/* Trailing scroll room so the last section tabs (Risk / Findings) can
          scroll their heading up under the sticky tab bar. */}
      <div aria-hidden style={{ height: "50vh", flexShrink: 0 }} />
      </>}

      {/* ══════════════════════════════════════════
          SECTION 6: HOLDINGS TABLE
          ══════════════════════════════════════════ */}
      <section className="strategySection" ref={holdingsRef} style={holdingsOnly ? undefined : { display: "none" }}>
        <div className="holdingsTableHeader" style={holdingsOnly ? { flexWrap: "wrap", maxWidth: "100%", overflow: "hidden" } : undefined}>
          {!holdingsOnly && <h2 className="strategySectionTitle rd-display">Holdings</h2>}
          <div className="holdingsHeaderRight">
            <div className="portfolioActionBtns">
              <button className="portfolioActionBtn" onClick={() => { setShowAddForm(p => !p); setBulkEditMode(false); }}>
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
                Add
              </button>
              <button className="portfolioActionBtn" onClick={() => { if (bulkEditMode) { setBulkEditMode(false); setBulkEdits({}); } else enterBulkEdit(); }}>
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/></svg>
                {bulkEditMode ? "Cancel Edit" : "Bulk Edit"}
              </button>
              <button className="portfolioActionBtn" onClick={() => setShowCsvImport(true)}>
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>
                Import CSV
              </button>
              <button className="portfolioActionBtn" onClick={handleExport}>
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>
                Export CSV
              </button>
              <button className="portfolioActionBtn" onClick={handleExportMemo} title="Download a portfolio review memo (.md) — holdings, concentration, attention items, scenarios with the figures">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/></svg>
                Review memo
              </button>
            </div>
            <div className="holdingsViewToggle">
              <button
                className={`holdingsViewBtn ${holdingsView === "all" ? "holdingsViewBtnActive" : ""}`}
                onClick={() => { setHoldingsView("all"); setSortKey("weight"); }}
              >All</button>
              <button
                className={`holdingsViewBtn ${holdingsView === "day" ? "holdingsViewBtnActive" : ""}`}
                onClick={() => { setHoldingsView("day"); setSortKey("dayChange"); setSortDir("desc"); }}
              >Day</button>
            </div>
            <input
              type="text"
              className="holdingsSearch"
              placeholder="Filter by symbol or sector..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
            />
          </div>
        </div>

        {/* Inline add position form */}
        {showAddForm && (
          <div className="addPositionRow">
            <input className="addPositionInput" placeholder="Symbol" value={addSymbol} onChange={e => setAddSymbol(e.target.value.toUpperCase())} style={{ width: 80 }} />
            <input className="addPositionInput" placeholder="Shares" type="number" value={addQty} onChange={e => setAddQty(e.target.value)} />
            <input className="addPositionInput" placeholder="Avg cost" type="number" step="0.01" value={addCost} onChange={e => setAddCost(e.target.value)} />
            <button className="addPositionBtn" disabled={!addSymbol || !addQty || addingSaving} onClick={handleAddPosition}>
              {addingSaving ? "..." : "Add"}
            </button>
            <button className="hdCancelBtn" onClick={() => setShowAddForm(false)} style={{ padding: "6px 10px", fontSize: "0.75rem" }}>Cancel</button>
          </div>
        )}

        {/* Bulk edit toolbar */}
        {bulkEditMode && (
          <div className="bulkEditToolbar">
            <span>Editing {Object.keys(bulkEdits).length} positions</span>
            <button className="addPositionBtn" disabled={bulkSaving} onClick={handleBulkSave}>
              {bulkSaving ? "Saving..." : "Save All"}
            </button>
            <button className="hdCancelBtn" onClick={() => { setBulkEditMode(false); setBulkEdits({}); }} style={{ padding: "6px 10px", fontSize: "0.75rem" }}>
              Cancel
            </button>
          </div>
        )}

        {/* Desktop table */}
        <div className="htGrid">
          <div className="htHeaderRow">
            <button className="htHeaderCell htCellSymbol" onClick={() => handleSort("symbol")}>
              Symbol{sortIndicator("symbol")}
            </button>
            <button className="htHeaderCell htCellPrice" onClick={() => handleSort("dayChange")}>
              Price{sortIndicator("dayChange")}
            </button>
            <button className="htHeaderCell htCellQty" onClick={() => handleSort("qty")}>
              Qty{sortIndicator("qty")}
            </button>
            <button className="htHeaderCell htCellNum" onClick={() => handleSort("value")}>
              {bulkEditMode || editingSymbol ? "Shares" : "Value"}{!bulkEditMode && !editingSymbol ? sortIndicator("value") : ""}
            </button>
            <button className="htHeaderCell htCellNum" onClick={() => handleSort(holdingsView === "day" ? "dayChange" : "pnl")}>
              {bulkEditMode || editingSymbol ? "Avg Cost" : holdingsView === "day" ? "Day P&L" : "P&L"}{!bulkEditMode && !editingSymbol ? sortIndicator(holdingsView === "day" ? "dayChange" : "pnl") : ""}
            </button>
            <button className="htHeaderCell htCellNum" onClick={() => handleSort("weight")}>
              Weight{sortIndicator("weight")}
            </button>
            <div className="htHeaderCell htCellVerdict" />
            <div className="htHeaderCell htCellActions"></div>
          </div>

          {/* Grouped holdings by account in aggregate view */}
          {!selectedAccount && accounts.length > 1 ? (() => {
            const grouped = new Map<string, typeof sorted>();
            for (const h of sorted) {
              const acct = (h as any).account_id || "primary";
              if (!grouped.has(acct)) grouped.set(acct, []);
              grouped.get(acct)!.push(h);
            }
            const TAX_FREE_SET = new Set(["roth_ira", "hsa", "529", "isa", "lisa", "tax_free_intl"]);
            const TAX_DEFERRED_SET = new Set(["traditional_ira", "401k", "403b", "sipp", "tax_deferred_intl"]);
            const TYPE_LABEL: Record<string, string> = {
              taxable: "Taxable", traditional_ira: "Trad. IRA", roth_ira: "Roth IRA",
              "401k": "401(k)", "403b": "403(b)", hsa: "HSA", "529": "529",
              isa: "ISA", sipp: "SIPP", lisa: "Lifetime ISA", gia: "GIA", pea: "PEA",
              trust: "Trust", joint: "Joint", custodial: "Custodial",
              tax_deferred_intl: "Tax-Deferred", tax_free_intl: "Tax-Free", other: "Other",
            };
            return Array.from(grouped.entries()).map(([acct, items]) => {
              const acctType = accountTypeMap[acct] || "taxable";
              const acctName = acct === "primary" ? "Primary" : (accountNameMap[acct] || acct);
              const badgeColor = TAX_FREE_SET.has(acctType) ? "#22c55e" : TAX_DEFERRED_SET.has(acctType) ? "#eab308" : "var(--muted)";
              const acctTotal = items.reduce((s, h) => s + (h.mkt_value || 0), 0);
              return (
                <div key={acct}>
                  <div style={{
                    display: "flex", alignItems: "center", gap: 8,
                    padding: "8px 12px 4px", marginTop: 8,
                    borderBottom: "1px solid var(--border-soft, #333)",
                  }}>
                    <span style={{ fontWeight: 600, fontSize: "0.82rem", color: "var(--text)" }}>{acctName}</span>
                    <span style={{
                      fontSize: "0.68rem", fontWeight: 500, padding: "1px 8px",
                      borderRadius: 10, border: `1px solid ${badgeColor}33`,
                      background: `${badgeColor}11`, color: badgeColor,
                    }}>
                      {TYPE_LABEL[acctType] || acctType}
                    </span>
                    <span className="rd-num" style={{ marginLeft: "auto", fontSize: "0.8rem", fontWeight: 600, color: "var(--text)" }}>
                      ${acctTotal.toLocaleString(undefined, { maximumFractionDigits: 0 })}
                    </span>
                  </div>
                  {items.map(renderHoldingRow)}
                </div>
              );
            });
          })() : sorted.map(renderHoldingRow)}
        </div>

        {/* Mobile card layout */}
        <div className="htMobileList">
          {sorted.map((h) => {
            const price = h.price || h.mkt_price || 0;
            const dayPct = h.day_change_pct;
            const hasDayChange = dayPct != null;
            const pnl = h.unrealized_pnl || 0;

            return (
              <div key={h.symbol} className="htMobileCard" onClick={() => onHoldingClick(h)}>
                <div className="htMobileTop">
                  <div className="htMobileLeft">
                    <span className="htSymbol">{h.symbol}</span>
                    <span className="htSector">{h.sector || ""}</span>
                  </div>
                  <div className="htMobileRight">
                    <span className="htPrice rd-num">${price.toFixed(2)}</span>
                    <span className={`htDayChange rd-num ${hasDayChange ? ((dayPct || 0) >= 0 ? "positive" : "negative") : ""}`}>
                      {hasDayChange ? `${(dayPct || 0) >= 0 ? "+" : ""}${(dayPct || 0).toFixed(2)}%` : "\u2014"}
                    </span>
                  </div>
                </div>
                <div className="htMobileBottom">
                  <span className="htShares rd-num">${(h.mkt_value || 0).toLocaleString(undefined, { maximumFractionDigits: 0 })} \u00B7 {(h.qty || 0).toFixed(1)} shares</span>
                  {h.avg_cost ? <span className="htAvgCost rd-num">Avg ${h.avg_cost.toFixed(2)}</span> : null}
                  <span className={`htPnl rd-num ${pnl >= 0 ? "positive" : "negative"}`}>
                    {pnl >= 0 ? "+$" : "-$"}{Math.abs(pnl).toLocaleString(undefined, { maximumFractionDigits: 0 })}
                  </span>
                  {rd && convictionBySymbol[h.symbol] && (
                    <ConvictionLens
                      status={convictionBySymbol[h.symbol].status}
                      action={convictionBySymbol[h.symbol].action}
                      compact
                    />
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* CSV Import Modal */}
      {showCsvImport && (
        <CsvUploadModal
          busy={false}
          onUpload={async (file: File, mode?: string, accountId?: string | null) => {
            const response = await portfolioImportCsv(file, accountId ?? undefined, mode);
            dismissDemoHandoff();
            window.dispatchEvent(new Event("portfolio-imported"));
            window.dispatchEvent(new Event("portfolio-real-imported"));
            await refreshHoldings();
            return response;
          }}
          onClose={() => setShowCsvImport(false)}
          planTier={planTier || undefined}
          accounts={accounts}
        />
      )}

      {/* Account creation modal */}
      {showAccountCreate && (
        <AccountCreateModal
          onCreated={(newId) => {
            setShowAccountCreate(false);
            setAccounts(prev => [...prev, newId]);
            setSelectedAccount(newId);
            showToast("Account created");
          }}
          onClose={() => setShowAccountCreate(false)}
        />
      )}

      {/* Toast notification */}
      {toastMsg && <div className="portfolioToast">{toastMsg}</div>}
    </div>
  );
}

function MiniMetric({ label, value }: { label: string; value: string }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 1 }}>
      <span className="rd-sechead" style={{ fontSize: "0.54rem", fontWeight: 600, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.04em" }}>{label}</span>
      <span className="rd-num" style={{ fontSize: "0.76rem", fontWeight: 600, fontVariantNumeric: "tabular-nums", color: "var(--text)" }}>{value}</span>
    </div>
  );
}

function PortfolioDecisionInbox({
  candidates,
  activeId,
  pinnedIds = [],
  hiddenCount = 0,
  onSelect,
  onPin,
  onUnpin,
  onHide,
  onRestore,
  onOpenResearch,
  onAsk,
}: {
  candidates: WorkspaceDecisionCandidate[];
  activeId: string | null;
  pinnedIds?: string[];
  hiddenCount?: number;
  onSelect: (candidate: WorkspaceDecisionCandidate) => void;
  onPin: (candidate: WorkspaceDecisionCandidate) => void;
  onUnpin: (candidate: WorkspaceDecisionCandidate) => void;
  onHide: (candidate: WorkspaceDecisionCandidate) => void;
  onRestore: () => void;
  onOpenResearch: (symbol: string, context?: ResearchContext) => void;
  onAsk: (candidate: WorkspaceDecisionCandidate) => void;
}) {
  if (candidates.length === 0 && hiddenCount === 0) return null;
  const pinned = new Set(pinnedIds);
  const lead = candidates[0];
  const priorityCandidates = candidates.slice(0, 3);
  const reviewCandidates = candidates.slice(3);
  return (
    <section className="portfolioDecisionInbox" aria-label="Portfolio decisions worth reviewing">
      <div className="portfolioDecisionInboxHeader">
        <div className="portfolioDecisionInboxCopy">
          <div className="portfolioDecisionInboxKicker">Decisions worth reviewing</div>
          <h2 className="portfolioDecisionInboxTitle rd-display">
            What did Dawo find that can change a decision?
          </h2>
          <p className="portfolioDecisionInboxText">
            Ranked by what is new, material, decision-relevant, and supported by the available data.
            {lead?.insight ? ` Start here: ${lead.insight.headline}` : lead ? ` Start with ${lead.title}.` : ""}
          </p>
        </div>
        <div className="portfolioDecisionInboxAside">
          <span>Choose a finding. Decisions and Research adapt around the question it raises.</span>
          {hiddenCount > 0 && (
            <button type="button" className="portfolioDecisionInboxGhost" onClick={onRestore}>
              Restore {hiddenCount}
            </button>
          )}
        </div>
      </div>

      {candidates.length === 0 ? (
        <div className="portfolioDecisionInboxEmpty">
          All current suggestions are set aside. Restore them when you want Dawo to rebuild the starting queue.
        </div>
      ) : (
        <>
          <div className="portfolioDecisionGroupLabel">
            <strong>Needs attention</strong>
            <span>The three decisions most likely to change the portfolio.</span>
          </div>
          <div className="portfolioDecisionInboxGrid" role="list" aria-label="Top three portfolio decisions">
            {priorityCandidates.map((candidate, index) => {
              const active = activeId === candidate.id;
              const isPinned = pinned.has(candidate.id);
              const actionLabel = candidate.type === "research_gap" ? "Open read" : candidate.actionLabel;
              return (
                <article
                  key={candidate.id}
                  role="listitem"
                  className={`portfolioDecisionCard${active ? " portfolioDecisionCardActive" : ""}`}
                >
                  <div className="portfolioDecisionCardTop">
                    <div>
                      <div className="portfolioDecisionCardKicker">
                        {index === 0 ? "Most decision-changing" : `Priority ${index + 1}`}
                      </div>
                      <h3 className="portfolioDecisionCardTitle">{candidate.title}</h3>
                    </div>
                    {active && <span className="portfolioDecisionCardBadge">Selected</span>}
                    {isPinned && <span className="portfolioDecisionCardBadge">Kept first</span>}
                  </div>
                  <p className="portfolioDecisionCardReason">
                    {candidate.insight?.headline ?? candidate.reason}
                  </p>
                  {candidate.insight && (
                    <p className="portfolioDecisionCardConsequence">{candidate.insight.whyItMatters}</p>
                  )}
                  <div className="portfolioDecisionEvidence">
                    {candidate.evidence.slice(0, 3).map((item) => (
                      <span
                        key={`${candidate.id}-${item.label}`}
                        className={`portfolioDecisionEvidenceChip portfolioDecisionEvidenceChip-${item.tone}`}
                        title={item.detail}
                      >
                        {item.label}: <b>{item.value}</b>
                      </span>
                    ))}
                  </div>
                  {candidate.insight && (
                    <InsightFeedback
                      insightId={candidate.insight.id}
                      surface="portfolio"
                      score={candidate.insight.score}
                    />
                  )}
                  <div className="portfolioDecisionCardActions">
                    <button type="button" className="portfolioDecisionActionPrimary" onClick={() => onSelect(candidate)}>
                      {active ? "Open in Decisions" : actionLabel}
                    </button>
                    {candidate.symbol && candidate.type !== "research_gap" && (
                      <button
                        type="button"
                        className="portfolioDecisionActionSecondary"
                        onClick={() => onOpenResearch(candidate.symbol!, {
                          source: "holding",
                          channel: "portfolio_decision_queue",
                          channel_reason: candidate.reason,
                          portfolio_tags: ["decision-candidate"],
                        })}
                      >
                        Open read
                      </button>
                    )}
                    <details className="portfolioDecisionMore">
                      <summary>More</summary>
                      <div className="portfolioDecisionMoreMenu">
                        <button type="button" onClick={() => onAsk(candidate)}>Ask why</button>
                        <button type="button" onClick={() => isPinned ? onUnpin(candidate) : onPin(candidate)}>
                          {isPinned ? "Let Dawo choose" : "Keep first"}
                        </button>
                        <button type="button" onClick={() => onHide(candidate)}>Not now</button>
                      </div>
                    </details>
                  </div>
                </article>
              );
            })}
          </div>
          {reviewCandidates.length > 0 && (
            <details className="portfolioReviewQueue">
              <summary>
                <span>Review queue</span>
                <b>{reviewCandidates.length}</b>
                <small>Useful context, not an immediate decision</small>
              </summary>
              <div className="portfolioReviewQueueList" role="list" aria-label="Portfolio review queue">
                {reviewCandidates.map((candidate) => (
                  <div key={candidate.id} className="portfolioReviewQueueRow" role="listitem">
                    <div>
                      <strong>{candidate.title}</strong>
                      <span>{candidate.insight?.headline ?? candidate.reason}</span>
                    </div>
                    <button type="button" onClick={() => onSelect(candidate)}>{candidate.actionLabel}</button>
                  </div>
                ))}
              </div>
            </details>
          )}
        </>
      )}
    </section>
  );
}

function portfolioActiveDecisionCopy(candidate: WorkspaceDecisionCandidate): {
  title: string;
  body: string;
  planLabel: string;
} {
  const symbol = candidate.symbol ?? candidate.symbols[0] ?? "this holding";
  if (candidate.insight) {
    return {
      title: candidate.insight.headline,
      body: candidate.insight.whyItMatters,
      planLabel: candidate.type === "theme_cluster" ? "Work the cluster" : candidate.type === "whole_mix" ? "Shape the mix" : "Test the decision",
    };
  }
  if (candidate.type === "single_name") {
    return {
      title: `${symbol} is the portfolio decision in focus.`,
      body: "Treat the rest of this page as evidence for one question: how much of this company should still be owned on purpose?",
      planLabel: "Size it in Decisions",
    };
  }
  if (candidate.type === "research_gap") {
    return {
      title: `${symbol} needs a current view before the portfolio decision is trusted.`,
      body: "The position is already material enough that the read should come before a saved target, route, or watch rule.",
      planLabel: "Carry to Decisions",
    };
  }
  if (candidate.type === "theme_cluster") {
    return {
      title: "This decision may be about related exposure, not one ticker.",
      body: "Read the grouped names together, then decide whether to reduce the cluster, rotate within it, or keep it as intentional exposure.",
      planLabel: "Work the cluster",
    };
  }
  if (candidate.type === "risk_driver") {
    return {
      title: "The risk behavior is the active decision.",
      body: "Use the portfolio facts below to decide whether the current risk profile is intentional, then price a route only if it should change.",
      planLabel: "Work the risk",
    };
  }
  return {
    title: "The whole portfolio mix is the active decision.",
    body: "Use the health and exposure sections as inputs to the target mix, then test the mix and historical behavior in Decisions.",
    planLabel: "Shape the mix",
  };
}

function PortfolioActiveDecisionLens({
  candidate,
  holdings,
  totalValue,
  taxSplitBySymbol,
  onOpenPlan,
  onOpenResearch,
}: {
  candidate: WorkspaceDecisionCandidate;
  holdings: EnrichedHolding[];
  totalValue: number;
  taxSplitBySymbol?: Record<string, { st: number; lt: number }>;
  onOpenPlan: () => void;
  onOpenResearch: (symbol: string, context?: ResearchContext) => void;
}) {
  const copy = portfolioActiveDecisionCopy(candidate);
  const symbols = candidate.symbols.map((symbol) => symbol.toUpperCase()).filter(Boolean).slice(0, 6);
  const bySymbol = new Map(holdings.map((holding) => [(holding.symbol || "").toUpperCase(), holding]));
  const selectedHoldings = symbols
    .map((symbol) => bySymbol.get(symbol))
    .filter((holding): holding is EnrichedHolding => Boolean(holding));
  const combinedValue = selectedHoldings.reduce((sum, holding) => sum + Number(holding.mkt_value || 0), 0);
  const combinedWeight = selectedHoldings.reduce((sum, holding) => sum + holdingWeightPct(holding, totalValue), 0);
  const routeVisible = symbols.filter((symbol) => {
    const split = taxSplitBySymbol?.[symbol];
    return split && (split.st !== 0 || split.lt !== 0);
  });
  const primarySymbol = candidate.symbol ?? symbols[0] ?? null;
  const weightValue = combinedWeight > 0
    ? pct(combinedWeight, 1)
    : candidate.weightPct != null
      ? pct(candidate.weightPct, 1)
      : "—";
  const valueLabel = combinedValue > 0
    ? compactMoney(combinedValue)
    : selectedHoldings.length === 0 && candidate.weightPct != null && totalValue > 0
      ? compactMoney((candidate.weightPct / 100) * totalValue)
      : "—";
  const routeValue = symbols.length === 0
    ? "—"
    : routeVisible.length > 0
      ? `${routeVisible.length}/${symbols.length} visible`
      : "Check lots";
  const researchValue = candidate.type === "research_gap"
    ? "Read first"
    : candidate.type === "whole_mix"
      ? `${symbols.length || holdings.length} names`
      : symbols.length > 1
        ? `${symbols.length} names`
        : primarySymbol ?? "Read";

  const openSymbol = (symbol: string) => {
    onOpenResearch(symbol, {
      source: "holding",
      channel: "portfolio_active_decision_lens",
      channel_reason: candidate.reason,
      portfolio_tags: ["active-decision", candidate.type],
      why_now: `${candidate.title}: ${candidate.reason}`,
      weight_pct: holdingWeightPct(bySymbol.get(symbol), totalValue),
      mkt_value: bySymbol.get(symbol)?.mkt_value ?? undefined,
    });
  };

  return (
    <section className="portfolioActiveDecisionLens" aria-label="Active portfolio decision">
      <div className="portfolioActiveDecisionMain">
        <div className="portfolioActiveDecisionKicker">Active decision lens</div>
        <h2 className="portfolioActiveDecisionTitle rd-display">{copy.title}</h2>
        <p className="portfolioActiveDecisionBody">{copy.body}</p>
        <p className="portfolioActiveDecisionReason">{candidate.reason}</p>
        {candidate.evidence.length > 0 && (
          <div className="portfolioActiveDecisionEvidence">
            {candidate.evidence.slice(0, 4).map((item) => (
              <span
                key={`${candidate.id}-lens-${item.label}`}
                className={`portfolioDecisionEvidenceChip portfolioDecisionEvidenceChip-${item.tone}`}
                title={item.detail}
              >
                {item.label}: <b>{item.value}</b>
              </span>
            ))}
          </div>
        )}
      </div>

      <div className="portfolioActiveDecisionFacts">
        <PortfolioDecisionLensFact
          label={candidate.type === "whole_mix" ? "Frame" : "Portfolio weight"}
          value={candidate.type === "whole_mix" ? "Whole mix" : weightValue}
          body={symbols.length > 1 ? `${symbols.slice(0, 4).join(", ")}${symbols.length > 4 ? "..." : ""}` : "Current portfolio share"}
        />
        <PortfolioDecisionLensFact
          label="Capital at work"
          value={valueLabel}
          body={combinedValue > 0 ? "Held value tied to this decision" : "Estimated from current weight when available"}
        />
        <PortfolioDecisionLensFact
          label="Tax route data"
          value={routeValue}
          body={routeVisible.length > 0 ? `${routeVisible.slice(0, 3).join(", ")} lot data visible` : "Lot visibility matters before a sell route"}
        />
        <PortfolioDecisionLensFact
          label="Research next"
          value={researchValue}
          body={candidate.type === "whole_mix" ? "Use reads to decide what deserves capital" : "Open the read before writing the final record"}
        />
      </div>

      <div className="portfolioActiveDecisionActions">
        <button type="button" className="portfolioActiveDecisionPrimary" onClick={onOpenPlan}>
          {copy.planLabel}
        </button>
        {primarySymbol && candidate.type !== "whole_mix" && (
          <button type="button" className="portfolioActiveDecisionSecondary" onClick={() => openSymbol(primarySymbol)}>
            Open {primarySymbol} read
          </button>
        )}
        {symbols.length > 1 && (
          <div className="portfolioActiveDecisionNames" aria-label="Names in this decision">
            {symbols.slice(0, 5).map((symbol) => (
              <button key={symbol} type="button" onClick={() => openSymbol(symbol)}>
                {symbol}
              </button>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}

function PortfolioDecisionLensFact({ label, value, body }: { label: string; value: string; body: string }) {
  return (
    <div className="portfolioActiveDecisionFact">
      <span>{label}</span>
      <strong className="rd-num">{value}</strong>
      <p>{body}</p>
    </div>
  );
}

function WorkspaceReadPanel({ read, onAsk }: { read: WorkspaceRead; onAsk: () => void }) {
  return (
    <div
      style={{
        border: "1px solid var(--border-soft)",
        borderRadius: 8,
        background: "var(--card2)",
        padding: "12px",
        display: "grid",
        gap: 10,
        margin: "0 0 12px",
      }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12, flexWrap: "wrap" }}>
        <div style={{ display: "grid", gap: 5, minWidth: 260, flex: "1 1 420px" }}>
          <h3 style={{ margin: 0, fontSize: "1rem", lineHeight: 1.35, color: "var(--text)", fontWeight: 760 }}>
            {read.headline}
          </h3>
          <p style={{ margin: 0, color: "var(--text-2)", fontSize: "var(--fs-app-small, 0.84rem)", lineHeight: 1.55, maxWidth: "78ch" }}>
            {read.summary}
          </p>
          <p style={{ margin: 0, color: "var(--muted)", fontSize: "var(--fs-app-small, 0.78rem)", lineHeight: 1.45 }}>
            {read.next}
          </p>
        </div>
        <button
          type="button"
          onClick={onAsk}
          style={{
            appearance: "none",
            border: "1px solid var(--accent-border, rgba(26,143,212,0.32))",
            background: "var(--accent-bg, rgba(26,143,212,0.12))",
            color: "var(--accent-text)",
            borderRadius: 999,
            padding: "7px 12px",
            fontSize: "0.76rem",
            fontWeight: 740,
            cursor: "pointer",
            whiteSpace: "nowrap",
          }}
        >
          Ask Dawo
        </button>
      </div>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        {read.insights.slice(0, 3).map((insight) => (
          <div
            key={`${insight.label}:${insight.value}`}
            title={insight.detail}
            style={{
              display: "grid",
              gap: 2,
              border: "1px solid var(--border-soft)",
              borderRadius: 8,
              background: workspaceInsightBackground(insight.tone),
              color: workspaceInsightColor(insight.tone),
              padding: "7px 9px",
              minWidth: 150,
              flex: "1 1 150px",
            }}
          >
            <span style={{ fontSize: "0.62rem", fontWeight: 740, textTransform: "uppercase", letterSpacing: "0.04em" }}>
              {insight.label}
            </span>
            <span className="rd-num" style={{ fontSize: "0.86rem", fontWeight: 760 }}>
              {insight.value}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

function workspaceInsightBackground(tone: WorkspaceRead["insights"][number]["tone"]): string {
  if (tone === "good") return "var(--tone-good-bg-1)";
  if (tone === "warn") return "var(--tone-warn-bg)";
  if (tone === "bad") return "var(--tone-bad-bg)";
  if (tone === "focus") return "var(--accent-bg, rgba(26,143,212,0.12))";
  return "var(--card)";
}

function workspaceInsightColor(tone: WorkspaceRead["insights"][number]["tone"]): string {
  if (tone === "good") return "var(--tone-good)";
  if (tone === "warn") return "var(--tone-warn)";
  if (tone === "bad") return "var(--tone-bad)";
  if (tone === "focus") return "var(--accent-text)";
  return "var(--text-2)";
}

// ── ConvictionLens — the per-holding STATUS chip (ACC / wedge, Batch 1) ────
// REPORTS whether the user has authored a view on this name. It is a calm
// status read, NOT a prompt — it never says "make a call!" on every row.
//   authored → "Your view: {Hold/Add/Trim/Exit} · authored" (tone-good dot)
//   revisit  → "Revisit firing"                              (tone-warn dot)
//   open     → "Open question"                               (tone-info dot)
//   none     → "No view yet"                                 (muted — not red)
// One compact line, designed to sit beside Dawo's verdict without crowding.
const STANCE_LABEL: Record<string, string> = { hold: "Hold", add: "Add", trim: "Trim", exit: "Exit" };
function ConvictionLens({
  status,
  action,
  compact,
}: {
  status: "authored" | "revisit" | "open" | "none";
  action?: string;
  /** Tighter type on the mobile card / dense rows. */
  compact?: boolean;
}) {
  let dot = "var(--muted)";
  let color = "var(--muted)";
  let label = "No view yet";
  if (status === "authored") {
    dot = "var(--tone-good)";
    color = "var(--text-2)";
    label = `Your view: ${(action && STANCE_LABEL[action]) || "recorded"} · authored`;
  } else if (status === "revisit") {
    dot = "var(--tone-warn)";
    color = "var(--tone-warn)";
    label = "Revisit firing";
  } else if (status === "open") {
    dot = "var(--tone-info)";
    color = "var(--text-2)";
    label = "Open question";
  }
  return (
    <span
      className="htConvictionLens"
      title="Your conviction status — you author the view, Dawo keeps the record"
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: 5,
        fontSize: compact ? "0.62rem" : "0.66rem",
        fontWeight: 500,
        color,
        lineHeight: 1.2,
        whiteSpace: "nowrap",
        maxWidth: "100%",
        overflow: "hidden",
        textOverflow: "ellipsis",
      }}
    >
      <span
        aria-hidden
        style={{ flexShrink: 0, width: 5, height: 5, borderRadius: "50%", background: dot }}
      />
      {label}
    </span>
  );
}
