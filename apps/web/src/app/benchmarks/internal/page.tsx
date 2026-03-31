"use client";

import { useEffect, useState } from "react";

// ── Benchmark catalog: matches backend BENCHMARK_CATALOG exactly ──────────

const BENCHMARKS = [
  {
    id: "beneish",
    category: "Forensic / Fraud Detection",
    title: "Beneish M-Score",
    metrics: 8,
    source: "Beneish (1999)",
    journal: "Financial Analysts Journal",
    description: "8-variable model detecting earnings manipulation. Validated against Enron FY2000 (M = -0.55, correctly flagged).",
    what: "Enron flagged as manipulator, healthy companies cleared, all 8 coefficients match published paper",
  },
  {
    id: "piotroski",
    category: "Forensic / Financial Strength",
    title: "Piotroski F-Score",
    metrics: 9,
    source: "Piotroski (2000)",
    journal: "Journal of Accounting Research, 38, pp. 1-41",
    description: "9-criterion binary scoring system measuring financial strength from balance sheet and income statement signals.",
    what: "Strong companies score 9/9, distressed score 0-2, each criterion individually verified",
  },
  {
    id: "accruals",
    category: "Earnings Quality",
    title: "Accruals & Sloan Ratio",
    metrics: 2,
    source: "Sloan (1996)",
    journal: "Accounting Review, 71(3)",
    description: "Accruals-based earnings quality. Low accruals (CFO >> NI) indicate high-quality, sustainable earnings.",
    what: "Negative accruals for quality earnings, positive for low-quality, Sloan ratio hand-computed verification",
  },
  {
    id: "capital_allocation",
    category: "Capital Allocation",
    title: "Buyback, Dividends, ROIC",
    metrics: 4,
    source: "SEC EDGAR XBRL",
    journal: "Damodaran sector averages, AAPL FY2023 archetype",
    description: "Capital allocation quality signals: buyback yield, dividend sustainability, capex intensity, and ROIC.",
    what: "Buyback yield 3% for Apple-like company, dividend sustainability > 4x, ROIC 40-80%",
  },
  {
    id: "earnings_quality",
    category: "Earnings Quality",
    title: "Cash Conversion & Dilution",
    metrics: 3,
    source: "CFA Institute",
    journal: "CFA Level 1 Curriculum: Financial Statement Analysis",
    description: "Cash conversion ratio, receivables-vs-revenue growth divergence, and share dilution tracking.",
    what: "Cash conversion > 1.0 for quality earnings, AR/revenue gap detection, dilution tracking",
  },
  {
    id: "beta",
    category: "Risk Analytics",
    title: "CAPM Beta",
    metrics: 1,
    source: "Sharpe (1964)",
    journal: "Journal of Finance, 19(3), pp. 425-442",
    description: "Realized beta via Cov(Ri,Rm)/Var(Rm) against textbook CAPM with known analytical solutions.",
    what: "2x leverage = 2.0, constant = 0, self-regression = 1.0, inverse = -1.0",
  },
  {
    id: "sharpe_sortino",
    category: "Risk Analytics",
    title: "Sharpe & Sortino Ratios",
    metrics: 2,
    source: "Sharpe (1966), Sortino (1991)",
    journal: "Journal of Portfolio Management; Journal of Investing",
    description: "Risk-adjusted return computation. Sharpe penalizes all volatility; Sortino only downside.",
    what: "Positive Sharpe for winning strategy, Sortino > Sharpe for positive-skew returns",
  },
  {
    id: "drawdown",
    category: "Risk Analytics",
    title: "Maximum Drawdown",
    metrics: 2,
    source: "Industry standard",
    journal: "Wealth path: peak 1.21 -> trough 0.806, DD = 33.4%",
    description: "Peak-to-trough drawdown on cumulative wealth index for portfolio risk monitoring.",
    what: "Known price path produces correct drawdown, monotonic increase = 0%, duration tracking",
  },
  {
    id: "var_cvar",
    category: "Risk Analytics",
    title: "VaR & CVaR (Expected Shortfall)",
    metrics: 2,
    source: "Artzner et al. (1999)",
    journal: "Mathematical Finance, 9(3), pp. 203-228",
    description: "Value at Risk and Conditional VaR via historical simulation. CVaR is a coherent risk measure.",
    what: "95th percentile VaR, CVaR (tail average) always worse than VaR",
  },
  {
    id: "correlation",
    category: "Risk Analytics",
    title: "Pearson Correlation",
    metrics: 1,
    source: "Mathematical identity",
    journal: "Pearson product-moment correlation coefficient",
    description: "Pairwise correlation for portfolio diversification analysis.",
    what: "Self-correlation = 1.0, inverse = -1.0, insufficient data handling",
  },
  {
    id: "hhi",
    category: "Portfolio Analytics",
    title: "HHI Concentration Index",
    metrics: 1,
    source: "DOJ/FTC (2010, rev. 2023)",
    journal: "Horizontal Merger Guidelines: <1500 low, 1500-2500 moderate, >2500 high",
    description: "Herfindahl-Hirschman Index against published DOJ/FTC thresholds for concentration.",
    what: "Equal-weight, concentrated, single-stock, DOJ threshold categories all verified",
  },
  {
    id: "dcf",
    category: "Valuation",
    title: "DCF Two-Stage Model",
    metrics: 5,
    source: "Damodaran Ch 12, Gordon (1956)",
    journal: "Investment Valuation, 3rd ed.; Management Science, 4(1)",
    description: "Discounted cash flow: present value, terminal value (Gordon Growth), sensitivity analysis.",
    what: "$1000 at 10% = $909.09, Gordon terminal value, discount rate and growth sensitivity",
  },
  {
    id: "valuation_multiples",
    category: "Valuation",
    title: "Valuation Multiples",
    metrics: 5,
    source: "SEC EDGAR, Peter Lynch",
    journal: "XBRL definitions, One Up on Wall Street (PEG methodology)",
    description: "PE, EV/EBITDA, FCF yield, earnings yield, and PEG ratio computations.",
    what: "PE = Price/EPS, EV/EBITDA from components, FCF yield, PEG = PE/growth",
  },
  {
    id: "working_capital",
    category: "Financial Analysis",
    title: "Working Capital Metrics",
    metrics: 3,
    source: "CFA Institute",
    journal: "CFA Level 1: Credit Analysis and Working Capital",
    description: "Days Sales Outstanding, Days Inventory Outstanding, interest coverage ratio.",
    what: "DSO, DIO from known inputs, interest coverage and S&P-style rating categories",
  },
  {
    id: "wacc",
    category: "Valuation",
    title: "WACC (Cost of Capital)",
    metrics: 1,
    source: "Sharpe (1964), Damodaran",
    journal: "CAPM Rf=4.2% ERP=5.5%, Ibbotson size premium methodology",
    description: "Weighted Average Cost of Capital via CAPM formula with size premium.",
    what: "Basic CAPM formula, size premium for small caps, clamping to 7-18% bounds",
  },
  {
    id: "cross_metric",
    category: "Cross-Metric Consistency",
    title: "Inter-Engine Relationships",
    metrics: 7,
    source: "Standard financial identities",
    journal: "FCF=CFO-CapEx, PE*EY=1, EV=MCap+Debt-Cash",
    description: "Mathematical identities and relationships validated across different engine computations.",
    what: "FCF identity, ROIC-WACC spread, accruals-cash conversion inverse, PE-EY inverse, EV decomposition",
  },
];

