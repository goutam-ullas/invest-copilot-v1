"use client";

import React, { useState, useCallback, useRef, useEffect, useMemo } from "react";
import { recalcDCF, type DCFRecalcResult } from "@/lib/client";
import { Jargon } from "@/components/shared/Jargon";
import { SLIDERS, computeInitial } from "./assumptionFields";
import { AdvancedInputs } from "./AdvancedInputs";

type Props = {
  symbol: string;
  scenario?: string;
  defaults?: Record<string, number>;
  originalPrice?: number | null;
  onRecalcResult?: (result: DCFRecalcResult) => void;
  /** Emits the only-changed assumptions (paramKey-based) vs the analyst seed on
   *  every change, so a parent can diff/persist them ("Compare to Dawo"). */
  onAssumptionsChange?: (overrides: Record<string, number>) => void;
};

const EPS = 1e-9;

function sliderOverrides(values: Record<string, number>, advOverrides: Record<string, number> = {}) {
  const overrides: Record<string, number> = {};
  for (const s of SLIDERS) overrides[s.paramKey] = values[s.key];
  Object.assign(overrides, advOverrides);
  return overrides;
}

function sameSliderValues(a: Record<string, number>, b: Record<string, number>) {
  return SLIDERS.every((s) => Math.abs((a[s.key] ?? 0) - (b[s.key] ?? 0)) <= EPS);
}

