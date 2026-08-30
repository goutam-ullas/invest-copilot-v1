"use client";

/**
 * RequiredPathLede — what the price requires, as the hero's lead claim.
 *
 * Architecture v1.3 retires the verdict, the conviction score and the price
 * target as HEADLINE claims. `view` is retained in the record because the
 * measurement depends on it, and demoted on the surface — so this sits above
 * the analyst-voice lede and the verdict rather than replacing them.
 *
 * Everything here is a function of the price: the required path comes from the
 * inversion, the percentile from the company's own reference class, and the
 * feasibility verdict from both legs scored against their cohorts. No number on
 * this line is model-authored — the LLM layer that would have picked a point
 * failed its stability gate, and under Track A alone there is no sanctioned
 * source for one.
 *
 * Renders NOTHING when the name does not invert (banks, REITs, insurers route
 * out by design) or when no cohort prior resolves. An absent feasibility is not
 * a passing one, so it must not render as reassurance.
 */

import { useEffect, useState } from "react";
import { getImpliedExpectations, type ImpliedExpectations as Data } from "@/lib/client";

const pct = (v: number | null | undefined, d = 1) =>
  v === null || v === undefined ? "—" : `${(v * 100).toFixed(d)}%`;

/** Where a value sits on a 0→45% CAGR scale, clamped to the drawable track. */
const at = (v: number | null | undefined, max = 0.45) =>
  v == null ? null : Math.max(2, Math.min(98, (v / max) * 100));

export function RequiredPathLede({ symbol }: { symbol: string }) {
  const [data, setData] = useState<Data | null>(null);

  useEffect(() => {
    let live = true;
    getImpliedExpectations(symbol).then((d) => live && setData(d));
    return () => {
      live = false;
    };
  }, [symbol]);

  if (!data || !data.invertible) return null;

  const need = data.implied_5y_cagr;
  const p = data.growth_percentile;
  const lo = data.range?.cagr_min;
  const hi = data.range?.cagr_max;
  const fe = data.feasibility ?? null;
  const cap = data.fragility?.cohort_growth_cap;
  const curve = fe?.best_on_curve ?? null;
  const other = fe ? (fe.binding_leg === "margin" ? fe.growth : fe.margin) : null;

  if (need == null) return null;

  const xLo = at(lo);
  const xHi = at(hi);
  const xCap = at(cap);
  const xNeed = at(need);

  const tone =
    fe?.verdict === "not_supported"
      ? "var(--tone-bad)"
      : fe?.verdict === "demanding"
      ? "var(--tone-warn)"
      : "var(--tone-good)";

  return (
    <section
      style={{
        border: "1px solid var(--border)",
        background: "var(--card)",
        borderRadius: 12,
        padding: "18px 20px",
        marginBottom: 14,
      }}
      aria-label="What today's price requires"
    >
      <div
        style={{
          fontSize: 10.5,
          letterSpacing: "0.09em",
          textTransform: "uppercase",
          color: "var(--muted)",
          fontWeight: 700,
          marginBottom: 8,
        }}
      >
        What today&apos;s price requires
      </div>

      <div style={{ fontSize: 17, lineHeight: 1.45, color: "var(--text)" }}>
        For today&apos;s price to be right, {symbol} has to compound revenue at{" "}
        <strong style={{ fontVariantNumeric: "tabular-nums" }}>{pct(need)}</strong> for five years
        {p != null ? (
          <>
            {" "}
            — the{" "}
            <strong style={{ color: tone, fontVariantNumeric: "tabular-nums" }}>
              p{Math.round(p * 100)}
            </strong>{" "}
            of what its reference class has actually delivered
          </>
        ) : null}
        .
      </div>

      {/* The reachability rail: the price-consistent band, the cohort's ceiling
          and the required point on ONE scale. The percentile is a number until
          it is placed against the distribution it came from. */}
      {xLo != null && xHi != null && xNeed != null ? (
        <div style={{ marginTop: 16 }}>
          <div style={{ position: "relative", height: 34 }}>
            <div
              style={{
                position: "absolute", left: 0, right: 0, top: 15, height: 5,
                background: "var(--surface)", borderRadius: 3,
              }}
            />
            <div
              style={{
                position: "absolute", top: 15, height: 5, borderRadius: 3,
                left: `${xLo}%`, width: `${Math.max(1, xHi - xLo)}%`,
                background: "var(--accent)", opacity: 0.45,
              }}
              title="Prices consistent with this band"
            />
            {xCap != null ? (
              <div
                style={{
                  position: "absolute", top: 7, left: `${xCap}%`,
                  width: 2, height: 21, background: "var(--border-strong)",
                }}
                title="Cohort p95"
              />
            ) : null}
            <div
              style={{
                position: "absolute", top: 3, left: `${xNeed}%`,
                width: 3, height: 29, background: tone, borderRadius: 2,
              }}
              title="What the price requires"
            />
          </div>
          <div
            style={{
              position: "relative", height: 26, fontSize: 10.5,
              color: "var(--muted)", fontVariantNumeric: "tabular-nums",
            }}
          >
            <span style={{ position: "absolute", left: `${xLo}%`, transform: "translateX(-50%)" }}>
              {pct(lo)}
            </span>
            {/* Labelled with its VALUE, not a bare "p95". The sentence above
                already says the requirement sits at p95; a second bare "p95"
                next to it refers to a different thing — the cohort's p95 growth
                LEVEL — and the two read as the same claim twice. */}
            {xCap != null ? (
              <span style={{ position: "absolute", left: `${xCap}%`, transform: "translateX(-50%)" }}>
                p95 {pct(cap)}
              </span>
            ) : null}
            <span
              style={{
                position: "absolute", left: `${xNeed}%`, transform: "translateX(-50%)",
                color: tone, fontWeight: 700,
              }}
            >
              {pct(need)}
            </span>
          </div>
          <div style={{ fontSize: 12, color: "var(--muted)", lineHeight: 1.5 }}>
            Growth and margin are substitutes: the same price is consistent with{" "}
            {pct(lo)}–{pct(hi)} depending on where margin lands.
          </div>
        </div>
      ) : null}

      {/* The judgement. Absent when no cohort prior resolves — and absence is
          not a pass, so nothing renders rather than something reassuring. */}
      {fe && fe.binding_percentile != null ? (
        <div style={{ marginTop: 12, fontSize: 13, lineHeight: 1.6, color: "var(--text-2)" }}>
          <strong style={{ color: "var(--text)" }}>
            {fe.verdict === "not_supported"
              ? "That is more than this reference class has delivered."
              : fe.verdict === "demanding"
              ? "That is demanding, but not unprecedented."
              : "That is an ordinary requirement."}
          </strong>{" "}
          The binding constraint is{" "}
          <strong>{fe.binding_leg === "margin" ? "margin" : "revenue growth"}</strong>
          {other && fe.both_legs_scored ? (
            <>
              ; {fe.binding_leg === "growth" ? "margin" : "growth"} sits at p
              {Math.round(other.percentile * 100)}
            </>
          ) : null}
          .
          {curve && !curve.materially_easier ? (
            <> No point on the curve is materially easier — the best combination still
            requires p{Math.round(curve.percentile * 100)}.</>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}

export default RequiredPathLede;
