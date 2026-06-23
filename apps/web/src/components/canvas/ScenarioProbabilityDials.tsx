"use client";

/**
 * ScenarioProbabilityDials — Interactive Valuation, Phase 2.
 *
 * Three linked bull/base/bear probability sliders seeded from the analyst's
 * scenario_probabilities. Moving one renormalizes the other two
 * proportionally so they always sum to 100%. Each change debounces a
 * `blendValuation(mode:"reprobability")` call — pure arithmetic on the
 * backend (the three per-scenario blended prices are already persisted, ZERO
 * model runs) — and the probability-weighted EXPECTED value + risk/reward
 * recompute live, anchored to the analyst's own expected so unchanged dials
 * read EXACTLY the analyst's number.
 *
 * Self-contained (mirrors MethodWeightBar): holds its own probability state +
 * blend call + readout, so both the canvas ValuationPanel and the board
 * ValuationTab mount the same component with no duplicated wiring.
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { blendValuation } from "@/lib/client";
import type { BlendResult } from "@/lib/symbolTypes";

const SCEN = ["bull", "base", "bear"] as const;
type Scen = (typeof SCEN)[number];
type Probs = Record<Scen, number>;

const SCEN_LABEL: Record<Scen, string> = { bull: "Bull", base: "Base", bear: "Bear" };
const SCEN_COLOR: Record<Scen, string> = {
  bull: "var(--tone-good)",
  base: "var(--text-2)",
  bear: "var(--tone-bad)",
};
const MIN_P = 0; // a scenario can go to 0%

type Props = {
  symbol: string;
  /** The analyst's own scenario probabilities (reset/anchor target). Fractions. */
  analystProbabilities: Partial<Record<Scen, number | null>> | null | undefined;
  /** Mirror the live blend result onto a parent. */
  onResult?: (r: BlendResult) => void;
  /** 'panel' (canvas) vs 'inline' (board) — only affects the top border. */
  variant?: "panel" | "inline";
  /** Phase 5 — seed the dials to a copilot what-if's odds (provenance shown).
   *  The analyst odds stay the reset/anchor target. Absent → unchanged. */
  appliedProbabilities?: Partial<Record<Scen, number | null>> | null;
  /** Provenance label rendered as a pill when appliedProbabilities is present. */
  appliedLabel?: string;
};

/** Normalize to a full {bull, base, bear} vector summing to 1; default 25/50/25. */
function canonical(p: Partial<Record<Scen, number | null>> | null | undefined): Probs {
  const raw: Probs = { bull: 0, base: 0, bear: 0 };
  let total = 0;
  for (const s of SCEN) {
    const v = Number(p?.[s]);
    const w = Number.isFinite(v) && v > 0 ? v : 0;
    raw[s] = w;
    total += w;
  }
  if (total <= 0) return { bull: 0.25, base: 0.5, bear: 0.25 };
  return { bull: raw.bull / total, base: raw.base / total, bear: raw.bear / total };
}

/** Set one scenario to v (0..1) and redistribute the remainder across the
 *  other two proportionally to their current ratio (even split if both 0). */
function renormalize(prev: Probs, key: Scen, v: number): Probs {
  const clamped = Math.max(MIN_P, Math.min(1, v));
  const others = SCEN.filter((s) => s !== key);
  const sumOthers = others.reduce((a, s) => a + prev[s], 0);
  const remaining = 1 - clamped;
  const next: Probs = { ...prev, [key]: clamped };
  if (sumOthers > 1e-9) {
    for (const s of others) next[s] = (prev[s] / sumOthers) * remaining;
  } else {
    for (const s of others) next[s] = remaining / others.length;
  }
  return next;
}

