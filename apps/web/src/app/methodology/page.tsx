"use client";

/**
 * /track-record — Phase 7.37 + Phase 7.42.
 *
 * The single home for everything forward-return-dependent — hit rate,
 * Information Coefficient, Profit Factor, Brier, Quintile Spread,
 * Win/Loss, alpha-vs-S&P, conviction calibration. Before Phase 7.42
 * this data was fragmented across three accuracy-page sections, each
 * showing "Pending" / "Accumulating" / "Building" placeholders that
 * made the platform look like it had no real data. Now: one page,
 * one honest maturation story, everything in one place.
 *
 * Renders three backend endpoints:
 *   - /track-record/summary (Phase 7.37)  — directional hit rate by
 *                                            view bucket + best/worst
 *   - /engines/ops/eval/predictive-accuracy — IC, profit factor,
 *                                            Brier, quintile spread,
 *                                            win/loss, short book alpha
 *   - /engines/accuracy/track-record       — alpha-vs-S&P + conviction
 *                                            calibration table
 *
 * When a metric hasn't met its sample-size threshold yet, the card
 * shows "N of M samples — maturing" with a progress bar, not a bare
 * "Pending" placeholder. Users see exactly where we are in the wait.
 */

import { LandingNav } from "@/components/landing/LandingNav";
import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  getTrackRecordSummary,
  opsEvalPredictiveAccuracy,
  getPublicTrackRecord,
} from "@/lib/client";
import { HitRateTile, type Bucket } from "@/components/track-record/HitRateTile";
import { CallsTable, type Call } from "@/components/track-record/CallsTable";
import { TrackAlongVerifiability } from "@/components/track-along/TrackAlongVerifiability";
import { BacktestEvidence } from "@/components/track-along/BacktestEvidence";
import { LeadAnalystProcess } from "@/components/track-record/LeadAnalystProcess";
import { HowAReadIsMade } from "@/components/track-record/HowAReadIsMade";
import { StrategyMethod } from "@/components/track-record/StrategyMethod";
import { TrackAlongTeaser } from "@/components/track-along/TrackAlongTeaser";
import { StrategyTestingIntro } from "@/components/track-along/StrategyTestingIntro";

// Phase 7.42 — predictive-accuracy metric definitions moved from /accuracy.
// Backend /engines/ops/eval/predictive-accuracy populates these with live
// values + publishable flags once sample-size thresholds are hit.
const PRED_ACC_METRICS = [
  {
    key: "information_coefficient",
    title: "Information Coefficient",
    desc: "Spearman rank correlation between predicted upside and realized returns. Measures whether our ordering of stocks matches how they actually performed.",
    industry: "Good: >0.05, Excellent: >0.10",
    threshold: 30,
    format: (v: number) => v.toFixed(3),
    color: (v: number) => v >= 0.10 ? "#22c55e" : v >= 0.05 ? "#7dd87d" : v >= 0.02 ? "#eab308" : "#ef4444",
  },
  {
    key: "hit_rate_90d",
    title: "Hit Rate (90-day)",
    desc: "Percentage of POSITIVE (undervalued) calls that outperformed the S&P over 90 days.",
    industry: "Good: >55%, Excellent: >60%",
    threshold: 20,
    format: (v: number) => `${(v * 100).toFixed(1)}%`,
    color: (v: number) => v >= 0.60 ? "#22c55e" : v >= 0.55 ? "#7dd87d" : v >= 0.50 ? "#eab308" : "#ef4444",
  },
  {
    key: "profit_factor",
    title: "Profit Factor",
    desc: "Total gains on winning calls divided by total losses on losing calls.",
    industry: "Good: >1.5, Excellent: >2.0",
    threshold: 15,
    format: (v: number) => v.toFixed(2),
    color: (v: number) => v >= 2.0 ? "#22c55e" : v >= 1.5 ? "#7dd87d" : v >= 1.0 ? "#eab308" : "#ef4444",
  },
  {
    key: "brier_score",
    title: "Brier Score",
    desc: "Calibration quality of conviction scores interpreted as probabilities. Lower is better.",
    industry: "Good: <0.20, Acceptable: <0.25",
    threshold: 20,
    format: (v: number) => v.toFixed(3),
    color: (v: number) => v <= 0.15 ? "#22c55e" : v <= 0.20 ? "#7dd87d" : v <= 0.25 ? "#eab308" : "#ef4444",
  },
  {
    key: "quintile_spread",
    title: "Quintile Spread",
    desc: "Return gap between the top-ranked quintile of calls and the bottom quintile.",
    industry: "Good: >8%, Excellent: >12%",
    threshold: 30,
    format: (v: number) => `${(v * 100).toFixed(1)}%`,
    color: (v: number) => v >= 0.12 ? "#22c55e" : v >= 0.08 ? "#7dd87d" : v >= 0.04 ? "#eab308" : "#ef4444",
  },
  {
    key: "win_loss_ratio",
    title: "Win/Loss Ratio",
    desc: "Average return on winning calls divided by average loss on losers (absolute value).",
    industry: "Good: >1.2, Excellent: >1.5",
    threshold: 20,
    format: (v: number) => v.toFixed(2),
    color: (v: number) => v >= 1.5 ? "#22c55e" : v >= 1.2 ? "#7dd87d" : v >= 1.0 ? "#eab308" : "#ef4444",
  },
  {
    key: "max_drawdown",
    title: "Max Drawdown",
    desc: "Worst peak-to-trough decline on the cumulative recommendation portfolio.",
    industry: "Acceptable: >-25%, Good: >-15%",
    threshold: 0,
    format: (v: number) => `${(v * 100).toFixed(1)}%`,
    color: (v: number) => v >= -0.15 ? "#22c55e" : v >= -0.25 ? "#7dd87d" : v >= -0.30 ? "#eab308" : "#ef4444",
  },
  {
    key: "short_book_alpha",
    title: "Overvalued Accuracy",
    desc: "Percentage of NEGATIVE (overvalued) calls where the stock actually declined.",
    industry: "Good: >55%, Excellent: >65%",
    threshold: 20,
    format: (v: number) => `${(v * 100).toFixed(1)}%`,
    color: (v: number) => v >= 0.65 ? "#22c55e" : v >= 0.55 ? "#7dd87d" : v >= 0.50 ? "#eab308" : "#ef4444",
  },
];

