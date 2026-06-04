"use client";

import React from "react";

type Props = {
  totalValue: number;
  dayChange: number;
  dayChangePct: number;
  unrealizedPnl: number;
  unrealizedPnlPct: number;
  positionCount: number;
  loading?: boolean;
};

export function MetricsStrip({
  totalValue,
  dayChange,
  dayChangePct,
  unrealizedPnl,
  unrealizedPnlPct,
  positionCount,
  loading,
}: Props) {
  if (totalValue <= 0 && positionCount <= 0) return null;

  return (
    <div style={{
      display: "flex",
      alignItems: "center",
      gap: 20,
      padding: "6px 20px",
      height: 36,
      borderBottom: "1px solid var(--border-soft, var(--border))",
      background: "var(--bg)",
      flexShrink: 0,
      fontSize: "0.82rem",
      fontVariantNumeric: "tabular-nums",
      overflow: "hidden",
      position: "sticky",
      top: 0,
      zIndex: 15,
    }}>
      <Metric
        label="Portfolio"
        value={totalValue > 0 ? `$${totalValue.toLocaleString(undefined, { maximumFractionDigits: 0 })}` : "—"}
      />
      <Metric
        label="Day"
        value={loading ? "—" : `${dayChange >= 0 ? "+" : ""}${dayChange.toLocaleString(undefined, { maximumFractionDigits: 0 })}`}
        pct={dayChangePct}
        tone={dayChange >= 0 ? "good" : "bad"}
      />
      <Metric
        label="P&L"
        value={loading ? "—" : `${unrealizedPnl >= 0 ? "+" : ""}$${Math.abs(unrealizedPnl).toLocaleString(undefined, { maximumFractionDigits: 0 })}`}
        pct={unrealizedPnlPct}
        tone={unrealizedPnl >= 0 ? "good" : "bad"}
      />
      <Metric
        label="Positions"
        value={positionCount > 0 ? String(positionCount) : "—"}
      />
    </div>
  );
}

function Metric({ label, value, pct, tone }: {
  label: string;
  value: string;
  pct?: number;
  tone?: "good" | "bad";
}) {
  const toneColor = tone === "good" ? "var(--tone-good)" : tone === "bad" ? "var(--tone-bad)" : "var(--text)";

  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
      <span style={{ color: "var(--muted)", fontWeight: 500 }}>{label}</span>
      <span style={{ color: tone ? toneColor : "var(--text)", fontWeight: 600 }}>
        {value}
      </span>
      {pct !== undefined && (
        <span style={{ color: toneColor, fontWeight: 400 }}>
          ({pct >= 0 ? "+" : ""}{pct.toFixed(pct !== 0 && Math.abs(pct) < 0.1 ? 2 : 1)}%)
        </span>
      )}
    </span>
  );
}
