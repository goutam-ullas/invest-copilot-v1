"use client";

import React, { useCallback, useRef, useState } from "react";
import { AssumptionSliders } from "./AssumptionSliders";
import { SensitivityHeatmap } from "./SensitivityHeatmap";

type Props = {
  data: any;
  symbol?: string;
  onAskDawo?: (text: string) => void;
};

export function ValuationPanel({ data, symbol, onAskDawo }: Props) {
  const sym = symbol || data?.symbol || "???";
  const slidersRef = useRef<{ setValues?: (v: Record<string, number>) => void }>(null);
  const [showSensitivity, setShowSensitivity] = useState(false);

  // Extract defaults from the verdict/valuation data
  const scenarios = data?.scenarios || data?.scenario_breakdown;
  const baseScenario = scenarios?.base || {};
  const assumptions = baseScenario?.assumptions || data?.assumptions || {};

  const defaults: Record<string, number> = {
    revenue_growth_cagr: assumptions.growth_cagr ?? assumptions.revenue_cagr ?? 0.10,
    margin_y5: assumptions.margin_y5 ?? assumptions.ebitda_margin_y5 ?? 0.20,
    wacc: assumptions.wacc ?? 0.09,
    terminal_growth: assumptions.terminal_growth ?? 0.025,
    exit_multiple: assumptions.exit_multiple ?? assumptions.forward_pe?.multiple ?? 18,
  };

  const originalPrice = data?.expected_price ?? baseScenario?.blended_price ?? data?.target_base;
  const view = data?.view ?? data?.analyst_view;
  const conviction = data?.conviction_score ?? data?.conviction;

  const handleCellClick = useCallback((wacc: number, tg: number) => {
    // This would ideally update the sliders — for now, send to chat
    if (onAskDawo) {
      onAskDawo(`Recalculate ${sym} with WACC ${(wacc * 100).toFixed(1)}% and terminal growth ${(tg * 100).toFixed(1)}%`);
    }
  }, [sym, onAskDawo]);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      {/* Verdict summary */}
      {view && (
        <div style={{ display: "flex", alignItems: "center", gap: 12, marginBottom: 4 }}>
          <span style={{
            padding: "3px 10px",
            borderRadius: 6,
            fontSize: "0.74rem",
            fontWeight: 700,
            background: view === "POSITIVE" ? "rgba(74,222,128,0.15)" : view === "NEGATIVE" ? "rgba(248,113,113,0.15)" : "rgba(255,255,255,0.06)",
            color: view === "POSITIVE" ? "var(--tone-good)" : view === "NEGATIVE" ? "var(--tone-bad)" : "var(--text)",
            border: `1px solid ${view === "POSITIVE" ? "var(--tone-good-border, rgba(74,222,128,0.3))" : view === "NEGATIVE" ? "var(--tone-bad-border, rgba(248,113,113,0.3))" : "var(--border)"}`,
          }}>
            {view}
          </span>
          {conviction != null && (
            <span style={{ fontSize: "0.74rem", color: "var(--text-2)" }}>
              Conviction: <strong>{conviction}%</strong>
            </span>
          )}
          {originalPrice != null && (
            <span style={{ fontSize: "0.74rem", color: "var(--text-2)" }}>
              Base target: <strong>${typeof originalPrice === "number" ? originalPrice.toLocaleString(undefined, { maximumFractionDigits: 0 }) : originalPrice}</strong>
            </span>
          )}
        </div>
      )}

      {/* Scenario summary if available */}
      {scenarios && (
        <div style={{
          display: "grid",
          gridTemplateColumns: "repeat(3, 1fr)",
          gap: 8,
          marginBottom: 4,
        }}>
          {["bear", "base", "bull"].map((k) => {
            const s = scenarios[k];
            if (!s) return null;
            const price = s.blended_price ?? s.implied_price;
            const prob = s.probability;
            return (
              <div key={k} style={{
                padding: "8px 10px",
                borderRadius: 8,
                background: "var(--card2, var(--surface, rgba(255,255,255,0.03)))",
                border: "1px solid var(--border-soft, var(--border))",
                textAlign: "center",
              }}>
                <div style={{
                  fontSize: "0.62rem",
                  fontWeight: 700,
                  textTransform: "uppercase",
                  letterSpacing: "0.06em",
                  color: k === "bull" ? "var(--tone-good)" : k === "bear" ? "var(--tone-bad)" : "var(--text-2)",
                  marginBottom: 4,
                }}>
                  {k} {prob != null && `(${(prob * 100).toFixed(0)}%)`}
                </div>
                <div style={{
                  fontSize: "0.88rem",
                  fontWeight: 600,
                  fontVariantNumeric: "tabular-nums",
                  color: "var(--text)",
                }}>
                  {price != null ? `$${typeof price === "number" ? price.toLocaleString(undefined, { maximumFractionDigits: 0 }) : price}` : "—"}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Interactive sliders */}
      <AssumptionSliders
        symbol={sym}
        scenario="base"
        defaults={defaults}
        originalPrice={originalPrice}
      />

      {/* Sensitivity heatmap toggle */}
      <button
        type="button"
        onClick={() => setShowSensitivity((p) => !p)}
        style={{
          alignSelf: "flex-start",
          padding: "4px 12px",
          borderRadius: 6,
          fontSize: "0.7rem",
          fontWeight: 600,
          border: "1px solid var(--border)",
          background: showSensitivity ? "var(--accent-bg)" : "transparent",
          color: showSensitivity ? "var(--accent)" : "var(--text-2)",
          cursor: "pointer",
          fontFamily: "inherit",
        }}
      >
        {showSensitivity ? "Hide sensitivity grid" : "Show sensitivity grid"}
      </button>

      {showSensitivity && (
        <SensitivityHeatmap
          symbol={sym}
          scenario="base"
          onCellClick={handleCellClick}
        />
      )}
    </div>
  );
}
