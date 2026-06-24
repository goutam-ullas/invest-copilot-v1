"use client";

/**
 * ConsensusTrendPanel — WSJ-style time-series consensus surface.
 *
 * Four stacked subsections fed from a single backend endpoint
 * (/engines/consensus-trend/{symbol}):
 *
 *   1. Analyst Ratings — 5 buckets × 3 time slices (3mo / 1mo / Current)
 *   2. Estimate Trends — next 2 upcoming quarters, current vs 1mo vs 3mo
 *   3. Per-share earnings range chart — last 6 actuals + next 2 future
 *   4. Stock Price Target — high / median / low / average / current
 *
 * Each subsection self-hides when its data block is empty. The whole
 * panel hides when all four are empty (cold symbol). Wrap-in-error
 * boundary in the parent so a bad payload doesn't kill ValuationTab.
 */

import { useEffect, useMemo, useState } from "react";
import {
  getConsensusTrend,
  type ConsensusTrendResponse,
  type ConsensusTrendRatingSlot,
  type ConsensusTrendEstimateTrend,
  type ConsensusTrendQuarterHistory,
  type ConsensusTrendFutureQuarter,
} from "@/lib/client";
import { useFormat } from "@/lib/useFormat";
import { streetRatingLabel } from "@/lib/signals";
import { TabSectionDivider } from "../tabs/TabSectionDivider";

type Props = { symbol: string };

const BUCKETS: { key: keyof ConsensusTrendRatingSlot; label: string }[] = [
  { key: "strong_buy", label: "Strong Buy" },
  { key: "buy", label: "Buy" },
  { key: "hold", label: "Hold" },
  { key: "sell", label: "Sell" },
  { key: "strong_sell", label: "Strong Sell" },
];

const COL_LABELS = ["3 months ago", "1 month ago", "Current"] as const;

function consensusColor(rating: number | null): string {
  if (rating == null) return "var(--muted)";
  if (rating >= 3.5) return "var(--tone-good)";
  if (rating >= 2.5) return "var(--muted)";
  return "var(--tone-bad)";
}

function trendChipStyles(trend: string): { bg: string; fg: string; arrow: string; label: string } {
  if (trend === "raising") return { bg: "rgba(34,197,94,0.10)", fg: "var(--tone-good)", arrow: "▲", label: "Raising" };
  if (trend === "cutting") return { bg: "rgba(248,113,113,0.10)", fg: "var(--tone-bad)", arrow: "▼", label: "Cutting" };
  return { bg: "var(--bg-inset)", fg: "var(--muted)", arrow: "▬", label: "Stable" };
}

// Surprise → dot color, matching consensus_engine._surprise_dir (±2%).
function surpriseColor(pct: number | null | undefined): string {
  if (pct == null) return "var(--muted)";
  if (pct > 2) return "var(--tone-good)";
  if (pct < -2) return "var(--tone-bad)";
  return "var(--muted)";
}

