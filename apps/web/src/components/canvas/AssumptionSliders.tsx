"use client";

import React, { useState, useCallback, useRef, useEffect, useMemo } from "react";
import { recalcDCF, type DCFRecalcResult } from "@/lib/client";
import { Jargon } from "@/components/shared/Jargon";
import type { GlossaryTerm } from "@/lib/glossary";

type Caution = { level: "warn" | "bad"; msg: string };

type SliderDef = {
  key: string;
  label: string;
  min: number;
  max: number;
  step: number;
  format: (v: number) => string;
  paramKey: string;
  /** Glossary term for the (?) tooltip, if one exists. */
  term?: GlossaryTerm;
  /** Sane band [lo, hi]; values outside trigger a plain-English caution.
   *  This is the guardrail that stops a non-expert from quietly entering
   *  assumptions that produce a confident-looking but nonsensical price. */
  caution: (v: number, all: Record<string, number>) => Caution | null;
};

const SLIDERS: SliderDef[] = [
  {
    key: "growth", label: "Revenue Growth", min: -0.10, max: 0.40, step: 0.005,
    format: (v) => `${(v * 100).toFixed(1)}%`, paramKey: "revenue_growth_cagr",
    caution: (v) =>
      v > 0.25 ? { level: "warn", msg: "Few companies sustain >25% revenue growth for 5 straight years." }
      : v < 0 ? { level: "warn", msg: "You're modeling a shrinking business — negative growth." }
      : null,
  },
  {
    key: "margin", label: "EBITDA Margin Y5", min: 0.05, max: 0.60, step: 0.01,
    format: (v) => `${(v * 100).toFixed(0)}%`, paramKey: "margin_y5", term: "ebitda_margin",
    caution: (v) =>
      v > 0.50 ? { level: "warn", msg: "Margins above 50% are rare outside asset-light software." } : null,
  },
  {
    key: "wacc", label: "WACC", min: 0.05, max: 0.18, step: 0.0025,
    format: (v) => `${(v * 100).toFixed(1)}%`, paramKey: "wacc_override", term: "wacc",
    caution: (v) =>
      v < 0.06 ? { level: "warn", msg: "A discount rate below 6% is unusually low — it inflates fair value." }
      : v > 0.14 ? { level: "warn", msg: "A discount rate above 14% is very high — it depresses fair value." }
      : null,
  },
  {
    key: "tg", label: "Terminal Growth", min: 0, max: 0.05, step: 0.0025,
    format: (v) => `${(v * 100).toFixed(1)}%`, paramKey: "terminal_growth", term: "terminal_growth",
    caution: (v, all) =>
      v >= (all.wacc ?? 0.09) ? { level: "bad", msg: "Terminal growth must stay below the discount rate, or the model breaks." }
      : v > 0.03 ? { level: "warn", msg: "Above ~3% implies the company outgrows the whole economy forever." }
      : null,
  },
  {
    key: "multiple", label: "Exit Multiple", min: 8, max: 35, step: 1,
    format: (v) => `${v.toFixed(0)}x`, paramKey: "exit_multiple", term: "exit_multiple",
    caution: (v) =>
      v > 30 ? { level: "warn", msg: "An exit multiple above 30× assumes a permanent premium." } : null,
  },
];

function computeInitial(defaults?: Record<string, number>): Record<string, number> {
  const d = defaults || {};
  return {
    growth: d.revenue_growth_cagr ?? d.growth_cagr ?? 0.10,
    margin: d.margin_y5 ?? 0.20,
    wacc: d.wacc ?? d.wacc_override ?? 0.09,
    tg: d.terminal_growth ?? 0.025,
    multiple: d.exit_multiple ?? d.forward_pe_multiple ?? 18,
  };
}

type Props = {
  symbol: string;
  scenario?: string;
  defaults?: Record<string, number>;
  originalPrice?: number | null;
  onRecalcResult?: (result: DCFRecalcResult) => void;
};

