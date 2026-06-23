"use client";

/**
 * ScenarioAssumptionEditor — Interactive Valuation, Phase 3.
 *
 * Pick a scenario (bear/base/bull) and edit its DCF assumptions; the scenario's
 * BLENDED fair value (and the probability-weighted expected value) reprice live
 * via blendValuation(mode:"reassume") — which re-runs only the DCF method for
 * the edited scenario and re-blends with the other (persisted) methods.
 *
 * Anchoring: the editor sends ONLY the parameters the user actually moves, so a
 * no-change state sends nothing → the backend reads the persisted base → the
 * readout shows EXACTLY the analyst number. Each moved parameter shifts the
 * displayed value by the DCF's weight in the blend. Edits persist per scenario
 * as you switch tabs, so the expected value reflects all of them.
 *
 * Self-contained (mirrors MethodWeightBar / ScenarioProbabilityDials): own
 * state + blend call + readout; sliders come from the shared assumptionFields
 * config so the guardrails never drift from the base-case AssumptionSliders.
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { blendValuation, recalcDCF } from "@/lib/client";
import type { BlendResult } from "@/lib/symbolTypes";
import { Jargon } from "@/components/shared/Jargon";
import { SLIDERS, seedFromScenarioAssumptions } from "./assumptionFields";
import { AdvancedInputs } from "./AdvancedInputs";

const SCEN = ["bear", "base", "bull"] as const;
type Scen = (typeof SCEN)[number];
const SCEN_LABEL: Record<Scen, string> = { bear: "Bear", base: "Base", bull: "Bull" };
const SCEN_COLOR: Record<Scen, string> = {
  bear: "var(--tone-bad)",
  base: "var(--text-2)",
  bull: "var(--tone-good)",
};

/** NL what-if overrides pre-applied to one scenario (Phase 5). Deltas are
 *  keyed by slider paramKey (revenue_growth_cagr, margin_y5, …). */
export type AppliedAssumptionOverrides = {
  scenario?: string;
  deltas?: Record<string, number>;
  label?: string;
};

type Props = {
  symbol: string;
  /** Persisted per-scenario assumptions blob (scenario_detail.per_scenario_assumptions). */
  perScenarioAssumptions: Partial<Record<Scen, Record<string, any>>> | null | undefined;
  onResult?: (r: BlendResult) => void;
  variant?: "panel" | "inline";
  /** Phase 5 — seed one scenario's sliders to a copilot what-if (provenance
   *  shown). Absent → unchanged behavior. */
  appliedOverrides?: AppliedAssumptionOverrides | null;
  /** Persisted "save my model" per-scenario overrides (paramKey-based, all
   *  scenarios). Folded into the initial values so the editor reopens with the
   *  user's saved numbers; the analyst seed stays the dirty/reset reference. */
  savedOverrides?: Record<string, Record<string, number>> | null;
  /** Emits the current per-scenario overrides (paramKey-based) on change, so a
   *  parent can persist them ("Save my model"). */
  onAssumptionsChange?: (overrides: Record<string, Record<string, number>>) => void;
};

type ScenValues = Record<Scen, Record<string, number>>;

function isScen(s: string | undefined): s is Scen {
  return s === "bear" || s === "base" || s === "bull";
}

function seedAll(psa: Props["perScenarioAssumptions"]): ScenValues {
  return {
    bear: seedFromScenarioAssumptions(psa?.bear),
    base: seedFromScenarioAssumptions(psa?.base),
    bull: seedFromScenarioAssumptions(psa?.bull),
  };
}

/** Fold a what-if's paramKey-based deltas into the seeded scenario values,
 *  clamped to each slider's caution band. Other scenarios untouched. */
function mergeApplied(base: ScenValues, applied: AppliedAssumptionOverrides | null | undefined): ScenValues {
  const scen = applied?.scenario;
  const deltas = applied?.deltas;
  if (!isScen(scen) || !deltas) return base;
  const next: ScenValues = { ...base, [scen]: { ...base[scen] } };
  for (const sl of SLIDERS) {
    const dv = deltas[sl.paramKey];
    if (dv != null && Number.isFinite(dv)) {
      next[scen][sl.key] = Math.max(sl.min, Math.min(sl.max, dv));
    }
  }
  return next;
}

/** Fold persisted per-scenario "save my model" overrides (paramKey-based, all
 *  scenarios) into the seeded values; the seed stays the dirty/reset reference. */
