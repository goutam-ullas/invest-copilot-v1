"use client";

/**
 * CallsTable — Phase 7.37 — best/worst-calls transparency table.
 *
 * Used twice on /track-record: once for our biggest wins, once for
 * our biggest misses. Honest scoring means we publish the misses as
 * loudly as the wins. No "click to expand", no "see more" — every
 * row visible by default.
 */

import React from "react";

export type Call = {
  symbol: string;
  sector?: string | null;
  run_ts: string;
  predicted_view: string;
  predicted_target?: number | null;
  conviction?: number | null;
  entry_price?: number | null;
  actual_price?: number | null;
  return_pct?: number | null;
  sp_return_pct?: number | null;
  hit?: boolean | null;
};

export type CallsTableProps = {
  title: string;
  description?: string;
  calls: Call[];
  /** When true, the win/loss check column shows a green check vs red X.
   *  When false (best-calls table), we show a green check unconditionally
   *  since every row is by definition a win. */
  showHitColumn?: boolean;
};

function fmtDate(iso: string): string {
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toISOString().slice(0, 10);
  } catch {
    return iso;
  }
}

function fmtPct(v: number | null | undefined, decimals = 1): string {
  if (typeof v !== "number" || !Number.isFinite(v)) return "—";
  const sign = v >= 0 ? "+" : "";
  return `${sign}${(v * 100).toFixed(decimals)}%`;
}

function fmtPrice(v: number | null | undefined): string {
  if (typeof v !== "number" || !Number.isFinite(v)) return "—";
  return `$${v.toFixed(2)}`;
}

function viewColor(v: string): string {
  const s = v.toUpperCase();
  if (s === "POSITIVE") return "var(--tone-good, #4ade80)";
  if (s === "NEGATIVE") return "var(--tone-bad, #f87171)";
  return "var(--tone-warn, #fbbf24)";
}

export function CallsTable({ title, description, calls, showHitColumn = true }: CallsTableProps) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      <div>
        <div style={{ fontSize: "0.84rem", fontWeight: 700, color: "var(--text)" }}>{title}</div>
        {description && (
          <div style={{ fontSize: "0.74rem", color: "var(--muted)", marginTop: 2, lineHeight: 1.4 }}>
            {description}
          </div>
        )}
      </div>
      {calls.length === 0 ? (
        <div style={{
          padding: "16px 14px",
          background: "var(--card2, #1a1c20)",
          borderRadius: 8,
          fontSize: "0.78rem",
          color: "var(--muted)",
          fontStyle: "italic",
        }}>
          No calls in this bucket yet.
        </div>
      ) : (
        <div style={{
          background: "var(--card2, #1a1c20)",
          border: "1px solid var(--border, rgba(255,255,255,0.08))",
          borderRadius: 8,
          // Mobile review (C4): the 7-8 col table overflowed the page. Scroll
          // horizontally instead of clipping (overflowY hidden keeps the rounded
          // corners clipped as before).
          overflowX: "auto",
          overflowY: "hidden",
        }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.78rem" }}>
            <thead>
              <tr style={{ background: "var(--bg-inset)" }}>
                <Th>Symbol</Th>
                <Th>Date</Th>
                <Th>View</Th>
                <Th align="right">Entry</Th>
                <Th align="right">Outcome</Th>
                <Th align="right">Return</Th>
                <Th align="right">vs S&P</Th>
                {showHitColumn && <Th align="center">Hit</Th>}
              </tr>
            </thead>
            <tbody>
              {calls.map((c, i) => (
                <tr key={`${c.symbol}-${i}`} style={{
                  borderTop: i === 0 ? "none" : "1px solid var(--border, rgba(255,255,255,0.05))",
                }}>
                  <Td>
                    <span style={{ fontWeight: 700, color: "var(--text)" }}>{c.symbol}</span>
                    {c.sector && (
                      <span style={{ marginLeft: 6, fontSize: "0.7rem", color: "var(--muted)" }}>
                        {c.sector}
                      </span>
                    )}
                  </Td>
                  <Td>{fmtDate(c.run_ts)}</Td>
                  <Td>
                    <span style={{
                      color: viewColor(c.predicted_view),
                      fontWeight: 700,
                      fontSize: "0.7rem",
                      letterSpacing: "0.04em",
                    }}>
                      {c.predicted_view}
                    </span>
                  </Td>
                  <Td align="right">{fmtPrice(c.entry_price)}</Td>
                  <Td align="right">{fmtPrice(c.actual_price)}</Td>
                  <Td align="right">
                    <span style={{
                      color: c.return_pct == null ? "var(--muted)"
                        : c.return_pct >= 0 ? "var(--tone-good, #4ade80)"
                        : "var(--tone-bad, #f87171)",
                      fontWeight: 600,
                      fontVariantNumeric: "tabular-nums",
                    }}>
                      {fmtPct(c.return_pct)}
                    </span>
                  </Td>
                  <Td align="right">
                    <span style={{ color: "var(--muted)", fontVariantNumeric: "tabular-nums" }}>
                      {fmtPct(c.sp_return_pct)}
                    </span>
                  </Td>
                  {showHitColumn && (
                    <Td align="center">
                      <span style={{
                        color: c.hit ? "var(--tone-good, #4ade80)" : "var(--tone-bad, #f87171)",
                        fontWeight: 700,
                      }}>
                        {c.hit ? "✓" : "✕"}
                      </span>
                    </Td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function Th({ children, align = "left" }: { children: React.ReactNode; align?: "left" | "right" | "center" }) {
  return (
    <th style={{
      padding: "8px 10px",
      textAlign: align,
      fontSize: "0.6rem",
      fontWeight: 700,
      letterSpacing: "0.06em",
      textTransform: "uppercase",
      color: "var(--muted)",
    }}>
      {children}
    </th>
  );
}

function Td({ children, align = "left" }: { children: React.ReactNode; align?: "left" | "right" | "center" }) {
  return (
    <td style={{
      padding: "10px",
      textAlign: align,
      color: "var(--text)",
    }}>
      {children}
    </td>
  );
}