export function AssumptionSliders({ symbol, scenario = "base", defaults, originalPrice, onRecalcResult, onAssumptionsChange }: Props) {
  // The analyst's own assumptions — the baseline we let the user reset to.
  const analystValues = useMemo(() => computeInitial(defaults), [defaults]);
  const analystKey = useMemo(() => JSON.stringify(analystValues), [analystValues]);
  const [values, setValues] = useState<Record<string, number>>(analystValues);

  const [result, setResult] = useState<DCFRecalcResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  // Full-numeric "Advanced inputs": only-changed structural overrides + Dawo's
  // current values (seed) surfaced by the recalc `baseline` block.
  const [advOverrides, setAdvOverrides] = useState<Record<string, number>>({});
  const [dawoBaseline, setDawoBaseline] = useState<Record<string, number> | null>(null);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Keep the callback in a ref so it is NOT an effect dependency. Passing an
  // inline onRecalcResult would change identity every render, reset the
  // debounce timer on each parent render, and starve the recalc — i.e. the
  // valuation would never auto-update.
  const onRecalcRef = useRef(onRecalcResult);
  onRecalcRef.current = onRecalcResult;
  // The lightweight live recalc is a PURE DCF; the analyst's base target is a
  // BLENDED valuation (DCF + multiples + sell-side + peer regression), so the
  // raw recalc lands at a different absolute level even at the analyst's own
  // assumptions. We anchor the displayed fair value to the analyst base and
  // show the user's changes as a proportional delta from it — at zero changes
  // it reads exactly the analyst base (no spurious gap), and the ratio cancels
  // any absolute-calibration offset. baselineRef = recalc implied at the
  // analyst's assumptions (first recalc); reset when the symbol changes.
  const baselineRef = useRef<number | null>(null);
  const reqIdRef = useRef(0);
  useEffect(() => {
    baselineRef.current = null;
    setResult(null);
    setFailed(false);
    setValues(analystValues);
    setAdvOverrides({});
    setDawoBaseline(null);
  }, [symbol, scenario, analystKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const handleChange = useCallback((key: string, val: number) => {
    setValues((prev) => ({ ...prev, [key]: val }));
  }, []);

  const resetToAnalyst = useCallback(() => {
    setValues(analystValues);
  }, [analystValues]);

  const dirty = useMemo(
    () => SLIDERS.some((s) => Math.abs((values[s.key] ?? 0) - (analystValues[s.key] ?? 0)) > EPS),
    [values, analystValues]
  );

  // Bubble the only-changed assumptions (paramKey-based) to the parent so it can
  // diff/persist them. Kept in a ref (like onRecalcRef) so an inline callback
  // doesn't churn this effect.
  const onAssumptionsChangeRef = useRef(onAssumptionsChange);
  onAssumptionsChangeRef.current = onAssumptionsChange;
  useEffect(() => {
    const overrides: Record<string, number> = {};
    for (const s of SLIDERS) {
      const cur = values[s.key];
      const seed = analystValues[s.key];
      if (cur != null && Math.abs(cur - seed) > EPS) overrides[s.paramKey] = cur;
    }
    // Fold in the full-numeric advanced overrides (canonical keys already).
    Object.assign(overrides, advOverrides);
    onAssumptionsChangeRef.current?.(overrides);
  }, [values, analystValues, advOverrides]);

  // Debounced auto-recalc whenever an assumption changes. Deps deliberately
  // exclude onRecalcResult (see ref above) so the debounce can settle.
  useEffect(() => {
    if (debounceRef.current) clearTimeout(debounceRef.current);
    const myId = ++reqIdRef.current;
    debounceRef.current = setTimeout(async () => {
      setLoading(true);
      setFailed(false);
      try {
        const isAnalystCase = sameSliderValues(values, analystValues) && Object.keys(advOverrides).length === 0;
        let baseline = baselineRef.current;

        // Anchor only on the analyst/default DCF. If the user moves a slider
        // before that result comes back, fetch the baseline first rather than
        // treating the edited case as the calibration point.
        if (!isAnalystCase && baseline == null) {
          const b = await recalcDCF(symbol, scenario, sliderOverrides(analystValues));
          if (myId !== reqIdRef.current) return;
          if (b?.ok && b.implied_price != null) {
            baselineRef.current = b.implied_price;
            baseline = b.implied_price;
            if (b.baseline) setDawoBaseline(b.baseline);
          }
        }

        const overrides = sliderOverrides(values, advOverrides);
        const r = await recalcDCF(symbol, scenario, overrides);
        if (myId !== reqIdRef.current) return;
        if (r && r.ok && r.implied_price != null) {
          setResult(r);
          if (r.baseline) setDawoBaseline(r.baseline);  // seed Advanced inputs
          if (isAnalystCase) {
            baselineRef.current = r.implied_price;
            baseline = r.implied_price;
          }
          const displayedVal = (originalPrice != null && baseline)
            ? originalPrice * (r.implied_price / baseline)
            : r.implied_price;
          // Hand the curve marker the anchored value, not the raw pure-DCF level.
          onRecalcRef.current?.({ ...r, implied_price: displayedVal });
        } else {
          setFailed(true);
        }
      } catch {
        if (myId === reqIdRef.current) setFailed(true);
      } finally {
        if (myId === reqIdRef.current) setLoading(false);
      }
    }, 250);
    return () => { if (debounceRef.current) clearTimeout(debounceRef.current); };
  }, [values, symbol, scenario, advOverrides, analystKey, originalPrice]); // eslint-disable-line react-hooks/exhaustive-deps

  // Anchor the displayed fair value to the analyst base; show the user's
  // assumption changes as a proportional delta FROM that base (not vs market).
  const rawImplied = result?.implied_price ?? null;
  const baseline = baselineRef.current;
  const anchored = (originalPrice != null && baseline && rawImplied != null)
    ? originalPrice * (rawImplied / baseline)
    : rawImplied;
  const deltaVsBasePct = (baseline && rawImplied != null) ? (rawImplied / baseline - 1) * 100 : null;
  const moved = deltaVsBasePct != null && Math.abs(deltaVsBasePct) >= 0.1;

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
            {anchored != null ? (
              <>
                Your fair value: <span className="rd-num" style={{
                  color: moved ? (deltaVsBasePct! > 0 ? "var(--tone-good)" : "var(--tone-bad)") : "var(--text)",
                }}>
                  ${anchored.toLocaleString(undefined, { maximumFractionDigits: 0 })}
                </span>
                {moved ? (
                  <span className="rd-num" style={{
                    fontSize: "0.74rem",
                    fontWeight: 400,
                    marginLeft: 6,
                    color: deltaVsBasePct! > 0 ? "var(--tone-good)" : "var(--tone-bad)",
                  }}>
                    ({deltaVsBasePct! > 0 ? "+" : ""}{deltaVsBasePct!.toFixed(1)}% vs analyst base)
                  </span>
                ) : (
                  <span style={{ fontSize: "0.68rem", color: "var(--muted)", marginLeft: 6 }}>
                    · matches analyst base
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
        const movedFromAnalyst = Math.abs(v - analyst) > EPS;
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
                aria-label={s.label}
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
              <span className="rd-num" style={{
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

      <AdvancedInputs seed={dawoBaseline} onChange={setAdvOverrides} />
    </div>
  );
}