type Summary = {
  horizon: string;
  since_iso: string;
  since_days: number;
  as_of: string;
  predictions_total: number;
  predictions_evaluated: number;
  overall: Bucket;
  by_view: { POSITIVE?: Bucket; NEUTRAL?: Bucket; NEGATIVE?: Bucket };
  by_conviction: Record<string, Bucket>;
  by_sector: Record<string, Bucket>;
  best_calls: Call[];
  worst_calls: Call[];
  thresholds: {
    positive_min_return: number;
    negative_max_return: number;
    neutral_band: [number, number];
    min_since_days: number;
  };
  error?: string;
};

function pct(v: number | null | undefined, decimals = 0): string {
  if (typeof v !== "number" || !Number.isFinite(v)) return "—";
  return `${(v * 100).toFixed(decimals)}%`;
}

function pctSigned(v: number | null | undefined, decimals = 1): string {
  if (typeof v !== "number" || !Number.isFinite(v)) return "—";
  const sign = v >= 0 ? "+" : "";
  return `${sign}${(v * 100).toFixed(decimals)}%`;
}

function humanDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  try {
    return new Date(iso).toISOString().slice(0, 10);
  } catch {
    return iso;
  }
}

type Tab = "fundamental" | "strategy" | "quantitative";

export default function TrackRecordPage() {
  const [horizon, setHorizon] = useState<"3mo" | "6mo" | "12mo">("12mo");
  const [data, setData] = useState<Summary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Two tabs: Fundamental Research (Lead Analyst, default) and Quantitative
  // Research (the quant-book verifiability surface). Hash-synced for deep-linking.
  const [tab, setTab] = useState<Tab>("fundamental");
  useEffect(() => {
    const fromHash = () => {
      const h = (typeof window !== "undefined" ? window.location.hash : "").replace("#", "");
      if (h === "quantitative" || h === "fundamental" || h === "strategy") setTab(h as Tab);
    };
    fromHash();
    window.addEventListener("hashchange", fromHash);
    return () => window.removeEventListener("hashchange", fromHash);
  }, []);
  const selectTab = (t: Tab) => {
    setTab(t);
    if (typeof window !== "undefined") {
      try { history.replaceState(null, "", `#${t}`); } catch { /* ignore */ }
    }
  };

  // Phase 7.42 — predictive-accuracy + conviction-calibration +
  // alpha-vs-S&P data (previously lived on /accuracy). All three read
  // from the same analyst_predictions ledger; we fetch them once per
  // page load (not per-horizon — these endpoints don't accept horizon).
  const [predAcc, setPredAcc] = useState<any>(null);
  const [legacyTR, setLegacyTR] = useState<any>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    getTrackRecordSummary(horizon)
      .then((r) => {
        if (cancelled) return;
        setData(r as Summary);
      })
      .catch((e) => {
        if (cancelled) return;
        setError(e?.message || "Failed to load track record");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => { cancelled = true; };
  }, [horizon]);

  // Phase 7.42 — separate effect so horizon changes don't re-fire these.
  useEffect(() => {
    let cancelled = false;
    opsEvalPredictiveAccuracy()
      .then((d) => { if (!cancelled) setPredAcc(d); })
      .catch(() => {});
    getPublicTrackRecord()
      .then((d) => { if (!cancelled) setLegacyTR(d); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, []);

  const overall = data?.overall;
  const empty = !data || data.predictions_evaluated === 0;

  return (
    <div className="landing">
      {/* Nav — identical structure + ordering to LandingPage.tsx / accuracy
          so the sticky header (brand, links, mobile hamburger) matches across
          all external-facing pages. */}
      <LandingNav current="methodology" />

      <main style={{
      maxWidth: 1080,
      margin: "0 auto",
      padding: "48px 24px 96px",
      color: "var(--text)",
    }}>
      <header style={{ marginBottom: 20 }}>
        <h1 style={{ fontSize: "2.2rem", fontWeight: 800, margin: 0, lineHeight: 1.2 }}>
          Methodology
        </h1>
        <p style={{ marginTop: 8, fontSize: "0.95rem", color: "var(--muted)", lineHeight: 1.55 }}>
          How each part of Dawo produces its numbers, and how each is measured.
        </p>
      </header>

      {/* Two tabs: Fundamental Research (Lead Analyst, default) leads; Quantitative
          Research (the quant-book verifiability surface) is the second tab. */}
      <div role="tablist" style={{ display: "flex", gap: 4, marginBottom: 28, borderBottom: "1px solid var(--border)", flexWrap: "wrap" }}>
        {([
          ["fundamental", "Company Research"],
          ["strategy", "Strategy Research"],
          ["quantitative", "Strategy Testing"],
        ] as [Tab, string][]).map(([id, label]) => {
          const active = tab === id;
          return (
            <button
              key={id}
              role="tab"
              aria-selected={active}
              onClick={() => selectTab(id)}
              style={{
                padding: "10px 16px",
                background: "transparent",
                border: "none",
                borderBottom: `2px solid ${active ? "var(--accent-text, #4ea1d3)" : "transparent"}`,
                color: active ? "var(--text)" : "var(--muted)",
                fontSize: "0.92rem",
                fontWeight: active ? 800 : 600,
                cursor: "pointer",
                marginBottom: -1,
              }}
            >
              {label}
            </button>
          );
        })}
      </div>

      {/* ── TAB 2 — Strategy Research: how the lab's numbers are produced ── */}
      {tab === "strategy" && <StrategyMethod />}

      {/* ── TAB 3 — Strategy Testing: the sealed forward book ── */}
      {tab === "quantitative" && (<>
      <StrategyTestingIntro />
      <BacktestEvidence />
      <TrackAlongVerifiability />
      <TrackAlongTeaser />
      </>)}

      {/* ── TAB 1 — Fundamental Research (DEFAULT): the Lead Analyst per-symbol
          research. Leads with the PROCESS (real, publishable today), then how
          verdicts are scored, then the accuracy metrics (accumulating through 2026). ── */}
      {tab === "fundamental" && (<>
      <HowAReadIsMade />
      {/* The engine's own forward track. Since 2026-09 a visitor does not see
          these verdicts on a symbol page; they are kept and scored so the
          valuation engine's assumptions can be measured against outcomes. */}
      <div style={{ marginTop: 8, marginBottom: 16, paddingTop: 20, borderTop: "1px solid var(--border)" }}>
        <h2 style={{ fontSize: "1.3rem", fontWeight: 800, margin: "0 0 6px" }}>The engine&apos;s forward track</h2>
        <p style={{ fontSize: "0.86rem", color: "var(--muted)", lineHeight: 1.55, margin: 0 }}>
          Alongside the read, the engine runs a full analyst process on each name and records a view. Those
          views are not shown on a symbol page; they are kept so the engine&apos;s assumptions can be measured
          against what happened. This is how that process works and how it is scored.
        </p>
      </div>
      <LeadAnalystProcess />
      <div style={{ marginTop: 8, marginBottom: 24 }}>
        <h2 style={{ fontSize: "1.3rem", fontWeight: 800, margin: "0 0 6px" }}>The forward record is building</h2>
        <p style={{ fontSize: "0.86rem", color: "var(--muted)", lineHeight: 1.55, margin: 0 }}>
          Every recorded view is timestamped and scored against actual market and S&amp;P 500 returns over its 3, 6 and
          12-month horizon, with hit thresholds fixed in advance. Nothing is published as accuracy until a horizon has
          enough views to mean something; the first are expected in Q4 2026. What is shown here is the count so far,
          and the misses will be shown beside the hits. The product&apos;s own record, what each read said the price needed and
          what the company printed next, is{" "}
          <a href="/ledger" style={{ color: "var(--accent-text)" }}>the ledger</a>. Both are reachable from Claude or ChatGPT through{" "}
          <a href="/connect" style={{ color: "var(--accent-text)" }}>the connector</a>.
        </p>
      </div>

      {/* Horizon selector */}
      <div style={{ display: "flex", gap: 8, marginBottom: 24 }}>
        {(["3mo", "6mo", "12mo"] as const).map((h) => (
          <button
            key={h}
            onClick={() => setHorizon(h)}
            style={{
              padding: "6px 14px",
              borderRadius: 6,
              border: `1px solid ${horizon === h ? "var(--accent-text, #4ea1d3)" : "var(--border, rgba(255,255,255,0.12))"}`,
              background: horizon === h ? "var(--accent-bg)" : "transparent",
              color: horizon === h ? "var(--accent-text, #4ea1d3)" : "var(--muted)",
              fontSize: "0.78rem",
              fontWeight: 600,
              cursor: "pointer",
            }}
          >
            {h === "3mo" ? "3 months" : h === "6mo" ? "6 months" : "12 months"}
          </button>
        ))}
      </div>

      {loading && (
        <div style={{ padding: "24px 26px", marginBottom: 28, background: "var(--card, #15171a)", border: "1px solid var(--border, rgba(255,255,255,0.08))", borderRadius: 12, fontSize: "0.95rem", color: "var(--muted)", lineHeight: 1.55 }}>
          Fetching the count of recorded views and how many have reached this horizon.
        </div>
      )}

      {error && !loading && (
        <div style={{ padding: 24, color: "var(--tone-bad, #f87171)", fontSize: "0.85rem" }}>
          Failed to load: {error}
        </div>
      )}

      {!loading && !error && data && (
        <>
          {/* Top-line summary */}
          <section style={{
            padding: "24px 26px",
            marginBottom: 28,
            background: "var(--card, #15171a)",
            border: "1px solid var(--border, rgba(255,255,255,0.08))",
            borderRadius: 12,
          }}>
            {empty ? (
              <div style={{ fontSize: "1rem", color: "var(--muted)", lineHeight: 1.55 }}>
                No predictions are old enough to evaluate over a {horizon === "12mo" ? "12-month" : horizon === "6mo" ? "6-month" : "3-month"} horizon yet. Predictions land in this view{" "}
                {horizon === "12mo" ? "12 months" : horizon === "6mo" ? "6 months" : "3 months"} after the published date — first published metrics are expected Q3–Q4 2026 as samples reach significance.
              </div>
            ) : (
              <>
                <div style={{ fontSize: "0.62rem", color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.08em", fontWeight: 700, marginBottom: 8 }}>
                  Across {data.predictions_evaluated} evaluated views over the last {humanDate(data.since_iso)} → {humanDate(data.as_of)}
                </div>
                <div style={{ fontSize: "1.4rem", fontWeight: 700, lineHeight: 1.4 }}>
                  <span style={{
                    color: (overall?.hit_rate ?? 0) >= 0.5 ? "var(--tone-good, #4ade80)" : "var(--tone-warn, #fbbf24)",
                  }}>
                    {pct(overall?.hit_rate)}
                  </span>{" "}
                  directionally correct,{" "}
                  median return{" "}
                  <span style={{
                    color: (overall?.median_return ?? 0) >= 0 ? "var(--tone-good, #4ade80)" : "var(--tone-bad, #f87171)",
                  }}>
                    {pctSigned(overall?.median_return)}
                  </span>{" "}
                  vs S&amp;P{" "}
                  <span style={{ color: "var(--muted)" }}>{pctSigned(overall?.median_sp_return)}</span>
                  .
                </div>
                {data.predictions_total > data.predictions_evaluated && (
                  <div style={{ marginTop: 8, fontSize: "0.8rem", color: "var(--muted)" }}>
                    {data.predictions_total - data.predictions_evaluated} additional predictions are too recent to evaluate over this horizon.
                  </div>
                )}
              </>
            )}
          </section>

          {/* Three view tiles */}
          {!empty && (
            <section style={{ marginBottom: 36 }}>
              <h2 style={{ fontSize: "1.1rem", fontWeight: 700, margin: "0 0 14px", color: "var(--text)" }}>
                By research view
              </h2>
              <div style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))",
                gap: 16,
              }}>
                <HitRateTile view="POSITIVE" bucket={data.by_view.POSITIVE} />
                <HitRateTile view="NEUTRAL" bucket={data.by_view.NEUTRAL} />
                <HitRateTile view="NEGATIVE" bucket={data.by_view.NEGATIVE} />
              </div>
            </section>
          )}

          {/* Phase 7.42 — Predictive Accuracy grid (moved from /accuracy).
              Each metric shows its value when the sample-size threshold is
              hit, or "N of M samples — maturing" with a progress bar when
              it isn't yet. No "Pending" placeholder copy. */}
          <section style={{ marginBottom: 36 }}>
            <h2 style={{ fontSize: "1.1rem", fontWeight: 700, margin: "0 0 6px", color: "var(--text)" }}>
              Predictive accuracy
            </h2>
            <p style={{ fontSize: "0.82rem", color: "var(--muted)", margin: "0 0 14px", lineHeight: 1.55 }}>
              How well our forward-return predictions track real outcomes — Information Coefficient,
              hit rates, profit factor, Brier calibration. Each metric publishes once sample size
              reaches a statistical significance threshold.
            </p>
            <div style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
              gap: 12,
            }}>
              {PRED_ACC_METRICS.map((m) => {
                const metric = predAcc?.metrics?.[m.key];
                const value = metric?.value;
                const publishable = metric?.publishable;
                const sampleSize = metric?.sample_size ?? 0;
                const threshold = m.threshold || 0;
                const isReady = publishable && value != null;
                return (
                  <div key={m.key} style={{
                    background: "var(--card, #15171a)",
                    border: "1px solid var(--border, rgba(255,255,255,0.08))",
                    borderRadius: 8,
                    padding: "14px 16px",
                  }}>
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 6 }}>
                      <span style={{ fontWeight: 700, color: "var(--text)", fontSize: "0.82rem" }}>{m.title}</span>
                      <div style={{
                        width: 7, height: 7, borderRadius: "50%",
                        background: isReady ? "#22c55e" : "var(--muted)",
                      }} />
                    </div>
                    {isReady ? (
                      <>
                        <div style={{
                          fontSize: "1.4rem", fontWeight: 800, letterSpacing: "-0.02em",
                          color: m.color(value), marginBottom: 4,
                        }}>
                          {m.format(value)}
                        </div>
                        {sampleSize > 0 && (
                          <div style={{ fontSize: "0.64rem", color: "var(--muted)", marginTop: 2 }}>
                            Based on {sampleSize} predictions
                          </div>
                        )}
                      </>
                    ) : (
                      <>
                        <div style={{ fontSize: "0.74rem", color: "var(--muted)", marginBottom: 6 }}>
                          {threshold > 0
                            ? `${sampleSize} of ${threshold} samples`
                            : `${sampleSize} samples`}
                        </div>
                        {threshold > 0 && (
                          <div style={{
                            height: 4, borderRadius: 2,
                            background: "var(--bg-inset)",
                            overflow: "hidden", marginBottom: 6,
                          }}>
                            <div style={{
                              width: `${Math.min(100, (sampleSize / threshold) * 100)}%`,
                              height: "100%",
                              background: "var(--accent, #4ea1d3)",
                              borderRadius: 2,
                            }} />
                          </div>
                        )}
                        <div style={{ fontSize: "0.68rem", color: "var(--muted)", fontStyle: "italic" }}>
                          Maturing — publishes at {threshold} samples
                        </div>
                      </>
                    )}
                    <div style={{ fontSize: "0.7rem", color: "var(--muted)", marginTop: 6, lineHeight: 1.45 }}>
                      {m.desc}
                    </div>
                    <div style={{ fontSize: "0.66rem", color: "var(--muted)", marginTop: 4 }}>
                      {m.industry}
                    </div>
                  </div>
                );
              })}
            </div>
          </section>

          {/* Phase 7.42 — Alpha vs S&P + conviction calibration
              (moved from /accuracy's legacy Track Record section).
              Both come from /engines/accuracy/track-record — the
              "legacyTR" endpoint — which reads the same analyst_predictions
              ledger but aggregates differently from /track-record/summary. */}
          {legacyTR?.track_record && (
            <section style={{ marginBottom: 36 }}>
              <h2 style={{ fontSize: "1.1rem", fontWeight: 700, margin: "0 0 14px", color: "var(--text)" }}>
                Alpha vs S&amp;P 500
              </h2>
              <div style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
                gap: 12,
              }}>
                <div style={{
                  background: "var(--card, #15171a)",
                  border: "1px solid var(--border, rgba(255,255,255,0.08))",
                  borderRadius: 8,
                  padding: "16px 18px",
                }}>
                  <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 4, fontWeight: 600 }}>Hit Rate (90-day)</div>
                  <div style={{
                    fontSize: "1.8rem", fontWeight: 800, letterSpacing: "-0.02em",
                    color: (legacyTR.track_record.hit_rate_90d ?? 0) >= 0.55 ? "#22c55e"
                      : (legacyTR.track_record.hit_rate_90d ?? 0) >= 0.50 ? "#eab308" : "var(--muted)",
                  }}>
                    {legacyTR.track_record.hit_rate_90d != null
                      ? `${(legacyTR.track_record.hit_rate_90d * 100).toFixed(1)}%`
                      : "—"}
                  </div>
                  <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 4 }}>
                    POSITIVE views that outperformed the S&amp;P
                  </div>
                </div>
                <div style={{
                  background: "var(--card, #15171a)",
                  border: "1px solid var(--border, rgba(255,255,255,0.08))",
                  borderRadius: 8,
                  padding: "16px 18px",
                }}>
                  <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 4, fontWeight: 600 }}>Average Alpha</div>
                  <div style={{
                    fontSize: "1.8rem", fontWeight: 800, letterSpacing: "-0.02em",
                    color: (legacyTR.track_record.avg_alpha ?? 0) > 0 ? "#22c55e" : "var(--muted)",
                  }}>
                    {legacyTR.track_record.avg_alpha != null
                      ? `${legacyTR.track_record.avg_alpha > 0 ? "+" : ""}${(legacyTR.track_record.avg_alpha * 100).toFixed(1)}%`
                      : "—"}
                  </div>
                  <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 4 }}>
                    Excess return vs S&amp;P over 90 days
                  </div>
                </div>
                <div style={{
                  background: "var(--card, #15171a)",
                  border: "1px solid var(--border, rgba(255,255,255,0.08))",
                  borderRadius: 8,
                  padding: "16px 18px",
                }}>
                  <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 4, fontWeight: 600 }}>Evaluated</div>
                  <div style={{ fontSize: "1.8rem", fontWeight: 800, letterSpacing: "-0.02em", color: "var(--text)" }}>
                    {legacyTR.track_record.evaluated ?? "—"}
                  </div>
                  <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 4 }}>
                    Matured predictions assessed
                  </div>
                </div>
              </div>
            </section>
          )}

          {/* Conviction calibration — when Dawo is more confident, hit rate should rise. */}
          {legacyTR?.calibration && Object.keys(legacyTR.calibration).length >= 2 && (
            <section style={{ marginBottom: 36 }}>
              <h2 style={{ fontSize: "1.1rem", fontWeight: 700, margin: "0 0 6px", color: "var(--text)" }}>
                Conviction calibration
              </h2>
              <p style={{ fontSize: "0.82rem", color: "var(--muted)", margin: "0 0 14px", lineHeight: 1.55 }}>
                When Dawo is more confident, the hit rate should be higher. Each bucket shows the
                conviction-score range and how often those calls outperformed.
              </p>
              <div style={{
                background: "var(--card, #15171a)",
                border: "1px solid var(--border, rgba(255,255,255,0.08))",
                borderRadius: 8,
                padding: "16px 18px",
              }}>
                <div style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
                  {Object.entries(legacyTR.calibration)
                    .sort(([a], [b]) => a.localeCompare(b))
                    .map(([bucket, row]: [string, any]) => {
                      const hr = row?.hit_rate ?? 0;
                      const calls = row?.calls ?? 0;
                      const barColor = hr >= 0.60 ? "#22c55e" : hr >= 0.50 ? "#eab308" : "#ef4444";
                      return (
                        <div key={bucket} style={{ flex: "1 1 110px", minWidth: 100, textAlign: "center" }}>
                          <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginBottom: 4 }}>{bucket}</div>
                          <div style={{
                            height: 5, borderRadius: 3,
                            background: "var(--bg-inset)",
                            overflow: "hidden", marginBottom: 4,
                          }}>
                            <div style={{ width: `${Math.min(100, hr * 100)}%`, height: "100%", background: barColor }} />
                          </div>
                          <div style={{ fontSize: "0.82rem", fontWeight: 700, color: barColor }}>
                            {(hr * 100).toFixed(0)}%
                          </div>
                          <div style={{ fontSize: "0.62rem", color: "var(--muted)" }}>{calls} calls</div>
                        </div>
                      );
                    })}
                </div>
              </div>
            </section>
          )}

          {/* Methodology */}
          <section style={{ marginBottom: 36 }}>
            <details style={{
              padding: "16px 18px",
              background: "var(--card2, #1a1c20)",
              border: "1px solid var(--border, rgba(255,255,255,0.08))",
              borderRadius: 10,
            }}>
              <summary style={{ cursor: "pointer", fontSize: "0.88rem", fontWeight: 700, color: "var(--text)" }}>
                How we count hits
              </summary>
              <div style={{ marginTop: 12, fontSize: "0.82rem", color: "var(--text)", lineHeight: 1.65, display: "flex", flexDirection: "column", gap: 8 }}>
                <p>
                  Every research view falls into one of three directional buckets — POSITIVE, NEUTRAL,
                  or NEGATIVE — and lands in the published track record only after enough time has
                  passed to evaluate the call against actual market data.
                </p>
                <ul style={{ margin: 0, paddingLeft: 20, display: "flex", flexDirection: "column", gap: 4 }}>
                  <li>
                    <strong>POSITIVE hit</strong>: stock returned ≥ {pct(data.thresholds.positive_min_return)} over the horizon.
                  </li>
                  <li>
                    <strong>NEGATIVE hit</strong>: stock returned ≤ {pct(data.thresholds.negative_max_return)} over the horizon.
                  </li>
                  <li>
                    <strong>NEUTRAL hit</strong>: stock stayed within ±{pct(Math.abs(data.thresholds.neutral_band[0]))} (range-bound is the prediction).
                  </li>
                </ul>
                <p style={{ marginTop: 8 }}>
                  We also report a stronger <strong>magnitude correctness</strong> metric — did the
                  stock actually reach the published target — under &quot;Reached target&quot; on each
                  tile. The S&amp;P benchmark return is computed over the same horizon for every
                  prediction so the &quot;beat S&amp;P&quot; rate is apples-to-apples.
                </p>
                <p style={{ color: "var(--muted)", marginTop: 4 }}>
                  The public view reports ≥ {Math.round(data.thresholds.min_since_days / 30)} months of history.
                </p>
                {/* Phase 7.42 — include predictive-accuracy metric
                    definitions + sample-size thresholds so the whole
                    forward-return story is documented on one page. */}
                <p style={{ marginTop: 12 }}>
                  <strong>Predictive-accuracy sample thresholds:</strong>
                </p>
                <ul style={{ margin: 0, paddingLeft: 20, display: "flex", flexDirection: "column", gap: 4 }}>
                  {PRED_ACC_METRICS.map((m) => (
                    <li key={m.key}>
                      <strong>{m.title}</strong>
                      {m.threshold > 0 ? ` — publishes at ${m.threshold} evaluated predictions. ` : " — always publishable. "}
                      {m.industry}.
                    </li>
                  ))}
                </ul>
              </div>
            </details>
          </section>

          {/* Best + worst calls */}
          {!empty && (
            <section style={{ display: "flex", flexDirection: "column", gap: 28, marginBottom: 36 }}>
              <CallsTable
                title="Largest correct calls"
                description="Directionally correct views with the largest moves in the predicted direction."
                calls={data.best_calls}
              />
              <CallsTable
                title="Largest incorrect calls"
                description="Views that moved against the prediction."
                calls={data.worst_calls}
              />
            </section>
          )}

          {/* Conviction breakdown — collapsible */}
          {!empty && Object.keys(data.by_conviction).length > 0 && (
            <section style={{ marginBottom: 28 }}>
              <details>
                <summary style={{ cursor: "pointer", fontSize: "0.88rem", fontWeight: 700, color: "var(--text)" }}>
                  Hit rate by conviction
                </summary>
                <div style={{ marginTop: 12, display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 12 }}>
                  {Object.entries(data.by_conviction).map(([label, bucket]) => (
                    <div key={label} style={{
                      padding: "12px 14px",
                      background: "var(--card2, #1a1c20)",
                      border: "1px solid var(--border, rgba(255,255,255,0.08))",
                      borderRadius: 8,
                    }}>
                      <div style={{ fontSize: "0.62rem", textTransform: "uppercase", letterSpacing: "0.06em", fontWeight: 700, color: "var(--muted)" }}>
                        Conviction {label}
                      </div>
                      <div style={{ fontSize: "1.4rem", fontWeight: 700, marginTop: 2, color: "var(--text)" }}>
                        {pct(bucket.hit_rate)}
                      </div>
                      <div style={{ fontSize: "0.74rem", color: "var(--muted)", marginTop: 2 }}>
                        {bucket.evaluated} of {bucket.count} evaluated · median {pctSigned(bucket.median_return)}
                      </div>
                    </div>
                  ))}
                </div>
              </details>
            </section>
          )}

          {/* Sector breakdown — collapsible */}
          {!empty && Object.keys(data.by_sector).length > 0 && (
            <section style={{ marginBottom: 28 }}>
              <details>
                <summary style={{ cursor: "pointer", fontSize: "0.88rem", fontWeight: 700, color: "var(--text)" }}>
                  Hit rate by sector
                </summary>
                <div style={{ marginTop: 12, display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 12 }}>
                  {Object.entries(data.by_sector)
                    .sort((a, b) => (b[1].evaluated || 0) - (a[1].evaluated || 0))
                    .map(([sector, bucket]) => (
                    <div key={sector} style={{
                      padding: "12px 14px",
                      background: "var(--card2, #1a1c20)",
                      border: "1px solid var(--border, rgba(255,255,255,0.08))",
                      borderRadius: 8,
                    }}>
                      <div style={{ fontSize: "0.62rem", textTransform: "uppercase", letterSpacing: "0.06em", fontWeight: 700, color: "var(--muted)" }}>
                        {sector}
                      </div>
                      <div style={{ fontSize: "1.4rem", fontWeight: 700, marginTop: 2, color: "var(--text)" }}>
                        {pct(bucket.hit_rate)}
                      </div>
                      <div style={{ fontSize: "0.74rem", color: "var(--muted)", marginTop: 2 }}>
                        {bucket.evaluated} of {bucket.count} evaluated · median {pctSigned(bucket.median_return)}
                      </div>
                    </div>
                  ))}
                </div>
              </details>
            </section>
          )}

          {/* Footer link to accuracy page */}
          <footer style={{ marginTop: 48, fontSize: "0.78rem", color: "var(--muted)", textAlign: "center" }}>
            See also{" "}
            <Link href="/accuracy" style={{ color: "var(--accent-text, #4ea1d3)" }}>
              methodology and computational validation →
            </Link>
          </footer>
        </>
      )}
      </>)}

      </main>

      {/* Footer — uses landing page CSS classes for consistency with the
          other external-facing pages. */}
      <footer className="landingFooter">
        <div className="landingFooterLinks">
          <a href="/">Home</a>
          <a href="/accuracy">Accuracy</a>
          <a href="/contact">Contact</a>
          <a href="/terms">Terms</a>
          <a href="/privacy">Privacy</a>
        </div>
        <div className="landingFooterCopy">&copy; 2026 Dawo</div>
        <div className="landingFooterBeta">
          <span className="landingFooterBetaTag">BETA</span>
          <span>Feedback shapes the roadmap.</span>
          <a href="/contact" className="landingFooterBetaLink">Send feedback →</a>
        </div>
        <p className="landingDisclaimer">
          Dawo provides data-driven portfolio analysis for informational and educational purposes only.
          Nothing on this page constitutes investment advice. Past performance does not guarantee future results.
        </p>
      </footer>
    </div>
  );
}
