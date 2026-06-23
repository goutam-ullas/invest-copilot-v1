"use client";

/**
 * YourViewCard — the "make the analysis your own" payoff. Once the user edits
 * the model and compares to Dawo, this twin shows THEIR verdict + fair value
 * beside Dawo's, with the delta and a "why we differ" breakdown of the
 * assumptions they changed. Persisted via "Save my model" — so the user leaves
 * with their own counter-thesis, not just Dawo's call.
 */

import React, { useState } from "react";
import { verdictFromUpside } from "./verdictFromUpside";
import type { AssumptionDiff } from "@/lib/client";

export type YourViewSummary = {
  /** The user's repriced expected fair value. */
  expected: number | null;
  /** Dawo's published expected (the anchor). */
  dawoExpected: number | null;
  /** The assumptions/odds the user changed (from the Compare result). */
  changed: AssumptionDiff[];
  hasEdits: boolean;
  /** True once persisted via "Save my model". */
  saved?: boolean;
};

function fmtMoney(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return `$${v.toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
}
function fmtVal(v: number | null | undefined, isPct?: boolean): string {
  if (v == null || !Number.isFinite(v)) return "—";
  if (isPct) return `${(v * 100).toFixed(1)}%`;
  return `${v.toFixed(v < 100 ? 1 : 0)}×`;
}

export function YourViewCard({
  symbol,
  yourView,
  currentPrice,
  onAdjust,
}: {
  symbol: string;
  yourView: YourViewSummary;
  currentPrice: number | null;
  /** Jump to the Valuation tab editors (where Save lives). */
  onAdjust?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const { label, upsidePct } = verdictFromUpside(yourView.expected, currentPrice);
  const toneColor = label === "UNDERVALUED" ? "var(--tone-good)" : label === "OVERVALUED" ? "var(--tone-bad)" : "var(--text)";
  const toneBg = label === "UNDERVALUED" ? "var(--tone-good-bg, rgba(74,222,128,0.15))" : label === "OVERVALUED" ? "var(--tone-bad-bg, rgba(248,113,113,0.15))" : "var(--card2, rgba(127,127,127,0.08))";
  const toneBorder = label === "UNDERVALUED" ? "var(--tone-good-border, rgba(74,222,128,0.3))" : label === "OVERVALUED" ? "var(--tone-bad-border, rgba(248,113,113,0.3))" : "var(--border)";

  const dawo = yourView.dawoExpected;
  const deltaVsDawo = (yourView.expected != null && dawo != null && dawo) ? (yourView.expected / dawo - 1) * 100 : null;
  const changed = yourView.changed || [];

  return (
    <div
      style={{
        border: "1px solid var(--accent-border, var(--border))",
        background: "var(--accent-bg, var(--card))",
        borderRadius: 12,
        padding: "12px 14px",
        display: "flex",
        flexDirection: "column",
        gap: 8,
        marginTop: 12,
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        <span style={{ fontSize: "0.66rem", fontWeight: 700, letterSpacing: "0.06em", textTransform: "uppercase", color: "var(--accent)" }}>
          Your view
        </span>
        <span style={{ fontSize: "0.7rem", color: "var(--muted)" }}>· your reworked model of {symbol}</span>
        {yourView.saved && (
          <span style={{ fontSize: "0.66rem", fontWeight: 600, color: "var(--tone-good)" }}>✓ saved</span>
        )}
        {onAdjust && (
          <button
            type="button"
            onClick={onAdjust}
            style={{
              marginLeft: "auto", fontSize: "0.68rem", fontWeight: 600, color: "var(--accent)",
              background: "transparent", border: "1px solid var(--accent-border, var(--border))",
              borderRadius: 6, padding: "2px 9px", cursor: "pointer", fontFamily: "inherit",
            }}
          >
            Adjust / Save →
          </button>
        )}
      </div>

      <div style={{ display: "flex", alignItems: "baseline", gap: 10, flexWrap: "wrap" }}>
        <span className="rd-display" style={{
          padding: "3px 10px", borderRadius: 6, fontSize: "0.74rem", fontWeight: 700,
          background: toneBg, color: toneColor, border: `1px solid ${toneBorder}`,
        }}>
          {label}
        </span>
        <span className="rd-num" style={{ fontSize: "1.12rem", fontWeight: 700, color: "var(--text)", fontVariantNumeric: "tabular-nums" }}>
          {fmtMoney(yourView.expected)}
        </span>
        {upsidePct != null && (
          <span className="rd-num" style={{ fontSize: "0.8rem", fontWeight: 600, color: upsidePct >= 0 ? "var(--tone-good)" : "var(--tone-bad)", fontVariantNumeric: "tabular-nums" }}>
            {upsidePct > 0 ? "+" : ""}{upsidePct.toFixed(0)}% vs price
          </span>
        )}
      </div>

      {dawo != null && (
        <div style={{ fontSize: "0.74rem", color: "var(--text-2)" }}>
          Dawo: <strong className="rd-num" style={{ color: "var(--text)" }}>{fmtMoney(dawo)}</strong>
          {deltaVsDawo != null && Math.abs(deltaVsDawo) >= 0.5 && (
            <span style={{ marginLeft: 6, color: deltaVsDawo >= 0 ? "var(--tone-good)" : "var(--tone-bad)" }}>
              (you&apos;re {deltaVsDawo >= 0 ? "+" : ""}{deltaVsDawo.toFixed(0)}%)
            </span>
          )}
        </div>
      )}

      {changed.length > 0 && (
        <>
          <button
            type="button"
            onClick={() => setOpen((o) => !o)}
            style={{
              alignSelf: "flex-start", fontSize: "0.7rem", fontWeight: 600, color: "var(--text-2, var(--muted))",
              background: "transparent", border: "none", padding: 0, cursor: "pointer", fontFamily: "inherit",
            }}
          >
            {open ? "Hide what you changed ▴" : "Why we differ ▾"}
          </button>
          {open && (
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.72rem" }}>
              <thead>
                <tr style={{ color: "var(--muted)", textAlign: "left" }}>
                  <th style={{ fontWeight: 600, padding: "4px 0", fontSize: "0.62rem", textTransform: "uppercase", letterSpacing: "0.04em" }}>Input</th>
                  <th style={{ fontWeight: 600, padding: "4px 8px", textAlign: "right", fontSize: "0.62rem", textTransform: "uppercase" }}>Dawo</th>
                  <th style={{ fontWeight: 600, padding: "4px 0", textAlign: "right", fontSize: "0.62rem", textTransform: "uppercase" }}>You</th>
                </tr>
              </thead>
              <tbody>
                {changed.map((d) => {
                  const c = d.direction === "higher" ? "var(--tone-good)" : d.direction === "lower" ? "var(--tone-bad)" : "var(--text)";
                  return (
                    <tr key={d.key} style={{ borderTop: "1px solid var(--border-soft, var(--border))" }}>
                      <td style={{ padding: "4px 0", color: "var(--text-2)" }}>{d.label}</td>
                      <td className="rd-num" style={{ padding: "4px 8px", textAlign: "right", color: "var(--text-2)", fontVariantNumeric: "tabular-nums" }}>{fmtVal(d.analyst_value, d.is_pct)}</td>
                      <td className="rd-num" style={{ padding: "4px 0", textAlign: "right", color: c, fontWeight: 600, fontVariantNumeric: "tabular-nums" }}>
                        {d.direction === "higher" ? "↑ " : d.direction === "lower" ? "↓ " : ""}{fmtVal(d.your_value, d.is_pct)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </>
      )}
    </div>
  );
}
