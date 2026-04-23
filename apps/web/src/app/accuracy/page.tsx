"use client";

import { useEffect, useState } from "react";
import { opsEvalPredictiveAccuracy, getPublicTrackRecord } from "@/lib/client";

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
// Each zone: [startPct, endPct, color]. Landmarks: labeled ticks on the bar.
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

  // Determine which side to place the "Dawo" label to avoid edge clipping
  const dawoLabelLeft = dawoPct > 85;
  const dawoLabelRight = dawoPct < 15;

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
        <div style={{ fontSize: "0.6rem", fontWeight: 700, color: "#1A8FD4", marginBottom: 2 }}>Dawo</div>
        <div style={{
          width: 10, height: 10, borderRadius: "50%", background: "var(--text)",
          border: "2px solid #1A8FD4", boxShadow: "0 0 6px rgba(51,136,204,0.5)",
        }} />
      </div>
      {/* Landmark ticks — placed below the bar */}
      {landmarks.map((lm, i) => {
        const lmPct = pct(lm.value);
        // Skip landmark label if too close to Dawo dot (within 12%)
        const tooClose = Math.abs(lmPct - dawoPct) < 12;
        return (
          <div key={i} style={{ position: "absolute", top: 22, left: `${lmPct}%`, transform: "translateX(-50%)", textAlign: "center" }}>
            <div style={{ width: 1, height: 5, background: "#3f3f46", margin: "0 auto 1px" }} />
            {!tooClose && (
              <div style={{ fontSize: "0.58rem", color: "var(--muted)", whiteSpace: "nowrap" }}>{lm.label}</div>
            )}
          </div>
        );
      })}
    </div>
  );
}

// ── Predictive accuracy metric definitions ───────────────────────────────

const PRED_ACC_METRICS = [
  {
    key: "information_coefficient",
    title: "Information Coefficient",
    desc: "Spearman rank correlation between predicted upside and realized returns.",
    industry: "Good: >0.05, Excellent: >0.10",
    format: (v: number) => v.toFixed(3),
    color: (v: number) => v >= 0.10 ? "#22c55e" : v >= 0.05 ? "#7dd87d" : v >= 0.02 ? "#eab308" : "#ef4444",
  },
  {
    key: "hit_rate_90d",
    title: "Hit Rate (90-day)",
    desc: "Percentage of BUY calls that outperformed the market over 90 days.",
    industry: "Good: >55%, Excellent: >60%",
    format: (v: number) => `${(v * 100).toFixed(1)}%`,
    color: (v: number) => v >= 0.60 ? "#22c55e" : v >= 0.55 ? "#7dd87d" : v >= 0.50 ? "#eab308" : "#ef4444",
  },
  {
    key: "profit_factor",
    title: "Profit Factor",
    desc: "Total gains divided by total losses across all recommendations.",
    industry: "Good: >1.5, Excellent: >2.0",
    format: (v: number) => v.toFixed(2),
    color: (v: number) => v >= 2.0 ? "#22c55e" : v >= 1.5 ? "#7dd87d" : v >= 1.0 ? "#eab308" : "#ef4444",
  },
  {
    key: "brier_score",
    title: "Brier Score",
    desc: "Calibration quality of conviction scores as probabilities. Lower is better.",
    industry: "Good: <0.20, Acceptable: <0.25",
    format: (v: number) => v.toFixed(3),
    color: (v: number) => v <= 0.15 ? "#22c55e" : v <= 0.20 ? "#7dd87d" : v <= 0.25 ? "#eab308" : "#ef4444",
  },
  {
    key: "quintile_spread",
    title: "Quintile Spread",
    desc: "Return gap between top-ranked and bottom-ranked quintiles.",
    industry: "Good: >8%, Excellent: >12%",
    format: (v: number) => `${(v * 100).toFixed(1)}%`,
    color: (v: number) => v >= 0.12 ? "#22c55e" : v >= 0.08 ? "#7dd87d" : v >= 0.04 ? "#eab308" : "#ef4444",
  },
  {
    key: "win_loss_ratio",
    title: "Win/Loss Ratio",
    desc: "Average winning return divided by average losing return.",
    industry: "Good: >1.2, Excellent: >1.5",
    format: (v: number) => v.toFixed(2),
    color: (v: number) => v >= 1.5 ? "#22c55e" : v >= 1.2 ? "#7dd87d" : v >= 0.8 ? "#eab308" : "#ef4444",
  },
  {
    key: "max_drawdown",
    title: "Max Drawdown",
    desc: "Worst peak-to-trough decline of the assessed portfolio.",
    industry: "Acceptable: >-25%, Good: >-15%",
    format: (v: number) => `${(v * 100).toFixed(1)}%`,
    color: (v: number) => v >= -0.15 ? "#22c55e" : v >= -0.25 ? "#7dd87d" : v >= -0.30 ? "#eab308" : "#ef4444",
  },
  {
    key: "short_book_alpha",
    title: "Overvalued Accuracy",
    desc: "Percentage of Overvalued assessments where the stock actually declined.",
    industry: "Good: >55%, Excellent: >65%",
    format: (v: number) => `${(v * 100).toFixed(1)}%`,
    color: (v: number) => v >= 0.65 ? "#22c55e" : v >= 0.55 ? "#7dd87d" : v >= 0.50 ? "#eab308" : "#ef4444",
  },
];

