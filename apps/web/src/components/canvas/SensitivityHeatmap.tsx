"use client";

import React, { useEffect, useState } from "react";
import { dcfSensitivity, type SensitivityGrid } from "@/lib/client";

type Props = {
  symbol: string;
  scenario?: string;
  onCellClick?: (wacc: number, terminalGrowth: number) => void;
};

export function SensitivityHeatmap({ symbol, scenario, onCellClick }: Props) {
  const [data, setData] = useState<SensitivityGrid | null>(null);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setFailed(false);
    dcfSensitivity(symbol, scenario)
      .then((r) => { if (!cancelled) setData(r); })
      .catch(() => { if (!cancelled) setFailed(true); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [symbol, scenario]);

  if (loading && !data) {
    return (
      <div style={{ padding: 12, fontSize: "0.74rem", color: "var(--muted)" }}>
        Computing sensitivity grid…
      </div>
    );
  }

  // Don't fail silently — explain when the grid can't be built (e.g. the
  // stock lacks the historical data the DCF sensitivity needs).
  if (failed || !data?.ok || !data.grid?.length) {
    return (
      <div style={{
        borderTop: "1px solid var(--border-soft, var(--border))",
        paddingTop: 12,
        fontSize: "0.74rem",
        color: "var(--muted)",
      }}>
        Sensitivity grid isn’t available for {symbol} right now — it needs enough
        historical financials to vary WACC and terminal growth.
      </div>
    );
  }

  const { grid, wacc_values, tg_values, current_price } = data;

  return (
    <div style={{
      borderTop: "1px solid var(--border-soft, var(--border))",
      paddingTop: 12,
    }}>
      <div style={{
        fontSize: "0.68rem",
        fontWeight: 700,
        letterSpacing: "0.06em",
        textTransform: "uppercase",
        color: "var(--muted)",
        marginBottom: 8,
      }}>
        Sensitivity: WACC vs Terminal Growth
      </div>

      <div style={{
        display: "grid",
        gridTemplateColumns: `56px repeat(${tg_values.length}, 1fr)`,
        gap: 1,
        fontSize: "0.68rem",
        fontVariantNumeric: "tabular-nums",
      }}>
        {/* Header row */}
        <div style={cornerStyle}>WACC ↓ / TG →</div>
        {tg_values.map((tg) => (
          <div key={tg} className="rd-num" style={headerCellStyle}>{tg}%</div>
        ))}

        {/* Data rows */}
        {grid.map((row, ri) => (
          <React.Fragment key={ri}>
            <div className="rd-num" style={rowHeaderStyle}>{wacc_values[ri]}%</div>
            {row.map((price, ci) => {
              const upside = price && current_price ? ((price / current_price - 1) * 100) : 0;
              const bg = cellBg(upside);
              const isCenter = ri === Math.floor(grid.length / 2) && ci === Math.floor(row.length / 2);
              return (
                <button
                  key={ci}
                  type="button"
                  className="rd-num"
                  onClick={() => onCellClick?.(wacc_values[ri] / 100, tg_values[ci] / 100)}
                  style={{
                    background: bg,
                    border: isCenter ? "2px solid var(--accent)" : "1px solid var(--border-soft, transparent)",
                    borderRadius: 3,
                    padding: "4px 2px",
                    textAlign: "center",
                    cursor: onCellClick ? "pointer" : "default",
                    color: "var(--text)",
                    fontWeight: isCenter ? 700 : 500,
                    fontSize: "0.66rem",
                    fontFamily: "inherit",
                    fontVariantNumeric: "tabular-nums",
                    transition: "border-color 0.1s",
                  }}
                  title={price ? `$${price} (${upside >= 0 ? "+" : ""}${upside.toFixed(1)}% vs current)` : "N/A"}
                  aria-label={price ? `WACC ${wacc_values[ri]}%, terminal growth ${tg_values[ci]}%: $${price}, ${upside >= 0 ? "+" : ""}${upside.toFixed(1)}% vs current price` : "No value"}
                >
                  {price
                    ? `${current_price ? (upside >= 0 ? "▲ " : "▼ ") : ""}$${price >= 1000 ? (price / 1000).toFixed(1) + "K" : price.toFixed(0)}`
                    : "—"}
                </button>
              );
            })}
          </React.Fragment>
        ))}
      </div>

      {current_price && (
        <div style={{ fontSize: "0.64rem", color: "var(--muted)", marginTop: 6 }}>
          Current price: <span className="rd-num">${current_price.toLocaleString(undefined, { maximumFractionDigits: 0 })}</span> · Center cell = base case · Click any cell to set sliders
        </div>
      )}
    </div>
  );
}

function cellBg(upside: number): string {
  if (upside > 20) return "var(--tone-good-bg-3)";
  if (upside > 10) return "var(--tone-good-bg-2)";
  if (upside > 0) return "var(--tone-good-bg-1)";
  if (upside > -10) return "var(--tone-bad-bg-1)";
  if (upside > -20) return "var(--tone-bad-bg-2)";
  return "var(--tone-bad-bg-3)";
}

const cornerStyle: React.CSSProperties = {
  fontSize: "0.58rem",
  fontWeight: 600,
  color: "var(--muted)",
  display: "flex",
  alignItems: "center",
  padding: "2px 4px",
};

const headerCellStyle: React.CSSProperties = {
  textAlign: "center",
  fontWeight: 600,
  color: "var(--muted)",
  padding: "3px 0",
};

const rowHeaderStyle: React.CSSProperties = {
  fontWeight: 600,
  color: "var(--muted)",
  display: "flex",
  alignItems: "center",
  padding: "2px 4px",
};