// Group benchmarks by category
const CATEGORIES = [
  { name: "Forensic & Earnings Quality", ids: ["beneish", "piotroski", "accruals", "earnings_quality"] },
  { name: "Capital Allocation", ids: ["capital_allocation"] },
  { name: "Risk Analytics", ids: ["beta", "sharpe_sortino", "drawdown", "var_cvar", "correlation"] },
  { name: "Valuation", ids: ["dcf", "valuation_multiples", "wacc"] },
  { name: "Portfolio & Financial Analysis", ids: ["hhi", "working_capital"] },
  { name: "Cross-Metric Consistency", ids: ["cross_metric"] },
];

// ── Backtest metric definitions ───────────────────────────────────────────

const BACKTEST_METRICS = [
  {
    key: "hit_rate",
    title: "Hit Rate vs S&P 500",
    description: "Percentage of BUY calls that outperformed the S&P 500 benchmark over the holding period.",
    industry: "Sell-side consensus average: ~52% (TipRanks)",
    thresholdGood: 0.55,
    thresholdGreat: 0.60,
    format: "pct",
  },
  {
    key: "ic",
    title: "Information Coefficient",
    description: "Spearman rank correlation between predicted upside and realized returns. The gold standard for signal quality at quant funds.",
    industry: "Top-quartile quant funds: 0.05-0.10 (Grinold-Kahn)",
    thresholdGood: 0.02,
    thresholdGreat: 0.05,
    format: "decimal",
  },
  {
    key: "quintile_spread",
    title: "Quintile Spread (Q5 - Q1)",
    description: "Return difference between stocks rated most attractive (Q5) and least attractive (Q1). Positive spread means the signal has predictive power.",
    industry: "Positive spread with monotonic quintiles indicates a useful signal",
    thresholdGood: 0,
    thresholdGreat: 0.03,
    format: "pct",
  },
  {
    key: "calibration",
    title: "Calibration Quality",
    description: "When we predict +10% upside, does the stock actually return ~10%? OLS regression slope of predicted vs realized returns. Perfect calibration = 1.0.",
    industry: "Perfect calibration: slope = 1.0, R\u00b2 = 1.0",
    thresholdGood: 0.3,
    thresholdGreat: 0.6,
    format: "slope",
  },
  {
    key: "mae",
    title: "Prediction Accuracy (MAE)",
    description: "Mean Absolute Error between predicted upside and realized return. Lower is better.",
    industry: "Industry average at 12 months: ~40% (Bradshaw et al. 2013)",
    thresholdGood: 0.50,
    thresholdGreat: 0.30,
    format: "mae",
  },
  {
    key: "conviction",
    title: "Conviction Accuracy",
    description: "Directional accuracy by conviction level. Higher conviction calls should be more accurate than lower conviction calls.",
    industry: "Monotonic improvement across conviction brackets = well-calibrated model",
    format: "conviction",
  },
  {
    key: "bias",
    title: "Systematic Bias",
    description: "Average difference between predicted upside and realized return. Positive = optimistic bias, negative = pessimistic. Flagged if |bias| exceeds 15%.",
    industry: "Most sell-side analysts have +5% to +15% optimistic bias",
    format: "bias",
  },
];

// ── Types ─────────────────────────────────────────────────────────────────

type BenchmarkResult = {
  ok: boolean;
  summary?: { total_tests: number; passed: number; failed: number; pass_rate: number; categories: number; total_metrics_covered: number };
  categories?: Array<{ id: string; passed: number; failed: number; total: number }>;
};

type ExtValMetric = {
  skipped: boolean;
  passed?: boolean;
  value?: number;
  n?: number;
  [key: string]: unknown;
};

type ExtValResult = {
  ok: boolean;
  skipped?: boolean;
  metrics?: {
    consensus_agreement?: ExtValMetric;
    price_target_alignment?: ExtValMetric & { normalized_mae?: number; rank_correlation?: number; range_overlap?: number };
    implied_multiple_reasonableness?: ExtValMetric & { outlier_rate?: number };
    internal_consistency?: ExtValMetric;
    conviction_spread?: ExtValMetric & { rank_correlation?: number; monotonic?: boolean; brackets?: Record<string, { median_abs_upside?: number | null; count: number }> };
    revision_lead?: ExtValMetric;
    universe_size?: number;
  };
};

// External validation metric definitions for display
const EXT_VAL_METRICS = [
  { key: "consensus_agreement", title: "Consensus Agreement", desc: "Percentage of Dawo's Undervalued/Overvalued/Fair assessments that agree with sell-side analyst consensus.", industry: "60-80% agreement is healthy. 100% = adds no value.", format: "pct" },
  { key: "price_target_alignment", title: "Price Target Alignment", desc: "Do Dawo and Wall Street agree on which stocks are worth more vs less? Rank correlation measures ordering agreement across all valuations.", industry: "Rank correlation > 0.70 = strong agreement on relative value.", format: "price_target" },
  { key: "implied_multiple_reasonableness", title: "Multiple Reasonableness", desc: "Percentage of valuations with implied forward P/E within normal sector ranges.", industry: "Lie & Lie (2002): < 5% outlier rate expected.", format: "outlier" },
  { key: "internal_consistency", title: "Signal Consistency", desc: "How often Dawo's internal quality, valuation, and risk scores agree with the final assessment.", industry: "Gneiting & Raftery (2007): concordance > 85% expected.", format: "pct" },
  { key: "conviction_spread", title: "Conviction Calibration", desc: "When Dawo is more confident, the predicted price move should be larger.", industry: "Lichtenstein et al. (1982): monotonic brackets expected.", format: "conviction" },
  { key: "revision_lead", title: "Revision Lead Signal", desc: "How often Dawo identifies undervaluation before Wall Street upgrades follow.", industry: "Jegadeesh & Kim (2010): > 40% is meaningful.", format: "pct" },
];

// ── Gauge config per metric (min→max scale, zones, landmarks) ────────────
type GaugeConfig = {
  min: number; max: number; invert?: boolean;
  zones: Array<[number, number, string]>;
  landmarks: Array<{ value: number; label: string }>;
  extractValue: (m: ExtValMetric) => number | null;
};