// ── Subsection 1: Analyst Ratings ────────────────────────────────────────────
function RatingsSection({ history }: { history: ConsensusTrendRatingSlot[] }) {
  // Common bar max across all 9 cells so visual comparability holds.
  const maxCount = useMemo(() => {
    let m = 0;
    for (const slot of history) {
      for (const b of BUCKETS) {
        const v = slot[b.key] as number;
        if (v > m) m = v;
      }
    }
    return Math.max(m, 1);
  }, [history]);

  if (history.length === 0) return null;

  return (
    <div>
      {/* Column headers */}
      <div style={{ display: "grid", gridTemplateColumns: "100px repeat(3, 1fr)", gap: 8, marginBottom: 6 }}>
        <div />
        {COL_LABELS.map((label, i) => (
          <div key={label} style={{ textAlign: "right" }}>
            <div style={{ fontSize: "0.66rem", fontWeight: 700, letterSpacing: "0.06em", textTransform: "uppercase", color: "var(--muted)" }}>
              {label}
            </div>
            <div style={{ fontSize: "0.62rem", color: "var(--muted)", opacity: 0.7 }}>
              {history[i]?.as_of || "—"}
              {history[i]?.partial && (
                <span title="snapshot incomplete" style={{ marginLeft: 4, opacity: 0.7 }}>·</span>
              )}
            </div>
          </div>
        ))}
      </div>

      {/* Rating rows */}
      {BUCKETS.map((b) => (
        <div key={b.key} style={{ display: "grid", gridTemplateColumns: "100px repeat(3, 1fr)", gap: 8, alignItems: "center", padding: "4px 0" }}>
          <div style={{ fontSize: "0.78rem", color: "var(--text)" }}>{b.label}</div>
          {history.map((slot, idx) => {
            const v = slot[b.key] as number;
            const pct = (v / maxCount) * 100;
            return (
              <div key={idx} style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <div style={{ flex: 1, background: "var(--bg-inset)", borderRadius: 2, height: 14, overflow: "hidden" }}>
                  <div style={{ width: `${pct}%`, height: "100%", background: v > 0 ? "var(--accent, #1A8FD4)" : "transparent", opacity: slot.partial ? 0.4 : 0.85 }} />
                </div>
                <span className="rd-num" style={{ fontSize: "0.74rem", color: "var(--text)", minWidth: 22, textAlign: "right" }}>{v}</span>
              </div>
            );
          })}
        </div>
      ))}

      {/* Consensus pill row */}
      <div style={{ display: "grid", gridTemplateColumns: "100px repeat(3, 1fr)", gap: 8, alignItems: "center", marginTop: 8, paddingTop: 8, borderTop: "1px solid var(--border)" }}>
        <div style={{ fontSize: "0.66rem", fontWeight: 700, letterSpacing: "0.06em", textTransform: "uppercase", color: "var(--muted)" }}>
          Consensus
        </div>
        {history.map((slot, idx) => (
          <div key={idx} style={{ textAlign: "right" }}>
            <span
              style={{
                fontSize: "0.66rem",
                fontWeight: 700,
                letterSpacing: "0.04em",
                textTransform: "uppercase",
                color: consensusColor(slot.consensus_rating),
              }}
              title={slot.consensus_rating != null ? `Rating: ${slot.consensus_rating.toFixed(2)} / 5.0` : "no rating available"}
            >
              {streetRatingLabel(slot.consensus_rating)}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

// ── Subsection 2: Estimate Trends ────────────────────────────────────────────
function EstimateTrendsSection({ trends }: { trends: ConsensusTrendEstimateTrend[] }) {
  if (trends.length === 0) return null;
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 12 }}>
      {trends.map((q) => {
        const chip = trendChipStyles(q.trend);
        return (
          <div key={q.period_end} style={{ border: "1px solid var(--border)", borderRadius: 8, padding: 12 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
              <span style={{ fontSize: "0.78rem", fontWeight: 700, color: "var(--text)" }}>{q.label} Estimate Trends</span>
              <span
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 3,
                  fontSize: "0.62rem",
                  fontWeight: 700,
                  letterSpacing: "0.04em",
                  textTransform: "uppercase",
                  padding: "2px 6px",
                  borderRadius: 4,
                  background: chip.bg,
                  color: chip.fg,
                }}
              >
                <span aria-hidden>{chip.arrow}</span>
                {chip.label}
              </span>
            </div>
            {[
              { label: "Current", v: q.current },
              { label: "1 month ago", v: q.one_month_ago },
              { label: "3 months ago", v: q.three_months_ago },
            ].map((row) => (
              <div key={row.label} style={{ display: "flex", justifyContent: "space-between", padding: "4px 0", fontSize: "0.76rem" }}>
                <span style={{ color: "var(--muted)" }}>{row.label}</span>
                <span className="rd-num" style={{ color: "var(--text)", fontWeight: 600 }}>
                  {row.v != null ? `$${row.v.toFixed(2)}` : "—"}
                </span>
              </div>
            ))}
          </div>
        );
      })}
    </div>
  );
}

// ── Subsection 3: Per-share earnings range chart ─────────────────────────────
function EarningsRangeChart({
  past,
  future,
  nextReportDate,
}: {
  past: ConsensusTrendQuarterHistory[];
  future: ConsensusTrendFutureQuarter[];
  nextReportDate?: string | null;
}) {
  const { fmtDS } = useFormat();
  const data = useMemo(() => {
    // Build a unified series: each entry has consensus + range (optional)
    // + actual (past only). Chronological L → R.
    const items: Array<{
      label: string;
      consensus: number | null;
      range_low: number | null;
      range_high: number | null;
      actual: number | null;
      surprise_pct: number | null;
      isFuture: boolean;
    }> = [];
    for (const p of past) {
      items.push({
        label: p.label,
        consensus: p.consensus,
        range_low: p.range_low,
        range_high: p.range_high,
        actual: p.actual,
        surprise_pct: p.surprise_pct,
        isFuture: false,
      });
    }
    for (const f of future) {
      items.push({
        label: f.label,
        consensus: f.consensus,
        range_low: f.range_low,
        range_high: f.range_high,
        actual: null,
        surprise_pct: null,
        isFuture: true,
      });
    }
    return items;
  }, [past, future]);

  if (data.length === 0) return null;

  // Y-axis scale. Pull from any of range_low / range_high / consensus /
  // actual. Pad ±10%.
  const allValues: number[] = [];
  for (const d of data) {
    if (d.range_low != null) allValues.push(d.range_low);
    if (d.range_high != null) allValues.push(d.range_high);
    if (d.consensus != null) allValues.push(d.consensus);
    if (d.actual != null) allValues.push(d.actual);
  }
  if (allValues.length === 0) return null;
  let yMin = Math.min(...allValues);
  let yMax = Math.max(...allValues);
  const pad = Math.max((yMax - yMin) * 0.15, Math.abs(yMax) * 0.05, 0.1);
  yMin -= pad;
  yMax += pad;

  const W = 600;
  const H = 200;
  const padX = 40;
  const padY = 24;
  const chartW = W - padX * 2;
  const chartH = H - padY * 2;
  const colW = chartW / data.length;
  const barWidth = Math.min(colW * 0.5, 28);

  const yScale = (v: number) => padY + (1 - (v - yMin) / (yMax - yMin)) * chartH;

  return (
    <div>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: 8 }}>
        <span style={{ fontSize: "0.78rem", fontWeight: 700, color: "var(--text)" }}>Per-share earnings · actuals & estimates</span>
        {nextReportDate && (
          <span style={{ fontSize: "0.7rem", color: "var(--muted)" }}>
            Next report: {fmtDS(nextReportDate)}
          </span>
        )}
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} style={{ width: "100%", height: "auto", display: "block" }} preserveAspectRatio="xMidYMid meet">
        {/* y-axis baseline */}
        <line x1={padX} y1={padY} x2={padX} y2={H - padY} stroke="rgba(148,163,184,0.28)" />
        <line x1={padX} y1={H - padY} x2={W - padX} y2={H - padY} stroke="rgba(148,163,184,0.28)" />
        {/* y-axis labels (min/max only — keep it minimal) */}
        <text x={padX - 6} y={padY + 4} fontSize={10} textAnchor="end" fill="var(--muted)">
          ${yMax.toFixed(2)}
        </text>
        <text x={padX - 6} y={H - padY + 4} fontSize={10} textAnchor="end" fill="var(--muted)">
          ${yMin.toFixed(2)}
        </text>
        {data.map((d, i) => {
          const cx = padX + colW * i + colW / 2;
          const rangeAvailable = d.range_low != null && d.range_high != null;
          const consensusY = d.consensus != null ? yScale(d.consensus) : null;
          const actualY = d.actual != null ? yScale(d.actual) : null;
          return (
            <g key={`${d.label}-${i}`}>
              {/* range bar */}
              {rangeAvailable && (
                <rect
                  x={cx - barWidth / 2}
                  y={yScale(d.range_high!)}
                  width={barWidth}
                  height={Math.max(yScale(d.range_low!) - yScale(d.range_high!), 1)}
                  fill="rgba(26,143,212,0.18)"
                  rx={2}
                />
              )}
              {/* consensus midline */}
              {consensusY != null && (
                <line
                  x1={cx - barWidth / 2}
                  x2={cx + barWidth / 2}
                  y1={consensusY}
                  y2={consensusY}
                  stroke="rgba(26,143,212,0.6)"
                  strokeWidth={1.5}
                />
              )}
              {/* actual dot (past only) */}
              {actualY != null && (
                <circle cx={cx} cy={actualY} r={4} fill={surpriseColor(d.surprise_pct)} stroke="var(--card, #12121e)" strokeWidth={1.5}>
                  <title>{`${d.label}: actual $${d.actual?.toFixed(2)} vs consensus $${d.consensus?.toFixed(2) ?? "—"}${d.surprise_pct != null ? ` (${d.surprise_pct > 0 ? "+" : ""}${d.surprise_pct.toFixed(1)}%)` : ""}`}</title>
                </circle>
              )}
              {/* x-axis label */}
              <text x={cx} y={H - padY + 16} fontSize={10} textAnchor="middle" fill={d.isFuture ? "var(--muted)" : "var(--text)"}>
                {d.label}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}

// A consensus price-target aggregate is corrupt when its high / median / low /
// average are all present and identical — a real sell-side consensus always has
// dispersion. FMP's price-target-consensus endpoint intermittently returns such
// degenerate rows (observed NVDA 2026-06: high=median=low=average=$139 on a
// $200 BUY-rated stock), which would render a table of four wrong, contradictory
// "-30.5%" rows. Treat it as no price-target data so the table is omitted —
// matching the backend's own degenerate-target suppression. The hero's
// StreetConsensusCard still shows the authoritative analyst-captured consensus.
function priceTargetIsDegenerate(
  pt: NonNullable<ConsensusTrendResponse["price_target"]>,
): boolean {
  const vals = [pt.high, pt.median, pt.low, pt.average].filter(
    (v): v is number => v != null && Number.isFinite(v),
  );
  return vals.length >= 3 && vals.every((v) => v === vals[0]);
}

// ── Subsection 4: Stock Price Target ─────────────────────────────────────────
function PriceTargetTable({ pt }: { pt: NonNullable<ConsensusTrendResponse["price_target"]> }) {
  const { fmtC } = useFormat();
  const cur = pt.current_price ?? null;
  const rows: { label: string; value: number | null; highlight?: boolean }[] = [
    { label: "High", value: pt.high },
    { label: "Median", value: pt.median },
    { label: "Low", value: pt.low },
    { label: "Average", value: pt.average, highlight: true },
    { label: "Current Price", value: cur },
  ];
  return (
    <div>
      <div style={{ fontSize: "0.78rem", fontWeight: 700, color: "var(--text)", marginBottom: 8 }}>
        Stock Price Target
      </div>
      <div style={{ border: "1px solid var(--border)", borderRadius: 8, overflow: "hidden" }}>
        {rows.map((r, idx) => {
          const isCurrent = r.label === "Current Price";
          const pctVsCurrent = !isCurrent && cur != null && r.value != null && cur > 0
            ? ((r.value - cur) / cur) * 100
            : null;
          return (
            <div
              key={r.label}
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                padding: "8px 12px",
                background: r.highlight ? "rgba(26,143,212,0.08)" : "transparent",
                borderTop: idx > 0 ? "1px solid var(--border)" : "none",
                fontSize: "0.78rem",
              }}
            >
              <span style={{ color: r.highlight ? "var(--accent, #1A8FD4)" : "var(--muted)", fontWeight: r.highlight ? 700 : 500 }}>
                {r.label}
              </span>
              <span style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
                <span className="rd-num" style={{ color: "var(--text)", fontWeight: 600 }}>
                  {r.value != null ? fmtC(r.value) : "—"}
                </span>
                {pctVsCurrent != null && (
                  <span
                    className="rd-num"
                    style={{
                      fontSize: "0.72rem",
                      fontWeight: 600,
                      color: pctVsCurrent >= 0 ? "var(--tone-good)" : "var(--tone-bad)",
                      minWidth: 60,
                      textAlign: "right",
                    }}
                  >
                    {pctVsCurrent >= 0 ? "+" : ""}{pctVsCurrent.toFixed(1)}%
                  </span>
                )}
                {pctVsCurrent == null && !isCurrent && <span style={{ minWidth: 60 }} />}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

// ── Main panel ───────────────────────────────────────────────────────────────
export function ConsensusTrendPanel({ symbol }: Props) {
  const [data, setData] = useState<ConsensusTrendResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    getConsensusTrend(symbol)
      .then((res) => {
        if (cancelled) return;
        if (!res?.ok) {
          setError(res?.error || "Failed to load consensus trend");
          setData(null);
        } else {
          setData(res);
        }
      })
      .catch((e) => {
        if (cancelled) return;
        setError(String(e?.message || e));
        setData(null);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [symbol]);

  if (loading) {
    return (
      <>
        <TabSectionDivider label="Street consensus" />
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          {[0, 1, 2].map((i) => (
            <div key={i} style={{ height: 60, background: "var(--bg-inset)", borderRadius: 8 }} />
          ))}
        </div>
      </>
    );
  }
  if (error || !data) return null;

  const ratings = (data.rating_history || []).filter((r) =>
    [r.strong_buy, r.buy, r.hold, r.sell, r.strong_sell].some((v) => v > 0),
  );
  const trends = (data.estimate_trends || []).filter((t) => t.current != null || t.one_month_ago != null || t.three_months_ago != null);
  const past = (data.quarterly_history || []).filter((q) => q.actual != null);
  const future = (data.future_quarters || []).filter((f) => f.consensus != null);
  const pt = data.price_target;
  const hasPt =
    pt &&
    (pt.high != null || pt.low != null || pt.average != null) &&
    !priceTargetIsDegenerate(pt);

  // Hide panel entirely when nothing to show.
  if (!ratings.length && !trends.length && !past.length && !future.length && !hasPt) {
    return null;
  }

  return (
    <>
      <TabSectionDivider label="Street consensus" />
      <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
        {ratings.length > 0 && <RatingsSection history={ratings} />}
        {trends.length > 0 && <EstimateTrendsSection trends={trends} />}
        {(past.length > 0 || future.length > 0) && (
          <EarningsRangeChart past={past} future={future} nextReportDate={data.next_report_date} />
        )}
        {hasPt && pt && <PriceTargetTable pt={pt} />}
      </div>
    </>
  );
}
