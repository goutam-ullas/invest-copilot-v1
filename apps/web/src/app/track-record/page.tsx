"use client";

/**
 * /track-record — Phase 7.37 public hit-rate page.
 *
 * The single most important trust signal we publish. Honesty by
 * construction:
 *   - Hit definitions are stated upfront in the methodology box.
 *   - Best-calls AND worst-calls are both shown (no cherry-picking).
 *   - Predictions too recent to evaluate are surfaced as a separate
 *     count rather than silently dropped.
 *   - Server-enforced minimum window (≥12mo) prevents narrowing the
 *     time range to flatter the numbers.
 *
 * Renders the aggregation from /track-record/summary into:
 *   1. Top-line hit-rate banner
 *   2. Three big tiles by view bucket (POSITIVE / NEUTRAL / NEGATIVE)
 *   3. Methodology box with explicit thresholds
 *   4. Best-calls + worst-calls transparency tables
 *   5. (Optional) conviction + sector breakdowns
 */

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { getTrackRecordSummary } from "@/lib/client";
import { HitRateTile, type Bucket } from "@/components/track-record/HitRateTile";
import { CallsTable, type Call } from "@/components/track-record/CallsTable";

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

export default function TrackRecordPage() {
  const [horizon, setHorizon] = useState<"3mo" | "6mo" | "12mo">("12mo");
  const [data, setData] = useState<Summary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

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

  const overall = data?.overall;
  const empty = !data || data.predictions_evaluated === 0;

  return (
    <main style={{
      maxWidth: 1080,
      margin: "0 auto",
      padding: "48px 24px 96px",
      color: "var(--text)",
    }}>
      {/* Top-of-page framing — sets expectations BEFORE numbers appear. */}
      <div style={{
        marginBottom: 24,
        padding: "12px 14px",
        background: "rgba(78, 161, 211, 0.08)",
        border: "1px solid rgba(78, 161, 211, 0.25)",
        borderRadius: 8,
        fontSize: "0.8rem",
        lineHeight: 1.55,
        color: "var(--text)",
      }}>
        <strong>Honest scoring.</strong> Hit thresholds are defined before each prediction is
        evaluated; we never delete a view; misses are reported alongside wins. Markets are noisy and
        our hit rate will never be 100% — what matters is whether the analytical process is
        directionally useful and whether you can see exactly when it isn't.
      </div>

      <header style={{ marginBottom: 32 }}>
        <h1 style={{ fontSize: "2.2rem", fontWeight: 800, margin: 0, lineHeight: 1.2 }}>
          Track record
        </h1>
        <p style={{ marginTop: 8, fontSize: "0.95rem", color: "var(--muted)", lineHeight: 1.55 }}>
          How directionally accurate Dawo&apos;s research views have been over their stated horizon,
          measured against actual market returns and the S&amp;P 500 benchmark.
        </p>
      </header>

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
              background: horizon === h ? "rgba(78, 161, 211, 0.12)" : "transparent",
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
        <div style={{ padding: 80, textAlign: "center", color: "var(--muted)" }}>
          Loading track record…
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
                {horizon === "12mo" ? "12 months" : horizon === "6mo" ? "6 months" : "3 months"} after the published date.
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
                  Window enforcement: the public view always reports ≥ {Math.round(data.thresholds.min_since_days / 30)} months of history. No
                  cherry-picked short windows.
                </p>
              </div>
            </details>
          </section>

          {/* Best + worst calls */}
          {!empty && (
            <section style={{ display: "flex", flexDirection: "column", gap: 28, marginBottom: 36 }}>
              <CallsTable
                title="Biggest wins"
                description="Where the analysis worked best — directionally correct calls with the largest absolute moves in the predicted direction."
                calls={data.best_calls}
              />
              <CallsTable
                title="Biggest misses"
                description="Where the analysis was wrong. We publish these as loudly as the wins — that's the contract."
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
              the calibration framework
            </Link>{" "}
            for the full validation pipeline behind every research view.
          </footer>
        </>
      )}
    </main>
  );
}
