"use client";

import React, { useState, useCallback, useRef, useEffect } from "react";
import { recalcDCF, type DCFRecalcResult } from "@/lib/client";

type SliderDef = {
  key: string;
  label: string;
  min: number;
  max: number;
  step: number;
  format: (v: number) => string;
  paramKey: string;
};

const SLIDERS: SliderDef[] = [
  { key: "growth", label: "Revenue Growth", min: -0.10, max: 0.40, step: 0.005, format: (v) => `${(v * 100).toFixed(1)}%`, paramKey: "revenue_growth_cagr" },
  { key: "margin", label: "EBITDA Margin Y5", min: 0.05, max: 0.60, step: 0.01, format: (v) => `${(v * 100).toFixed(0)}%`, paramKey: "margin_y5" },
  { key: "wacc", label: "WACC", min: 0.05, max: 0.18, step: 0.0025, format: (v) => `${(v * 100).toFixed(1)}%`, paramKey: "wacc_override" },
  { key: "tg", label: "Terminal Growth", min: 0, max: 0.05, step: 0.0025, format: (v) => `${(v * 100).toFixed(1)}%`, paramKey: "terminal_growth" },
  { key: "multiple", label: "Exit Multiple", min: 8, max: 35, step: 1, format: (v) => `${v.toFixed(0)}x`, paramKey: "exit_multiple" },
];

type Props = {
  symbol: string;
  scenario?: string;
  defaults?: Record<string, number>;
  originalPrice?: number | null;
  onRecalcResult?: (result: DCFRecalcResult) => void;
};

export function AssumptionSliders({ symbol, scenario = "base", defaults, originalPrice, onRecalcResult }: Props) {
  const [values, setValues] = useState<Record<string, number>>(() => {
    const d = defaults || {};
    return {
      growth: d.revenue_growth_cagr ?? d.growth_cagr ?? 0.10,
      margin: d.margin_y5 ?? 0.20,
      wacc: d.wacc ?? d.wacc_override ?? 0.09,
      tg: d.terminal_growth ?? 0.025,
      multiple: d.exit_multiple ?? d.forward_pe_multiple ?? 18,
    };
  });

  const [result, setResult] = useState<DCFRecalcResult | null>(null);
  const [loading, setLoading] = useState(false);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const handleChange = useCallback((key: string, val: number) => {
    setValues((prev) => ({ ...prev, [key]: val }));
  }, []);

  // Debounced API call when any slider changes
  useEffect(() => {
    if (debounceRef.current) clearTimeout(debounceRef.current);
    debounceRef.current = setTimeout(async () => {
      setLoading(true);
      try {
        const overrides: Record<string, number> = {};
        for (const s of SLIDERS) {
          overrides[s.paramKey] = values[s.key];
        }
        const r = await recalcDCF(symbol, scenario, overrides);
        setResult(r);
        onRecalcResult?.(r);
      } catch {
        // silently fail — sliders still work
      } finally {
        setLoading(false);
      }
    }, 250);
    return () => { if (debounceRef.current) clearTimeout(debounceRef.current); };
  }, [values, symbol, scenario, onRecalcResult]);

  const implied = result?.implied_price;
  const upside = result?.upside_pct;

  return (
    <div style={{
      display: "flex",
      flexDirection: "column",
      gap: 10,
      padding: "12px 0",
      borderTop: "1px solid var(--border-soft, var(--border))",
    }}>
      <div style={{
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        marginBottom: 4,
      }}>
        <span style={{
          fontSize: "0.68rem",
          fontWeight: 700,
          letterSpacing: "0.06em",
          textTransform: "uppercase",
          color: "var(--muted)",
        }}>
          Adjust assumptions
        </span>
        {implied != null && (
          <span style={{
            fontSize: "0.84rem",
            fontWeight: 600,
            fontVariantNumeric: "tabular-nums",
            color: "var(--text)",
          }}>
            Fair value: <span style={{
              color: upside != null && upside > 0 ? "var(--tone-good)" : upside != null && upside < 0 ? "var(--tone-bad)" : "var(--text)",
            }}>
              ${implied.toLocaleString(undefined, { maximumFractionDigits: 0 })}
            </span>
            {upside != null && (
              <span style={{
                fontSize: "0.74rem",
                fontWeight: 400,
                marginLeft: 6,
                color: upside > 0 ? "var(--tone-good)" : "var(--tone-bad)",
              }}>
                ({upside > 0 ? "+" : ""}{upside.toFixed(1)}%)
              </span>
            )}
            {originalPrice != null && implied !== originalPrice && (
              <span style={{
                fontSize: "0.68rem",
                color: "var(--muted)",
                marginLeft: 8,
              }}>
                was ${originalPrice.toLocaleString(undefined, { maximumFractionDigits: 0 })}
              </span>
            )}
            {loading && <span style={{ fontSize: "0.68rem", color: "var(--muted)", marginLeft: 6 }}>...</span>}
          </span>
        )}
      </div>

      {SLIDERS.map((s) => (
        <div key={s.key} style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <span style={{
            width: 110,
            fontSize: "0.72rem",
            fontWeight: 500,
            color: "var(--text-2, var(--text))",
            flexShrink: 0,
          }}>
            {s.label}
          </span>
          <input
            type="range"
            min={s.min}
            max={s.max}
            step={s.step}
            value={values[s.key]}
            onChange={(e) => handleChange(s.key, parseFloat(e.target.value))}
            style={{ flex: 1, accentColor: "var(--accent, #1578B5)" }}
          />
          <span style={{
            width: 52,
            fontSize: "0.72rem",
            fontWeight: 600,
            fontVariantNumeric: "tabular-nums",
            color: "var(--text)",
            textAlign: "right",
            flexShrink: 0,
          }}>
            {s.format(values[s.key])}
          </span>
        </div>
      ))}
    </div>
  );
}
