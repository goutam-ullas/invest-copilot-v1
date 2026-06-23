"use client";

/**
 * MethodWeightBar — Interactive Valuation, Phase 1.
 *
 * An editable version of the read-only `MethodologyFrame` weights bar. The
 * user drags a boundary to trade weight between two neighboring valuation
 * methods (DCF / Forward P/E / peer / sell-side PT / PEG); the bar always
 * re-normalizes to 100%. Each change debounces a `blendValuation` call (pure
 * arithmetic on the backend — ZERO model runs) and the blended fair value
 * recomputes live, anchored to the analyst base so unchanged weights read
 * EXACTLY the analyst's number.
 *
 * Self-contained: it holds its own weight state + blend call + readout, so
 * BOTH the canvas `ValuationPanel` and the board `ValuationTab` mount the
 * SAME component with no duplicated wiring (`onResult` lets a parent mirror
 * the live number onto its own chart marker).
 *
 * Styling (colors + flagged-method hatch + pretty labels) is shared verbatim
 * with `MethodologyFrame` via `methodStyle.ts` — no forked styling.
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { blendValuation } from "@/lib/client";
import type { BlendResult } from "@/lib/symbolTypes";
import {
  methodBarColor,
  methodFlaggedFill,
  prettyMethod,
  METHOD_ORDER,
} from "@/components/symbol/scenarios/methodStyle";

type MethodLimit = { method?: string; why?: string };

type Props = {
  symbol: string;
  /** The analyst's own normalized method weights (the reset/anchor target). */
  analystWeights: Record<string, number> | null | undefined;
  /** Methods the analyst flagged as unreliable for this name. */
  methodLimits?: MethodLimit[] | null;
  /** Mirror the live blend result onto a parent (e.g. the panel's curve). */
  onResult?: (r: BlendResult) => void;
  /** 'panel' (canvas) vs 'inline' (board) — only affects the top border. */
  variant?: "panel" | "inline";
  /** Phase 5 — seed the bar to a copilot what-if's method weights (provenance
   *  shown). The analyst weights stay the reset/anchor target. Absent →
   *  unchanged behavior. */
  appliedWeights?: Record<string, number> | null;
  /** Provenance label rendered as a pill when appliedWeights is present. */
  appliedLabel?: string;
};

const MIN_W = 0.02; // keep a draggable boundary grabbable / re-findable

/** Build a canonical 5-method weight vector (missing → 0), renormalized. */
function canonical(weights: Record<string, number> | null | undefined): Record<string, number> {
  const raw: Record<string, number> = {};
  let total = 0;
  for (const m of METHOD_ORDER) {
    const v = Number(weights?.[m]);
    const w = Number.isFinite(v) && v > 0 ? v : 0;
    raw[m] = w;
    total += w;
  }
  if (total <= 0) return { dcf: 1, forward_pe: 0, peer: 0, consensus_pt: 0, peg: 0 };
  const out: Record<string, number> = {};
  for (const m of METHOD_ORDER) out[m] = raw[m] / total;
  return out;
}

