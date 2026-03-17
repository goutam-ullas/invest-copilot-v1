"use client";

import { type CSSProperties, Suspense, useEffect, useMemo, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import {
  screenerLatest,
  screenerLatestMeta,
  getScreenerConfig,
  updateScreenerConfig,
  runScreener,
  symbolLookup,
  advisorSetScreener,
  createAnalystAgentSession,
  postAnalystAgentMessage,
  generateAnalystAgentArtifact,
  runAnalystAgent,

  // Analyst
  analystLatestBundle,
  analystResearch,
  runAnalystPipeline,
  getAnalystConfig,
  updateAnalystConfig,
  ideasToday,
  analystChanges,
  getRunState,
  userStrategyPlan,
  userStrategyLatest,
  userAnalystRun,
  userRecommendationsLatest,
  userCandidatesLatest,
  submitRecommendationFeedback,
  recommendationFeedbackLatest,

  // Doc loader + coverage + portfolio
  docLoaderLatestMeta,
  docLoaderCoverage,
  portfolioMetrics,
  portfolioPositions,
  portfolioImportCsv,
  portfolioPerformance,
  portfolioAccounts,
  portfolioListLots,
  portfolioAddLot,
  portfolioDeleteLot,
  portfolioChat,
  stockPriceHistory,
  stockChat,
  stockComps,
  monitoringSummary,
  watchlistGet,
  watchlistAdd,
  watchlistRemove,
  watchlistGetSymbols,
  stockForensic,
  stockInsider,
  stockForwardModel,
  stockThesis,
  stockThesisHistory,
  stockKnowledge,
  stockCatalysts,
  stockEarningsPreview,
  portfolioFactorExposure,
  portfolioAttribution,
  recentMarketEvents,
  earningsCalendar,
  warningFlagStocks,
  myScreenerRankings,
  refreshMyScreenerRankings,
  portfolioEnrichedHoldings,
  portfolioRebalancePlan,
  portfolioHealthCheck,
  portfolioDebugHoldings,
  portfolioDeleteAccount,
  getUserPlan,
  createCheckoutSession,
  activateTrial,
  streamAdvisorMessage,
  getAdvisorInsights,
} from "@/lib/client";
import { supabase } from "@/lib/supabase";
import CsvUploadModal from "@/app/portfolio/CsvUploadModal";
import UpgradeGate from "@/app/components/UpgradeGate";

import type {
  ScreenerRow,
  ScreenerConfig,
  ScreenerLatestMeta,

  AnalystRankingRow,
  AnalystLatestMeta as AnalystMeta,
  AnalystConfig,
  AnalystIdea,
  UserRecommendationRow,
  UserCandidateRow,
  RecommendationFeedbackRow,
  UserStrategyResponse,

  DocLoaderLatestMeta,
  DocCoverageResponse,
  PortfolioMetricsResponse,
  PortfolioPositionRow,
  PortfolioPerfResponse,
  PortfolioLot,

  ForensicSignalsResponse,
  InsiderSignalsResponse,
  ForwardModelResponse,
  ThesisResponse,
  KnowledgeEntry,
  CatalystItem,
  EarningsPreviewResponse,
  FactorExposureResponse,
  AttributionResponse,
  MarketEvent,
  EarningsCalendarItem,
  ShortCandidate,
  UserScreenerRanking,
  EnrichedHolding,
  RebalancePlan,
  PortfolioHealth,
} from "@/lib/types";

import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip as RechartsTooltip,
  Legend,
  ResponsiveContainer,
} from "recharts";
type AnalystView ="POSITIVE" | "NEUTRAL" | "NEGATIVE" | "BUY" | "SELL" | "BULLISH" | "BEARISH";

const BENCHMARK_OPTIONS = [
  { symbol: "SPY",  label: "S&P 500",     color: "#3b82f6" },
  { symbol: "QQQ",  label: "Nasdaq 100",  color: "#a855f7" },
  { symbol: "IWM",  label: "Russell 2K",  color: "#f97316" },
  { symbol: "GLD",  label: "Gold",        color: "#eab308" },
  { symbol: "AGG",  label: "Bonds",       color: "#14b8a6" },
] as const;

function fmtNum(v: any, digits = 2) {
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  return n.toLocaleString(undefined, { maximumFractionDigits: digits });
}

function fmtMoney(v: any, digits = 0) {
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  return n.toLocaleString(undefined, { maximumFractionDigits: digits });
}

function fmtPct(v: any, digits = 1) {
  if (v === null || v === undefined || v === "") return "—";
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  return `${(n * 100).toFixed(digits)}%`;
}

function fmtRange(low?: any, high?: any) {
  const lo = Number(low);
  const hi = Number(high);
  if (!Number.isFinite(lo) || !Number.isFinite(hi)) return "—";
  return `${lo.toLocaleString()} – ${hi.toLocaleString()}`;
}

function fmtTs(ts?: string | null) {
  if (!ts) return "—";
  try {
    return new Date(ts).toLocaleString();
  } catch {
    return ts;
  }
}