function mergeSavedAll(base: ScenValues, saved: Record<string, Record<string, number>> | null | undefined): ScenValues {
  if (!saved) return base;
  const next: ScenValues = { bear: { ...base.bear }, base: { ...base.base }, bull: { ...base.bull } };
  for (const s of SCEN) {
    const ov = saved[s];
    if (!ov) continue;
    for (const sl of SLIDERS) {
      const dv = ov[sl.paramKey];
      if (dv != null && Number.isFinite(dv)) next[s][sl.key] = Math.max(sl.min, Math.min(sl.max, dv));
    }
  }
  return next;
}

function fmtPrice(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return `$${v.toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
}

export function ScenarioAssumptionEditor({
  symbol,
  perScenarioAssumptions,
  onResult,
  variant = "panel",
  appliedOverrides,
  savedOverrides,
  onAssumptionsChange,
}: Props) {
  const seeds = useMemo(() => seedAll(perScenarioAssumptions), [perScenarioAssumptions]);
  const seedsKey = useMemo(() => JSON.stringify(seeds), [seeds]);
  const appliedKey = useMemo(() => JSON.stringify(appliedOverrides ?? null), [appliedOverrides]);
  const savedKey = useMemo(() => JSON.stringify(savedOverrides ?? null), [savedOverrides]);
  // Slider keys touched by the what-if (for the provenance pill on the active scenario).
  const appliedSliderKeys = useMemo(() => {
    const s = new Set<string>();
    const d = appliedOverrides?.deltas;
    if (d) for (const sl of SLIDERS) if (d[sl.paramKey] != null) s.add(sl.key);
    return s;
  }, [appliedOverrides]);

  const [active, setActive] = useState<Scen>(isScen(appliedOverrides?.scenario) ? appliedOverrides!.scenario as Scen : "base");
  const [values, setValues] = useState<ScenValues>(() => mergeSavedAll(mergeApplied(seeds, appliedOverrides), savedOverrides));
  const [result, setResult] = useState<BlendResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  // Full-numeric "Advanced inputs" — company-level structural overrides applied
  // across scenarios + Dawo's current values (seed) fetched once via dcf-recalc.
  const [adv, setAdv] = useState<Record<string, number>>({});
  const [baseline, setBaseline] = useState<Record<string, number> | null>(null);
  useEffect(() => {
    if (!symbol || symbol === "???") { setBaseline(null); return; }
    let cancelled = false;
    recalcDCF(symbol, "base", {})
      .then((r) => { if (!cancelled && r?.baseline) setBaseline(r.baseline); })
      .catch(() => { /* seed stays null → Advanced shows "loading" */ });
    return () => { cancelled = true; };
  }, [symbol]);

  // Re-seed when the persisted assumptions (re)load, the symbol changes, or a
  // new what-if is applied. The applied deltas survive the async psa load by
  // being folded back in on every re-seed.
  useEffect(() => {
    setValues(mergeSavedAll(mergeApplied(seeds, appliedOverrides), savedOverrides));
    setResult(null);
    setFailed(false);
    if (isScen(appliedOverrides?.scenario)) setActive(appliedOverrides!.scenario as Scen);
  }, [seedsKey, symbol, appliedKey, savedKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const onResultRef = useRef(onResult);
  onResultRef.current = onResult;

  // Only-changed overrides per scenario (delta from the seed) → empty when
  // untouched, so the backend skips the recompute and reads the persisted base.
  const changedByScen = useMemo(() => {
    const out: Record<string, Record<string, number>> = {};
    for (const s of SCEN) {
      const ov: Record<string, number> = {};
      for (const sl of SLIDERS) {
        const cur = values[s][sl.key];
        const seed = seeds[s][sl.key];
        if (cur != null && Math.abs(cur - seed) > 1e-9) ov[sl.paramKey] = cur;
      }
      if (Object.keys(ov).length) out[s] = ov;
    }
    return out;
  }, [values, seeds]);

  // Fold the company-level Advanced inputs into EVERY scenario's overrides so
  // each scenario's DCF reflects them (and the active-scenario readout shows the
  // effect regardless of which tab is open). The per-scenario slider dirty/reset
  // UI keeps using `changedByScen` (sliders only).
  const changedWithAdv = useMemo(() => {
    if (!Object.keys(adv).length) return changedByScen;
    const out: Record<string, Record<string, number>> = {};
    for (const s of SCEN) {
      const merged = { ...(changedByScen[s] || {}), ...adv };
      if (Object.keys(merged).length) out[s] = merged;
    }
    return out;
  }, [changedByScen, adv]);

  // Emit the current per-scenario overrides so a parent can persist/compare them.
  const onAssumptionsChangeRef = useRef(onAssumptionsChange);
  onAssumptionsChangeRef.current = onAssumptionsChange;
  useEffect(() => {
    onAssumptionsChangeRef.current?.(changedWithAdv);
  }, [changedWithAdv]);

  // Build the scenarios payload (only scenarios with real edits).
  const scenariosPayload = useMemo(() => {
    const p: Record<string, { assumption_overrides: Record<string, number> }> = {};
    for (const s of Object.keys(changedWithAdv)) p[s] = { assumption_overrides: changedWithAdv[s] };
    return p;
  }, [changedWithAdv]);
  const payloadKey = useMemo(() => JSON.stringify(scenariosPayload), [scenariosPayload]);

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
        const r = await blendValuation(symbol, { mode: "reassume", scenarios: scenariosPayload });
        if (myId !== reqIdRef.current) return;
        if (r && r.ok) {
          setResult(r);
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
    }, 280);
    return () => {
      if (debounceRef.current) clearTimeout(debounceRef.current);
    };
  }, [payloadKey, symbol]); // eslint-disable-line react-hooks/exhaustive-deps

  const onSlide = useCallback((key: string, v: number) => {
    setValues((prev) => ({ ...prev, [active]: { ...prev[active], [key]: v } }));
  }, [active]);

  const dirty = useMemo(() => Object.keys(changedByScen).length > 0, [changedByScen]);
  const activeDirty = useMemo(() => !!changedByScen[active], [changedByScen, active]);
  const resetActive = useCallback(() => {
    setValues((prev) => ({ ...prev, [active]: { ...seeds[active] } }));
  }, [active, seeds]);

  // Headline = the active scenario's anchored display price + its delta vs the
  // analyst base (anchor_ratio − 1, supplied by the endpoint).
  const display = result?.per_scenario?.[active]?.display_price ?? null;
  const ratio = result?.anchor_ratio_by_scenario?.[active];
  const deltaPct = typeof ratio === "number" ? (ratio - 1) * 100 : null;
  const moved = deltaPct != null && Math.abs(deltaPct) >= 0.1;
  const limitedNote = result && !result.ok ? result.note : null;
  const activeValues = values[active];

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 9,
        padding: "12px 0",
        borderTop: variant === "panel" ? "1px solid var(--border-soft, var(--border))" : "none",
      }}
    >
      {/* Header: label + reset + live scenario fair value */}
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
        <span style={{ fontSize: "0.68rem", fontWeight: 700, letterSpacing: "0.06em", textTransform: "uppercase", color: "var(--muted)" }}>
          Scenario assumptions
        </span>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          {activeDirty && (
            <button
              type="button"
              onClick={resetActive}
              style={{
                fontSize: "0.66rem", fontWeight: 600, color: "var(--text-2, var(--muted))",
                background: "transparent", border: "1px solid var(--border)", borderRadius: 5,
                padding: "2px 8px", cursor: "pointer", fontFamily: "inherit", whiteSpace: "nowrap",
              }}
            >
              ↺ Reset {SCEN_LABEL[active]}
            </button>
          )}
          <span style={{ fontSize: "0.84rem", fontWeight: 600, fontVariantNumeric: "tabular-nums", color: "var(--text)" }}>
            {display != null ? (
              <>
                {SCEN_LABEL[active]} fair value:{" "}
                <span className="rd-num" style={{ color: moved ? (deltaPct! > 0 ? "var(--tone-good)" : "var(--tone-bad)") : "var(--text)" }}>
                  {fmtPrice(display)}
                </span>
                {moved ? (
                  <span className="rd-num" style={{ fontSize: "0.74rem", fontWeight: 400, marginLeft: 6, color: deltaPct! > 0 ? "var(--tone-good)" : "var(--tone-bad)" }}>
                    ({deltaPct! > 0 ? "+" : ""}{deltaPct!.toFixed(1)}% vs analyst)
                  </span>
                ) : (
                  <span style={{ fontSize: "0.68rem", color: "var(--muted)", marginLeft: 6 }}>· matches analyst</span>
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
          Edit a scenario’s assumptions — only the DCF leg re-runs; the blended scenario value reprices live, anchored to the analyst.
        </div>
      )}

      {/* Scenario tabs */}
      <div style={{ display: "flex", gap: 4 }}>
        {SCEN.map((s) => {
          const isActive = s === active;
          const edited = !!changedByScen[s];
          return (
            <button
              key={s}
              type="button"
              onClick={() => setActive(s)}
              style={{
                flex: 1,
                padding: "4px 6px",
                fontSize: "0.68rem",
                fontWeight: 700,
                textTransform: "uppercase",
                letterSpacing: "0.04em",
                borderRadius: 6,
                border: `1px solid ${isActive ? "var(--border-strong, var(--border))" : "var(--border)"}`,
                background: isActive ? "var(--card2, var(--bg-inset))" : "transparent",
                color: SCEN_COLOR[s],
                cursor: "pointer",
                fontFamily: "inherit",
              }}
            >
              {SCEN_LABEL[s]}{edited ? " •" : ""}
            </button>
          );
        })}
      </div>

      {/* Sliders for the active scenario */}
      {SLIDERS.map((s) => {
        const v = activeValues[s.key];
        const caution = s.caution(v, activeValues);
        const seed = seeds[active][s.key];
        const movedFromSeed = Math.abs(v - seed) > 1e-9;
        return (
          <div key={s.key} style={{ display: "flex", flexDirection: "column", gap: 3 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <span style={{
                width: 110, flexShrink: 0, fontSize: "0.72rem", fontWeight: 500,
                color: "var(--text-2, var(--text))", display: "inline-flex", alignItems: "center", gap: 3,
              }}>
                {s.label}
                {s.term && <Jargon term={s.term} iconOnly />}
              </span>
              <input
                type="range"
                min={s.min}
                max={s.max}
                step={s.step}
                value={v}
                onChange={(e) => onSlide(s.key, parseFloat(e.target.value))}
                style={{
                  flex: 1,
                  accentColor: caution?.level === "bad" ? "var(--tone-bad, #f87171)"
                    : caution?.level === "warn" ? "var(--tone-warn, #fbbf24)"
                    : "var(--accent, #1578B5)",
                }}
              />
              <span className="rd-num" style={{
                width: 52, flexShrink: 0, textAlign: "right", fontSize: "0.72rem", fontWeight: 600,
                fontVariantNumeric: "tabular-nums",
                color: caution?.level === "bad" ? "var(--tone-bad, #f87171)" : "var(--text)",
              }}>
                {s.format(v)}
              </span>
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, paddingLeft: 118, flexWrap: "wrap" }}>
              {movedFromSeed && (
                <span style={{ fontSize: "0.64rem", color: "var(--muted)", flexShrink: 0 }}>
                  analyst: {s.format(seed)}
                </span>
              )}
              {appliedOverrides?.label && active === appliedOverrides.scenario && appliedSliderKeys.has(s.key) && (
                <span style={{
                  fontSize: "0.62rem", fontWeight: 600, flexShrink: 0,
                  color: "var(--accent)", background: "var(--accent-bg)",
                  border: "1px solid var(--accent-border, var(--border))",
                  borderRadius: 999, padding: "1px 7px", whiteSpace: "nowrap",
                }}>
                  ✦ {appliedOverrides.label}
                </span>
              )}
              {caution && (
                <span style={{
                  fontSize: "0.64rem", lineHeight: 1.35,
                  color: caution.level === "bad" ? "var(--tone-bad, #f87171)" : "var(--tone-warn, #d97706)",
                }}>
                  ⚠ {caution.msg}
                </span>
              )}
            </div>
          </div>
        );
      })}

      {/* Probability-weighted expected value across all (possibly edited) scenarios */}
      {result?.ok && result.display_expected_price != null && (
        <div style={{ fontSize: "0.66rem", color: "var(--muted)", marginTop: 2 }}>
          Probability-weighted expected:{" "}
          <strong className="rd-num" style={{ color: "var(--text-2)" }}>{fmtPrice(result.display_expected_price)}</strong>
          {(dirty || Object.keys(adv).length > 0) && <span> (reflects your edits across scenarios)</span>}
        </div>
      )}

      {/* Full-numeric structural inputs — company-level, applied across scenarios. */}
      <AdvancedInputs seed={baseline} onChange={setAdv} />
    </div>
  );
}
