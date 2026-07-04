"use client";

/**
 * XeDriverSliders — "form your own view" on the Expectations Engine (XE UX
 * Phase C2, ship-dark). ABSOLUTE sliders over the engine's five drivers
 * (growth_y1 | growth_2_5 | margin | terminal | wacc), seeded from the published
 * posteriors. Dragging one debounce-calls /engines/valuation/xe-reprice
 * (xeReprice) → the user's fair-value distribution + Dawo's published posterior
 * + per-driver clamp reasons + sigma-distance. The returned `user` distribution
 * is bubbled up via `onUserDistribution` so the Brief's ThreeWayCompare lights
 * its dormant "You" curve.
 *
 * SEPARATE from the LA ScenarioAssumptionEditor — the engine models a different
 * driver space and reprices via a different endpoint. Uses the XE_SLIDERS field
 * set (not the LA SLIDERS). The backend bridge is authoritative on clamping
 * (base-rate rails + Gordon caps); we surface its `clamped` reasons + sigma
 * distance via the shared `caution` guardrail pattern.
 *
 * Persistence: engine driver overrides are saved into the existing valuation_edits
 * JSON blob under `assumptions.xe_driver_overrides` (no schema change). A driver
 * edit is an examined conviction (source_artifact='valuation_edit') — the ACC
 * capture wiring lives in ConvictionCapture; this component just persists the model.
 *
 * Ship-dark: the parent (XeBriefPanel) only mounts this under isXeBriefOn() +
 * engine authorship. When the bridge is ship-dark (XE_REPRICE_ENABLED off) the
 * reprice returns {invertible:false, reason:'ship_dark'} → the sliders still
 * move + persist, but the "You" curve doesn't light (a graceful degraded state).
 *
 * Tokens only.
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { xeReprice, saveValuationEdits, type XeRepriceResult } from "@/lib/client";
import { Jargon } from "@/components/shared/Jargon";
import { XE_SLIDERS, seedXeFromPosteriors } from "@/components/canvas/assumptionFields";

export type XeUserDistribution = {
  quantiles?: { p10?: number | null; p50?: number | null; p90?: number | null };
  expectedReturn?: Record<string, number | null> | null;
  /** The applied (post-clamp) driver overrides that produced this distribution. */
  appliedOverrides?: Record<string, number>;
  /** Non-empty once the user actually moved a driver. */
  hasEdits: boolean;
};

function fmtUsd(v?: number | null): string {
  if (typeof v !== "number" || !Number.isFinite(v)) return "—";
  return `$${v.toLocaleString(undefined, { maximumFractionDigits: v < 10 ? 2 : 0 })}`;
}

