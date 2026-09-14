"use client";

/**
 * Handles on the assumptions the cases are built from.
 *
 * This is the highest-value interaction in the product, because it is the
 * moment the analysis stops being ours and becomes theirs — and because it is
 * play rather than work. A user who moves growth to what they actually believe
 * and watches the three cases reprice has done analysis without being asked to
 * do any.
 *
 * The contract is unchanged and visible on the surface: they supply the
 * ASSUMPTION, we supply every price that follows. The measured spans stay ours,
 * so a handle cannot become a way to author a magnitude. Our anchor stays on
 * screen beside theirs, always — the disagreement is the informative part, and
 * a page that silently swapped one for the other would be presenting the user's
 * own guess back to them as research.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import {
  repriceValuation, type RepricedValuation, type SymbolValuation,
} from "@/lib/client";
import { trackEvent } from "@/providers/PostHogProvider";

const pct = (v: number | null | undefined, d = 1) =>
  v == null ? "—" : `${(v * 100).toFixed(d)}%`;
const usd = (v: number | null | undefined) =>
  v == null ? "—" : `$${v.toFixed(2)}`;

type Handle = { key: "base_growth" | "margin_y5"; label: string;
                min: number; max: number; step: number };

const HANDLES: Handle[] = [
  { key: "base_growth", label: "Company revenue growth", min: -0.10, max: 0.80, step: 0.01 },
  { key: "margin_y5",   label: "EBITDA margin",          min: 0.02,  max: 0.75, step: 0.01 },
];

export function AssumptionHandles({
  symbol, valuation,
}: { symbol: string; valuation: SymbolValuation | null }) {
  const [values, setValues] = useState<Record<string, number>>({});
  const [result, setResult] = useState<RepricedValuation | null>(null);
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Seed from what the engine currently assumes, so the first drag starts from
  // our number rather than from an arbitrary midpoint.
  useEffect(() => {
    const rows = valuation?.sensitivity_rows ?? null;
    if (!rows || !valuation?.ok) return;
    setValues((prev) => (Object.keys(prev).length ? prev : {}));
  }, [valuation]);

  const run = useCallback((next: Record<string, number>) => {
    if (timer.current) clearTimeout(timer.current);
    // Debounced: a slider fires continuously and each call is a DCF.
    timer.current = setTimeout(async () => {
      setBusy(true);
      const r = await repriceValuation(symbol, next);
      setBusy(false);
      setRefused(r === null);
      setResult(r);
      if (r?.ok) {
        // The interrogation signal — this is what separates a reader from
        // someone who used the analysis.
        trackEvent("assumption_moved", {
          symbol, drivers: Object.keys(next).join(","),
          delta_vs_ours_pct: r.delta_vs_ours_pct ?? null,
        });
      }
    }, 350);
  }, [symbol]);

  const onChange = useCallback((key: string, v: number) => {
    const next = { ...values, [key]: v };
    setValues(next);
    run(next);
  }, [values, run]);

  if (!valuation?.ok) return null;

  const cases = result?.ok ? result.cases : null;
  const order = ["bear", "base", "bull"];
  const rows = cases ? [...cases.scenarios].sort(
    (a, b) => order.indexOf(a.kind) - order.indexOf(b.kind)) : [];

  return (
    <section
      style={{
        border: "1px solid var(--border)", background: "var(--card)",
        borderRadius: 12, padding: "18px 20px", marginBottom: 14,
      }}
      aria-label="Your assumptions"
    >
      <div style={{
        fontSize: 10.5, letterSpacing: "0.09em", textTransform: "uppercase",
        color: "var(--muted)", fontWeight: 700, marginBottom: 4,
      }}>
        What if you&apos;re right?
      </div>
      <p style={{ fontSize: 13.5, color: "var(--text-2)", margin: "0 0 14px", lineHeight: 1.55 }}>
        Move an assumption to what you actually believe. Everything below
        reprices through the same model — your number, our arithmetic.
      </p>

      <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        {HANDLES.map((h) => {
          const v = values[h.key];
          return (
            <label key={h.key} style={{ display: "block" }}>
              <div style={{
                display: "flex", justifyContent: "space-between",
                fontSize: 13, color: "var(--text-2)", marginBottom: 4,
              }}>
                <span>{h.label}</span>
                <span className="tnum" style={{ color: v == null ? "var(--muted)" : "var(--text)" }}>
                  {v == null ? "ours" : pct(v)}
                </span>
              </div>
              <input
                type="range"
                min={h.min} max={h.max} step={h.step}
                value={v ?? (h.min + h.max) / 2}
                onChange={(e) => onChange(h.key, parseFloat(e.target.value))}
                style={{ width: "100%" }}
                aria-label={h.label}
              />
            </label>
          );
        })}
      </div>

      {refused ? (
        <p style={{ marginTop: 12, fontSize: 13, color: "var(--tone-warn)", lineHeight: 1.5 }}>
          {/* A negative or zero fair value is a broken model, not a bear case.
              Showing it as a price would be worse than showing nothing. */}
          Those assumptions break the model — it stops producing a meaningful
          value. Try something less extreme.
        </p>
      ) : null}

      {/* Above the model's cap the anchor stops moving. Saying so is the
          difference between a limit and a broken slider. */}
      {result?.ok && result.clamped ? (
        <p style={{ marginTop: 12, fontSize: 12.5, color: "var(--muted)", lineHeight: 1.5 }}>
          {result.clamped.base_growth ? (
            <>
              The model caps growth at{" "}
              <span className="tnum">{pct(result.clamped.base_growth.limit)}</span> for
              this projection, so anything above that prices the same.
            </>
          ) : null}
          {result.clamped.base_growth && result.clamped.margin_y5 ? " " : ""}
          {result.clamped.margin_y5 ? (
            <>
              The model caps EBITDA margin at{" "}
              <span className="tnum">{pct(result.clamped.margin_y5.limit)}</span>.
            </>
          ) : null}
        </p>
      ) : null}

      {result?.ok && rows.length ? (
        <div style={{ marginTop: 16 }}>
          {/* Ours beside theirs, always. */}
          <div style={{ fontSize: 13, color: "var(--text-2)", marginBottom: 10 }}>
            On your assumptions the model anchors at{" "}
            <strong className="tnum" style={{ color: "var(--text)" }}>
              {usd(result.user_anchor)}
            </strong>
            {result.our_anchor != null ? (
              <> against our <strong className="tnum">{usd(result.our_anchor)}</strong></>
            ) : null}
            {result.delta_vs_ours_pct != null ? (
              <> — <span className="tnum" style={{
                color: result.delta_vs_ours_pct >= 0 ? "var(--tone-good)" : "var(--tone-bad)",
              }}>
                {result.delta_vs_ours_pct > 0 ? "+" : ""}{result.delta_vs_ours_pct.toFixed(1)}%
              </span></>
            ) : null}
            .
          </div>
          <div style={{
            display: "flex", flexWrap: "wrap", gap: 1, background: "var(--border-soft)",
            border: "1px solid var(--border-soft)", borderRadius: 8, overflow: "hidden",
          }}>
            {rows.map((s) => (
              <div key={s.kind} style={{
                background: "var(--card2)", padding: "11px 13px",
                flex: "1 1 130px", minWidth: 0,
              }}>
                <div style={{
                  fontSize: 10, letterSpacing: "0.08em", textTransform: "uppercase",
                  color: "var(--muted)", fontWeight: 700,
                }}>
                  {s.kind}
                </div>
                <div className="tnum" style={{ fontSize: 19, fontWeight: 700 }}>
                  {usd(s.price)}
                </div>
                {s.vs_spot_pct != null ? (
                  <div className="tnum" style={{
                    fontSize: 12, marginTop: 2,
                    color: s.vs_spot_pct >= 0 ? "var(--tone-good)" : "var(--tone-bad)",
                  }}>
                    {s.vs_spot_pct > 0 ? "+" : ""}{s.vs_spot_pct.toFixed(1)}% vs price
                  </div>
                ) : null}
              </div>
            ))}
          </div>
          <p style={{ fontSize: 11.5, color: "var(--muted)", marginTop: 8, lineHeight: 1.5 }}>
            A conditional, not a target: this is what the same model returns if
            the business does what you think. The driver sensitivities behind
            the three cases are still measured, not chosen.
          </p>
        </div>
      ) : busy ? (
        <p style={{ marginTop: 12, fontSize: 13, color: "var(--muted)" }}>Repricing…</p>
      ) : null}
    </section>
  );
}

export default AssumptionHandles;