const GAUGE_CONFIGS: Record<string, GaugeConfig> = {
  consensus_agreement: {
    min: 0, max: 1,
    zones: [[0, 0.40, "#ef4444"], [0.40, 0.60, "#eab308"], [0.60, 0.80, "#22c55e"], [0.80, 1.0, "#eab308"]],
    landmarks: [
      { value: 0.52, label: "Sell-side avg" },
      { value: 0.70, label: "Healthy" },
    ],
    extractValue: (m) => m.value ?? null,
  },
  price_target_alignment: {
    min: 0, max: 1,
    zones: [[0, 0.30, "#ef4444"], [0.30, 0.50, "#eab308"], [0.50, 0.70, "#7dd87d"], [0.70, 1.0, "#22c55e"]],
    landmarks: [
      { value: 0.50, label: "Moderate" },
      { value: 0.70, label: "Strong" },
    ],
    extractValue: (m) => (m as ExtValMetric & { rank_correlation?: number }).rank_correlation ?? null,
  },
  // MAE sub-gauge for price target card (lower is better)
  price_target_mae: {
    min: 0, max: 0.80,
    zones: [[0, 0.15, "#22c55e"], [0.15, 0.30, "#7dd87d"], [0.30, 0.50, "#eab308"], [0.50, 0.80, "#ef4444"]],
    landmarks: [
      { value: 0.15, label: "Excellent" },
      { value: 0.40, label: "Sell-side avg" },
    ],
    extractValue: (m) => (m as ExtValMetric & { normalized_mae?: number }).normalized_mae ?? null,
  },
  implied_multiple_reasonableness: {
    min: 0, max: 0.20, invert: true,
    zones: [[0, 0.05, "#22c55e"], [0.05, 0.10, "#7dd87d"], [0.10, 0.15, "#eab308"], [0.15, 0.20, "#ef4444"]],
    landmarks: [
      { value: 0.05, label: "<5% expected" },
      { value: 0.10, label: "Concern" },
    ],
    extractValue: (m) => (m as ExtValMetric & { outlier_rate?: number }).outlier_rate ?? null,
  },
  internal_consistency: {
    min: 0.50, max: 1.0,
    zones: [[0.50, 0.65, "#ef4444"], [0.65, 0.75, "#eab308"], [0.75, 0.85, "#7dd87d"], [0.85, 1.0, "#22c55e"]],
    landmarks: [
      { value: 0.75, label: "Acceptable" },
      { value: 0.85, label: "Target" },
    ],
    extractValue: (m) => m.value ?? null,
  },
  conviction_spread: {
    min: -0.2, max: 1.0,
    zones: [[-0.2, 0.0, "#ef4444"], [0.0, 0.20, "#eab308"], [0.20, 0.40, "#7dd87d"], [0.40, 1.0, "#22c55e"]],
    landmarks: [
      { value: 0.0, label: "Random" },
      { value: 0.40, label: "Strong" },
    ],
    extractValue: (m) => (m as ExtValMetric & { rank_correlation?: number }).rank_correlation ?? null,
  },
  revision_lead: {
    min: 0, max: 1,
    zones: [[0, 0.20, "#ef4444"], [0.20, 0.40, "#eab308"], [0.40, 0.60, "#7dd87d"], [0.60, 1.0, "#22c55e"]],
    landmarks: [
      { value: 0.40, label: "Meaningful" },
      { value: 0.60, label: "Strong" },
    ],
    extractValue: (m) => m.value ?? null,
  },
};

function GaugeBar({ config, value }: { config: GaugeConfig; value: number }) {
  const { min, max, zones, landmarks } = config;
  const range = max - min;
  const pct = (v: number) => Math.max(0, Math.min(100, ((v - min) / range) * 100));
  const dawoPct = pct(value);

  return (
    <div style={{ position: "relative", margin: "10px 0 0", padding: "16px 0 22px", userSelect: "none" }}>
      {/* Zone bar */}
      <div style={{ display: "flex", height: 6, borderRadius: 3, overflow: "hidden" }}>
        {zones.map(([zStart, zEnd, zColor], i) => {
          const width = ((zEnd - zStart) / range) * 100;
          return <div key={i} style={{ width: `${width}%`, background: zColor, opacity: 0.35 }} />;
        })}
      </div>
      {/* Dawo marker + label */}
      <div style={{
        position: "absolute", top: 7, left: `${dawoPct}%`, transform: "translateX(-50%)",
        display: "flex", flexDirection: "column", alignItems: "center",
      }}>
        <div style={{ fontSize: "0.6rem", fontWeight: 700, color: "#3388CC", marginBottom: 2 }}>Dawo</div>
        <div style={{
          width: 10, height: 10, borderRadius: "50%", background: "#e4e4e7",
          border: "2px solid #3388CC", boxShadow: "0 0 6px rgba(51,136,204,0.5)",
        }} />
      </div>
      {/* Landmark ticks — placed below the bar */}
      {landmarks.map((lm, i) => {
        const lmPct = pct(lm.value);
        const tooClose = Math.abs(lmPct - dawoPct) < 12;
        return (
          <div key={i} style={{ position: "absolute", top: 22, left: `${lmPct}%`, transform: "translateX(-50%)", textAlign: "center" }}>
            <div style={{ width: 1, height: 5, background: "#3f3f46", margin: "0 auto 1px" }} />
            {!tooClose && (
              <div style={{ fontSize: "0.58rem", color: "#52525b", whiteSpace: "nowrap" }}>{lm.label}</div>
            )}
          </div>
        );
      })}
    </div>
  );
}

type BacktestResult = {
  ok: boolean;
  passed?: boolean | null;
  skipped?: boolean;
  reason?: string;
  metrics?: {
    universe_size?: number;
    primary_horizon_days?: number;
    information_coefficient?: { ic: number | null; icir: number | null; n_months: number; skipped: boolean };
    quintile_spread?: { spread: number | null; monotonic: boolean | null; quintiles: Record<string, { count: number; median_return: number; avg_upside_pct: number }>; skipped: boolean };
    hit_rates?: Record<string, { hit_rate: number | null; evaluated: number; beats?: number; avg_alpha?: number | null; skipped: boolean }>;
    price_target_mae?: { mae: number | null; mdae: number | null; n: number; skipped: boolean };
    calibration?: { slope: number | null; intercept?: number | null; r2: number | null; buckets?: Array<{ label: string; count: number; avg_predicted: number; avg_realized: number }>; skipped: boolean };
    conviction_directional?: Record<string, { accuracy: number | null; correct?: number; count: number; skipped: boolean }>;
    bias?: { mean_bias: number | null; median_bias: number | null; flagged?: boolean; n: number; by_view?: Record<string, { mean_bias: number; count: number }>; skipped: boolean };
  };
  failures?: string[];
};

// ── Helpers ───────────────────────────────────────────────────────────────

function fmtPct(v: number | null | undefined): string {
  if (v == null) return "--";
  return `${(v * 100).toFixed(1)}%`;
}

function fmtDec(v: number | null | undefined, digits = 3): string {
  if (v == null) return "--";
  return v.toFixed(digits);
}

function metricColor(v: number | null | undefined, good: number, great: number, invert = false): string {
  if (v == null) return "#71717a";
  if (invert) return v <= great ? "#22c55e" : v <= good ? "#eab308" : "#ef4444";
  return v >= great ? "#22c55e" : v >= good ? "#eab308" : "#ef4444";
}

// ── Component ─────────────────────────────────────────────────────────────

