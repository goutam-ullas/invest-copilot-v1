"use client";

/**
 * PositionStrip — held-only horizontal row showing what the user owns.
 *
 * Reinstates the position context that lived in legacy SymbolHeader
 * Row 3 (shares · avg cost · mkt value · P&L · weight) — missing from
 * the Phase 7 hero, flagged by the user as "For held symbols it also
 * needs to show shares held, value etc. (like before)".
 *
 * Rendered only when `holding.qty != null`. Reuses the same color
 * logic as SymbolHeader (P&L green/red) and the useFormat currency
 * helper for locale-aware rendering.
 */

import React from "react";
import type { HoldingSnapshot } from "@/lib/signals";
import { useFormat } from "@/lib/useFormat";

export type PositionStripProps = {
  holding: HoldingSnapshot;
};

export function PositionStrip({ holding }: PositionStripProps) {
  const { fmtC } = useFormat();
  if (holding.qty == null) return null;

  const fmtMoney = (n: number | null | undefined, maxFrac = 0) => {
    if (n == null) return "—";
    return fmtC(n, undefined, { maximumFractionDigits: maxFrac });
  };

  const pnl = holding.unrealized_pnl;
  const pnlPct = holding.unrealized_pnl_pct;
  const pnlColor = pnl == null
    ? "var(--muted)"
    : pnl >= 0
    ? "var(--tone-good, #4ade80)"
    : "var(--tone-bad, #f87171)";

  return (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        flexWrap: "wrap",
        gap: 14,
        padding: "8px 12px",
        borderRadius: 8,
        background: "var(--card2, rgba(255,255,255,0.03))",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        fontSize: "0.8rem",
        color: "var(--muted)",
      }}
    >
      <span
        style={{
          fontSize: "0.56rem",
          fontWeight: 700,
          textTransform: "uppercase",
          letterSpacing: "0.06em",
          color: "var(--accent-text, #1A8FD4)",
          background: "rgba(26,143,212,0.12)",
          padding: "2px 7px",
          borderRadius: 4,
        }}
      >
        Held
      </span>

      <span>
        <strong className="rd-num" style={{ color: "var(--text)", fontWeight: 700 }}>
          {holding.qty} {holding.qty === 1 ? "share" : "shares"}
        </strong>
        {(holding.avg_cost_adj ?? holding.avg_cost) != null && (
          <span
            style={{ marginLeft: 4 }}
            title={
              holding.avg_cost_adj != null && holding.splits_applied
                ? `Split-adjusted from $${holding.avg_cost?.toFixed(2)} after ${holding.splits_applied
                    .map((s) => `${s.numerator}:${s.denominator} on ${s.ex_date}`)
                    .join(", ")}`
                : undefined
            }
          >
            @ <span className="rd-num">{fmtMoney(holding.avg_cost_adj ?? holding.avg_cost, 2)}</span>
            {holding.avg_cost_adj != null && holding.avg_cost != null && (
              <span
                className="rd-num"
                style={{
                  marginLeft: 4,
                  fontSize: "0.78em",
                  color: "var(--muted)",
                  textDecoration: "line-through",
                }}
              >
                ${holding.avg_cost.toFixed(2)}
              </span>
            )}
          </span>
        )}
      </span>

      {holding.mkt_value != null && (
        <span>
          <strong className="rd-num" style={{ color: "var(--text)", fontWeight: 600 }}>
            {fmtMoney(holding.mkt_value, 0)}
          </strong>{" "}
          value
        </span>
      )}

      {pnl != null && (
        <span className="rd-num" style={{ color: pnlColor, fontWeight: 600 }}>
          {pnl >= 0 ? "+" : ""}
          {fmtMoney(pnl, 0)}
          {pnlPct != null && (
            <span style={{ marginLeft: 4 }}>
              ({pnlPct >= 0 ? "+" : ""}
              {pnlPct.toFixed(1)}%)
            </span>
          )}
        </span>
      )}

      {holding.weight_pct != null && (
        <span><span className="rd-num">{holding.weight_pct.toFixed(1)}%</span> of portfolio</span>
      )}

      {/* Phase 7.33 — "looks pre-split" hint. Only renders when the
          backend heuristic matched but no date is confirmed (no
          avg_cost_adj set). Clickable hint points the user at Edit so
          they can set purchase_date and auto-adjust. */}
      {holding.avg_cost_looks_presplit && holding.avg_cost_adj == null && (
        <span
          title={
            holding.candidate_splits && holding.candidate_splits.length > 0
              ? `Looks like pre-split cost. ${holding.candidate_splits
                  .map((s) => `${s.numerator}:${s.denominator} on ${s.ex_date}`)
                  .join(", ")}. Click Edit to set the purchase date and auto-adjust.`
              : "Looks like pre-split cost — click Edit to set a purchase date."
          }
          style={{
            fontSize: "0.62rem",
            fontWeight: 700,
            padding: "2px 8px",
            borderRadius: 4,
            background: "rgba(251, 191, 36, 0.14)",
            color: "var(--tone-warn, #fbbf24)",
            border: "1px solid rgba(251, 191, 36, 0.35)",
            letterSpacing: "0.04em",
            textTransform: "uppercase",
            cursor: "help",
          }}
        >
          Possible split
        </span>
      )}
    </div>
  );
}
