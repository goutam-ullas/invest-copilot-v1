"use client";

import { type CSSProperties, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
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
  portfolioListLots,
  portfolioAddLot,
  portfolioDeleteLot,
  portfolioChat,
  brokerConnections as fetchBrokerConnections,
  plaidCreateLinkToken,
  plaidExchangeToken,
  schwabGetAuthUrl,
  syncBrokerConnection,
  deleteBrokerConnection,
} from "@/lib/client";
import { supabase } from "@/lib/supabase";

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
  BrokerConnection,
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
import { usePlaidLink } from "react-plaid-link";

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
  if (v == null) return "unknown";
  if (typeof v === "string") return v;
  if (typeof v === "object") {
    const label = String(v.label || "unknown");
    const conf = Number(v.confidence);
    if (Number.isFinite(conf)) return `${label} (${Math.round(conf * 100)}%)`;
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
  };
  return map[k] || k.replace(/_/g, " ");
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

type UseCaseTab = "portfolio" | "ideas";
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

export default function Page() {
  const router = useRouter();
  const TOP_IDEA_COUNT = 8;
  const ANALYST_AGENT_SESSION_KEY = "onyx_analyst_agent_session_id";
  const LEFT_RAIL_WIDTH_KEY = "onyx_left_rail_width";
  const ADVANCED_UI_KEY = "onyx_show_advanced_ui";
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
  const [portfolioWindow, setPortfolioWindow] = useState<PortfolioMetricsResponse["window"]>("year");
  const [portfolioFocus, setPortfolioFocus] = useState<"allocation" | "gainers" | "losers" | "risk">("allocation");
  const [portfolioTopN, setPortfolioTopN] = useState(8);
  const [portfolioExplainMode, setPortfolioExplainMode] = useState<"simple" | "advanced">("simple");
  const [portfolioUploadBusy, setPortfolioUploadBusy] = useState(false);
  const [portfolioUploadMsg, setPortfolioUploadMsg] = useState<string | null>(null);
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

  // Broker connections
  const [connectedBrokers, setConnectedBrokers] = useState<BrokerConnection[]>([]);
  const [brokerBusy, setBrokerBusy] = useState(false);
  const [brokerMsg, setBrokerMsg] = useState<string | null>(null);
  const [plaidLinkToken, setPlaidLinkToken] = useState<string | null>(null);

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
  const [showAdvancedUi, setShowAdvancedUi] = useState(false);
  const [useCaseTab, setUseCaseTab] = useState<UseCaseTab>("portfolio");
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

  // Broker: Plaid Link hook (opens Plaid widget when plaidLinkToken is set)
  const { open: openPlaidLink, ready: plaidLinkReady } = usePlaidLink({
    token: plaidLinkToken ?? "",
    onSuccess: async (publicToken, metadata) => {
      setBrokerBusy(true);
      setBrokerMsg(null);
      try {
        const res = await plaidExchangeToken(publicToken, metadata as Record<string, any>);
        setBrokerMsg(`Connected ${res.connections_created} account${res.connections_created !== 1 ? "s" : ""} via Plaid.`);
        await refreshBrokerConnections();
        await refreshPortfolioData(portfolioWindow, portfolioAccountId);
      } catch (e: any) {
        setBrokerMsg(`Plaid error: ${e?.message || "unknown"}`);
      } finally {
        setBrokerBusy(false);
        setPlaidLinkToken(null);
      }
    },
    onExit: () => {
      setPlaidLinkToken(null);
      setBrokerBusy(false);
    },
  });

  useEffect(() => {
    if (plaidLinkToken && plaidLinkReady) openPlaidLink();
  }, [plaidLinkToken, plaidLinkReady, openPlaidLink]);

  async function refreshBrokerConnections() {
    try {
      const res = await fetchBrokerConnections();
      setConnectedBrokers(res.connections ?? []);
    } catch {
      // ignore — broker feature may not be enabled
    }
  }

  async function handlePlaidConnect() {
    setBrokerBusy(true);
    setBrokerMsg(null);
    try {
      const { link_token } = await plaidCreateLinkToken();
      setPlaidLinkToken(link_token);
    } catch (e: any) {
      setBrokerMsg(`Failed to start Plaid connection: ${e?.message || "unknown"}`);
      setBrokerBusy(false);
    }
  }

  async function handleSchwabConnect() {
    setBrokerBusy(true);
    setBrokerMsg(null);
    try {
      const { auth_url } = await schwabGetAuthUrl();
      window.location.href = auth_url;
    } catch (e: any) {
      setBrokerMsg(`Failed to start Schwab connection: ${e?.message || "unknown"}`);
      setBrokerBusy(false);
    }
  }

  async function handleSyncBroker(id: string) {
    setBrokerBusy(true);
    setBrokerMsg(null);
    try {
      const res = await syncBrokerConnection(id);
      setBrokerMsg(`Synced: ${res.positions_synced} positions, ${res.lots_inserted} new lots.`);
      await Promise.all([
        refreshBrokerConnections(),
        refreshPortfolioData(portfolioWindow, portfolioAccountId),
      ]);
    } catch (e: any) {
      setBrokerMsg(`Sync failed: ${e?.message || "unknown"}`);
    } finally {
      setBrokerBusy(false);
    }
  }

  async function handleDeleteBroker(id: string) {
    setBrokerBusy(true);
    setBrokerMsg(null);
    try {
      await deleteBrokerConnection(id);
      await refreshBrokerConnections();
      setBrokerMsg("Broker connection removed.");
    } catch (e: any) {
      setBrokerMsg(`Error: ${e?.message || "unknown"}`);
    } finally {
      setBrokerBusy(false);
    }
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
      const raw = window.localStorage.getItem(ADVANCED_UI_KEY);
      setShowAdvancedUi(raw === "1");
    } catch {
      setShowAdvancedUi(false);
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
    try {
      window.localStorage.setItem(ADVANCED_UI_KEY, showAdvancedUi ? "1" : "0");
    } catch {
      // ignore local storage access errors
    }
  }, [showAdvancedUi]);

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
    refreshPortfolioData("year", portfolioAccountId);
    refreshPortfolioLots(portfolioAccountId);
    refreshBrokerConnections();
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

    setUseCaseTab("portfolio");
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
          if (chatResp.metric_focus && chatResp.metric_focus !== "general") {
            setPortfolioChatFocus(chatResp.metric_focus);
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

        const runResp = await runAnalystAgent(sid, {
          artifactId: artifactId || null,
          region: workspaceRegion,
        });
        const msg = `I updated your research plan and started a fresh analysis. Current approach: ${agentApproachSummary(nextMethodology)}.`;
        setCopilotLog((prev) => [...prev, { role: "assistant", text: msg, methodChips: methodChips.length ? methodChips : undefined }]);
        void refreshAnalyst(20, workspaceRegion);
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

  async function onSignOut() {
    try {
      await supabase.auth.signOut();
    } finally {
      setAuthUserEmail(null);
      router.replace("/login");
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

  const uiMode: "simple" | "advanced" = showAdvancedUi ? "advanced" : "simple";
  const isSimpleMode = uiMode === "simple";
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
      <div className="topBar">
        <div className="topBrand">
          <h1 className="brandTitle">Onyx</h1>
        </div>
        <div className="topControls">
          <div className="quickLookupGroup">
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
              placeholder="Lookup ticker or company"
            />
            <datalist id="quick-lookup-list">
              {lookupCandidates.slice(0, 300).map((c) => (
                <option key={c.symbol} value={c.symbol}>
                  {c.name ? `${c.symbol} — ${c.name}` : c.symbol}
                </option>
              ))}
            </datalist>
            <button className="btn btnTopSubtle" onClick={() => void runQuickLookup()} disabled={quickLookupBusy}>
              {quickLookupBusy ? "Searching..." : "Open"}
            </button>
          </div>
          <select
            className="input inlineRegionSelect"
            value={workspaceRegion}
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

          <button
            type="button"
            className={`advancedToggle ${showAdvancedUi ? "advancedToggleOn" : ""}`}
            role="switch"
            aria-checked={showAdvancedUi}
            onClick={() => setShowAdvancedUi((prev) => !prev)}
          >
            <span className="advancedToggleLabel">Advanced</span>
            <span className="advancedToggleTrack" aria-hidden="true">
              <span className="advancedToggleThumb" />
            </span>
          </button>
          <div className="topAccount">
            <span className="accountEmail" title={authUserEmail || ""}>
              {authUserEmail || "Signed in"}
            </span>
            <button className="btn btnTopSubtle" onClick={() => void onSignOut()}>
              Sign out
            </button>
          </div>
        </div>
      </div>
      {quickLookupErr ? (
        <div className="small" style={{ color: "#a1351d", marginTop: -4, marginBottom: 8 }}>
          {quickLookupErr}
        </div>
      ) : null}
      <div
        ref={studioGridRef}
        className={`studioGrid ${isResizingPanels ? "isResizing" : ""}`}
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
                {isSimpleMode
                  ? 'Try: "I want long-term growth with lower risk. What should I do first?"'
                  : 'Try: "Show high-conviction ideas with valuation upside and downside controls."'}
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
                    ? 'Ask about your portfolio (e.g. "What\'s my Sharpe ratio?", "Show my biggest drawdown", "Explain my returns")'
                    : isSimpleMode
                      ? 'Ask in plain language (e.g. "Is this too risky for me?")'
                      : 'Ask with metrics (e.g. "Compare upside, conviction, and risk")'
                }
              />
              <button className="btn btnPrimary chatSendBtn" onClick={() => submitAdvisorPrompt()} disabled={advisorBusy}>
                {advisorBusy ? "Planning..." : "Send"}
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
          <div className="rowBetween" style={{ alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <div className="useCaseTabs">
              <button
                className={`useCaseTabButton ${useCaseTab === "portfolio" ? "useCaseTabButtonActive" : ""}`}
                onClick={() => setUseCaseTab("portfolio")}
              >
                Portfolio
              </button>
              <button
                className={`useCaseTabButton ${useCaseTab === "ideas" ? "useCaseTabButtonActive" : ""}`}
                onClick={() => setUseCaseTab("ideas")}
              >
                Ideas
              </button>
            </div>
            {useCaseTab === "ideas" ? (
              <div className="row" style={{ alignItems: "center", justifyContent: "flex-end", gap: 14, flexWrap: "wrap" }}>
                <StatusRadio tone={goalsSavedTone} label="Goals" detail={goalsSavedDetail} />
                <StatusRadio tone={ideasFreshTone} label="Ideas" detail={ideasFreshDetail} />
              </div>
            ) : (
              <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                <span className="pillStatus">Account {portfolioAccountId}</span>
                <span className="pillStatus">Window {portfolioWindow}</span>
                <span className="pillStatus">
                  {portfolioRows.length} {portfolioRows.length === 1 ? "holding" : "holdings"}
                </span>
              </div>
            )}
          </div>

          {useCaseTab === "portfolio" ? (
            <>
              {/* ── Section A: Summary + upload controls ── */}
              <section className="card">
                <div className="rowBetween" style={{ gap: 10, flexWrap: "wrap" }}>
                  <h3 className="sectionTitleMain panelTitle">Portfolio performance</h3>
                  <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                    {(["month", "year", "3y", "5y", "all"] as const).map((w) => (
                      <button
                        key={w}
                        className={`btn ${portfolioWindow === w ? "btnPrimary" : ""}`}
                        style={{ minWidth: 38 }}
                        onClick={() => {
                          setPortfolioWindow(w);
                          void refreshPortfolioData(w, portfolioAccountId);
                        }}
                      >
                        {w === "month" ? "1m" : w === "year" ? "1y" : w}
                      </button>
                    ))}
                    <button className="btn" onClick={() => void refreshPortfolioData(portfolioWindow, portfolioAccountId)} disabled={pLoading || portfolioRowsLoading || portfolioPerfLoading}>
                      {pLoading || portfolioRowsLoading || portfolioPerfLoading ? "Loading..." : "Refresh"}
                    </button>
                  </div>
                </div>

                {/* Broker connect section */}
                <div className="brokerSection">
                  <div className="brokerConnectRow">
                    <button
                      className="btn btnPrimary"
                      onClick={handlePlaidConnect}
                      disabled={brokerBusy}
                    >
                      Connect via Plaid
                    </button>
                    <span className="small" style={{ color: "#8a8fa8" }}>
                      IBKR, Fidelity, Vanguard, E*Trade + more
                    </span>
                    <button
                      className="btn"
                      onClick={handleSchwabConnect}
                      disabled={brokerBusy}
                      style={{ marginLeft: "auto" }}
                    >
                      Connect Schwab
                    </button>
                    <span className="small" style={{ color: "#8a8fa8" }}>
                      Direct Schwab OAuth
                    </span>
                  </div>

                  {connectedBrokers.length > 0 && (
                    <div className="brokerConnectedList">
                      {connectedBrokers.map((bc) => (
                        <div key={bc.connection_id} className="brokerConnectedRow">
                          <span className="brokerConnectedName">
                            {bc.display_name || bc.plaid_institution_name || bc.account_id}
                          </span>
                          <span className="small" style={{ color: "#8a8fa8", textTransform: "capitalize" }}>
                            {bc.broker}
                          </span>
                          <span
                            className="brokerStatusDot"
                            style={{
                              background:
                                bc.status === "active" ? "#6ac68e"
                                : bc.status === "error" ? "#e05c5c"
                                : "#8a8fa8",
                            }}
                          />
                          <span className="small" style={{ color: "#8a8fa8" }}>
                            {bc.status === "error" && bc.last_error
                              ? bc.last_error.slice(0, 40)
                              : bc.last_sync_at
                                ? new Date(bc.last_sync_at).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })
                                : "never synced"}
                          </span>
                          <button
                            className="btn"
                            onClick={() => void handleSyncBroker(bc.connection_id)}
                            disabled={brokerBusy}
                            style={{ padding: "2px 8px", fontSize: "0.78rem" }}
                          >
                            Sync
                          </button>
                          <button
                            className="btn"
                            onClick={() => void handleDeleteBroker(bc.connection_id)}
                            disabled={brokerBusy}
                            style={{ padding: "2px 8px", fontSize: "0.78rem", color: "#e05c5c" }}
                          >
                            ✕
                          </button>
                        </div>
                      ))}
                    </div>
                  )}

                  {brokerMsg && (
                    <div className="small" style={{ marginTop: 6, color: brokerMsg.startsWith("Sync failed") || brokerMsg.startsWith("Failed") || brokerMsg.startsWith("Error") ? "#e05c5c" : "#6ac68e" }}>
                      {brokerMsg}
                    </div>
                  )}
                </div>

                <div className="portfolioActionsRow">
                  <div className="portfolioAccountGroup">
                    <input
                      className="input"
                      value={portfolioAccountId}
                      onChange={(e) => setPortfolioAccountId(e.target.value.toUpperCase())}
                      placeholder="Account"
                    />
                    <button className="btn" onClick={() => void refreshPortfolioData(portfolioWindow, portfolioAccountId)}>
                      Load
                    </button>
                  </div>
                  <div className="portfolioActionButtons">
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
                    <button className="btn btnPrimary" onClick={() => portfolioFileInputRef.current?.click()} disabled={portfolioUploadBusy}>
                      {portfolioUploadBusy ? "Uploading..." : "Upload CSV"}
                    </button>
                    <button className="btn" onClick={downloadCurrentPortfolioCsv}>Export</button>
                    <button className="btn" onClick={downloadPortfolioTemplate} title="Positions snapshot: symbol, qty, avg_cost, currency">Positions template</button>
                    <button className="btn" onClick={downloadTransactionTemplate} title="Transaction history: symbol, action, qty, price, trade_date, notes">Transactions template</button>
                  </div>
                </div>

                {portfolioUploadMsg ? <div className="small" style={{ marginTop: 8, color: "#6ac68e" }}>{portfolioUploadMsg}</div> : null}
                {pErr ? <div className="small" style={{ marginTop: 8, color: "#a1351d" }}>{pErr}</div> : null}
                {portfolioRowsErr ? <div className="small" style={{ marginTop: 8, color: "#a1351d" }}>{portfolioRowsErr}</div> : null}
                {portfolioDownloadErr ? <div className="small" style={{ marginTop: 8, color: "#a1351d" }}>{portfolioDownloadErr}</div> : null}

                {/* Primary stats */}
                <div className="portfolioStatsGrid">
                  <div className="portfolioStatCard">
                    <div className="small">Total value</div>
                    <div className="portfolioStatValue">${fmtMoney(portfolioValue, 0)}</div>
                  </div>
                  <div className="portfolioStatCard">
                    <div className="small">Cost basis</div>
                    <div className="portfolioStatValue">
                      {portfolioCostBasisComplete ? `$${fmtMoney(portfolioCost, 0)}` : "Missing"}
                    </div>
                  </div>
                  <div className="portfolioStatCard">
                    <div className="small">Gain / loss</div>
                    <div className={`portfolioStatValue ${typeof portfolioPnL === "number" ? (portfolioPnL >= 0 ? "portfolioPositive" : "portfolioNegative") : ""}`}>
                      {typeof portfolioPnL === "number" ? `${portfolioPnL >= 0 ? "+" : ""}$${fmtMoney(portfolioPnL, 0)}` : "—"}
                    </div>
                  </div>
                  <div className="portfolioStatCard">
                    <div className="small">Simple return</div>
                    <div className={`portfolioStatValue ${typeof portfolioPnL === "number" ? (portfolioPnL >= 0 ? "portfolioPositive" : "portfolioNegative") : ""}`}>
                      {portfolioPnLPct != null ? fmtPct(portfolioPnLPct, 1) : "—"}
                    </div>
                  </div>
                  {/* Risk metrics from performance engine */}
                  <div className={`portfolioStatCard ${portfolioChatFocus === "annualized_return" ? "portfolioStatCardHighlight" : ""}`}>
                    <div className="small">Ann. return</div>
                    <div className={`portfolioStatValue ${portfolioPerf?.metrics?.annualized_return != null ? (portfolioPerf.metrics.annualized_return >= 0 ? "portfolioPositive" : "portfolioNegative") : ""}`}>
                      {portfolioPerf?.metrics?.annualized_return != null ? fmtPct(portfolioPerf.metrics.annualized_return, 1) : portfolioPerfLoading ? "…" : "—"}
                    </div>
                  </div>
                  <div className={`portfolioStatCard ${portfolioChatFocus === "sharpe_ratio" ? "portfolioStatCardHighlight" : ""}`}>
                    <div className="small" title="Sharpe ratio: excess return per unit of risk. &gt;1 is good, &gt;2 is excellent.">Sharpe ratio ⓘ</div>
                    <div className={`portfolioStatValue ${portfolioPerf?.metrics?.sharpe_ratio != null ? (portfolioPerf.metrics.sharpe_ratio > 1 ? "portfolioPositive" : portfolioPerf.metrics.sharpe_ratio < 0 ? "portfolioNegative" : "") : ""}`}>
                      {portfolioPerf?.metrics?.sharpe_ratio != null ? portfolioPerf.metrics.sharpe_ratio.toFixed(2) : portfolioPerfLoading ? "…" : "—"}
                    </div>
                  </div>
                  <div className={`portfolioStatCard ${portfolioChatFocus === "max_drawdown" ? "portfolioStatCardHighlight" : ""}`}>
                    <div className="small" title="Max drawdown: largest peak-to-trough decline. Lower is better.">Max drawdown ⓘ</div>
                    <div className={`portfolioStatValue ${portfolioPerf?.metrics?.max_drawdown != null ? (portfolioPerf.metrics.max_drawdown > -0.1 ? "portfolioPositive" : "portfolioNegative") : ""}`}>
                      {portfolioPerf?.metrics?.max_drawdown != null ? fmtPct(portfolioPerf.metrics.max_drawdown, 1) : portfolioPerfLoading ? "…" : "—"}
                    </div>
                  </div>
                  <div className={`portfolioStatCard ${portfolioChatFocus === "volatility" ? "portfolioStatCardHighlight" : ""}`}>
                    <div className="small" title="Annualized volatility: standard deviation of daily returns × √252.">Volatility ⓘ</div>
                    <div className="portfolioStatValue">
                      {portfolioPerf?.metrics?.volatility != null ? fmtPct(portfolioPerf.metrics.volatility, 1) : portfolioPerfLoading ? "…" : "—"}
                    </div>
                  </div>
                  <div className={`portfolioStatCard ${portfolioChatFocus === "beta" ? "portfolioStatCardHighlight" : ""}`}>
                    <div className="small" title={`Beta vs ${portfolioPerf?.benchmark_symbols_found?.[0] ?? selectedBenchmarks[0] ?? "benchmark"}: 1.0 = market, >1 = more volatile, <1 = more defensive.`}>Beta vs {portfolioPerf?.benchmark_symbols_found?.[0] ?? selectedBenchmarks[0] ?? "—"} ⓘ</div>
                    <div className="portfolioStatValue">
                      {portfolioPerf?.metrics?.beta != null ? portfolioPerf.metrics.beta.toFixed(2) : portfolioPerfLoading ? "…" : "—"}
                    </div>
                  </div>
                  <div className={`portfolioStatCard ${portfolioChatFocus === "alpha" ? "portfolioStatCardHighlight" : ""}`}>
                    <div className="small" title={`Alpha vs ${portfolioPerf?.benchmark_symbols_found?.[0] ?? selectedBenchmarks[0] ?? "benchmark"}: return above what beta predicts. Positive = outperforming.`}>Alpha vs {portfolioPerf?.benchmark_symbols_found?.[0] ?? selectedBenchmarks[0] ?? "—"} ⓘ</div>
                    <div className={`portfolioStatValue ${portfolioPerf?.metrics?.alpha != null ? (portfolioPerf.metrics.alpha >= 0 ? "portfolioPositive" : "portfolioNegative") : ""}`}>
                      {portfolioPerf?.metrics?.alpha != null ? fmtPct(portfolioPerf.metrics.alpha, 1) : portfolioPerfLoading ? "…" : "—"}
                    </div>
                  </div>
                </div>

                {!portfolioCostBasisComplete && portfolioCostBasisTotalCount > 0 ? (
                  <div className="small" style={{ marginTop: 8, color: "#f6c874" }}>
                    Cost basis known for {portfolioCostBasisKnownCount}/{portfolioCostBasisTotalCount} holdings. Add avg_cost to unlock P&amp;L.
                  </div>
                ) : null}
              </section>

              {/* ── Section B: Performance chart ── */}
              <section className="card">
                <div className="rowBetween" style={{ gap: 10, flexWrap: "wrap", marginBottom: 16 }}>
                  <h3 className="sectionTitleMain panelTitle">Performance vs benchmark</h3>
                  <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
                    {BENCHMARK_OPTIONS.map(({ symbol, label, color }) => {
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
                    <ResponsiveContainer width="100%" height={260}>
                      <LineChart
                        data={portfolioPerf.dates.map((d, i) => {
                          const point: Record<string, number | string> = {
                            date: d.slice(0, 7),
                            Portfolio: +(portfolioPerf.portfolio_return_series[i] * 100).toFixed(2),
                          };
                          for (const sym of portfolioPerf.benchmark_symbols_found) {
                            const s = portfolioPerf.benchmarks?.[sym];
                            if (s) point[sym] = +((s[i] ?? 0) * 100).toFixed(2);
                          }
                          return point;
                        })}
                        margin={{ top: 4, right: 16, bottom: 4, left: 0 }}
                      >
                        <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.06)" />
                        <XAxis dataKey="date" tick={{ fontSize: 11, fill: "rgba(200,220,255,0.55)" }} tickLine={false} />
                        <YAxis
                          tickFormatter={(v) => `${v > 0 ? "+" : ""}${v.toFixed(1)}%`}
                          tick={{ fontSize: 11, fill: "rgba(200,220,255,0.55)" }}
                          tickLine={false}
                          axisLine={false}
                          width={52}
                        />
                        <RechartsTooltip
                          formatter={(value: number, name: string) => [`${value > 0 ? "+" : ""}${value.toFixed(2)}%`, name]}
                          contentStyle={{ background: "#1a2a3a", border: "1px solid rgba(62,95,122,0.5)", borderRadius: 8, fontSize: 12 }}
                          labelStyle={{ color: "rgba(200,220,255,0.7)", marginBottom: 4 }}
                        />
                        <Legend wrapperStyle={{ fontSize: 12, paddingTop: 8 }} />
                        <Line type="monotone" dataKey="Portfolio" stroke="#22c55e" strokeWidth={2} dot={false} activeDot={{ r: 4 }} />
                        {portfolioPerf.benchmark_symbols_found.map((sym) => {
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

              {/* ── Section C: Holdings breakdown ── */}
              <section className="card">
                <div className="rowBetween" style={{ gap: 10, flexWrap: "wrap" }}>
                  <h3 className="sectionTitleMain panelTitle">Holdings</h3>
                  <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                    <select
                      className="input"
                      style={{ width: 150 }}
                      value={portfolioFocus}
                      onChange={(e) => setPortfolioFocus(e.target.value as "allocation" | "gainers" | "losers" | "risk")}
                    >
                      <option value="allocation">By allocation</option>
                      <option value="gainers">Top gainers</option>
                      <option value="losers">Top losers</option>
                      <option value="risk">Concentration risk</option>
                    </select>
                    <select
                      className="input"
                      style={{ width: 100 }}
                      value={String(portfolioTopN)}
                      onChange={(e) => setPortfolioTopN(Math.max(3, Math.min(20, Number(e.target.value) || 8)))}
                    >
                      {[5, 8, 10, 12, 15].map((n) => (
                        <option key={`topn-${n}`} value={n}>Top {n}</option>
                      ))}
                    </select>
                  </div>
                </div>

                {portfolioRowsLoading ? <div className="small" style={{ marginTop: 10, opacity: 0.6 }}>Loading holdings…</div> : null}
                {!portfolioRowsLoading && !portfolioVisibleRows.length ? (
                  <div className="small" style={{ marginTop: 10, opacity: 0.6 }}>
                    No holdings yet. Upload a CSV to view portfolio analysis.
                  </div>
                ) : null}
                <div className="portfolioBars">
                  {portfolioVisibleRows.map((row) => {
                    const weight = portfolioValue > 0 ? Number(row.currentValue || 0) / portfolioValue : 0;
                    const barWidth = Math.max(4, Math.min(100, Math.round(weight * 100)));
                    const isGainer = row.hasCostBasis && (row.pnl ?? 0) >= 0;
                    return (
                      <div key={`portfolio-row-${row.symbol}`} className="portfolioBarRow">
                        <div className="portfolioBarMeta">
                          <span className="portfolioTicker">{row.symbol}</span>
                          <span className="small">
                            {fmtPct(weight, 1)}
                            {portfolioFocus !== "allocation" && portfolioFocus !== "risk" && row.hasCostBasis
                              ? ` · ${isGainer ? "+" : ""}${fmtPct(row.pnlPct, 1)}`
                              : ` · $${fmtMoney(row.currentValue, 0)}`}
                          </span>
                        </div>
                        <div className="portfolioBarTrack">
                          <div
                            className="portfolioBarFill"
                            style={{
                              width: `${barWidth}%`,
                              background: row.hasCostBasis
                                ? isGainer ? "rgba(34,197,94,0.7)" : "rgba(239,68,68,0.7)"
                                : undefined,
                            }}
                          />
                        </div>
                        <div className="small portfolioBarDetails">
                          {fmtNum(row.qty, 2)} shares · Cost {row.hasCostBasis ? `$${fmtMoney(row.costValue, 0)}` : "missing"} · P/L{" "}
                          {row.hasCostBasis
                            ? `${(row.pnl ?? 0) >= 0 ? "+" : ""}$${fmtMoney(row.pnl, 0)} (${fmtPct(row.pnlPct, 1)})`
                            : "—"}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </section>

              {/* ── Section D: Transaction lots ── */}
              <section className="card">
                <div className="rowBetween" style={{ gap: 10, flexWrap: "wrap" }}>
                  <h3 className="sectionTitleMain panelTitle">Transactions</h3>
                  <div className="row" style={{ gap: 8 }}>
                    <button className="btn" onClick={() => setShowLotHistory((v) => !v)}>
                      {showLotHistory ? "Hide history" : `History (${portfolioLots.length})`}
                    </button>
                    <button className="btn btnPrimary" onClick={() => setShowAddLot((v) => !v)}>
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
            </>
          ) : null}

          {useCaseTab === "ideas" ? (
            <>
              <section className="card">
                <div className="rowBetween">
                  <h3 className="sectionTitleMain panelTitle">Set your goals</h3>
                  <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                    <button className="btn" onClick={() => refreshUserStrategy(workspaceRegion)} disabled={strategySaving || strategyRunBusy}>
                      Refresh
                    </button>
                    <button className="btn" onClick={saveUserStrategy} disabled={strategySaving || strategyRunBusy}>
                      {strategySaving ? "Saving..." : "Save plan"}
                    </button>
                    <button className="btn btnPrimary" onClick={runUserRecommendationFactory} disabled={strategyRunBusy || strategySaving}>
                      {strategyRunBusy ? "Generating..." : "Generate ideas"}
                    </button>
                  </div>
                </div>
                {strategyErr ? <div className="small" style={{ marginTop: 8, color: "#a1351d" }}>{strategyErr}</div> : null}
                <div className="paramBlock">
                  <div style={{ marginTop: 8 }}>
                    <label className="small">Goal</label>
                    <input className="input" value={ipsObjective} onChange={(e) => setIpsObjective(e.target.value)} />
                  </div>
                  <div className="row" style={{ marginTop: 8, gap: 8 }}>
                    <div style={{ flex: 1 }}>
                      <label className="small">Risk profile</label>
                      <select className="input" value={ipsRiskProfile} onChange={(e) => setIpsRiskProfile(e.target.value)}>
                        <option value="conservative">Conservative</option>
                        <option value="moderate">Moderate</option>
                        <option value="aggressive">Aggressive</option>
                      </select>
                    </div>
                    <div style={{ width: 140 }}>
                      <label className="small">Horizon (years)</label>
                      <input
                        className="input"
                        type="number"
                        min={1}
                        max={40}
                        value={ipsHorizonYears}
                        onChange={(e) => setIpsHorizonYears(Math.max(1, Math.min(40, Number(e.target.value) || 1)))}
                      />
                    </div>
                  </div>
                </div>
              </section>

              <section className="card">
                <div className="rowBetween">
                  <h3 className="sectionTitleMain panelTitle">Top picks for your plan</h3>
                  <button className="btn" onClick={() => refreshUserRecommendations(workspaceRegion)} disabled={uRecLoading || strategyRunBusy}>
                    {uRecLoading ? "Refreshing..." : "Refresh ideas"}
                  </button>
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
                      <article key={`idea-card-${rec.recommendation_id || rec.symbol}`} className="actionCard">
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
                          {!isSimpleMode ? <span className="pillStatus">Fit {fmtNum(cand?.fit_score ?? null, 1)}</span> : null}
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
                          <button className="btn" onClick={() => openResearch(sym)}>Open research</button>
                          <button className="btn btnPrimary" onClick={() => sendRecFeedback(rec, "agree")}>Agree</button>
                          <button className="btn" onClick={() => sendRecFeedback(rec, "disagree")}>Disagree</button>
                        </div>
                      </article>
                    );
                  })}
                </div>
                {!personalizedRecommendations.length && !uRecLoading ? (
                  <div className="small" style={{ marginTop: 10 }}>
                    Save your plan and run ideas to generate personalized picks.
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
            </>
          ) : null}
        </main>
      </div>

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
                const signalEntries =
                  signals && typeof signals === "object"
                    ? Object.entries(signals).filter(([k]) => !k.startsWith("_")).slice(0, 8)
                    : [];
                const valuationInputs = (checklist?.valuation || {}) as Record<string, any>;
                const valuationMethods = Array.isArray(targetRange?.methods) ? targetRange.methods : [];
                const valuationReason = targetRange?.reason || null;
                const finalBadge = recommendationBadge({
                  view: base?.view || base?.analyst_view,
                  upsidePct: base?.upside_pct ?? checklist?.upside_pct ?? null,
                  targetAvailable: targetRange?.available ?? null,
                });
                const quality = viewBadge(base?.view || base?.analyst_view);
                const valuation = valuationBadge({
                  upsidePct: base?.upside_pct ?? checklist?.upside_pct ?? null,
                  targetAvailable: targetRange?.available ?? null,
                });
                const summaryText = insightFirstText(
                  base?.insight || narrative?.summary || narrative?.thesis || base?.thesis || base?.explanation_short || "—",
                  3,
                );

                return (
                  <>
                    <div style={{ marginTop: 14 }}>
                      <div className="rowBetween">
                        <div style={{ fontWeight: 800 }}>Recommendation</div>
                        <span className={finalBadge.cls}>Action @ Current Price: {finalBadge.label}</span>
                      </div>
                      <div className="row" style={{ gap: 8, marginTop: 8 }}>
                        <span className={quality.cls}>Stock Quality (Long-term): {quality.label}</span>
                        <span className={valuation.cls}>{valuation.label}</span>
                      </div>
                      <div className="small" style={{ marginTop: 6, opacity: 0.85 }}>
                        Conviction: <span className="mono">{dots(base?.conviction ?? 0)}</span>
                      </div>
                      <div className="row" style={{ gap: 8, marginTop: 8, flexWrap: "wrap" }}>
                        <span className={scoreTone(scoreSet.composite)}>Composite {fmtNum(scoreSet.composite, 0)}</span>
                        <span className={scoreTone(scoreSet.quality)}>Quality {fmtNum(scoreSet.quality, 0)}</span>
                        <span className={scoreTone(scoreSet.valuation)}>Valuation {fmtNum(scoreSet.valuation, 0)}</span>
                        <span className={scoreTone(scoreSet.risk)}>Risk {fmtNum(scoreSet.risk, 0)}</span>
                        <span className={scoreTone(scoreSet.dq)}>Evidence Quality {fmtNum(scoreSet.dq, 0)}</span>
                        <span className={!Number.isFinite(Number(scoreSet.momentum12m)) ? "pillStatus" : (Number(scoreSet.momentum12m) >= 0 ? "pillStatus pillOk" : "pillStatus pillWarn")}>
                          12-month price trend {fmtPct(scoreSet.momentum12m, 1)}
                        </span>
                      </div>
                    </div>

                    <div style={{ marginTop: 14 }}>
                      <div style={{ fontWeight: 800 }}>Price & targets</div>
                      <div className="small" style={{ marginTop: 6 }}>
                        Price: {priceSnapshot?.price != null ? fmtNum(priceSnapshot.price, 2) : "—"}{" "}
                        {priceSnapshot?.currency ? `(${priceSnapshot.currency})` : ""}
                      </div>
                      <div className="small" style={{ marginTop: 4 }}>
                        Target range:{" "}
                        {targetRange?.available
                          ? fmtRange(targetRange?.target_low, targetRange?.target_high)
                          : "—"}
                      </div>
                      <div className="small" style={{ marginTop: 4 }}>
                        Target base: {targetRange?.available ? fmtNum(targetRange?.target_base, 2) : "—"} · Upside:{" "}
                        {fmtPct(base?.upside_pct ?? checklist?.upside_pct, 1)}
                      </div>
                      <div className="small" style={{ marginTop: 4 }}>
                        How fair value was estimated:{" "}
                        {valuationMethods.length
                          ? valuationMethods.map((m: string) => valuationMethodLabel(m)).join(", ")
                          : "—"}
                      </div>
                      {!targetRange?.available && valuationReason ? (
                        <div className="small" style={{ marginTop: 4 }}>
                          Valuation unavailable: {targetReasonText(valuationReason)}
                        </div>
                      ) : null}
                      <div className="small" style={{ marginTop: 4 }}>
                        Why now: {whyNow || "—"}
                      </div>
                    </div>

                    <div style={{ marginTop: 14 }}>
                      <div style={{ fontWeight: 800 }}>Fair-value inputs</div>
                      <div className="small" style={{ marginTop: 6 }}>
                        Normalized earnings: {fmtMoney(valuationInputs?.normalized_earnings, 0)}
                      </div>
                      <div className="small" style={{ marginTop: 4 }}>
                        Earnings yield: {fmtPct(valuationInputs?.earnings_yield, 2)}
                      </div>
                      <div className="small" style={{ marginTop: 4 }}>
                        FCF yield: {fmtPct(valuationInputs?.fcf_yield, 2)}
                      </div>
                      <div className="small" style={{ marginTop: 4 }}>
                        Forward P/E: {fmtNum(valuationInputs?.pe_fwd, 2)} · EV/EBITDA: {fmtNum(valuationInputs?.ev_ebitda, 2)}
                      </div>
                    </div>

                    <div style={{ marginTop: 14 }}>
                      <div style={{ fontWeight: 800 }}>Summary</div>
                      <div className="small" style={{ marginTop: 6, opacity: 0.9, lineHeight: 1.5 }}>
                        {summaryText}
                      </div>
                    </div>

                    <div style={{ marginTop: 14 }}>
                      <div style={{ fontWeight: 800 }}>What this view is based on</div>
                      <div className="small" style={{ marginTop: 6, opacity: 0.85 }}>
                        Primary filings reviewed:{" "}
                        <span className="mono">
                          {Array.isArray(base?.evidence_ids) ? base.evidence_ids.length : 0}
                        </span>
                      </div>

                      <div className="tagRow" style={{ marginTop: 8 }}>
                        {signalEntries.length
                          ? signalEntries.map(([k, v]) => (
                              <span key={k} className="tag">{prettySignalKey(k)}: {signalLabel(v)}</span>
                            ))
                          : <span className="small">No signals recorded.</span>}
                      </div>

                      {facts?.availability ? (
                        <div className="small" style={{ marginTop: 8 }}>
                          Financial history coverage: <span className="mono">{factsAvailabilityText(facts.availability)}</span>
                        </div>
                      ) : null}
                    </div>

                    <div style={{ marginTop: 14 }}>
                      <div style={{ fontWeight: 800 }}>Street comparison</div>
                      <div className="small" style={{ marginTop: 6 }}>
                        Street rating: {consensus?.rating || "—"} · Model view:{" "}
                        {(consensusCompare?.model_view || base?.view || "—").toString()}
                      </div>
                      <div className="small" style={{ marginTop: 4 }}>
                        Agreement: {consensusCompare?.agreement || "unknown"}
                      </div>
                    </div>

                    {narrative?.risks || base?.risks ? (
                      <div style={{ marginTop: 14 }}>
                        <div style={{ fontWeight: 800 }}>Risks</div>
                        <div className="small" style={{ marginTop: 6, opacity: 0.9, lineHeight: 1.5 }}>
                          {narrative?.risks || base?.risks || "—"}
                        </div>
                      </div>
                    ) : null}

                    {bundle?.disclosure ? (
                      <div className="small" style={{ marginTop: 16, opacity: 0.75 }}>
                        {bundle.disclosure}
                      </div>
                    ) : null}
                  </>
                );
              })()
            ) : null}
          </div>
        </div>
      ) : null}

      <footer style={{ textAlign: "center", padding: "20px 0 12px", fontSize: 12, color: "#475569" }}>
        <a href="/privacy" style={{ color: "#475569", textDecoration: "none" }} target="_blank" rel="noopener noreferrer">
          Privacy Policy
        </a>
      </footer>
    </div>
  );
}
