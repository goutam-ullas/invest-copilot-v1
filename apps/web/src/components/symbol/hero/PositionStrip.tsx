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
        <strong style={{ color: "var(--text)", fontWeight: 700 }}>
          {holding.qty} {holding.qty === 1 ? "share" : "shares"}
        </strong>
        {holding.avg_cost != null && (
          <span style={{ marginLeft: 4 }}>@ {fmtMoney(holding.avg_cost, 2)}</span>
        )}
      </span>

      {holding.mkt_value != null && (
        <span>
          <strong style={{ color: "var(--text)", fontWeight: 600 }}>
            {fmtMoney(holding.mkt_value, 0)}
          </strong>{" "}
          value
        </span>
      )}

      {pnl != null && (
        <span style={{ color: pnlColor, fontWeight: 600 }}>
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
        <span>{holding.weight_pct.toFixed(1)}% of portfolio</span>
      )}
    </div>
  );
}
