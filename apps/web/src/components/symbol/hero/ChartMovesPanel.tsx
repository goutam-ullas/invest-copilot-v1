"use client";

import { useState } from "react";
import type { ChartNarrativeResponse, ChartMoveAnnotation, ChartTrendAnnotation } from "@/lib/types";

// Tier 3 — "What moved the stock". Lifts the move-attribution out of the chart's
// hover-only tooltips into a browsable, collapsible timeline: the narrative
// summary up top, then each significant move (most-recent first) with its
// market-adjusted size and what drove it (a named event, the broad market, or
// no clear catalyst). Deterministic — reads the chart_narrative payload the
// chart already fetches. Renders nothing when there's no attribution data.

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function md(iso?: string | null): string {
  if (!iso || !/^\d{4}-\d{2}-\d{2}/.test(iso)) return iso || "";
  const [, m, d] = iso.slice(0, 10).split("-");
  return `${MONTHS[Number(m) - 1] || m} ${Number(d)}`;
}

function moveDateLabel(m: ChartMoveAnnotation): string {
  if ((m.n_days ?? 1) > 1 && m.start_date && m.end_date) {
    return `${md(m.start_date)}–${md(m.end_date)}`;
  }
  return md(m.date);
}

/** Short attribution tag for the headline row. */
function attribution(m: ChartMoveAnnotation): { tag: string; tone: "event" | "market" | "none" } {
  if (m.explained_by) return { tag: `Driven by: ${m.explained_by}`, tone: "event" };
  if (m.market_driven) return { tag: "Moved with the market", tone: "market" };
  return { tag: "No clear catalyst", tone: "none" };
}

function weeksLabel(n: number): string {
  const w = Math.max(1, Math.round((n || 0) / 5));
  return `${w} week${w === 1 ? "" : "s"}`;
}
function trendDateLabel(t: ChartTrendAnnotation): string {
  return t.in_progress ? `Since ${md(t.start_date)}` : `${md(t.start_date)}–${md(t.end_date)}`;
}
const subHeader: React.CSSProperties = {
  fontSize: "0.62rem", fontWeight: 700, textTransform: "uppercase",
  letterSpacing: "0.05em", color: "var(--muted)", padding: "8px 14px 2px",
};