function safeCsvCell(v: unknown) {
  const raw = String(v ?? "");
  if (/[",\n]/.test(raw)) return `"${raw.replace(/"/g, '""')}"`;
  return raw;
}

function prettyModeLabel(mode?: string | null) {
  if (!mode) return "—";
  if (mode === "market_leaders") return "Market Leaders";
  if (mode === "category_winners") return "Category Winners";
  return mode;
}

function riskClass(risk?: string | null) {
  const r = (risk || "").toLowerCase();
  if (r === "low") return "riskPill riskLow";
  if (r === "medium") return "riskPill riskMedium";
  if (r === "high") return "riskPill riskHigh";
  return "riskPill";
}

function sameConfigVsMeta(cfg: ScreenerConfig | null, meta: ScreenerLatestMeta | null) {
  if (!cfg || !meta) return false;
  if ((cfg.mode || "").toString() !== (meta.mode || "").toString()) return false;

  const keys: Array<keyof ScreenerConfig> = ["w_growth", "w_mom", "w_value", "w_quality", "w_risk"];
  const metaHasWeights = keys.every((k) => typeof (meta as any)[k] === "number" || (meta as any)[k] === null);
  if (!metaHasWeights) return true;

  for (const k of keys) {
    const a = Number(cfg[k]);
    const b = Number((meta as any)[k]);
    if (!Number.isFinite(a) || !Number.isFinite(b)) return false;
    if (Math.abs(a - b) > 1e-9) return false;
  }
  if ((cfg.rationale || "") !== (meta.rationale || "")) return false;
  return true;
}

function normalizeWeights(w: Pick<ScreenerConfig, "w_growth" | "w_mom" | "w_value" | "w_quality" | "w_risk">) {
  const keys = ["w_growth", "w_mom", "w_value", "w_quality", "w_risk"] as const;
  const clamped: any = {};
  for (const k of keys) clamped[k] = Math.max(0, Math.min(1, Number((w as any)[k] ?? 0)));
  const s = keys.reduce((acc, k) => acc + clamped[k], 0);
  if (s <= 1e-12) return { w_growth: 0.2, w_mom: 0.2, w_value: 0.2, w_quality: 0.2, w_risk: 0.2 };
  const out: any = {};
  for (const k of keys) out[k] = clamped[k] / s;
  return out as any;
}

// Analyst helpers
function viewBadge(view: AnalystView) {
  const v = String(view || "NEUTRAL").toUpperCase();
  if (v === "POSITIVE" || v === "BULLISH" || v === "BUY") return { label: "Buy", cls: "pillStatus pillOk" };
  if (v === "NEGATIVE" || v === "BEARISH" || v === "SELL") return { label: "Sell", cls: "pillStatus pillBad" };
  return { label: "Hold", cls: "pillStatus" };
}

function valuationBadge(params: { upsidePct?: number | null; targetAvailable?: boolean | null }) {
  const up = Number(params.upsidePct);
  if (params.targetAvailable === false) return { label: "Valuation: Unknown", cls: "pillStatus" };
  if (!Number.isFinite(up)) return { label: "Valuation: Unknown", cls: "pillStatus" };
  if (up >= 0.15) return { label: "Valuation: Undervalued", cls: "pillStatus pillOk" };
  if (up <= -0.15) return { label: "Valuation: Overvalued", cls: "pillStatus pillBad" };
  return { label: "Valuation: Fair", cls: "pillStatus pillWarn" };
}

function recommendationBadge(params: {
  view?: AnalystView | string | null;
  upsidePct?: number | null;
  targetAvailable?: boolean | null;
}) {
  const up = Number(params.upsidePct);
  const hasUpside = Number.isFinite(up);

  // Price-aware UI guardrails:
  // - negative modeled upside should not render as Buy
  // - strongly positive upside can be Buy
  if (hasUpside) {
    if (up <= -0.05) return viewBadge("NEGATIVE");
    if (up >= 0.15) return viewBadge("POSITIVE");
    return viewBadge("NEUTRAL");
  }

  // If target model explicitly unavailable, avoid showing Buy from stale view.
  if (params.targetAvailable === false) return viewBadge("NEUTRAL");

  return viewBadge((params.view || "NEUTRAL") as AnalystView);
}

function actionSortRank(params: {
  view?: AnalystView | string | null;
  upsidePct?: number | null;
  targetAvailable?: boolean | null;
}) {
  const label = recommendationBadge(params).label;
  if (label === "Buy") return 0;
  if (label === "Hold") return 1;
  return 2;
}

function qualitySortRank(view?: AnalystView | string | null) {
  const label = viewBadge((view || "NEUTRAL") as AnalystView).label;
  if (label === "Buy") return 0;
  if (label === "Hold") return 1;
  return 2;
}

function consensusBadge(consensus?: string | null) {
  const v = String(consensus || "").toUpperCase();
  if (v === "BUY") return { label: "Street: Buy", cls: "pillStatus pillOk" };
  if (v === "SELL") return { label: "Street: Sell", cls: "pillStatus pillBad" };
  if (v === "HOLD") return { label: "Street: Hold", cls: "pillStatus" };
  return { label: "Street: —", cls: "pillStatus" };
}

function scoreTone(v?: number | null) {
  const n = Number(v);
  if (!Number.isFinite(n)) return "pillStatus";
  if (n >= 65) return "pillStatus pillOk";
  if (n >= 45) return "pillStatus pillWarn";
  return "pillStatus pillBad";
}

function scoreBand(v?: number | null) {
  const n = Number(v);
  if (!Number.isFinite(n)) return { label: "Unknown", cls: "pillStatus" };
  if (n >= 75) return { label: "Strong", cls: "pillStatus pillOk" };
  if (n >= 60) return { label: "Good", cls: "pillStatus pillOk" };
  if (n >= 45) return { label: "Mixed", cls: "pillStatus pillWarn" };
  return { label: "Weak", cls: "pillStatus pillBad" };
}

function riskProfile(v?: number | null) {
  const n = Number(v);
  if (!Number.isFinite(n)) return { label: "Unknown", cls: "pillStatus" };
  if (n >= 70) return { label: "Low", cls: "pillStatus pillOk" };
  if (n >= 50) return { label: "Moderate", cls: "pillStatus pillWarn" };
  return { label: "Elevated", cls: "pillStatus pillBad" };
}

function percentileOf(value: number | null, series: Array<number | null | undefined>) {
  const v = Number(value);
  if (!Number.isFinite(v)) return null;
  const vals = series.map((x) => Number(x)).filter((x) => Number.isFinite(x));
  if (!vals.length) return null;
  const below = vals.filter((x) => x <= v).length;
  return Math.max(0, Math.min(100, (below / vals.length) * 100));
}

function percentileText(p?: number | null) {
  const n = Number(p);
  if (!Number.isFinite(n)) return "Relative rank unknown";
  const top = Math.max(1, Math.round(100 - n));
  if (top <= 25) return `Top ${top}% of shortlist`;
  if (top <= 50) return "Top half of shortlist";
  return "Below top half of shortlist";
}

function extractScores(checklist?: any) {
  const s = checklist?.scores || {};
  const screenerMomentum = checklist?.screener_momentum || {};
  const mom12m = Number(screenerMomentum?.mom_12m);
  return {
    quality: Number(s?.quality),
    valuation: Number(s?.valuation),
    risk: Number(s?.risk),
    composite: Number(s?.composite),
    dq: Number(checklist?.data_quality?.score_0_100),
    momentum12m: Number.isFinite(mom12m) ? mom12m : null,
  };
}

function dots(conviction: number) {
  const c = Math.max(1, Math.min(5, Number(conviction || 0)));
  return Array.from({ length: 5 })
    .map((_, i) => (i < c ? "●" : "○"))
    .join(" ");
}

function parseTs(ts?: string | null): number | null {
  if (!ts) return null;
  const t = Date.parse(ts);
  return Number.isFinite(t) ? t : null;
}

function safeLower(s?: any) {
  return String(s || "").toLowerCase();
}

function friendlyIdeasError(raw?: string | null) {
  const text = String(raw || "").trim();
  const low = text.toLowerCase();
  if (!text) return "Ideas are temporarily unavailable. Refresh to retry.";
  if (
    low.includes("401") ||
    low.includes("403") ||
    low.includes("unauthorized") ||
    low.includes("invalid token")
  ) {
    return "Ideas are unavailable for this session. Refresh analysis or sign in again.";
  }
  if (low.includes("timeout")) {
    return "Ideas are taking longer than expected. Please refresh.";
  }
  return "Ideas are temporarily unavailable. Run analyst or refresh to retry.";
}

function shortRationale(r: AnalystRankingRow) {
  const raw =
    r?.rationale ||
    r?.explanation_short ||
    (r as any)?.narrative?.summary ||
    (r as any)?.explanation_short ||
    "";
  const txt = String(raw || "").trim();
  if (!txt) return "—";
  const cleaned = insightFirstText(txt);
  return cleaned.length > 110 ? `${cleaned.slice(0, 107)}…` : cleaned;
}

function insightFirstText(raw: string, maxSentences = 2) {
  const text = String(raw || "").replace(/\s+/g, " ").trim();
  if (!text) return "—";
  const sentences = text
    .split(/(?<=[.!?])\s+/)
    .map((s) => s.trim())
    .filter(Boolean);
  if (!sentences.length) return text;

  // De-prioritize fact-recitation that is already displayed in dedicated numeric fields.
  const redundantFact = /(price|current price|target|upside|valuation:|implied move|fair value|at \$|\$\d|\d+(\.\d+)?%)/i;
  const prioritized = sentences.filter((s) => !redundantFact.test(s));
  const chosen = (prioritized.length ? prioritized : sentences).slice(0, maxSentences);
  return chosen.join(" ");
}

function signalLabel(v: any) {
  if (v == null) return "—";
  if (typeof v === "string") return v === "unknown" ? "Insufficient data" : v;
  if (typeof v === "object") {
    const label = String(v.label || "unknown");
    if (label === "unknown") return "Insufficient data";
    const conf = Number(v.confidence);
    if (Number.isFinite(conf) && conf >= 0.40) return `${label} (${Math.round(conf * 100)}%)`;
    return label;
  }
  return String(v);
}

function prettySignalKey(k: string) {
  const map: Record<string, string> = {
    balance_sheet: "Balance sheet",
    revenue_trend: "Revenue trend",
    guidance_outlook: "Guidance",
    profitability_fcf: "Profitability / FCF",
    earnings_accrual_signal: "Earnings quality (CFO/NI)",
    interest_coverage_signal: "Interest coverage",
    forward_estimate_signal: "Fwd EPS growth",
    price_momentum_signal: "Price momentum (3m)",
    working_capital_signal: "Working capital",
    analyst_revision_signal: "Analyst revisions",
    insider_sentiment_signal: "Insider activity",
    short_interest_signal: "Short interest",
    sector_momentum_signal: "Sector rel. momentum",
    sell_side_consensus_signal: "Street consensus",
    beat_acceleration_signal: "Earnings beat trend",
  };
  return map[k] || k.replace(/_/g, " ");
}

function signalPillClass(v: any) {
  const lbl = String(
    typeof v === "object" && v !== null ? (v as any).label || "" : v || ""
  ).toLowerCase();
  const good = ["positive", "strong", "improving", "strongly_improving", "outperforming",
                "high_quality", "safe", "strong_growth", "moderate_growth", "stable",
                "strong_positive", "buying", "bullish", "strong_buy", "buy",
                "accelerating", "mild_acceleration"];
  const bad  = ["negative", "weak", "declining", "deteriorating", "lagging",
                "low_quality", "tight", "negative_coverage", "negative",
                "strong_negative", "selling", "bearish", "underperforming", "sell", "strong_sell",
                "decelerating", "mild_deceleration"];
  if (good.includes(lbl)) return "pillStatus pillOk";
  if (bad.includes(lbl)) return "pillStatus pillBad";
  return "pillStatus pillWarn";
}

function factsAvailabilityText(availability: any) {
  if (!availability || typeof availability !== "object") return "—";
  const r = Number(availability.revenue_points || 0);
  const p = Number(availability.profit_points || 0);
  const f = Number(availability.fcf_points || 0);
  return `Revenue periods ${r} · Profit periods ${p} · Cash-flow periods ${f}`;
}

function targetReasonText(reason?: string | null) {
  const r = String(reason || "").trim();
  if (!r) return "—";
  const map: Record<string, string> = {
    no_multiples_anchor: "No usable valuation anchors",
    insufficient_anchors: "Too few valuation anchors",
    high_anchor_disagreement: "Valuation methods disagree materially",
    implied_move_exceeds_vol_cap: "Implied move exceeds volatility guardrail",
    missing_price_or_market_cap: "Missing price or market-cap inputs",
  };
  return map[r] || r.replace(/_/g, " ");
}

type AgentMethodology = {
  screenerMethodology: "balanced" | "growth" | "value" | "quality" | "momentum" | "defensive";
  valuationMethodology: "blended" | "multiples" | "cash_flow" | "yield" | "conservative";
  methodologyVisibility: "simple" | "standard" | "detailed";
};

const DEFAULT_AGENT_METHODOLOGY: AgentMethodology = {
  screenerMethodology: "balanced",
  valuationMethodology: "blended",
  methodologyVisibility: "standard",
};

function extractAgentMethodology(plan?: Record<string, any> | null): AgentMethodology {
  const screenerRaw = String(plan?.screener_methodology || "").trim().toLowerCase();
  const valuationRaw = String(plan?.valuation_methodology || "").trim().toLowerCase();
  const visibilityRaw = String(plan?.methodology_visibility || "").trim().toLowerCase();

  const screenerMethodology: AgentMethodology["screenerMethodology"] = (
    ["balanced", "growth", "value", "quality", "momentum", "defensive"].includes(screenerRaw)
      ? screenerRaw
      : "balanced"
  ) as AgentMethodology["screenerMethodology"];

  const valuationMethodology: AgentMethodology["valuationMethodology"] = (
    ["blended", "multiples", "cash_flow", "yield", "conservative"].includes(valuationRaw)
      ? valuationRaw
      : "blended"
  ) as AgentMethodology["valuationMethodology"];

  const methodologyVisibility: AgentMethodology["methodologyVisibility"] = (
    ["simple", "standard", "detailed"].includes(visibilityRaw)
      ? visibilityRaw
      : "standard"
  ) as AgentMethodology["methodologyVisibility"];

  return {
    screenerMethodology,
    valuationMethodology,
    methodologyVisibility,
  };
}

function screenerMethodologyLabel(method: AgentMethodology["screenerMethodology"]) {
  const map: Record<AgentMethodology["screenerMethodology"], string> = {
    balanced: "Balanced",
    growth: "Growth-led",
    value: "Value-led",
    quality: "Quality-first",
    momentum: "Momentum-led",
    defensive: "Defensive",
  };
  return map[method] || "Balanced";
}

function valuationMethodologyShortLabel(method: AgentMethodology["valuationMethodology"]) {
  const map: Record<AgentMethodology["valuationMethodology"], string> = {
    blended: "Blended",
    multiples: "Peer multiples",
    cash_flow: "Cash-flow",
    yield: "Yield-based",
    conservative: "Conservative",
  };
  return map[method] || "Blended";
}

function visibilityMethodologyLabel(level: AgentMethodology["methodologyVisibility"]) {
  const map: Record<AgentMethodology["methodologyVisibility"], string> = {
    simple: "Simple",
    standard: "Standard",
    detailed: "Detailed",
  };
  return map[level] || "Standard";
}

function agentApproachSummary(method: AgentMethodology) {
  return `${screenerMethodologyLabel(method.screenerMethodology)} shortlist, ${valuationMethodologyShortLabel(method.valuationMethodology)} fair value, ${visibilityMethodologyLabel(method.methodologyVisibility)} explanations`;
}

function methodologyDeltaChips(prev: AgentMethodology, next: AgentMethodology) {
  const chips: string[] = [];
  if (prev.screenerMethodology !== next.screenerMethodology) {
    chips.push(`Shortlist: ${screenerMethodologyLabel(next.screenerMethodology)}`);
  }
  if (prev.valuationMethodology !== next.valuationMethodology) {
    chips.push(`Fair value: ${valuationMethodologyShortLabel(next.valuationMethodology)}`);
  }
  if (prev.methodologyVisibility !== next.methodologyVisibility) {
    chips.push(`Explanation: ${visibilityMethodologyLabel(next.methodologyVisibility)}`);
  }
  return chips;
}

function valuationMethodLabel(method?: string | null) {
  const key = String(method || "").trim().toLowerCase();
  const map: Record<string, string> = {
    sector_pe: "Sector P/E comparison",
    sector_ps: "Sector sales-multiple comparison",
    sector_ev_ebitda_proxy: "Sector cash-earnings multiple comparison",
    earnings_yield: "Earnings yield comparison",
    fcf_yield: "Cash-flow yield comparison",
    dcf_lite: "Cash-flow projection model",
  };
  return map[key] || key.replace(/_/g, " ");
}

function confidenceGradeText(v?: string | null) {
  const s = String(v || "").toLowerCase();
  if (!s) return "—";
  if (s === "high") return "High";
  if (s === "medium") return "Medium";
  if (s === "low") return "Low";
  return s;
}

function whatChangedSummary(v?: any) {
  if (!v || typeof v !== "object") return "No change data yet";
  const txt = String(v.summary || "").trim();
  if (txt) return txt;
  const status = String(v.status || "").toLowerCase();
  if (status === "new") return "New in latest run";
  if (status === "unchanged") return "No material change";
  return "No change data yet";
}

function dataQualitySummary(v?: any) {
  if (!v || typeof v !== "object") return "Data quality: Limited";
  const label = String(v.label || "unknown");
  const freshness = String(v.freshness || "unknown");
  const prettyLabel = label === "high" ? "High" : label === "medium" ? "Medium" : label === "low" ? "Limited" : "Limited";
  const prettyFreshness = freshness === "fresh" ? "Fresh" : freshness === "aging" ? "Aging" : freshness === "stale" ? "Stale" : "Unknown";
  return `Data quality: ${prettyLabel} · ${prettyFreshness}`;
}

function freshnessBadge(score?: number | null) {
  const n = Number(score);
  if (!Number.isFinite(n)) return { label: "Freshness unknown", cls: "pillStatus" };
  if (n >= 75) return { label: "Fresh", cls: "pillStatus pillOk" };
  if (n >= 50) return { label: "Aging", cls: "pillStatus pillWarn" };
  return { label: "Stale", cls: "pillStatus pillBad" };
}

function qualityBadge(score?: number | null) {
  const n = Number(score);
  if (!Number.isFinite(n)) return { label: "Quality unknown", cls: "pillStatus" };
  if (n >= 75) return { label: "Quality high", cls: "pillStatus pillOk" };
  if (n >= 50) return { label: "Quality medium", cls: "pillStatus pillWarn" };
  return { label: "Quality low", cls: "pillStatus pillBad" };
}

function simpleFreshnessLabel(label: string) {
  const key = String(label || "").toLowerCase();
  if (key.includes("fresh")) return "Updated recently";
  if (key.includes("aging")) return "Needs a fresh update soon";
  if (key.includes("stale")) return "Update is old";
  return "Update timing unclear";
}

function simpleQualityLabel(label: string) {
  const key = String(label || "").toLowerCase();
  if (key.includes("high")) return "Source quality looks strong";
  if (key.includes("medium")) return "Source quality is acceptable";
  if (key.includes("low")) return "Source quality looks weak";
  return "Source quality unclear";
}

function simpleActionMeaning(actionRaw: string) {
  const action = String(actionRaw || "").toUpperCase();
  if (action === "BUY") return "Consider starting or adding gradually.";
  if (action === "SELL") return "Consider reducing exposure to lower risk.";
  return "No urgent change. Keep watching this position.";
}

function humanizeReasonTag(tag: string) {
  return String(tag || "")
    .replace(/_/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function renderEvidenceRef(ref: any) {
  if (typeof ref === "string") return ref;
  if (!ref || typeof ref !== "object") return "source";
  return (
    ref.source_id ||
    ref.source ||
    ref.doc_id ||
    ref.url ||
    ref.ref ||
    "source"
  );
}

function plainActionLabel(actionRaw: string) {
  const action = String(actionRaw || "").toUpperCase();
  if (action === "BUY") return "Buy";
  if (action === "SELL") return "Sell";
  return "Hold";
}

function StatusRadio(props: { tone: "ready" | "missing" | "warning"; label: string; detail: string }) {
  const color =
    props.tone === "ready"
      ? "#22c55e"
      : props.tone === "missing"
        ? "#ef4444"
        : "#f59e0b";
  const toneLabel = props.tone === "ready" ? "Ready" : props.tone === "missing" ? "Missing" : "Attention";
  const tooltip = `${props.label}: ${toneLabel}. ${props.detail}`;
  return (
    <span title={tooltip} aria-label={tooltip} style={{ display: "inline-flex", alignItems: "center", gap: 5, whiteSpace: "nowrap" }}>
      <span
        role="img"
        style={{ width: 7, height: 7, borderRadius: "50%", background: color, display: "inline-block", flexShrink: 0 }}
      />
      <span className="small" style={{ fontWeight: 600, opacity: 0.9 }}>{props.label}</span>
      <span className="small" style={{ opacity: 0.35 }}>·</span>
      <span className="small" style={{ opacity: 0.7 }}>{toneLabel}</span>
      {props.detail ? (
        <>
          <span className="small" style={{ opacity: 0.3 }}>·</span>
          <span className="small" style={{ opacity: 0.5 }}>{props.detail}</span>
        </>
      ) : null}
    </span>
  );
}

type UseCaseTab = "today" | "portfolio" | "ideas" | "performance";
type CopilotMessage = {
  role: "user" | "assistant";
  text: string;
  methodChips?: string[];
};
const FEEDBACK_REASON_TAGS = [
  "goal_fit",
  "valuation",
  "risk",
  "timing",
  "evidence_quality",
  "portfolio_overlap",
];

function PageContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const TOP_IDEA_COUNT = 8;
  const ANALYST_AGENT_SESSION_KEY = "onyx_analyst_agent_session_id";
  const LEFT_RAIL_WIDTH_KEY = "onyx_left_rail_width";
  const MIN_LEFT_RAIL = 300;
  const MAX_LEFT_RAIL = 620;
  const DEFAULT_LEFT_RAIL = 360;

  // Screener
  const [rows, setRows] = useState<ScreenerRow[]>([]);
  const [screenErr, setScreenErr] = useState<string | null>(null);
  const [loadingRows, setLoadingRows] = useState(false);

  const [cfg, setCfg] = useState<ScreenerConfig | null>(null);
  const [cfgErr, setCfgErr] = useState<string | null>(null);
  const [savingCfg, setSavingCfg] = useState(false);

  const [meta, setMeta] = useState<ScreenerLatestMeta | null>(null);
  const [metaErr, setMetaErr] = useState<string | null>(null);

  const [running, setRunning] = useState(false);

  const [advisorPrompt, setAdvisorPrompt] = useState("");
  const [advisorBusy, setAdvisorBusy] = useState(false);
  const [advisorErr, setAdvisorErr] = useState<string | null>(null);
  const [copilotLog, setCopilotLog] = useState<CopilotMessage[]>([]);
  const [advisorSessionId, setAdvisorSessionId] = useState<string | null>(null);
  const [agentArtifactId, setAgentArtifactId] = useState<string | null>(null);
  const [agentArtifactVersion, setAgentArtifactVersion] = useState<number | null>(null);
  const [agentMethodology, setAgentMethodology] = useState<AgentMethodology>(DEFAULT_AGENT_METHODOLOGY);
  const [agentMethodologyUpdatedAt, setAgentMethodologyUpdatedAt] = useState<string | null>(null);
  const [strategy, setStrategy] = useState<UserStrategyResponse["strategy"] | null>(null);
  const [strategyErr, setStrategyErr] = useState<string | null>(null);
  const [strategySaving, setStrategySaving] = useState(false);
  const [strategyRunBusy, setStrategyRunBusy] = useState(false);
  const [ipsObjective, setIpsObjective] = useState("Long-term risk-adjusted equity growth");
  const [ipsRiskProfile, setIpsRiskProfile] = useState("moderate");
  const [ipsHorizonYears, setIpsHorizonYears] = useState(7);
  const [ipsLiquidityNeed, setIpsLiquidityNeed] = useState("medium");
  const [ipsTaxProfile, setIpsTaxProfile] = useState("taxable");
  const [ipsMaxPosition, setIpsMaxPosition] = useState(0.12);
  const [ipsMaxSectorWeight, setIpsMaxSectorWeight] = useState(0.3);
  const [ipsMaxTurnoverMonthly, setIpsMaxTurnoverMonthly] = useState(0.2);
  const [ipsMinHoldings, setIpsMinHoldings] = useState(12);
  const [ipsTargetCashBuffer, setIpsTargetCashBuffer] = useState(0.04);
  const [ipsEvidenceMinSources, setIpsEvidenceMinSources] = useState(2);

  const [uRecs, setURecs] = useState<UserRecommendationRow[]>([]);
  const [uRecRunId, setURecRunId] = useState<string | null>(null);
  const [uRecErr, setURecErr] = useState<string | null>(null);
  const [uRecLoading, setURecLoading] = useState(false);
  const [uCandidates, setUCandidates] = useState<UserCandidateRow[]>([]);
  const [uFeedback, setUFeedback] = useState<RecommendationFeedbackRow[]>([]);
  const [feedbackBusyByRec, setFeedbackBusyByRec] = useState<Record<string, boolean>>({});
  const [feedbackNoteByRec, setFeedbackNoteByRec] = useState<Record<string, string>>({});
  const [feedbackTagsByRec, setFeedbackTagsByRec] = useState<Record<string, string[]>>({});
  const [feedbackErr, setFeedbackErr] = useState<string | null>(null);

  // Analyst
  const [aRows, setARows] = useState<AnalystRankingRow[]>([]);
  const [aMeta, setAMeta] = useState<AnalystMeta | null>(null);
  const [aErr, setAErr] = useState<string | null>(null);
  const [aLoading, setALoading] = useState(false);
  const [aPipelineRunning, setAPipelineRunning] = useState(false);

  const [ideas, setIdeas] = useState<AnalystIdea[]>([]);
  const [ideasErr, setIdeasErr] = useState<string | null>(null);
  const [ideasLoading, setIdeasLoading] = useState(false);
  const [ideasDisclosure, setIdeasDisclosure] = useState<string | null>(null);
  const [analystDelta, setAnalystDelta] = useState<any[]>([]);

  const [aCfg, setACfg] = useState<AnalystConfig | null>(null);
  const [aCfgErr, setACfgErr] = useState<string | null>(null);
  const [savingACfg, setSavingACfg] = useState(false);

  const [openSymbol, setOpenSymbol] = useState<string | null>(null);
  const [research, setResearch] = useState<any | null>(null);
  const [researchErr, setResearchErr] = useState<string | null>(null);
  const [researchLoading, setResearchLoading] = useState(false);

  // Doc loader + coverage
  const [dMeta, setDMeta] = useState<DocLoaderLatestMeta | null>(null);
  const [dErr, setDErr] = useState<string | null>(null);

  const [coverage, setCoverage] = useState<DocCoverageResponse | null>(null);
  const [coverageErr, setCoverageErr] = useState<string | null>(null);
  const [coverageLoading, setCoverageLoading] = useState(false);

  // Portfolio
  const [p, setP] = useState<PortfolioMetricsResponse | null>(null);
  const [pErr, setPErr] = useState<string | null>(null);
  const [pLoading, setPLoading] = useState(false);
  const [portfolioRows, setPortfolioRows] = useState<PortfolioPositionRow[]>([]);
  const [portfolioRowsLoading, setPortfolioRowsLoading] = useState(false);
  const [portfolioRowsErr, setPortfolioRowsErr] = useState<string | null>(null);
  const [portfolioAccountId, setPortfolioAccountId] = useState("MAIN");
  const [availableAccounts, setAvailableAccounts] = useState<string[]>(["MAIN"]);
  const [portfolioWindow, setPortfolioWindow] = useState<PortfolioMetricsResponse["window"]>("year");
  const [portfolioFocus, setPortfolioFocus] = useState<"allocation" | "gainers" | "losers" | "risk">("allocation");
  const [portfolioTopN, setPortfolioTopN] = useState(8);
  const [portfolioSortCol, setPortfolioSortCol] = useState<string>("currentValue");
  const [portfolioSortDir, setPortfolioSortDir] = useState<"asc" | "desc">("desc");
  const [portfolioExplainMode, setPortfolioExplainMode] = useState<"simple" | "advanced">("simple");
  const [portfolioUploadBusy, setPortfolioUploadBusy] = useState(false);
  const [portfolioUploadMsg, setPortfolioUploadMsg] = useState<string | null>(null);
  const [showCsvModal, setShowCsvModal] = useState(false);
  const [portfolioDownloadErr, setPortfolioDownloadErr] = useState<string | null>(null);

  // Portfolio performance + lots (v2)
  const [portfolioPerf, setPortfolioPerf] = useState<PortfolioPerfResponse | null>(null);
  const [portfolioPerfLoading, setPortfolioPerfLoading] = useState(false);
  const [portfolioPerfErr, setPortfolioPerfErr] = useState<string | null>(null);
  const [portfolioLots, setPortfolioLots] = useState<PortfolioLot[]>([]);
  const [portfolioLotsLoading, setPortfolioLotsLoading] = useState(false);
  const [showLotHistory, setShowLotHistory] = useState(false);
  const [showAddLot, setShowAddLot] = useState(false);
  const [newLotSymbol, setNewLotSymbol] = useState("");
  const [newLotAction, setNewLotAction] = useState<"buy" | "sell">("buy");
  const [newLotQty, setNewLotQty] = useState("");
  const [newLotPrice, setNewLotPrice] = useState("");
  const [newLotDate, setNewLotDate] = useState(new Date().toISOString().slice(0, 10));
  const [newLotNotes, setNewLotNotes] = useState("");
  const [addLotBusy, setAddLotBusy] = useState(false);
  const [addLotErr, setAddLotErr] = useState<string | null>(null);
  const [selectedBenchmarks, setSelectedBenchmarks] = useState<string[]>(["SPY"]);
  const [portfolioChatFocus, setPortfolioChatFocus] = useState<string>("general");
  const [portfolioChartMetric, setPortfolioChartMetric] = useState<"return" | "nav">("return");

  // Stock detail panel
  const [stockPanelSymbol, setStockPanelSymbol] = useState<string | null>(null);
  const [stockPanelResearch, setStockPanelResearch] = useState<any | null>(null);
  const [stockPanelResearchLoading, setStockPanelResearchLoading] = useState(false);
  const [stockPanelWindow, setStockPanelWindow] = useState<string>("year");
  const [stockPanelPriceHistory, setStockPanelPriceHistory] = useState<import("@/lib/types").StockPriceHistoryResponse | null>(null);
  const [stockPanelPriceLoading, setStockPanelPriceLoading] = useState(false);
  const [stockPanelChatLog, setStockPanelChatLog] = useState<{ role: "user" | "assistant"; text: string }[]>([]);
  const [stockPanelChatInput, setStockPanelChatInput] = useState("");
  const [stockPanelChatBusy, setStockPanelChatBusy] = useState(false);
  const [stockPanelComps, setStockPanelComps] = useState<import("@/lib/types").StockCompsResponse | null>(null);
  // New engine tabs state
  const [stockPanelTab, setStockPanelTab] = useState<"research"|"case"|"health"|"events"|"intel">("research");
  const [stockPanelForensic, setStockPanelForensic] = useState<ForensicSignalsResponse|null>(null);
  const [stockPanelInsider, setStockPanelInsider] = useState<InsiderSignalsResponse|null>(null);
  const [stockPanelForwardModel, setStockPanelForwardModel] = useState<ForwardModelResponse|null>(null);
  const [stockPanelThesis, setStockPanelThesis] = useState<ThesisResponse|null>(null);
  const [stockPanelThesisHistory, setStockPanelThesisHistory] = useState<ThesisResponse[]|null>(null);
  const [stockPanelKnowledge, setStockPanelKnowledge] = useState<KnowledgeEntry[]|null>(null);
  const [stockPanelCatalysts, setStockPanelCatalysts] = useState<CatalystItem[]|null>(null);
  const [stockPanelEarningsPreview, setStockPanelEarningsPreview] = useState<EarningsPreviewResponse|null>(null);
  // Portfolio intelligence state
  const [portfolioFactors, setPortfolioFactors] = useState<FactorExposureResponse|null>(null);
  const [portfolioAttrib, setPortfolioAttrib] = useState<AttributionResponse|null>(null);
  const [attribPeriod, setAttribPeriod] = useState<"1y"|"6m"|"3m"|"ytd">("1y");
  const [styleExpanded, setStyleExpanded] = useState(true);
  const [attribExpanded, setAttribExpanded] = useState(true);
  // Monitoring events state
  const [marketEvents, setMarketEvents] = useState<MarketEvent[]|null>(null);
  const [earningsCal, setEarningsCal] = useState<EarningsCalendarItem[]|null>(null);
  const [eventsExpanded, setEventsExpanded] = useState(false);
  // Warning flags state
  const [warningStocks, setWarningStocks] = useState<ShortCandidate[]|null>(null);
  const [warningExpanded, setWarningExpanded] = useState(false);
  const [myRankings, setMyRankings] = useState<UserScreenerRanking[] | null>(null);
  const [rankingsExpanded, setRankingsExpanded] = useState(false);
  const [rankingsRefreshing, setRankingsRefreshing] = useState(false);
  const [enrichedHoldings, setEnrichedHoldings] = useState<EnrichedHolding[] | null>(null);
  const [rebalancePlan, setRebalancePlan] = useState<RebalancePlan | null>(null);
  const [portfolioHealthData, setPortfolioHealthData] = useState<PortfolioHealth | null>(null);
  const [myPortfolioLoading, setMyPortfolioLoading] = useState(false);
  const [portfolioDebugInfo, setPortfolioDebugInfo] = useState<Record<string, unknown> | null>(null);
  const [myPortfolioAccountFilter, setMyPortfolioAccountFilter] = useState<string | null>(null);
  const [monitoringItems, setMonitoringItems] = useState<import("@/lib/types").MonitoringItem[]>([]);
  const [monitoringLoading, setMonitoringLoading] = useState(false);

  // Plan + billing
  const [userPlanTier, setUserPlanTier] = useState<string>("starter");
  const [advisorInsights, setAdvisorInsights] = useState<any[]>([]);

  // First-run experience
  const [sessionVisitCount, setSessionVisitCount] = useState<number>(0);
  const [showWelcomeBanner, setShowWelcomeBanner] = useState(false);

  // Tabs
  const [workspaceRegion, setWorkspaceRegion] = useState("us");
  const [regionTouched, setRegionTouched] = useState(false);
  const [leftRailWidth, setLeftRailWidth] = useState(DEFAULT_LEFT_RAIL);
  const [isResizingPanels, setIsResizingPanels] = useState(false);
  const studioGridRef = useRef<HTMLDivElement | null>(null);
  const portfolioFileInputRef = useRef<HTMLInputElement | null>(null);
  const [quickLookup, setQuickLookup] = useState("");
  const [quickLookupErr, setQuickLookupErr] = useState<string | null>(null);
  const [quickLookupBusy, setQuickLookupBusy] = useState(false);
  const [authReady, setAuthReady] = useState(false);
  const [authUserEmail, setAuthUserEmail] = useState<string | null>(null);
  const [useCaseTab, setUseCaseTab] = useState<UseCaseTab>(
    () => (searchParams.get("tab") as UseCaseTab | null) || "today"
  );

  // Rail + settings
  const [advisorRailOpen, setAdvisorRailOpen] = useState<boolean>(
    () => typeof window !== "undefined"
      ? localStorage.getItem("advisorRailOpen_v2") !== "false"  // default: open
      : true
  );
  const [settingsOpen, setSettingsOpen] = useState(false);

  // Performance tab data
  const [perfLoading, setPerfLoading] = useState(false);
  const [perfUserRecs, setPerfUserRecs] = useState<UserRecommendationRow[]>([]);
  const [watchlistOpen, setWatchlistOpen] = useState(false);
  const [transactionsOpen, setTransactionsOpen] = useState(false);

  function switchTab(tab: UseCaseTab) {
    setUseCaseTab(tab);
    router.replace(`/?tab=${tab}`, { scroll: false });
  }

  // Edit plan modal
  const [showEditPlanModal, setShowEditPlanModal] = useState(false);
  const [planSavedNudge, setPlanSavedNudge] = useState(false);
  const [editPlanSnapshot, setEditPlanSnapshot] = useState<Record<string, any> | null>(null);

  // Watchlist
  const [watchedSymbols, setWatchedSymbols] = useState<Set<string>>(new Set());
  const [watchlistBusy, setWatchlistBusy] = useState<Set<string>>(new Set());
  const [watchlistItems, setWatchlistItems] = useState<import("@/lib/types").WatchlistItem[]>([]);
  const [watchlistLoading, setWatchlistLoading] = useState(false);
  const [watchlistAddInput, setWatchlistAddInput] = useState("");
  const [watchlistAddBusy, setWatchlistAddBusy] = useState(false);

  const analystSessionStorageKey = useMemo(
    () => `${ANALYST_AGENT_SESSION_KEY}:${authUserEmail || "anon"}`,
    [ANALYST_AGENT_SESSION_KEY, authUserEmail]
  );

  async function refreshRows(limit = 30, region: string | null = null) {
    setLoadingRows(true);
    setScreenErr(null);
    try {
      const data = await screenerLatest(limit, region);
      setRows(data.results || []);
    } catch (e: any) {
      setRows([]);
      setScreenErr(e?.message || "Failed to load screener results");
    } finally {
      setLoadingRows(false);
    }
  }

  async function refreshMeta(region: string | null = null) {
    setMetaErr(null);
    try {
      const resp = await screenerLatestMeta(region);
      setMeta(resp.meta);
    } catch (e: any) {
      setMeta(null);
      setMetaErr(e?.message || "Failed to load latest run metadata");
    }
  }

  async function refreshCfg() {
    setCfgErr(null);
    try {
      const resp = await getScreenerConfig();
      setCfg(resp.config);
    } catch (e: any) {
      setCfg(null);
      setCfgErr(e?.message || "Failed to load config");
    }
  }

  function applyStrategyToForm(row: UserStrategyResponse["strategy"] | null) {
    if (!row) return;
    const ips = (row.ips_json || {}) as any;
    const ipsStmt = (ips.investment_policy_statement || {}) as any;
    const constraints = (ips.portfolio_constraints || {}) as any;
    const prefs = (ips.research_preferences || {}) as any;
    const objective =
      String(ipsStmt.objective || row.goals_json?.objective || "").trim() ||
      "Long-term risk-adjusted equity growth";
    setIpsObjective(objective);
    setIpsRiskProfile(String(ipsStmt.risk_profile || row.risk_profile || "moderate"));
    const hz = Number(ipsStmt.horizon_years ?? row.horizon_years ?? 7);
    setIpsHorizonYears(Number.isFinite(hz) ? Math.max(1, Math.min(40, hz)) : 7);
    setIpsLiquidityNeed(String(ipsStmt.liquidity_need || row.liquidity_need || "medium"));
    setIpsTaxProfile(String(ipsStmt.tax_profile || row.tax_profile || "taxable"));

    const maxPos = Number(constraints.max_position_size);
    const maxSector = Number(constraints.max_sector_weight);
    const maxTurn = Number(constraints.max_turnover_monthly);
    const minHold = Number(constraints.min_holdings);
    const cashBuf = Number(constraints.target_cash_buffer);
    const evMin = Number(prefs.evidence_min_sources);

    if (Number.isFinite(maxPos)) setIpsMaxPosition(maxPos);
    if (Number.isFinite(maxSector)) setIpsMaxSectorWeight(maxSector);
    if (Number.isFinite(maxTurn)) setIpsMaxTurnoverMonthly(maxTurn);
    if (Number.isFinite(minHold)) setIpsMinHoldings(Math.max(5, Math.round(minHold)));
    if (Number.isFinite(cashBuf)) setIpsTargetCashBuffer(cashBuf);
    if (Number.isFinite(evMin)) setIpsEvidenceMinSources(Math.max(1, Math.round(evMin)));
  }

  async function refreshUserStrategy(region: string | null = null) {
    setStrategyErr(null);
    try {
      const resp = await userStrategyLatest(region || undefined);
      setStrategy(resp.strategy || null);
      applyStrategyToForm(resp.strategy || null);
    } catch (e: any) {
      setStrategy(null);
      setStrategyErr(e?.message || "Failed to load strategy");
    }
  }

  async function waitForRunCompletion(runId: string, timeoutMs = 120000) {
    const start = Date.now();
    let lastStatus = "queued";
    while (Date.now() - start < timeoutMs) {
      await new Promise((r) => setTimeout(r, 1800));
      let state: any = null;
      try {
        state = await getRunState(runId);
      } catch {
        // transient read failure, retry until timeout
        continue;
      }
      const status = String(state?.status || "");
      lastStatus = status || lastStatus;
      if (status === "success" || status === "completed") return state;
      if (status === "failed" || status === "error") {
        throw new Error(state?.last_error || `Run ${runId} failed`);
      }
    }
    throw new Error(`Run ${runId} timed out after ${Math.round(timeoutMs / 1000)}s (last status: ${lastStatus}).`);
  }

  async function saveUserStrategy() {
    setStrategySaving(true);
    setStrategyErr(null);
    try {
      const run = await userStrategyPlan(
        {
          goalsText: ipsObjective,
          goalsJson: {
            objective: ipsObjective,
            liquidity_need: ipsLiquidityNeed,
            tax_profile: ipsTaxProfile,
          },
          constraintsJson: {
            max_position_size: ipsMaxPosition,
            max_sector_weight: ipsMaxSectorWeight,
            max_turnover_monthly: ipsMaxTurnoverMonthly,
            min_holdings: ipsMinHoldings,
            target_cash_buffer: ipsTargetCashBuffer,
            evidence_min_sources: ipsEvidenceMinSources,
          },
          riskProfile: ipsRiskProfile,
          horizonYears: ipsHorizonYears,
          liquidityNeed: ipsLiquidityNeed,
          taxProfile: ipsTaxProfile,
          useLlm: true,
        },
        workspaceRegion,
      );
      const state = await waitForRunCompletion(run.run_id, 90000);
      if (state?.result?.ok === false) {
        throw new Error(state?.result?.error || "Strategy run failed.");
      }
      await refreshUserStrategy(workspaceRegion);
      return true;
    } catch (e: any) {
      setStrategyErr(e?.message || "Failed to save strategy");
      return false;
    } finally {
      setStrategySaving(false);
    }
  }

  function openEditPlanModal() {
    setEditPlanSnapshot({
      ipsObjective, ipsRiskProfile, ipsHorizonYears, ipsLiquidityNeed, ipsTaxProfile,
      ipsMaxPosition, ipsMaxSectorWeight, ipsMaxTurnoverMonthly, ipsMinHoldings,
      ipsTargetCashBuffer, ipsEvidenceMinSources,
    });
    setPlanSavedNudge(false);
    setShowEditPlanModal(true);
  }

  function cancelEditPlanModal() {
    if (editPlanSnapshot) {
      setIpsObjective(editPlanSnapshot.ipsObjective);
      setIpsRiskProfile(editPlanSnapshot.ipsRiskProfile);
      setIpsHorizonYears(editPlanSnapshot.ipsHorizonYears);
      setIpsLiquidityNeed(editPlanSnapshot.ipsLiquidityNeed);
      setIpsTaxProfile(editPlanSnapshot.ipsTaxProfile);
      setIpsMaxPosition(editPlanSnapshot.ipsMaxPosition);
      setIpsMaxSectorWeight(editPlanSnapshot.ipsMaxSectorWeight);
      setIpsMaxTurnoverMonthly(editPlanSnapshot.ipsMaxTurnoverMonthly);
      setIpsMinHoldings(editPlanSnapshot.ipsMinHoldings);
      setIpsTargetCashBuffer(editPlanSnapshot.ipsTargetCashBuffer);
      setIpsEvidenceMinSources(editPlanSnapshot.ipsEvidenceMinSources);
    }
    setShowEditPlanModal(false);
  }

  async function refreshUserRecommendations(region: string | null = null, runId?: string | null) {
    setURecLoading(true);
    setURecErr(null);
    try {
      const recsResp = await userRecommendationsLatest({
        limit: 20,
        region: region || undefined,
        runId: runId || undefined,
      });
      setURecRunId(recsResp.run_id || null);
      setURecs(recsResp.results || []);

      const resolvedRun = (runId || recsResp.run_id || null) as string | null;
      const candResp = await userCandidatesLatest({
        runId: resolvedRun || undefined,
        limit: 80,
        region: region || undefined,
      });
      setUCandidates(candResp.results || []);

      if (resolvedRun) {
        const fbResp = await recommendationFeedbackLatest({
          runId: resolvedRun,
          limit: 120,
          region: region || undefined,
        });
        setUFeedback(fbResp.results || []);
      } else {
        setUFeedback([]);
      }
      return {
        ok: true,
        count: Number(recsResp.results?.length || 0),
        runId: recsResp.run_id || null,
      };
    } catch (e: any) {
      setURecs([]);
      setUCandidates([]);
      setUFeedback([]);
      setURecErr(e?.message || "Failed to load personalized recommendations");
      return {
        ok: false,
        count: 0,
        runId: null,
      };
    } finally {
      setURecLoading(false);
    }
  }

  async function runUserRecommendationFactory() {
    setStrategyRunBusy(true);
    setURecErr(null);
    try {
      const run = await userAnalystRun(
        {
          candidateLimit: 140,
          recommendationLimit: 12,
          runGate: true,
        },
        workspaceRegion,
      );
      const state = await waitForRunCompletion(run.run_id, 180000);
      if (state?.result?.ok === false) {
        throw new Error(state?.result?.error || "Recommendation run failed.");
      }
      const resultRunId = String(state?.result?.run_id || "").trim() || null;
      if (!resultRunId) {
        throw new Error("Recommendation run completed without a result run id.");
      }
      const snapshot = await refreshUserRecommendations(workspaceRegion, resultRunId);
      if (!snapshot.ok) {
        throw new Error("Could not load recommendations for completed run.");
      }
      if (snapshot.count <= 0) {
        throw new Error(
          "The run completed but produced no recommendations for this goal. Try refreshing market research or widening constraints."
        );
      }
      return true;
    } catch (e: any) {
      setURecErr(e?.message || "Failed to run personalized recommendation pipeline");
      return false;
    } finally {
      setStrategyRunBusy(false);
    }
  }

  async function sendRecFeedback(
    rec: UserRecommendationRow,
    verdict: "agree" | "disagree" | "not_sure",
  ) {
    const recId = String(rec.recommendation_id || rec.symbol || "");
    if (!recId) return;
    setFeedbackErr(null);
    setFeedbackBusyByRec((prev) => ({ ...prev, [recId]: true }));
    try {
      await submitRecommendationFeedback(
        {
          verdict,
          recommendationId: rec.recommendation_id || null,
          runId: rec.run_id || uRecRunId,
          symbol: rec.symbol,
          reasonTags: feedbackTagsByRec[recId] || [],
          note: feedbackNoteByRec[recId] || null,
          contextJson: {
            confidence: rec.confidence ?? null,
            action: rec.action ?? null,
            source: "web_priority3",
          },
        },
        workspaceRegion,
      );
      await refreshUserRecommendations(workspaceRegion, rec.run_id || uRecRunId);
    } catch (e: any) {
      setFeedbackErr(e?.message || "Failed to submit feedback");
    } finally {
      setFeedbackBusyByRec((prev) => ({ ...prev, [recId]: false }));
    }
  }

  async function refreshAnalyst(limit = 20, region: string | null = null) {
    setALoading(true);
    setAErr(null);
    try {
      const bundle = await analystLatestBundle(limit, 10, region);
      setAMeta(bundle.meta);
      setARows(bundle.rankings?.results || []);
      if (bundle.ideas?.ok) {
        setIdeas(bundle.ideas.ideas || []);
        setIdeasErr(null);
      } else {
        const rawErr = bundle.ideas?.error || "Ideas unavailable";
        console.warn("[ideas] bundle load error:", rawErr);
        setIdeas([]);
        setIdeasErr(friendlyIdeasError(rawErr));
      }
      setIdeasDisclosure(bundle.disclosure || bundle.ideas?.disclosure || null);
      try {
        const ch = await analystChanges(8, region);
        setAnalystDelta(ch?.changes || []);
      } catch {
        setAnalystDelta([]);
      }
    } catch (e: any) {
      setAMeta(null);
      setARows([]);
      setAErr(e?.message || "Failed to load analyst rankings");
      setIdeasErr(friendlyIdeasError(e?.message));
    } finally {
      setALoading(false);
    }
  }

  async function refreshIdeas(region: string | null = null) {
    setIdeasLoading(true);
    setIdeasErr(null);
    try {
      const data = await ideasToday(10, region);
      if (!data.ok) {
        const rawErr = data.error || "Ideas unavailable";
        console.warn("[ideas] refresh error:", rawErr);
        setIdeasErr(friendlyIdeasError(rawErr));
        setIdeas([]);
      } else {
        setIdeas(data.ideas || []);
      }
      setIdeasDisclosure(data.disclosure || null);
    } catch (e: any) {
      setIdeas([]);
      setIdeasErr(friendlyIdeasError(e?.message));
    } finally {
      setIdeasLoading(false);
    }
  }

  async function refreshAnalystConfig() {
    setACfgErr(null);
    try {
      const resp = await getAnalystConfig();
      setACfg(resp.config);
    } catch (e: any) {
      setACfg(null);
      setACfgErr(e?.message || "Failed to load analyst config");
    }
  }

  async function refreshDocMeta() {
    setDErr(null);
    try {
      const m = await docLoaderLatestMeta();
      setDMeta(m.meta || null);
    } catch (e: any) {
      setDMeta(null);
      setDErr(e?.message || "Failed to load doc-loader meta");
    }
  }

  async function refreshCoverage(limit = 50, region: string | null = null) {
    setCoverageLoading(true);
    setCoverageErr(null);
    try {
      const c = await docLoaderCoverage(limit, region);
      setCoverage(c);
    } catch (e: any) {
      setCoverage(null);
      setCoverageErr(e?.message || "Failed to load evidence coverage");
    } finally {
      setCoverageLoading(false);
    }
  }

  async function refreshAccounts(): Promise<string> {
    try {
      const res = await portfolioAccounts();
      if (res.accounts?.length) {
        setAvailableAccounts(res.accounts);
        // Auto-select the first non-MAIN account if current selection is MAIN
        const hasBroker = res.accounts.some((a) => a !== "MAIN");
        if (hasBroker) {
          const preferred = res.accounts.find((a) => a !== "MAIN") ?? portfolioAccountId;
          setPortfolioAccountId(preferred);
          return preferred;  // return so callers can use it immediately
        }
      }
    } catch {
      // ignore
    }
    return portfolioAccountId;
  }

  async function refreshPortfolio(
    window: PortfolioMetricsResponse["window"] = "year",
    accountId: string | null = null
  ) {
    setPLoading(true);
    setPErr(null);
    try {
      const pm = await portfolioMetrics(window, accountId || portfolioAccountId, workspaceRegion);
      setP(pm);
    } catch (e: any) {
      setP(null);
      setPErr(e?.message || "Failed to load portfolio metrics");
    } finally {
      setPLoading(false);
    }
  }

  async function refreshPortfolioPositions(accountId: string | null = null) {
    setPortfolioRowsLoading(true);
    setPortfolioRowsErr(null);
    try {
      const data = await portfolioPositions(accountId || portfolioAccountId, workspaceRegion);
      setPortfolioRows(Array.isArray(data.positions) ? data.positions : []);
      setPortfolioDownloadErr(null);
    } catch (e: any) {
      setPortfolioRows([]);
      setPortfolioRowsErr(e?.message || "Failed to load portfolio positions");
    } finally {
      setPortfolioRowsLoading(false);
    }
  }

  async function refreshPortfolioPerf(
    window: string = portfolioWindow,
    accountId: string | null = null,
    benchmarks: string[] = selectedBenchmarks,
  ) {
    setPortfolioPerfLoading(true);
    setPortfolioPerfErr(null);
    try {
      const acct = accountId || portfolioAccountId;
      const data = await portfolioPerformance(window, acct, workspaceRegion, benchmarks);
      setPortfolioPerf(data);
    } catch (e: any) {
      setPortfolioPerfErr(e?.message || "Failed to load performance data");
    } finally {
      setPortfolioPerfLoading(false);
    }
  }

  async function refreshPortfolioLots(accountId: string | null = null) {
    setPortfolioLotsLoading(true);
    try {
      const acct = accountId || portfolioAccountId;
      const data = await portfolioListLots(acct);
      setPortfolioLots(Array.isArray(data.lots) ? data.lots : []);
    } catch {
      setPortfolioLots([]);
    } finally {
      setPortfolioLotsLoading(false);
    }
  }

  async function handleAddLot() {
    if (!newLotSymbol.trim()) return;
    const qty = parseFloat(newLotQty);
    const price = parseFloat(newLotPrice);
    if (!Number.isFinite(qty) || qty <= 0) { setAddLotErr("Qty must be > 0"); return; }
    if (!Number.isFinite(price) || price <= 0) { setAddLotErr("Price must be > 0"); return; }
    setAddLotBusy(true);
    setAddLotErr(null);
    try {
      await portfolioAddLot(
        { symbol: newLotSymbol.trim().toUpperCase(), action: newLotAction, qty, price, trade_date: newLotDate, notes: newLotNotes || undefined },
        portfolioAccountId,
      );
      setNewLotSymbol(""); setNewLotQty(""); setNewLotPrice(""); setNewLotNotes("");
      setShowAddLot(false);
      await Promise.all([
        refreshPortfolioData(portfolioWindow, portfolioAccountId),
        refreshPortfolioLots(portfolioAccountId),
      ]);
    } catch (e: any) {
      setAddLotErr(e?.message || "Failed to add lot");
    } finally {
      setAddLotBusy(false);
    }
  }

  async function handleDeleteLot(lotId: string) {
    try {
      await portfolioDeleteLot(lotId, portfolioAccountId);
      setPortfolioLots((prev) => prev.filter((l) => l.lot_id !== lotId));
      await refreshPortfolioData(portfolioWindow, portfolioAccountId);
    } catch { /* silent */ }
  }

  async function refreshPortfolioData(
    window: PortfolioMetricsResponse["window"] = portfolioWindow,
    accountId: string | null = null
  ) {
    const acct = accountId || portfolioAccountId;
    await Promise.all([
      refreshPortfolio(window, acct),
      refreshPortfolioPositions(acct),
      refreshPortfolioPerf(window, acct),
    ]);
    // Load portfolio intelligence (non-blocking, best-effort)
    Promise.allSettled([portfolioFactorExposure(acct || undefined), portfolioAttribution("1y")])
      .then(([factors, attrib]) => {
        if (factors.status === "fulfilled") setPortfolioFactors(factors.value);
        if (attrib.status === "fulfilled") setPortfolioAttrib(attrib.value);
      });
  }

  async function refreshWatchedSymbols(region?: string | null) {
    try {
      const res = await watchlistGetSymbols(region || workspaceRegion);
      setWatchedSymbols(new Set(res.symbols || []));
    } catch {
      // Non-fatal; leave existing set
    }
  }

  async function refreshWatchlist(region?: string | null) {
    setWatchlistLoading(true);
    try {
      const res = await watchlistGet(region || workspaceRegion);
      setWatchlistItems(res.items || []);
    } catch {
      setWatchlistItems([]);
    } finally {
      setWatchlistLoading(false);
    }
  }

  async function handleWatchToggle(symbol: string) {
    setWatchlistBusy((prev) => new Set(prev).add(symbol));
    try {
      if (watchedSymbols.has(symbol)) {
        await watchlistRemove(symbol, workspaceRegion);
        setWatchedSymbols((prev) => { const s = new Set(prev); s.delete(symbol); return s; });
        setWatchlistItems((prev) => prev.filter((i) => i.symbol !== symbol));
      } else {
        await watchlistAdd(symbol, null, workspaceRegion);
        setWatchedSymbols((prev) => new Set(prev).add(symbol));
        void refreshWatchlist(workspaceRegion);
      }
    } catch {
      // ignore
    } finally {
      setWatchlistBusy((prev) => { const s = new Set(prev); s.delete(symbol); return s; });
    }
  }

  async function handleWatchlistManualAdd() {
    const sym = watchlistAddInput.trim().toUpperCase();
    if (!sym) return;
    setWatchlistAddBusy(true);
    try {
      await watchlistAdd(sym, null, workspaceRegion);
      setWatchlistAddInput("");
      setWatchedSymbols((prev) => new Set(prev).add(sym));
      await refreshWatchlist(workspaceRegion);
    } catch {
      // ignore
    } finally {
      setWatchlistAddBusy(false);
    }
  }

  async function uploadPortfolioFile(file: File) {
    setPortfolioUploadBusy(true);
    setPortfolioUploadMsg(null);
    setPortfolioRowsErr(null);
    setPErr(null);
    try {
      const resp = await portfolioImportCsv(file, portfolioAccountId);
      if (!resp?.ok) {
        throw new Error(resp?.error || "Portfolio import failed");
      }
      const fmt = resp?.format || "positions";
      const rows = Number(resp?.rows_upserted ?? resp?.rows_inserted ?? 0);
      const missingCostRows = Number(resp?.cost_basis_missing_rows ?? 0);
      if (fmt === "lots") {
        setPortfolioUploadMsg(`Imported ${rows} transaction${rows === 1 ? "" : "s"} from ${file.name}. Positions recomputed from lot history.`);
      } else if (missingCostRows > 0) {
        setPortfolioUploadMsg(
          `Imported ${rows} holdings from ${file.name}. Cost basis missing for ${missingCostRows} holding${missingCostRows === 1 ? "" : "s"}; returns are hidden until avg_cost is provided.`
        );
      } else {
        setPortfolioUploadMsg(rows > 0 ? `Imported ${rows} holdings from ${file.name}.` : `Imported ${file.name}.`);
      }
      await Promise.all([
        refreshPortfolioData(portfolioWindow, portfolioAccountId),
        refreshPortfolioLots(portfolioAccountId),
        refreshAccounts(),
      ]);
    } catch (e: any) {
      setPortfolioUploadMsg(null);
      setPortfolioRowsErr(e?.message || "Portfolio import failed");
    } finally {
      setPortfolioUploadBusy(false);
    }
  }

  function downloadPortfolioTemplate() {
    const sample = [
      "symbol,qty,avg_cost,currency",
      "AAPL,12,180,USD",
      "MSFT,6,340,USD",
      "NVDA,5,780,USD",
    ].join("\n");
    const blob = new Blob([sample], { type: "text/csv;charset=utf-8" });
    const href = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = href;
    a.download = "portfolio_positions_template.csv";
    a.click();
    URL.revokeObjectURL(href);
  }

  function downloadTransactionTemplate() {
    const sample = [
      "symbol,action,qty,price,trade_date,notes",
      "AAPL,buy,12,180.50,2024-01-15,Initial purchase",
      "MSFT,buy,6,340.00,2024-02-01,",
      "NVDA,buy,5,780.00,2024-03-10,",
      "AAPL,sell,4,195.00,2024-06-20,Partial exit",
    ].join("\n");
    const blob = new Blob([sample], { type: "text/csv;charset=utf-8" });
    const href = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = href;
    a.download = "portfolio_transactions_template.csv";
    a.click();
    URL.revokeObjectURL(href);
  }

  function downloadCurrentPortfolioCsv() {
    if (!portfolioRows.length) {
      setPortfolioDownloadErr("No portfolio rows available to download yet.");
      return;
    }
    const header = ["symbol", "qty", "avg_cost", "mkt_price", "mkt_value", "currency"];
    const lines = portfolioRows.map((row) =>
      [
        safeCsvCell(row.symbol),
        safeCsvCell(row.qty),
        safeCsvCell(row.avg_cost),
        safeCsvCell(row.mkt_price),
        safeCsvCell(row.mkt_value),
        safeCsvCell(row.currency || "USD"),
      ].join(",")
    );
    const content = [header.join(","), ...lines].join("\n");
    const blob = new Blob([content], { type: "text/csv;charset=utf-8" });
    const href = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = href;
    a.download = `portfolio_${(portfolioAccountId || "main").toLowerCase()}.csv`;
    a.click();
    URL.revokeObjectURL(href);
    setPortfolioDownloadErr(null);
  }

  useEffect(() => {
    if (!authReady || !authUserEmail) return;
    try {
      const sid = window.localStorage.getItem(analystSessionStorageKey);
      setAdvisorSessionId(sid || null);
      setAgentArtifactId(null);
      setAgentArtifactVersion(null);
    } catch {
      // ignore local storage access errors
    }
  }, [authReady, authUserEmail, analystSessionStorageKey]);

  useEffect(() => {
    if (!authReady || !authUserEmail) return;
    try {
      if (advisorSessionId) {
        window.localStorage.setItem(analystSessionStorageKey, advisorSessionId);
      } else {
        window.localStorage.removeItem(analystSessionStorageKey);
      }
    } catch {
      // ignore local storage access errors
    }
  }, [advisorSessionId, authReady, authUserEmail, analystSessionStorageKey]);

  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(LEFT_RAIL_WIDTH_KEY);
      const parsed = Number(raw);
      if (Number.isFinite(parsed)) {
        setLeftRailWidth(Math.max(MIN_LEFT_RAIL, Math.min(MAX_LEFT_RAIL, parsed)));
      }
    } catch {
      // ignore local storage access errors
    }
  }, []);

  useEffect(() => {
    try {
      window.localStorage.setItem(LEFT_RAIL_WIDTH_KEY, String(Math.round(leftRailWidth)));
    } catch {
      // ignore local storage access errors
    }
  }, [leftRailWidth]);

  useEffect(() => {
    if (!isResizingPanels) return;

    const getClientX = (evt: MouseEvent | TouchEvent) => {
      if ("touches" in evt) {
        const t = evt.touches[0];
        return t ? t.clientX : null;
      }
      return evt.clientX;
    };

    const onMove = (evt: MouseEvent | TouchEvent) => {
      const x = getClientX(evt);
      if (x == null) return;
      const rect = studioGridRef.current?.getBoundingClientRect();
      if (!rect) return;
      const next = x - rect.left - 5;
      const clamped = Math.max(MIN_LEFT_RAIL, Math.min(MAX_LEFT_RAIL, next));
      setLeftRailWidth(clamped);
    };

    const onUp = () => setIsResizingPanels(false);

    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
    window.addEventListener("touchmove", onMove, { passive: true });
    window.addEventListener("touchend", onUp);
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";

    return () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
      window.removeEventListener("touchmove", onMove);
      window.removeEventListener("touchend", onUp);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
    };
  }, [isResizingPanels]);

  useEffect(() => {
    let mounted = true;
    let bootstrapDone = false;
    const timeoutId = window.setTimeout(() => {
      if (!mounted || bootstrapDone) return;
      bootstrapDone = true;
      setAuthUserEmail(null);
      setAuthReady(true);
      router.replace("/login");
    }, 7000);

    supabase.auth.getSession()
      .then(({ data }) => {
        if (!mounted || bootstrapDone) return;
        bootstrapDone = true;
        window.clearTimeout(timeoutId);
        const session = data.session;
        if (!session) {
          setAuthUserEmail(null);
          setAuthReady(true);
          router.replace("/login");
          return;
        }
        setAuthUserEmail(session.user?.email ?? null);
        setAuthReady(true);
      })
      .catch(() => {
        if (!mounted || bootstrapDone) return;
        bootstrapDone = true;
        window.clearTimeout(timeoutId);
        setAuthUserEmail(null);
        setAuthReady(true);
        router.replace("/login");
      });

    const { data: sub } = supabase.auth.onAuthStateChange((_event, session) => {
      if (!mounted) return;
      window.clearTimeout(timeoutId);
      bootstrapDone = true;
      setAuthReady(true);
      if (!session) {
        setAuthUserEmail(null);
        router.replace("/login");
        return;
      }
      setAuthUserEmail(session.user?.email ?? null);
    });

    return () => {
      mounted = false;
      window.clearTimeout(timeoutId);
      sub.subscription.unsubscribe();
    };
  }, [router]);

  useEffect(() => {
    if (!authReady || !authUserEmail) return;
    refreshRows(30, workspaceRegion);
    refreshMeta(workspaceRegion);
    refreshCfg();
    refreshUserStrategy(workspaceRegion);
    refreshUserRecommendations(workspaceRegion);
    refreshAnalyst(20, workspaceRegion);
    refreshAnalystConfig();

    refreshDocMeta();
    refreshCoverage(50, workspaceRegion);
    void refreshAccounts().then((acct) => {
      refreshPortfolioData(portfolioWindow, acct);
      refreshPortfolioLots(acct);
    });
    void refreshWatchedSymbols(workspaceRegion);

    // Load user plan tier
    getUserPlan().then((res) => {
      if (res?.tier) setUserPlanTier(res.tier);
    }).catch(() => {});

    // Load proactive advisor insights
    getAdvisorInsights().then((res) => {
      if (Array.isArray(res?.insights)) setAdvisorInsights(res.insights);
    }).catch(() => {});

    // First-run welcome banner (show for first 3 sessions)
    const VISIT_KEY = "onyx_visit_count";
    const visits = parseInt(localStorage.getItem(VISIT_KEY) || "0", 10) + 1;
    localStorage.setItem(VISIT_KEY, String(visits));
    setSessionVisitCount(visits);
    if (visits <= 3) setShowWelcomeBanner(true);
  }, [authReady, authUserEmail]);

  useEffect(() => {
    if (!regionTouched && cfg?.region) {
      setWorkspaceRegion(cfg.region);
    }
  }, [cfg?.region, regionTouched]);

  useEffect(() => {
    if (!authReady || !authUserEmail) return;
    refreshRows(30, workspaceRegion);
    refreshMeta(workspaceRegion);
    refreshUserStrategy(workspaceRegion);
    refreshUserRecommendations(workspaceRegion);
    refreshAnalyst(20, workspaceRegion);
    refreshCoverage(50, workspaceRegion);
    refreshIdeas(workspaceRegion);
    refreshPortfolioData(portfolioWindow, portfolioAccountId);
  }, [workspaceRegion, authReady, authUserEmail]);

  // Lazy-load new stock panel tabs on first open
  useEffect(() => {
    if (!stockPanelSymbol) return;
    const sym = stockPanelSymbol;
    if (stockPanelTab === "case" && !stockPanelThesis) {
      Promise.allSettled([stockThesis(sym), stockThesisHistory(sym), stockForwardModel(sym)])
        .then(([t, th, fm]) => {
          setStockPanelThesis(t.status === "fulfilled" ? t.value : {} as any);
          if (th.status === "fulfilled") setStockPanelThesisHistory(th.value);
          if (fm.status === "fulfilled") setStockPanelForwardModel(fm.value);
        });
    }
    if (stockPanelTab === "health" && !stockPanelForensic) {
      Promise.allSettled([stockForensic(sym), stockInsider(sym)])
        .then(([f, ins]) => {
          setStockPanelForensic(f.status === "fulfilled" ? f.value : {} as any);
          setStockPanelInsider(ins.status === "fulfilled" ? ins.value : {} as any);
        });
    }
    if (stockPanelTab === "events" && !stockPanelCatalysts) {
      Promise.allSettled([stockCatalysts(sym), stockEarningsPreview(sym)])
        .then(([c, ep]) => {
          setStockPanelCatalysts(c.status === "fulfilled" ? c.value : []);
          setStockPanelEarningsPreview(ep.status === "fulfilled" ? ep.value : {} as any);
        });
    }
    if (stockPanelTab === "intel" && !stockPanelKnowledge) {
      stockKnowledge(sym).then(setStockPanelKnowledge).catch(() => setStockPanelKnowledge([]));
    }
  }, [stockPanelTab, stockPanelSymbol]);

  // Lazy-load monitoring events on expand
  useEffect(() => {
    if (!eventsExpanded || marketEvents !== null) return;
    Promise.allSettled([recentMarketEvents(15), earningsCalendar()])
      .then(([ev, ec]) => {
        if (ev.status === "fulfilled") setMarketEvents(ev.value);
        if (ec.status === "fulfilled") setEarningsCal((ec.value as any)?.items ?? []);
      });
  }, [eventsExpanded]);

  // Eager-load Today tab cards: earnings calendar + monitoring summary
  useEffect(() => {
    if (useCaseTab !== "today") return;
    if (earningsCal === null) {
      earningsCalendar()
        .then((r) => setEarningsCal((r as any)?.items ?? []))
        .catch(() => setEarningsCal([]));
    }
    if (monitoringItems.length === 0 && !monitoringLoading) {
      setMonitoringLoading(true);
      monitoringSummary(workspaceRegion)
        .then((r) => setMonitoringItems((r as any)?.items ?? []))
        .catch(() => {})
        .finally(() => setMonitoringLoading(false));
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [useCaseTab]);

  // Lazy-load warning flags on expand
  useEffect(() => {
    if (!warningExpanded || warningStocks !== null) return;
    warningFlagStocks().then((r) => setWarningStocks(r?.candidates ?? [])).catch(() => {});
  }, [warningExpanded]);

  // Lazy-load user screener rankings on expand; auto-compute if none exist yet
  useEffect(() => {
    if (!rankingsExpanded || myRankings !== null) return;
    const region = workspaceRegion ?? "us";
    (async () => {
      try {
        const r = await myScreenerRankings(region, 100);
        if (r?.rankings?.length) { setMyRankings(r.rankings); return; }
        // No rankings yet — auto-compute from screener scores
        await refreshMyScreenerRankings(region).catch(() => {});
        const r2 = await myScreenerRankings(region, 100);
        setMyRankings(r2?.rankings ?? []);
      } catch { setMyRankings([]); }
    })();
  }, [rankingsExpanded, workspaceRegion]);

  // Lazy-load My Portfolio data when that tab is first opened
  useEffect(() => {
    if (useCaseTab !== "portfolio" || enrichedHoldings !== null) return;
    const region = workspaceRegion ?? "us";
    setMyPortfolioLoading(true);
    // Use allSettled so a failure in one call doesn't wipe the others
    Promise.allSettled([
      portfolioEnrichedHoldings(undefined, region),
      portfolioRebalancePlan(undefined, region),
      portfolioHealthCheck(undefined, region),
    ]).then(([h, r, p]) => {
      setEnrichedHoldings(h.status === "fulfilled" ? (h.value?.holdings ?? []) : []);
      setRebalancePlan(r.status === "fulfilled" ? (r.value ?? null) : null);
      setPortfolioHealthData(p.status === "fulfilled" ? (p.value ?? null) : null);
    }).finally(() => setMyPortfolioLoading(false));
  }, [useCaseTab, workspaceRegion, enrichedHoldings]);

  const screenerRunTs = useMemo(() => {
    if (meta?.run_ts) return meta.run_ts;
    const first = rows[0] as any;
    return first?.run_ts || null;
  }, [meta?.run_ts, rows]);

  const lastRunText = useMemo(() => {
    if (!meta?.run_ts) return "No runs yet";
    return `${prettyModeLabel(meta.mode_label || meta.mode)} · ${fmtTs(meta.run_ts)}`;
  }, [meta]);

  const analystRunText = useMemo(() => {
    if (!aMeta?.run_ts) return "No analyst runs yet";
    const mode = aMeta.mode_label || aMeta.mode || "Analyst";
    return `${prettyModeLabel(mode)} · ${fmtTs(aMeta.run_ts)}`;
  }, [aMeta]);

  async function saveConfig(nextCfg: ScreenerConfig) {
    setSavingCfg(true);
    setCfgErr(null);
    try {
      const normalized = normalizeWeights(nextCfg);
      const resp = await updateScreenerConfig({ ...nextCfg, ...normalized });
      setCfg(resp.config);
      await refreshMeta(workspaceRegion);
    } catch (e: any) {
      setCfgErr(e?.message || "Failed to save config");
    } finally {
      setSavingCfg(false);
    }
  }

  async function saveAnalystConfig(nextCfg: Partial<AnalystConfig>) {
    setSavingACfg(true);
    setACfgErr(null);
    try {
      const resp = await updateAnalystConfig(nextCfg);
      setACfg(resp.config);
    } catch (e: any) {
      setACfgErr(e?.message || "Failed to save analyst config");
    } finally {
      setSavingACfg(false);
    }
  }

  async function onRunScreener() {
    setRunning(true);
    setScreenErr(null);
    try {
      const beforeTs = meta?.run_ts || null;
      await runScreener(cfg?.mode || null, workspaceRegion);

      const start = Date.now();
      const timeoutMs = 10 * 60 * 1000;
      const intervalMs = 4000;

      while (Date.now() - start < timeoutMs) {
        await new Promise((r) => setTimeout(r, intervalMs));
        try {
          const now = await screenerLatestMeta(workspaceRegion);
          if (now?.meta?.run_ts && now.meta.run_ts !== beforeTs) {
            setMeta(now.meta);
            break;
          }
        } catch {}
      }

      await refreshRows(30, workspaceRegion);
      await refreshMeta(workspaceRegion);
      await refreshCoverage(50, workspaceRegion);
    } catch (e: any) {
      setScreenErr(e?.message || "Run failed");
    } finally {
      setRunning(false);
    }
  }

  async function onRunAnalystPipeline() {
    setAPipelineRunning(true);
    setAErr(null);
    try {
      await runAnalystPipeline(
        {
          topN: 30,
          ideasLimit: 10,
          docLimit: null,
          targetRunTs: null,
        },
        workspaceRegion
      );
      await refreshDocMeta();
      await refreshAnalyst(20, workspaceRegion);
    } catch (e: any) {
      const regionQs = workspaceRegion ? `?region=${encodeURIComponent(workspaceRegion)}` : "";
      const url = `/api/engines/analyst/run-pipeline${regionQs}`;
      setAErr(`Pipeline run failed: ${e?.message || "Failed to fetch"} | ${url}`);
    } finally {
      setAPipelineRunning(false);
    }
  }

  async function openResearch(symbol: string) {
    setOpenSymbol(symbol);
    setResearch(null);
    setResearchErr(null);
    setResearchLoading(true);
    try {
      const r = await analystResearch(symbol, workspaceRegion);
      setResearch(r || null);
    } catch (e: any) {
      setResearch(null);
      setResearchErr(e?.message || "Failed to load research");
    } finally {
      setResearchLoading(false);
    }
  }

  async function openStockPanel(symbol: string, tab?: "research"|"case"|"health"|"events"|"intel") {
    setStockPanelSymbol(symbol);
    setOpenSymbol(null);
    setStockPanelResearch(null);
    setStockPanelResearchLoading(true);
    setStockPanelPriceHistory(null);
    setStockPanelComps(null);
    setStockPanelChatLog([]);
    setStockPanelWindow("year");
    // Reset new tab state
    setStockPanelTab(tab ?? "research");
    setStockPanelForensic(null);
    setStockPanelInsider(null);
    setStockPanelForwardModel(null);
    setStockPanelThesis(null);
    setStockPanelThesisHistory(null);
    setStockPanelKnowledge(null);
    setStockPanelCatalysts(null);
    setStockPanelEarningsPreview(null);
    const [researchResp, priceResp, compsResp] = await Promise.allSettled([
      analystResearch(symbol, workspaceRegion),
      stockPriceHistory(symbol, "year", workspaceRegion),
      stockComps(symbol, workspaceRegion),
    ]);
    setStockPanelResearchLoading(false);
    if (researchResp.status === "fulfilled") setStockPanelResearch(researchResp.value);
    if (priceResp.status === "fulfilled") setStockPanelPriceHistory(priceResp.value);
    if (compsResp.status === "fulfilled") setStockPanelComps(compsResp.value);
  }

  async function fetchStockPanelWindow(win: string) {
    if (!stockPanelSymbol) return;
    setStockPanelWindow(win);
    setStockPanelPriceLoading(true);
    try {
      const data = await stockPriceHistory(stockPanelSymbol, win, workspaceRegion);
      setStockPanelPriceHistory(data);
    } finally {
      setStockPanelPriceLoading(false);
    }
  }

  async function submitStockChat() {
    const q = stockPanelChatInput.trim();
    if (!q || !stockPanelSymbol || stockPanelChatBusy) return;
    setStockPanelChatBusy(true);
    setStockPanelChatLog((prev) => [...prev, { role: "user", text: q }]);
    setStockPanelChatInput("");
    try {
      const resp = await stockChat(stockPanelSymbol, q, stockPanelWindow, workspaceRegion);
      if (resp?.ok) {
        if (resp.actions?.window && resp.actions.window !== stockPanelWindow) {
          void fetchStockPanelWindow(resp.actions.window);
        }
        setStockPanelChatLog((prev) => [...prev, { role: "assistant", text: resp.explanation }]);
      }
    } finally {
      setStockPanelChatBusy(false);
    }
  }

  // Consumer-specific status signals
  const planReady = !!(strategy?.updated_at || strategy?.created_at);
  const planSavedAt = strategy?.updated_at || strategy?.created_at || null;
  const planSavedAtMs = parseTs(planSavedAt);
  const latestRecTs = useMemo(() => {
    let latest: number | null = null;
    for (const rec of uRecs) {
      const ts = parseTs(rec?.updated_at || rec?.created_at || null);
      if (ts != null && (latest == null || ts > latest)) latest = ts;
    }
    return latest;
  }, [uRecs]);
  const ideasAgeHours =
    latestRecTs != null ? Math.max(0, (Date.now() - Number(latestRecTs)) / (1000 * 60 * 60)) : null;
  const goalsSavedTone: "ready" | "missing" | "warning" =
    !planReady ? "missing" : strategyErr ? "warning" : "ready";
  const goalsSavedDetail = !planReady
    ? "No goals saved yet"
    : strategyErr
      ? "Goal save check has an error"
      : `Saved ${fmtTs(planSavedAt)}`;
  const ideasFreshTone: "ready" | "missing" | "warning" =
    !planReady
      ? "missing"
      : strategyRunBusy
        ? "warning"
        : uRecErr
          ? "warning"
          : !uRecRunId || uRecs.length === 0 || latestRecTs == null
            ? "missing"
            : planSavedAtMs != null && latestRecTs < planSavedAtMs
              ? "warning"
              : ideasAgeHours != null && ideasAgeHours > 48
                ? "warning"
                : "ready";
  const ideasFreshDetail = !planReady
    ? "Save goals first"
    : strategyRunBusy
      ? "Generating fresh ideas"
      : uRecErr
        ? "Idea pipeline has an error"
        : !uRecRunId || uRecs.length === 0 || latestRecTs == null
          ? "No ideas generated yet"
          : planSavedAtMs != null && latestRecTs < planSavedAtMs
            ? "Ideas are older than your latest saved goals"
            : ideasAgeHours != null && ideasAgeHours > 48
              ? `Ideas are stale (${fmtTs(new Date(latestRecTs).toISOString())})`
              : `Fresh as of ${fmtTs(new Date(latestRecTs).toISOString())}`;

  function weightInput(label: string, key: keyof ScreenerConfig, value: number | undefined) {
    return (
      <div className="weightRow">
        <label className="small">{label}</label>
        <input
          className="input"
          type="number"
          min={0}
          max={1}
          step={0.01}
          value={Number.isFinite(Number(value)) ? Number(value) : 0}
          onChange={(e) =>
            setCfg((prev) => (prev ? { ...prev, [key]: Number(e.target.value) } : prev))
          }
          disabled={!cfg}
        />
      </div>
    );
  }

  function numInput(
    label: string,
    value: number | undefined,
    onChange: (next: number) => void,
    step = 1,
    disabled?: boolean,
  ) {
    const isDisabled = disabled ?? !aCfg;
    return (
      <div className="weightRow">
        <label className="small">{label}</label>
        <input
          className="input"
          type="number"
          step={step}
          value={Number.isFinite(Number(value)) ? Number(value) : 0}
          onChange={(e) => onChange(Number(e.target.value))}
          disabled={isDisabled}
        />
      </div>
    );
  }

  function checklistTags(checklist: any | null | undefined) {
    const tags: string[] = [];
    if (!checklist) return tags;
    if (typeof checklist.evidence_chunk_count === "number") {
      tags.push(`E:${checklist.evidence_chunk_count}`);
    }
    if (checklist.min_evidence === false) tags.push("thin");
    if (checklist.revenue_trend) tags.push("rev");
    if (checklist.profitability_or_fcf) tags.push("profit");
    if (checklist.balance_sheet_risk) tags.push("risk");
    if (checklist.guidance_outlook) tags.push("outlook");
    return tags;
  }

  const copilotSuggestions = useMemo(() => {
    const out: string[] = [];
    if (!meta?.run_ts) out.push("Run screener to refresh the investable universe.");
    if (meta?.top_symbol) {
      out.push(`Review top screen: ${meta.top_symbol} (${fmtNum(meta.top_score, 2)}).`);
    }
    if (coverage?.summary?.pct != null && coverage.summary.pct < 0.6) {
      out.push(`Evidence coverage ${Math.round(coverage.summary.pct * 100)}% - run Evidence to improve explainability.`);
    }
    if (!aMeta?.run_ts && (dMeta?.run_ts || meta?.run_ts)) {
      out.push("Analyse to generate ranked, evidence-linked summaries.");
    }
    if (p?.cost_basis_complete && p?.total_pnl_pct != null) {
      out.push(`Portfolio PnL ${fmtNum(p.total_pnl_pct * 100, 2)}% for the selected window.`);
    } else if (p && p?.cost_basis_complete === false) {
      out.push("Cost basis missing for one or more holdings; returns are hidden until avg_cost is provided.");
    }
    return out;
  }, [
    meta?.run_ts,
    meta?.top_symbol,
    meta?.top_score,
    coverage?.summary?.pct,
    aMeta?.run_ts,
    dMeta?.run_ts,
    p?.cost_basis_complete,
    p?.total_pnl_pct,
  ]);

  const dataSourceSummary = useMemo(() => {
    const total = aRows.length;
    const withPrice = aRows.filter((r: any) => Number.isFinite(Number(r?.price_snapshot?.price))).length;
    const withTarget = aRows.filter((r: any) => r?.target_range?.available === true).length;
    const sourceCounts = new Map<string, number>();
    let latestPriceTs: number | null = null;
    for (const row of aRows as any[]) {
      const src = String(row?.price_snapshot?.source || "").trim().toLowerCase();
      if (src) sourceCounts.set(src, (sourceCounts.get(src) || 0) + 1);
      const ts = parseTs(row?.price_snapshot?.asof_ts || null);
      if (ts != null && (latestPriceTs == null || ts > latestPriceTs)) latestPriceTs = ts;
    }
    const asSourceKey = (v: unknown) => String(v || "").trim().toLowerCase();
    const toMarketProvider = (v: unknown): string => {
      const s = asSourceKey(v);
      if (!s) return "";
      if (s === "finnhub") return "Finnhub";
      if (s === "alpha_vantage" || s === "alphavantage") return "Alpha Vantage";
      if (s === "stooq_delayed" || s === "stooq") return "Stooq";
      return "";
    };
    const toFundamentalSource = (v: unknown): string => {
      const s = asSourceKey(v);
      if (!s) return "";
      if (s === "company_docs" || s === "sec_filings") {
        return workspaceRegion === "india" ? "NSE Filings" : "SEC Filings";
      }
      if (s === "company_facts" || s === "sec_company_facts_xbrl") {
        return workspaceRegion === "india" ? "NSE XBRL Facts" : "SEC Company Facts (XBRL)";
      }
      if (s === "nse_filings") return "NSE Filings";
      if (s === "nse_xbrl_facts") return "NSE XBRL Facts";
      return "";
    };

    const marketProviderCounts = new Map<string, number>();
    for (const row of aRows as any[]) {
      const label = toMarketProvider(row?.price_snapshot?.source);
      if (!label) continue;
      marketProviderCounts.set(label, (marketProviderCounts.get(label) || 0) + 1);
    }
    const marketProviders = [...marketProviderCounts.entries()]
      .sort((a, b) => b[1] - a[1])
      .map(([name, count]) => ({ name, count }));

    const fundamentalSourceCounts = new Map<string, number>();
    const addFundamentalSource = (v: unknown) => {
      const label = toFundamentalSource(v);
      if (!label) return;
      fundamentalSourceCounts.set(label, (fundamentalSourceCounts.get(label) || 0) + 1);
    };
    for (const row of aRows as any[]) {
      const used = String(row?.sources_used || "");
      if (used) {
        for (const raw of used.split("+")) {
          addFundamentalSource(raw);
        }
      }
      const map = row?.checklist_json?.source_map;
      if (map && typeof map === "object") {
        for (const val of Object.values(map)) {
          addFundamentalSource(val);
        }
      }
    }
    for (const idea of ideas as any[]) {
      const srcList = Array.isArray(idea?.source_list) ? idea.source_list : [];
      for (const s of srcList) {
        addFundamentalSource(s);
      }
    }

    // Ensure core filing providers are still visible even if counts are currently zero.
    addFundamentalSource(workspaceRegion === "india" ? "nse_filings" : "sec_filings");
    addFundamentalSource(workspaceRegion === "india" ? "nse_xbrl_facts" : "sec_company_facts_xbrl");
    const fundamentalSources = [...fundamentalSourceCounts.entries()]
      .sort((a, b) => b[1] - a[1])
      .map(([name, count]) => ({ name, count }));

    const priceCoverage = total > 0 ? withPrice / total : 0;
    const targetCoverage = total > 0 ? withTarget / total : 0;
    const freshHours =
      latestPriceTs == null ? null : Math.max(0, (Date.now() - latestPriceTs) / (1000 * 60 * 60));

    let priceState: "ok" | "warn" | "bad" = "ok";
    let priceLabel = "Healthy";
    if (withPrice > 0) {
      if ((freshHours != null && freshHours > 24) || priceCoverage < 0.7) {
        priceState = "warn";
        priceLabel = "Degraded";
      }
    } else {
      priceState = "bad";
      priceLabel = "Missing";
    }

    const docStatus = safeLower(dMeta?.status);
    let factsState: "ok" | "warn" | "bad" = "ok";
    let factsLabel = "Healthy";
    if (!dMeta?.run_ts) {
      factsState = "bad";
      factsLabel = "Missing";
    } else if (docStatus === "failed") {
      factsState = "bad";
      factsLabel = "Failed";
    } else if (docStatus === "running") {
      factsState = "warn";
      factsLabel = "Updating";
    }

    return {
      total,
      withPrice,
      withTarget,
      priceCoverage: total > 0 ? priceCoverage : 0,
      targetCoverage: total > 0 ? targetCoverage : 0,
      marketProviders,
      fundamentalSources,
      freshHours,
      priceState,
      priceLabel,
      factsState,
      factsLabel,
      fallbackChain: "Finnhub -> Alpha Vantage -> Stooq",
    };
  }, [aRows, dMeta?.run_ts, dMeta?.status, ideas, workspaceRegion]);

  function isStrategyCommand(prompt: string) {
    const p = prompt.trim().toLowerCase();
    if (!p) return false;
    const explicit = [
      "set strategy",
      "change strategy",
      "update strategy",
      "set weights",
      "change weights",
      "adjust weights",
      "tune weights",
      "rebalance weights",
      "strategy weights",
    ];
    if (explicit.some((kw) => p.includes(kw))) return true;
    if ((p.startsWith("strategy:") || p.startsWith("strategy ")) && p.length > 12) return true;
    return false;
  }

  async function applyPortfolioViewFromPrompt(prompt: string) {
    const p = String(prompt || "").trim().toLowerCase();
    if (!p) return false;
    const portfolioCues = [
      "portfolio",
      "holdings",
      "allocation",
      "weight",
      "performance",
      "return",
      "gainers",
      "losers",
      "risk",
      "concentration",
      "drawdown",
    ];
    if (!portfolioCues.some((cue) => p.includes(cue))) return false;

    let nextFocus = portfolioFocus;
    if (p.includes("loser") || p.includes("worst performer") || p.includes("down the most")) nextFocus = "losers";
    else if (p.includes("gainer") || p.includes("winner") || p.includes("up the most")) nextFocus = "gainers";
    else if (p.includes("risk") || p.includes("concentration")) nextFocus = "risk";
    else if (p.includes("allocation") || p.includes("weight")) nextFocus = "allocation";

    let nextWindow: PortfolioMetricsResponse["window"] = portfolioWindow;
    if (p.includes("3 year") || p.includes("3y")) nextWindow = "3y";
    else if (p.includes("5 year") || p.includes("5y")) nextWindow = "5y";
    else if (p.includes("all time") || p.includes("since inception") || p.includes("all")) nextWindow = "all";
    else if (p.includes("month") || p.includes("30 day")) nextWindow = "month";
    else if (p.includes("year") || p.includes("12 month")) nextWindow = "year";

    const topMatch = p.match(/\btop\s+(\d{1,2})\b/);
    const nextTop = topMatch ? Math.max(3, Math.min(20, Number(topMatch[1]) || portfolioTopN)) : portfolioTopN;

    let nextExplain = portfolioExplainMode;
    if (p.includes("plain english") || p.includes("simple words") || p.includes("easy to understand")) {
      nextExplain = "simple";
    } else if (p.includes("technical") || p.includes("detailed") || p.includes("more metrics")) {
      nextExplain = "advanced";
    }

    const changed =
      nextFocus !== portfolioFocus ||
      nextWindow !== portfolioWindow ||
      nextTop !== portfolioTopN ||
      nextExplain !== portfolioExplainMode;
    if (!changed) return false;

    switchTab("portfolio");
    setPortfolioFocus(nextFocus);
    setPortfolioTopN(nextTop);
    setPortfolioExplainMode(nextExplain);
    if (nextWindow !== portfolioWindow) {
      setPortfolioWindow(nextWindow);
      await refreshPortfolio(nextWindow, portfolioAccountId);
    }

    const focusLabel =
      nextFocus === "gainers"
        ? "top gainers"
        : nextFocus === "losers"
          ? "top losers"
          : nextFocus === "risk"
            ? "risk and concentration"
            : "allocation";
    const modeLabel = nextExplain === "simple" ? "plain-language" : "technical";
    setCopilotLog((prev) => [
      ...prev,
      {
        role: "assistant",
        text: `Updated your portfolio view: ${focusLabel}, ${nextWindow} window, top ${nextTop}, ${modeLabel} explanation.`,
      },
    ]);
    return true;
  }

  function formatAdvisorAnswer(resp: {
    insight?: string;
    key_points?: string[];
    candidates?: Array<{ symbol?: string; rationale?: string | null }>;
    style?: "conversational" | "structured" | string;
  }) {
    const blocks: string[] = [];
    const insight = String(resp.insight || "").trim();
    if (insight) blocks.push(insight);
    const style = String(resp.style || "").toLowerCase();

    const points = (resp.key_points || [])
      .map((k) => String(k || "").trim())
      .filter(Boolean);
    if (points.length) {
      const top = points.slice(0, 3);
      if (style === "conversational") {
        blocks.push(
          ["What matters most right now:", ...top.map((k) => `- ${k}`)].join("\n"),
        );
      } else {
        blocks.push(["Key points:", ...top.map((k) => `- ${k}`)].join("\n"));
      }
    }

    const candidates = (resp.candidates || [])
      .map((c) => {
        const sym = (c.symbol || "").trim();
        const rat = (c.rationale || "").trim();
        if (!sym && !rat) return null;
        if (sym && rat) return `- ${sym}: ${rat}`;
        return `- ${sym || rat}`;
      })
      .filter(Boolean) as string[];
    if (candidates.length) {
      if (style === "conversational") {
        blocks.push(
          ["If you want, I can also break down the names side by side:", ...candidates.slice(0, 2)].join("\n"),
        );
      } else {
        blocks.push(`Compared names:\n${candidates.slice(0, 3).join("\n")}`);
      }
    }

    return blocks.filter(Boolean).join("\n\n");
  }

  const chatEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [copilotLog, advisorBusy]);

  function resetAnalystAgentSession() {
    setAdvisorSessionId(null);
    setAgentArtifactId(null);
    setAgentArtifactVersion(null);
    setAgentMethodology(DEFAULT_AGENT_METHODOLOGY);
    setAgentMethodologyUpdatedAt(null);
    setAdvisorErr(null);
    setCopilotLog([]);
  }

  function applyAgentArtifactPlan(artifact: any) {
    const nextMethodology = extractAgentMethodology(artifact?.plan || null);
    setAgentMethodology(nextMethodology);
    const ts = String(artifact?.updated_at || artifact?.created_at || "").trim();
    setAgentMethodologyUpdatedAt(ts || null);
    return nextMethodology;
  }

  async function ensureAnalystAgentSession(objectiveSeed: string) {
    if (advisorSessionId) return advisorSessionId;
    const created = await createAnalystAgentSession({
      objective: objectiveSeed.slice(0, 3000),
      region: workspaceRegion,
    });
    const sid = String(created?.session?.session_id || "").trim();
    if (!sid) throw new Error("Unable to create analyst-agent session");
    setAdvisorSessionId(sid);
    const createdArtifact = (created as any)?.artifact;
    const artifactId = String(createdArtifact?.artifact_id || "").trim();
    if (artifactId) setAgentArtifactId(artifactId);
    const version = Number(createdArtifact?.version);
    setAgentArtifactVersion(Number.isFinite(version) ? version : null);
    applyAgentArtifactPlan(createdArtifact || null);
    return sid;
  }

  async function submitAdvisorPrompt(rawPrompt?: string) {
    const p = String(rawPrompt ?? advisorPrompt).trim();
    if (!p || advisorBusy) return;
    setAdvisorBusy(true);
    setAdvisorErr(null);
    setCopilotLog((prev) => [...prev, { role: "user", text: p }]);
    setAdvisorPrompt("");
    try {
      // Route to portfolio analytics chat when on Portfolio tab
      if (useCaseTab === "portfolio") {
        const chatResp = await portfolioChat(p, portfolioAccountId, portfolioWindow, workspaceRegion);
        if (chatResp?.ok) {
          const acts = chatResp.actions || {};

          // Highlight the relevant metric card
          if (chatResp.metric_focus && chatResp.metric_focus !== "general") {
            setPortfolioChatFocus(chatResp.metric_focus);
          }
          // Update holdings table focus (gainers / losers / risk / allocation)
          if (acts.focus) setPortfolioFocus(acts.focus);
          // Switch chart metric (% return vs $ value)
          if (acts.chart_metric) setPortfolioChartMetric(acts.chart_metric);

          // Apply benchmark and/or window changes — re-fetch performance data if either changed
          const newBenchmarks = acts.benchmarks ?? selectedBenchmarks;
          if (acts.benchmarks) setSelectedBenchmarks(acts.benchmarks);
          const newWindow = (acts.window ?? portfolioWindow) as typeof portfolioWindow;
          if (acts.window || acts.benchmarks) {
            setPortfolioWindow(newWindow);
            await refreshPortfolioPerf(newWindow, portfolioAccountId, newBenchmarks);
          }

          setCopilotLog((prev) => [...prev, { role: "assistant", text: chatResp.explanation || "I couldn't find a specific answer. Try asking about Sharpe ratio, drawdown, or returns." }]);
          return;
        }
      }
      const handledPortfolioView = await applyPortfolioViewFromPrompt(p);
      if (handledPortfolioView) return;
      if (isStrategyCommand(p)) {
        const resp = await advisorSetScreener(p);
        setCfg(resp.config);
        const conf = typeof resp.confidence === "number" ? `Confidence ${Math.round(resp.confidence * 100)}%.` : "";
        const saved = resp.saved === false ? "No changes saved." : "Changes saved.";
        const msg = [resp.explanation, saved, conf, resp.followup || "", resp.next_step || ""]
          .filter(Boolean)
          .join(" ");
        setCopilotLog((prev) => [...prev, { role: "assistant", text: msg }]);
        await refreshMeta(workspaceRegion);
      } else {
        // Stream Alex's response progressively via SSE
        const streamSid = advisorSessionId ?? "advisor";
        // Add placeholder "thinking..." message
        setCopilotLog((prev) => [...prev, { role: "assistant", text: "…" }]);
        let finalText = "";
        await new Promise<void>((resolve) => {
          const abort = streamAdvisorMessage(
            p,
            streamSid,
            (token) => {
              finalText += token;
              setCopilotLog((prev) => {
                const next = [...prev];
                next[next.length - 1] = { role: "assistant", text: finalText };
                return next;
              });
            },
            () => resolve(),
            (_err) => {
              // Fall back to a static message on stream error
              setCopilotLog((prev) => {
                const next = [...prev];
                next[next.length - 1] = { role: "assistant", text: finalText || "I'm having trouble connecting right now. Please try again." };
                return next;
              });
              resolve();
            },
          );
          // Cleanup abort on unmount would require a ref — skip for simplicity
          void abort;
        });

        // Also kick off analyst pipeline update in background
        try {
          const sid = await ensureAnalystAgentSession(p);
          await postAnalystAgentMessage(sid, p);
          const artifactResp = await generateAnalystAgentArtifact(sid, {
            forceNewVersion: true,
            useLlm: true,
          });
          const artifact = (artifactResp as any)?.artifact || {};
          const artifactId = String(artifact?.artifact_id || "").trim();
          const version = Number(artifact?.version);
          if (artifactId) setAgentArtifactId(artifactId);
          setAgentArtifactVersion(Number.isFinite(version) ? version : null);
          const prevMethodology = agentMethodology;
          const nextMethodology = applyAgentArtifactPlan(artifact);
          const methodChips = methodologyDeltaChips(prevMethodology, nextMethodology);
          if (methodChips.length) {
            setCopilotLog((prev) => {
              const next = [...prev];
              next[next.length - 1] = { ...next[next.length - 1], methodChips };
              return next;
            });
          }
          await runAnalystAgent(sid, { artifactId: artifactId || null, region: workspaceRegion });
          void refreshAnalyst(20, workspaceRegion);
        } catch {
          // Pipeline update is best-effort; streaming response already shown
        }
      }
    } catch (e: any) {
      const msg = String(e?.message || "Analyst agent request failed");
      if (msg.toLowerCase().includes("session not found")) {
        setAdvisorSessionId(null);
        setAgentArtifactId(null);
        setAgentArtifactVersion(null);
        setAgentMethodology(DEFAULT_AGENT_METHODOLOGY);
        setAgentMethodologyUpdatedAt(null);
      }
      setAdvisorErr(msg);
    } finally {
      setAdvisorBusy(false);
    }
  }

  function MiniStep({
    title,
    pillClass,
    pillText,
    ts,
    buttonText,
    onRun,
    disabled,
    err,
  }: {
    title: string;
    pillClass: string;
    pillText: string;
    ts: string;
    buttonText: string;
    onRun: () => void;
    disabled: boolean;
    err?: string | null;
  }) {
    return (
      <div className="pipelineCard">
        <div className="rowBetween">
          <div className="sectionTitle miniText">{title}</div>
          <span className={`${pillClass} miniText`}>{pillText}</span>
        </div>
        <div className="small miniText" style={{ marginTop: 4 }}>
          Last run: <span className="mono">{ts}</span>
        </div>
        {err ? (
          <div className="small miniText" style={{ marginTop: 4, color: "#a1351d" }}>
            {err}
          </div>
        ) : null}
        <div className="row" style={{ marginTop: 6 }}>
          <button className="btn btnPrimary miniButton" onClick={onRun} disabled={disabled}>
            {buttonText}
          </button>
        </div>
      </div>
    );
  }

  const ideasBySymbol = useMemo(() => {
    const m = new Map<string, AnalystIdea>();
    for (const i of ideas) {
      const sym = String(i?.symbol || "").toUpperCase();
      if (!sym || m.has(sym)) continue;
      m.set(sym, i);
    }
    return m;
  }, [ideas]);

  const analystRowBySymbol = useMemo(() => {
    const m = new Map<string, AnalystRankingRow>();
    for (const r of aRows) {
      const sym = String(r?.symbol || "").toUpperCase();
      if (!sym || m.has(sym)) continue;
      m.set(sym, r);
    }
    return m;
  }, [aRows]);

  const feedbackByRecommendation = useMemo(() => {
    const byRec = new Map<string, RecommendationFeedbackRow>();
    const bySymbol = new Map<string, RecommendationFeedbackRow>();
    for (const row of uFeedback) {
      const recId = String(row.recommendation_id || "").trim();
      const sym = String(row.symbol || "").trim().toUpperCase();
      if (recId && !byRec.has(recId)) byRec.set(recId, row);
      if (sym && !bySymbol.has(sym)) bySymbol.set(sym, row);
    }
    return { byRec, bySymbol };
  }, [uFeedback]);

  const candidateBySymbol = useMemo(() => {
    const m = new Map<string, UserCandidateRow>();
    for (const c of uCandidates) {
      const sym = String(c.symbol || "").toUpperCase();
      if (!sym || m.has(sym)) continue;
      m.set(sym, c);
    }
    return m;
  }, [uCandidates]);

  const lookupCandidates = useMemo(() => {
    const bySymbol = new Map<string, { symbol: string; name: string }>();
    const upsert = (symbolRaw: unknown, nameRaw: unknown) => {
      const symbol = String(symbolRaw || "").trim().toUpperCase();
      if (!symbol) return;
      const name = String(nameRaw || "").trim();
      const prev = bySymbol.get(symbol);
      if (!prev) {
        bySymbol.set(symbol, { symbol, name });
        return;
      }
      if (!prev.name && name) bySymbol.set(symbol, { symbol, name });
    };
    for (const r of aRows as any[]) upsert(r?.symbol, r?.name);
    for (const i of ideas as any[]) upsert(i?.symbol, i?.name);
    for (const s of rows as any[]) upsert(s?.symbol, s?.name);
    return [...bySymbol.values()].sort((a, b) => a.symbol.localeCompare(b.symbol));
  }, [aRows, ideas, rows]);

  async function runQuickLookup() {
    const raw = String(quickLookup || "").trim();
    if (!raw) return;
    const q = raw.toUpperCase();
    setQuickLookupErr(null);

    const exactSymbol = lookupCandidates.find((c) => c.symbol === q);
    if (exactSymbol) {
      openResearch(exactSymbol.symbol);
      return;
    }

    const exactName = lookupCandidates.find((c) => c.name && c.name.toUpperCase() === q);
    if (exactName) {
      openResearch(exactName.symbol);
      return;
    }

    const partial = lookupCandidates.find(
      (c) => c.symbol.includes(q) || (c.name && c.name.toUpperCase().includes(q)),
    );
    if (partial) {
      openResearch(partial.symbol);
      return;
    }

    try {
      setQuickLookupBusy(true);
      const remote = await symbolLookup(raw, workspaceRegion, 8);
      const picked = (remote?.results || [])[0];
      if (picked?.symbol) {
        setQuickLookup(picked.symbol);
        openResearch(picked.symbol);
        return;
      }
      setQuickLookupErr("No match found in the region universe.");
    } catch (e: any) {
      setQuickLookupErr(e?.message || "Lookup failed. Try again.");
    } finally {
      setQuickLookupBusy(false);
    }
  }

  const sortedAnalystRows = useMemo(() => {
    return [...aRows].sort((a, b) => {
      const aQuality = qualitySortRank((a as any).view);
      const bQuality = qualitySortRank((b as any).view);
      if (aQuality !== bQuality) return aQuality - bQuality;

      const aAction = actionSortRank({
        view: (a as any).view,
        upsidePct: (a as any).upside_pct ?? null,
        targetAvailable: (a as any).target_range?.available ?? null,
      });
      const bAction = actionSortRank({
        view: (b as any).view,
        upsidePct: (b as any).upside_pct ?? null,
        targetAvailable: (b as any).target_range?.available ?? null,
      });
      if (aAction !== bAction) return aAction - bAction;

      const aScore = Number((a as any).score ?? NaN);
      const bScore = Number((b as any).score ?? NaN);
      if (Number.isFinite(aScore) && Number.isFinite(bScore) && aScore !== bScore) return bScore - aScore;

      return String(a.symbol || "").localeCompare(String(b.symbol || ""));
    });
  }, [aRows]);

  const shortlistCompositeSeries = useMemo(
    () => sortedAnalystRows.map((row) => extractScores((row as any)?.checklist_json || {}).composite),
    [sortedAnalystRows],
  );

  const bestIdeaCards = useMemo(() => {
    return sortedAnalystRows
      .filter((row) => {
        const rowAny = row as any;
        const action = recommendationBadge({
          view: rowAny?.view,
          upsidePct: rowAny?.upside_pct ?? null,
          targetAvailable: rowAny?.target_range?.available ?? null,
        }).label;
        const quality = viewBadge((rowAny?.view || "NEUTRAL") as AnalystView).label;
        const scores = extractScores(rowAny?.checklist_json || {});
        const dqLabel = String((rowAny?.data_quality_v1?.label || "")).toLowerCase();

        // Consumer-facing quality gate:
        // only keep names that are not explicit Sell, have non-weak quality score,
        // and are not flagged low data-quality.
        if (action === "Sell" || quality === "Sell") return false;
        if (Number.isFinite(scores.quality) && scores.quality < 50) return false;
        if (dqLabel === "low") return false;
        return true;
      })
      .map((row) => {
        const sym = String(row?.symbol || "").toUpperCase();
        const idea = ideasBySymbol.get(sym);
        const rowAny = row as any;
        const ideaAny = idea as any;
        return {
          symbol: row.symbol,
          name: idea?.name || "",
          view: rowAny?.view ?? ideaAny?.view,
          upside_pct: rowAny?.upside_pct ?? ideaAny?.upside_pct ?? null,
          target_range: rowAny?.target_range ?? ideaAny?.target_range ?? null,
          price_snapshot: rowAny?.price_snapshot ?? ideaAny?.price_snapshot ?? null,
          why_now:
            ideaAny?.why_now ||
            ideaAny?.summary ||
            rowAny?.why_now ||
            rowAny?.explanation_short ||
            "-",
        };
      });
  }, [sortedAnalystRows, ideasBySymbol]);

  const ledgerRows = useMemo(
    () => sortedAnalystRows.slice(Math.min(TOP_IDEA_COUNT, sortedAnalystRows.length)),
    [sortedAnalystRows, TOP_IDEA_COUNT],
  );

  const personalizedRecommendations = useMemo(() => {
    return [...uRecs].sort((a, b) => {
      const ac = Number(a.confidence ?? NaN);
      const bc = Number(b.confidence ?? NaN);
      if (Number.isFinite(ac) && Number.isFinite(bc) && ac !== bc) return bc - ac;
      return String(a.symbol || "").localeCompare(String(b.symbol || ""));
    });
  }, [uRecs]);

  const whyNotSelectedRows = useMemo(() => {
    const selected = new Set(
      personalizedRecommendations
        .map((r) => String(r.symbol || "").toUpperCase())
        .filter(Boolean),
    );
    return uCandidates
      .filter((c) => {
        const sym = String(c.symbol || "").toUpperCase();
        return !!sym && !selected.has(sym);
      })
      .sort((a, b) => Number(b.fit_score || -1) - Number(a.fit_score || -1))
      .slice(0, 12);
  }, [uCandidates, personalizedRecommendations]);

  const portfolioRowsWithMetrics = useMemo(() => {
    return portfolioRows
      .map((row) => {
        const qty = Number(row.qty || 0);
        const avgCost = Number(row.avg_cost || 0);
        const hasCostBasis = (row.cost_basis_known ?? (avgCost > 0)) === true;
        const price = Number(row.mkt_price || 0);
        const markedValueRaw = Number(row.mkt_value || 0);
        const currentValue = Number.isFinite(markedValueRaw) && markedValueRaw !== 0 ? markedValueRaw : qty * price;
        const costValue = hasCostBasis ? qty * avgCost : null;
        const pnl = costValue != null ? currentValue - costValue : null;
        const pnlPct = costValue != null && costValue > 0 && pnl != null ? pnl / costValue : null;
        return {
          ...row,
          qty,
          avgCost,
          hasCostBasis,
          price,
          currentValue,
          costValue,
          pnl,
          pnlPct,
        };
      })
      .filter((row) => !!String(row.symbol || "").trim());
  }, [portfolioRows]);

  const portfolioCostBasisKnownCount = useMemo(
    () => portfolioRowsWithMetrics.filter((row) => row.hasCostBasis).length,
    [portfolioRowsWithMetrics]
  );

  const portfolioCostBasisTotalCount = portfolioRowsWithMetrics.length;

  const portfolioCostBasisComplete = useMemo(() => {
    if (typeof p?.cost_basis_complete === "boolean") return p.cost_basis_complete;
    if (!portfolioCostBasisTotalCount) return false;
    return portfolioCostBasisKnownCount === portfolioCostBasisTotalCount;
  }, [p?.cost_basis_complete, portfolioCostBasisKnownCount, portfolioCostBasisTotalCount]);

  const portfolioMissingCostSymbols = useMemo(() => {
    if (Array.isArray(p?.cost_basis_missing_symbols) && p.cost_basis_missing_symbols.length) {
      return p.cost_basis_missing_symbols.slice(0, 8);
    }
    return portfolioRowsWithMetrics
      .filter((row) => !row.hasCostBasis)
      .map((row) => String(row.symbol || "").toUpperCase())
      .filter(Boolean)
      .slice(0, 8);
  }, [p?.cost_basis_missing_symbols, portfolioRowsWithMetrics]);

  const portfolioValue = useMemo(() => {
    if (Number.isFinite(Number(p?.total_value))) return Number(p?.total_value);
    return portfolioRowsWithMetrics.reduce((acc, row) => acc + Number(row.currentValue || 0), 0);
  }, [p?.total_value, portfolioRowsWithMetrics]);

  const portfolioCost = useMemo(() => {
    if (!portfolioCostBasisComplete) return null;
    if (Number.isFinite(Number(p?.total_cost))) return Number(p?.total_cost);
    return portfolioRowsWithMetrics.reduce((acc, row) => acc + Number(row.costValue || 0), 0);
  }, [p?.total_cost, portfolioRowsWithMetrics, portfolioCostBasisComplete]);

  const portfolioPnL = useMemo(() => {
    if (!portfolioCostBasisComplete) return null;
    if (Number.isFinite(Number(p?.total_pnl))) return Number(p?.total_pnl);
    return portfolioRowsWithMetrics.reduce((acc, row) => acc + Number(row.pnl || 0), 0);
  }, [p?.total_pnl, portfolioRowsWithMetrics, portfolioCostBasisComplete]);

  const portfolioPnLPct = useMemo(() => {
    if (!portfolioCostBasisComplete) return null;
    if (p?.total_pnl_pct != null && Number.isFinite(Number(p.total_pnl_pct))) return Number(p.total_pnl_pct);
    return typeof portfolioCost === "number" && portfolioCost > 0 && typeof portfolioPnL === "number"
      ? portfolioPnL / portfolioCost
      : null;
  }, [p?.total_pnl_pct, portfolioCost, portfolioPnL, portfolioCostBasisComplete]);

  const portfolioRowsRanked = useMemo(() => {
    const rows = [...portfolioRowsWithMetrics];
    if (portfolioFocus === "gainers") {
      rows.sort((a, b) => Number(b.pnlPct ?? -Infinity) - Number(a.pnlPct ?? -Infinity));
    } else if (portfolioFocus === "losers") {
      rows.sort((a, b) => Number(a.pnlPct ?? Infinity) - Number(b.pnlPct ?? Infinity));
    } else if (portfolioFocus === "risk") {
      rows.sort((a, b) => Number(b.currentValue || 0) - Number(a.currentValue || 0));
    } else {
      rows.sort((a, b) => Number(b.currentValue || 0) - Number(a.currentValue || 0));
    }
    return rows;
  }, [portfolioRowsWithMetrics, portfolioFocus]);

  const portfolioVisibleRows = useMemo(
    () => portfolioRowsRanked.slice(0, Math.max(3, Math.min(20, portfolioTopN))),
    [portfolioRowsRanked, portfolioTopN]
  );

  const portfolioTopWeight = useMemo(() => {
    if (!portfolioValue || portfolioValue <= 0 || !portfolioRowsRanked.length) return null;
    return Number(portfolioRowsRanked[0].currentValue || 0) / portfolioValue;
  }, [portfolioRowsRanked, portfolioValue]);

  const portfolioTopThreeWeight = useMemo(() => {
    if (!portfolioValue || portfolioValue <= 0) return null;
    const sum = portfolioRowsRanked.slice(0, 3).reduce((acc, row) => acc + Number(row.currentValue || 0), 0);
    return sum / portfolioValue;
  }, [portfolioRowsRanked, portfolioValue]);

  const portfolioTableRows = useMemo(() => {
    const rows = [...portfolioRowsWithMetrics];
    if (portfolioSortCol === "symbol") {
      rows.sort((a, b) =>
        portfolioSortDir === "asc"
          ? String(a.symbol).localeCompare(String(b.symbol))
          : String(b.symbol).localeCompare(String(a.symbol))
      );
    } else {
      const getVal = (row: (typeof rows)[0]): number => {
        switch (portfolioSortCol) {
          case "qty": return Number(row.qty || 0);
          case "avgCost": return Number(row.avgCost || 0);
          case "price": return Number(row.price || 0);
          case "pnl": return row.hasCostBasis ? Number(row.pnl ?? -Infinity) : -Infinity;
          case "pnlPct": return row.hasCostBasis ? Number(row.pnlPct ?? -Infinity) : -Infinity;
          case "weight": return portfolioValue > 0 ? Number(row.currentValue || 0) / portfolioValue : 0;
          default: return Number(row.currentValue || 0);
        }
      };
      rows.sort((a, b) =>
        portfolioSortDir === "asc" ? getVal(a) - getVal(b) : getVal(b) - getVal(a)
      );
    }
    return rows;
  }, [portfolioRowsWithMetrics, portfolioSortCol, portfolioSortDir, portfolioValue]);

  const portfolioNarrative = useMemo(() => {
    if (!portfolioRowsWithMetrics.length) {
      return "Upload a CSV to start. Once uploaded, Onyx will explain performance in plain language and highlight concentration risk.";
    }
    if (!portfolioCostBasisComplete) {
      const missingCount = Math.max(0, portfolioCostBasisTotalCount - portfolioCostBasisKnownCount);
      const sample = portfolioMissingCostSymbols.length ? ` Missing cost basis symbols: ${portfolioMissingCostSymbols.join(", ")}.` : "";
      return `Cost basis is missing for ${missingCount} holding${missingCount === 1 ? "" : "s"}, so gain/loss and return are hidden for now.${sample} Upload avg_cost to unlock performance returns.`;
    }
    const direction = Number(portfolioPnL || 0) > 0 ? "up" : Number(portfolioPnL || 0) < 0 ? "down" : "flat";
    const topName = String(portfolioRowsRanked[0]?.symbol || "your largest position");
    const topWeightText = portfolioTopWeight != null ? fmtPct(portfolioTopWeight, 1) : "—";
    const top3Text = portfolioTopThreeWeight != null ? fmtPct(portfolioTopThreeWeight, 1) : "—";
    if (portfolioExplainMode === "advanced") {
      return `Portfolio is ${direction} ${fmtPct(portfolioPnLPct, 1)} with PnL ${fmtMoney(portfolioPnL, 0)}. Largest position ${topName} at ${topWeightText}; top-3 concentration ${top3Text}.`;
    }
    return `Your portfolio is ${direction} by ${fmtPct(portfolioPnLPct, 1)} so far. Biggest position is ${topName} (${topWeightText} of portfolio). Top 3 holdings are ${top3Text} combined, so check concentration risk.`;
  }, [
    portfolioRowsWithMetrics.length,
    portfolioCostBasisComplete,
    portfolioCostBasisKnownCount,
    portfolioCostBasisTotalCount,
    portfolioMissingCostSymbols,
    portfolioPnL,
    portfolioPnLPct,
    portfolioRowsRanked,
    portfolioTopWeight,
    portfolioTopThreeWeight,
    portfolioExplainMode,
  ]);

  if (!authReady) {
    return (
      <div className="container studio">
        <div className="panel">Checking secure session…</div>
      </div>
    );
  }

  if (!authUserEmail) {
    return (
      <div className="container studio">
        <div className="panel">Redirecting to login…</div>
      </div>
    );
  }

  return (
    <div className="container studio">
      <div className="topBar" style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap", marginBottom: 12 }}>
        {/* Brand (grid-area: brand on mobile) */}
        <div className="topBarBrand" style={{ flexShrink: 0 }}>
          <a href="/" style={{ textDecoration: "none", color: "inherit" }}>
            <h1 className="brandTitle">Onyx</h1>
          </a>
        </div>
        {/* Nav tabs (grid-area: tabs on mobile — scrolls horizontally) */}
        <nav className="topNavTabs">
          {(["today", "portfolio", "ideas", "performance"] as UseCaseTab[]).map((t) => (
            <button
              key={t}
              className={`topNavTab${useCaseTab === t ? " topNavTabActive" : ""}`}
              onClick={() => switchTab(t)}
            >
              {t === "today" ? "Today" : t === "portfolio" ? "Portfolio" : t === "ideas" ? "Ideas" : "Performance"}
            </button>
          ))}
        </nav>

        {/* Center: quick lookup */}
        <div className="quickLookupGroup" style={{ flex: "1 1 200px", minWidth: 0, maxWidth: 340 }}>
          <input
            list="quick-lookup-list"
            className="input quickLookupInput"
            value={quickLookup}
            onChange={(e) => {
              setQuickLookup(e.target.value);
              if (quickLookupErr) setQuickLookupErr(null);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                void runQuickLookup();
              }
            }}
            placeholder="Lookup ticker…"
          />
          <datalist id="quick-lookup-list">
            {lookupCandidates.slice(0, 300).map((c) => (
              <option key={c.symbol} value={c.symbol}>
                {c.name ? `${c.symbol} — ${c.name}` : c.symbol}
              </option>
            ))}
          </datalist>
          <button className="btn btnTopSubtle" onClick={() => void runQuickLookup()} disabled={quickLookupBusy}>
            {quickLookupBusy ? "…" : "Go"}
          </button>
        </div>

        {/* Right: portfolio metrics + controls */}
        <div className="topMetrics">
          {/* Portfolio value */}
          {portfolioHealthData?.portfolio_value ? (
            <span className="metricChip">
              <span className="metricChipValue">
                {portfolioHealthData.portfolio_value >= 1_000_000
                  ? `$${(portfolioHealthData.portfolio_value / 1_000_000).toFixed(2)}M`
                  : `$${Math.round(portfolioHealthData.portfolio_value / 1000)}K`}
              </span>
            </span>
          ) : null}
          {/* Total P&L from computed memos */}
          {portfolioPnL != null ? (
            <span className={`metricChip ${portfolioPnL >= 0 ? "metricChipPositive" : "metricChipNegative"}`}>
              {portfolioPnL >= 0 ? "+" : ""}${Math.abs(Math.round(portfolioPnL)).toLocaleString()}
              {portfolioPnLPct != null ? ` (${portfolioPnLPct >= 0 ? "+" : ""}${(portfolioPnLPct * 100).toFixed(1)}%)` : ""}
            </span>
          ) : null}
          {/* Alignment score */}
          {portfolioHealthData?.alignment_pct != null ? (
            <span className="metricChip metricChipAccent" title="Portfolio alignment with analyst views">
              ⚡{Math.round(portfolioHealthData.alignment_pct)}% aligned
            </span>
          ) : null}
          {/* Region */}
          <select
            className="input inlineRegionSelect"
            value={workspaceRegion}
            style={{ padding: "5px 8px", fontSize: 12, width: "auto" }}
            onChange={(e) => {
              const nextRegion = e.target.value;
              setRegionTouched(true);
              setWorkspaceRegion(nextRegion);
              setCfg((prev) => (prev ? { ...prev, region: nextRegion } : prev));
            }}
          >
            <option value="us">US</option>
            <option value="india">India</option>
          </select>
          {/* Advisor toggle */}
          <button
            className={`railToggleBtn${advisorRailOpen ? " railToggleBtnActive" : ""}`}
            title={advisorRailOpen ? "Hide analyst panel" : "Show analyst panel"}
            onClick={() => {
              const next = !advisorRailOpen;
              setAdvisorRailOpen(next);
              localStorage.setItem("advisorRailOpen_v2", String(next));
            }}
          >
            {/* Panel-left icon */}
            <svg width="15" height="12" viewBox="0 0 15 12" fill="none" aria-hidden="true">
              <rect x="0.6" y="0.6" width="13.8" height="10.8" rx="1.8" stroke="currentColor" strokeWidth="1.25" fill="none"/>
              <line x1="5.2" y1="0.6" x2="5.2" y2="11.4" stroke="currentColor" strokeWidth="1.25"/>
              <circle cx="2.8" cy="3.5" r="0.9" fill="currentColor" opacity="0.6"/>
              <circle cx="2.8" cy="6" r="0.9" fill="currentColor" opacity="0.6"/>
              <circle cx="2.8" cy="8.5" r="0.9" fill="currentColor" opacity="0.6"/>
            </svg>
            Analyst
          </button>
          {/* Account & Settings */}
          <a href="/settings" className="topAccountLink settingsLink" title={authUserEmail || "Account & Settings"}>
            <svg width="15" height="15" viewBox="0 0 15 15" fill="none" aria-hidden="true">
              <circle cx="7.5" cy="5" r="2.5" stroke="currentColor" strokeWidth="1.3" fill="none"/>
              <path d="M2 13c0-3.038 2.462-5.5 5.5-5.5S13 9.962 13 13" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" fill="none"/>
            </svg>
            <span className="settingsLinkEmail">{authUserEmail ? authUserEmail.split("@")[0] : "Account"}</span>
          </a>
        </div>
      </div>
      {quickLookupErr ? (
        <div className="small" style={{ color: "#a1351d", marginTop: -4, marginBottom: 8 }}>
          {quickLookupErr}
        </div>
      ) : null}
      <div
        ref={studioGridRef}
        className={`studioGrid ${isResizingPanels ? "isResizing" : ""} ${advisorRailOpen ? "railOpen" : "railClosed"}`}
        style={{ "--rail-width": `${leftRailWidth}px` } as CSSProperties}
      >
        <aside className="advisorRail">
      <section className="card chatMainCard">
        <div className="chatMainTop">
          <div className="rowBetween chatTitleRow">
            <div className="inlineSignalRow">
              <span className="panelTitle chatTitle">Talk to your analyst</span>
            </div>
          </div>
          <div className="row chatTopActions" style={{ gap: 8 }}>
            <button className="btn btnTopSubtle" onClick={resetAnalystAgentSession} disabled={advisorBusy}>
              New chat
            </button>
          </div>
        </div>

        <div className="chatShell chatMainShell">
          <div className="chatPanel compactChat">
            {!copilotLog.length ? (
              <div className="chatBubble">
                {'Try: "Show high-conviction ideas with valuation upside and downside controls."'}
              </div>
            ) : null}
            {copilotLog.map((m, i) => (
              <div key={`${m.role}-${i}`} className={`chatBubble ${m.role === "user" ? "chatBubbleUser" : ""}`}>
                <strong>{m.role === "user" ? "You" : "Onyx"}:</strong> {m.text}
                {m.role === "assistant" && m.methodChips?.length ? (
                  <div className="chatMethodChipRow">
                    {m.methodChips.map((chip, idx) => (
                      <span key={`${chip}-${idx}`} className="chatMethodChip">
                        {chip}
                      </span>
                    ))}
                  </div>
                ) : null}
              </div>
            ))}
            <div ref={chatEndRef} />
          </div>
          <div className="chatComposer chatComposerDock">
            <div className="chatInputRow">
              <input
                className="input chatInput"
                value={advisorPrompt}
                onChange={(e) => setAdvisorPrompt(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    submitAdvisorPrompt();
                  }
                }}
                placeholder={
                  useCaseTab === "portfolio"
                    ? 'Ask about your portfolio (e.g. "What\'s my Sharpe ratio?", "Show my biggest drawdown")'
                    : useCaseTab === "performance"
                    ? 'Ask about your track record (e.g. "Why did my BUY calls miss?", "Which signals worked?")'
                    : 'Ask with metrics (e.g. "Compare upside, conviction, and risk")'
                }
              />
              <button className="btn btnPrimary chatSendBtn" onClick={() => submitAdvisorPrompt()} disabled={advisorBusy}>
                {advisorBusy ? "Thinking…" : "Send"}
              </button>
            </div>
          </div>
        </div>
        {advisorErr ? <div className="small" style={{ marginTop: 8, color: "#a1351d" }}>{advisorErr}</div> : null}
      </section>
        </aside>
        <div
          className="studioDivider"
          role="separator"
          aria-orientation="vertical"
          aria-label="Resize panels"
          onMouseDown={(e) => {
            e.preventDefault();
            setIsResizingPanels(true);
          }}
          onTouchStart={(e) => {
            e.preventDefault();
            setIsResizingPanels(true);
          }}
        />
        <main className="mainStage">

          {useCaseTab === "today" ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
              {/* Greeting */}
              <div>
                <h2 style={{ fontSize: "1.25rem", fontWeight: 700, margin: 0, letterSpacing: "-0.015em" }}>
                  Good morning — here&apos;s what matters today.
                </h2>
                <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginTop: 4 }}>
                  {new Date().toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric", year: "numeric" })}
                </div>
              </div>

              {/* First-run welcome banner — shown for first 3 sessions */}
              {showWelcomeBanner && (
                <div
                  style={{
                    background: "rgba(10,132,255,0.08)",
                    border: "1px solid rgba(10,132,255,0.2)",
                    borderRadius: 10,
                    padding: "14px 16px",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: 12,
                  }}
                >
                  <div style={{ flex: 1 }}>
                    <div style={{ fontWeight: 700, fontSize: "0.9rem", marginBottom: 4 }}>
                      Welcome to Onyx — here&apos;s what to look at first
                    </div>
                    <div style={{ fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.5 }}>
                      {enrichedHoldings && enrichedHoldings.length > 0
                        ? "Your portfolio is loaded. Head to the Portfolio tab to see your holdings scored with conviction ratings."
                        : "Start by uploading a CSV or connecting your broker in the Portfolio tab to get personalized analysis."}
                    </div>
                  </div>
                  <div style={{ display: "flex", gap: 8, flexShrink: 0 }}>
                    <button
                      className="btn btnPrimary"
                      style={{ fontSize: "0.8rem", padding: "5px 12px" }}
                      onClick={() => { setShowWelcomeBanner(false); switchTab("portfolio"); }}
                    >
                      {enrichedHoldings && enrichedHoldings.length > 0 ? "View portfolio →" : "Connect portfolio →"}
                    </button>
                    <button
                      className="btn"
                      style={{ fontSize: "0.8rem", padding: "5px 10px", color: "var(--muted)" }}
                      onClick={() => setShowWelcomeBanner(false)}
                    >
                      ✕
                    </button>
                  </div>
                </div>
              )}

              {/* Portfolio Pulse Banner */}
              {portfolioHealthData && (
                <div className="pulseBanner">
                  <span style={{ fontWeight: 700, fontSize: 13 }}>Portfolio Pulse</span>
                  {portfolioHealthData.alignment_pct != null && (
                    <span className="metricChip metricChipAccent">&#x26A1; {portfolioHealthData.alignment_pct}% aligned</span>
                  )}
                  {portfolioHealthData.forensic_flags != null && portfolioHealthData.forensic_flags > 0 && (
                    <span className="metricChip" style={{ color: "var(--tone-warn)" }}>&#x26A0; {portfolioHealthData.forensic_flags} forensic flags</span>
                  )}
                  {portfolioHealthData.uncovered_count != null && portfolioHealthData.uncovered_count > 0 && (
                    <span className="metricChip metricChipNeutral">{portfolioHealthData.uncovered_count} uncovered</span>
                  )}
                  {portfolioHealthData.portfolio_value != null && portfolioHealthData.portfolio_value > 0 && (
                    <span className="metricChip" style={{ marginLeft: "auto" }}>
                      ${portfolioHealthData.portfolio_value.toLocaleString(undefined, { maximumFractionDigits: 0 })}
                    </span>
                  )}
                  <button className="btn btnSecondary" style={{ fontSize: "0.72rem", padding: "3px 8px" }}
                    onClick={() => switchTab("portfolio")}>View portfolio &rarr;</button>
                </div>
              )}

              {/* 3-column brief grid */}
              <div className="todayGrid">
                {/* Earnings This Week */}
                <div className="briefCard">
                  <div style={{ fontSize: "0.7rem", letterSpacing: "0.1em", color: "var(--muted)", marginBottom: 8, textTransform: "uppercase" }}>Earnings This Week</div>
                  {!earningsCal ? (
                    <div className="small" style={{ color: "var(--muted)" }}>Loading&hellip;</div>
                  ) : earningsCal.length === 0 ? (
                    <div className="small" style={{ color: "var(--muted)", lineHeight: 1.5 }}>
                      No earnings this week for your holdings.{" "}
                      {!(enrichedHoldings && enrichedHoldings.length > 0) && (
                        <button onClick={() => switchTab("portfolio")}
                          style={{ background: "none", border: "none", color: "#3b82f6", cursor: "pointer", fontSize: "inherit", padding: 0, textDecoration: "underline" }}>
                          Add holdings to track earnings.
                        </button>
                      )}
                    </div>
                  ) : earningsCal.slice(0, 5).map((ec, i) => (
                    <div key={i} style={{ marginBottom: 6, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <button onClick={() => openStockPanel(ec.symbol!, "events")}
                        style={{ background: "none", border: "none", color: "#3b82f6", fontWeight: 700, fontSize: 13, cursor: "pointer", padding: 0 }}>
                        {ec.symbol}
                      </button>
                      <span className="small" style={{ color: "var(--muted)" }}>
                        {ec.report_date ? new Date(ec.report_date).toLocaleDateString("en-US", { month: "short", day: "numeric" }) : "—"}
                      </span>
                    </div>
                  ))}
                  {earningsCal && earningsCal.length > 5 && (
                    <div className="small" style={{ color: "var(--muted)", marginTop: 4 }}>+{earningsCal.length - 5} more</div>
                  )}
                </div>

                {/* Thesis Updates */}
                <div className={`briefCard ${monitoringItems.some(m => (m.analyst_view || "").includes("broken")) ? "briefCardWarn" : "briefCardGood"}`}>
                  <div style={{ fontSize: "0.7rem", letterSpacing: "0.1em", color: "var(--muted)", marginBottom: 8, textTransform: "uppercase" }}>Thesis Updates</div>
                  {monitoringLoading ? (
                    <div className="small" style={{ color: "var(--muted)" }}>Loading&hellip;</div>
                  ) : monitoringItems.length === 0 ? (
                    <div className="small" style={{ color: "var(--muted)" }}>No active positions monitored.</div>
                  ) : monitoringItems.slice(0, 5).map((item) => (
                    <div key={item.symbol} style={{ marginBottom: 6, display: "flex", justifyContent: "space-between", alignItems: "center", cursor: "pointer" }}
                      onClick={() => openStockPanel(item.symbol)}>
                      <span style={{ fontWeight: 700, fontSize: 13 }}>{item.symbol}</span>
                      <span className="small" style={{ color: (item.analyst_view || "").includes("broken") ? "var(--tone-warn)" : "var(--tone-good)" }}>
                        {(item.analyst_view || "").includes("broken") ? "&#x26A0; Challenged" : "&#x2713; Ok"}
                      </span>
                    </div>
                  ))}
                  {monitoringItems.length > 5 && (
                    <div className="small" style={{ color: "var(--muted)", marginTop: 4 }}>+{monitoringItems.length - 5} more</div>
                  )}
                  <button className="btn btnSecondary" style={{ fontSize: "0.72rem", padding: "3px 8px", marginTop: 8 }}
                    onClick={() => switchTab("portfolio")}>View all &rarr;</button>
                </div>

                {/* New Ideas */}
                <div className="briefCard briefCardGood">
                  <div style={{ fontSize: "0.7rem", letterSpacing: "0.1em", color: "var(--muted)", marginBottom: 8, textTransform: "uppercase" }}>Top Ideas</div>
                  {personalizedRecommendations.length === 0 ? (
                    <div className="small" style={{ color: "var(--muted)" }}>
                      No ideas yet. Go to Ideas tab to generate picks.
                    </div>
                  ) : personalizedRecommendations.filter(r => String(r.action || "").toUpperCase() === "BUY").slice(0, 5).map((rec) => (
                    <div key={String(rec.recommendation_id || rec.symbol)} style={{ marginBottom: 6, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <button onClick={() => openStockPanel(String(rec.symbol || "").toUpperCase())}
                        style={{ background: "none", border: "none", color: "#3b82f6", fontWeight: 700, fontSize: 13, cursor: "pointer", padding: 0 }}>
                        {rec.symbol}
                      </button>
                      <span className="small" style={{ color: "var(--tone-good)" }}>
                        {rec.confidence ? `${Math.round(Number(rec.confidence))}%` : "BUY"}
                      </span>
                    </div>
                  ))}
                  <button className="btn btnSecondary" style={{ fontSize: "0.72rem", padding: "3px 8px", marginTop: 8 }}
                    onClick={() => switchTab("ideas")}>View all &rarr;</button>
                </div>
              </div>

              {/* Advisor Brief — proactive insights from Alex */}
              {advisorInsights.length > 0 && (
                <section className="card">
                  <h3 className="sectionTitleMain panelTitle" style={{ marginBottom: 12 }}>
                    Alex flagged {advisorInsights.length} thing{advisorInsights.length !== 1 ? "s" : ""} for you
                  </h3>
                  <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                    {advisorInsights.slice(0, 3).map((ins, i) => {
                      const urgencyColor = ins.urgency === "high" ? "#e05c4b" : ins.urgency === "medium" ? "#e8b84b" : "#4a9eff";
                      const icon = ins.type === "earnings" ? "📅" : ins.type === "thesis_update" ? "📈" : ins.type === "forensic_flag" ? "⚠️" : "🔔";
                      return (
                        <div key={i} style={{ background: "#1a2030", borderRadius: 8, padding: "12px 14px" }}>
                          <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
                            <span style={{ fontSize: 16 }}>{icon}</span>
                            {ins.symbol && (
                              <button
                                onClick={() => setStockPanelSymbol(ins.symbol)}
                                style={{ background: "#2a3444", border: "none", borderRadius: 4, padding: "2px 8px", color: "#3b82f6", fontSize: 12, cursor: "pointer", fontWeight: 700 }}
                              >
                                {ins.symbol}
                              </button>
                            )}
                            <span style={{ fontSize: "0.85rem", fontWeight: 600, flex: 1 }}>{ins.headline}</span>
                            {ins.urgency && ins.urgency !== "normal" && (
                              <span style={{ fontSize: 11, color: urgencyColor, fontWeight: 600, flexShrink: 0 }}>
                                {ins.urgency === "high" ? "Urgent" : "Notable"}
                              </span>
                            )}
                          </div>
                          {ins.detail && (
                            <p style={{ fontSize: "0.8rem", color: "var(--muted)", margin: 0, lineHeight: 1.5 }}>&ldquo;{ins.detail}&rdquo;</p>
                          )}
                          {ins.action && (
                            <p style={{ fontSize: "0.78rem", color: "#4a9eff", margin: "6px 0 0", fontStyle: "italic" }}>{ins.action}</p>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </section>
              )}

              {/* Recent Events feed */}
              {marketEvents && marketEvents.length > 0 && (
                <section className="card">
                  <h3 className="sectionTitleMain panelTitle" style={{ marginBottom: 12 }}>Recent Events</h3>
                  <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                    {marketEvents.slice(0, 6).map((ev, i) => {
                      const sev = (ev.severity || "").toUpperCase();
                      const sevColor = sev === "HIGH" ? "#e05c4b" : sev === "MED" || sev === "MEDIUM" ? "#e8b84b" : "#6b7280";
                      const sevLabel = sev === "HIGH" ? "Important" : sev === "MED" || sev === "MEDIUM" ? "Notable" : "FYI";
                      const ts = ev.created_at ? new Date(ev.created_at) : null;
                      const diffMs = ts ? Date.now() - ts.getTime() : null;
                      const relTime = diffMs == null ? "" : diffMs < 3600000 ? `${Math.round(diffMs / 60000)}m ago`
                        : diffMs < 86400000 ? `${Math.round(diffMs / 3600000)}h ago` : "Yesterday";
                      return (
                        <div key={i} style={{ background: "#1a2030", borderRadius: 8, padding: "10px 12px", display: "flex", alignItems: "center", gap: 10 }}>
                          <span style={{ background: sevColor + "22", color: sevColor, borderRadius: 4, padding: "2px 7px", fontSize: 11, fontWeight: 600, flexShrink: 0 }}>{sevLabel}</span>
                          {ev.symbol && (
                            <button onClick={() => openStockPanel(ev.symbol!)}
                              style={{ background: "#2a3444", border: "none", borderRadius: 4, padding: "2px 8px", color: "#3b82f6", fontSize: 12, cursor: "pointer", fontWeight: 700 }}>
                              {ev.symbol}
                            </button>
                          )}
                          {ev.title && <span style={{ fontSize: 12, color: "#c8d8e8", flex: 1 }}>{ev.title}</span>}
                          {relTime && <span style={{ fontSize: 11, color: "#4b5563", flexShrink: 0 }}>{relTime}</span>}
                        </div>
                      );
                    })}
                  </div>
                </section>
              )}
            </div>
          ) : null}

          {useCaseTab === "portfolio" ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 16, paddingTop: 8 }}>
              {/* ── Portfolio Health Strip ── */}
              {portfolioHealthData && (() => {
                // Derive distinct accounts from enriched holdings (client-side)
                const acctSet = new Set<string>();
                (enrichedHoldings ?? []).forEach(h => { if (h.account_id) acctSet.add(h.account_id); });
                const accts = [...acctSet].sort();
                return (
                  <section className="card" style={{ padding: "12px 16px" }}>
                    <div className="row" style={{ gap: 16, flexWrap: "wrap", alignItems: "center" }}>
                      <span style={{ fontSize: "0.72rem", letterSpacing: "0.12em", color: "var(--muted)", textTransform: "uppercase", marginRight: 4 }}>Portfolio Health</span>
                      {portfolioHealthData.alignment_pct != null && (
                        <span className="pillStatus">Alignment: {portfolioHealthData.alignment_pct}%</span>
                      )}
                      {portfolioHealthData.holdings_count != null && (
                        <span className="pillStatus">Holdings: {portfolioHealthData.holdings_count}</span>
                      )}
                      {portfolioHealthData.uncovered_count != null && portfolioHealthData.uncovered_count > 0 && (
                        <span className="pillStatus" style={{ color: "var(--muted)" }}>Uncovered: {portfolioHealthData.uncovered_count}</span>
                      )}
                      {portfolioHealthData.forensic_flags != null && portfolioHealthData.forensic_flags > 0 && (
                        <span className="pillStatus" style={{ color: "#f59e0b" }}>⚠ Forensic flags: {portfolioHealthData.forensic_flags}</span>
                      )}
                      {portfolioHealthData.portfolio_value != null && portfolioHealthData.portfolio_value > 0 && (
                        <span className="pillStatus" style={{ marginLeft: "auto" }}>
                          Value: ${portfolioHealthData.portfolio_value.toLocaleString(undefined, { maximumFractionDigits: 0 })}
                        </span>
                      )}
                      {/* Account filter pills — only shown when multiple accounts exist */}
                      {accts.length > 1 && (
                        <div className="row" style={{ gap: 6, marginLeft: 8 }}>
                          <button
                            className={`btn ${myPortfolioAccountFilter === null ? "" : "btnSecondary"}`}
                            style={{ fontSize: "0.72rem", padding: "2px 8px" }}
                            onClick={() => {
                              setMyPortfolioAccountFilter(null);
                              const first = accts[0] ?? portfolioAccountId;
                              setPortfolioAccountId(first);
                              void refreshPortfolioData(portfolioWindow, first);
                              void refreshPortfolioLots(first);
                            }}
                          >All</button>
                          {accts.map(a => (
                            <span key={a} style={{ display: "inline-flex", alignItems: "center", gap: 2 }}>
                              <button
                                className={`btn ${myPortfolioAccountFilter === a ? "" : "btnSecondary"}`}
                                style={{ fontSize: "0.72rem", padding: "2px 8px" }}
                                onClick={() => {
                                  setMyPortfolioAccountFilter(a);
                                  setPortfolioAccountId(a);
                                  void refreshPortfolioData(portfolioWindow, a);
                                  void refreshPortfolioLots(a);
                                }}
                              >{(() => {
                    const up = a.toUpperCase();
                    if (up === "MAIN") return "Main";
                    if (up === "IBKR_MAIN" || up === "IBKR") return "IBKR";
                    if (up.startsWith("PLAID_") || up.startsWith("PLAID-") || up.startsWith("PLAID·")) return "Plaid";
                    if (a.startsWith("Plaid-") || a.startsWith("plaid-")) return "Plaid";
                    return a.length > 10 ? a.slice(0, 9) + "…" : a;
                  })()}</button>
                              {a !== "MAIN" && (
                                <button
                                  className="btn"
                                  title={`Remove account ${a}`}
                                  style={{ fontSize: "0.65rem", padding: "2px 5px", color: "#e05c4b", lineHeight: 1 }}
                                  onClick={async () => {
                                    if (!confirm(`Remove all positions and lots for account "${a}"? This cannot be undone.`)) return;
                                    await portfolioDeleteAccount(a).catch(() => {});
                                    setEnrichedHoldings(null);
                                    setRebalancePlan(null);
                                    setPortfolioHealthData(null);
                                    setMyPortfolioAccountFilter(null);
                                    setPortfolioAccountId("MAIN");
                                    void refreshPortfolioData(portfolioWindow, "MAIN");
                                  }}
                                >×</button>
                              )}
                            </span>
                          ))}
                        </div>
                      )}
                      <button className="btn btnSecondary" style={{ fontSize: "0.75rem", padding: "4px 10px" }} onClick={() => {
                        setEnrichedHoldings(null);
                        setRebalancePlan(null);
                        setPortfolioHealthData(null);
                        setMyPortfolioAccountFilter(null);
                      }}>Refresh</button>
                    </div>
                  </section>
                );
              })()}

              {myPortfolioLoading && (
                <section className="card" style={{ padding: 24, textAlign: "center", color: "var(--muted)" }}>
                  Loading portfolio intelligence…
                </section>
              )}

              {!myPortfolioLoading && enrichedHoldings !== null && enrichedHoldings.length === 0 && (
                <section className="card" style={{ padding: 32, textAlign: "center" }}>
                  <div style={{ fontSize: "2rem", marginBottom: 12 }}>📊</div>
                  <h3 style={{ fontSize: "1rem", fontWeight: 700, margin: "0 0 8px" }}>Upload a CSV or connect your broker to see your portfolio scored</h3>
                  <p style={{ fontSize: "0.85rem", color: "var(--muted)", marginBottom: 20, maxWidth: 400, margin: "0 auto 20px" }}>
                    Once connected, you&apos;ll see conviction ratings, analyst views, target weights, and a prioritized trade plan for every holding.
                  </p>
                  <div style={{ display: "flex", gap: 8, justifyContent: "center", flexWrap: "wrap" }}>
                    <button
                      className="btn btnPrimary"
                      style={{ fontSize: "0.85rem" }}
                      onClick={() => setShowCsvModal(true)}
                    >
                      Upload CSV
                    </button>
                    <button
                      className="btn"
                      style={{ fontSize: "0.85rem" }}
                      onClick={() => router.push("/settings")}
                    >
                      Connect broker
                    </button>
                    <button
                      className="btn"
                      style={{ fontSize: "0.75rem", padding: "4px 10px", color: "var(--muted)" }}
                      onClick={() => { setEnrichedHoldings(null); setRebalancePlan(null); setPortfolioHealthData(null); }}
                    >
                      Retry
                    </button>
                    <button
                      className="btn"
                      style={{ fontSize: "0.75rem", padding: "4px 10px", color: "var(--muted)" }}
                      onClick={() => portfolioDebugHoldings().then(d => setPortfolioDebugInfo(d ?? null))}
                    >
                      Diagnose
                    </button>
                  </div>
                  {portfolioDebugInfo && (
                    <pre style={{ marginTop: 12, textAlign: "left", fontSize: "0.72rem", background: "var(--surface)", padding: 12, borderRadius: 6, overflowX: "auto" }}>
                      {JSON.stringify(portfolioDebugInfo, null, 2)}
                    </pre>
                  )}
                </section>
              )}

              {/* ── Trade Plan ── */}
              {!myPortfolioLoading && rebalancePlan?.trades && rebalancePlan.trades.length > 0 && (
                <UpgradeGate
                  feature="trade_plan"
                  currentTier={userPlanTier}
                  onTrial={(tier) => activateTrial(tier).then(() => getUserPlan()).then(r => { if (r?.tier) setUserPlanTier(r.tier); }).catch(() => {})}
                  onUpgrade={(tier) => createCheckoutSession(tier, window.location.href, window.location.href).then(r => { if (r?.checkout_url) window.location.href = r.checkout_url; }).catch(() => {})}
                >
                <section className="card">
                  <h3 className="sectionTitleMain panelTitle" style={{ marginBottom: 12 }}>TRADE PLAN</h3>
                  <div style={{ overflowX: "auto" }}>
                    <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.82rem" }}>
                      <thead>
                        <tr style={{ color: "var(--muted)", textTransform: "uppercase", fontSize: "0.7rem", letterSpacing: "0.08em" }}>
                          <th style={{ textAlign: "left", padding: "6px 8px", fontWeight: 600 }}>#</th>
                          <th style={{ textAlign: "left", padding: "6px 8px", fontWeight: 600 }}>Action</th>
                          <th style={{ textAlign: "left", padding: "6px 8px", fontWeight: 600 }}>Symbol</th>
                          <th style={{ textAlign: "right", padding: "6px 8px", fontWeight: 600 }}>Current</th>
                          <th style={{ textAlign: "right", padding: "6px 8px", fontWeight: 600 }}>Target</th>
                          <th style={{ textAlign: "right", padding: "6px 8px", fontWeight: 600 }}>Delta</th>
                          <th style={{ textAlign: "right", padding: "6px 8px", fontWeight: 600 }}>Est. $</th>
                          <th style={{ textAlign: "left", padding: "6px 8px", fontWeight: 600 }}>Rationale</th>
                        </tr>
                      </thead>
                      <tbody>
                        {rebalancePlan.trades.slice(0, 20).map((t) => {
                          const isSell = t.trade_action === "SELL";
                          const isBuy = t.trade_action === "BUY";
                          const actionColor = isSell ? "#ef4444" : isBuy ? "#22c55e" : "var(--muted)";
                          return (
                            <tr key={t.symbol} style={{ borderTop: "1px solid var(--border)" }}
                              onClick={() => setStockPanelSymbol(t.symbol)}
                              className="tableRow"
                            >
                              <td style={{ padding: "7px 8px", color: "var(--muted)" }}>{t.priority}</td>
                              <td style={{ padding: "7px 8px", fontWeight: 700, color: actionColor }}>{t.trade_action}</td>
                              <td style={{ padding: "7px 8px", fontWeight: 600 }}>
                                {t.symbol}
                                {t.forensic_flag && <span style={{ color: "#f59e0b", marginLeft: 4 }}>⚠</span>}
                              </td>
                              <td style={{ padding: "7px 8px", textAlign: "right" }}>
                                {t.current_weight != null ? `${t.current_weight.toFixed(1)}%` : "—"}
                              </td>
                              <td style={{ padding: "7px 8px", textAlign: "right" }}>
                                {t.target_weight != null ? `${t.target_weight.toFixed(1)}%` : "—"}
                              </td>
                              <td style={{ padding: "7px 8px", textAlign: "right", color: (t.delta_weight ?? 0) >= 0 ? "#22c55e" : "#ef4444" }}>
                                {t.delta_weight != null ? `${t.delta_weight >= 0 ? "+" : ""}${t.delta_weight.toFixed(1)}%` : "—"}
                              </td>
                              <td style={{ padding: "7px 8px", textAlign: "right", color: "var(--muted)" }}>
                                {t.est_dollars != null ? `${t.est_dollars >= 0 ? "+" : ""}$${Math.abs(t.est_dollars).toLocaleString(undefined, { maximumFractionDigits: 0 })}` : "—"}
                              </td>
                              <td style={{ padding: "7px 8px", color: "var(--muted)", maxWidth: 220, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                                {t.rationale || "—"}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </section>
                </UpgradeGate>
              )}

              {/* ── Holdings with Analyst Overlay ── */}
              {!myPortfolioLoading && enrichedHoldings && enrichedHoldings.length > 0 && (() => {
                const visibleHoldings = myPortfolioAccountFilter
                  ? enrichedHoldings.filter(h => h.account_id === myPortfolioAccountFilter)
                  : enrichedHoldings;
                if (visibleHoldings.length === 0) return null;
                return (
                <section className="card">
                  <h3 className="sectionTitleMain panelTitle" style={{ marginBottom: 12 }}>
                    HOLDINGS + ANALYST VIEW
                    {myPortfolioAccountFilter && (
                      <span style={{ fontSize: "0.72rem", fontWeight: 400, color: "var(--muted)", marginLeft: 8 }}>
                        {myPortfolioAccountFilter.replace(/^PLAID_/, "Plaid·")}
                      </span>
                    )}
                  </h3>
                  <div style={{ overflowX: "auto" }}>
                    <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.82rem" }}>
                      <thead>
                        <tr style={{ color: "var(--muted)", textTransform: "uppercase", fontSize: "0.7rem", letterSpacing: "0.08em" }}>
                          <th style={{ textAlign: "left", padding: "6px 8px", fontWeight: 600 }}>Symbol</th>
                          <th style={{ textAlign: "right", padding: "6px 8px", fontWeight: 600 }}>Qty</th>
                          <th style={{ textAlign: "right", padding: "6px 8px", fontWeight: 600 }}>Avg Cost</th>
                          <th style={{ textAlign: "right", padding: "6px 8px", fontWeight: 600 }}>Price</th>
                          <th style={{ textAlign: "right", padding: "6px 8px", fontWeight: 600 }}>Value</th>
                          <th style={{ textAlign: "right", padding: "6px 8px", fontWeight: 600 }}>Current %</th>
                          <th style={{ textAlign: "right", padding: "6px 8px", fontWeight: 600 }}>Target %</th>
                          <th style={{ textAlign: "right", padding: "6px 8px", fontWeight: 600 }}>Delta</th>
                          <th style={{ textAlign: "center", padding: "6px 8px", fontWeight: 600 }}>Action</th>
                          <th style={{ textAlign: "center", padding: "6px 8px", fontWeight: 600 }}>Conv</th>
                          <th style={{ textAlign: "center", padding: "6px 8px", fontWeight: 600 }}>⚠</th>
                        </tr>
                      </thead>
                      <tbody>
                        {visibleHoldings.map((h) => {
                          const action = (h.analyst_action || "").toUpperCase();
                          const actionColor = action === "SELL" ? "#ef4444" : action === "BUY" ? "#22c55e" : action === "HOLD" ? "#60a5fa" : "var(--muted)";
                          const deltaColor = (h.delta_weight ?? 0) >= 0 ? "#22c55e" : "#ef4444";
                          return (
                            <tr key={h.symbol} style={{ borderTop: "1px solid var(--border)", cursor: "pointer" }}
                              onClick={() => setStockPanelSymbol(h.symbol)}
                              className="tableRow"
                            >
                              <td style={{ padding: "7px 8px", fontWeight: 600 }}>{h.symbol}</td>
                              <td style={{ padding: "7px 8px", textAlign: "right", color: "var(--muted)" }}>
                                {h.qty != null ? h.qty.toLocaleString(undefined, { maximumFractionDigits: 2 }) : "—"}
                              </td>
                              <td style={{ padding: "7px 8px", textAlign: "right", color: "var(--muted)" }}>
                                {h.avg_cost != null ? `$${h.avg_cost.toFixed(2)}` : "—"}
                              </td>
                              <td style={{ padding: "7px 8px", textAlign: "right", color: "var(--muted)" }}>
                                {h.mkt_price != null ? `$${h.mkt_price.toFixed(2)}` : "—"}
                              </td>
                              <td style={{ padding: "7px 8px", textAlign: "right" }}>
                                {h.mkt_value != null ? `$${h.mkt_value.toLocaleString(undefined, { maximumFractionDigits: 0 })}` : "—"}
                              </td>
                              <td style={{ padding: "7px 8px", textAlign: "right" }}>
                                {h.current_weight != null ? `${h.current_weight.toFixed(1)}%` : "—"}
                              </td>
                              <td style={{ padding: "7px 8px", textAlign: "right" }}>
                                {h.analyst_target_weight != null ? `${h.analyst_target_weight.toFixed(1)}%` : "—"}
                              </td>
                              <td style={{ padding: "7px 8px", textAlign: "right", color: deltaColor }}>
                                {h.delta_weight != null ? `${h.delta_weight >= 0 ? "+" : ""}${h.delta_weight.toFixed(1)}%` : "—"}
                              </td>
                              <td style={{ padding: "7px 8px", textAlign: "center" }}>
                                {h.covered ? (
                                  <span style={{ fontWeight: 700, color: actionColor, fontSize: "0.75rem" }}>{action || "—"}</span>
                                ) : (
                                  <span style={{ color: "var(--muted)", fontSize: "0.72rem", border: "1px solid var(--border)", borderRadius: 4, padding: "2px 6px" }}>Review</span>
                                )}
                              </td>
                              <td style={{ padding: "7px 8px", textAlign: "center", color: "var(--muted)" }}>
                                {h.analyst_confidence != null ? `${Math.round(h.analyst_confidence)}%` : "—"}
                              </td>
                              <td style={{ padding: "7px 8px", textAlign: "center" }}>
                                {h.forensic_flag ? <span style={{ color: "#f59e0b" }}>⚠</span> : null}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </section>
                );
              })()}

              {/* ── Hero: portfolio value + controls ── */}
              <section className="card">
                <div className="pfHeroTop">
                  <div className="pfHeroLeft">
                    <div className="row" style={{ gap: 8, alignItems: "center" }}>
                      <select
                        className="input pfAccountSelect"
                        value={portfolioAccountId}
                        onChange={(e) => {
                          const acct = e.target.value;
                          setPortfolioAccountId(acct);
                          void refreshPortfolioData(portfolioWindow, acct);
                          void refreshPortfolioLots(acct);
                        }}
                      >
                        {availableAccounts.map((acct) => (
                          <option key={acct} value={acct}>{acct}</option>
                        ))}
                      </select>
                      <span style={{ fontSize: "0.72rem", letterSpacing: "0.14em", color: "var(--muted)", textTransform: "uppercase" }}>PORTFOLIO</span>
                    </div>
                    <div className={`pfPortfolioValue ${typeof portfolioPnL === "number" && portfolioPnL !== 0 ? (portfolioPnL >= 0 ? "portfolioPositive" : "portfolioNegative") : ""}`}>
                      ${fmtMoney(portfolioValue, 0)}
                    </div>
                    <div className="pfHeroDelta">
                      {portfolioCostBasisComplete && typeof portfolioPnL === "number" ? (
                        <>
                          <span className={portfolioPnL >= 0 ? "portfolioPositive" : "portfolioNegative"}>
                            {portfolioPnL >= 0 ? "+" : ""}${fmtMoney(portfolioPnL, 0)}
                          </span>
                          <span>{portfolioPnLPct != null ? fmtPct(portfolioPnLPct, 2) : "—"}</span>
                          <span style={{ opacity: 0.4 }}>total return</span>
                        </>
                      ) : portfolioRows.length > 0 ? (
                        <span style={{ color: "var(--tone-warn)", fontSize: "0.82rem" }}>
                          Cost basis missing for {portfolioCostBasisTotalCount - portfolioCostBasisKnownCount} of {portfolioCostBasisTotalCount} holdings
                        </span>
                      ) : (
                        <span style={{ opacity: 0.4 }}>Upload a CSV to get started</span>
                      )}
                    </div>
                  </div>
                  <div className="pfHeroRight">
                    <div className="row" style={{ gap: 5, flexWrap: "wrap", justifyContent: "flex-end" }}>
                      {(["month", "year", "3y", "5y", "all"] as const).map((w) => (
                        <button
                          key={w}
                          className={`btn btnSm ${portfolioWindow === w ? "btnPrimary" : ""}`}
                          onClick={() => {
                            setPortfolioWindow(w);
                            void refreshPortfolioData(w, portfolioAccountId);
                          }}
                        >
                          {w === "month" ? "1m" : w === "year" ? "1y" : w}
                        </button>
                      ))}
                      <button
                        className="btn btnSm"
                        onClick={() => void refreshPortfolioData(portfolioWindow, portfolioAccountId)}
                        disabled={pLoading || portfolioRowsLoading || portfolioPerfLoading}
                      >
                        {pLoading || portfolioRowsLoading || portfolioPerfLoading ? "Loading…" : "Refresh"}
                      </button>
                    </div>
                    <div className="pfHeroActions row">
                      <input
                        ref={portfolioFileInputRef}
                        type="file"
                        accept=".csv,text/csv"
                        style={{ display: "none" }}
                        onChange={(e) => {
                          const f = e.target.files?.[0];
                          if (f) void uploadPortfolioFile(f);
                          e.currentTarget.value = "";
                        }}
                      />
                      <button className="btn btnSm btnPrimary" onClick={() => setShowCsvModal(true)} disabled={portfolioUploadBusy}>
                        {portfolioUploadBusy ? "Uploading…" : "Upload CSV"}
                      </button>
                      <button className="btn btnSm" onClick={downloadCurrentPortfolioCsv}>Export</button>
                      <button className="btn btnSm" title="Positions snapshot: symbol, qty, avg_cost, currency" onClick={downloadPortfolioTemplate}>Pos. template</button>
                      <button className="btn btnSm" title="Transaction history: symbol, action, qty, price, trade_date, notes" onClick={downloadTransactionTemplate}>Txn template</button>
                    </div>
                  </div>
                </div>
                {portfolioUploadMsg ? <div className="small" style={{ marginTop: 8, color: "#6ac68e" }}>{portfolioUploadMsg}</div> : null}
                {pErr ? <div className="small" style={{ marginTop: 8, color: "#a1351d" }}>{pErr}</div> : null}
                {portfolioRowsErr ? <div className="small" style={{ marginTop: 8, color: "#a1351d" }}>{portfolioRowsErr}</div> : null}
                {portfolioDownloadErr ? <div className="small" style={{ marginTop: 8, color: "#a1351d" }}>{portfolioDownloadErr}</div> : null}
              </section>

              {/* ── Risk metrics strip ── */}
              <div className="pfMetricsStrip card">
                <div className={`pfMetricItem ${portfolioChatFocus === "annualized_return" ? "pfMetricItemHighlight" : ""}`} title="Annualized return: compound annual growth rate over the selected window.">
                  <div className="pfMetricLabel">ANN RETURN</div>
                  <div className="pfMetricValue" style={{ color: portfolioPerf?.metrics?.annualized_return != null ? (portfolioPerf.metrics.annualized_return >= 0 ? "var(--tone-good)" : "var(--tone-bad)") : undefined }}>
                    {portfolioPerf?.metrics?.annualized_return != null ? fmtPct(portfolioPerf.metrics.annualized_return, 1) : portfolioPerfLoading ? "…" : "—"}
                  </div>
                </div>
                <div className={`pfMetricItem ${portfolioChatFocus === "sharpe_ratio" ? "pfMetricItemHighlight" : ""}`} title="Sharpe ratio: excess return per unit of risk. >1 is good, >2 is excellent.">
                  <div className="pfMetricLabel">SHARPE</div>
                  <div className="pfMetricValue" style={{ color: portfolioPerf?.metrics?.sharpe_ratio != null ? (portfolioPerf.metrics.sharpe_ratio > 1 ? "var(--tone-good)" : portfolioPerf.metrics.sharpe_ratio < 0 ? "var(--tone-bad)" : undefined) : undefined }}>
                    {portfolioPerf?.metrics?.sharpe_ratio != null ? portfolioPerf.metrics.sharpe_ratio.toFixed(2) : portfolioPerfLoading ? "…" : "—"}
                  </div>
                </div>
                <div className={`pfMetricItem ${portfolioChatFocus === "max_drawdown" ? "pfMetricItemHighlight" : ""}`} title="Max drawdown: largest peak-to-trough decline. Lower is better.">
                  <div className="pfMetricLabel">MAX DD</div>
                  <div className="pfMetricValue" style={{ color: portfolioPerf?.metrics?.max_drawdown != null ? (portfolioPerf.metrics.max_drawdown > -0.1 ? "var(--tone-good)" : "var(--tone-bad)") : undefined }}>
                    {portfolioPerf?.metrics?.max_drawdown != null ? fmtPct(portfolioPerf.metrics.max_drawdown, 1) : portfolioPerfLoading ? "…" : "—"}
                  </div>
                </div>
                <div className={`pfMetricItem ${portfolioChatFocus === "volatility" ? "pfMetricItemHighlight" : ""}`} title="Annualized volatility: standard deviation of daily returns × √252.">
                  <div className="pfMetricLabel">VOLATILITY</div>
                  <div className="pfMetricValue">
                    {portfolioPerf?.metrics?.volatility != null ? fmtPct(portfolioPerf.metrics.volatility, 1) : portfolioPerfLoading ? "…" : "—"}
                  </div>
                </div>
                <div className={`pfMetricItem ${portfolioChatFocus === "beta" ? "pfMetricItemHighlight" : ""}`} title="Beta: 1.0 = market, >1 = more volatile, <1 = more defensive.">
                  <div className="pfMetricLabel">BETA / {portfolioPerf?.benchmark_symbols_found?.[0] ?? selectedBenchmarks[0] ?? "SPY"}</div>
                  <div className="pfMetricValue">
                    {portfolioPerf?.metrics?.beta != null ? portfolioPerf.metrics.beta.toFixed(2) : portfolioPerfLoading ? "…" : "—"}
                  </div>
                </div>
                <div className={`pfMetricItem ${portfolioChatFocus === "alpha" ? "pfMetricItemHighlight" : ""}`} title="Alpha: return above what beta predicts. Positive = outperforming.">
                  <div className="pfMetricLabel">ALPHA / {portfolioPerf?.benchmark_symbols_found?.[0] ?? selectedBenchmarks[0] ?? "SPY"}</div>
                  <div className="pfMetricValue" style={{ color: portfolioPerf?.metrics?.alpha != null ? (portfolioPerf.metrics.alpha >= 0 ? "var(--tone-good)" : "var(--tone-bad)") : undefined }}>
                    {portfolioPerf?.metrics?.alpha != null ? fmtPct(portfolioPerf.metrics.alpha, 1) : portfolioPerfLoading ? "…" : "—"}
                  </div>
                </div>
              </div>

              {/* ── Performance chart ── */}
              <section className="card">
                <div className="rowBetween" style={{ gap: 10, flexWrap: "wrap", marginBottom: 16 }}>
                  <h3 className="sectionTitleMain panelTitle">PERFORMANCE</h3>
                  <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
                    <div className="pfChartMetricToggle">
                      <button
                        className={`btn${portfolioChartMetric === "return" ? " btnActive" : ""}`}
                        title="Show cumulative % return (time-weighted)"
                        onClick={() => setPortfolioChartMetric("return")}
                      >% Return</button>
                      <button
                        className={`btn${portfolioChartMetric === "nav" ? " btnActive" : ""}`}
                        title="Show portfolio value in dollars"
                        onClick={() => setPortfolioChartMetric("nav")}
                      >$ Value</button>
                    </div>
                    {portfolioChartMetric === "return" && BENCHMARK_OPTIONS.map(({ symbol, label, color }) => {
                      const active = selectedBenchmarks.includes(symbol);
                      return (
                        <button
                          key={symbol}
                          className="btn"
                          style={active ? { borderColor: color, color, background: `${color}18` } : {}}
                          title={label}
                          onClick={() => {
                            const next = active
                              ? selectedBenchmarks.filter((s) => s !== symbol)
                              : [...selectedBenchmarks, symbol];
                            setSelectedBenchmarks(next);
                            void refreshPortfolioPerf(portfolioWindow, null, next);
                          }}
                        >
                          {symbol}
                        </button>
                      );
                    })}
                  </div>
                </div>

                {portfolioPerfLoading && !portfolioPerf ? (
                  <div className="small" style={{ padding: "40px 0", textAlign: "center", opacity: 0.6 }}>Computing performance…</div>
                ) : portfolioPerfErr ? (
                  <div className="small" style={{ color: "#a1351d" }}>{portfolioPerfErr}</div>
                ) : !portfolioPerf?.dates?.length ? (
                  <div className="small" style={{ padding: "32px 0", textAlign: "center", opacity: 0.6 }}>
                    {portfolioRows.length === 0
                      ? "Upload a portfolio CSV to see the performance chart."
                      : "No price history found for this window. Try a different time period or run a market-data sync."}
                  </div>
                ) : (
                  <>
                    <ResponsiveContainer width="100%" height={320}>
                      <LineChart
                        data={portfolioPerf.dates.map((d, i) => {
                          const point: Record<string, number | string> = {
                            date: d,   // full YYYY-MM-DD — avoid duplicate month labels
                            Portfolio: portfolioChartMetric === "nav"
                              ? +(portfolioPerf.portfolio_nav[i] ?? 0).toFixed(2)
                              : +(portfolioPerf.portfolio_return_series[i] * 100).toFixed(2),
                          };
                          if (portfolioChartMetric === "return") {
                            for (const sym of portfolioPerf.benchmark_symbols_found) {
                              const s = portfolioPerf.benchmarks?.[sym];
                              if (s) point[sym] = +((s[i] ?? 0) * 100).toFixed(2);
                            }
                          }
                          return point;
                        })}
                        margin={{ top: 4, right: 16, bottom: 4, left: 0 }}
                      >
                        <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.04)" />
                        <XAxis
                          dataKey="date"
                          tick={{ fontSize: 11, fill: "rgba(200,220,255,0.45)" }}
                          tickLine={false}
                          interval={Math.max(0, Math.floor((portfolioPerf.dates.length - 1) / 10))}
                          tickFormatter={(d: string) => {
                            const dt = new Date(d + "T00:00:00");
                            return dt.toLocaleDateString("en-US", { month: "short", year: "2-digit" });
                          }}
                        />
                        <YAxis
                          tickFormatter={(v: number) => portfolioChartMetric === "nav"
                            ? (v >= 1_000_000 ? `$${(v / 1_000_000).toFixed(1)}M` : v >= 1_000 ? `$${(v / 1_000).toFixed(0)}k` : `$${v.toFixed(0)}`)
                            : `${v > 0 ? "+" : ""}${v.toFixed(1)}%`}
                          tick={{ fontSize: 11, fill: "rgba(200,220,255,0.45)" }}
                          tickLine={false}
                          axisLine={false}
                          width={60}
                        />
                        <RechartsTooltip
                          formatter={(value: number, name: string) => [
                            portfolioChartMetric === "nav"
                              ? `$${value.toLocaleString("en-US", { minimumFractionDigits: 0, maximumFractionDigits: 0 })}`
                              : `${value > 0 ? "+" : ""}${value.toFixed(2)}%`,
                            name,
                          ]}
                          labelFormatter={(d: string) => new Date(d + "T00:00:00").toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" })}
                          contentStyle={{ background: "#111820", border: "1px solid rgba(62,95,122,0.45)", borderRadius: 8, fontSize: 12 }}
                          labelStyle={{ color: "rgba(200,220,255,0.7)", marginBottom: 4 }}
                        />
                        <Legend wrapperStyle={{ fontSize: 11, paddingTop: 8, color: "rgba(200,220,255,0.6)" }} />
                        <Line type="monotone" dataKey="Portfolio" stroke="#22c55e" strokeWidth={2} dot={false} activeDot={{ r: 4 }} />
                        {portfolioChartMetric === "return" && portfolioPerf.benchmark_symbols_found.map((sym) => {
                          const opt = BENCHMARK_OPTIONS.find((b) => b.symbol === sym);
                          return (
                            <Line
                              key={sym}
                              type="monotone"
                              dataKey={sym}
                              stroke={opt?.color ?? "#94a3b8"}
                              strokeWidth={1.5}
                              dot={false}
                              strokeDasharray="6 3"
                              activeDot={{ r: 3 }}
                            />
                          );
                        })}
                      </LineChart>
                    </ResponsiveContainer>
                    {portfolioPerf.plain_english ? (
                      <div className="portfolioNarrative" style={{ marginTop: 12 }}>{portfolioPerf.plain_english}</div>
                    ) : null}
                  </>
                )}
              </section>

              {/* ── Portfolio Style Profile ── */}
              {portfolioFactors?.tilts_json && (
                <section className="card">
                  <div className="rowBetween" style={{ marginBottom:12, cursor:"pointer" }}
                       onClick={() => setStyleExpanded(v => !v)}>
                    <h3 className="sectionTitleMain panelTitle">YOUR PORTFOLIO STYLE {styleExpanded ? "▲" : "▼"}</h3>
                  </div>
                  {styleExpanded && (() => {
                    const tilts = portfolioFactors.tilts_json!;
                    const factorMeta: Record<string, { label: string; posLabel: string; negLabel: string }> = {
                      momentum:  { label:"Price Momentum",  posLabel:"Trending up",          negLabel:"Lagging market" },
                      value:     { label:"Value Focus",     posLabel:"Cheaper stocks",        negLabel:"Growth-priced stocks" },
                      growth:    { label:"Growth Focus",    posLabel:"Fast-growing companies",negLabel:"Slower-growth companies" },
                      quality:   { label:"Quality Focus",   posLabel:"Strong financials",     negLabel:"Weaker financials" },
                      size:      { label:"Company Size",    posLabel:"Smaller companies",     negLabel:"Larger companies" },
                    };
                    const CAP = 0.30;
                    return (
                      <>
                        <p style={{ fontSize:12, color:"#6b7280", marginBottom:16, lineHeight:1.5 }}>
                          Shows what kind of stocks dominate your portfolio compared to the average S&P 500 holding.
                        </p>
                        {Object.entries(factorMeta).map(([key, meta]) => {
                          const raw = tilts[key] ?? 0;
                          const tilt = raw as number;
                          const pct = Math.min(Math.max(tilt / CAP, -1), 1); // -1 to 1
                          const absHalf = Math.abs(pct) * 50; // percentage of half-bar
                          const isPos = tilt >= 0;
                          const label = Math.abs(tilt) < 0.03 ? "About average"
                            : isPos ? meta.posLabel : meta.negLabel;
                          const col = Math.abs(tilt) < 0.03 ? "#6b7280" : isPos ? "#4caf7d" : "#3b82f6";
                          return (
                            <div key={key} style={{ marginBottom:10 }}>
                              <div style={{ display:"flex", justifyContent:"space-between", fontSize:12, marginBottom:3 }}>
                                <span style={{ color:"#c8d8e8" }}>{meta.label}</span>
                                <span style={{ color:col, fontSize:11 }}>{label}</span>
                              </div>
                              <div style={{ position:"relative", height:8, background:"#0f1623", borderRadius:4, overflow:"hidden" }}>
                                {/* center line */}
                                <div style={{ position:"absolute", left:"50%", top:0, bottom:0, width:1, background:"#374151" }} />
                                {isPos
                                  ? <div style={{ position:"absolute", left:"50%", width:`${absHalf}%`, top:0, bottom:0, background:col, borderRadius:"0 4px 4px 0" }} />
                                  : <div style={{ position:"absolute", right:"50%", width:`${absHalf}%`, top:0, bottom:0, background:col, borderRadius:"4px 0 0 4px" }} />
                                }
                              </div>
                            </div>
                          );
                        })}
                        {portfolioFactors.active_risk != null && (
                          <div style={{ fontSize:11, color:"#4b5563", marginTop:8 }}>
                            Tracking vs S&P 500. Tracking error: {((portfolioFactors.active_risk as number) * 100).toFixed(1)}%
                          </div>
                        )}
                      </>
                    );
                  })()}
                </section>
              )}

              {/* ── What Drove Your Returns ── */}
              {portfolioAttrib != null && (
                <section className="card">
                  <div className="rowBetween" style={{ marginBottom:12, cursor:"pointer" }}
                       onClick={() => setAttribExpanded(v => !v)}>
                    <h3 className="sectionTitleMain panelTitle">WHAT DROVE YOUR RETURNS {attribExpanded ? "▲" : "▼"}</h3>
                  </div>
                  {attribExpanded && (() => {
                    const a = portfolioAttrib;
                    const periodOpts: { key: "1y"|"6m"|"3m"|"ytd"; label: string }[] = [
                      { key:"1y", label:"1 Year" }, { key:"6m", label:"6 Months" },
                      { key:"3m", label:"3 Months" }, { key:"ytd", label:"Year to Date" },
                    ];
                    const rows = [
                      { label:"Stock Picks",    value: a.selection_effect_total,  color:"#4caf7d" },
                      { label:"Sector Choices", value: a.allocation_effect_total, color:"#3b82f6" },
                      { label:"Timing",         value: a.interaction_effect_total,color:"#6b7280" },
                      { label:"Style Factors",  value: a.factor_alpha_pct,        color:"#a855f7" },
                    ];
                    const total = rows.reduce((s, r) => s + (r.value ?? 0), 0);
                    const hasData = rows.some(r => r.value != null);
                    const maxAbs = Math.max(...rows.map(r => Math.abs(r.value ?? 0)), 0.001);
                    return (
                      <>
                        {/* Period selector */}
                        <div style={{ display:"flex", gap:6, marginBottom:16 }}>
                          {periodOpts.map(p => (
                            <button key={p.key}
                              onClick={() => {
                                setAttribPeriod(p.key);
                                portfolioAttribution(p.key).then(setPortfolioAttrib).catch(() => {});
                              }}
                              style={{ background: attribPeriod===p.key ? "#3b82f6" : "#1e2533",
                                       border:"none", borderRadius:6, padding:"3px 12px",
                                       color:"white", fontSize:12, cursor:"pointer",
                                       fontWeight: attribPeriod===p.key ? 600 : 400 }}>
                              {p.label}
                            </button>
                          ))}
                        </div>
                        <p style={{ fontSize:12, color:"#6b7280", marginBottom:16, lineHeight:1.5 }}>
                          Breaks down how much of your return came from your stock picks vs. which sectors you chose.
                        </p>
                        {!hasData ? (
                          <div style={{ fontSize:12, color:"#4b5563" }}>Return breakdown will appear after 30+ days of portfolio history.</div>
                        ) : (
                          <>
                            {rows.map(r => r.value != null ? (
                              <div key={r.label} style={{ marginBottom:10 }}>
                                <div style={{ display:"flex", justifyContent:"space-between", fontSize:12, marginBottom:3 }}>
                                  <span style={{ color:"#c8d8e8" }}>{r.label}</span>
                                  <span style={{ color: (r.value as number) >= 0 ? "#4caf7d" : "#e05c4b", fontWeight:600 }}>
                                    {(r.value as number) >= 0 ? "+" : ""}{((r.value as number) * 100).toFixed(2)}%
                                  </span>
                                </div>
                                <div style={{ position:"relative", height:6, background:"#0f1623", borderRadius:3, overflow:"hidden" }}>
                                  <div style={{ position:"absolute", left:0, width:`${Math.min(Math.abs(r.value as number) / maxAbs * 100, 100)}%`, top:0, bottom:0, background:r.color, borderRadius:3 }} />
                                </div>
                              </div>
                            ) : null)}
                            <div style={{ borderTop:"1px solid #1e2533", marginTop:12, paddingTop:10, display:"flex", justifyContent:"space-between", fontSize:13 }}>
                              <span style={{ color:"#c8d8e8", fontWeight:700 }}>Total vs S&P 500</span>
                              <span style={{ color: total >= 0 ? "#4caf7d" : "#e05c4b", fontWeight:700 }}>
                                {total >= 0 ? "+" : ""}{(total * 100).toFixed(2)}%
                              </span>
                            </div>
                          </>
                        )}
                      </>
                    );
                  })()}
                </section>
              )}

              {/* ── Holdings table ── */}
              <section className="card">
                <div className="rowBetween" style={{ gap: 10, flexWrap: "wrap", marginBottom: 8 }}>
                  <h3 className="sectionTitleMain panelTitle">
                    HOLDINGS
                    {portfolioRowsWithMetrics.length > 0 ? (
                      <span style={{ marginLeft: 8, fontSize: "0.78rem", fontWeight: 400, opacity: 0.45, letterSpacing: "0.04em" }}>
                        {portfolioRowsWithMetrics.length} positions
                      </span>
                    ) : null}
                  </h3>
                  {portfolioTopWeight != null && portfolioTopWeight > 0.25 ? (
                    <span className="small" style={{ color: "var(--tone-warn)" }}>
                      ⚠ Top position {fmtPct(portfolioTopWeight, 0)} — concentration risk
                    </span>
                  ) : null}
                </div>

                {portfolioRowsLoading ? (
                  <div className="small" style={{ padding: "16px 0", opacity: 0.6 }}>Loading holdings…</div>
                ) : portfolioTableRows.length === 0 ? (
                  <div className="small" style={{ padding: "16px 0", opacity: 0.6 }}>
                    No holdings yet. Upload a CSV to view your portfolio.
                  </div>
                ) : (
                  <div className="pfTableWrap">
                    <table className="pfTable">
                      <thead>
                        <tr>
                          {(["symbol", "qty", "avgCost", "price", "currentValue", "pnl", "pnlPct", "weight"] as const).map((col) => {
                            const labels: Record<string, string> = { symbol: "SYMBOL", qty: "SHARES", avgCost: "AVG COST", price: "PRICE", currentValue: "VALUE", pnl: "P&L", pnlPct: "RETURN", weight: "WEIGHT" };
                            const active = portfolioSortCol === col;
                            return (
                              <th
                                key={col}
                                onClick={() => {
                                  if (active) {
                                    setPortfolioSortDir((d) => d === "asc" ? "desc" : "asc");
                                  } else {
                                    setPortfolioSortCol(col);
                                    setPortfolioSortDir("desc");
                                  }
                                }}
                              >
                                {labels[col]}{active ? (portfolioSortDir === "desc" ? " ▼" : " ▲") : ""}
                              </th>
                            );
                          })}
                        </tr>
                      </thead>
                      <tbody>
                        {portfolioTableRows.map((row) => {
                          const weight = portfolioValue > 0 ? Number(row.currentValue || 0) / portfolioValue : 0;
                          const barPct = Math.max(2, Math.min(100, Math.round(weight * 100)));
                          return (
                            <tr key={`ptrow-${row.symbol}`}
                              onDoubleClick={() => openStockPanel(row.symbol)}
                              style={{ cursor: "pointer" }}
                              title="Double-click to open stock detail"
                            >
                              <td style={{ fontFamily: "var(--sans)", fontWeight: 700, letterSpacing: "0.04em" }}>{row.symbol}</td>
                              <td>{fmtNum(row.qty, row.qty >= 100 ? 0 : 2)}</td>
                              <td>{row.hasCostBasis && row.avgCost > 0 ? `$${fmtMoney(row.avgCost, 2)}` : "—"}</td>
                              <td>{row.price > 0 ? `$${fmtMoney(row.price, 2)}` : "—"}</td>
                              <td>${fmtMoney(row.currentValue, 0)}</td>
                              <td className={row.hasCostBasis && row.pnl != null ? (row.pnl >= 0 ? "portfolioPositive" : "portfolioNegative") : ""}>
                                {row.hasCostBasis && row.pnl != null ? `${row.pnl >= 0 ? "+" : ""}$${fmtMoney(row.pnl, 0)}` : "—"}
                              </td>
                              <td className={row.hasCostBasis && row.pnlPct != null ? (row.pnlPct >= 0 ? "portfolioPositive" : "portfolioNegative") : ""}>
                                {row.hasCostBasis && row.pnlPct != null ? `${row.pnlPct >= 0 ? "+" : ""}${fmtPct(row.pnlPct, 1)}` : "—"}
                              </td>
                              <td>
                                <div className="pfWeightBar">
                                  <div className="pfWeightTrack">
                                    <div className="pfWeightFill" style={{ width: `${barPct}%` }} />
                                  </div>
                                  <span>{fmtPct(weight, 1)}</span>
                                </div>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
                {!portfolioCostBasisComplete && portfolioCostBasisTotalCount > 0 ? (
                  <div className="small" style={{ marginTop: 10, color: "var(--tone-warn)", opacity: 0.85 }}>
                    Cost basis known for {portfolioCostBasisKnownCount}/{portfolioCostBasisTotalCount} holdings — add avg_cost to unlock P&amp;L.
                  </div>
                ) : null}
              </section>

              {/* ── Transactions ── */}
              <section className="card">
                <div className="rowBetween" style={{ gap: 10, flexWrap: "wrap" }}>
                  <h3 className="sectionTitleMain panelTitle">TRANSACTIONS</h3>
                  <div className="row" style={{ gap: 8 }}>
                    <button className="btn btnSm" onClick={() => setShowLotHistory((v) => !v)}>
                      {showLotHistory ? "Hide history" : `History (${portfolioLots.length})`}
                    </button>
                    <button className="btn btnSm btnPrimary" onClick={() => setShowAddLot((v) => !v)}>
                      {showAddLot ? "Cancel" : "+ Add lot"}
                    </button>
                  </div>
                </div>

                {/* Add lot form */}
                {showAddLot ? (
                  <div className="portfolioLotForm">
                    <div className="portfolioLotFormRow">
                      <input
                        className="input"
                        placeholder="Symbol"
                        value={newLotSymbol}
                        onChange={(e) => setNewLotSymbol(e.target.value.toUpperCase())}
                        style={{ width: 90 }}
                      />
                      <select
                        className="input"
                        value={newLotAction}
                        onChange={(e) => setNewLotAction(e.target.value as "buy" | "sell")}
                        style={{ width: 80 }}
                      >
                        <option value="buy">Buy</option>
                        <option value="sell">Sell</option>
                      </select>
                      <input
                        className="input"
                        placeholder="Qty"
                        type="number"
                        min="0"
                        value={newLotQty}
                        onChange={(e) => setNewLotQty(e.target.value)}
                        style={{ width: 80 }}
                      />
                      <input
                        className="input"
                        placeholder="Price"
                        type="number"
                        min="0"
                        value={newLotPrice}
                        onChange={(e) => setNewLotPrice(e.target.value)}
                        style={{ width: 90 }}
                      />
                      <input
                        className="input"
                        type="date"
                        value={newLotDate}
                        onChange={(e) => setNewLotDate(e.target.value)}
                        style={{ width: 140 }}
                      />
                      <input
                        className="input"
                        placeholder="Notes (optional)"
                        value={newLotNotes}
                        onChange={(e) => setNewLotNotes(e.target.value)}
                        style={{ flex: 1, minWidth: 100 }}
                      />
                      <button className="btn btnPrimary" onClick={() => void handleAddLot()} disabled={addLotBusy}>
                        {addLotBusy ? "Adding…" : "Add"}
                      </button>
                    </div>
                    {addLotErr ? <div className="small" style={{ color: "#a1351d", marginTop: 6 }}>{addLotErr}</div> : null}
                    <div className="small" style={{ marginTop: 6, opacity: 0.6 }}>
                      Or upload a transactions CSV — use the <strong>Transactions template</strong> button above for the correct format (symbol, action, qty, price, trade_date, notes).
                    </div>
                  </div>
                ) : null}

                {/* Transaction history */}
                {showLotHistory ? (
                  portfolioLotsLoading ? (
                    <div className="small" style={{ marginTop: 10, opacity: 0.6 }}>Loading transactions…</div>
                  ) : portfolioLots.length === 0 ? (
                    <div className="small" style={{ marginTop: 10, opacity: 0.6 }}>
                      No transactions yet. Add lots manually or upload a transactions CSV (use the Transactions template above).
                    </div>
                  ) : (
                    <div className="portfolioLotTable">
                      <div className="portfolioLotTableHeader">
                        <span>Date</span><span>Symbol</span><span>Action</span><span>Qty</span><span>Price</span><span>Total</span><span>Notes</span><span></span>
                      </div>
                      {portfolioLots.map((lot) => (
                        <div key={lot.lot_id} className="portfolioLotTableRow">
                          <span className="small">{lot.trade_date}</span>
                          <span className="small" style={{ fontWeight: 600 }}>{lot.symbol}</span>
                          <span className="small" style={{ color: lot.action === "buy" ? "#22c55e" : "#ef4444", fontWeight: 600 }}>
                            {lot.action.toUpperCase()}
                          </span>
                          <span className="small">{fmtNum(lot.qty, 4)}</span>
                          <span className="small">${fmtMoney(lot.price, 2)}</span>
                          <span className="small">${fmtMoney(lot.qty * lot.price, 0)}</span>
                          <span className="small" style={{ opacity: 0.6 }}>{lot.notes || "—"}</span>
                          <button
                            className="btn"
                            style={{ padding: "2px 8px", fontSize: "var(--fs-small)" }}
                            onClick={() => void handleDeleteLot(lot.lot_id)}
                          >
                            ×
                          </button>
                        </div>
                      ))}
                    </div>
                  )
                ) : null}

                {portfolioNarrative && !portfolioPerf?.plain_english ? (
                  <div className="portfolioNarrative" style={{ marginTop: 12 }}>{portfolioNarrative}</div>
                ) : null}
              </section>
            </div>
          ) : null}

          {useCaseTab === "ideas" ? (
            <>
              <section className="card">
                <div className="rowBetween">
                  <h3 className="sectionTitleMain panelTitle">Analyst picks</h3>
                  <div className="row" style={{ gap: 8 }}>
                    <button className="btn" onClick={() => refreshUserRecommendations(workspaceRegion)} disabled={uRecLoading || strategyRunBusy}>
                      {uRecLoading ? "Refreshing..." : "Refresh"}
                    </button>
                    <button className="btn btnPrimary" onClick={runUserRecommendationFactory} disabled={strategyRunBusy || uRecLoading}>
                      {strategyRunBusy ? "Generating..." : "Generate ideas"}
                    </button>
                  </div>
                </div>
                {uRecErr ? <div className="small" style={{ marginTop: 8, color: "#a1351d" }}>{uRecErr}</div> : null}
                <div className="actionGrid" style={{ marginTop: 12 }}>
                  {personalizedRecommendations.slice(0, 12).map((rec) => {
                    const sym = String(rec.symbol || "").toUpperCase();
                    const action = String(rec.action || "HOLD").toUpperCase();
                    const actionCls =
                      action === "BUY" ? "pillStatus pillOk" : action === "SELL" ? "pillStatus pillBad" : "pillStatus pillWarn";
                    const cand = candidateBySymbol.get(sym);
                    const evidence = Array.isArray(rec.evidence_refs_json) ? rec.evidence_refs_json : [];
                    const keyRisks = Array.isArray(rec.key_risks_json) ? rec.key_risks_json : [];
                    return (
                      <article key={`idea-card-${rec.recommendation_id || rec.symbol}`} className="actionCard"
                        onDoubleClick={() => openStockPanel(sym)}
                        title="Double-click to open stock detail"
                      >
                        <div className="rowBetween">
                          <div className="ideaSymbol">
                            <span>{sym}</span>
                            <span className="ideaName">{plainActionLabel(action)}</span>
                          </div>
                          <span className={actionCls}>{plainActionLabel(action)}</span>
                        </div>
                        <div className="row" style={{ marginTop: 8, gap: 8, flexWrap: "wrap" }}>
                          <span className="pillStatus">Confidence {fmtPct(rec.confidence, 0)}</span>
                          <span className="pillStatus">Position {fmtPct(rec.position_size_pct, 1)}</span>
                          <span className="pillStatus">Fit {fmtNum(cand?.fit_score ?? null, 1)}</span>
                        </div>
                        <div className="small" style={{ marginTop: 8 }}>
                          <strong>Why now:</strong> {rec.why_now || "—"}
                        </div>
                        <div className="small" style={{ marginTop: 6 }}>
                          <strong>Risk first:</strong>{" "}
                          {keyRisks.length ? keyRisks.slice(0, 3).map((r) => String(r)).join(" · ") : "No major risk details yet"}
                        </div>
                        <div className="small" style={{ marginTop: 6 }}>
                          <strong>Evidence:</strong> {evidence.length ? `${evidence.length} linked sources` : "No linked sources yet"}
                        </div>
                        <div className="row" style={{ marginTop: 8, gap: 8 }}>
                          <button className="btn" onClick={() => openStockPanel(sym)}>Open research</button>
                          <button className="btn btnPrimary" onClick={() => sendRecFeedback(rec, "agree")} title="Agree">👍</button>
                          <button className="btn" onClick={() => sendRecFeedback(rec, "disagree")} title="Disagree">👎</button>
                          <button
                            className={`btn${watchedSymbols.has(sym) ? " btnPrimary" : ""}`}
                            onClick={() => handleWatchToggle(sym)}
                            disabled={watchlistBusy.has(sym)}
                            title={watchedSymbols.has(sym) ? "Remove from watchlist" : "Add to watchlist"}
                          >
                            {watchedSymbols.has(sym) ? "★ Watching" : "☆ Watch"}
                          </button>
                        </div>
                      </article>
                    );
                  })}
                </div>
                {!personalizedRecommendations.length && !uRecLoading ? (
                  <div className="small" style={{ marginTop: 10 }}>
                    No picks yet.{" "}
                    <button className="btn" style={{ display: "inline", padding: "2px 8px", fontSize: 12 }} onClick={() => setSettingsOpen(true)}>
                      Set up your plan
                    </button>
                    {" "}first, then click "Generate ideas".
                  </div>
                ) : null}
              </section>

              {whyNotSelectedRows.length ? (
                <section className="card">
                  <h3 className="sectionTitleMain panelTitle">What was not selected</h3>
                  <div className="sourceRows" style={{ marginTop: 10 }}>
                    {whyNotSelectedRows.slice(0, 8).map((row) => (
                      <div key={`why-not-${row.symbol}`} className="sourceRow">
                        <span className="mono">{row.symbol}</span>
                        <span className="small" style={{ textAlign: "right" }}>
                          {Array.isArray(row.excluded_reasons_json) && row.excluded_reasons_json.length
                            ? humanizeReasonTag(String(row.excluded_reasons_json[0]))
                            : "Lower fit score for your plan"}
                        </span>
                      </div>
                    ))}
                  </div>
                </section>
              ) : null}

              {/* ── My Screener Universe ── */}
              <section className="card" style={{ marginTop:16 }}>
                <div className="rowBetween" style={{ marginBottom: rankingsExpanded ? 12 : 0, cursor:"pointer" }}
                     onClick={() => setRankingsExpanded(v => !v)}>
                  <div style={{ display:"flex", alignItems:"center", gap:10 }}>
                    <h3 className="sectionTitleMain panelTitle">MY SCREENER UNIVERSE {rankingsExpanded ? "▲" : "▼"}</h3>
                    {myRankings && myRankings.length > 0 && myRankings[0].methodology && (
                      <span style={{
                        fontSize:11, fontWeight:600, textTransform:"uppercase", letterSpacing:"0.04em",
                        padding:"2px 8px", borderRadius:4,
                        background: myRankings[0].methodology === "growth" ? "rgba(76,175,125,0.15)"
                          : myRankings[0].methodology === "defensive" ? "rgba(90,140,210,0.15)"
                          : myRankings[0].methodology === "momentum" ? "rgba(232,184,75,0.15)"
                          : myRankings[0].methodology === "quality" ? "rgba(160,100,220,0.15)"
                          : myRankings[0].methodology === "value" ? "rgba(232,140,75,0.15)"
                          : "rgba(120,140,160,0.15)",
                        color: myRankings[0].methodology === "growth" ? "#4caf7d"
                          : myRankings[0].methodology === "defensive" ? "#5a8cd2"
                          : myRankings[0].methodology === "momentum" ? "#e8b84b"
                          : myRankings[0].methodology === "quality" ? "#a064dc"
                          : myRankings[0].methodology === "value" ? "#e88c4b"
                          : "#78909c",
                      }}>
                        {myRankings[0].methodology}
                      </span>
                    )}
                  </div>
                  <button
                    className="btn"
                    style={{ fontSize:11, padding:"3px 10px" }}
                    onClick={(e) => {
                      e.stopPropagation();
                      setRankingsRefreshing(true);
                      refreshMyScreenerRankings(workspaceRegion ?? "us")
                        .then(() => myScreenerRankings(workspaceRegion ?? "us", 100))
                        .then((r) => setMyRankings(r?.rankings ?? []))
                        .catch(() => {})
                        .finally(() => setRankingsRefreshing(false));
                    }}
                    disabled={rankingsRefreshing}
                  >
                    {rankingsRefreshing ? "Refreshing…" : "Refresh"}
                  </button>
                </div>
                {rankingsExpanded && (
                  <>
                    <p style={{ fontSize:12, color:"#6b7280", marginBottom:14, lineHeight:1.5 }}>
                      Stocks ranked by your investment style. The analyst runs on this personalized shortlist
                      rather than the generic global top-50.
                    </p>
                    {myRankings === null ? (
                      <div style={{ fontSize:12, color:"#4b5563" }}>Computing your personalized rankings…</div>
                    ) : myRankings.length === 0 ? (
                      <div style={{ fontSize:12, color:"#4b5563" }}>
                        No screener data available yet — the screener runs daily at 01:00 UTC.
                        Try <strong>Refresh</strong> again after the next screener run.
                      </div>
                    ) : (
                      <table style={{ width:"100%", borderCollapse:"collapse", fontSize:12 }}>
                        <thead>
                          <tr style={{ color:"#6b7280" }}>
                            <th style={{ textAlign:"left", paddingBottom:8, fontWeight:400, width:36 }}>#</th>
                            <th style={{ textAlign:"left", paddingBottom:8, fontWeight:400 }}>Symbol</th>
                            <th style={{ textAlign:"right", paddingBottom:8, fontWeight:400 }}>Score</th>
                            <th style={{ textAlign:"right", paddingBottom:8, fontWeight:400 }}>Growth</th>
                            <th style={{ textAlign:"right", paddingBottom:8, fontWeight:400 }}>Value</th>
                            <th style={{ textAlign:"right", paddingBottom:8, fontWeight:400 }}>Quality</th>
                            <th style={{ textAlign:"right", paddingBottom:8, fontWeight:400 }}>Mom</th>
                            <th style={{ textAlign:"right", paddingBottom:8, fontWeight:400 }}>Risk↓</th>
                          </tr>
                        </thead>
                        <tbody>
                          {myRankings.slice(0, 50).map((r, i) => {
                            const fmt = (v: number | null | undefined) =>
                              v != null ? (v > 0 ? `+${v.toFixed(2)}` : v.toFixed(2)) : "—";
                            return (
                              <tr key={r.symbol} style={{ borderTop:"1px solid #1e2533", cursor:"pointer" }}
                                  onClick={() => (openStockPanel as any)(r.symbol)}>
                                <td style={{ padding:"7px 0", color:"#4b5563", fontVariantNumeric:"tabular-nums" }}>
                                  {r.user_rank ?? i + 1}
                                </td>
                                <td style={{ padding:"7px 0", fontWeight:700, color:"#c8d8e8" }}>{r.symbol}</td>
                                <td style={{ padding:"7px 0", textAlign:"right", fontVariantNumeric:"tabular-nums", color:"#7a9ab5" }}>
                                  {r.user_score != null ? r.user_score.toFixed(3) : "—"}
                                </td>
                                <td style={{ padding:"7px 0", textAlign:"right", color: (r.score_growth ?? 0) > 0 ? "#4caf7d" : "#e05c4b" }}>
                                  {fmt(r.score_growth)}
                                </td>
                                <td style={{ padding:"7px 0", textAlign:"right", color: (r.score_value ?? 0) > 0 ? "#4caf7d" : "#e05c4b" }}>
                                  {fmt(r.score_value)}
                                </td>
                                <td style={{ padding:"7px 0", textAlign:"right", color: (r.score_quality ?? 0) > 0 ? "#4caf7d" : "#e05c4b" }}>
                                  {fmt(r.score_quality)}
                                </td>
                                <td style={{ padding:"7px 0", textAlign:"right", color: (r.score_momentum ?? 0) > 0 ? "#4caf7d" : "#e05c4b" }}>
                                  {fmt(r.score_momentum)}
                                </td>
                                <td style={{ padding:"7px 0", textAlign:"right", color: (r.score_risk ?? 0) > 1 ? "#e05c4b" : "#7a9ab5" }}>
                                  {r.score_risk != null ? r.score_risk.toFixed(2) : "—"}
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    )}
                  </>
                )}
              </section>

              {/* ── Stocks with Warning Signs ── */}
              <section className="card" style={{ marginTop:16 }}>
                <div className="rowBetween" style={{ marginBottom: warningExpanded ? 12 : 0, cursor:"pointer" }}
                     onClick={() => setWarningExpanded(v => !v)}>
                  <h3 className="sectionTitleMain panelTitle">⚠ STOCKS WITH WARNING SIGNS {warningExpanded ? "▲" : "▼"}</h3>
                </div>
                {warningExpanded && (
                  <>
                    <p style={{ fontSize:12, color:"#6b7280", marginBottom:14, lineHeight:1.5 }}>
                      Flagged by our screener for weak fundamentals, accounting concerns, or negative momentum.
                      Useful for knowing what to avoid or to sell if you already own them.
                    </p>
                    {!warningStocks ? (
                      <div style={{ fontSize:12, color:"#4b5563" }}>Loading…</div>
                    ) : warningStocks.length === 0 ? (
                      <div style={{ fontSize:12, color:"#4b5563" }}>No warning signals detected in the screened universe right now.</div>
                    ) : (
                      <table style={{ width:"100%", borderCollapse:"collapse", fontSize:12 }}>
                        <thead>
                          <tr style={{ color:"#6b7280" }}>
                            <th style={{ textAlign:"left", paddingBottom:8, fontWeight:400 }}>Stock</th>
                            <th style={{ textAlign:"left", paddingBottom:8, fontWeight:400 }}>Warning Score</th>
                            <th style={{ textAlign:"left", paddingBottom:8, fontWeight:400 }}>Earnings Quality</th>
                            <th style={{ textAlign:"left", paddingBottom:8, fontWeight:400 }}>Financial Strength</th>
                            <th style={{ textAlign:"left", paddingBottom:8, fontWeight:400 }}>Sector</th>
                            <th style={{ textAlign:"right", paddingBottom:8, fontWeight:400 }}>Mkt Cap</th>
                          </tr>
                        </thead>
                        <tbody>
                          {warningStocks.map((w, i) => {
                            const score = w.short_score != null ? Math.min(Math.abs(w.short_score as number), 10) : null;
                            const scoreColor = score != null && score > 6 ? "#e05c4b" : score != null && score > 3 ? "#e8b84b" : "#6b7280";
                            const pf = w.piotroski_f ?? null;
                            const pfColor = pf != null ? ((pf as number) <= 3 ? "#e05c4b" : (pf as number) <= 6 ? "#e8b84b" : "#4caf7d") : "#374151";
                            const pfLabel = pf != null ? ((pf as number) <= 3 ? "Weak" : (pf as number) <= 6 ? "Fair" : "Strong") : "—";
                            const mcap = w.market_cap as number | null | undefined;
                            const mcapFmt = mcap != null
                              ? mcap >= 1e12 ? `$${(mcap/1e12).toFixed(1)}T`
                              : mcap >= 1e9 ? `$${(mcap/1e9).toFixed(1)}B`
                              : `$${(mcap/1e6).toFixed(0)}M` : "—";
                            return (
                              <tr key={i} style={{ borderTop:"1px solid #1e2533", cursor:"pointer" }}
                                  onClick={() => openStockPanel(w.symbol)}>
                                <td style={{ padding:"8px 0", fontWeight:700, color:"#c8d8e8" }}>{w.symbol}</td>
                                <td style={{ padding:"8px 0" }}>
                                  {score != null
                                    ? <span style={{ background:scoreColor+"22", color:scoreColor, borderRadius:4, padding:"2px 8px" }}>{score.toFixed(1)}/10</span>
                                    : "—"}
                                </td>
                                <td style={{ padding:"8px 0" }}>
                                  {w.beneish_flag === true
                                    ? <span style={{ background:"rgba(224,92,75,0.15)", color:"#e05c4b", borderRadius:4, padding:"2px 8px" }}>⚠ Flagged</span>
                                    : <span style={{ background:"rgba(76,175,125,0.1)", color:"#4caf7d", borderRadius:4, padding:"2px 8px" }}>✓ OK</span>}
                                </td>
                                <td style={{ padding:"8px 0" }}>
                                  {pf != null
                                    ? <span style={{ background:pfColor+"22", color:pfColor, borderRadius:4, padding:"2px 8px" }}>{pfLabel} ({pf}/9)</span>
                                    : "—"}
                                </td>
                                <td style={{ padding:"8px 0", color:"#7a9ab5" }}>{w.sector || "—"}</td>
                                <td style={{ padding:"8px 0", textAlign:"right", color:"#7a9ab5" }}>{mcapFmt}</td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    )}
                  </>
                )}
              </section>

              {/* ── Watchlist collapsible ── */}
              <section className="card" style={{ marginTop: 16 }}>
                <div className="rowBetween" style={{ marginBottom: watchlistOpen ? 12 : 0, cursor: "pointer" }}
                  onClick={() => { setWatchlistOpen((v) => !v); if (!watchlistOpen) void refreshWatchlist(workspaceRegion); }}>
                  <h3 className="sectionTitleMain panelTitle">
                    WATCHLIST {watchlistOpen ? "▲" : "▼"}
                    {watchlistItems.length > 0 && <span style={{ fontSize: "0.75rem", fontWeight: 400, color: "var(--muted)", marginLeft: 8 }}>{watchlistItems.length} stocks</span>}
                  </h3>
                  <button className="btn" style={{ fontSize: 11, padding: "3px 10px" }}
                    onClick={(e) => { e.stopPropagation(); void refreshWatchlist(workspaceRegion); }}
                    disabled={watchlistLoading}>
                    {watchlistLoading ? "Loading…" : "Refresh"}
                  </button>
                </div>
                {watchlistOpen && (
                  <>
                    <div className="watchAddRow" style={{ marginBottom: 12 }}>
                      <input
                        className="watchAddInput"
                        placeholder="Ticker (e.g. MSFT)"
                        value={watchlistAddInput}
                        onChange={(e) => setWatchlistAddInput(e.target.value.toUpperCase())}
                        onKeyDown={(e) => { if (e.key === "Enter") void handleWatchlistManualAdd(); }}
                        maxLength={12}
                      />
                      <button
                        className="btn btnPrimary"
                        onClick={() => void handleWatchlistManualAdd()}
                        disabled={watchlistAddBusy || !watchlistAddInput.trim()}
                      >
                        {watchlistAddBusy ? "Adding…" : "+ Add"}
                      </button>
                    </div>
                    {watchlistItems.length === 0 && !watchlistLoading ? (
                      <div className="small" style={{ opacity: 0.7 }}>
                        No stocks watched yet. Click &#x2606; Watch on any idea to add it here, or type a ticker above.
                      </div>
                    ) : (
                      <>
                        <div className="watchlistRow watchlistHdr">
                          <span>Symbol</span>
                          <span>Price</span>
                          <span>Day</span>
                          <span>Analyst</span>
                          <span></span>
                        </div>
                        {watchlistItems.map((item) => {
                          const dayUp = item.day_change_pct != null && item.day_change_pct > 0;
                          const dayDown = item.day_change_pct != null && item.day_change_pct < 0;
                          const dayCls = dayUp ? "priceUp" : dayDown ? "priceDown" : "priceFlat";
                          const dayStr = item.day_change_pct != null
                            ? `${item.day_change_pct > 0 ? "+" : ""}${item.day_change_pct.toFixed(2)}%`
                            : "—";
                          return (
                            <div key={item.watchlist_id} className="watchlistRow"
                              onDoubleClick={() => openStockPanel(item.symbol)}
                              style={{ cursor: "pointer" }}
                              title="Double-click to open stock detail"
                            >
                              <span style={{ fontWeight: 700, fontSize: 14 }}>{item.symbol}</span>
                              <span className="watchPrice">
                                {item.price != null ? `$${item.price.toFixed(2)}` : "—"}
                              </span>
                              <span className={dayCls}>{dayStr}</span>
                              <span className="small">
                                {item.analyst_view ? (
                                  <span className={`pillStatus ${item.analyst_view === "BUY" ? "pillOk" : item.analyst_view === "SELL" ? "pillBad" : "pillWarn"}`}>
                                    {item.analyst_view}
                                  </span>
                                ) : "—"}
                              </span>
                              <span className="row" style={{ gap: 6, justifyContent: "flex-end" }}>
                                <button className="btn" onClick={() => openStockPanel(item.symbol)} style={{ fontSize: 11, padding: "3px 8px" }}>Research</button>
                                <button
                                  className="btn"
                                  onClick={() => handleWatchToggle(item.symbol)}
                                  disabled={watchlistBusy.has(item.symbol)}
                                  style={{ fontSize: 11, padding: "3px 8px", color: "#e05c4b" }}
                                  title="Remove from watchlist"
                                >
                                  &#x2715;
                                </button>
                              </span>
                            </div>
                          );
                        })}
                      </>
                    )}
                  </>
                )}
              </section>
            </>
          ) : null}

          {useCaseTab === "performance" ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
              <section className="card">
                <div className="rowBetween" style={{ gap: 10, flexWrap: "wrap", marginBottom: 16 }}>
                  <h3 className="sectionTitleMain panelTitle">PERFORMANCE</h3>
                  <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
                    <div className="pfChartMetricToggle">
                      <button
                        className={`btn${portfolioChartMetric === "return" ? " btnActive" : ""}`}
                        title="Show cumulative % return (time-weighted)"
                        onClick={() => setPortfolioChartMetric("return")}
                      >% Return</button>
                      <button
                        className={`btn${portfolioChartMetric === "nav" ? " btnActive" : ""}`}
                        title="Show portfolio value in dollars"
                        onClick={() => setPortfolioChartMetric("nav")}
                      >$ Value</button>
                    </div>
                    {(["month", "year", "3y", "5y", "all"] as const).map((w) => (
                      <button
                        key={w}
                        className={`btn btnSm ${portfolioWindow === w ? "btnPrimary" : ""}`}
                        onClick={() => {
                          setPortfolioWindow(w);
                          void refreshPortfolioData(w, portfolioAccountId);
                        }}
                      >
                        {w === "month" ? "1m" : w === "year" ? "1y" : w}
                      </button>
                    ))}
                    {portfolioChartMetric === "return" && BENCHMARK_OPTIONS.map(({ symbol, label, color }) => {
                      const active = selectedBenchmarks.includes(symbol);
                      return (
                        <button
                          key={symbol}
                          className="btn"
                          style={active ? { borderColor: color, color, background: `${color}18` } : {}}
                          title={label}
                          onClick={() => {
                            const next = active
                              ? selectedBenchmarks.filter((s) => s !== symbol)
                              : [...selectedBenchmarks, symbol];
                            setSelectedBenchmarks(next);
                            void refreshPortfolioPerf(portfolioWindow, null, next);
                          }}
                        >
                          {symbol}
                        </button>
                      );
                    })}
                  </div>
                </div>
                {portfolioPerfLoading && !portfolioPerf ? (
                  <div className="small" style={{ padding: "40px 0", textAlign: "center", opacity: 0.6 }}>Computing performance&hellip;</div>
                ) : portfolioPerfErr ? (
                  <div className="small" style={{ color: "#a1351d" }}>{portfolioPerfErr}</div>
                ) : !portfolioPerf?.dates?.length ? (
                  <div className="small" style={{ padding: "32px 0", textAlign: "center", opacity: 0.6 }}>
                    {portfolioRows.length === 0
                      ? "Upload a portfolio CSV in the Portfolio tab to see the performance chart."
                      : "No price history found for this window. Try a different time period or run a market-data sync."}
                  </div>
                ) : (
                  <>
                    <ResponsiveContainer width="100%" height={320}>
                      <LineChart
                        data={portfolioPerf.dates.map((d, i) => {
                          const point: Record<string, number | string> = {
                            date: d,
                            Portfolio: portfolioChartMetric === "nav"
                              ? +(portfolioPerf.portfolio_nav[i] ?? 0).toFixed(2)
                              : +(portfolioPerf.portfolio_return_series[i] * 100).toFixed(2),
                          };
                          if (portfolioChartMetric === "return") {
                            for (const sym of portfolioPerf.benchmark_symbols_found) {
                              const s = portfolioPerf.benchmarks?.[sym];
                              if (s) point[sym] = +((s[i] ?? 0) * 100).toFixed(2);
                            }
                          }
                          return point;
                        })}
                        margin={{ top: 4, right: 16, bottom: 4, left: 0 }}
                      >
                        <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.04)" />
                        <XAxis
                          dataKey="date"
                          tick={{ fontSize: 11, fill: "rgba(200,220,255,0.45)" }}
                          tickLine={false}
                          interval={Math.max(0, Math.floor((portfolioPerf.dates.length - 1) / 10))}
                          tickFormatter={(d: string) => {
                            const dt = new Date(d + "T00:00:00");
                            return dt.toLocaleDateString("en-US", { month: "short", year: "2-digit" });
                          }}
                        />
                        <YAxis
                          tickFormatter={(v: number) => portfolioChartMetric === "nav"
                            ? (v >= 1_000_000 ? `$${(v / 1_000_000).toFixed(1)}M` : v >= 1_000 ? `$${(v / 1_000).toFixed(0)}k` : `$${v.toFixed(0)}`)
                            : `${v > 0 ? "+" : ""}${v.toFixed(1)}%`}
                          tick={{ fontSize: 11, fill: "rgba(200,220,255,0.45)" }}
                          tickLine={false}
                          axisLine={false}
                          width={60}
                        />
                        <RechartsTooltip
                          formatter={(value: number, name: string) => [
                            portfolioChartMetric === "nav"
                              ? `$${value.toLocaleString("en-US", { minimumFractionDigits: 0, maximumFractionDigits: 0 })}`
                              : `${value > 0 ? "+" : ""}${value.toFixed(2)}%`,
                            name,
                          ]}
                          labelFormatter={(d: string) => new Date(d + "T00:00:00").toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" })}
                          contentStyle={{ background: "#111820", border: "1px solid rgba(62,95,122,0.45)", borderRadius: 8, fontSize: 12 }}
                          labelStyle={{ color: "rgba(200,220,255,0.7)", marginBottom: 4 }}
                        />
                        <Legend wrapperStyle={{ fontSize: 11, paddingTop: 8, color: "rgba(200,220,255,0.6)" }} />
                        <Line type="monotone" dataKey="Portfolio" stroke="#22c55e" strokeWidth={2} dot={false} activeDot={{ r: 4 }} />
                        {portfolioChartMetric === "return" && portfolioPerf.benchmark_symbols_found.map((sym) => {
                          const opt = BENCHMARK_OPTIONS.find((b) => b.symbol === sym);
                          return (
                            <Line
                              key={sym}
                              type="monotone"
                              dataKey={sym}
                              stroke={opt?.color ?? "#94a3b8"}
                              strokeWidth={1.5}
                              dot={false}
                              strokeDasharray="6 3"
                              activeDot={{ r: 3 }}
                            />
                          );
                        })}
                      </LineChart>
                    </ResponsiveContainer>
                    {portfolioPerf.plain_english ? (
                      <div className="portfolioNarrative" style={{ marginTop: 12 }}>{portfolioPerf.plain_english}</div>
                    ) : null}
                  </>
                )}
              </section>

              {/* ── Risk metrics strip ── */}
              <div className="pfMetricsStrip card">
                <div className="pfMetricItem" title="Annualized return: compound annual growth rate over the selected window.">
                  <div className="pfMetricLabel">ANN RETURN</div>
                  <div className="pfMetricValue" style={{ color: portfolioPerf?.metrics?.annualized_return != null ? (portfolioPerf.metrics.annualized_return >= 0 ? "var(--tone-good)" : "var(--tone-bad)") : undefined }}>
                    {portfolioPerf?.metrics?.annualized_return != null ? fmtPct(portfolioPerf.metrics.annualized_return, 1) : portfolioPerfLoading ? "…" : "—"}
                  </div>
                </div>
                <div className="pfMetricItem" title="Sharpe ratio: excess return per unit of risk. >1 is good, >2 is excellent.">
                  <div className="pfMetricLabel">SHARPE</div>
                  <div className="pfMetricValue" style={{ color: portfolioPerf?.metrics?.sharpe_ratio != null ? (portfolioPerf.metrics.sharpe_ratio > 1 ? "var(--tone-good)" : portfolioPerf.metrics.sharpe_ratio < 0 ? "var(--tone-bad)" : undefined) : undefined }}>
                    {portfolioPerf?.metrics?.sharpe_ratio != null ? portfolioPerf.metrics.sharpe_ratio.toFixed(2) : portfolioPerfLoading ? "…" : "—"}
                  </div>
                </div>
                <div className="pfMetricItem" title="Max drawdown: largest peak-to-trough decline. Lower is better.">
                  <div className="pfMetricLabel">MAX DD</div>
                  <div className="pfMetricValue" style={{ color: portfolioPerf?.metrics?.max_drawdown != null ? (portfolioPerf.metrics.max_drawdown > -0.1 ? "var(--tone-good)" : "var(--tone-bad)") : undefined }}>
                    {portfolioPerf?.metrics?.max_drawdown != null ? fmtPct(portfolioPerf.metrics.max_drawdown, 1) : portfolioPerfLoading ? "…" : "—"}
                  </div>
                </div>
                <div className="pfMetricItem" title="Annualized volatility: standard deviation of daily returns x sqrt(252).">
                  <div className="pfMetricLabel">VOLATILITY</div>
                  <div className="pfMetricValue">
                    {portfolioPerf?.metrics?.volatility != null ? fmtPct(portfolioPerf.metrics.volatility, 1) : portfolioPerfLoading ? "…" : "—"}
                  </div>
                </div>
                <div className="pfMetricItem" title="Beta: 1.0 = market, >1 = more volatile, <1 = more defensive.">
                  <div className="pfMetricLabel">BETA / {portfolioPerf?.benchmark_symbols_found?.[0] ?? selectedBenchmarks[0] ?? "SPY"}</div>
                  <div className="pfMetricValue">
                    {portfolioPerf?.metrics?.beta != null ? portfolioPerf.metrics.beta.toFixed(2) : portfolioPerfLoading ? "…" : "—"}
                  </div>
                </div>
                <div className="pfMetricItem" title="Alpha: return above what beta predicts. Positive = outperforming.">
                  <div className="pfMetricLabel">ALPHA / {portfolioPerf?.benchmark_symbols_found?.[0] ?? selectedBenchmarks[0] ?? "SPY"}</div>
                  <div className="pfMetricValue" style={{ color: portfolioPerf?.metrics?.alpha != null ? (portfolioPerf.metrics.alpha >= 0 ? "var(--tone-good)" : "var(--tone-bad)") : undefined }}>
                    {portfolioPerf?.metrics?.alpha != null ? fmtPct(portfolioPerf.metrics.alpha, 1) : portfolioPerfLoading ? "…" : "—"}
                  </div>
                </div>
              </div>

              {/* ── What Drove Your Returns ── */}
              {portfolioAttrib != null && (
                <section className="card">
                  <div className="rowBetween" style={{ marginBottom: 12, cursor: "pointer" }}
                    onClick={() => setAttribExpanded(v => !v)}>
                    <h3 className="sectionTitleMain panelTitle">WHAT DROVE YOUR RETURNS {attribExpanded ? "▲" : "▼"}</h3>
                  </div>
                  {attribExpanded && (() => {
                    const a = portfolioAttrib;
                    const periodOpts: { key: "1y" | "6m" | "3m" | "ytd"; label: string }[] = [
                      { key: "1y", label: "1 Year" }, { key: "6m", label: "6 Months" },
                      { key: "3m", label: "3 Months" }, { key: "ytd", label: "Year to Date" },
                    ];
                    const attribRows = [
                      { label: "Stock Picks", value: a.selection_effect_total, color: "#4caf7d" },
                      { label: "Sector Choices", value: a.allocation_effect_total, color: "#3b82f6" },
                      { label: "Timing", value: a.interaction_effect_total, color: "#6b7280" },
                      { label: "Style Factors", value: a.factor_alpha_pct, color: "#a855f7" },
                    ];
                    const total = attribRows.reduce((s, r) => s + (r.value ?? 0), 0);
                    const hasData = attribRows.some(r => r.value != null);
                    const maxAbs = Math.max(...attribRows.map(r => Math.abs(r.value ?? 0)), 0.001);
                    return (
                      <>
                        <div style={{ display: "flex", gap: 6, marginBottom: 16 }}>
                          {periodOpts.map(p => (
                            <button key={p.key}
                              onClick={() => {
                                setAttribPeriod(p.key);
                                portfolioAttribution(p.key).then(setPortfolioAttrib).catch(() => {});
                              }}
                              style={{
                                background: attribPeriod === p.key ? "#3b82f6" : "#1e2533",
                                border: "none", borderRadius: 6, padding: "3px 12px",
                                color: "white", fontSize: 12, cursor: "pointer",
                                fontWeight: attribPeriod === p.key ? 600 : 400
                              }}>
                              {p.label}
                            </button>
                          ))}
                        </div>
                        <p style={{ fontSize: 12, color: "#6b7280", marginBottom: 16, lineHeight: 1.5 }}>
                          Breaks down how much of your return came from your stock picks vs. which sectors you chose.
                        </p>
                        {!hasData ? (
                          <div style={{ fontSize: 12, color: "#4b5563" }}>Return breakdown will appear after 30+ days of portfolio history.</div>
                        ) : (
                          <>
                            {attribRows.map(r => r.value != null ? (
                              <div key={r.label} style={{ marginBottom: 10 }}>
                                <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, marginBottom: 3 }}>
                                  <span style={{ color: "#c8d8e8" }}>{r.label}</span>
                                  <span style={{ color: (r.value as number) >= 0 ? "#4caf7d" : "#e05c4b", fontWeight: 600 }}>
                                    {(r.value as number) >= 0 ? "+" : ""}{((r.value as number) * 100).toFixed(2)}%
                                  </span>
                                </div>
                                <div style={{ position: "relative", height: 6, background: "#0f1623", borderRadius: 3, overflow: "hidden" }}>
                                  <div style={{ position: "absolute", left: 0, width: `${Math.min(Math.abs(r.value as number) / maxAbs * 100, 100)}%`, top: 0, bottom: 0, background: r.color, borderRadius: 3 }} />
                                </div>
                              </div>
                            ) : null)}
                            <div style={{ borderTop: "1px solid #1e2533", marginTop: 12, paddingTop: 10, display: "flex", justifyContent: "space-between", fontSize: 13 }}>
                              <span style={{ color: "#c8d8e8", fontWeight: 700 }}>Total vs S&amp;P 500</span>
                              <span style={{ color: total >= 0 ? "#4caf7d" : "#e05c4b", fontWeight: 700 }}>
                                {total >= 0 ? "+" : ""}{(total * 100).toFixed(2)}%
                              </span>
                            </div>
                          </>
                        )}
                      </>
                    );
                  })()}
                </section>
              )}
            </div>
          ) : null}

        </main>
      </div>

      {/* Settings drawer */}
      {settingsOpen && (
        <div
          className="modalBackdrop"
          onClick={() => setSettingsOpen(false)}
        >
          <div
            className="modalCard"
            style={{ maxWidth: 640, width: "100%" }}
            onClick={(e) => e.stopPropagation()}
            onKeyDown={(e) => { if (e.key === "Escape") setSettingsOpen(false); }}
          >
            <div className="rowBetween" style={{ marginBottom: 16 }}>
              <h3 className="sectionTitleMain" style={{ margin: 0 }}>Investment Plan &amp; Settings</h3>
              <button className="btn" onClick={() => setSettingsOpen(false)}>Close</button>
            </div>
            <div style={{ fontSize: 13, color: "var(--muted)", marginBottom: 16 }}>
              Configure your investment strategy. Click &ldquo;Edit plan&rdquo; below to update risk profile, horizon, and objectives.
            </div>
            <button className="btn btnPrimary" onClick={() => { setSettingsOpen(false); openEditPlanModal(); }}>
              Edit plan
            </button>
          </div>
        </div>
      )}

      {/* Edit plan modal */}
      {showEditPlanModal && (
        <div
          className="modalBackdrop"
          onClick={cancelEditPlanModal}
        >
          <div
            className="modalCard"
            onClick={(e) => e.stopPropagation()}
            onKeyDown={(e) => { if (e.key === "Escape") cancelEditPlanModal(); }}
          >
            <div className="rowBetween" style={{ marginBottom: 16 }}>
              <h3 className="sectionTitleMain" style={{ margin: 0 }}>Edit your investment plan</h3>
              <button className="btn" onClick={cancelEditPlanModal}>Cancel</button>
            </div>

            <div className="paramBlock">
              <div>
                <label className="small">Investment objective</label>
                <input className="input" value={ipsObjective} onChange={(e) => setIpsObjective(e.target.value)} placeholder="e.g. Long-term risk-adjusted equity growth" />
              </div>
              <div className="row" style={{ marginTop: 10, gap: 8, flexWrap: "wrap" }}>
                <div style={{ flex: 1, minWidth: 130 }}>
                  <label className="small">Risk profile</label>
                  <select className="input" value={ipsRiskProfile} onChange={(e) => setIpsRiskProfile(e.target.value)}>
                    <option value="conservative">Conservative</option>
                    <option value="moderate">Moderate</option>
                    <option value="aggressive">Aggressive</option>
                  </select>
                </div>
                <div style={{ width: 120 }}>
                  <label className="small">Horizon (years)</label>
                  <input className="input" type="number" min={1} max={40}
                    value={ipsHorizonYears}
                    onChange={(e) => setIpsHorizonYears(Math.max(1, Math.min(40, Number(e.target.value) || 1)))} />
                </div>
                <div style={{ flex: 1, minWidth: 130 }}>
                  <label className="small">Liquidity need</label>
                  <select className="input" value={ipsLiquidityNeed} onChange={(e) => setIpsLiquidityNeed(e.target.value)}>
                    <option value="low">Low — rarely need cash</option>
                    <option value="medium">Medium — occasionally</option>
                    <option value="high">High — regularly</option>
                  </select>
                </div>
                <div style={{ flex: 1, minWidth: 130 }}>
                  <label className="small">Account type</label>
                  <select className="input" value={ipsTaxProfile} onChange={(e) => setIpsTaxProfile(e.target.value)}>
                    <option value="taxable">Taxable (brokerage)</option>
                    <option value="tax_deferred">Tax-deferred (401k/IRA)</option>
                    <option value="tax_exempt">Tax-exempt (Roth)</option>
                  </select>
                </div>
              </div>

              <div className="ipsEditLabel" style={{ marginTop: 14 }}>Portfolio constraints</div>
              <div className="row" style={{ marginTop: 6, gap: 8, flexWrap: "wrap" }}>
                <div style={{ flex: 1, minWidth: 130 }}>
                  <label className="small">Max per stock (%)</label>
                  <input className="input" type="number" min={2} max={25} step={1}
                    value={Math.round(ipsMaxPosition * 100)}
                    onChange={(e) => setIpsMaxPosition(Math.max(0.02, Math.min(0.25, (Number(e.target.value) || 12) / 100)))} />
                </div>
                <div style={{ flex: 1, minWidth: 130 }}>
                  <label className="small">Max per sector (%)</label>
                  <input className="input" type="number" min={10} max={60} step={5}
                    value={Math.round(ipsMaxSectorWeight * 100)}
                    onChange={(e) => setIpsMaxSectorWeight(Math.max(0.1, Math.min(0.6, (Number(e.target.value) || 30) / 100)))} />
                </div>
                <div style={{ flex: 1, minWidth: 130 }}>
                  <label className="small">Min. holdings (stocks)</label>
                  <input className="input" type="number" min={5} max={60}
                    value={ipsMinHoldings}
                    onChange={(e) => setIpsMinHoldings(Math.max(5, Math.min(60, Number(e.target.value) || 10)))} />
                </div>
                <div style={{ flex: 1, minWidth: 130 }}>
                  <label className="small">Monthly turnover cap (%)</label>
                  <input className="input" type="number" min={5} max={60} step={5}
                    value={Math.round(ipsMaxTurnoverMonthly * 100)}
                    onChange={(e) => setIpsMaxTurnoverMonthly(Math.max(0.05, Math.min(0.6, (Number(e.target.value) || 20) / 100)))} />
                </div>
                <div style={{ flex: 1, minWidth: 130 }}>
                  <label className="small">Cash reserve (%)</label>
                  <input className="input" type="number" min={0} max={20} step={1}
                    value={Math.round(ipsTargetCashBuffer * 100)}
                    onChange={(e) => setIpsTargetCashBuffer(Math.max(0, Math.min(0.2, (Number(e.target.value) || 4) / 100)))} />
                </div>
                <div style={{ flex: 1, minWidth: 130 }}>
                  <label className="small">Evidence sources required</label>
                  <input className="input" type="number" min={1} max={6}
                    value={ipsEvidenceMinSources}
                    onChange={(e) => setIpsEvidenceMinSources(Math.max(1, Math.min(6, Number(e.target.value) || 2)))} />
                </div>
              </div>
            </div>

            {strategyErr ? <div className="small" style={{ marginTop: 10, color: "#a1351d" }}>{strategyErr}</div> : null}

            <div className="row" style={{ marginTop: 20, gap: 8, justifyContent: "flex-end" }}>
              <button className="btn" onClick={cancelEditPlanModal} disabled={strategySaving}>Cancel</button>
              <button
                className="btn btnPrimary"
                disabled={strategySaving}
                onClick={async () => {
                  const ok = await saveUserStrategy();
                  if (ok) {
                    setShowEditPlanModal(false);
                    setPlanSavedNudge(true);
                  }
                }}
              >
                {strategySaving ? "Saving..." : "Save plan"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Research drawer */}
      {openSymbol ? (
        <div
          onClick={() => setOpenSymbol(null)}
          style={{
            position: "fixed",
            inset: 0,
            background: "rgba(5, 7, 10, 0.64)",
            display: "flex",
            justifyContent: "flex-end",
            zIndex: 50,
          }}
        >
          <div
            onClick={(e) => e.stopPropagation()}
            style={{
              width: "min(620px, 92vw)",
              height: "100%",
              background: "#10151b",
              borderLeft: "1px solid #2d3640",
              color: "var(--text)",
              padding: 16,
              overflowY: "auto",
            }}
            className="drawer"
          >
            <div className="rowBetween" style={{ alignItems: "flex-start" }}>
              <div>
                <div style={{ fontSize: 18, fontWeight: 900 }}>{openSymbol}</div>
                <div className="small" style={{ opacity: 0.8, marginTop: 4 }}>
                  Research (latest analyst run)
                </div>
              </div>
              <button className="btn" onClick={() => setOpenSymbol(null)}>Close</button>
            </div>

            {researchLoading ? (
              <div className="small" style={{ marginTop: 12, opacity: 0.9 }}>Loading…</div>
            ) : null}

            {researchErr ? (
              <div className="small" style={{ color: "#a1351d", marginTop: 12 }}>{researchErr}</div>
            ) : null}

            {!researchLoading && !researchErr ? (
              (() => {
                const bundle = research || {};
                const base = bundle.research || bundle || {};
                const narrative = bundle.narrative || {};
                const facts = bundle.facts || {};
                const signals = bundle.signals || {};
                const checklist = base?.checklist_json || {};
                const priceSnapshot = base?.price_snapshot || checklist?.price_snapshot;
                const targetRange = base?.target_range || checklist?.target_range;
                const whyNow = base?.why_now || checklist?.why_now;
                const consensus = checklist?.sell_side_consensus;
                const consensusCompare = checklist?.consensus_comparison;
                const scoreSet = extractScores(checklist);
                const valuationInputs = (checklist?.valuation || {}) as Record<string, any>;
                const valuationMethods = Array.isArray(targetRange?.methods) ? targetRange.methods : [];
                const valuationReason = targetRange?.reason || null;
                const upsidePct = base?.upside_pct ?? checklist?.upside_pct ?? null;

                const finalBadge = recommendationBadge({
                  view: base?.view || base?.analyst_view,
                  upsidePct,
                  targetAvailable: targetRange?.available ?? null,
                });
                const actionLabel = finalBadge.label; // "Buy" | "Hold" | "Sell"
                const actionColorClass = actionLabel === "Buy" ? "buy" : actionLabel === "Sell" ? "sell" : "hold";

                const fullThesis = narrative?.thesis || base?.insight || base?.explanation_short || "";
                const _rawRisks = narrative?.risks || base?.risks || "";
                const risksText = _rawRisks.includes("not explicitly extracted") || _rawRisks.includes("LLM unavailable") ? "" : _rawRisks;
                const quotes: any[] = Array.isArray(narrative?.quotes) ? narrative.quotes.slice(0, 4) : [];
                const catalysts: string[] = Array.isArray(narrative?.catalysts) ? narrative.catalysts : [];
                const redFlags: string[] = Array.isArray(narrative?.red_flags) ? narrative.red_flags : [];
                const monitoringTriggers: string[] = Array.isArray(checklist?.monitoring_triggers)
                  ? checklist.monitoring_triggers : [];
                const _rawFalsifier: string = checklist?.falsifier || "";
                const falsifier: string = _rawFalsifier.includes("not explicitly extracted") || _rawFalsifier.includes("LLM unavailable") ? "" : _rawFalsifier;
                const uncertaintyFlags: string[] = Array.isArray(checklist?.uncertainty_flags)
                  ? checklist.uncertainty_flags : [];
                const signalEntries = signals && typeof signals === "object"
                  ? Object.entries(signals).filter(([k]) => !k.startsWith("_"))
                  : [];
                const accrualSignal = checklist?.earnings_accrual_signal as Record<string, any> | undefined;
                const icSignal = checklist?.interest_coverage_signal as Record<string, any> | undefined;
                const fwdEstimate = checklist?.forward_estimate_signal as Record<string, any> | undefined;
                const momSignal = checklist?.price_momentum_signal as Record<string, any> | undefined;
                const wcSignal = checklist?.working_capital_signal as Record<string, any> | undefined;
                const udSignal = checklist?.analyst_revision_signal as Record<string, any> | undefined;
                const insiderSignal = checklist?.insider_sentiment_signal as Record<string, any> | undefined;
                const siSignal = checklist?.short_interest_signal as Record<string, any> | undefined;
                const smSignal = checklist?.sector_momentum_signal as Record<string, any> | undefined;
                const sscSignal = checklist?.sell_side_consensus_signal as Record<string, any> | undefined;
                const beatAccelSignal = checklist?.beat_acceleration_signal as Record<string, any> | undefined;
                const marginOfSafety = checklist?.margin_of_safety;
                const dqGrade = String(checklist?.data_quality?.grade || "").toUpperCase();
                const runDate = base?.run_ts
                  ? (() => { try { return new Date(base.run_ts).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" }); } catch { return ""; } })()
                  : "";

                const scoreColor = (v?: number | null) => {
                  const n = Number(v);
                  if (!Number.isFinite(n)) return "var(--muted)";
                  if (n >= 65) return "#4caf7d";
                  if (n >= 45) return "#e8b84b";
                  return "#e05c4b";
                };

                return (
                  <>
                    {/* ─── VERDICT ─── */}
                    <hr className="thesisRule" />
                    <div className="thesisLabel">Verdict</div>
                    <div className="verdictRow">
                      <div className={`verdictAction ${actionColorClass}`}>{actionLabel.toUpperCase()}</div>
                      <div className="verdictConviction">{dots(base?.conviction ?? 0)}</div>
                      {targetRange?.available && (
                        <div className="verdictTarget">
                          {fmtNum(targetRange.target_low, 0)} – {fmtNum(targetRange.target_high, 0)}
                        </div>
                      )}
                      {Number.isFinite(Number(upsidePct)) && (
                        <span className={Number(upsidePct) >= 0 ? "pillStatus pillOk" : "pillStatus pillBad"}>
                          Upside {fmtPct(upsidePct, 1)}
                        </span>
                      )}
                      {priceSnapshot?.price != null && (
                        <span className="pillStatus" style={{ fontFamily: "monospace" }}>
                          {priceSnapshot.currency ? `${priceSnapshot.currency} ` : ""}
                          {fmtNum(priceSnapshot.price, 2)}
                        </span>
                      )}
                    </div>
                    {whyNow && (
                      <div style={{ fontSize: 12, color: "#7a9ab5", marginTop: 4, lineHeight: 1.5 }}>
                        Catalyst: {whyNow}
                      </div>
                    )}

                    {/* ─── INVESTMENT THESIS ─── */}
                    {fullThesis && (
                      <>
                        <hr className="thesisRule" />
                        <div className="thesisLabel">Investment Thesis</div>
                        <div className="thesisBody">{fullThesis}</div>
                      </>
                    )}

                    {/* ─── BULL / BEAR CASE ─── */}
                    {(catalysts.length > 0 || redFlags.length > 0) && (
                      <>
                        <hr className="thesisRule" />
                        <div className="thesisLabel">Bull &amp; Bear Case</div>
                        <div className="bullBearGrid">
                          <div className="bullBearBlock">
                            <div className="bullBearTitle bull">Bull Case</div>
                            {catalysts.length > 0
                              ? catalysts.map((c, i) => <div key={i} className="bullBearItem bull">{c}</div>)
                              : <div style={{ fontSize: 12, color: "#4a6a70" }}>No catalysts recorded</div>}
                          </div>
                          <div className="bullBearBlock">
                            <div className="bullBearTitle bear">Bear Case</div>
                            {redFlags.length > 0
                              ? redFlags.map((f, i) => <div key={i} className="bullBearItem bear">{f}</div>)
                              : <div style={{ fontSize: 12, color: "#4a6a70" }}>No red flags recorded</div>}
                          </div>
                        </div>
                      </>
                    )}

                    {/* ─── SCORECARD ─── */}
                    <hr className="thesisRule" />
                    <div className="thesisLabel">Scorecard</div>
                    <div className="scorecardRow">
                      {[
                        { label: "Composite", value: scoreSet.composite, pct: false },
                        { label: "Quality", value: scoreSet.quality, pct: false },
                        { label: "Valuation", value: scoreSet.valuation, pct: false },
                        { label: "Risk", value: scoreSet.risk, pct: false },
                        { label: "Evidence", value: scoreSet.dq, pct: false },
                        { label: "Momentum 12M", value: Number.isFinite(scoreSet.momentum12m as any) ? Number(scoreSet.momentum12m) * 100 : null, pct: true },
                      ].map(({ label, value, pct }) => {
                        const n = Number(value);
                        const color = pct
                          ? (Number.isFinite(n) ? (n >= 0 ? "#4caf7d" : "#e05c4b") : "var(--muted)")
                          : scoreColor(value);
                        const display = !Number.isFinite(n) ? "—"
                          : pct ? `${n >= 0 ? "+" : ""}${n.toFixed(0)}%`
                          : Math.round(n).toString();
                        return (
                          <div key={label} className="scorecardCell">
                            <div className="scorecardValue" style={{ color }}>{display}</div>
                            <div className="scorecardCellLabel">{label}</div>
                          </div>
                        );
                      })}
                    </div>

                    {/* ─── VALUATION ─── */}
                    <hr className="thesisRule" />
                    <div className="thesisLabel">Valuation</div>
                    <div className="thesisMetaRow">
                      <div className="small">Current price <span className="mono">{priceSnapshot?.price != null ? fmtNum(priceSnapshot.price, 2) : "—"}</span></div>
                      <div className="small">Target base <span className="mono">{targetRange?.available ? fmtNum(targetRange.target_base, 2) : "—"}</span></div>
                      <div className="small">Target range <span className="mono">{targetRange?.available ? fmtRange(targetRange.target_low, targetRange.target_high) : "—"}</span></div>
                      {Number.isFinite(Number(marginOfSafety)) && (
                        <div className="small">Margin of safety <span className="mono">{fmtPct(marginOfSafety, 1)}</span></div>
                      )}
                      <div className="small">Fwd P/E <span className="mono">{fmtNum(valuationInputs?.pe_fwd, 2)}</span></div>
                      <div className="small">EV/EBITDA <span className="mono">{fmtNum(valuationInputs?.ev_ebitda, 2)}</span></div>
                      <div className="small">FCF yield <span className="mono">{fmtPct(valuationInputs?.fcf_yield, 2)}</span></div>
                      <div className="small">Earnings yield <span className="mono">{fmtPct(valuationInputs?.earnings_yield, 2)}</span></div>
                    </div>
                    {valuationMethods.length > 0 && (
                      <div className="small" style={{ marginTop: 6 }}>
                        Methods: {valuationMethods.map((m: string) => valuationMethodLabel(m)).join(" · ")}
                      </div>
                    )}
                    {!targetRange?.available && valuationReason && (
                      <div className="small" style={{ marginTop: 6, color: "#a07030" }}>
                        ⚠ Fair value unavailable: {targetReasonText(valuationReason)}
                      </div>
                    )}

                    {/* ─── DCF INPUTS ─── */}
                    {(() => {
                      const dcf = (targetRange as any)?.assumptions?.dcf_summary as Record<string, any> | undefined;
                      if (!dcf) return null;
                      const fcfB = dcf.normalized_fcf != null ? `$${((dcf.normalized_fcf as number) / 1e9).toFixed(1)}B` : "—";
                      return (
                        <>
                          <div className="thesisLabel" style={{ marginTop: 10 }}>DCF Inputs</div>
                          <div className="dcfGrid">
                            {([
                              ["FCF (norm.)", fcfB],
                              ["Phase 1 Growth", dcf.growth_phase1_pct != null ? `${dcf.growth_phase1_pct}%` : "—"],
                              ["Terminal Growth", dcf.growth_terminal_pct != null ? `${dcf.growth_terminal_pct}%` : "—"],
                              ["Discount Rate", dcf.discount_rate_pct != null ? `${dcf.discount_rate_pct}%` : "—"],
                            ] as [string, string][]).map(([lbl, val]) => (
                              <div key={lbl} className="dcfItem">
                                <div className="dcfLabel">{lbl}</div>
                                <div className="dcfVal">{val}</div>
                              </div>
                            ))}
                          </div>
                        </>
                      );
                    })()}

                    {/* ─── COMPARABLE COMPANIES ─── */}
                    {(() => {
                      const comps = stockPanelComps?.comps;
                      if (!comps || comps.peer_count === 0) return null;
                      const cols: Array<{ key: string; label: string }> = [
                        { key: "pe_fwd", label: "P/E" },
                        { key: "ps_fwd", label: "P/S" },
                        { key: "ev_ebitda", label: "EV/EBITDA" },
                        { key: "ebitda_margin", label: "Margin%" },
                      ];
                      const fmt = (v: number | null | undefined, isMargin?: boolean) =>
                        v != null ? (isMargin ? `${(v * 100).toFixed(0)}%` : v.toFixed(1)) : "—";
                      return (
                        <>
                          <hr className="thesisRule" />
                          <div className="thesisLabel">Comparable Companies</div>
                          <table className="compsTable">
                            <thead>
                              <tr>
                                <th style={{ textAlign: "left" }}>Symbol</th>
                                {cols.map(c => <th key={c.key}>{c.label}</th>)}
                              </tr>
                            </thead>
                            <tbody>
                              <tr className="compsTarget">
                                <td style={{ textAlign: "left", fontWeight: 700 }}>{comps.target.symbol}</td>
                                <td>{fmt(comps.target.pe_fwd)}</td>
                                <td>{fmt(comps.target.ps_fwd)}</td>
                                <td>{fmt(comps.target.ev_ebitda)}</td>
                                <td>{fmt(comps.target.ebitda_margin, true)}</td>
                              </tr>
                              {comps.peers.slice(0, 6).map(p => (
                                <tr key={p.symbol} style={{ cursor: "pointer" }} onClick={() => openStockPanel(p.symbol)}>
                                  <td style={{ textAlign: "left" }}>{p.symbol}</td>
                                  <td>{fmt(p.pe_fwd)}</td>
                                  <td>{fmt(p.ps_fwd)}</td>
                                  <td>{fmt(p.ev_ebitda)}</td>
                                  <td>{fmt(p.ebitda_margin, true)}</td>
                                </tr>
                              ))}
                              <tr style={{ borderTop: "1px solid rgba(255,255,255,0.08)" }}>
                                <td style={{ textAlign: "left", color: "#4a6a85", fontSize: 10 }}>Median</td>
                                {cols.map(c => (
                                  <td key={c.key} style={{ color: "#4a6a85", fontSize: 10 }}>
                                    {fmt(comps.medians[c.key] as number | null, c.key === "ebitda_margin")}
                                  </td>
                                ))}
                              </tr>
                            </tbody>
                          </table>
                          {cols.map(c => comps.percentiles[c.key] != null ? (
                            <span key={c.key} className="compsPctBadge">{c.label}: {comps.percentiles[c.key]}th pctile</span>
                          ) : null)}
                        </>
                      );
                    })()}

                    {/* ─── FINANCIAL SIGNALS ─── */}
                    {(() => {
                      const extraSignals: [string, any][] = [];
                      if (accrualSignal?.label && accrualSignal.label !== "unknown")
                        extraSignals.push(["earnings_accrual_signal", accrualSignal]);
                      if (icSignal?.label && icSignal.label !== "unknown")
                        extraSignals.push(["interest_coverage_signal", icSignal]);
                      if (fwdEstimate?.label && fwdEstimate.label !== "unknown")
                        extraSignals.push(["forward_estimate_signal", fwdEstimate]);
                      if (momSignal?.label && momSignal.label !== "unknown")
                        extraSignals.push(["price_momentum_signal", momSignal]);
                      if (wcSignal?.label && wcSignal.label !== "unknown")
                        extraSignals.push(["working_capital_signal", wcSignal]);
                      if (udSignal?.label && udSignal.label !== "neutral")
                        extraSignals.push(["analyst_revision_signal", udSignal]);
                      if (insiderSignal?.label && insiderSignal.label !== "neutral")
                        extraSignals.push(["insider_sentiment_signal", insiderSignal]);
                      if (siSignal?.label && siSignal.label !== "neutral")
                        extraSignals.push(["short_interest_signal", siSignal]);
                      if (smSignal?.label && smSignal.label !== "unknown" && smSignal.label !== "inline")
                        extraSignals.push(["sector_momentum_signal", smSignal]);
                      if (sscSignal?.label && sscSignal.label !== "unavailable" && sscSignal.label !== "hold")
                        extraSignals.push(["sell_side_consensus_signal", sscSignal]);
                      if (beatAccelSignal?.label && beatAccelSignal.label !== "stable" && beatAccelSignal.label !== "unknown")
                        extraSignals.push(["beat_acceleration_signal", beatAccelSignal]);
                      const allSignals = [...signalEntries, ...extraSignals];
                      if (allSignals.length === 0) return null;
                      return (
                        <>
                          <hr className="thesisRule" />
                          <div className="thesisLabel">Financial Signals</div>
                          <div style={{ marginTop: 8 }}>
                            {allSignals.map(([k, v]) => {
                              // Build sub-label annotations for select signals
                              let subLabel: string | null = null;
                              if (k === "price_momentum_signal") {
                                const mc = String(v?.ma_cross || "");
                                const rsi = v?.rsi_14 != null ? `RSI ${v.rsi_14}` : null;
                                if (mc === "golden_cross") subLabel = `↑ golden cross${rsi ? ` · ${rsi}` : ""}`;
                                else if (mc === "death_cross") subLabel = `↓ death cross${rsi ? ` · ${rsi}` : ""}`;
                                else if (rsi) subLabel = rsi;
                              } else if (k === "analyst_revision_signal" && v?.net_score != null) {
                                const n = Number(v.net_score);
                                subLabel = `${n > 0 ? "+" : ""}${n} net (${v.upgrades ?? 0}↑ ${v.downgrades ?? 0}↓)`;
                              } else if (k === "insider_sentiment_signal" && v?.mspr != null) {
                                subLabel = `MSPR ${Number(v.mspr).toFixed(2)}`;
                              } else if (k === "short_interest_signal" && v?.short_pct != null) {
                                subLabel = `${v.short_pct}% float · ${v.trend ?? ""}`;
                              } else if (k === "sector_momentum_signal" && v?.relative_mom_pct != null) {
                                const rel = Number(v.relative_mom_pct);
                                subLabel = `${rel > 0 ? "+" : ""}${rel.toFixed(1)}% vs ${v.sector_etf ?? "ETF"}`;
                              } else if (k === "sell_side_consensus_signal" && v?.total_analysts != null) {
                                subLabel = `${v.total_analysts} analysts`;
                              } else if (k === "beat_acceleration_signal" && v?.beat_acceleration_pct != null) {
                                const acc = Number(v.beat_acceleration_pct);
                                subLabel = `${acc > 0 ? "+" : ""}${acc.toFixed(1)}% accel`;
                              }
                              return (
                                <div key={k} className="signalRow">
                                  <span className="signalKey">
                                    {prettySignalKey(k)}
                                    {subLabel && <span style={{ color: "#4a6a85", fontSize: 10, marginLeft: 5 }}>{subLabel}</span>}
                                  </span>
                                  <span className={signalPillClass(v)}>{signalLabel(v)}</span>
                                </div>
                              );
                            })}
                          </div>
                        </>
                      );
                    })()}

                    {/* ─── STREET COMPARISON ─── */}
                    {(consensus || consensusCompare) && (
                      <>
                        <hr className="thesisRule" />
                        <div className="thesisLabel">Street vs Model</div>
                        <div className="row" style={{ gap: 8, flexWrap: "wrap", marginTop: 8 }}>
                          {consensus?.rating && <span className={consensusBadge(consensus.rating).cls}>{consensusBadge(consensus.rating).label}</span>}
                          <span className="pillStatus">Model: {(consensusCompare?.model_view || base?.view || "—").toString()}</span>
                          {consensusCompare?.agreement && (
                            <span className={
                              ["aligned", "agree"].includes(String(consensusCompare.agreement).toLowerCase())
                                ? "pillStatus pillOk" : "pillStatus pillWarn"
                            }>
                              {["aligned", "agree"].includes(String(consensusCompare.agreement).toLowerCase())
                                ? "✓ Aligned with Street"
                                : `Diverges — ${consensusCompare.agreement}`}
                            </span>
                          )}
                        </div>
                      </>
                    )}

                    {/* ─── EVIDENCE QUOTES ─── */}
                    {(quotes.length > 0 || (Array.isArray(base?.evidence_ids) && base.evidence_ids.length > 0)) && (
                      <>
                        <hr className="thesisRule" />
                        <div className="thesisLabel">
                          Supporting Evidence · {Array.isArray(base?.evidence_ids) ? base.evidence_ids.length : 0} filings reviewed
                        </div>
                        {quotes.map((q: any, i: number) => (
                          <div key={i} className="evidenceBlock">
                            <div className="evidenceQuote">"{q.quote || q.text || ""}"</div>
                            {(q.why_it_matters || q.doc_id) && (
                              <div className="evidenceSource">
                                {q.why_it_matters ? `↳ ${q.why_it_matters}` : ""}
                                {q.doc_id ? ` [${q.doc_id}]` : ""}
                              </div>
                            )}
                          </div>
                        ))}
                        {quotes.length === 0 && (
                          <div className="small" style={{ marginTop: 4, color: "#4a6a85" }}>
                            Quotes not available for this run.
                          </div>
                        )}
                      </>
                    )}

                    {/* ─── RISK FACTORS ─── */}
                    {risksText && (
                      <>
                        <hr className="thesisRule" />
                        <div className="thesisLabel">Risk Factors</div>
                        <div className="thesisBody" style={{ marginTop: 8 }}>{risksText}</div>
                        {uncertaintyFlags.length > 0 && (
                          <div className="tagRow" style={{ marginTop: 8 }}>
                            {uncertaintyFlags.map((f, i) => (
                              <span key={i} className="tag" style={{ color: "#b07838" }}>{f.replace(/_/g, " ")}</span>
                            ))}
                          </div>
                        )}
                      </>
                    )}

                    {/* ─── THESIS MONITORING ─── */}
                    {(falsifier || monitoringTriggers.length > 0) && (
                      <>
                        <hr className="thesisRule" />
                        <div className="thesisLabel">Thesis Monitoring</div>
                        {falsifier && (
                          <div className="small" style={{ marginTop: 6, color: "#b07838", lineHeight: 1.5 }}>
                            Thesis fails if: {falsifier}
                          </div>
                        )}
                        {monitoringTriggers.length > 0 && (
                          <div style={{ marginTop: 8 }}>
                            {monitoringTriggers.map((t, i) => (
                              <div key={i} className="monitoringItem">{t}</div>
                            ))}
                          </div>
                        )}
                      </>
                    )}

                    {/* ─── META ─── */}
                    <hr className="thesisRule" />
                    <div className="small" style={{ color: "#304555", lineHeight: 1.6 }}>
                      {runDate && <>Run {runDate}</>}
                      {base?.model_version && <> · {base.model_version}</>}
                      {dqGrade && <> · Data quality: {dqGrade}</>}
                      {facts?.availability && <> · {factsAvailabilityText(facts.availability)}</>}
                    </div>

                    {/* ─── DISCLOSURE ─── */}
                    {bundle?.disclosure && (
                      <div className="small" style={{ marginTop: 8, opacity: 0.45, lineHeight: 1.4 }}>
                        {bundle.disclosure}
                      </div>
                    )}
                  </>
                );
              })()
            ) : null}
          </div>
        </div>
      ) : null}

      {/* ── Stock Detail Panel (wide modal) ── */}
      {stockPanelSymbol && (
        <div
          className="stockPanelBackdrop"
          onClick={() => setStockPanelSymbol(null)}
        >
          <div
            className="stockPanel"
            onClick={(e) => e.stopPropagation()}
            onKeyDown={(e) => { if (e.key === "Escape") setStockPanelSymbol(null); }}
            tabIndex={-1}
          >
            {(() => {
              const bundle = stockPanelResearch || {};
              const base = (bundle.research || bundle || {}) as Record<string, any>;
              const narrative = (bundle.narrative || {}) as Record<string, any>;
              const signals = (bundle.signals || {}) as Record<string, unknown>;
              const checklist = (base?.checklist_json || {}) as Record<string, any>;
              const priceSnapshot = (base?.price_snapshot || checklist?.price_snapshot || {}) as Record<string, any>;
              const targetRange = (base?.target_range || checklist?.target_range || {}) as Record<string, any>;
              const whyNow: string = base?.why_now || checklist?.why_now || "";
              const consensus = checklist?.sell_side_consensus as Record<string, any> | undefined;
              const consensusCompare = checklist?.consensus_comparison as Record<string, any> | undefined;
              const scoreSet = extractScores(checklist);
              const valuationInputs = (checklist?.valuation || {}) as Record<string, any>;
              const valuationMethods: string[] = Array.isArray(targetRange?.methods) ? targetRange.methods : [];
              const valuationReason: string | null = targetRange?.reason || null;
              const upsidePct = base?.upside_pct ?? checklist?.upside_pct ?? null;
              const finalBadge = recommendationBadge({
                view: base?.view || base?.analyst_view,
                upsidePct,
                targetAvailable: targetRange?.available ?? null,
              });
              const actionLabel = finalBadge.label;
              const actionColorClass = actionLabel === "Buy" ? "buy" : actionLabel === "Sell" ? "sell" : "hold";
              const fullThesis: string = narrative?.thesis || base?.insight || base?.explanation_short || "";
              const _rawRisks2: string = narrative?.risks || base?.risks || "";
              const risksText: string = _rawRisks2.includes("not explicitly extracted") || _rawRisks2.includes("LLM unavailable") ? "" : _rawRisks2;
              const quotes: any[] = Array.isArray(narrative?.quotes) ? narrative.quotes.slice(0, 3) : [];
              const catalysts: string[] = Array.isArray(narrative?.catalysts) ? narrative.catalysts : [];
              const redFlags: string[] = Array.isArray(narrative?.red_flags) ? narrative.red_flags : [];
              const monitoringTriggers: string[] = Array.isArray(checklist?.monitoring_triggers) ? checklist.monitoring_triggers : [];
              const _rawFalsifier2: string = checklist?.falsifier || "";
              const falsifier: string = _rawFalsifier2.includes("not explicitly extracted") || _rawFalsifier2.includes("LLM unavailable") ? "" : _rawFalsifier2;
              const marginOfSafety = checklist?.margin_of_safety;
              const signalEntries = typeof signals === "object"
                ? Object.entries(signals).filter(([k]) => !k.startsWith("_"))
                : [];
              const uncertaintyFlags: string[] = Array.isArray(checklist?.uncertainty_flags) ? checklist.uncertainty_flags : [];
              const ph = stockPanelPriceHistory;
              const curPrice = ph?.current_price ?? priceSnapshot?.price ?? null;
              const dayChg = ph?.price_change_1d_pct ?? null;
              const totalRet = ph?.total_return_pct ?? null;
              const scenarios = checklist?.scenarios as Record<string, any> | undefined;
              const compGrowth = checklist?.competitive_growth as Record<string, any> | undefined;
              const epsSignal = checklist?.estimate_revision_signal as Record<string, any> | undefined;
              const fwdEstimate = checklist?.forward_estimate_signal as Record<string, any> | undefined;
              const accrualSig2 = checklist?.earnings_accrual_signal as Record<string, any> | undefined;
              const icSig2 = checklist?.interest_coverage_signal as Record<string, any> | undefined;
              const momSig2 = checklist?.price_momentum_signal as Record<string, any> | undefined;
              const wcSig2 = checklist?.working_capital_signal as Record<string, any> | undefined;
              const udSig2 = checklist?.analyst_revision_signal as Record<string, any> | undefined;
              const insiderSig2 = checklist?.insider_sentiment_signal as Record<string, any> | undefined;
              const siSig2 = checklist?.short_interest_signal as Record<string, any> | undefined;
              const smSig2 = checklist?.sector_momentum_signal as Record<string, any> | undefined;
              const sscSig2 = checklist?.sell_side_consensus_signal as Record<string, any> | undefined;
              const beatAccelSig2 = checklist?.beat_acceleration_signal as Record<string, any> | undefined;
              const keyMetrics = [
                { label: "Fwd P/E", value: fmtNum(valuationInputs.pe_fwd, 1) },
                { label: "EV/EBITDA", value: fmtNum(valuationInputs.ev_ebitda, 1) },
                { label: "FCF Yield", value: valuationInputs.fcf_yield != null && valuationInputs.fcf_yield !== 0 ? fmtPct(valuationInputs.fcf_yield, 1) : "—" },
                { label: "Mkt Cap", value: (() => {
                  const mc = Number(priceSnapshot?.market_cap);
                  if (!Number.isFinite(mc) || mc <= 0) return "—";
                  if (mc >= 1e12) return `$${(mc / 1e12).toFixed(1)}T`;
                  if (mc >= 1e9) return `$${(mc / 1e9).toFixed(1)}B`;
                  if (mc >= 1e6) return `$${(mc / 1e6).toFixed(0)}M`;
                  return `$${fmtNum(mc, 0)}`;
                })() },
                { label: "Beta", value: fmtNum(priceSnapshot?.beta, 2) },
                { label: "52w High", value: priceSnapshot?.["52w_high"] != null ? `$${fmtMoney(priceSnapshot["52w_high"], 0)}` : "—" },
                { label: "52w Low", value: priceSnapshot?.["52w_low"] != null ? `$${fmtMoney(priceSnapshot["52w_low"], 0)}` : "—" },
                { label: "Margin of Safety", value: fmtPct(marginOfSafety, 1) },
                {
                  label: "Expected Return",
                  value: scenarios?.expected_return_pct != null
                    ? `${scenarios.expected_return_pct >= 0 ? "+" : ""}${(scenarios.expected_return_pct as number).toFixed(1)}%`
                    : "—"
                },
                {
                  label: "EPS Beats",
                  value: epsSignal?.beat_rate != null
                    ? `${Math.round((epsSignal.beat_rate as number) * 100)}% (4Q)${epsSignal.magnitude_trend === "expanding" ? " ↑" : epsSignal.magnitude_trend === "shrinking" ? " ↓" : ""}`
                    : "—"
                },
                {
                  label: "Growth vs Peers",
                  value: compGrowth?.excess_pct != null
                    ? `${(compGrowth.excess_pct as number) >= 0 ? "+" : ""}${(compGrowth.excess_pct as number).toFixed(1)}pp`
                    : "—"
                },
                {
                  label: "Fwd EPS Growth",
                  value: fwdEstimate?.fwd_growth_pct != null
                    ? `${(fwdEstimate.fwd_growth_pct as number) >= 0 ? "+" : ""}${(fwdEstimate.fwd_growth_pct as number).toFixed(1)}%`
                    : "—"
                },
              ];

              return (
                <>
                  {/* ── HEADER ── */}
                  <div className="stockPanelHeader">
                    <div className="stockPanelHeaderLeft">
                      <span className="stockPanelTicker">{stockPanelSymbol}</span>
                      {curPrice != null && (
                        <span className="stockPanelPrice">${fmtMoney(curPrice, 2)}</span>
                      )}
                      {dayChg != null && (
                        <span className={dayChg >= 0 ? "priceUp" : "priceDown"} style={{ fontSize: 14 }}>
                          {dayChg >= 0 ? "+" : ""}{dayChg.toFixed(2)}%
                        </span>
                      )}
                      {!stockPanelResearchLoading && (
                        <div className={`verdictAction ${actionColorClass}`} style={{ fontSize: 12, padding: "2px 8px" }}>
                          {actionLabel.toUpperCase()}
                        </div>
                      )}
                      {!stockPanelResearchLoading && Number.isFinite(Number(upsidePct)) && (
                        <span className={Number(upsidePct) >= 0 ? "pillStatus pillOk" : "pillStatus pillBad"}>
                          {fmtPct(upsidePct, 1)} upside
                        </span>
                      )}
                    </div>
                    <button className="btn" onClick={() => setStockPanelSymbol(null)}>✕ Close</button>
                  </div>

                  {/* ── BODY ── */}
                  <div className="stockPanelBody">

                    {/* LEFT: chart + metrics + chat */}
                    <div className="stockPanelLeft">

                      {/* Window selector */}
                      <div className="row" style={{ gap: 4, marginBottom: 8 }}>
                        {(["month", "year", "3y", "5y", "all"] as const).map((w) => (
                          <button
                            key={w}
                            className={`btn${stockPanelWindow === w ? " btnActive" : ""}`}
                            onClick={() => fetchStockPanelWindow(w)}
                          >
                            {w === "month" ? "1m" : w === "year" ? "1y" : w}
                          </button>
                        ))}
                      </div>

                      {/* Price chart */}
                      {stockPanelPriceLoading && (
                        <div className="small" style={{ padding: "16px 0", opacity: 0.6 }}>Loading chart…</div>
                      )}
                      {!stockPanelPriceLoading && stockPanelPriceHistory?.dates?.length ? (
                        <>
                          <ResponsiveContainer width="100%" height={220}>
                            <LineChart
                              data={stockPanelPriceHistory.dates.map((d, i) => ({
                                date: d,
                                [stockPanelSymbol]: stockPanelPriceHistory!.return_series[i],
                                SPY: stockPanelPriceHistory!.spy_return_series[i],
                              }))}
                              margin={{ top: 4, right: 8, bottom: 0, left: 8 }}
                            >
                              <XAxis
                                dataKey="date"
                                tick={{ fontSize: 10, fill: "#4a6a85" }}
                                tickFormatter={(v: string) => {
                                  try {
                                    const dd = new Date(v + "T00:00:00");
                                    return dd.toLocaleDateString("en-US", { month: "short", year: "2-digit" });
                                  } catch { return v; }
                                }}
                                interval="preserveStartEnd"
                              />
                              <YAxis
                                tick={{ fontSize: 10, fill: "#4a6a85" }}
                                tickFormatter={(v: number) => `${v >= 0 ? "+" : ""}${v.toFixed(0)}%`}
                                width={48}
                              />
                              <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" />
                              <RechartsTooltip
                                contentStyle={{ background: "#0d1117", border: "1px solid #2d3640", fontSize: 12 }}
                                formatter={(val: number, name: string) => [
                                  `${val != null ? (val >= 0 ? "+" : "") + val.toFixed(2) : "—"}%`,
                                  name,
                                ]}
                                labelFormatter={(label: string) => label}
                              />
                              <Line type="monotone" dataKey={stockPanelSymbol} stroke="#4caf7d" dot={false} strokeWidth={2} connectNulls />
                              <Line type="monotone" dataKey="SPY" stroke="#4a9ecf" dot={false} strokeWidth={1.5} strokeDasharray="4 2" connectNulls />
                              <Legend wrapperStyle={{ fontSize: 11, paddingTop: 4 }} formatter={(val: string) => <span style={{ color: "#8899aa" }}>{val}</span>} />
                            </LineChart>
                          </ResponsiveContainer>
                          {totalRet != null && (
                            <div className="small" style={{ marginTop: 4, color: totalRet >= 0 ? "#4caf7d" : "#e05c4b" }}>
                              {totalRet >= 0 ? "+" : ""}{totalRet.toFixed(1)}% total return over this window
                            </div>
                          )}
                        </>
                      ) : !stockPanelPriceLoading ? (
                        <div className="small" style={{ padding: "20px 0", opacity: 0.5 }}>No price history available.</div>
                      ) : null}

                      {/* Key Metrics grid */}
                      <div className="stockMetricsGrid">
                        {keyMetrics.map(({ label, value }) => (
                          <div key={label} className="stockMetricItem">
                            <div className="stockMetricLabel">{label}</div>
                            <div className="stockMetricVal">{value ?? "—"}</div>
                          </div>
                        ))}
                      </div>

                      {/* Chat */}
                      <div className="stockPanelChat">
                        <div className="stockChatLabel">CHAT ABOUT {stockPanelSymbol}</div>
                        <div className="stockChatLog">
                          {stockPanelChatLog.length === 0 ? (
                            <div className="small" style={{ opacity: 0.4, padding: "8px 0" }}>
                              Ask about the thesis, performance, or valuation…
                            </div>
                          ) : stockPanelChatLog.map((m, i) => (
                            <div key={i} className={`stockChatMsg ${m.role}`}>{m.text}</div>
                          ))}
                        </div>
                        <div className="stockChatInputRow">
                          <input
                            className="input stockChatInput"
                            placeholder={`Ask anything about ${stockPanelSymbol}…`}
                            value={stockPanelChatInput}
                            onChange={(e) => setStockPanelChatInput(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === "Enter" && !e.shiftKey) {
                                e.preventDefault();
                                void submitStockChat();
                              }
                            }}
                            disabled={stockPanelChatBusy}
                          />
                          <button
                            className="btn btnPrimary"
                            onClick={() => void submitStockChat()}
                            disabled={stockPanelChatBusy}
                          >
                            {stockPanelChatBusy ? "…" : "Send"}
                          </button>
                        </div>
                      </div>
                    </div>

                    {/* RIGHT: research content */}
                    <div className="stockPanelRight">
                      {/* Tab bar */}
                      <div style={{ display:"flex", gap:6, marginBottom:16, flexWrap:"wrap" }}>
                        {(["research","case","health","events","intel"] as const).map((tab) => (
                          <button key={tab} onClick={() => setStockPanelTab(tab)}
                            style={{ background: stockPanelTab===tab ? "#3b82f6" : "#1e2533",
                                     border:"none", borderRadius:6, padding:"4px 14px",
                                     color:"white", fontSize:12, cursor:"pointer",
                                     fontWeight: stockPanelTab===tab ? 600 : 400 }}>
                            {({research:"Research", case:"Investment Case",
                               health:"Financial Health", events:"Upcoming Events",
                               intel:"Company Intel"} as Record<string,string>)[tab]}
                          </button>
                        ))}
                      </div>

                      {/* ── Research tab (existing content) ── */}
                      {stockPanelTab === "research" && (<>
                      {stockPanelResearchLoading ? (
                        <div className="small" style={{ opacity: 0.6 }}>Loading research…</div>
                      ) : !stockPanelResearch ? (
                        <div className="small" style={{ opacity: 0.5 }}>
                          No research available. Run analyst research on this stock first.
                        </div>
                      ) : (
                        <>
                          {/* Verdict */}
                          <div className="thesisLabel">Verdict</div>
                          <div className="verdictRow">
                            <div className={`verdictAction ${actionColorClass}`}>{actionLabel.toUpperCase()}</div>
                            <div className="verdictConviction">{dots(base?.conviction ?? 0)}</div>
                            {targetRange?.available && (
                              <div className="verdictTarget">
                                {fmtNum(targetRange.target_low, 0)} – {fmtNum(targetRange.target_high, 0)}
                              </div>
                            )}
                            {Number.isFinite(Number(upsidePct)) && (
                              <span className={Number(upsidePct) >= 0 ? "pillStatus pillOk" : "pillStatus pillBad"}>
                                Upside {fmtPct(upsidePct, 1)}
                              </span>
                            )}
                          </div>
                          {whyNow && (
                            <div style={{ fontSize: 12, color: "#7a9ab5", marginTop: 4, lineHeight: 1.5 }}>
                              Catalyst: {whyNow}
                            </div>
                          )}

                          {/* Scenarios */}
                          {scenarios && (scenarios.bear || scenarios.base || scenarios.bull) && (
                            <>
                              <hr className="thesisRule" />
                              <div className="thesisLabel">Scenarios</div>
                              <div className="scenarioGrid">
                                {(["bear", "base", "bull"] as const).map((k) => {
                                  const s = scenarios[k] as Record<string, any> | undefined;
                                  if (!s) return null;
                                  const color = k === "bear" ? "#e05c4b" : k === "bull" ? "#4caf7d" : "#e8b84b";
                                  const retPct = s.return_pct as number | null;
                                  return (
                                    <div key={k} className="scenarioRow">
                                      <span className="scenarioLabel" style={{ color }}>{k.toUpperCase()}</span>
                                      <span className="scenarioWeight">{Math.round((s.weight as number) * 100)}%</span>
                                      <span className="scenarioPrice mono">${(s.price as number)?.toFixed(0)}</span>
                                      <span className={retPct != null && retPct >= 0 ? "priceUp" : "priceDown"}>
                                        {retPct != null ? `${retPct >= 0 ? "+" : ""}${retPct.toFixed(0)}%` : "—"}
                                      </span>
                                    </div>
                                  );
                                })}
                              </div>
                              {scenarios.bear?.trigger && (
                                <div className="small" style={{ color: "#b07838", marginTop: 6 }}>
                                  Bear: {scenarios.bear.trigger}
                                </div>
                              )}
                              {scenarios.bull?.trigger && (
                                <div className="small" style={{ color: "#4caf7d", marginTop: 4 }}>
                                  Bull: {scenarios.bull.trigger}
                                </div>
                              )}
                              {scenarios.expected_return_pct != null && (
                                <div className="small" style={{ marginTop: 6 }}>
                                  Expected return:{" "}
                                  <span className="mono">
                                    {(scenarios.expected_return_pct as number) >= 0 ? "+" : ""}
                                    {(scenarios.expected_return_pct as number).toFixed(1)}%
                                  </span>{" "}
                                  (probability-weighted)
                                </div>
                              )}
                            </>
                          )}

                          {/* Investment Thesis */}
                          {fullThesis && (
                            <>
                              <hr className="thesisRule" />
                              <div className="thesisLabel">Investment Thesis</div>
                              <div className="thesisBody">{fullThesis}</div>
                            </>
                          )}

                          {/* Bull / Bear */}
                          {(catalysts.length > 0 || redFlags.length > 0) && (
                            <>
                              <hr className="thesisRule" />
                              <div className="thesisLabel">Bull &amp; Bear Case</div>
                              <div className="bullBearGrid">
                                <div className="bullBearBlock">
                                  <div className="bullBearTitle bull">Bull</div>
                                  {catalysts.map((c, i) => <div key={i} className="bullBearItem bull">{c}</div>)}
                                </div>
                                <div className="bullBearBlock">
                                  <div className="bullBearTitle bear">Bear</div>
                                  {redFlags.map((f, i) => <div key={i} className="bullBearItem bear">{f}</div>)}
                                </div>
                              </div>
                            </>
                          )}

                          {/* Scorecard */}
                          {scoreSet.composite != null && (
                            <>
                              <hr className="thesisRule" />
                              <div className="thesisLabel">Scorecard</div>
                              <div className="scorecardRow">
                                {([
                                  { label: "Composite", value: scoreSet.composite },
                                  { label: "Quality", value: scoreSet.quality },
                                  { label: "Valuation", value: scoreSet.valuation },
                                  { label: "Risk", value: scoreSet.risk },
                                ] as { label: string; value: number | null | undefined }[]).map(({ label, value }) => {
                                  const n = Number(value);
                                  const color = !Number.isFinite(n) ? "var(--muted)"
                                    : n >= 65 ? "#4caf7d" : n >= 45 ? "#e8b84b" : "#e05c4b";
                                  return (
                                    <div key={label} className="scorecardCell">
                                      <div className="scorecardValue" style={{ color }}>
                                        {Number.isFinite(n) ? Math.round(n).toString() : "—"}
                                      </div>
                                      <div className="scorecardCellLabel">{label}</div>
                                    </div>
                                  );
                                })}
                              </div>
                            </>
                          )}

                          {/* Valuation */}
                          <hr className="thesisRule" />
                          <div className="thesisLabel">Valuation</div>
                          <div className="thesisMetaRow">
                            {targetRange?.available && (
                              <div className="small">Target <span className="mono">{fmtRange(targetRange.target_low, targetRange.target_high)}</span></div>
                            )}
                            {Number.isFinite(Number(marginOfSafety)) && (
                              <div className="small">Margin of safety <span className="mono">{fmtPct(marginOfSafety, 1)}</span></div>
                            )}
                            <div className="small">Fwd P/E <span className="mono">{fmtNum(valuationInputs?.pe_fwd, 2)}</span></div>
                            <div className="small">EV/EBITDA <span className="mono">{fmtNum(valuationInputs?.ev_ebitda, 2)}</span></div>
                            <div className="small">FCF yield <span className="mono">{fmtPct(valuationInputs?.fcf_yield, 2)}</span></div>
                          </div>
                          {valuationMethods.length > 0 && (
                            <div className="small" style={{ marginTop: 6 }}>
                              Methods: {valuationMethods.map((m: string) => valuationMethodLabel(m)).join(" · ")}
                            </div>
                          )}
                          {!targetRange?.available && valuationReason && (
                            <div className="small" style={{ marginTop: 6, color: "#a07030" }}>
                              ⚠ {targetReasonText(valuationReason)}
                            </div>
                          )}

                          {/* Financial Signals */}
                          {(() => {
                            const extraSignals2: [string, any][] = [];
                            if (accrualSig2?.label && accrualSig2.label !== "unknown")
                              extraSignals2.push(["earnings_accrual_signal", accrualSig2]);
                            if (icSig2?.label && icSig2.label !== "unknown")
                              extraSignals2.push(["interest_coverage_signal", icSig2]);
                            if (fwdEstimate?.label && fwdEstimate.label !== "unknown")
                              extraSignals2.push(["forward_estimate_signal", fwdEstimate]);
                            if (momSig2?.label && momSig2.label !== "unknown")
                              extraSignals2.push(["price_momentum_signal", momSig2]);
                            if (wcSig2?.label && wcSig2.label !== "unknown")
                              extraSignals2.push(["working_capital_signal", wcSig2]);
                            if (udSig2?.label && udSig2.label !== "neutral")
                              extraSignals2.push(["analyst_revision_signal", udSig2]);
                            if (insiderSig2?.label && insiderSig2.label !== "neutral")
                              extraSignals2.push(["insider_sentiment_signal", insiderSig2]);
                            if (siSig2?.label && siSig2.label !== "neutral")
                              extraSignals2.push(["short_interest_signal", siSig2]);
                            if (smSig2?.label && smSig2.label !== "unknown" && smSig2.label !== "inline")
                              extraSignals2.push(["sector_momentum_signal", smSig2]);
                            if (sscSig2?.label && sscSig2.label !== "unavailable" && sscSig2.label !== "hold")
                              extraSignals2.push(["sell_side_consensus_signal", sscSig2]);
                            if (beatAccelSig2?.label && beatAccelSig2.label !== "stable" && beatAccelSig2.label !== "unknown")
                              extraSignals2.push(["beat_acceleration_signal", beatAccelSig2]);
                            const allSigs2 = [...signalEntries, ...extraSignals2];
                            if (allSigs2.length === 0) return null;
                            return (
                              <>
                                <hr className="thesisRule" />
                                <div className="thesisLabel">Financial Signals</div>
                                <div style={{ marginTop: 8 }}>
                                  {allSigs2.map(([k, v]) => {
                                    let subLabel2: string | null = null;
                                    if (k === "price_momentum_signal") {
                                      const mc = String(v?.ma_cross || "");
                                      const rsi = v?.rsi_14 != null ? `RSI ${v.rsi_14}` : null;
                                      if (mc === "golden_cross") subLabel2 = `↑ golden cross${rsi ? ` · ${rsi}` : ""}`;
                                      else if (mc === "death_cross") subLabel2 = `↓ death cross${rsi ? ` · ${rsi}` : ""}`;
                                      else if (rsi) subLabel2 = rsi;
                                    } else if (k === "analyst_revision_signal" && v?.net_score != null) {
                                      const n = Number(v.net_score);
                                      subLabel2 = `${n > 0 ? "+" : ""}${n} net (${v.upgrades ?? 0}↑ ${v.downgrades ?? 0}↓)`;
                                    } else if (k === "insider_sentiment_signal" && v?.mspr != null) {
                                      subLabel2 = `MSPR ${Number(v.mspr).toFixed(2)}`;
                                    } else if (k === "short_interest_signal" && v?.short_pct != null) {
                                      subLabel2 = `${v.short_pct}% float · ${v.trend ?? ""}`;
                                    } else if (k === "sector_momentum_signal" && v?.relative_mom_pct != null) {
                                      const rel = Number(v.relative_mom_pct);
                                      subLabel2 = `${rel > 0 ? "+" : ""}${rel.toFixed(1)}% vs ${v.sector_etf ?? "ETF"}`;
                                    } else if (k === "sell_side_consensus_signal" && v?.total_analysts != null) {
                                      subLabel2 = `${v.total_analysts} analysts`;
                                    } else if (k === "beat_acceleration_signal" && v?.beat_acceleration_pct != null) {
                                      const acc2 = Number(v.beat_acceleration_pct);
                                      subLabel2 = `${acc2 > 0 ? "+" : ""}${acc2.toFixed(1)}% accel`;
                                    }
                                    return (
                                      <div key={k} className="signalRow">
                                        <span className="signalKey">
                                          {prettySignalKey(k)}
                                          {subLabel2 && <span style={{ color: "#4a6a85", fontSize: 10, marginLeft: 5 }}>{subLabel2}</span>}
                                        </span>
                                        <span className={signalPillClass(v)}>{signalLabel(v)}</span>
                                      </div>
                                    );
                                  })}
                                </div>
                              </>
                            );
                          })()}

                          {/* Street vs Model */}
                          {(consensus || consensusCompare) && (
                            <>
                              <hr className="thesisRule" />
                              <div className="thesisLabel">Street vs Model</div>
                              <div className="row" style={{ gap: 8, flexWrap: "wrap", marginTop: 8 }}>
                                {consensus?.rating && <span className={consensusBadge(consensus.rating).cls}>{consensusBadge(consensus.rating).label}</span>}
                                <span className="pillStatus">Model: {(consensusCompare?.model_view || base?.view || "—").toString()}</span>
                              </div>
                            </>
                          )}

                          {/* Risk Factors */}
                          {risksText && (
                            <>
                              <hr className="thesisRule" />
                              <div className="thesisLabel">Risk Factors</div>
                              <div className="thesisBody" style={{ marginTop: 8 }}>{risksText}</div>
                              {uncertaintyFlags.length > 0 && (
                                <div className="tagRow" style={{ marginTop: 8 }}>
                                  {uncertaintyFlags.map((f, i) => (
                                    <span key={i} className="tag" style={{ color: "#b07838" }}>{f.replace(/_/g, " ")}</span>
                                  ))}
                                </div>
                              )}
                            </>
                          )}

                          {/* Thesis Monitoring */}
                          {(falsifier || monitoringTriggers.length > 0) && (
                            <>
                              <hr className="thesisRule" />
                              <div className="thesisLabel">Thesis Monitoring</div>
                              {falsifier && (
                                <div className="small" style={{ marginTop: 6, color: "#b07838", lineHeight: 1.5 }}>
                                  Thesis fails if: {falsifier}
                                </div>
                              )}
                              {monitoringTriggers.length > 0 && (
                                <div style={{ marginTop: 8 }}>
                                  {monitoringTriggers.map((t, i) => (
                                    <div key={i} className="monitoringItem">{t}</div>
                                  ))}
                                </div>
                              )}
                            </>
                          )}

                          {/* Evidence Quotes */}
                          {quotes.length > 0 && (
                            <>
                              <hr className="thesisRule" />
                              <div className="thesisLabel">Supporting Evidence</div>
                              {quotes.map((q: any, i: number) => (
                                <div key={i} className="evidenceBlock">
                                  <div className="evidenceQuote">"{q.quote || q.text || ""}"</div>
                                  {(q.why_it_matters || q.doc_id) && (
                                    <div className="evidenceSource">
                                      {q.why_it_matters ? `↳ ${q.why_it_matters}` : ""}
                                      {q.doc_id ? ` [${q.doc_id}]` : ""}
                                    </div>
                                  )}
                                </div>
                              ))}
                            </>
                          )}
                        </>
                      )}
                      </>)}

                      {/* ── Investment Case tab ── */}
                      {stockPanelTab === "case" && (() => {
                        const thesis = stockPanelThesis;
                        const fm = stockPanelForwardModel;
                        const iv = fm?.intrinsic_value_json;
                        const tj = thesis?.thesis_json;
                        if (!thesis) return (
                          <div className="small" style={{ opacity:0.5, marginTop:24 }}>
                            Loading investment case…
                          </div>
                        );
                        if (!thesis.symbol && !thesis.view) return (
                          <div style={{ fontSize:12, color:"#4b5563", marginTop:24, lineHeight:1.7 }}>
                            No investment case available yet for {stockPanelSymbol}. Run a deep analysis to generate thesis, scenarios, and fair value estimates.
                          </div>
                        );
                        const convLabel = (c: number|null|undefined) => {
                          if (!c) return { label:"Unknown", color:"#6b7280" };
                          if (c >= 80) return { label:"Very High", color:"#4caf7d" };
                          if (c >= 60) return { label:"High", color:"#7ec8a0" };
                          if (c >= 40) return { label:"Medium", color:"#e8b84b" };
                          return { label:"Low", color:"#e05c4b" };
                        };
                        const viewColor = thesis.view === "BULL" ? "#4caf7d" : thesis.view === "BEAR" ? "#e05c4b" : "#6b7280";
                        const conv = convLabel(thesis.conviction);
                        const updatedDays = thesis.updated_at
                          ? Math.floor((Date.now() - new Date(thesis.updated_at).getTime()) / 86400000)
                          : null;

                        // Fair value range bar
                        const bearIv = iv?.bear_iv ?? null;
                        const baseIv = iv?.base_iv ?? null;
                        const bullIv = iv?.bull_iv ?? null;
                        const curPr = iv?.current_price ?? null;
                        const hasIv = bearIv != null && bullIv != null;
                        let ivMsg = "";
                        if (hasIv && curPr != null) {
                          if (curPr < (bearIv as number)) ivMsg = "Stock may be overvalued vs worst case";
                          else if (curPr > (bullIv as number)) ivMsg = "Stock trading above even the best-case estimate";
                          else ivMsg = "Stock trading within fair value range";
                        }

                        return (
                          <>
                            {/* Summary row */}
                            <div className="row" style={{ gap:10, marginBottom:16, flexWrap:"wrap", alignItems:"center" }}>
                              <span style={{ background:viewColor, color:"white", borderRadius:6, padding:"4px 12px", fontWeight:700, fontSize:13 }}>
                                {thesis.view === "BULL" ? "BULLISH" : thesis.view === "BEAR" ? "BEARISH" : "NEUTRAL"}
                              </span>
                              <span style={{ background:"#1e2533", borderRadius:6, padding:"4px 10px", fontSize:12 }}>
                                <span style={{ color:conv.color, fontWeight:600 }}>{conv.label} Confidence</span>
                              </span>
                              {updatedDays !== null && (
                                <span style={{ fontSize:11, color:"#6b7280" }}>Updated {updatedDays}d ago</span>
                              )}
                            </div>

                            {/* Thesis statement */}
                            {tj?.thesis_statement && (
                              <div style={{ fontSize:13, lineHeight:1.7, color:"#c8d8e8", marginBottom:16, padding:"12px 14px", background:"#1a2030", borderRadius:8 }}>
                                {tj.thesis_statement}
                              </div>
                            )}

                            {/* Fair value range bar */}
                            {hasIv && (
                              <>
                                <div className="thesisLabel" style={{ marginBottom:8 }}>Fair Value Range</div>
                                <div style={{ position:"relative", height:28, background:"#0f1623", borderRadius:6, marginBottom:6, overflow:"hidden" }}>
                                  {/* Blue band: bear → bull */}
                                  {(() => {
                                    const minV = Math.min(bearIv as number, bullIv as number) * 0.8;
                                    const maxV = Math.max(bearIv as number, bullIv as number) * 1.2;
                                    const range = maxV - minV;
                                    const bearPct = (((bearIv as number) - minV) / range) * 100;
                                    const bullPct = (((bullIv as number) - minV) / range) * 100;
                                    const curPct = curPr != null ? (((curPr as number) - minV) / range) * 100 : null;
                                    return (
                                      <>
                                        <div style={{ position:"absolute", left:`${bearPct}%`, width:`${bullPct - bearPct}%`, height:"100%", background:"rgba(59,130,246,0.3)" }} />
                                        {curPct != null && (
                                          <div style={{ position:"absolute", left:`${Math.min(Math.max(curPct,1),99)}%`, top:0, bottom:0, width:2, background:"white", transform:"translateX(-50%)" }} />
                                        )}
                                      </>
                                    );
                                  })()}
                                </div>
                                <div style={{ display:"flex", justifyContent:"space-between", fontSize:11, color:"#6b7280", marginBottom:4 }}>
                                  <span>Worst ${(bearIv as number).toFixed(0)}</span>
                                  {baseIv != null && <span>Most Likely ${(baseIv as number).toFixed(0)}</span>}
                                  <span>Best ${(bullIv as number).toFixed(0)}</span>
                                  {curPr != null && <span style={{ color:"white" }}>Now ${(curPr as number).toFixed(0)}</span>}
                                </div>
                                {ivMsg && <div style={{ fontSize:11, color:"#7a9ab5", marginBottom:12 }}>{ivMsg}</div>}
                              </>
                            )}

                            {/* Scenario cards */}
                            {(tj?.bull_case || tj?.base_case || tj?.bear_case) && (
                              <>
                                <hr className="thesisRule" />
                                <div style={{ display:"grid", gridTemplateColumns:"1fr 1fr 1fr", gap:8, marginBottom:12 }}>
                                  {([
                                    ["Best Case", tj?.bull_case, "#4caf7d"],
                                    ["Most Likely", tj?.base_case, "#e8b84b"],
                                    ["Worst Case", tj?.bear_case, "#e05c4b"],
                                  ] as [string, typeof tj.bull_case, string][]).map(([label, c, col]) => c ? (
                                    <div key={label} style={{ background:"#1a2030", borderRadius:8, padding:10, borderTop:`2px solid ${col}` }}>
                                      <div style={{ fontSize:11, color:col, fontWeight:700, marginBottom:4 }}>{label}</div>
                                      {c.probability != null && (
                                        <span style={{ background:col+"33", color:col, borderRadius:4, padding:"1px 6px", fontSize:11, marginBottom:6, display:"inline-block" }}>
                                          {Math.round((c.probability as number) * 100)}% chance
                                        </span>
                                      )}
                                      {c.summary && <div style={{ fontSize:12, color:"#c8d8e8", marginTop:6, lineHeight:1.5 }}>{c.summary}</div>}
                                      {(c.key_catalysts?.length ?? 0) > 0 && (
                                        <div style={{ marginTop:8 }}>
                                          {(c.key_catalysts as string[]).map((cat, i) => (
                                            <div key={i} style={{ fontSize:11, color:"#4caf7d", marginTop:2 }}>▲ {cat}</div>
                                          ))}
                                        </div>
                                      )}
                                      {(c.key_risks?.length ?? 0) > 0 && (
                                        <div style={{ marginTop:6 }}>
                                          {(c.key_risks as string[]).map((r, i) => (
                                            <div key={i} style={{ fontSize:11, color:"#e05c4b", marginTop:2 }}>⚠ {r}</div>
                                          ))}
                                        </div>
                                      )}
                                    </div>
                                  ) : null)}
                                </div>
                              </>
                            )}

                            {/* Watch out for */}
                            {(tj?.thesis_breakers?.length ?? 0) > 0 && (
                              <>
                                <hr className="thesisRule" />
                                <div className="thesisLabel">Watch Out For</div>
                                <div style={{ background:"rgba(224,92,75,0.08)", borderRadius:8, padding:"10px 12px", marginTop:8 }}>
                                  {(tj!.thesis_breakers as string[]).map((b, i) => (
                                    <div key={i} style={{ fontSize:12, color:"#e05c4b", marginTop: i>0 ? 4 : 0 }}>⚠ {b}</div>
                                  ))}
                                </div>
                              </>
                            )}

                            {/* Signs to watch */}
                            {(tj?.monitoring_signals?.length ?? 0) > 0 && (
                              <>
                                <hr className="thesisRule" />
                                <div className="thesisLabel">Signs to Watch</div>
                                <div style={{ marginTop:8 }}>
                                  {(tj!.monitoring_signals as string[]).map((s, i) => (
                                    <div key={i} style={{ fontSize:12, color:"#7a9ab5", marginTop: i>0 ? 4 : 0 }}>✓ {s}</div>
                                  ))}
                                </div>
                              </>
                            )}

                            {/* History */}
                            {(stockPanelThesisHistory?.length ?? 0) > 1 && (
                              <>
                                <hr className="thesisRule" />
                                <div className="thesisLabel">View History</div>
                                <div style={{ marginTop:8 }}>
                                  {(stockPanelThesisHistory as ThesisResponse[]).map((h, i) => {
                                    const prev = (stockPanelThesisHistory as ThesisResponse[])[i + 1];
                                    const delta = prev?.conviction != null && h.conviction != null
                                      ? (h.conviction as number) - (prev.conviction as number) : null;
                                    return (
                                      <div key={i} style={{ display:"flex", gap:8, alignItems:"center", marginTop:6, fontSize:12 }}>
                                        <span style={{ color:"#6b7280" }}>v{h.version_number}</span>
                                        <span style={{ color: h.view==="BULL" ? "#4caf7d" : h.view==="BEAR" ? "#e05c4b" : "#6b7280" }}>{h.view}</span>
                                        {h.conviction != null && <span style={{ color:"#7a9ab5" }}>{h.conviction}%</span>}
                                        {delta != null && <span style={{ color: delta>=0 ? "#4caf7d" : "#e05c4b" }}>{delta>=0?"▲":"▼"}{Math.abs(delta)}</span>}
                                        <span style={{ color:"#4b5563", fontSize:11 }}>{h.created_at ? new Date(h.created_at).toLocaleDateString() : ""}</span>
                                      </div>
                                    );
                                  })}
                                </div>
                              </>
                            )}
                          </>
                        );
                      })()}

                      {/* ── Financial Health tab ── */}
                      {stockPanelTab === "health" && (() => {
                        const f = stockPanelForensic;
                        const ins = stockPanelInsider;
                        if (!f && !ins) return (
                          <div className="small" style={{ opacity:0.5, marginTop:24 }}>Loading financial health…</div>
                        );
                        const hasForensic = f && (f.piotroski_f != null || f.beneish_m != null || f.accruals_ratio != null);
                        const hasInsider = ins && (ins as any).net_buy_90d_usd != null;
                        if (!hasForensic && !hasInsider) return (
                          <div style={{ fontSize:12, color:"#4b5563", marginTop:24, lineHeight:1.7 }}>
                            Financial health data is not yet available for {stockPanelSymbol}. Forensic analysis runs automatically after the next scheduled scan.
                          </div>
                        );
                        const interpretation = f?.interpretation || "";
                        const verdictColor = interpretation.toLowerCase().includes("risk") ? "#e05c4b"
                          : interpretation.toLowerCase().includes("medium") ? "#e8b84b" : "#4caf7d";
                        const verdictLabel = interpretation.toLowerCase().includes("risk") ? "Financial Concerns"
                          : interpretation.toLowerCase().includes("medium") ? "Mixed Signals" : "Strong Financials";

                        const pioScore = f?.piotroski_f ?? null;
                        const pioCols = pioScore != null
                          ? (pioScore <= 2 ? "#e05c4b" : pioScore <= 5 ? "#e8b84b" : "#4caf7d") : "#374151";
                        const pioLabel = pioScore != null
                          ? (pioScore <= 2 ? "Deteriorating" : pioScore <= 5 ? "Stable" : "Improving") : "—";

                        const accruals = f?.accruals_ratio ?? null;
                        const accrualsOk = accruals != null && (accruals as number) < 0;

                        const netBuy = ins?.net_buy_90d_usd ?? null;
                        const netBuyFmt = netBuy != null
                          ? `${(netBuy as number) >= 0 ? "+" : ""}$${Math.abs(Math.round((netBuy as number) / 1000)).toLocaleString()}K`
                          : null;

                        return (
                          <>
                            {/* Overall verdict */}
                            {f && (
                              <div style={{ marginBottom:16 }}>
                                <span style={{ background:verdictColor+"22", color:verdictColor, borderRadius:8, padding:"6px 16px", fontWeight:700, fontSize:14 }}>
                                  {verdictLabel}
                                </span>
                              </div>
                            )}

                            {f && (
                              <>
                                <div className="thesisLabel">Accounting Quality</div>

                                {/* Earnings trustworthiness (Beneish) */}
                                <div style={{ background:"#1a2030", borderRadius:8, padding:12, marginTop:10, marginBottom:10 }}>
                                  <div style={{ fontSize:12, color:"#7a9ab5", marginBottom:6 }}>Are the reported earnings trustworthy?</div>
                                  {f.beneish_flag === true
                                    ? <span style={{ background:"rgba(224,92,75,0.15)", color:"#e05c4b", borderRadius:6, padding:"3px 10px", fontSize:12 }}>⚠ Possible earnings manipulation signal</span>
                                    : <span style={{ background:"rgba(76,175,125,0.15)", color:"#4caf7d", borderRadius:6, padding:"3px 10px", fontSize:12 }}>✓ No accounting red flags detected</span>
                                  }
                                  {f.beneish_m != null && (
                                    <div style={{ fontSize:11, color:"#4b5563", marginTop:6 }}>Score: {(f.beneish_m as number).toFixed(2)} (threshold: -1.78)</div>
                                  )}
                                </div>

                                {/* Financial strength (Piotroski) */}
                                {pioScore != null && (
                                  <div style={{ background:"#1a2030", borderRadius:8, padding:12, marginBottom:10 }}>
                                    <div style={{ fontSize:12, color:"#7a9ab5", marginBottom:8 }}>Is the business getting stronger or weaker?</div>
                                    <div style={{ display:"flex", gap:4, marginBottom:6 }}>
                                      {Array.from({length:9}, (_, i) => (
                                        <div key={i} style={{ width:20, height:20, borderRadius:4,
                                          background: i < (pioScore as number) ? pioCols : "#2a3444" }} />
                                      ))}
                                    </div>
                                    <div style={{ fontSize:12, color:pioCols }}>{pioScore}/9 checks passed — {pioLabel}</div>
                                  </div>
                                )}

                                {/* Accruals */}
                                {accruals != null && (
                                  <div style={{ background:"#1a2030", borderRadius:8, padding:12, marginBottom:16 }}>
                                    <div style={{ fontSize:12, color:"#7a9ab5", marginBottom:6 }}>Are earnings backed by real cash?</div>
                                    <span style={{ fontSize:12, color: accrualsOk ? "#4caf7d" : "#e8b84b" }}>
                                      {accrualsOk ? "✓ Earnings are well-supported by cash flow" : "⚠ Earnings may be ahead of actual cash generation"}
                                    </span>
                                    <div style={{ fontSize:11, color:"#4b5563", marginTop:4 }}>Accruals ratio: {(accruals as number).toFixed(3)}</div>
                                  </div>
                                )}
                              </>
                            )}

                            {/* Insider activity */}
                            <hr className="thesisRule" />
                            <div className="thesisLabel">What Insiders Are Doing</div>
                            <div style={{ fontSize:12, color:"#6b7280", marginTop:6, marginBottom:10, lineHeight:1.5 }}>
                              Company executives and directors must publicly disclose when they buy or sell their own stock.
                            </div>
                            {ins ? (
                              <>
                                {netBuyFmt && (
                                  <div style={{ fontSize:22, fontWeight:700, color: (netBuy as number) >= 0 ? "#4caf7d" : "#e05c4b", marginBottom:8 }}>
                                    {netBuyFmt} <span style={{ fontSize:13, fontWeight:400, color:"#7a9ab5" }}>net insider {(netBuy as number) >= 0 ? "buying" : "selling"} (90 days)</span>
                                  </div>
                                )}
                                {(ins.exec_buy_count != null || ins.exec_sell_count != null) && (
                                  <div style={{ fontSize:12, color:"#c8d8e8", marginBottom:4 }}>
                                    {ins.exec_buy_count ?? 0} executives bought / {ins.exec_sell_count ?? 0} sold shares in the past 90 days
                                  </div>
                                )}
                                {ins.director_buy_count != null && (ins.director_buy_count as number) > 0 && (
                                  <div style={{ fontSize:12, color:"#7a9ab5" }}>{ins.director_buy_count} board directors also bought</div>
                                )}
                              </>
                            ) : (
                              <div style={{ fontSize:12, color:"#4b5563" }}>No insider transaction data available for {stockPanelSymbol}</div>
                            )}
                          </>
                        );
                      })()}

                      {/* ── Upcoming Events tab ── */}
                      {stockPanelTab === "events" && (() => {
                        const preview = stockPanelEarningsPreview;
                        const cats = stockPanelCatalysts;
                        if (preview === null && cats === null) return (
                          <div className="small" style={{ opacity:0.5, marginTop:24 }}>Loading upcoming events…</div>
                        );
                        const pj = preview?.preview_json;
                        const eventTypeLabel = (t: string|null|undefined) => {
                          const map: Record<string,string> = {
                            earnings:"Earnings Report", product_launch:"Product Launch",
                            regulatory:"Regulatory Decision", conference:"Industry Conference",
                            analyst_day:"Company Investor Day",
                          };
                          return (t && map[t]) ? map[t] : (t || "Event");
                        };
                        const impactColor = (rel: string|null|undefined) => {
                          if (!rel) return "#374151";
                          const r = rel.toUpperCase();
                          if (r === "HIGH") return "#e05c4b";
                          if (r === "MEDIUM") return "#e8b84b";
                          if (r === "LOW") return "#6b7280";
                          return "#374151";
                        };
                        const impactLabel = (rel: string|null|undefined) => {
                          if (!rel) return null;
                          const r = rel.toUpperCase();
                          if (r === "HIGH") return "High Impact";
                          if (r === "MEDIUM") return "Medium Impact";
                          if (r === "LOW") return "Lower Impact";
                          return null;
                        };
                        return (
                          <>
                            {/* Next earnings card */}
                            {preview && (
                              <>
                                <div style={{ background:"#1a2030", borderRadius:10, padding:14, marginBottom:16 }}>
                                  <div style={{ fontSize:12, color:"#e8b84b", fontWeight:700, marginBottom:8 }}>📅 Next Earnings Report</div>
                                  <div style={{ display:"flex", gap:8, alignItems:"center", marginBottom:8, flexWrap:"wrap" }}>
                                    {preview.report_date && <span style={{ fontSize:13, color:"white", fontWeight:600 }}>{new Date(preview.report_date).toLocaleDateString("en-US", {month:"short", day:"numeric", year:"numeric"})}</span>}
                                    <span style={{ background:"rgba(76,175,125,0.15)", color:"#4caf7d", borderRadius:4, padding:"2px 8px", fontSize:11 }}>Confirmed</span>
                                  </div>
                                  {pj?.consensus_eps != null && (
                                    <div style={{ fontSize:12, color:"#7a9ab5", marginBottom:8 }}>Wall Street expects: <strong style={{ color:"#c8d8e8" }}>${(pj.consensus_eps as number).toFixed(2)} EPS</strong></div>
                                  )}
                                  {pj?.setup_narrative && (
                                    <div style={{ fontSize:12, color:"#c8d8e8", lineHeight:1.6, marginBottom:8 }}>{pj.setup_narrative}</div>
                                  )}
                                  {(pj?.key_metrics_to_watch?.length ?? 0) > 0 && (
                                    <>
                                      <div style={{ fontSize:11, color:"#7a9ab5", marginBottom:4 }}>Key things to watch for:</div>
                                      {(pj!.key_metrics_to_watch as string[]).map((m, i) => (
                                        <div key={i} style={{ fontSize:12, color:"#c8d8e8", marginTop:2 }}>□ {m}</div>
                                      ))}
                                    </>
                                  )}
                                </div>
                              </>
                            )}

                            {/* Upcoming catalysts */}
                            {cats && cats.length > 0 ? (
                              <>
                                <div className="thesisLabel">Upcoming Catalysts</div>
                                <div style={{ marginTop:8 }}>
                                  {cats.map((c, i) => {
                                    const rel = (c.thesis_relevance || "").toUpperCase();
                                    if (rel === "UNRELATED") return null;
                                    const col = impactColor(c.thesis_relevance);
                                    const imp = impactLabel(c.thesis_relevance);
                                    return (
                                      <div key={i} style={{ background:"#1a2030", borderRadius:8, padding:10, marginBottom:8 }}>
                                        <div style={{ display:"flex", gap:8, flexWrap:"wrap", alignItems:"center", marginBottom:6 }}>
                                          <span style={{ background:col+"22", color:col, borderRadius:4, padding:"2px 8px", fontSize:11, fontWeight:600 }}>
                                            {eventTypeLabel(c.event_type)}
                                          </span>
                                          {c.expected_date && <span style={{ fontSize:11, color:"#7a9ab5" }}>{new Date(c.expected_date).toLocaleDateString("en-US", {month:"short", day:"numeric"})}</span>}
                                          <span style={{ fontSize:11, color:"#4b5563" }}>{c.date_confidence === "confirmed" ? "(confirmed)" : "(estimated)"}</span>
                                          {imp && <span style={{ fontSize:11, color:col }}>{imp}</span>}
                                        </div>
                                        {c.description && <div style={{ fontSize:12, color:"#c8d8e8", lineHeight:1.5 }}>{c.description}</div>}
                                      </div>
                                    );
                                  })}
                                </div>
                              </>
                            ) : cats && cats.length === 0 && (
                              <div style={{ fontSize:12, color:"#4b5563", marginTop:16 }}>
                                No upcoming events tracked for {stockPanelSymbol}. Keep this stock in your watchlist to enable event tracking.
                              </div>
                            )}
                          </>
                        );
                      })()}

                      {/* ── Company Intel tab ── */}
                      {stockPanelTab === "intel" && (() => {
                        const entries = stockPanelKnowledge;
                        if (!entries) return (
                          <div className="small" style={{ opacity:0.5, marginTop:24 }}>Loading company intel…</div>
                        );
                        if (entries.length === 0) return (
                          <div style={{ fontSize:12, color:"#4b5563", marginTop:24, lineHeight:1.7 }}>
                            No company intelligence yet for {stockPanelSymbol}. This fills in automatically as the system researches the company over time.
                          </div>
                        );
                        const sectionLabels: Record<string,string> = {
                          mgmt_track_record: "Management Track Record",
                          earnings_pattern: "Earnings History Patterns",
                          guidance_accuracy: "How Reliable Is Their Guidance?",
                          competitive_position: "Competitive Position",
                          capital_allocation: "How They Use Their Cash",
                          key_risk: "Key Risks to Watch",
                          industry_dynamic: "Industry Trends",
                        };
                        const confLabel = (c: number|null|undefined) => {
                          if (c == null) return null;
                          if ((c as number) >= 0.7) return { label:"High", color:"#4caf7d" };
                          if ((c as number) >= 0.4) return { label:"Med", color:"#e8b84b" };
                          return { label:"Low", color:"#6b7280" };
                        };
                        // Group by type
                        const grouped: Record<string, KnowledgeEntry[]> = {};
                        for (const e of entries) {
                          if (!grouped[e.knowledge_type]) grouped[e.knowledge_type] = [];
                          grouped[e.knowledge_type].push(e);
                        }
                        return (
                          <>
                            <div style={{ fontSize:12, color:"#6b7280", marginBottom:16, lineHeight:1.5 }}>
                              These insights are built up over multiple research runs. They improve as the system follows this company longer.
                            </div>
                            {Object.keys(sectionLabels).map((type) => {
                              const items = grouped[type];
                              if (!items || items.length === 0) return null;
                              return (
                                <div key={type} style={{ marginBottom:16 }}>
                                  <div className="thesisLabel">{sectionLabels[type]}</div>
                                  {items.map((e, i) => {
                                    const conf = confLabel(e.confidence);
                                    return (
                                      <div key={i} style={{ background:"#1a2030", borderRadius:8, padding:10, marginTop:8 }}>
                                        <div style={{ fontSize:12, color:"#c8d8e8", lineHeight:1.6 }}>{e.content}</div>
                                        <div style={{ display:"flex", gap:8, marginTop:6, alignItems:"center" }}>
                                          {conf && <span style={{ background:conf.color+"22", color:conf.color, borderRadius:4, padding:"1px 8px", fontSize:11 }}>{conf.label} confidence</span>}
                                          {e.updated_at && <span style={{ fontSize:11, color:"#4b5563" }}>Updated {new Date(e.updated_at).toLocaleDateString()}</span>}
                                        </div>
                                      </div>
                                    );
                                  })}
                                </div>
                              );
                            })}
                          </>
                        );
                      })()}

                    </div>
                  </div>
                </>
              );
            })()}
          </div>
        </div>
      )}

      {showCsvModal && (
        <CsvUploadModal
          busy={portfolioUploadBusy}
          onUpload={uploadPortfolioFile}
          onClose={() => setShowCsvModal(false)}
        />
      )}

      <footer style={{ textAlign: "center", padding: "20px 0 12px", fontSize: 12, color: "#475569" }}>
        <a href="/privacy" style={{ color: "#475569", textDecoration: "none" }} target="_blank" rel="noopener noreferrer">
          Privacy Policy
        </a>
      </footer>
    </div>
  );
}

export default function Page() {
  return (
    <Suspense>
      <PageContent />
    </Suspense>
  );
}