export function XeDriverSliders({
  symbol,
  posteriors,
  /** Engine driver overrides pre-applied from a chat what-if (apply_whatif
   *  engine path). ABSOLUTE target means keyed by engine driver. */
  appliedDriverOverrides,
  appliedLabel,
  onUserDistribution,
}: {
  symbol: string;
  posteriors?: Record<string, any> | null;
  appliedDriverOverrides?: Record<string, number> | null;
  appliedLabel?: string | null;
  onUserDistribution?: (d: XeUserDistribution | null) => void;
}) {
  const seeds = useMemo(() => seedXeFromPosteriors(posteriors), [posteriors]);
  const seedsKey = useMemo(() => JSON.stringify(seeds), [seeds]);
  const appliedKey = useMemo(() => JSON.stringify(appliedDriverOverrides ?? null), [appliedDriverOverrides]);

  // Fold a chat what-if's absolute driver targets into the seeds (clamped to the
  // slider bounds; the backend re-clamps to base-rate rails anyway).
  const initialValues = useMemo(() => {
    const v: Record<string, number> = { ...seeds };
    const ov = appliedDriverOverrides;
    if (ov) {
      for (const sl of XE_SLIDERS) {
        const dv = ov[sl.paramKey];
        if (dv != null && Number.isFinite(dv)) v[sl.key] = Math.max(sl.min, Math.min(sl.max, dv));
      }
    }
    return v;
  }, [seeds, appliedDriverOverrides]);

  const [values, setValues] = useState<Record<string, number>>(initialValues);
  const [result, setResult] = useState<XeRepriceResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [shipDark, setShipDark] = useState(false);

  // Re-seed on symbol change / new posteriors / a fresh chat what-if.
  useEffect(() => {
    setValues(initialValues);
    setResult(null);
    setShipDark(false);
  }, [seedsKey, symbol, appliedKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // Only-changed overrides (absolute) — empty when untouched → no reprice call.
  const changed = useMemo(() => {
    const ov: Record<string, number> = {};
    for (const sl of XE_SLIDERS) {
      const cur = values[sl.key];
      const seed = seeds[sl.key];
      if (cur != null && Math.abs(cur - seed) > 1e-9) ov[sl.paramKey] = cur;
    }
    return ov;
  }, [values, seeds]);
  const changedKey = useMemo(() => JSON.stringify(changed), [changed]);
  const hasEdits = Object.keys(changed).length > 0;

  const onDistRef = useRef(onUserDistribution);
  onDistRef.current = onUserDistribution;

  const reqIdRef = useRef(0);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => {
    if (!symbol || symbol === "???") return;
    if (!hasEdits) {
      // No edits → clear the You curve (back to Dawo only).
      setResult(null);
      onDistRef.current?.(null);
      return;
    }
    if (debounceRef.current) clearTimeout(debounceRef.current);
    const myId = ++reqIdRef.current;
    debounceRef.current = setTimeout(async () => {
      setLoading(true);
      try {
        const r = await xeReprice(symbol, { driverOverrides: changed, units: "absolute" });
        if (myId !== reqIdRef.current) return;
        setResult(r);
        const dark = r?.ok && r?.invertible === false && r?.reason === "ship_dark";
        setShipDark(!!dark);
        if (r?.ok && r?.invertible && r?.user?.quantiles) {
          onDistRef.current?.({
            quantiles: r.user.quantiles,
            expectedReturn: r.user.expected_return ?? null,
            appliedOverrides: r.applied_overrides ?? changed,
            hasEdits: true,
          });
        } else {
          onDistRef.current?.(null);
        }
        // Persist the engine driver overrides into the valuation_edits JSON blob
        // (no schema change). A driver edit is a deliberate authoring act.
        try {
          await saveValuationEdits(symbol, { assumptions: { xe_driver_overrides: changed } });
        } catch {
          /* best-effort persist; the reprice already showed the user their view */
        }
      } catch {
        if (myId === reqIdRef.current) {
          setResult(null);
          onDistRef.current?.(null);
        }
      } finally {
        if (myId === reqIdRef.current) setLoading(false);
      }
    }, 300);
    return () => {
      if (debounceRef.current) clearTimeout(debounceRef.current);
    };
  }, [changedKey, symbol, hasEdits]); // eslint-disable-line react-hooks/exhaustive-deps

  const onSlide = useCallback((key: string, v: number) => {
    setValues((prev) => ({ ...prev, [key]: v }));
  }, []);

  const reset = useCallback(() => {
    setValues({ ...seeds });
  }, [seeds]);

  const userP50 = result?.user?.quantiles?.p50 ?? null;
  const dawoP50 = result?.dawo?.quantiles?.p50 ?? null;
  const p50Delta =
    typeof userP50 === "number" && typeof dawoP50 === "number" && dawoP50
      ? (userP50 / dawoP50 - 1) * 100
      : null;
  const clamped = result?.clamped || {};
  const sigma = result?.sigma_distance || {};

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 9, paddingTop: 4 }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
        <span style={{ fontSize: "0.62rem", fontWeight: 700, letterSpacing: "0.06em", textTransform: "uppercase", color: "var(--muted)" }}>
          Form your own view
        </span>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          {hasEdits && (
            <button
              type="button"
              onClick={reset}
              style={{
                fontSize: "0.66rem", fontWeight: 600, color: "var(--text-2, var(--muted))",
                background: "transparent", border: "1px solid var(--border)", borderRadius: 5,
                padding: "2px 8px", cursor: "pointer", fontFamily: "inherit", whiteSpace: "nowrap",
              }}
            >
              ↺ Reset to Dawo
            </button>
          )}
          {hasEdits && userP50 != null && (
            <span style={{ fontSize: "0.82rem", fontWeight: 600, fontVariantNumeric: "tabular-nums", color: "var(--text)" }}>
              Your fair value:{" "}
              <span style={{ color: p50Delta != null && p50Delta !== 0 ? (p50Delta > 0 ? "var(--tone-good)" : "var(--tone-bad)") : "var(--text)" }}>
                {fmtUsd(userP50)}
              </span>
              {p50Delta != null && Math.abs(p50Delta) >= 0.1 && (
                <span style={{ fontSize: "0.72rem", fontWeight: 400, marginLeft: 5, color: p50Delta > 0 ? "var(--tone-good)" : "var(--tone-bad)" }}>
                  ({p50Delta > 0 ? "+" : ""}{p50Delta.toFixed(1)}% vs Dawo)
                </span>
              )}
              {loading && <span style={{ fontSize: "0.68rem", color: "var(--muted)", marginLeft: 5 }}>…</span>}
            </span>
          )}
        </div>
      </div>

      {appliedLabel && hasEdits && (
        <div style={{
          fontSize: "0.64rem", fontWeight: 600, alignSelf: "flex-start",
          color: "var(--accent)", background: "var(--accent-bg)",
          border: "1px solid var(--accent-border, var(--border))",
          borderRadius: 999, padding: "1px 8px",
        }}>
          ✦ {appliedLabel}
        </div>
      )}

      <div style={{ fontSize: "0.64rem", color: "var(--muted)", marginTop: -2 }}>
        Drag a driver to your own estimate — Dawo reprices its Monte-Carlo fair value against the base rates and shows your distribution vs its own.
      </div>

      {shipDark && hasEdits && (
        <div style={{ fontSize: "0.64rem", color: "var(--tone-warn, #d97706)" }}>
          Live repricing isn&apos;t enabled yet — your edits are saved but the You curve is dormant.
        </div>
      )}

      {XE_SLIDERS.map((s) => {
        const v = values[s.key];
        const clientCaution = s.caution(v, values);
        const seed = seeds[s.key];
        const moved = Math.abs(v - seed) > 1e-9;
        const clampReason = clamped[s.paramKey];
        const sig = sigma[s.paramKey];
        return (
          <div key={s.key} style={{ display: "flex", flexDirection: "column", gap: 3 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <span style={{
                width: 108, flexShrink: 0, fontSize: "0.72rem", fontWeight: 500,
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
                  accentColor: clampReason ? "var(--tone-warn, #fbbf24)"
                    : clientCaution?.level === "warn" ? "var(--tone-warn, #fbbf24)"
                    : "var(--accent, #1578B5)",
                }}
              />
              <span style={{
                width: 52, flexShrink: 0, textAlign: "right", fontSize: "0.72rem", fontWeight: 600,
                fontVariantNumeric: "tabular-nums", color: "var(--text)",
              }}>
                {s.format(v)}
              </span>
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, paddingLeft: 116, flexWrap: "wrap" }}>
              {moved && (
                <span style={{ fontSize: "0.62rem", color: "var(--muted)", flexShrink: 0 }}>
                  Dawo: {s.format(seed)}
                </span>
              )}
              {moved && typeof sig === "number" && Math.abs(sig) >= 0.05 && (
                <span style={{ fontSize: "0.62rem", color: "var(--text-2)", flexShrink: 0 }}>
                  {sig > 0 ? "+" : ""}{sig.toFixed(1)}σ from Dawo
                </span>
              )}
              {clampReason ? (
                <span style={{ fontSize: "0.62rem", lineHeight: 1.35, color: "var(--tone-warn, #d97706)" }}>
                  ⚠ {clampReason}
                </span>
              ) : clientCaution ? (
                <span style={{ fontSize: "0.62rem", lineHeight: 1.35, color: "var(--tone-warn, #d97706)" }}>
                  ⚠ {clientCaution.msg}
                </span>
              ) : null}
            </div>
          </div>
        );
      })}
    </div>
  );
}