function fmtPrice(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return `$${v.toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
}

export function MethodWeightBar({
  symbol,
  analystWeights,
  methodLimits,
  onResult,
  variant = "panel",
  appliedWeights,
  appliedLabel,
}: Props) {
  const analyst = useMemo(() => canonical(analystWeights), [analystWeights]);
  // A what-if's weights override the initial seed (the analyst stays the anchor).
  const hasApplied = !!appliedWeights && Object.keys(appliedWeights).length > 0;
  const seed = useMemo(
    () => (hasApplied ? canonical(appliedWeights) : analyst),
    [hasApplied, appliedWeights, analyst],
  );
  const seedKey = useMemo(() => JSON.stringify(seed), [seed]);

  const [weights, setWeights] = useState<Record<string, number>>(seed);
  const [result, setResult] = useState<BlendResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);

  // Re-seed when the analyst frame (re)loads, the symbol changes, or a new
  // what-if is applied. The baseline anchor + result reset alongside so the
  // readout re-grounds.
  const baselineRef = useRef<number | null>(null);
  useEffect(() => {
    setWeights(seed);
    setResult(null);
    setFailed(false);
    baselineRef.current = null;
  }, [seedKey, symbol]); // eslint-disable-line react-hooks/exhaustive-deps

  // Keep onResult out of effect deps (stable identity not guaranteed).
  const onResultRef = useRef(onResult);
  onResultRef.current = onResult;

  const flagged = useMemo(() => {
    const s = new Set<string>();
    for (const l of methodLimits || []) {
      const m = (l?.method || "").toLowerCase();
      if (m) s.add(m);
    }
    return s;
  }, [methodLimits]);
  const flaggedWhy = useMemo(() => {
    const map: Record<string, string> = {};
    for (const l of methodLimits || []) {
      const m = (l?.method || "").toLowerCase();
      if (m && l?.why) map[m] = l.why;
    }
    return map;
  }, [methodLimits]);

  // Debounced blend whenever weights change. A request id guards against
  // out-of-order responses when the user drags quickly.
  const reqIdRef = useRef(0);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => {
    const hasAny = METHOD_ORDER.some((m) => (weights[m] ?? 0) > 0);
    if (!symbol || symbol === "???" || !hasAny) return;
    if (debounceRef.current) clearTimeout(debounceRef.current);
    const myId = ++reqIdRef.current;
    debounceRef.current = setTimeout(async () => {
      setLoading(true);
      setFailed(false);
      try {
        const r = await blendValuation(symbol, { methodWeights: weights, mode: "reweight" });
        if (myId !== reqIdRef.current) return; // stale
        if (r && r.ok) {
          setResult(r);
          const headline =
            r.display_expected_price ?? r.per_scenario?.base?.display_price ?? null;
          if (baselineRef.current == null && headline != null) baselineRef.current = headline;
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
  }, [weights, symbol]);

  const dirty = useMemo(
    () => METHOD_ORDER.some((m) => Math.abs((weights[m] ?? 0) - (analyst[m] ?? 0)) > 1e-6),
    [weights, analyst],
  );
  const resetToAnalyst = useCallback(() => setWeights(canonical(analystWeights)), [analystWeights]);

  // Per-method base-scenario prices captured from the latest blend result.
  // Prices don't change across reweights, so this stabilizes after first load.
  const basePrices = useMemo(() => {
    const m: Record<string, number> = {};
    for (const row of result?.per_scenario?.base?.methods || []) {
      if (row?.method && Number.isFinite(row.price)) m[row.method.toLowerCase()] = row.price;
    }
    return m;
  }, [result]);

  // Active (draggable) methods = canonical order with weight > 0.
  const active = useMemo(() => METHOD_ORDER.filter((m) => (weights[m] ?? 0) > 0), [weights]);
  // Opt-in chips: ONLY methods the analyst flagged + currently zeroed. PEG and
  // other unweighted methods carry no persisted price for this name, so adding
  // them wouldn't move the blend — we don't surface them as dead controls.
  const optInable = useMemo(
    () => METHOD_ORDER.filter((m) => (weights[m] ?? 0) <= 0 && flagged.has(m)),
    [weights, flagged],
  );

  const optIn = useCallback((method: string) => {
    setWeights((prev) => {
      const target = 0.15;
      const others = METHOD_ORDER.filter((m) => m !== method && (prev[m] ?? 0) > 0);
      const sumOthers = others.reduce((a, m) => a + (prev[m] ?? 0), 0);
      const next: Record<string, number> = {};
      for (const m of METHOD_ORDER) next[m] = prev[m] ?? 0;
      next[method] = target;
      // Scale the existing methods down to make room, preserving their ratios.
      const scale = sumOthers > 0 ? (1 - target) / sumOthers : 0;
      for (const m of others) next[m] = (prev[m] ?? 0) * scale;
      return next;
    });
  }, []);

  // ── Drag handling — trade weight between two adjacent active segments. ──
  const barRef = useRef<HTMLDivElement>(null);
  const dragRef = useRef<{
    ki: string;
    kj: string;
    startX: number;
    barW: number;
    wi: number;
    wj: number;
  } | null>(null);

  const onHandleDown = useCallback(
    (idx: number) => (e: React.PointerEvent) => {
      const ki = active[idx];
      const kj = active[idx + 1];
      if (!ki || !kj) return;
      const barW = barRef.current?.getBoundingClientRect().width || 0;
      if (barW <= 0) return;
      e.preventDefault();
      (e.target as HTMLElement).setPointerCapture?.(e.pointerId);
      dragRef.current = {
        ki, kj, startX: e.clientX, barW,
        wi: weights[ki] ?? 0, wj: weights[kj] ?? 0,
      };
    },
    [active, weights],
  );

  const onHandleMove = useCallback((e: React.PointerEvent) => {
    const d = dragRef.current;
    if (!d) return;
    const dw = (e.clientX - d.startX) / d.barW; // bar width == total active weight (1.0)
    const pair = d.wi + d.wj;
    let wi = d.wi + dw;
    wi = Math.max(MIN_W, Math.min(pair - MIN_W, wi));
    const wj = pair - wi;
    setWeights((prev) => ({ ...prev, [d.ki]: wi, [d.kj]: wj }));
  }, []);

  const onHandleUp = useCallback((e: React.PointerEvent) => {
    (e.target as HTMLElement).releasePointerCapture?.(e.pointerId);
    dragRef.current = null;
  }, []);

  // Cumulative boundaries (fractions) for absolutely-positioned drag handles.
  const boundaries = useMemo(() => {
    const out: number[] = [];
    let acc = 0;
    for (let i = 0; i < active.length - 1; i++) {
      acc += weights[active[i]] ?? 0;
      out.push(acc);
    }
    return out;
  }, [active, weights]);

  // Headline blended fair value (anchored) + delta vs the analyst base.
  const headline =
    result?.display_expected_price ?? result?.per_scenario?.base?.display_price ?? null;
  const baseline = baselineRef.current;
  const deltaPct = baseline && headline != null ? (headline / baseline - 1) * 100 : null;
  const moved = deltaPct != null && Math.abs(deltaPct) >= 0.1;
  const rr = result?.risk_reward_ratio ?? null;

  const limitedNote = result && !result.ok ? result.note : null;

  // Nothing to edit until the analyst frame has weights.
  if (!METHOD_ORDER.some((m) => (analyst[m] ?? 0) > 0)) return null;

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 10,
        padding: "12px 0",
        borderTop: variant === "panel" ? "1px solid var(--border-soft, var(--border))" : "none",
      }}
    >
      {/* Header: label + reset + live blended fair value */}
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
        <span style={{ display: "inline-flex", alignItems: "center", gap: 7, flexWrap: "wrap" }}>
          <span style={{ fontSize: "0.68rem", fontWeight: 700, letterSpacing: "0.06em", textTransform: "uppercase", color: "var(--muted)" }}>
            Method weights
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
            {headline != null ? (
              <>
                Blended fair value:{" "}
                <span className="rd-num" style={{ color: moved ? (deltaPct! > 0 ? "var(--tone-good)" : "var(--tone-bad)") : "var(--text)" }}>
                  {fmtPrice(headline)}
                </span>
                {moved ? (
                  <span className="rd-num" style={{ fontSize: "0.74rem", fontWeight: 400, marginLeft: 6, color: deltaPct! > 0 ? "var(--tone-good)" : "var(--tone-bad)" }}>
                    ({deltaPct! > 0 ? "+" : ""}{deltaPct!.toFixed(1)}% vs analyst base)
                  </span>
                ) : (
                  <span style={{ fontSize: "0.68rem", color: "var(--muted)", marginLeft: 6 }}>· matches analyst base</span>
                )}
                {loading && <span style={{ fontSize: "0.68rem", color: "var(--muted)", marginLeft: 6 }}>…</span>}
              </>
            ) : loading ? (
              <span style={{ fontWeight: 400, color: "var(--muted)" }}>Calculating blend…</span>
            ) : failed && !limitedNote ? (
              <span style={{ fontWeight: 400, color: "var(--muted)" }}>Couldn’t re-blend right now</span>
            ) : null}
          </span>
        </div>
      </div>

      {limitedNote ? (
        <div style={{ fontSize: "0.66rem", color: "var(--muted)", lineHeight: 1.4 }}>{limitedNote}</div>
      ) : (
        <div style={{ fontSize: "0.64rem", color: "var(--muted)", marginTop: -2 }}>
          Drag a boundary to shift weight between two methods — the blend re-normalizes to 100% and reprices live.
        </div>
      )}

      {/* Segmented draggable bar */}
      <div
        ref={barRef}
        style={{
          position: "relative",
          display: "flex",
          width: "100%",
          height: 32,
          borderRadius: 6,
          overflow: "hidden",
          border: "1px solid var(--border, rgba(255,255,255,0.08))",
          background: "var(--bg-inset)",
          touchAction: "none",
        }}
      >
        {active.map((k) => {
          const pct = (weights[k] ?? 0) * 100;
          return (
            <div
              key={k}
              title={`${prettyMethod(k)} ${pct.toFixed(0)}%`}
              style={{
                flexGrow: weights[k] ?? 0,
                flexBasis: 0,
                minWidth: 0,
                height: "100%",
                background: methodBarColor(k),
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                gap: 5,
                padding: "0 6px",
                fontSize: "0.68rem",
                fontWeight: 600,
                color: "var(--text)",
                whiteSpace: "nowrap",
                overflow: "hidden",
                boxSizing: "border-box",
              }}
            >
              {pct >= 9 && <span>{prettyMethod(k)}</span>}
              <span className="rd-num" style={{ fontVariantNumeric: "tabular-nums", color: "var(--muted)", fontSize: "0.64rem", fontWeight: 700 }}>
                {Math.round(pct)}%
              </span>
            </div>
          );
        })}
        {/* Drag handles at each interior boundary */}
        {boundaries.map((frac, i) => (
          <div
            key={i}
            onPointerDown={onHandleDown(i)}
            onPointerMove={onHandleMove}
            onPointerUp={onHandleUp}
            role="separator"
            aria-orientation="vertical"
            title="Drag to shift weight"
            style={{
              position: "absolute",
              top: 0,
              left: `${frac * 100}%`,
              transform: "translateX(-50%)",
              width: 12,
              height: "100%",
              cursor: "col-resize",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              touchAction: "none",
            }}
          >
            <div style={{ width: 2, height: "60%", background: "var(--text-2, var(--muted))", borderRadius: 1, opacity: 0.7 }} />
          </div>
        ))}
      </div>

      {/* Opt-in chips for methods at 0% (flagged → rationale tooltip) */}
      {optInable.length > 0 && (
        <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center" }}>
          {optInable.map((k) => {
            const isFlagged = flagged.has(k);
            return (
              <button
                key={k}
                type="button"
                onClick={() => optIn(k)}
                title={
                  isFlagged
                    ? `${prettyMethod(k)} — the analyst flagged this method as unreliable for ${symbol}${flaggedWhy[k] ? `: ${flaggedWhy[k]}` : ""}. Opt in to give it weight.`
                    : `Add ${prettyMethod(k)} to the blend`
                }
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 5,
                  padding: "2px 8px",
                  fontSize: "0.64rem",
                  fontWeight: 600,
                  color: isFlagged ? "var(--muted)" : "var(--text-2, var(--text))",
                  background: isFlagged ? methodFlaggedFill(k) : "transparent",
                  border: "1px dashed var(--border)",
                  borderRadius: 999,
                  cursor: "pointer",
                  fontFamily: "inherit",
                  whiteSpace: "nowrap",
                }}
              >
                + {prettyMethod(k)}
                {isFlagged && <span style={{ fontSize: "0.58rem", color: "var(--muted)" }}>⚑ flagged</span>}
              </button>
            );
          })}
        </div>
      )}

      {/* Per-method contribution rows (price × weight = contribution) */}
      {active.some((k) => basePrices[k] != null) && (
        <div style={{ display: "flex", flexDirection: "column", gap: 3, marginTop: 2 }}>
          <div style={{ fontSize: "0.6rem", fontWeight: 700, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.06em" }}>
            Base-case contributions
          </div>
          {active.map((k) => {
            const price = basePrices[k];
            const w = weights[k] ?? 0;
            const contribution = price != null ? price * w : null;
            return (
              <div key={k} style={{ display: "flex", alignItems: "center", gap: 8, fontSize: "0.7rem" }}>
                <span style={{ width: 8, height: 8, borderRadius: 2, background: methodBarColor(k), flexShrink: 0 }} />
                <span style={{ width: 64, color: "var(--text-2, var(--text))", fontWeight: 500, flexShrink: 0 }}>
                  {prettyMethod(k)}
                </span>
                <span className="rd-num" style={{ color: "var(--muted)", fontVariantNumeric: "tabular-nums" }}>
                  {price != null ? fmtPrice(price) : "no price"}
                </span>
                <span style={{ color: "var(--muted)" }}>×</span>
                <span className="rd-num" style={{ color: "var(--text-2)", fontVariantNumeric: "tabular-nums" }}>{Math.round(w * 100)}%</span>
                <span className="rd-num" style={{ marginLeft: "auto", color: "var(--text)", fontWeight: 600, fontVariantNumeric: "tabular-nums" }}>
                  {contribution != null ? fmtPrice(contribution) : "—"}
                </span>
              </div>
            );
          })}
          {rr != null && (
            <div style={{ fontSize: "0.62rem", color: "var(--muted)", marginTop: 2 }}>
              Risk/reward at these weights: <strong className="rd-num" style={{ color: "var(--text-2)" }}>{rr.toFixed(2)}×</strong>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