function fmtPrice(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return `$${v.toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
}
function fmtPct(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—";
  const pct = Math.abs(v) <= 1.5 ? v * 100 : v;
  return `${pct >= 0 ? "+" : ""}${pct.toFixed(1)}%`;
}

export function ScenarioProbabilityDials({
  symbol,
  analystProbabilities,
  onResult,
  variant = "panel",
  appliedProbabilities,
  appliedLabel,
}: Props) {
  const analyst = useMemo(() => canonical(analystProbabilities), [analystProbabilities]);
  // A what-if's odds override the initial seed (the analyst stays the anchor).
  const hasApplied = !!appliedProbabilities && Object.values(appliedProbabilities).some((v) => v != null);
  const seed = useMemo(
    () => (hasApplied ? canonical(appliedProbabilities) : analyst),
    [hasApplied, appliedProbabilities, analyst],
  );
  const seedKey = useMemo(() => JSON.stringify(seed), [seed]);

  const [probs, setProbs] = useState<Probs>(seed);
  const [result, setResult] = useState<BlendResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const baselineRef = useRef<number | null>(null);

  // Re-seed when the analyst probabilities (re)load, the symbol changes, or a
  // new what-if is applied.
  useEffect(() => {
    setProbs(seed);
    setResult(null);
    setFailed(false);
    baselineRef.current = null;
  }, [seedKey, symbol]); // eslint-disable-line react-hooks/exhaustive-deps

  const onResultRef = useRef(onResult);
  onResultRef.current = onResult;

  // Debounced reprobability blend. reqId guards out-of-order responses.
  const reqIdRef = useRef(0);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => {
    if (!symbol || symbol === "???") return;
    if (debounceRef.current) clearTimeout(debounceRef.current);
    const myId = ++reqIdRef.current;
    debounceRef.current = setTimeout(async () => {
      setLoading(true);
      setFailed(false);
      try {
        const r = await blendValuation(symbol, { probabilities: probs, mode: "reprobability" });
        if (myId !== reqIdRef.current) return; // stale
        if (r && r.ok) {
          setResult(r);
          const exp = r.display_expected_price ?? null;
          if (baselineRef.current == null && exp != null) baselineRef.current = exp;
          onResultRef.current?.(r);
        } else {
          setResult(r ?? null);
          setFailed(true);
        }
      } catch {
        if (myId === reqIdRef.current) setFailed(true);
      } finally {
        if (myId === reqIdRef.current) setLoading(false);
      }
    }, 250);
    return () => {
      if (debounceRef.current) clearTimeout(debounceRef.current);
    };
  }, [probs, symbol]);

  const onSlide = useCallback((key: Scen, v: number) => {
    setProbs((prev) => renormalize(prev, key, v));
  }, []);

  const dirty = useMemo(
    () => SCEN.some((s) => Math.abs(probs[s] - analyst[s]) > 1e-4),
    [probs, analyst],
  );
  const resetToAnalyst = useCallback(() => setProbs(canonical(analystProbabilities)), [analystProbabilities]);

  // Headline: probability-weighted expected value (anchored) + delta vs analyst.
  const expected = result?.display_expected_price ?? null;
  const baseline = baselineRef.current;
  const deltaPct = baseline && expected != null ? (expected / baseline - 1) * 100 : null;
  const moved = deltaPct != null && Math.abs(deltaPct) >= 0.1;
  const rr = result?.risk_reward_ratio ?? null;
  const limitedNote = result && !result.ok ? result.note : null;

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 8,
        padding: "12px 0",
        borderTop: variant === "panel" ? "1px solid var(--border-soft, var(--border))" : "none",
      }}
    >
      {/* Header: label + reset + live expected value */}
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
        <span style={{ display: "inline-flex", alignItems: "center", gap: 7, flexWrap: "wrap" }}>
          <span style={{ fontSize: "0.68rem", fontWeight: 700, letterSpacing: "0.06em", textTransform: "uppercase", color: "var(--muted)" }}>
            Scenario odds
          </span>
          {hasApplied && appliedLabel && (
            <span style={{
              fontSize: "0.62rem", fontWeight: 600,
              color: "var(--accent)", background: "var(--accent-bg)",
              border: "1px solid var(--accent-border, var(--border))",
              borderRadius: 999, padding: "1px 7px", whiteSpace: "nowrap",
            }}>
              ✦ {appliedLabel}
            </span>
          )}
        </span>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          {dirty && (
            <button
              type="button"
              onClick={resetToAnalyst}
              style={{
                fontSize: "0.66rem", fontWeight: 600, color: "var(--text-2, var(--muted))",
                background: "transparent", border: "1px solid var(--border)", borderRadius: 5,
                padding: "2px 8px", cursor: "pointer", fontFamily: "inherit", whiteSpace: "nowrap",
              }}
            >
              ↺ Reset to analyst
            </button>
          )}
          <span style={{ fontSize: "0.84rem", fontWeight: 600, fontVariantNumeric: "tabular-nums", color: "var(--text)" }}>
            {expected != null ? (
              <>
                Expected value:{" "}
                <span className="rd-num" style={{ color: moved ? (deltaPct! > 0 ? "var(--tone-good)" : "var(--tone-bad)") : "var(--text)" }}>
                  {fmtPrice(expected)}
                </span>
                {moved ? (
                  <span className="rd-num" style={{ fontSize: "0.74rem", fontWeight: 400, marginLeft: 6, color: deltaPct! > 0 ? "var(--tone-good)" : "var(--tone-bad)" }}>
                    ({deltaPct! > 0 ? "+" : ""}{deltaPct!.toFixed(1)}% vs analyst)
                  </span>
                ) : (
                  <span style={{ fontSize: "0.68rem", color: "var(--muted)", marginLeft: 6 }}>· matches analyst odds</span>
                )}
                {loading && <span style={{ fontSize: "0.68rem", color: "var(--muted)", marginLeft: 6 }}>…</span>}
              </>
            ) : loading ? (
              <span style={{ fontWeight: 400, color: "var(--muted)" }}>Calculating…</span>
            ) : failed && !limitedNote ? (
              <span style={{ fontWeight: 400, color: "var(--muted)" }}>Couldn’t recompute right now</span>
            ) : null}
          </span>
        </div>
      </div>

      {limitedNote ? (
        <div style={{ fontSize: "0.66rem", color: "var(--muted)", lineHeight: 1.4 }}>{limitedNote}</div>
      ) : (
        <div style={{ fontSize: "0.64rem", color: "var(--muted)", marginTop: -2 }}>
          Set how likely each scenario is — the others rebalance so they always sum to 100%, and the expected value reprices live.
        </div>
      )}

      {/* Three linked sliders */}
      <div style={{ display: "flex", flexDirection: "column", gap: 7 }}>
        {SCEN.map((s) => {
          const scenPrice = result?.per_scenario?.[s]?.display_price ?? null;
          return (
            <div key={s} style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <span style={{
                width: 42, flexShrink: 0, fontSize: "0.7rem", fontWeight: 700,
                textTransform: "uppercase", letterSpacing: "0.04em", color: SCEN_COLOR[s],
              }}>
                {SCEN_LABEL[s]}
              </span>
              <input
                type="range"
                min={0}
                max={1}
                step={0.01}
                value={probs[s]}
                onChange={(e) => onSlide(s, parseFloat(e.target.value))}
                style={{ flex: 1, accentColor: "var(--accent, #1578B5)" }}
              />
              <span className="rd-num" style={{
                width: 40, flexShrink: 0, textAlign: "right", fontSize: "0.74rem",
                fontWeight: 600, fontVariantNumeric: "tabular-nums", color: "var(--text)",
              }}>
                {Math.round(probs[s] * 100)}%
              </span>
              {scenPrice != null && (
                <span className="rd-num" style={{ width: 56, flexShrink: 0, textAlign: "right", fontSize: "0.66rem", color: "var(--muted)", fontVariantNumeric: "tabular-nums" }}>
                  {fmtPrice(scenPrice)}
                </span>
              )}
            </div>
          );
        })}
      </div>

      {/* Risk/reward + upside/downside readout */}
      {result?.ok && (result.upside_pct != null || rr != null) && (
        <div style={{ display: "flex", flexWrap: "wrap", gap: 12, fontSize: "0.66rem", color: "var(--muted)", marginTop: 2 }}>
          {result.upside_pct != null && (
            <span>Upside <strong className="rd-num" style={{ color: "var(--tone-good)" }}>{fmtPct(result.upside_pct)}</strong></span>
          )}
          {result.downside_pct != null && (
            <span>Downside <strong className="rd-num" style={{ color: "var(--tone-bad)" }}>{fmtPct(-Math.abs(result.downside_pct))}</strong></span>
          )}
          {rr != null && (
            <span>Risk/reward <strong className="rd-num" style={{ color: "var(--text-2)" }}>{rr.toFixed(2)}×</strong></span>
          )}
        </div>
      )}
    </div>
  );
}