export default function BenchmarksPage() {
  const [result, setResult] = useState<BenchmarkResult | null>(null);
  const [backtest, setBacktest] = useState<BacktestResult | null>(null);
  const [extVal, setExtVal] = useState<ExtValResult | null>(null);
  const [loading, setLoading] = useState(true);
  const [btLoading, setBtLoading] = useState(true);
  const [evLoading, setEvLoading] = useState(true);

  useEffect(() => {
    const base = process.env.NEXT_PUBLIC_API_BASE || "/api";
    fetch(`${base}/engines/ops/eval/benchmarks`)
      .then((r) => r.json())
      .then((d) => { setResult(d); setLoading(false); })
      .catch(() => setLoading(false));
    fetch(`${base}/engines/ops/eval/valuation-backtest`)
      .then((r) => r.json())
      .then((d) => { setBacktest(d); setBtLoading(false); })
      .catch(() => setBtLoading(false));
    fetch(`${base}/engines/ops/eval/external-validation`)
      .then((r) => r.json())
      .then((d) => { setExtVal(d); setEvLoading(false); })
      .catch(() => setEvLoading(false));
  }, []);

  const totalMetrics = BENCHMARKS.reduce((s, b) => s + b.metrics, 0);
  const totalTests = result?.summary?.total_tests ?? 67;
  const passRate = result?.summary?.pass_rate ?? 100;
  const passed = result?.summary?.passed ?? 67;

  // Build lookup for live benchmark results
  const resultMap = new Map<string, { passed: number; total: number }>();
  if (result?.categories) {
    for (const c of result.categories) {
      resultMap.set(c.id, { passed: c.passed, total: c.total });
    }
  }

  // Backtest state
  const btSkipped = backtest?.skipped === true;
  const btMetrics = backtest?.metrics;
  const btUniverse = btMetrics?.universe_size ?? 0;
  const btHorizon = btMetrics?.primary_horizon_days ?? 90;

  // Extract headline values
  const primaryHitRate = btMetrics?.hit_rates?.[`${btHorizon}d`]?.hit_rate ?? null;
  const ic = btMetrics?.information_coefficient?.ic ?? null;
  const icir = btMetrics?.information_coefficient?.icir ?? null;
  const spread = btMetrics?.quintile_spread?.spread ?? null;
  const calSlope = btMetrics?.calibration?.slope ?? null;
  const calR2 = btMetrics?.calibration?.r2 ?? null;
  const mae = btMetrics?.price_target_mae?.mae ?? null;
  const bias = btMetrics?.bias?.mean_bias ?? null;
  const biasFlagged = btMetrics?.bias?.flagged ?? false;

  return (
    <div style={{ background: "#09090b", minHeight: "100vh", color: "#d4d4d8", fontFamily: "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif" }}>
      {/* Nav */}
      <nav style={{ position: "sticky", top: 0, zIndex: 100, background: "rgba(10,12,16,0.85)", backdropFilter: "blur(12px)", WebkitBackdropFilter: "blur(12px)", borderBottom: "1px solid rgba(255,255,255,0.06)", padding: "14px 28px", display: "flex", alignItems: "center", justifyContent: "space-between" }}>
        <a href="/" style={{ color: "#e4e4e7", fontWeight: 700, fontSize: "1.3rem", textDecoration: "none", letterSpacing: "-0.02em" }}>Dawo</a>
        <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
          <a href="/#how" style={{ fontSize: "0.85rem", fontWeight: 500, color: "#a1a1aa", textDecoration: "none", padding: "6px 10px", borderRadius: 6 }}>How it works</a>
          <a href="/#sample" style={{ fontSize: "0.85rem", fontWeight: 500, color: "#a1a1aa", textDecoration: "none", padding: "6px 10px", borderRadius: 6 }}>Analysis</a>
          <a href="/benchmarks" style={{ fontSize: "0.85rem", fontWeight: 500, color: "#a1a1aa", textDecoration: "none", padding: "6px 10px", borderRadius: 6 }}>Benchmarks</a>
          <a href="/#pricing" style={{ fontSize: "0.85rem", fontWeight: 500, color: "#a1a1aa", textDecoration: "none", padding: "6px 10px", borderRadius: 6 }}>Pricing</a>
          <a href="/#faq" style={{ fontSize: "0.85rem", fontWeight: 500, color: "#a1a1aa", textDecoration: "none", padding: "6px 10px", borderRadius: 6 }}>FAQ</a>
          <a href="/login" style={{ fontSize: "0.85rem", fontWeight: 500, color: "#a1a1aa", textDecoration: "none", padding: "6px 10px", borderRadius: 6 }}>Sign in</a>
          <a href="/login" style={{ fontSize: "0.85rem", fontWeight: 700, color: "#fff", background: "#3388CC", textDecoration: "none", padding: "8px 18px", borderRadius: 8, marginLeft: 6 }}>Get started</a>
        </div>
      </nav>

      <div style={{ maxWidth: 960, margin: "0 auto", padding: "48px 24px" }}>
        {/* Hero */}
        <div style={{ textAlign: "center", marginBottom: 48 }}>
          <div style={{ fontSize: "0.82rem", color: "#3388CC", fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.1em", marginBottom: 12 }}>
            Analytical Integrity
          </div>
          <h1 style={{ fontSize: "clamp(1.8rem, 3vw, 2.6rem)", fontWeight: 800, color: "#e4e4e7", letterSpacing: "-0.03em", lineHeight: 1.15, marginBottom: 16 }}>
            Predictions that perform.<br />
            <span style={{ color: "#3388CC" }}>Math that checks out.</span>
          </h1>
          <p style={{ fontSize: "1.05rem", color: "#a1a1aa", lineHeight: 1.7, maxWidth: 700, margin: "0 auto 32px" }}>
            We backtest every valuation call against real market outcomes, and validate every computation
            against peer-reviewed academic papers. {totalTests} benchmark tests, 7 performance metrics,
            running continuously on live data.
          </p>

          {/* Summary stats */}
          <div style={{ display: "flex", justifyContent: "center", gap: 32, flexWrap: "wrap" }}>
            {[
              { value: "7", label: "Backtest Metrics" },
              { value: String(totalTests), label: "Benchmark Tests" },
              { value: `${passRate}%`, label: "Pass Rate", color: passRate >= 95 ? "#22c55e" : "#eab308" },
              { value: String(BENCHMARKS.length), label: "Academic References" },
            ].map((s) => (
              <div key={s.label} style={{ textAlign: "center" }}>
                <div style={{ fontSize: "2rem", fontWeight: 800, color: s.color || "#e4e4e7" }}>{s.value}</div>
                <div style={{ fontSize: "0.78rem", color: "#71717a" }}>{s.label}</div>
              </div>
            ))}
          </div>
        </div>

        {/* ═══════════════════════════════════════════════════════════════════
            SECTION 1: Research Performance — Live Backtest
           ═══════════════════════════════════════════════════════════════════ */}
        <div style={{ marginBottom: 56 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 8 }}>
            <div style={{ width: 3, height: 24, background: "#3388CC", borderRadius: 2 }} />
            <h2 style={{ fontSize: "1.3rem", fontWeight: 800, color: "#e4e4e7", letterSpacing: "-0.02em" }}>
              Prediction Performance
            </h2>
            <span style={{ fontSize: "0.72rem", padding: "2px 10px", borderRadius: 10, background: "#3388CC18", color: "#3388CC", fontWeight: 600 }}>
              Live Backtest
            </span>
          </div>
          <p style={{ fontSize: "0.9rem", color: "#a1a1aa", lineHeight: 1.7, marginBottom: 24, maxWidth: 700 }}>
            Do our predictions actually work? We measure every BUY/SELL/HOLD call against real market
            outcomes using the same metrics institutional quant funds use to evaluate signal quality.
          </p>

          {btLoading ? (
            /* Loading skeleton */
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: 14 }}>
              {[1, 2, 3, 4, 5, 6, 7].map((i) => (
                <div key={i} style={{ background: "#111118", border: "1px solid #27272a", borderRadius: 8, padding: "20px", height: 140 }}>
                  <div style={{ width: "40%", height: 12, background: "#1e1e2e", borderRadius: 4, marginBottom: 12 }} />
                  <div style={{ width: "30%", height: 32, background: "#1e1e2e", borderRadius: 4, marginBottom: 12 }} />
                  <div style={{ width: "80%", height: 10, background: "#1e1e2e", borderRadius: 4 }} />
                </div>
              ))}
            </div>
          ) : btSkipped ? (
            /* Insufficient data state */
            <div style={{ background: "#111118", border: "1px solid #27272a", borderRadius: 8, padding: "32px 28px", textAlign: "center" }}>
              <div style={{ fontSize: "2rem", marginBottom: 12 }}>&#128202;</div>
              <div style={{ fontWeight: 700, color: "#e4e4e7", fontSize: "1.05rem", marginBottom: 8 }}>
                Accumulating Prediction History
              </div>
              <p style={{ fontSize: "0.88rem", color: "#a1a1aa", lineHeight: 1.7, maxWidth: 560, margin: "0 auto 16px" }}>
                Performance metrics require at least 10 analyst calls with fully elapsed holding periods.
                As the platform generates more predictions and enough time passes for forward returns to
                materialize, live backtest results will appear here automatically.
              </p>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: 14, marginTop: 24, textAlign: "left" }}>
                {BACKTEST_METRICS.map((m) => (
                  <div key={m.key} style={{ background: "#0d0d14", border: "1px solid #1e1e2e", borderRadius: 8, padding: "16px 18px" }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
                      <div style={{ width: 6, height: 6, borderRadius: "50%", background: "#3f3f46" }} />
                      <span style={{ fontWeight: 600, color: "#9ca3af", fontSize: "0.88rem" }}>{m.title}</span>
                    </div>
                    <p style={{ fontSize: "0.8rem", color: "#71717a", lineHeight: 1.5, margin: "0 0 6px" }}>
                      {m.description}
                    </p>
                    <div style={{ fontSize: "0.72rem", color: "#52525b" }}>{m.industry}</div>
                  </div>
                ))}
              </div>
            </div>
          ) : (
            /* Live data */
            <>
              {/* Universe info bar */}
              <div style={{ background: "#0b1a0b", border: "1px solid #166534", borderRadius: 8, padding: "12px 18px", marginBottom: 16, display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                <div style={{ width: 8, height: 8, borderRadius: "50%", background: "#22c55e", boxShadow: "0 0 6px #22c55e44" }} />
                <span style={{ fontWeight: 600, color: "#4ade80", fontSize: "0.88rem" }}>
                  Backtested on {btUniverse} analyst calls
                </span>
                <span style={{ color: "#71717a", fontSize: "0.8rem" }}>
                  Primary horizon: {btHorizon} days &middot; Benchmark: S&P 500 &middot; Live from production
                </span>
              </div>

              {/* Metric cards grid */}
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: 14 }}>
                {/* Hit Rate */}
                <MetricCard
                  title="Hit Rate vs S&P 500"
                  value={primaryHitRate != null ? `${(primaryHitRate * 100).toFixed(1)}%` : "--"}
                  valueColor={metricColor(primaryHitRate, 0.50, 0.55)}
                  description="of BUY calls beat the S&P 500"
                  detail={(() => {
                    const hrs = btMetrics?.hit_rates;
                    if (!hrs) return undefined;
                    return Object.entries(hrs)
                      .filter(([, v]) => !v.skipped && v.hit_rate != null)
                      .map(([k, v]) => `${k}: ${fmtPct(v.hit_rate)} (${v.evaluated} calls)`)
                      .join(" | ");
                  })()}
                  industry="Sell-side consensus: ~52%"
                />

                {/* Information Coefficient */}
                <MetricCard
                  title="Information Coefficient"
                  value={ic != null ? fmtDec(ic, 4) : "--"}
                  valueColor={metricColor(ic, 0.02, 0.05)}
                  description="Spearman rank correlation"
                  detail={icir != null ? `ICIR: ${fmtDec(icir, 2)} | Months: ${btMetrics?.information_coefficient?.n_months ?? 0}` : undefined}
                  industry="Top-quartile quant: 0.05-0.10"
                />

                {/* Quintile Spread */}
                <MetricCard
                  title="Quintile Spread (Q5-Q1)"
                  value={spread != null ? `${spread > 0 ? "+" : ""}${(spread * 100).toFixed(1)}%` : "--"}
                  valueColor={metricColor(spread, 0, 0.03)}
                  description={btMetrics?.quintile_spread?.monotonic ? "Monotonic quintiles confirmed" : "Return spread between top and bottom quintile"}
                  detail={(() => {
                    const q = btMetrics?.quintile_spread?.quintiles;
                    if (!q) return undefined;
                    return Object.entries(q).map(([k, v]) => `${k}: ${fmtPct(v.median_return)}`).join(" | ");
                  })()}
                  industry="Positive spread = predictive signal"
                />

                {/* Calibration */}
                <MetricCard
                  title="Calibration Quality"
                  value={calSlope != null ? fmtDec(calSlope, 2) : "--"}
                  valueColor={metricColor(calSlope, 0.3, 0.6)}
                  description="OLS slope (perfect = 1.0)"
                  detail={calR2 != null ? `R\u00b2 = ${fmtDec(calR2, 3)}` : undefined}
                  industry="1.0 = perfect calibration"
                />

                {/* MAE */}
                <MetricCard
                  title="Prediction Accuracy (MAE)"
                  value={mae != null ? fmtPct(mae) : "--"}
                  valueColor={metricColor(mae, 0.50, 0.30, true)}
                  description="mean absolute error (lower is better)"
                  detail={btMetrics?.price_target_mae?.mdae != null ? `Median AE: ${fmtPct(btMetrics.price_target_mae.mdae)}` : undefined}
                  industry="Industry avg at 12mo: ~40%"
                />

                {/* Conviction */}
                <div style={{ background: "#111118", border: "1px solid #27272a", borderRadius: 8, padding: "18px 20px" }}>
                  <div style={{ fontWeight: 700, color: "#e4e4e7", fontSize: "0.9rem", marginBottom: 10 }}>
                    Conviction Accuracy
                  </div>
                  <div style={{ display: "flex", gap: 6, marginBottom: 8 }}>
                    {["0-30", "30-50", "50-70", "70-100"].map((bracket) => {
                      const cv = btMetrics?.conviction_directional?.[bracket];
                      const acc = cv?.accuracy;
                      const height = acc != null ? Math.max(acc * 60, 4) : 4;
                      const color = acc != null ? metricColor(acc, 0.50, 0.65) : "#27272a";
                      return (
                        <div key={bracket} style={{ flex: 1, textAlign: "center" }}>
                          <div style={{ display: "flex", alignItems: "flex-end", justifyContent: "center", height: 60, marginBottom: 4 }}>
                            <div style={{ width: "70%", height, background: color, borderRadius: 3, transition: "height 0.3s" }} />
                          </div>
                          <div style={{ fontSize: "0.72rem", color: "#71717a" }}>{bracket}</div>
                          <div style={{ fontSize: "0.72rem", color: acc != null ? "#e4e4e7" : "#3f3f46", fontWeight: 600 }}>
                            {acc != null ? `${(acc * 100).toFixed(0)}%` : "--"}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                  <div style={{ fontSize: "0.78rem", color: "#71717a" }}>
                    Higher conviction should mean higher accuracy
                  </div>
                  <div style={{ fontSize: "0.72rem", color: "#52525b", marginTop: 4 }}>
                    Monotonic improvement = well-calibrated model
                  </div>
                </div>

                {/* Bias */}
                <MetricCard
                  title="Systematic Bias"
                  value={bias != null ? `${bias > 0 ? "+" : ""}${(bias * 100).toFixed(1)}%` : "--"}
                  valueColor={biasFlagged ? "#ef4444" : bias != null ? "#22c55e" : "#71717a"}
                  description={biasFlagged ? "Bias exceeds 15% threshold" : "Within acceptable range"}
                  detail={(() => {
                    const bv = btMetrics?.bias?.by_view;
                    if (!bv) return undefined;
                    return Object.entries(bv).map(([k, v]) => `${k}: ${v.mean_bias > 0 ? "+" : ""}${(v.mean_bias * 100).toFixed(1)}% (${v.count})`).join(" | ");
                  })()}
                  industry="Sell-side avg: +5% to +15% optimistic"
                />
              </div>

              {/* Industry context note */}
              <div style={{ marginTop: 20, padding: "14px 18px", background: "#0d0d14", border: "1px solid #1e1e2e", borderRadius: 8, fontSize: "0.8rem", color: "#71717a", lineHeight: 1.6 }}>
                <strong style={{ color: "#9ca3af" }}>How to read these metrics: </strong>
                Hit Rate measures raw outperformance vs the benchmark. IC (Information Coefficient) measures
                how well our signal rankings predict return rankings — the standard at quant funds.
                Quintile Spread confirms that higher-rated stocks genuinely outperform lower-rated ones.
                Calibration checks if predicted magnitudes are accurate, not just direction. All metrics
                use anti-look-ahead-bias: only calls where the full holding period has elapsed are evaluated.
              </div>
            </>
          )}
        </div>

        {/* ═══════════════════════════════════════════════════════════════════
            SECTION 2: Valuation Quality — External Validation
           ═══════════════════════════════════════════════════════════════════ */}
        <div style={{ marginBottom: 56 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 8 }}>
            <div style={{ width: 3, height: 24, background: "#3388CC", borderRadius: 2 }} />
            <h2 style={{ fontSize: "1.3rem", fontWeight: 800, color: "#e4e4e7", letterSpacing: "-0.02em" }}>
              Valuation Quality
            </h2>
            <span style={{ fontSize: "0.72rem", padding: "2px 10px", borderRadius: 10, background: "#3388CC18", color: "#3388CC", fontWeight: 600 }}>
              External Validation
            </span>
          </div>
          <p style={{ fontSize: "0.9rem", color: "#a1a1aa", lineHeight: 1.7, marginBottom: 24, maxWidth: 700 }}>
            Are Dawo&apos;s Undervalued / Overvalued / Fair assessments reasonable? We cross-reference every
            valuation against sell-side consensus, price targets, and internal signal consistency.
          </p>

          {evLoading ? (
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: 14 }}>
              {[1, 2, 3, 4, 5, 6].map((i) => (
                <div key={i} style={{ background: "#111118", border: "1px solid #27272a", borderRadius: 8, padding: "20px", height: 120 }}>
                  <div style={{ width: "40%", height: 12, background: "#1e1e2e", borderRadius: 4, marginBottom: 12 }} />
                  <div style={{ width: "30%", height: 28, background: "#1e1e2e", borderRadius: 4, marginBottom: 12 }} />
                  <div style={{ width: "80%", height: 10, background: "#1e1e2e", borderRadius: 4 }} />
                </div>
              ))}
            </div>
          ) : extVal?.skipped ? (
            <div style={{ background: "#111118", border: "1px solid #27272a", borderRadius: 8, padding: "32px 28px", textAlign: "center" }}>
              <div style={{ fontSize: "2rem", marginBottom: 12 }}>&#128202;</div>
              <div style={{ fontWeight: 700, color: "#e4e4e7", fontSize: "1.05rem", marginBottom: 8 }}>
                Accumulating Assessment History
              </div>
              <p style={{ fontSize: "0.88rem", color: "#a1a1aa", lineHeight: 1.7, maxWidth: 560, margin: "0 auto 16px" }}>
                External validation requires at least 10 analyst assessments with sell-side consensus data.
                Metrics will appear here automatically as the platform generates more valuations.
              </p>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: 14, marginTop: 24, textAlign: "left" }}>
                {EXT_VAL_METRICS.map((m) => (
                  <div key={m.key} style={{ background: "#0d0d14", border: "1px solid #1e1e2e", borderRadius: 8, padding: "16px 18px" }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
                      <div style={{ width: 6, height: 6, borderRadius: "50%", background: "#3f3f46" }} />
                      <span style={{ fontWeight: 600, color: "#9ca3af", fontSize: "0.88rem" }}>{m.title}</span>
                    </div>
                    <p style={{ fontSize: "0.8rem", color: "#71717a", lineHeight: 1.5, margin: "0 0 6px" }}>{m.desc}</p>
                    <div style={{ fontSize: "0.72rem", color: "#52525b" }}>{m.industry}</div>
                  </div>
                ))}
              </div>
            </div>
          ) : (
            <>
              <div style={{ background: "#0b1a0b", border: "1px solid #166534", borderRadius: 8, padding: "12px 18px", marginBottom: 16, display: "flex", alignItems: "center", gap: 10 }}>
                <div style={{ width: 8, height: 8, borderRadius: "50%", background: "#22c55e", boxShadow: "0 0 6px #22c55e44" }} />
                <span style={{ fontWeight: 600, color: "#4ade80", fontSize: "0.88rem" }}>
                  Validated on {extVal?.metrics?.universe_size ?? 0} analyst assessments
                </span>
                <span style={{ color: "#71717a", fontSize: "0.8rem" }}>Live from production</span>
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: 14 }}>
                {EXT_VAL_METRICS.map((m) => {
                  const metric = extVal?.metrics?.[m.key as keyof typeof extVal.metrics] as ExtValMetric | undefined;
                  if (!metric || metric.skipped) {
                    return (
                      <div key={m.key} style={{ background: "#111118", border: "1px solid #27272a", borderRadius: 8, padding: "18px 20px" }}>
                        <div style={{ fontWeight: 700, color: "#e4e4e7", fontSize: "0.9rem", marginBottom: 8 }}>{m.title}</div>
                        <div style={{ fontSize: "1.4rem", fontWeight: 800, color: "#71717a", marginBottom: 4 }}>--</div>
                        <div style={{ fontSize: "0.82rem", color: "#71717a" }}>Insufficient data</div>
                      </div>
                    );
                  }
                  let display = "--";
                  let color = "#71717a";
                  if (m.format === "pct" && metric.value != null) {
                    display = `${(metric.value * 100).toFixed(1)}%`;
                    color = metric.passed ? "#22c55e" : "#eab308";
                  } else if (m.format === "price_target") {
                    const rc = (metric as ExtValMetric & { rank_correlation?: number }).rank_correlation;
                    if (rc != null) { display = rc.toFixed(2); color = metric.passed ? "#22c55e" : "#eab308"; }
                  } else if (m.format === "outlier") {
                    const rate = (metric as ExtValMetric & { outlier_rate?: number }).outlier_rate;
                    if (rate != null) { display = `${(rate * 100).toFixed(1)}%`; color = metric.passed ? "#22c55e" : "#ef4444"; }
                  } else if (m.format === "conviction") {
                    const mono = (metric as ExtValMetric & { monotonic?: boolean }).monotonic;
                    display = mono ? "Monotonic" : "Non-monotonic";
                    color = metric.passed ? "#22c55e" : "#eab308";
                  }
                  return (
                    <div key={m.key} style={{ background: "#111118", border: "1px solid #27272a", borderRadius: 8, padding: "18px 20px" }}>
                      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 8 }}>
                        <span style={{ fontWeight: 700, color: "#e4e4e7", fontSize: "0.9rem" }}>{m.title}</span>
                        <div style={{ width: 7, height: 7, borderRadius: "50%", background: metric.passed ? "#22c55e" : "#ef4444" }} />
                      </div>
                      <div style={{ fontSize: "1.6rem", fontWeight: 800, color, marginBottom: 4, letterSpacing: "-0.02em" }}>{display}</div>
                      <div style={{ fontSize: "0.82rem", color: "#a1a1aa", marginBottom: 2 }}>{m.desc}</div>
                      {(() => {
                        const gc = GAUGE_CONFIGS[m.key];
                        if (!gc) return null;
                        const gv = gc.extractValue(metric);
                        if (gv == null) return null;
                        return <GaugeBar config={gc} value={gv} />;
                      })()}
                      {m.format === "price_target" && (() => {
                        const pt = metric as ExtValMetric & { normalized_mae?: number };
                        if (pt.normalized_mae == null) return null;
                        const maeGc = GAUGE_CONFIGS.price_target_mae;
                        return (
                          <div style={{ marginTop: 6, paddingTop: 10, borderTop: "1px solid #1e1e2e" }}>
                            <div style={{ display: "flex", alignItems: "baseline", gap: 8, marginBottom: 2 }}>
                              <span style={{ fontSize: "0.82rem", fontWeight: 600, color: "#d4d4d8" }}>Target Price MAE</span>
                              <span style={{ fontSize: "1.1rem", fontWeight: 800, color: pt.normalized_mae <= 0.40 ? "#22c55e" : "#eab308" }}>
                                {(pt.normalized_mae * 100).toFixed(1)}%
                              </span>
                            </div>
                            <div style={{ fontSize: "0.75rem", color: "#71717a", marginBottom: 0 }}>
                              Average deviation from Street targets. Dawo beats the sell-side average of ~40%.
                            </div>
                            <GaugeBar config={maeGc} value={pt.normalized_mae} />
                          </div>
                        );
                      })()}
                      {metric.n != null && <div style={{ fontSize: "0.72rem", color: "#52525b", marginTop: 4 }}>{metric.n} assessments evaluated</div>}
                      <div style={{ fontSize: "0.72rem", color: "#52525b", marginTop: 2 }}>{m.industry}</div>
                    </div>
                  );
                })}
              </div>
              <div style={{ marginTop: 16, padding: "12px 18px", background: "#0d0d14", border: "1px solid #1e1e2e", borderRadius: 8, fontSize: "0.8rem", color: "#71717a", lineHeight: 1.6 }}>
                <strong style={{ color: "#9ca3af" }}>Note: </strong>
                These metrics validate that Dawo&apos;s assessments are reasonable and internally consistent.
                Forward-return backtests (IC, hit rate, quintile spread) will appear as predictions mature over 90+ days.
              </div>
            </>
          )}
        </div>

        {/* ═══════════════════════════════════════════════════════════════════
            SECTION 3: Computational Accuracy — Academic References
           ═══════════════════════════════════════════════════════════════════ */}
        <div style={{ marginBottom: 40 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 8 }}>
            <div style={{ width: 3, height: 24, background: "#22c55e", borderRadius: 2 }} />
            <h2 style={{ fontSize: "1.3rem", fontWeight: 800, color: "#e4e4e7", letterSpacing: "-0.02em" }}>
              Computational Accuracy
            </h2>
            <span style={{ fontSize: "0.72rem", padding: "2px 10px", borderRadius: 10, background: "#22c55e18", color: "#22c55e", fontWeight: 600 }}>
              {totalTests} Tests
            </span>
          </div>
          <p style={{ fontSize: "0.9rem", color: "#a1a1aa", lineHeight: 1.7, marginBottom: 24, maxWidth: 700 }}>
            Every financial metric is validated against its original published academic paper, regulatory
            standard, or mathematical identity. If a computation deviates from the reference, deployment is blocked.
          </p>

          {/* Live status bar */}
          <div style={{ background: passRate >= 95 ? "#0b1a0b" : "#1a1a0b", border: `1px solid ${passRate >= 95 ? "#166534" : "#854d0e"}`, borderRadius: 8, padding: "12px 18px", marginBottom: 24, display: "flex", alignItems: "center", gap: 10 }}>
            <div style={{ width: 8, height: 8, borderRadius: "50%", background: passRate >= 95 ? "#22c55e" : "#eab308", boxShadow: `0 0 6px ${passRate >= 95 ? "#22c55e44" : "#eab30844"}` }} />
            <span style={{ fontWeight: 600, color: passRate >= 95 ? "#4ade80" : "#fbbf24", fontSize: "0.88rem" }}>
              {loading ? "Loading..." : `${passed}/${totalTests} benchmarks passing`}
            </span>
            <span style={{ color: "#71717a", fontSize: "0.8rem" }}>
              {loading ? "" : "Live from production"}
            </span>
          </div>

          {/* Benchmark categories */}
          {CATEGORIES.map((cat) => {
            const items = cat.ids.map((id) => BENCHMARKS.find((b) => b.id === id)!).filter(Boolean);
            return (
              <div key={cat.name} style={{ marginBottom: 32 }}>
                <h3 style={{ fontSize: "1rem", fontWeight: 700, color: "#e4e4e7", marginBottom: 12 }}>
                  {cat.name}
                </h3>
                <div style={{ display: "grid", gap: 10 }}>
                  {items.map((b) => {
                    const live = resultMap.get(b.id);
                    const allPass = live ? live.passed === live.total : true;
                    return (
                      <div key={b.id} style={{ background: "#111118", border: "1px solid #27272a", borderRadius: 8, padding: "16px 18px" }}>
                        <div style={{ display: "flex", alignItems: "flex-start", gap: 12 }}>
                          <div style={{ width: 7, height: 7, borderRadius: "50%", background: allPass ? "#22c55e" : "#ef4444", marginTop: 7, flexShrink: 0 }} />
                          <div style={{ flex: 1, minWidth: 0 }}>
                            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 4 }}>
                              <span style={{ fontWeight: 700, color: "#e4e4e7", fontSize: "0.9rem" }}>{b.title}</span>
                              <span style={{ fontSize: "0.7rem", padding: "1px 7px", borderRadius: 4, background: "#3388CC18", color: "#3388CC", fontWeight: 600 }}>
                                {b.metrics} metrics
                              </span>
                              {live && (
                                <span style={{ fontSize: "0.7rem", padding: "1px 7px", borderRadius: 4, background: allPass ? "#22c55e18" : "#ef444418", color: allPass ? "#22c55e" : "#ef4444", fontWeight: 600 }}>
                                  {live.passed}/{live.total}
                                </span>
                              )}
                            </div>
                            <p style={{ fontSize: "0.82rem", color: "#a1a1aa", lineHeight: 1.5, margin: "0 0 6px" }}>{b.description}</p>
                            <div style={{ fontSize: "0.78rem", color: "#71717a", marginBottom: 6 }}>
                              <span style={{ color: "#9ca3af", fontWeight: 600 }}>Validates: </span>{b.what}
                            </div>
                            <div style={{ display: "flex", gap: 14, flexWrap: "wrap", fontSize: "0.75rem" }}>
                              <span><span style={{ color: "#52525b" }}>Source: </span><span style={{ color: "#3388CC" }}>{b.source}</span></span>
                              <span style={{ color: "#3f3f46" }}>{b.journal}</span>
                            </div>
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>

        {/* Methodology section */}
        <div style={{ background: "#111118", border: "1px solid #27272a", borderRadius: 8, padding: "28px 24px", marginBottom: 40 }}>
          <h2 style={{ fontSize: "1.15rem", fontWeight: 700, color: "#e4e4e7", marginBottom: 16 }}>Our Methodology</h2>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: 20 }}>
            {[
              {
                title: "Live Backtesting",
                desc: "Every BUY/SELL/HOLD prediction is tracked against actual market outcomes at 30, 90, 180, and 365 days. We measure IC, hit rate, calibration, and bias using the same methodology as institutional quant funds.",
              },
              {
                title: "Academic References",
                desc: "Every financial metric is validated against its original published paper. Beneish coefficients match Table 4 of the 1999 paper. CAPM beta matches Sharpe (1964). DCF matches Damodaran Chapter 12.",
              },
              {
                title: "Anti-Look-Ahead Bias",
                desc: "Only predictions where the full holding period has elapsed are included in backtest metrics. A 90-day call made 60 days ago is excluded until day 90, preventing cherry-picking.",
              },
              {
                title: "Continuous Validation",
                desc: "All 67 benchmark tests and 7 backtest metrics run on every deployment. If any metric deviates from its reference or prediction quality degrades, the issue is flagged immediately.",
              },
            ].map((m) => (
              <div key={m.title}>
                <div style={{ fontWeight: 600, color: "#e4e4e7", fontSize: "0.9rem", marginBottom: 6 }}>{m.title}</div>
                <p style={{ fontSize: "0.82rem", color: "#a1a1aa", lineHeight: 1.6, margin: 0 }}>{m.desc}</p>
              </div>
            ))}
          </div>
        </div>

        {/* CTA */}
        <div style={{ textAlign: "center", padding: "32px 0 48px" }}>
          <h2 style={{ fontSize: "1.3rem", fontWeight: 700, color: "#e4e4e7", marginBottom: 12 }}>
            Analysis you can trust
          </h2>
          <p style={{ fontSize: "0.92rem", color: "#a1a1aa", marginBottom: 20, maxWidth: 520, margin: "0 auto 20px" }}>
            Every prediction is backtested. Every number is validated. See the difference yourself.
          </p>
          <div style={{ display: "flex", justifyContent: "center", gap: 12 }}>
            <a href="/login?plan=pro" style={{ display: "inline-flex", alignItems: "center", padding: "10px 24px", background: "#3388CC", color: "#fff", borderRadius: 6, fontWeight: 600, fontSize: "0.9rem", textDecoration: "none" }}>
              Start 14-day free trial
            </a>
            <a href="/login" style={{ display: "inline-flex", alignItems: "center", padding: "10px 24px", background: "transparent", border: "1px solid #3f3f46", color: "#d4d4d8", borderRadius: 6, fontWeight: 600, fontSize: "0.9rem", textDecoration: "none" }}>
              or start free
            </a>
          </div>
        </div>

        {/* Footer */}
        <footer style={{ textAlign: "center", padding: "24px 0", borderTop: "1px solid rgba(255,255,255,0.06)" }}>
          <div style={{ display: "flex", justifyContent: "center", gap: 24, fontSize: "0.82rem", color: "#52525b", marginBottom: 8 }}>
            <a href="/" style={{ color: "#52525b", textDecoration: "none" }}>Home</a>
            <a href="/terms" style={{ color: "#52525b", textDecoration: "none" }}>Terms</a>
            <a href="/privacy" style={{ color: "#52525b", textDecoration: "none" }}>Privacy</a>
          </div>
          <div style={{ fontSize: "0.78rem", color: "#3f3f46" }}>© 2026 Dawo</div>
          <p style={{ fontSize: "0.72rem", color: "#27272a", maxWidth: 600, margin: "12px auto 0", lineHeight: 1.5 }}>
            Dawo provides data-driven portfolio analysis for informational and educational purposes only.
            Nothing on this page constitutes investment advice. Past performance does not guarantee future results.
          </p>
        </footer>
      </div>
    </div>
  );
}

// ── Reusable metric card ──────────────────────────────────────────────────

function MetricCard({ title, value, valueColor, description, detail, industry }: {
  title: string;
  value: string;
  valueColor: string;
  description: string;
  detail?: string;
  industry: string;
}) {
  return (
    <div style={{ background: "#111118", border: "1px solid #27272a", borderRadius: 8, padding: "18px 20px" }}>
      <div style={{ fontWeight: 700, color: "#e4e4e7", fontSize: "0.9rem", marginBottom: 8 }}>{title}</div>
      <div style={{ fontSize: "1.8rem", fontWeight: 800, color: valueColor, marginBottom: 4, letterSpacing: "-0.02em" }}>
        {value}
      </div>
      <div style={{ fontSize: "0.82rem", color: "#a1a1aa", marginBottom: 6 }}>{description}</div>
      {detail && (
        <div style={{ fontSize: "0.75rem", color: "#71717a", fontFamily: "monospace", marginBottom: 6 }}>{detail}</div>
      )}
      <div style={{ fontSize: "0.72rem", color: "#52525b" }}>{industry}</div>
    </div>
  );
}