export function AssumptionSliders({ symbol, scenario = "base", defaults, originalPrice, onRecalcResult }: Props) {
  // The analyst's own assumptions — the baseline we let the user reset to.
  const analystValues = useMemo(() => computeInitial(defaults), [defaults]);
  const [values, setValues] = useState<Record<string, number>>(analystValues);

  const [result, setResult] = useState<DCFRecalcResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Keep the callback in a ref so it is NOT an effect dependency. Passing an
  // inline onRecalcResult would change identity every render, reset the
  // debounce timer on each parent render, and starve the recalc — i.e. the
  // valuation would never auto-update.
  const onRecalcRef = useRef(onRecalcResult);
  onRecalcRef.current = onRecalcResult;

  const handleChange = useCallback((key: string, val: number) => {
    setValues((prev) => ({ ...prev, [key]: val }));
  }, []);

  const resetToAnalyst = useCallback(() => {
    setValues(analystValues);
  }, [analystValues]);

  const dirty = useMemo(
    () => SLIDERS.some((s) => Math.abs((values[s.key] ?? 0) - (analystValues[s.key] ?? 0)) > 1e-9),
    [values, analystValues]
  );

  // Debounced auto-recalc whenever an assumption changes. Deps deliberately
  // exclude onRecalcResult (see ref above) so the debounce can settle.
  useEffect(() => {
    if (debounceRef.current) clearTimeout(debounceRef.current);
    debounceRef.current = setTimeout(async () => {
      setLoading(true);
      setFailed(false);
      try {
        const overrides: Record<string, number> = {};
        for (const s of SLIDERS) {
          overrides[s.paramKey] = values[s.key];
        }
        const r = await recalcDCF(symbol, scenario, overrides);
        if (r && r.ok && r.implied_price != null) {
          setResult(r);
          onRecalcRef.current?.(r);
        } else {
          setFailed(true);
        }
      } catch {
        setFailed(true);
      } finally {
        setLoading(false);
      }
    }, 250);
    return () => { if (debounceRef.current) clearTimeout(debounceRef.current); };
  }, [values, symbol, scenario]);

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
        gap: 8,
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
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          {dirty && (
            <button
              type="button"
              onClick={resetToAnalyst}
              style={{
                fontSize: "0.66rem",
                fontWeight: 600,
                color: "var(--text-2, var(--muted))",
                background: "transparent",
                border: "1px solid var(--border)",
                borderRadius: 5,
                padding: "2px 8px",
                cursor: "pointer",
                fontFamily: "inherit",
                whiteSpace: "nowrap",
              }}
            >
              ↺ Reset to analyst
            </button>
          )}
          <span style={{
            fontSize: "0.84rem",
            fontWeight: 600,
            fontVariantNumeric: "tabular-nums",
            color: "var(--text)",
          }}>
            {implied != null ? (
              <>
                Your fair value: <span style={{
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
                  <span style={{ fontSize: "0.68rem", color: "var(--muted)", marginLeft: 8 }}>
                    vs analyst base ${originalPrice.toLocaleString(undefined, { maximumFractionDigits: 0 })}
                  </span>
                )}
                {loading && <span style={{ fontSize: "0.68rem", color: "var(--muted)", marginLeft: 6 }}>…</span>}
              </>
            ) : loading ? (
              <span style={{ fontWeight: 400, color: "var(--muted)" }}>Calculating fair value…</span>
            ) : failed ? (
              <span style={{ fontWeight: 400, color: "var(--muted)" }}>Couldn’t reprice this stock right now</span>
            ) : null}
          </span>
        </div>
      </div>

      {/* Make the interaction model explicit — the #1 confusion was whether
          the user must trigger a re-run. They don't; it's live. */}
      <div style={{ fontSize: "0.64rem", color: "var(--muted)", marginTop: -2, marginBottom: 2 }}>
        Drag any assumption — the fair value recalculates automatically. No need to re-run.
      </div>

      {SLIDERS.map((s) => {
        const v = values[s.key];
        const caution = s.caution(v, values);
        const analyst = analystValues[s.key];
        const movedFromAnalyst = Math.abs(v - analyst) > 1e-9;
        return (
          <div key={s.key} style={{ display: "flex", flexDirection: "column", gap: 3 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <span style={{
                width: 110,
                fontSize: "0.72rem",
                fontWeight: 500,
                color: "var(--text-2, var(--text))",
                flexShrink: 0,
                display: "inline-flex",
                alignItems: "center",
                gap: 3,
              }}>
                {s.label}
                {s.term && (
                  <Jargon term={s.term} iconOnly />
                )}
              </span>
              <input
                type="range"
                min={s.min}
                max={s.max}
                step={s.step}
                value={v}
                onChange={(e) => handleChange(s.key, parseFloat(e.target.value))}
                style={{
                  flex: 1,
                  accentColor: caution?.level === "bad"
                    ? "var(--tone-bad, #f87171)"
                    : caution?.level === "warn"
                      ? "var(--tone-warn, #fbbf24)"
                      : "var(--accent, #1578B5)",
                }}
              />
              <span style={{
                width: 52,
                fontSize: "0.72rem",
                fontWeight: 600,
                fontVariantNumeric: "tabular-nums",
                color: caution?.level === "bad" ? "var(--tone-bad, #f87171)" : "var(--text)",
                textAlign: "right",
                flexShrink: 0,
              }}>
                {s.format(v)}
              </span>
            </div>
            {/* Reference to the analyst's value + caution, so the user always
                sees how far they've strayed from the grounded assumption and
                whether the current value is realistic. */}
            <div style={{ display: "flex", alignItems: "center", gap: 8, paddingLeft: 118 }}>
              {movedFromAnalyst && (
                <span style={{ fontSize: "0.64rem", color: "var(--muted)", flexShrink: 0 }}>
                  analyst: {s.format(analyst)}
                </span>
              )}
              {caution && (
                <span style={{
                  fontSize: "0.64rem",
                  lineHeight: 1.35,
                  color: caution.level === "bad" ? "var(--tone-bad, #f87171)" : "var(--tone-warn, #d97706)",
                }}>
                  ⚠ {caution.msg}
                </span>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}