export default function ChartMovesPanel({
  narrative,
}: {
  narrative: ChartNarrativeResponse | null;
}) {
  const [open, setOpen] = useState(false);

  const moves = (narrative?.move_annotations || [])
    .slice()
    // most-recent first by anchor date
    .sort((a, b) => (b.date || "").localeCompare(a.date || ""));
  const trends = (narrative?.trend_annotations || [])
    .slice()
    .sort((a, b) => (b.end_date || "").localeCompare(a.end_date || ""));   // most-recent first
  const summary = narrative?.summary || null;
  const hasRows = moves.length > 0 || trends.length > 0;

  if (!narrative || (!hasRows && !summary)) return null;

  return (
    <div
      style={{
        border: "1px solid var(--border)",
        borderRadius: 12,
        background: "rgba(255,255,255,0.02)",
        overflow: "hidden",
      }}
    >
      <button
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        style={{
          width: "100%",
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 10,
          padding: "10px 14px",
          background: "transparent",
          border: "none",
          cursor: hasRows ? "pointer" : "default",
          textAlign: "left",
          color: "inherit",
        }}
      >
        <div style={{ minWidth: 0 }}>
          <div style={{ fontSize: "0.82rem", fontWeight: 700, letterSpacing: "0.01em" }}>
            What moved the stock{" "}
            <span style={{ fontSize: "0.66rem", fontWeight: 500, color: "var(--muted)" }}>
              · last 12 months
            </span>
          </div>
          {summary && (
            <div
              style={{
                fontSize: "0.72rem",
                color: "var(--muted)",
                marginTop: 2,
                lineHeight: 1.35,
                overflow: "hidden",
                textOverflow: "ellipsis",
                whiteSpace: open ? "normal" : "nowrap",
              }}
            >
              {summary}
            </div>
          )}
        </div>
        {hasRows && (
          <span
            aria-hidden
            style={{
              flexShrink: 0,
              fontSize: "0.7rem",
              color: "var(--muted)",
              transform: open ? "rotate(180deg)" : "none",
              transition: "transform 0.15s ease",
            }}
          >
            ▾
          </span>
        )}
      </button>

      {open && hasRows && (
        <div style={{ borderTop: "1px solid var(--border)" }}>
          {/* Trends — slow multi-week legs (the shape of the chart) */}
          {trends.length > 0 && (
            <div style={{ padding: "4px 0" }}>
              <div style={subHeader}>Trends</div>
              {trends.map((t, i) => {
                const up = t.direction === "up";
                return (
                  <div key={`tr-${i}`} style={{ display: "flex", gap: 12, padding: "9px 14px",
                    borderTop: i === 0 ? "none" : "1px solid rgba(255,255,255,0.05)", alignItems: "baseline" }}>
                    <div style={{ flexShrink: 0, width: 86, fontSize: "0.7rem", color: "var(--muted)", lineHeight: 1.3 }}>
                      {trendDateLabel(t)}
                    </div>
                    <div style={{ flexShrink: 0, width: 58, fontSize: "0.82rem", fontWeight: 800,
                      color: up ? "#4ade80" : "#f87171", textAlign: "right" }}>
                      {up ? "+" : ""}{t.move_pct}%
                    </div>
                    <div style={{ minWidth: 0 }}>
                      <div style={{ fontSize: "0.74rem", fontWeight: 600, color: "var(--text)", lineHeight: 1.3 }}>
                        {up ? "Uptrend" : "Downtrend"}{t.in_progress ? " (ongoing)" : ""} · {weeksLabel(t.n_days)}
                      </div>
                      <div style={{ fontSize: "0.7rem", color: "var(--muted)", marginTop: 2, lineHeight: 1.4 }}>
                        {t.idio_pct >= 0 ? "+" : ""}{t.idio_pct}% beyond the market
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {/* Notable moves — sharp event-driven spikes within those legs */}
          {moves.length > 0 && (
          <div style={{ padding: "4px 0", borderTop: trends.length > 0 ? "1px solid rgba(255,255,255,0.07)" : "none" }}>
          <div style={subHeader}>Notable moves</div>
          {moves.map((m, i) => {
            const up = (m.move_pct ?? 0) >= 0;
            const att = attribution(m);
            const tagColor =
              att.tone === "event" ? "#7cc6f0" : att.tone === "market" ? "var(--muted)" : "var(--muted)";
            return (
              <div
                key={`${m.date}-${i}`}
                style={{
                  display: "flex",
                  gap: 12,
                  padding: "9px 14px",
                  borderTop: i === 0 ? "none" : "1px solid rgba(255,255,255,0.05)",
                  alignItems: "baseline",
                }}
              >
                <div
                  style={{
                    flexShrink: 0,
                    width: 86,
                    fontSize: "0.7rem",
                    color: "var(--muted)",
                    lineHeight: 1.3,
                  }}
                >
                  {moveDateLabel(m)}
                </div>
                <div
                  style={{
                    flexShrink: 0,
                    width: 58,
                    fontSize: "0.82rem",
                    fontWeight: 800,
                    color: up ? "#4ade80" : "#f87171",
                    textAlign: "right",
                  }}
                >
                  {up ? "+" : ""}
                  {m.move_pct}%
                </div>
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontSize: "0.74rem", fontWeight: 600, color: tagColor, lineHeight: 1.3 }}>
                    {att.tag}
                  </div>
                  {m.explanation && (
                    <div
                      style={{
                        fontSize: "0.7rem",
                        color: "var(--muted)",
                        marginTop: 2,
                        lineHeight: 1.4,
                      }}
                    >
                      {m.explanation}
                    </div>
                  )}
                </div>
              </div>
            );
          })}
          </div>
          )}
        </div>
      )}
    </div>
  );
}
