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
  analystLatestMeta,
  analystLatestBundle,
  analystResearch,
  runAnalystWithIdeas,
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
  opsScreenerLatestMeta,
  opsSummaryService,

  // Doc loader + coverage + portfolio
  docLoaderLatestMeta,
  docLoaderCoverage,
  portfolioMetrics,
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
} from "@/lib/types";

type AnalystView = "POSITIVE" | "NEUTRAL" | "NEGATIVE" | "BUY" | "SELL" | "BULLISH" | "BEARISH";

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

function SignalChip(props: { tone: "ok" | "warn"; icon: "sync" | "universe" | "advice" | "time"; label: string }) {
  const toneCls = props.tone === "ok" ? "signalChip signalChipOk" : "signalChip signalChipWarn";
  return (
    <span className={toneCls}>
      <span className={`signalGlyph signalGlyph${props.icon}`} aria-hidden />
      <span>{props.label}</span>
    </span>
  );
}

type RightTab = "analyst" | "coverage" | "screener";
type UseCaseTab = "start" | "ideas" | "plan" | "advanced";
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
  const [sharedScreenerMeta, setSharedScreenerMeta] = useState<ScreenerLatestMeta | null>(null);
  const [sharedSummary, setSharedSummary] = useState<any | null>(null);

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
  const [guidedRunBusy, setGuidedRunBusy] = useState(false);
  const [guidedRunErr, setGuidedRunErr] = useState<string | null>(null);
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
  const [aRunning, setARunning] = useState(false);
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

  // Tabs
  const [tab, setTab] = useState<RightTab>("analyst");
  const [workspaceRegion, setWorkspaceRegion] = useState("us");
  const [regionTouched, setRegionTouched] = useState(false);
  const [leftRailWidth, setLeftRailWidth] = useState(DEFAULT_LEFT_RAIL);
  const [isResizingPanels, setIsResizingPanels] = useState(false);
  const studioGridRef = useRef<HTMLDivElement | null>(null);
  const [quickLookup, setQuickLookup] = useState("");
  const [quickLookupErr, setQuickLookupErr] = useState<string | null>(null);
  const [quickLookupBusy, setQuickLookupBusy] = useState(false);
  const [authReady, setAuthReady] = useState(false);
  const [authUserEmail, setAuthUserEmail] = useState<string | null>(null);
  const [showAdvancedUi, setShowAdvancedUi] = useState(false);
  const [useCaseTab, setUseCaseTab] = useState<UseCaseTab>("start");
  const [startStep, setStartStep] = useState<1 | 2 | 3>(1);
  const onboardingSectionRef = useRef<HTMLElement | null>(null);
  const recommendationsSectionRef = useRef<HTMLElement | null>(null);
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

  async function refreshSharedBaseline(region: string | null = null) {
    try {
      const [sharedMetaResp, sharedSummaryResp] = await Promise.all([
        opsScreenerLatestMeta(region),
        opsSummaryService(region),
      ]);
      setSharedScreenerMeta(sharedMetaResp?.meta || null);
      setSharedSummary(sharedSummaryResp || null);
    } catch {
      setSharedScreenerMeta(null);
      setSharedSummary(null);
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

  async function runGuidedGoalToIdeas() {
    setGuidedRunBusy(true);
    setGuidedRunErr(null);
    try {
      const planOk = await saveUserStrategy();
      if (!planOk) throw new Error("Could not save your plan.");
      const recOk = await runUserRecommendationFactory();
      if (!recOk) throw new Error("Could not generate personalized ideas.");
      setStartStep(3);
      setUseCaseTab("ideas");
    } catch (e: any) {
      setGuidedRunErr(e?.message || "Could not complete guided run.");
    } finally {
      setGuidedRunBusy(false);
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

  async function refreshPortfolio(window: PortfolioMetricsResponse["window"] = "year") {
    setPLoading(true);
    setPErr(null);
    try {
      const pm = await portfolioMetrics(window);
      setP(pm);
    } catch (e: any) {
      setP(null);
      setPErr(e?.message || "Failed to load portfolio metrics");
    } finally {
      setPLoading(false);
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
    if (!showAdvancedUi && (useCaseTab === "plan" || useCaseTab === "advanced")) {
      setUseCaseTab("start");
    }
  }, [showAdvancedUi, useCaseTab]);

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
    refreshSharedBaseline(workspaceRegion);
    refreshCfg();
    refreshUserStrategy(workspaceRegion);
    refreshUserRecommendations(workspaceRegion);
    refreshAnalyst(20, workspaceRegion);
    refreshAnalystConfig();

    refreshDocMeta();
    refreshCoverage(50, workspaceRegion);
    refreshPortfolio("year");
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
    refreshSharedBaseline(workspaceRegion);
    refreshUserStrategy(workspaceRegion);
    refreshUserRecommendations(workspaceRegion);
    refreshAnalyst(20, workspaceRegion);
    refreshCoverage(50, workspaceRegion);
    refreshIdeas(workspaceRegion);
  }, [workspaceRegion, authReady, authUserEmail]);

  const upToDate = useMemo(() => sameConfigVsMeta(cfg, meta), [cfg, meta]);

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

  async function onRunAnalyst() {
    setARunning(true);
    setAErr(null);
    try {
      const before = aMeta?.run_ts || null;
      await runAnalystWithIdeas(30, 10, workspaceRegion);

      const start = Date.now();
      const timeoutMs = 10 * 60 * 1000;
      const intervalMs = 4000;

      while (Date.now() - start < timeoutMs) {
        await new Promise((r) => setTimeout(r, intervalMs));
        try {
          const now = await analystLatestMeta(workspaceRegion);
          if (now?.meta?.run_ts && now.meta.run_ts !== before) {
            setAMeta(now.meta);
            break;
          }
        } catch {}
      }

      await refreshAnalyst(20, workspaceRegion);
    } catch (e: any) {
      const regionQs = workspaceRegion ? `?region=${encodeURIComponent(workspaceRegion)}` : "";
      const url = `/api/engines/analyst/run-with-ideas${regionQs}`;
      setAErr(`Analyst run failed: ${e?.message || "Failed to fetch"} | ${url}`);
    } finally {
      setARunning(false);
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

  // Minimal pipeline status
  const hasUserUniverse = !!meta?.run_ts || rows.length > 0;
  const hasSharedUniverse = !!sharedScreenerMeta?.run_ts;
  const screenerOk = hasUserUniverse || hasSharedUniverse;
  const universeLabel = hasUserUniverse
    ? "Universe ready"
    : hasSharedUniverse
    ? "Universe ready (shared)"
    : metaErr || screenErr
    ? "Universe status unavailable"
    : "Universe missing";
  const analystOk = !!aMeta?.run_ts;

  function TabButton({ id, label }: { id: RightTab; label: string }) {
    const active = tab === id;
    return (
      <button
        className={`btn tabButton ${active ? "btnPrimary" : ""}`}
        onClick={() => setTab(id)}
        style={{ whiteSpace: "nowrap" }}
      >
        {label}
      </button>
    );
  }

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
    if (p?.total_pnl_pct != null) {
      out.push(`Portfolio PnL ${fmtNum(p.total_pnl_pct * 100, 2)}% for the selected window.`);
    }
    return out;
  }, [
    meta?.run_ts,
    meta?.top_symbol,
    meta?.top_score,
    coverage?.summary?.pct,
    aMeta?.run_ts,
    dMeta?.run_ts,
    p?.total_pnl_pct,
  ]);

  const dataSourceSummary = useMemo(() => {
    const total = aRows.length;
    const withPrice = aRows.filter((r: any) => Number.isFinite(Number(r?.price_snapshot?.price))).length;
    const withTarget = aRows.filter((r: any) => r?.target_range?.available === true).length;
    const sharedAvailability = sharedSummary?.factory_metrics?.quality?.availability || {};
    const sharedPriceCoverage = Number(sharedAvailability?.price_available_pct);
    const sharedTargetCoverage = Number(sharedAvailability?.target_range_available_pct);
    const sharedFactsCoverage = Math.max(
      Number(sharedAvailability?.revenue_points_pct || 0),
      Number(sharedAvailability?.profit_points_pct || 0),
      Number(sharedAvailability?.fcf_points_pct || 0),
    );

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
    } else if (Number.isFinite(sharedPriceCoverage)) {
      if (sharedPriceCoverage >= 70) {
        priceState = "ok";
        priceLabel = "Healthy (shared)";
      } else if (sharedPriceCoverage > 0) {
        priceState = "warn";
        priceLabel = "Degraded (shared)";
      } else {
        priceState = "bad";
        priceLabel = "Missing";
      }
    } else {
      priceState = "bad";
      priceLabel = "Missing";
    }

    const docStatus = safeLower(dMeta?.status);
    let factsState: "ok" | "warn" | "bad" = "ok";
    let factsLabel = "Healthy";
    if (!dMeta?.run_ts) {
      if (Number.isFinite(sharedFactsCoverage) && sharedFactsCoverage > 0) {
        factsState = "ok";
        factsLabel = "Healthy (shared)";
      } else {
        factsState = "bad";
        factsLabel = "Missing";
      }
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
      priceCoverage: total > 0 ? priceCoverage : Number.isFinite(sharedPriceCoverage) ? sharedPriceCoverage / 100 : 0,
      targetCoverage: total > 0 ? targetCoverage : Number.isFinite(sharedTargetCoverage) ? sharedTargetCoverage / 100 : 0,
      marketProviders,
      fundamentalSources,
      freshHours,
      priceState,
      priceLabel,
      factsState,
      factsLabel,
      fallbackChain: "Finnhub -> Alpha Vantage -> Stooq",
    };
  }, [aRows, dMeta?.run_ts, dMeta?.status, ideas, workspaceRegion, sharedSummary]);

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

  const planReady = !!(strategy?.updated_at || strategy?.created_at);
  const recommendationsReady = personalizedRecommendations.length > 0;
  const feedbackReady = uFeedback.length > 0;
  const leadRecommendation = personalizedRecommendations.length ? personalizedRecommendations[0] : null;
  const uiMode: "simple" | "advanced" = showAdvancedUi ? "advanced" : "simple";
  const isSimpleMode = uiMode === "simple";
  const stepOneActionLabel = planReady ? "Refresh plan" : "Make plan";
  const startStepHeading =
    startStep === 1 ? `Step 1: ${stepOneActionLabel}` : startStep === 2 ? "Step 2: Generate ideas" : "Step 3: Review one idea";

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

          <button
            type="button"
            className={`advancedToggle ${showAdvancedUi ? "advancedToggleOn" : ""}`}
            role="switch"
            aria-checked={showAdvancedUi}
            onClick={() => setShowAdvancedUi((prev) => !prev)}
          >
            <span className="advancedToggleLabel">Advanced controls</span>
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
            <div className="inlineSignalRow chatStatusRow">
              <SignalChip tone={screenerOk ? "ok" : "warn"} icon="universe" label={universeLabel} />
              <SignalChip tone={analystOk ? "ok" : "warn"} icon="advice" label={analystOk ? "Advice ready" : "Advice pending"} />
            </div>
          </div>
          <div className="row chatTopActions" style={{ gap: 8 }}>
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
            {showAdvancedUi ? (
              <>
                <button className="btn" onClick={onRunScreener} disabled={running}>
                  {running ? "Refreshing..." : "Refresh universe"}
                </button>
                <button className="btn btnPrimary" onClick={onRunAnalyst} disabled={aRunning}>
                  {aRunning ? "Refreshing..." : "Refresh advice"}
                </button>
              </>
            ) : (
              <button className="btn" onClick={onRunAnalystPipeline} disabled={aPipelineRunning}>
                {aPipelineRunning ? "Refreshing..." : "Refresh market research"}
              </button>
            )}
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
                  isSimpleMode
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

      <div className="useCaseTabs">
        <button className={`useCaseTabButton ${useCaseTab === "start" ? "useCaseTabButtonActive" : ""}`} onClick={() => setUseCaseTab("start")}>
          Start Here
        </button>
        <button className={`useCaseTabButton ${useCaseTab === "ideas" ? "useCaseTabButtonActive" : ""}`} onClick={() => setUseCaseTab("ideas")}>
          Ideas
        </button>
        {showAdvancedUi ? (
          <>
            <button className={`useCaseTabButton ${useCaseTab === "plan" ? "useCaseTabButtonActive" : ""}`} onClick={() => setUseCaseTab("plan")}>
              Plan
            </button>
            <button className={`useCaseTabButton ${useCaseTab === "advanced" ? "useCaseTabButtonActive" : ""}`} onClick={() => setUseCaseTab("advanced")}>
              Advanced
            </button>
          </>
        ) : null}
      </div>

      {useCaseTab === "start" ? (
        <section className="card">
          <div className="rowBetween">
            <div>
              <h3 className="sectionTitleMain panelTitle">{startStepHeading}</h3>
            </div>
            <div className="row" style={{ gap: 6 }}>
              {[1, 2, 3].map((n) => (
                <button
                  key={`start-step-${n}`}
                  type="button"
                  className={`stepChip ${startStep === n ? "stepChipActive" : ""} ${n === 1 && planReady ? "stepChipDone" : ""} ${n === 2 && recommendationsReady ? "stepChipDone" : ""} ${n === 3 && feedbackReady ? "stepChipDone" : ""}`}
                  onClick={() => setStartStep(n as 1 | 2 | 3)}
                >
                  {n}
                </button>
              ))}
            </div>
          </div>

          <div className="startFlowBody">
            {startStep === 1 ? (
              <div className="paramBlock">
                <div className="small" style={{ marginTop: 6 }}>
                  Set your objective and risk comfort. This becomes the baseline for all recommendations.
                </div>
                <div className="row" style={{ marginTop: 10, gap: 8, flexWrap: "wrap" }}>
                  <button className="btn btnPrimary" onClick={runGuidedGoalToIdeas} disabled={guidedRunBusy || strategySaving || strategyRunBusy}>
                    {guidedRunBusy ? "Running full update..." : "Get my tailored picks now"}
                  </button>
                  <button className="btn" onClick={() => setStartStep(2)} disabled={guidedRunBusy}>
                    Do this step-by-step
                  </button>
                </div>
                {guidedRunErr ? <div className="small" style={{ marginTop: 8, color: "#a1351d" }}>{guidedRunErr}</div> : null}
                <div style={{ marginTop: 10 }}>
                  <label className="small">Goal</label>
                  <input
                    className="input"
                    value={ipsObjective}
                    onChange={(e) => setIpsObjective(e.target.value)}
                    placeholder="Grow steadily over time with controlled risk"
                  />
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
                <div className="row" style={{ marginTop: 12 }}>
                  <button className="btn btnPrimary" onClick={saveUserStrategy} disabled={strategySaving || strategyRunBusy}>
                    {strategySaving ? "Saving..." : stepOneActionLabel}
                  </button>
                </div>
                {strategyErr ? <div className="small" style={{ marginTop: 8, color: "#a1351d" }}>{strategyErr}</div> : null}
              </div>
            ) : null}

            {startStep === 2 ? (
              <div className="paramBlock">
                <div className="small" style={{ marginTop: 6 }}>
                  Run the recommendation engine using your saved plan. Results shown here are tied to the latest completed run.
                </div>
                <div className="inlineSignalRow" style={{ marginTop: 10 }}>
                  <SignalChip tone={upToDate ? "ok" : "warn"} icon="sync" label={upToDate ? "Settings synced" : "Settings changed"} />
                  <SignalChip tone={screenerOk ? "ok" : "warn"} icon="universe" label={universeLabel} />
                  <SignalChip tone={analystOk ? "ok" : "warn"} icon="advice" label={analystOk ? "Advice ready" : "Advice pending"} />
                </div>
                <div className="row" style={{ marginTop: 12, gap: 8 }}>
                  <button className="btn btnPrimary" onClick={runUserRecommendationFactory} disabled={strategyRunBusy}>
                    {strategyRunBusy ? "Running..." : "Generate ideas"}
                  </button>
                  <button className="btn" onClick={() => refreshUserRecommendations(workspaceRegion)} disabled={uRecLoading || strategyRunBusy}>
                    Refresh results
                  </button>
                </div>
                {uRecErr ? <div className="small" style={{ marginTop: 8, color: "#a1351d" }}>{uRecErr}</div> : null}
              </div>
            ) : null}

            {startStep === 3 ? (
              <div className="paramBlock">
                {!leadRecommendation ? (
                  <div className="small" style={{ marginTop: 8 }}>
                    No recommendation yet. Run Step 2 first.
                  </div>
                ) : (
                  <>
                    <div className="rowBetween" style={{ marginTop: 8 }}>
                      <div className="ideaSymbol">
                        <span>{String(leadRecommendation.symbol || "").toUpperCase()}</span>
                        <span className="ideaName">{plainActionLabel(String(leadRecommendation.action || "HOLD"))}</span>
                      </div>
                      <span className="pillStatus">Confidence {fmtPct(leadRecommendation.confidence, 0)}</span>
                    </div>
                    <div className="small" style={{ marginTop: 8 }}>
                      {leadRecommendation.why_now || "No timing rationale yet."}
                    </div>
                    <div className="row" style={{ marginTop: 10, gap: 8 }}>
                      <button
                        className="btn btnPrimary"
                        onClick={() => sendRecFeedback(leadRecommendation, "agree")}
                        disabled={!!feedbackBusyByRec[String(leadRecommendation.recommendation_id || leadRecommendation.symbol || "")]}
                      >
                        Agree
                      </button>
                      <button
                        className="btn"
                        onClick={() => sendRecFeedback(leadRecommendation, "disagree")}
                        disabled={!!feedbackBusyByRec[String(leadRecommendation.recommendation_id || leadRecommendation.symbol || "")]}
                      >
                        Disagree
                      </button>
                      <button className="btn" onClick={() => setUseCaseTab("ideas")}>Open all ideas</button>
                    </div>
                  </>
                )}
              </div>
            ) : null}
          </div>

          <div className="rowBetween" style={{ marginTop: 10 }}>
            <button className="btn" disabled={startStep === 1} onClick={() => setStartStep((s) => (s > 1 ? ((s - 1) as 1 | 2 | 3) : s))}>
              Back
            </button>
            <button className="btn" disabled={startStep === 3} onClick={() => setStartStep((s) => (s < 3 ? ((s + 1) as 1 | 2 | 3) : s))}>
              Next
            </button>
          </div>
        </section>
      ) : null}

      {useCaseTab === "ideas" ? (
        <>
          <section ref={recommendationsSectionRef} className="card">
            <div className="rowBetween">
              <div>
                <h3 className="sectionTitleMain panelTitle">
                  {isSimpleMode ? "Stock ideas that match your plan" : "Personalized recommendation set"}
                </h3>
                <div className="small" style={{ marginTop: 6 }}>
                  Plan goal:{" "}
                  <span className="mono">
                    {String(((strategy?.ips_json as any)?.investment_policy_statement?.objective || ipsObjective || "Not set")).slice(0, 120)}
                  </span>
                  {" · "}
                  Run: <span className="mono">{uRecRunId ? `${String(uRecRunId).slice(0, 8)}...` : "none"}</span>
                </div>
              </div>
              <div className="row" style={{ gap: 8 }}>
                <button className="btn" onClick={() => refreshUserRecommendations(workspaceRegion)} disabled={uRecLoading || strategyRunBusy}>
                  Refresh
                </button>
                <button className="btn btnPrimary" onClick={runUserRecommendationFactory} disabled={strategyRunBusy}>
                  {strategyRunBusy ? "Running..." : "Generate ideas"}
                </button>
              </div>
            </div>
            <div className="inlineSignalRow" style={{ marginTop: 8 }}>
              <SignalChip tone={screenerOk ? "ok" : "warn"} icon="universe" label={universeLabel} />
              <SignalChip tone={analystOk ? "ok" : "warn"} icon="advice" label={analystOk ? "Advice ready" : "Advice pending"} />
              <SignalChip tone={aMeta?.run_ts ? "ok" : "warn"} icon="time" label={aMeta?.run_ts ? fmtTs(aMeta.run_ts) : "No recent run"} />
            </div>
            {uRecErr ? <div className="small" style={{ marginTop: 8, color: "#a1351d" }}>{uRecErr}</div> : null}
            {feedbackErr ? <div className="small" style={{ marginTop: 8, color: "#a1351d" }}>{feedbackErr}</div> : null}

            <div className="actionGrid" style={{ marginTop: 12 }}>
              {personalizedRecommendations.map((rec) => {
                const recId = String(rec.recommendation_id || rec.symbol || "");
                const sym = String(rec.symbol || "").toUpperCase();
                const action = String(rec.action || "HOLD").toUpperCase();
                const actionCls =
                  action === "BUY"
                    ? "pillStatus pillOk"
                    : action === "SELL"
                      ? "pillStatus pillBad"
                      : "pillStatus pillWarn";
                const cand = candidateBySymbol.get(sym);
                const fresh = freshnessBadge(rec.freshness_score ?? null);
                const qual = qualityBadge(rec.data_quality_score ?? null);
                const evidence = Array.isArray(rec.evidence_refs_json) ? rec.evidence_refs_json : [];
                const falsifiers = Array.isArray(rec.falsifiers_json) ? rec.falsifiers_json : [];
                const triggers = Array.isArray(rec.triggers_json) ? rec.triggers_json : [];
                const keyRisks = Array.isArray(rec.key_risks_json) ? rec.key_risks_json : [];
                const existingFeedback =
                  feedbackByRecommendation.byRec.get(String(rec.recommendation_id || "")) ||
                  feedbackByRecommendation.bySymbol.get(sym);
                const selectedTags = feedbackTagsByRec[recId] || [];
                const busy = !!feedbackBusyByRec[recId];
                const fitReasons = Array.isArray(cand?.fit_reasons_json) ? cand?.fit_reasons_json : [];
                const freshnessText = isSimpleMode ? simpleFreshnessLabel(fresh.label) : fresh.label;
                const qualityText = isSimpleMode ? simpleQualityLabel(qual.label) : qual.label;
                return (
                  <article key={recId} className="actionCard">
                    <div className="rowBetween">
                      <div className="ideaSymbol">
                        <span>{sym}</span>
                        <span className="ideaName">{plainActionLabel(action)}</span>
                      </div>
                      <span className={actionCls}>Suggested move: {plainActionLabel(action)}</span>
                    </div>

                    <div className="row" style={{ marginTop: 8, gap: 8, flexWrap: "wrap" }}>
                      <span className="pillStatus">
                        {isSimpleMode ? "How sure" : "Confidence"} {fmtPct(rec.confidence, 0)}
                      </span>
                      <span className="pillStatus">
                        {isSimpleMode ? "Starting amount" : "Suggested amount"} {fmtPct(rec.position_size_pct, 1)}
                      </span>
                      <span className={fresh.cls}>{freshnessText}</span>
                      <span className={qual.cls}>{qualityText}</span>
                      {!isSimpleMode ? <span className="pillStatus">Fit score {fmtNum(cand?.fit_score ?? null, 1)}</span> : null}
                    </div>
                    {isSimpleMode ? (
                      <div className="small" style={{ marginTop: 6 }}>
                        <strong>What this means:</strong> {simpleActionMeaning(action)}
                      </div>
                    ) : null}

                    <div className="small" style={{ marginTop: 10 }}>
                      <strong>{isSimpleMode ? "Why this may fit you:" : "Why this matches your goal:"}</strong>{" "}
                      {fitReasons.length
                        ? fitReasons.map((r) => humanizeReasonTag(String(r))).join(" · ")
                        : (strategy?.ips_json as any)?.investment_policy_statement?.objective || ipsObjective}
                    </div>
                    <div className="small" style={{ marginTop: 6 }}>
                      <strong>{isSimpleMode ? "Why now:" : "Timing rationale:"}</strong> {rec.why_now || "—"}
                    </div>
                    {!isSimpleMode ? (
                      <>
                        <div className="small" style={{ marginTop: 6 }}>
                          <strong>Business environment:</strong>{" "}
                          {(rec.industry_context_json as any)?.summary || (rec.industry_context_json as any)?.stance || "—"}
                        </div>
                        <div className="small" style={{ marginTop: 6 }}>
                          <strong>Leadership quality:</strong>{" "}
                          {(rec.management_context_json as any)?.capital_allocation_notes ||
                            (rec.management_context_json as any)?.management_score ||
                            "—"}
                        </div>
                      </>
                    ) : null}
                    <div className="small" style={{ marginTop: 6 }}>
                      <strong>{isSimpleMode ? "Biggest risk:" : "Main risks:"}</strong>{" "}
                      {keyRisks.length ? keyRisks.slice(0, 4).map((r) => String(r)).join(" · ") : "—"}
                    </div>
                    <div className="small" style={{ marginTop: 6 }}>
                      <strong>{isSimpleMode ? "What would change our mind:" : "What could prove this wrong:"}</strong>{" "}
                      {falsifiers.length
                        ? falsifiers
                            .slice(0, 3)
                            .map((f) => (typeof f === "string" ? f : String((f as any)?.condition || (f as any)?.type || "")))
                            .join(" · ")
                        : "—"}
                    </div>
                    <div className="small" style={{ marginTop: 6 }}>
                      <strong>{isSimpleMode ? "What to watch next:" : "Monitoring triggers:"}</strong>{" "}
                      {triggers.length
                        ? triggers
                            .slice(0, 3)
                            .map((t) => (typeof t === "string" ? t : String((t as any)?.name || (t as any)?.type || "")))
                            .join(" · ")
                        : "—"}
                    </div>
                    <div className="small" style={{ marginTop: 8 }}>
                      <strong>{isSimpleMode ? "Sources checked:" : "Evidence references:"}</strong>{" "}
                      {isSimpleMode ? `${evidence.length || 0} sources` : evidence.length || 0}
                    </div>
                    <div className="row" style={{ marginTop: 6, gap: 6, flexWrap: "wrap" }}>
                      {evidence.length
                        ? evidence.slice(0, 4).map((ref: any, idx: number) => (
                            <span key={`${recId}-ref-${idx}`} className="tag">
                              {isSimpleMode ? `Source ${idx + 1}` : renderEvidenceRef(ref)}
                            </span>
                          ))
                        : <span className="tag">No linked sources</span>}
                    </div>

                    <div className="feedbackPanel">
                      <div className="small" style={{ marginBottom: 6 }}>
                        <strong>{isSimpleMode ? "Do you agree with this idea?" : "Feedback loop"}</strong>{" "}
                        {isSimpleMode ? "Share your view so Onyx can improve future recommendations." : "Tag your reasons so the recommender can recalibrate."}
                      </div>
                      {!isSimpleMode ? (
                        <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
                          {FEEDBACK_REASON_TAGS.map((tag) => {
                            const active = selectedTags.includes(tag);
                            return (
                              <button
                                key={`${recId}-tag-${tag}`}
                                className={`pillStatus ${active ? "pillOk" : ""}`}
                                style={{ cursor: "pointer" }}
                                onClick={() =>
                                  setFeedbackTagsByRec((prev) => {
                                    const curr = prev[recId] || [];
                                    const next = curr.includes(tag) ? curr.filter((t) => t !== tag) : [...curr, tag];
                                    return { ...prev, [recId]: next };
                                  })
                                }
                                type="button"
                              >
                                {humanizeReasonTag(tag)}
                              </button>
                            );
                          })}
                        </div>
                      ) : null}
                      <input
                        className="input"
                        style={{ marginTop: 8 }}
                        placeholder={isSimpleMode ? "Optional note in plain words" : "Optional analyst note"}
                        value={feedbackNoteByRec[recId] || ""}
                        onChange={(e) => setFeedbackNoteByRec((prev) => ({ ...prev, [recId]: e.target.value }))}
                      />
                      <div className="row" style={{ marginTop: 8, gap: 8 }}>
                        <button className="btn btnPrimary" disabled={busy} onClick={() => sendRecFeedback(rec, "agree")}>
                          {busy ? "Saving..." : isSimpleMode ? "Agree" : "I agree"}
                        </button>
                        <button className="btn" disabled={busy} onClick={() => sendRecFeedback(rec, "disagree")}>
                          {isSimpleMode ? "Disagree" : "I disagree"}
                        </button>
                        <button className="btn" disabled={busy} onClick={() => sendRecFeedback(rec, "not_sure")}>
                          {isSimpleMode ? "Not sure" : "I am not sure"}
                        </button>
                      </div>
                      {existingFeedback ? (
                        <div className="small mono" style={{ marginTop: 6 }}>
                          {isSimpleMode ? "You last responded" : "Last feedback"}: {existingFeedback.verdict} @ {fmtTs(existingFeedback.created_at || null)}
                        </div>
                      ) : null}
                    </div>
                  </article>
                );
              })}
            </div>
            {!personalizedRecommendations.length && !uRecLoading ? (
              <div className="small" style={{ marginTop: 10 }}>
                {isSimpleMode
                  ? `No ideas yet. ${stepOneActionLabel}, then click "Generate ideas".`
                  : "No recommendation rows yet. Save strategy and run the personalization pipeline."}
              </div>
            ) : null}
          </section>

          <section className="card">
            <h3 className="sectionTitleMain panelTitle">{isSimpleMode ? "What was skipped for now" : "Why some stocks were not chosen"}</h3>
            {isSimpleMode ? (
              <div className="sourceRows" style={{ marginTop: 10 }}>
                {whyNotSelectedRows.slice(0, 6).map((row) => (
                  <div key={`why-not-simple-${row.symbol}`} className="sourceRow">
                    <span className="mono">{row.symbol}</span>
                    <span className="small" style={{ textAlign: "right" }}>
                      {Array.isArray(row.excluded_reasons_json) && row.excluded_reasons_json.length
                        ? humanizeReasonTag(String(row.excluded_reasons_json[0]))
                        : "Lower fit score for your current plan"}
                    </span>
                  </div>
                ))}
                {!whyNotSelectedRows.length ? <div className="small">No exclusions available yet.</div> : null}
              </div>
            ) : (
              <div className="ledgerWrap" style={{ marginTop: 10 }}>
                <table className="table ledgerTable">
                  <thead>
                    <tr>
                      <th>Symbol</th>
                      <th>Fit score</th>
                      <th>Why not selected</th>
                    </tr>
                  </thead>
                  <tbody>
                    {whyNotSelectedRows.map((row) => (
                      <tr key={`why-not-${row.symbol}`}>
                        <td style={{ fontWeight: 700 }}>{row.symbol}</td>
                        <td>{fmtNum(row.fit_score, 1)}</td>
                        <td>
                          {Array.isArray(row.excluded_reasons_json) && row.excluded_reasons_json.length
                            ? row.excluded_reasons_json.map((r) => humanizeReasonTag(String(r))).join(" · ")
                            : "Other choices scored higher for your plan and safety checks."}
                        </td>
                      </tr>
                    ))}
                    {!whyNotSelectedRows.length ? (
                      <tr>
                        <td colSpan={3} className="small" style={{ padding: 14 }}>
                          No exclusions available yet.
                        </td>
                      </tr>
                    ) : null}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      ) : null}

      {useCaseTab === "plan" ? (
        <section ref={onboardingSectionRef} className="card">
          <h3 className="sectionTitleMain panelTitle">Investment plan and limits</h3>
          <div className="inlineSignalRow" style={{ marginTop: 10 }}>
            <SignalChip tone={upToDate ? "ok" : "warn"} icon="sync" label={upToDate ? "Settings synced" : "Settings changed"} />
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
          </div>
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
                <label className="small">Horizon</label>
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
          <div className="paramBlock">
            <div className="paramBlockTitle">Portfolio limits</div>
            {numInput("Max amount in one stock", ipsMaxPosition, (v) => setIpsMaxPosition(Math.max(0.01, Math.min(0.4, v))), 0.01, false)}
            {numInput("Max amount in one sector", ipsMaxSectorWeight, (v) => setIpsMaxSectorWeight(Math.max(0.05, Math.min(0.6, v))), 0.01, false)}
            {numInput("Max monthly trading", ipsMaxTurnoverMonthly, (v) => setIpsMaxTurnoverMonthly(Math.max(0.01, Math.min(1, v))), 0.01, false)}
            {numInput("Minimum number of stocks", ipsMinHoldings, (v) => setIpsMinHoldings(Math.max(5, Math.min(80, Math.round(v)))), 1, false)}
            <div className="row" style={{ marginTop: 10, gap: 8 }}>
              <button className="btn" onClick={() => refreshUserStrategy(workspaceRegion)} disabled={strategySaving || strategyRunBusy}>
                Reload
              </button>
              <button className="btn btnPrimary" onClick={saveUserStrategy} disabled={strategySaving || strategyRunBusy}>
                {strategySaving ? "Saving..." : stepOneActionLabel}
              </button>
            </div>
            {strategyErr ? <div className="small" style={{ marginTop: 8, color: "#a1351d" }}>{strategyErr}</div> : null}
          </div>
        </section>
      ) : null}

      {useCaseTab === "advanced" ? (
        <>
          <section className="card">
            <div className="rowBetween">
              <div>
                <h3 className="sectionTitleMain panelTitle">Controls and diagnostics</h3>
              </div>
              <button
                type="button"
                className={`advancedToggle ${showAdvancedUi ? "advancedToggleOn" : ""}`}
                role="switch"
                aria-checked={showAdvancedUi}
                onClick={() => setShowAdvancedUi((prev) => !prev)}
              >
                <span className="advancedToggleLabel">Advanced controls</span>
                <span className="advancedToggleTrack" aria-hidden="true">
                  <span className="advancedToggleThumb" />
                </span>
              </button>
            </div>
            {!showAdvancedUi ? (
              <div className="small" style={{ marginTop: 8 }}>
                Enable advanced mode to edit screener and analyst controls.
              </div>
            ) : null}
          </section>

          {showAdvancedUi ? (
            <section className="card sourceCard">
              <h3 className="sectionTitleMain panelTitle">Source health</h3>
              <div className="sourceRows">
                <div className="sourceRow">
                  <span className="small">Price feed</span>
                  <span className={dataSourceSummary.priceState === "ok" ? "pillStatus pillOk" : dataSourceSummary.priceState === "warn" ? "pillStatus pillWarn" : "pillStatus pillBad"}>
                    {dataSourceSummary.priceLabel}
                  </span>
                </div>
                <div className="sourceRow">
                  <span className="small">Fundamentals/docs</span>
                  <span className={dataSourceSummary.factsState === "ok" ? "pillStatus pillOk" : dataSourceSummary.factsState === "warn" ? "pillStatus pillWarn" : "pillStatus pillBad"}>
                    {dataSourceSummary.factsLabel}
                  </span>
                </div>
              </div>
              <div className="row" style={{ marginTop: 10, gap: 8 }}>
                <button className="btn" onClick={onRunScreener} disabled={running}>
                  {running ? "Running..." : "Run Screener"}
                </button>
                <button className="btn btnPrimary" onClick={onRunAnalystPipeline} disabled={aPipelineRunning}>
                  {aPipelineRunning ? "Running..." : "Run Pipeline"}
                </button>
              </div>
              {aErr ? <div className="small" style={{ marginTop: 8, color: "#a1351d" }}>{aErr}</div> : null}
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
    </div>
  );
}