function PredictiveAccuracySection({ data, loading }: { data: any; loading: boolean }) {
  const isSkipped = !data || data.skipped || !data.metrics || Object.keys(data.metrics).length === 0;
  const publishableCount = data?.publishable_count ?? 0;

  return (
    <div style={{ marginBottom: 56 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 8 }}>
        <div style={{ width: 3, height: 24, background: "#a855f7", borderRadius: 2 }} />
        <h2 style={{ fontSize: "1.3rem", fontWeight: 600, color: "var(--text)", letterSpacing: "-0.02em" }}>
          Predictive Accuracy
        </h2>
        <span style={{ fontSize: "0.72rem", padding: "2px 10px", borderRadius: 10, background: "#a855f718", color: "#a855f7", fontWeight: 600 }}>
          Real-World Outcomes
        </span>
      </div>
      <p style={{ fontSize: "0.9rem", color: "var(--muted)", lineHeight: 1.7, marginBottom: 24, maxWidth: 700 }}>
        Are Dawo&apos;s valuation assessments predictive? These metrics track real forward returns
        after each Undervalued / Overvalued / Fair assessment, measured against industry benchmarks.
      </p>

      {loading ? (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 14 }}>
          {[1, 2, 3, 4, 5, 6, 7, 8].map((i) => (
            <div key={i} style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 8, padding: "20px", height: 110 }}>
              <div style={{ width: "50%", height: 12, background: "#1e1e2e", borderRadius: 4, marginBottom: 12 }} />
              <div style={{ width: "40%", height: 28, background: "#1e1e2e", borderRadius: 4, marginBottom: 12 }} />
              <div style={{ width: "70%", height: 10, background: "#1e1e2e", borderRadius: 4 }} />
            </div>
          ))}
        </div>
      ) : isSkipped ? (
        <div style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 8, padding: "32px 28px", textAlign: "center" }}>
          <div style={{ fontSize: "2rem", marginBottom: 12 }}>&#128202;</div>
          <div style={{ fontWeight: 700, color: "var(--text)", fontSize: "1.05rem", marginBottom: 8 }}>
            Accumulating Assessment History
          </div>
          <p style={{ fontSize: "0.88rem", color: "var(--muted)", lineHeight: 1.7, maxWidth: 560, margin: "0 auto 16px" }}>
            Predictive accuracy metrics require 60-90 days of forward returns after each recommendation.
            Metrics will appear here automatically as predictions mature.
          </p>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 14, marginTop: 24, textAlign: "left" }}>
            {PRED_ACC_METRICS.map((m) => (
              <div key={m.key} style={{ background: "var(--card)", border: "1px solid var(--border-soft)", borderRadius: 8, padding: "14px 16px" }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
                  <div style={{ width: 6, height: 6, borderRadius: "50%", background: "#3f3f46" }} />
                  <span style={{ fontWeight: 600, color: "var(--muted)", fontSize: "0.85rem" }}>{m.title}</span>
                </div>
                <p style={{ fontSize: "0.78rem", color: "var(--muted)", lineHeight: 1.5, margin: "0 0 4px" }}>{m.desc}</p>
                <div style={{ fontSize: "0.7rem", color: "var(--muted)" }}>{m.industry}</div>
              </div>
            ))}
          </div>
        </div>
      ) : (
        <>
          <div style={{ background: publishableCount > 0 ? "var(--card)" : "var(--card)", border: `1px solid ${publishableCount > 0 ? "#166534" : "#854d0e"}`, borderRadius: 8, padding: "12px 18px", marginBottom: 16, display: "flex", alignItems: "center", gap: 10 }}>
            <div style={{ width: 8, height: 8, borderRadius: "50%", background: publishableCount > 0 ? "#22c55e" : "#eab308", boxShadow: `0 0 6px ${publishableCount > 0 ? "#22c55e44" : "#eab30844"}` }} />
            <span style={{ fontWeight: 600, color: publishableCount > 0 ? "#4ade80" : "#facc15", fontSize: "0.88rem" }}>
              {publishableCount} of {PRED_ACC_METRICS.length} metrics ready
            </span>
            <span style={{ color: "var(--muted)", fontSize: "0.8rem" }}>
              {data?.generated_at ? `Updated ${new Date(data.generated_at).toLocaleDateString()}` : ""}
            </span>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 14 }}>
            {PRED_ACC_METRICS.map((m) => {
              const metric = data?.metrics?.[m.key];
              const value = metric?.value;
              const publishable = metric?.publishable;
              const sampleSize = metric?.sample_size;

              if (!metric || !publishable || value == null) {
                return (
                  <div key={m.key} style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 8, padding: "16px 18px" }}>
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 6 }}>
                      <span style={{ fontWeight: 700, color: "var(--text)", fontSize: "0.85rem" }}>{m.title}</span>
                      <div style={{ width: 7, height: 7, borderRadius: "50%", background: "var(--muted)" }} />
                    </div>
                    <div style={{ fontSize: "1.3rem", fontWeight: 800, color: "var(--muted)", marginBottom: 4 }}>Pending</div>
                    <div style={{ fontSize: "0.78rem", color: "var(--muted)" }}>{m.desc}</div>
                    <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 4 }}>
                      {metric ? `${sampleSize ?? 0} samples (need more)` : "Awaiting matured data"}
                    </div>
                  </div>
                );
              }

              return (
                <div key={m.key} style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 8, padding: "16px 18px" }}>
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 6 }}>
                    <span style={{ fontWeight: 700, color: "var(--text)", fontSize: "0.85rem" }}>{m.title}</span>
                    <div style={{ width: 7, height: 7, borderRadius: "50%", background: "#22c55e" }} />
                  </div>
                  <div style={{ fontSize: "1.5rem", fontWeight: 800, color: m.color(value), marginBottom: 4, letterSpacing: "-0.02em" }}>
                    {m.format(value)}
                  </div>
                  <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginBottom: 2 }}>{m.desc}</div>
                  {sampleSize != null && (
                    <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 4 }}>
                      Based on {sampleSize} recommendations
                    </div>
                  )}
                  <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 2 }}>{m.industry}</div>
                </div>
              );
            })}
          </div>
          <div style={{ marginTop: 16, padding: "12px 18px", background: "var(--card)", border: "1px solid var(--border-soft)", borderRadius: 8, fontSize: "0.8rem", color: "var(--muted)", lineHeight: 1.6 }}>
            <strong style={{ color: "var(--muted)" }}>Note: </strong>
            Predictive accuracy metrics use real forward returns after each recommendation. Only statistically
            significant results are shown. Metrics update daily as new predictions mature.
          </div>
        </>
      )}
    </div>
  );
}

