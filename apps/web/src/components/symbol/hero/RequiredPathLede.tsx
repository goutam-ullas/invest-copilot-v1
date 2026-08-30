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

const usd = (v: number | null | undefined) => {
  if (v == null) return "—";
  const a = Math.abs(v);
  if (a >= 1e12) return `$${(v / 1e12).toFixed(2)}tn`;
  if (a >= 1e9) return `$${(v / 1e9).toFixed(0)}bn`;
  if (a >= 1e6) return `$${(v / 1e6).toFixed(0)}mn`;
  return `$${v.toFixed(0)}`;
};

/** Assign each rail label a row so neighbours cannot overlap.
 *
 *  The labels are absolutely positioned and centred on their tick, so when two
 *  values sit close together they collide and render as one run-on string —
 *  shipped as "18.9%p95 34.2%22.1%". Anything within `MIN_GAP` of the previous
 *  label on the same row drops to the next row. */
const MIN_GAP = 14; // percent of track width
export function assignRows(xs: (number | null)[]): number[] {
  const order = xs
    .map((x, i) => ({ x, i }))
    .filter((o): o is { x: number; i: number } => o.x != null)
    .sort((a, b) => a.x - b.x);
  const rows: number[] = xs.map(() => 0);
  const lastOnRow: number[] = [];
  for (const { x, i } of order) {
    let r = 0;
    while (lastOnRow[r] != null && x - lastOnRow[r] < MIN_GAP) r += 1;
    lastOnRow[r] = x;
    rows[i] = r;
  }
  return rows;
}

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
  const lo = data.range?.cagr_min;
  const hi = data.range?.cagr_max;
  const fe = data.feasibility ?? null;
  const cap = data.fragility?.cohort_growth_cap;
  const curve = fe?.best_on_curve ?? null;
  const other = fe ? (fe.binding_leg === "margin" ? fe.growth : fe.margin) : null;

  if (need == null) return null;

  const path = data.required_path || [];
  const rev0 = data.revenue_now ?? null;
  const m0 = data.margin_now ?? null;
  const rev5 = path.length ? path[path.length - 1]?.revenue ?? null : null;
  const m5 = path.length ? path[path.length - 1]?.ebitda_margin ?? null : null;
  const mult = rev0 != null && rev5 != null && rev0 > 0 ? rev5 / rev0 : null;

  const xLo = at(lo);
  const xHi = at(hi);
  const xCap = at(cap);
  const xNeed = at(need);

  const labels = [
    { key: "lo", x: at(lo), text: pct(lo), tone: null as string | null },
    // Its VALUE, not a bare "p95": the sentence already says the requirement
    // sits at p95, and a second bare "p95" beside it means a different thing —
    // the cohort's growth LEVEL at that percentile.
    { key: "cap", x: at(data.fragility?.cohort_growth_cap), text: `p95 ${pct(data.fragility?.cohort_growth_cap)}`, tone: null as string | null },
    { key: "need", x: at(data.implied_5y_cagr), text: pct(data.implied_5y_cagr), tone: "need" },
  ];
  const labelRows = assignRows(labels.map((l) => l.x));

  const oh = data.own_history ?? null;
  // Deliberately NOT the cohort tone: the frames disagree by design, and
  // painting the own-record number in the cohort's colour would erase exactly
  // the disagreement the panel exists to show.
  const ownTone =
    oh?.reading === "far above its own record"
      ? "var(--tone-bad)"
      : oh?.reading === "demanding"
      ? "var(--tone-warn)"
      : oh?.reading
      ? "var(--tone-good)"
      : "var(--text)";

  const frameLabel = {
    fontSize: 10,
    letterSpacing: "0.08em",
    textTransform: "uppercase" as const,
    color: "var(--muted)",
    fontWeight: 700,
    marginBottom: 4,
  };
  const frameHalf = {
    background: "var(--card2)",
    padding: "11px 13px",
    flex: "1 1 220px",
    minWidth: 0,
  };
  const frameNote = {
    fontSize: 12,
    lineHeight: 1.5,
    color: "var(--text-2)",
    marginTop: 3,
  };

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

      {/* "To be WORTH today's price" — an intrinsic-value claim, not a price
          one. The kernel solves for the path at which the model's fair value
          equals the current price; it says nothing about where the price goes,
          and a stock can require p92 growth and still rise 40%. "For the price
          to be right" read as "for the market to be vindicated", which is a
          claim we do not make. Anchored to where the business is TODAY, because
          a rate on its own is abstract and a multiple is arguable. */}
      <div style={{ fontSize: 17, lineHeight: 1.45, color: "var(--text)" }}>
        {rev0 != null && rev5 != null ? (
          <>
            {symbol} does <strong className="tnum">{usd(rev0)}</strong> of revenue today
            {m0 != null ? <> at a <strong className="tnum">{pct(m0)}</strong> margin</> : null}.
            To be worth today&apos;s price, that has to become{" "}
            <strong style={{ color: tone }} className="tnum">{usd(rev5)}</strong> within five years
            {mult != null ? <> — <strong style={{ color: tone }} className="tnum">{mult.toFixed(1)}×</strong></> : null}
            {m5 != null && m0 != null ? (
              <>
                , with margins {m5 < m0 ? "easing to" : "reaching"}{" "}
                <strong className="tnum">{pct(m5)}</strong>
              </>
            ) : null}
            .
          </>
        ) : (
          <>
            To be worth today&apos;s price, {symbol} has to compound revenue at{" "}
            <strong className="tnum">{pct(need)}</strong> for five years.
          </>
        )}
      </div>

      {/* The percentile used to sit in this sentence. It moved into the frames
          panel below, where it stands beside its counterpart — the company's own
          record — instead of alone. Carrying it in both places put "p95" on the
          surface three times over and made the cohort read as THE reference
          class rather than one of two. */}
      <div style={{ marginTop: 8, fontSize: 13.5, lineHeight: 1.55, color: "var(--text-2)" }}>
        That is <strong className="tnum" style={{ color: "var(--text)" }}>{pct(need)}</strong> revenue
        growth a year, every year, for five years. On our model, at our discount rate.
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
          {/* Rows assigned so neighbours cannot overlap. These labels shipped
              colliding into one run-on string ("18.9%p95 34.2%22.1%") whenever
              two ticks sat close together, which on a narrow band is most
              names. */}
          <div
            style={{
              position: "relative", fontSize: 10.5, color: "var(--muted)",
              fontVariantNumeric: "tabular-nums",
              height: 14 + 13 * (Math.max(...labelRows) + 1),
            }}
          >
            {labels.map((l, i) =>
              l.x == null ? null : (
                <span
                  key={l.key}
                  style={{
                    position: "absolute",
                    left: `${l.x}%`,
                    top: labelRows[i] * 13,
                    transform: "translateX(-50%)",
                    whiteSpace: "nowrap",
                    color: l.tone === "need" ? tone : undefined,
                    fontWeight: l.tone === "need" ? 700 : undefined,
                  }}
                >
                  {l.text}
                </span>
              ),
            )}
          </div>
          <div style={{ fontSize: 12, color: "var(--muted)", lineHeight: 1.5 }}>
            Growth and margin are substitutes: the same price is consistent with{" "}
            {pct(lo)}–{pct(hi)} depending on where margin lands.
          </div>
        </div>
      ) : null}

      {/* TWO reference frames, side by side, because they answer different
          questions and measurably disagree. The cohort asks how unusual the
          required path is among comparable firms; the company's own record asks
          how unusual it is for THIS company. On the demo eight NVDA (cohort p92,
          0.32x its own pace) and AAPL (cohort p91, 4.47x) are indistinguishable
          on the first frame and opposites on the second — a page carrying only
          the percentile presents them as the same stock.

          The own-record half renders only when there is enough history to
          compare; the cohort half stands alone rather than showing a blank. */}
      {oh || fe?.binding_percentile != null ? (
        <div
          style={{
            marginTop: 16,
            // Wrapping flex, not a two-column grid: in a narrow column (mobile
            // web, or the symbol page beside an open copilot panel) two 1fr
            // tracks squeeze to ~95px each and the readings wrap to four lines.
            // A `min-width` basis stacks them instead, which is legible at any
            // width without a media query.
            display: "flex",
            flexWrap: "wrap",
            gap: 1,
            background: "var(--border-soft)",
            border: "1px solid var(--border-soft)",
            borderRadius: 8,
            overflow: "hidden",
          }}
        >
          {fe?.binding_percentile != null ? (
            <div style={{ ...frameHalf }}>
              <div style={frameLabel}>vs its cohort</div>
              <div style={{ fontSize: 20, fontWeight: 700, color: tone }} className="tnum">
                p{Math.round(fe.binding_percentile * 100)}
              </div>
              <div style={frameNote}>
                of what {fe.binding_leg === "margin" ? "margins" : "growth rates"} comparable
                firms have actually delivered
              </div>
            </div>
          ) : null}
          {oh ? (
            <div style={{ ...frameHalf }}>
              <div style={frameLabel}>vs its own record</div>
              <div
                style={{ fontSize: 20, fontWeight: 700, color: ownTone }}
                className="tnum"
              >
                {oh.required_vs_own_ratio != null
                  ? `${oh.required_vs_own_ratio.toFixed(2)}×`
                  : "—"}
              </div>
              <div style={frameNote}>
                {oh.required_vs_own_ratio != null && oh.own_rev_cagr_5y != null ? (
                  <>
                    its own {oh.years_available ?? 5}-year pace of{" "}
                    <span className="tnum">{pct(oh.own_rev_cagr_5y)}</span>
                    {oh.reading ? <> — {oh.reading}</> : null}
                  </>
                ) : (
                  <>it has not grown over the period, so no ratio is meaningful</>
                )}
                {oh.margin_direction && oh.margin_latest != null && oh.required_margin != null ? (
                  <>
                    ; margin {oh.margin_direction === "easing" ? "eases from" : "expands from"}{" "}
                    <span className="tnum">{pct(oh.margin_latest)}</span> to{" "}
                    <span className="tnum">{pct(oh.required_margin)}</span>
                  </>
                ) : null}
              </div>
            </div>
          ) : null}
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