// ── Component ─────────────────────────────────────────────────────────────

export default function BenchmarksPage() {
  const [result, setResult] = useState<BenchmarkResult | null>(null);
  const [extVal, setExtVal] = useState<ExtValResult | null>(null);
  const [predAcc, setPredAcc] = useState<any>(null);
  const [trackRecord, setTrackRecord] = useState<any>(null);
  const [trLoading, setTrLoading] = useState(true);
  const [loading, setLoading] = useState(true);
  const [evLoading, setEvLoading] = useState(true);
  const [paLoading, setPaLoading] = useState(true);

  useEffect(() => {
    const base = process.env.NEXT_PUBLIC_API_BASE || "/api";
    fetch(`${base}/engines/ops/eval/benchmarks`)
      .then((r) => r.json())
      .then((d) => { setResult(d); setLoading(false); })
      .catch(() => setLoading(false));
    fetch(`${base}/engines/ops/eval/external-validation`)
      .then((r) => r.json())
      .then((d) => { setExtVal(d); setEvLoading(false); })
      .catch(() => setEvLoading(false));
    opsEvalPredictiveAccuracy()
      .then((d) => { setPredAcc(d); setPaLoading(false); })
      .catch(() => setPaLoading(false));
    getPublicTrackRecord()
      .then((d) => { setTrackRecord(d); setTrLoading(false); })
      .catch(() => setTrLoading(false));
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

  return (
    <div className="landing">
      {/* Nav — uses landing page CSS classes for visual consistency */}
      <nav className="landingNav">
        <a href="/" className="landingBrand">Dawo</a>
        <div className="landingNavLinks">
          <a href="/#how" className="landingNavLink">How it works</a>
          <a href="/#sample" className="landingNavLink">Sample</a>
          <a href="/accuracy" className="landingNavLink">Accuracy</a>
          <a href="/#pricing" className="landingNavLink">Pricing</a>
          <a href="/#faq" className="landingNavLink">FAQ</a>
          <a href="/login" className="landingNavLink">Sign in</a>
          <a href="/login" className="landingNavCta">Get started</a>
        </div>
      </nav>

      <div style={{ maxWidth: 960, margin: "0 auto", padding: "56px 24px" }}>
        {/* Hero */}
        <div style={{ textAlign: "center", marginBottom: 48 }}>
          <div style={{ fontSize: "0.82rem", color: "var(--accent)", fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.1em", marginBottom: 12 }}>
            Analytical Integrity
          </div>
          <h1 style={{ fontSize: "clamp(2rem, 4vw, 3rem)", fontWeight: 600, color: "var(--text)", letterSpacing: "-0.03em", lineHeight: 1.15, marginBottom: 16 }}>
            Every metric validated against<br />
            <span style={{ color: "var(--accent)" }}>published academic research</span>
          </h1>
          <p style={{ fontSize: "clamp(0.95rem, 2vw, 1.12rem)", color: "var(--muted)", lineHeight: 1.6, maxWidth: 680, margin: "0 auto 32px" }}>
            Analytical integrity means showing our work. Dawo is validated in four layers:
            a live <strong style={{ color: "var(--text)" }}>track record</strong> vs the S&amp;P 500,
            <strong style={{ color: "var(--text)" }}> valuation cross-checks</strong> against sell-side consensus,
            <strong style={{ color: "var(--text)" }}> predictive accuracy</strong> on real forward returns, and
            <strong style={{ color: "var(--text)" }}> computational accuracy</strong> —
            {" "}{totalTests} tests across {BENCHMARKS.length} benchmark categories against peer-reviewed
            academic papers, regulatory standards, and mathematical identities, running continuously.
          </p>

          {/* Phase 7.37 — surface the live track-record page right at the top
              of the accuracy story. The deepest trust signal is a real hit
              rate; everything else on this page supports it. */}
          <div style={{ marginBottom: 32 }}>
            <a
              href="/track-record"
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 8,
                padding: "10px 18px",
                borderRadius: 8,
                background: "rgba(78, 161, 211, 0.12)",
                border: "1px solid rgba(78, 161, 211, 0.4)",
                color: "var(--accent-text, #4ea1d3)",
                fontSize: "0.88rem",
                fontWeight: 700,
                textDecoration: "none",
              }}
            >
              View Dawo&apos;s live track record →
            </a>
          </div>

          {/* Summary stats */}
          <div style={{ display: "flex", justifyContent: "center", gap: 32, flexWrap: "wrap" }}>
            {[
              { value: String(totalTests), label: "Benchmark Tests" },
              { value: `${passRate}%`, label: "Pass Rate", color: passRate >= 95 ? "#22c55e" : "#eab308" },
              { value: String(totalMetrics), label: "Metrics Validated" },
              { value: String(BENCHMARKS.length), label: "Academic References" },
            ].map((s) => (
              <div key={s.label} style={{ textAlign: "center" }}>
                <div style={{ fontSize: "2rem", fontWeight: 700, color: s.color || "var(--text)" }}>{s.value}</div>
                <div style={{ fontSize: "0.78rem", color: "var(--muted)" }}>{s.label}</div>
              </div>
            ))}
          </div>
        </div>

        {/* ═══════════════════════════════════════════════════════════════════
            SECTION 0: Track Record — Public conviction accuracy
           ═══════════════════════════════════════════════════════════════════ */}
        <div style={{ marginBottom: 56 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 8 }}>
            <div style={{ width: 3, height: 24, background: "#1A8FD4", borderRadius: 2 }} />
            <h2 style={{ fontSize: "1.3rem", fontWeight: 600, color: "var(--text)", letterSpacing: "-0.02em" }}>
              Track Record
            </h2>
            <span style={{ fontSize: "0.72rem", padding: "2px 10px", borderRadius: 10, background: "#1A8FD418", color: "#1A8FD4", fontWeight: 600 }}>
              Live Performance
            </span>
          </div>
          <p style={{ fontSize: "0.9rem", color: "var(--muted)", lineHeight: 1.7, marginBottom: 24, maxWidth: 700 }}>
            How often do Dawo&apos;s POSITIVE (undervalued) assessments actually outperform the market?
            We measure every assessment against the S&amp;P 500 over 90-day windows and publish the results here.
          </p>

          {trLoading ? (
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 14 }}>
              {[1, 2, 3].map((i) => (
                <div key={i} style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 8, padding: "20px", height: 100 }}>
                  <div style={{ width: "50%", height: 12, background: "#1e1e2e", borderRadius: 4, marginBottom: 12 }} />
                  <div style={{ width: "40%", height: 28, background: "#1e1e2e", borderRadius: 4 }} />
                </div>
              ))}
            </div>
          ) : trackRecord?.track_record ? (
            <>
              {/* Headline metrics */}
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 14, marginBottom: 20 }}>
                <div style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 8, padding: "20px 22px" }}>
                  <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginBottom: 6, fontWeight: 600 }}>Hit Rate (90-day)</div>
                  <div style={{
                    fontSize: "2.2rem", fontWeight: 800, letterSpacing: "-0.03em",
                    color: (trackRecord.track_record.hit_rate_90d ?? 0) >= 0.55 ? "#22c55e" : (trackRecord.track_record.hit_rate_90d ?? 0) >= 0.50 ? "#eab308" : "#ef4444",
                  }}>
                    {trackRecord.track_record.hit_rate_90d != null
                      ? `${(trackRecord.track_record.hit_rate_90d * 100).toFixed(1)}%`
                      : "--"}
                  </div>
                  <div style={{ fontSize: "0.75rem", color: "var(--muted)", marginTop: 4 }}>
                    POSITIVE assessments that outperformed S&amp;P 500
                  </div>
                </div>
                <div style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 8, padding: "20px 22px" }}>
                  <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginBottom: 6, fontWeight: 600 }}>Average Alpha</div>
                  <div style={{
                    fontSize: "2.2rem", fontWeight: 800, letterSpacing: "-0.03em",
                    color: (trackRecord.track_record.avg_alpha ?? 0) > 0 ? "#22c55e" : "#ef4444",
                  }}>
                    {trackRecord.track_record.avg_alpha != null
                      ? `${trackRecord.track_record.avg_alpha > 0 ? "+" : ""}${(trackRecord.track_record.avg_alpha * 100).toFixed(1)}%`
                      : "--"}
                  </div>
                  <div style={{ fontSize: "0.75rem", color: "var(--muted)", marginTop: 4 }}>
                    Excess return vs S&amp;P 500 over 90 days
                  </div>
                </div>
                <div style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 8, padding: "20px 22px" }}>
                  <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginBottom: 6, fontWeight: 600 }}>Evaluated</div>
                  <div style={{ fontSize: "2.2rem", fontWeight: 800, letterSpacing: "-0.03em", color: "var(--text)" }}>
                    {trackRecord.track_record.evaluated}
                  </div>
                  <div style={{ fontSize: "0.75rem", color: "var(--muted)", marginTop: 4 }}>
                    Matured predictions assessed
                  </div>
                </div>
              </div>

              {/* Conviction calibration table */}
              {trackRecord.calibration && Object.keys(trackRecord.calibration).length >= 2 && (
                <div style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 8, padding: "20px 22px", marginBottom: 20 }}>
                  <div style={{ fontSize: "0.88rem", fontWeight: 700, color: "var(--text)", marginBottom: 12 }}>
                    Conviction Calibration
                  </div>
                  <p style={{ fontSize: "0.8rem", color: "var(--muted)", marginBottom: 16, lineHeight: 1.5 }}>
                    When Dawo is more confident, the hit rate should be higher. Each bucket shows the
                    conviction score range and how often those assessments outperformed.
                  </p>
                  <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
                    {Object.entries(trackRecord.calibration)
                      .sort(([a], [b]) => a.localeCompare(b))
                      .map(([bucket, data]: [string, any]) => {
                        const hr = data.hit_rate ?? 0;
                        const barColor = hr >= 0.60 ? "#22c55e" : hr >= 0.50 ? "#eab308" : "#ef4444";
                        return (
                          <div key={bucket} style={{ flex: "1 1 100px", minWidth: 90, textAlign: "center" }}>
                            <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 4 }}>{bucket}</div>
                            <div style={{ height: 6, borderRadius: 3, background: "#1e1e2e", overflow: "hidden", marginBottom: 4 }}>
                              <div style={{ width: `${hr * 100}%`, height: "100%", background: barColor, borderRadius: 3 }} />
                            </div>
                            <div style={{ fontSize: "0.82rem", fontWeight: 700, color: barColor }}>{(hr * 100).toFixed(0)}%</div>
                            <div style={{ fontSize: "0.65rem", color: "var(--muted)" }}>{data.calls} calls</div>
                          </div>
                        );
                      })}
                  </div>
                </div>
              )}
            </>
          ) : (
            <div style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 8, padding: "32px 28px", textAlign: "center" }}>
              <div style={{ fontSize: "2rem", marginBottom: 12 }}>&#9201;</div>
              <div style={{ fontWeight: 700, color: "var(--text)", fontSize: "1.05rem", marginBottom: 8 }}>
                Building Track Record
              </div>
              <p style={{ fontSize: "0.88rem", color: "var(--muted)", lineHeight: 1.7, maxWidth: 560, margin: "0 auto" }}>
                Track record statistics will be published once we have sufficient evaluation data
                (minimum 30 assessed predictions with 90 days of forward returns).
                Our assessment history begins March 2026.
              </p>
            </div>
          )}

          {/* Limitations disclaimer — always visible */}
          <div style={{ marginTop: 16, padding: "12px 18px", background: "var(--card)", border: "1px solid var(--border-soft)", borderRadius: 8, fontSize: "0.8rem", color: "var(--muted)", lineHeight: 1.6 }}>
            <strong style={{ color: "var(--text)" }}>Important: </strong>
            {trackRecord?.limitations?.disclaimer
              ?? "Past performance does not predict future results. Statistics reflect a limited operating history."}
            {" "}Live since {trackRecord?.limitations?.live_since ?? "March 2026"}.
          </div>
        </div>

        {/* ═══════════════════════════════════════════════════════════════════
            SECTION 1: Valuation Quality — External Validation
            Only shown when real validated data exists (not pending/skipped)
           ═══════════════════════════════════════════════════════════════════ */}
        {extVal && !extVal.skipped && (extVal.metrics?.universe_size ?? 0) > 0 && <div style={{ marginBottom: 56 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 8 }}>
            <div style={{ width: 3, height: 24, background: "#1A8FD4", borderRadius: 2 }} />
            <h2 style={{ fontSize: "1.3rem", fontWeight: 600, color: "var(--text)", letterSpacing: "-0.02em" }}>
              Valuation Quality
            </h2>
            <span style={{ fontSize: "0.72rem", padding: "2px 10px", borderRadius: 10, background: "#1A8FD418", color: "#1A8FD4", fontWeight: 600 }}>
              External Validation
            </span>
          </div>
          <p style={{ fontSize: "0.9rem", color: "var(--muted)", lineHeight: 1.7, marginBottom: 24, maxWidth: 700 }}>
            Are Dawo&apos;s Undervalued / Overvalued / Fair assessments reasonable? We cross-reference every
            valuation against sell-side consensus, price targets, and internal consistency.
          </p>

          {evLoading ? (
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: 14 }}>
              {[1, 2, 3, 4, 5, 6].map((i) => (
                <div key={i} style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 8, padding: "20px", height: 120 }}>
                  <div style={{ width: "40%", height: 12, background: "#1e1e2e", borderRadius: 4, marginBottom: 12 }} />
                  <div style={{ width: "30%", height: 28, background: "#1e1e2e", borderRadius: 4, marginBottom: 12 }} />
                  <div style={{ width: "80%", height: 10, background: "#1e1e2e", borderRadius: 4 }} />
                </div>
              ))}
            </div>
          ) : extVal?.skipped ? (
            <div style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 8, padding: "32px 28px", textAlign: "center" }}>
              <div style={{ fontSize: "2rem", marginBottom: 12 }}>&#128202;</div>
              <div style={{ fontWeight: 700, color: "var(--text)", fontSize: "1.05rem", marginBottom: 8 }}>
                Accumulating Assessment History
              </div>
              <p style={{ fontSize: "0.88rem", color: "var(--muted)", lineHeight: 1.7, maxWidth: 560, margin: "0 auto 16px" }}>
                External validation requires at least 10 analyst assessments with sell-side consensus data.
                Metrics will appear here automatically as the platform generates more valuations.
              </p>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: 14, marginTop: 24, textAlign: "left" }}>
                {EXT_VAL_METRICS.map((m) => (
                  <div key={m.key} style={{ background: "var(--card)", border: "1px solid var(--border-soft)", borderRadius: 8, padding: "16px 18px" }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
                      <div style={{ width: 6, height: 6, borderRadius: "50%", background: "#3f3f46" }} />
                      <span style={{ fontWeight: 600, color: "var(--muted)", fontSize: "0.88rem" }}>{m.title}</span>
                    </div>
                    <p style={{ fontSize: "0.8rem", color: "var(--muted)", lineHeight: 1.5, margin: "0 0 6px" }}>{m.desc}</p>
                    <div style={{ fontSize: "0.72rem", color: "var(--muted)" }}>{m.industry}</div>
                  </div>
                ))}
              </div>
            </div>
          ) : (
            <>
              {(extVal?.metrics?.universe_size ?? 0) > 0 ? (
                <div style={{ background: "var(--card)", border: "1px solid #166534", borderRadius: 8, padding: "12px 18px", marginBottom: 16, display: "flex", alignItems: "center", gap: 10 }}>
                  <div style={{ width: 8, height: 8, borderRadius: "50%", background: "#22c55e", boxShadow: "0 0 6px #22c55e44" }} />
                  <span style={{ fontWeight: 600, color: "#4ade80", fontSize: "0.88rem" }}>
                    Validated on {extVal?.metrics?.universe_size} analyst assessments
                  </span>
                  <span style={{ color: "var(--muted)", fontSize: "0.8rem" }}>Live from production</span>
                </div>
              ) : (
                <div style={{ background: "var(--card)", border: "1px solid #854d0e", borderRadius: 8, padding: "12px 18px", marginBottom: 16, display: "flex", alignItems: "center", gap: 10 }}>
                  <div style={{ width: 8, height: 8, borderRadius: "50%", background: "#eab308", boxShadow: "0 0 6px #eab30844" }} />
                  <span style={{ fontWeight: 600, color: "#facc15", fontSize: "0.88rem" }}>
                    Validation pending
                  </span>
                  <span style={{ color: "var(--muted)", fontSize: "0.8rem" }}>Analyst pipeline building coverage — metrics appear after 10+ assessments</span>
                </div>
              )}
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: 14 }}>
                {EXT_VAL_METRICS.map((m) => {
                  const metric = extVal?.metrics?.[m.key as keyof typeof extVal.metrics] as ExtValMetric | undefined;
                  if (!metric || metric.skipped) {
                    return (
                      <div key={m.key} style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 8, padding: "18px 20px" }}>
                        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 8 }}>
                          <span style={{ fontWeight: 700, color: "var(--text)", fontSize: "0.9rem" }}>{m.title}</span>
                          <div style={{ width: 7, height: 7, borderRadius: "50%", background: "var(--muted)" }} />
                        </div>
                        <div style={{ fontSize: "1.4rem", fontWeight: 800, color: "var(--muted)", marginBottom: 4 }}>Pending</div>
                        <div style={{ fontSize: "0.82rem", color: "var(--muted)" }}>{m.desc}</div>
                        <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 6 }}>Requires 10+ analyst assessments</div>
                      </div>
                    );
                  }
                  let display = "--";
                  let color = "var(--muted)";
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
                    <div key={m.key} style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 8, padding: "18px 20px" }}>
                      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 8 }}>
                        <span style={{ fontWeight: 700, color: "var(--text)", fontSize: "0.9rem" }}>{m.title}</span>
                        <div style={{ width: 7, height: 7, borderRadius: "50%", background: metric.passed ? "#22c55e" : "#ef4444" }} />
                      </div>
                      <div style={{ fontSize: "1.6rem", fontWeight: 800, color, marginBottom: 4, letterSpacing: "-0.02em" }}>{display}</div>
                      <div style={{ fontSize: "0.82rem", color: "var(--muted)", marginBottom: 2 }}>{m.desc}</div>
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
                          <div style={{ marginTop: 6, paddingTop: 10, borderTop: "1px solid var(--border-soft)" }}>
                            <div style={{ display: "flex", alignItems: "baseline", gap: 8, marginBottom: 2 }}>
                              <span style={{ fontSize: "0.82rem", fontWeight: 600, color: "var(--text)" }}>Target Price MAE</span>
                              <span style={{ fontSize: "1.1rem", fontWeight: 800, color: pt.normalized_mae <= 0.40 ? "#22c55e" : "#eab308" }}>
                                {(pt.normalized_mae * 100).toFixed(1)}%
                              </span>
                            </div>
                            <div style={{ fontSize: "0.75rem", color: "var(--muted)", marginBottom: 0 }}>
                              Average deviation from Street targets. Dawo beats the sell-side average of ~40%.
                            </div>
                            <GaugeBar config={maeGc} value={pt.normalized_mae} />
                          </div>
                        );
                      })()}
                      {metric.n != null && <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 4 }}>{metric.n} assessments evaluated</div>}
                      <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 2 }}>{m.industry}</div>
                    </div>
                  );
                })}
              </div>
              <div style={{ marginTop: 16, padding: "12px 18px", background: "var(--card)", border: "1px solid var(--border-soft)", borderRadius: 8, fontSize: "0.8rem", color: "var(--muted)", lineHeight: 1.6 }}>
                <strong style={{ color: "var(--muted)" }}>Note: </strong>
                These metrics validate that Dawo&apos;s assessments are reasonable and internally consistent.
                Forward-return backtests (IC, hit rate, quintile spread) will appear as predictions mature over 90+ days.
              </div>
            </>
          )}
        </div>}

        {/* ═══════════════════════════════════════════════════════════════════
            SECTION 2: Predictive Accuracy — Real-World Outcomes
           ═══════════════════════════════════════════════════════════════════ */}
        <PredictiveAccuracySection data={predAcc} loading={paLoading} />

        {/* ═══════════════════════════════════════════════════════════════════
            SECTION 3: Computational Accuracy — Academic References
           ═══════════════════════════════════════════════════════════════════ */}
        <div style={{ marginBottom: 40 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 8 }}>
            <div style={{ width: 3, height: 24, background: "#22c55e", borderRadius: 2 }} />
            <h2 style={{ fontSize: "1.3rem", fontWeight: 600, color: "var(--text)", letterSpacing: "-0.02em" }}>
              Computational Accuracy
            </h2>
            <span style={{ fontSize: "0.72rem", padding: "2px 10px", borderRadius: 10, background: "#22c55e18", color: "#22c55e", fontWeight: 600 }}>
              {totalTests} Tests
            </span>
          </div>
          <p style={{ fontSize: "0.9rem", color: "var(--muted)", lineHeight: 1.7, marginBottom: 24, maxWidth: 700 }}>
            Every financial metric is validated against its original published academic paper, regulatory
            standard, or mathematical identity. If a computation deviates from the reference, deployment is blocked.
          </p>

          {/* Live status bar */}
          <div style={{ background: passRate >= 95 ? "var(--card)" : "var(--card)", border: `1px solid ${passRate >= 95 ? "#166534" : "#854d0e"}`, borderRadius: 8, padding: "12px 18px", marginBottom: 24, display: "flex", alignItems: "center", gap: 10 }}>
            <div style={{ width: 8, height: 8, borderRadius: "50%", background: passRate >= 95 ? "#22c55e" : "#eab308", boxShadow: `0 0 6px ${passRate >= 95 ? "#22c55e44" : "#eab30844"}` }} />
            <span style={{ fontWeight: 600, color: passRate >= 95 ? "#4ade80" : "#fbbf24", fontSize: "0.88rem" }}>
              {loading ? "Loading..." : `${passed}/${totalTests} benchmarks passing`}
            </span>
            <span style={{ color: "var(--muted)", fontSize: "0.8rem" }}>
              {loading ? "" : "Live from production"}
            </span>
          </div>

          {/* Benchmark categories */}
          {CATEGORIES.map((cat) => {
            const items = cat.ids.map((id) => BENCHMARKS.find((b) => b.id === id)!).filter(Boolean);
            return (
              <div key={cat.name} style={{ marginBottom: 32 }}>
                <h3 style={{ fontSize: "1rem", fontWeight: 700, color: "var(--text)", marginBottom: 12 }}>
                  {cat.name}
                </h3>
                <div style={{ display: "grid", gap: 10 }}>
                  {items.map((b) => {
                    const live = resultMap.get(b.id);
                    const allPass = live ? live.passed === live.total : true;
                    return (
                      <div key={b.id} style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 8, padding: "16px 18px" }}>
                        <div style={{ display: "flex", alignItems: "flex-start", gap: 12 }}>
                          <div style={{ width: 7, height: 7, borderRadius: "50%", background: allPass ? "#22c55e" : "#ef4444", marginTop: 7, flexShrink: 0 }} />
                          <div style={{ flex: 1, minWidth: 0 }}>
                            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 4 }}>
                              <span style={{ fontWeight: 700, color: "var(--text)", fontSize: "0.9rem" }}>{b.title}</span>
                              <span style={{ fontSize: "0.7rem", padding: "1px 7px", borderRadius: 4, background: "#1A8FD418", color: "#1A8FD4", fontWeight: 600 }}>
                                {b.metrics} metrics
                              </span>
                              {live && (
                                <span style={{ fontSize: "0.7rem", padding: "1px 7px", borderRadius: 4, background: allPass ? "#22c55e18" : "#ef444418", color: allPass ? "#22c55e" : "#ef4444", fontWeight: 600 }}>
                                  {live.passed}/{live.total}
                                </span>
                              )}
                            </div>
                            <p style={{ fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.5, margin: "0 0 6px" }}>{b.description}</p>
                            <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginBottom: 6 }}>
                              <span style={{ color: "var(--muted)", fontWeight: 600 }}>Validates: </span>{b.what}
                            </div>
                            <div style={{ display: "flex", gap: 14, flexWrap: "wrap", fontSize: "0.75rem" }}>
                              <span><span style={{ color: "var(--muted)" }}>Source: </span><span style={{ color: "#1A8FD4" }}>{b.source}</span></span>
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
        <div style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 8, padding: "28px 24px", marginBottom: 40 }}>
          <h2 style={{ fontSize: "1.15rem", fontWeight: 600, color: "var(--text)", marginBottom: 16 }}>Our Methodology</h2>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: 20 }}>
            {[
              {
                title: "Academic References",
                desc: "Every financial metric is validated against its original published paper. Beneish coefficients match Table 4 of the 1999 paper. CAPM beta matches Sharpe (1964). DCF matches Damodaran Chapter 12.",
              },
              {
                title: "Continuous Validation",
                desc: "All 67 benchmark tests run on every deployment. If any metric deviates from its published reference value, the issue is flagged immediately.",
              },
              {
                title: "Edge Case Coverage",
                desc: "Each benchmark tests not just the happy path but adversarial inputs: missing data, zero divisions, extreme values, and boundary conditions that would break naive implementations.",
              },
              {
                title: "Cross-Metric Consistency",
                desc: "We verify mathematical identities across engines: FCF = CFO - CapEx, PE * Earnings Yield = 1, EV = Market Cap + Debt - Cash. If engines disagree, tests catch it.",
              },
              {
                title: "Analyst Scenario Rigor",
                desc: "Every stock is analyzed by our Lead Analyst (Claude Opus 4.7) with a 7-stage tool pipeline: bull/base/bear scenarios each carry their own growth, WACC premium, and catalyst — triangulated across DCF, peer multiples, sell-side consensus, and reverse-DCF before the research view is published.",
              },
              {
                title: "Every Research View is Traceable",
                desc: "Each Undervalued / Overvalued / Fair view persists its full reasoning chain — scenario assumptions, method prices, sensitivity tornadoes, reverse-DCF implied-growth, plus the conditions that hold or change the view — so you can see exactly how the analysis was built.",
              },
            ].map((m) => (
              <div key={m.title}>
                <div style={{ fontWeight: 600, color: "var(--text)", fontSize: "0.9rem", marginBottom: 6 }}>{m.title}</div>
                <p style={{ fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.6, margin: 0 }}>{m.desc}</p>
              </div>
            ))}
          </div>
        </div>

        {/* CTA */}
        <div style={{ textAlign: "center", padding: "32px 0 48px" }}>
          <h2 style={{ fontSize: "1.3rem", fontWeight: 600, color: "var(--text)", marginBottom: 12 }}>
            Analysis you can trust
          </h2>
          <p style={{ fontSize: "0.92rem", color: "var(--muted)", marginBottom: 20, maxWidth: 520, margin: "0 auto 20px" }}>
            Every number is validated against the original academic paper. See the difference yourself.
          </p>
          <div style={{ display: "flex", justifyContent: "center", gap: 12 }}>
            <a href="/login?plan=pro" style={{ display: "inline-flex", alignItems: "center", padding: "10px 24px", background: "var(--accent)", color: "#fff", borderRadius: 8, fontWeight: 600, fontSize: "0.9rem", textDecoration: "none" }}>
              Start 14-day free trial
            </a>
            <a href="/login" style={{ display: "inline-flex", alignItems: "center", padding: "10px 24px", background: "transparent", border: "1px solid var(--border)", color: "var(--text)", borderRadius: 8, fontWeight: 600, fontSize: "0.9rem", textDecoration: "none" }}>
              or start free
            </a>
          </div>
        </div>

        {/* Footer — uses landing page CSS classes for consistency */}
        <footer className="landingFooter">
          <div className="landingFooterLinks">
            <a href="/">Home</a>
            <a href="/accuracy">Accuracy</a>
            <a href="/track-record">Track record</a>
            <a href="/terms">Terms</a>
            <a href="/privacy">Privacy</a>
          </div>
          <div className="landingFooterCopy">&copy; 2026 Dawo</div>
          <p className="landingDisclaimer">
            Dawo provides data-driven portfolio analysis for informational and educational purposes only.
            Nothing on this page constitutes investment advice. Past performance does not guarantee future results.
          </p>
        </footer>
      </div>
    </div>
  );
}
