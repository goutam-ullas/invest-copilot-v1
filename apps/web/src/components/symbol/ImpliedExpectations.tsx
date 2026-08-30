"use client";

/**
 * What today's price requires of the business — and how often that has happened.
 *
 * This is the deterministic expectations read. There is no model-authored number
 * anywhere in it: the price is inverted into a growth-and-margin path, the path
 * is scored against what the company's reference class has actually delivered,
 * and the range is published rather than collapsed to a single figure.
 *
 * It deliberately does NOT tell the reader what to think. The LLM layer that
 * would have picked one point inside the range failed its stability gate, and
 * the product thesis says the user authors the conviction anyway. So the claim
 * here is "this is what has to be true", never "we think it will be".
 */

import { useEffect, useState } from "react";
import {
  getImpliedExpectations,
  getExpectationsDisagreement,
  type ImpliedExpectations as Data,
  type ExpectationsDisagreement,
} from "@/lib/client";

function usd(v: number): string {
  const a = Math.abs(v);
  if (a >= 1e12) return `$${(v / 1e12).toFixed(2)}tn`;
  if (a >= 1e9) return `$${(v / 1e9).toFixed(1)}bn`;
  if (a >= 1e6) return `$${(v / 1e6).toFixed(0)}mn`;
  return `$${v.toFixed(0)}`;
}
const pct = (v: number | null | undefined, d = 1) =>
  v === null || v === undefined ? "—" : `${(v * 100).toFixed(d)}%`;

export default function ImpliedExpectations({
  symbol,
  yourGrowth = null,
}: {
  symbol: string;
  /** The revenue CAGR the USER authored in the Lab (slider key "growth").
   *  v1.3: the gap is measured against THEIR number. Under Track A alone there
   *  is no sanctioned source for an "our view" growth rate. */
  yourGrowth?: number | null;
}) {
  const [data, setData] = useState<Data | null>(null);
  const [dis, setDis] = useState<ExpectationsDisagreement | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let live = true;
    setLoading(true);
    getImpliedExpectations(symbol)
      .then((d) => live && setData(d))
      .finally(() => live && setLoading(false));
    return () => {
      live = false;
    };
  }, [symbol]);

  useEffect(() => {
    if (yourGrowth == null) {
      setDis(null);
      return;
    }
    let live = true;
    getExpectationsDisagreement(symbol, yourGrowth).then((d) => live && setDis(d));
    return () => {
      live = false;
    };
  }, [symbol, yourGrowth]);

  if (loading) return <div style={{ color: "var(--muted)", fontSize: 13 }}>Reading the price…</div>;
  if (!data) return null;

  // An honest absence. Banks, REITs and insurers are routed out by design —
  // a discounted-cash-flow inversion on a bank produces a garbage number, so it
  // produces none, and says which methods apply instead.
  if (!data.invertible) {
    return (
      <div style={{ fontSize: 13, color: "var(--text-2)", lineHeight: 1.6 }}>
        We don&apos;t publish an implied-expectations read for {symbol}: a
        cash-flow inversion doesn&apos;t hold for this kind of business
        {data.reason ? ` (${data.reason.replace(/_/g, " ")})` : ""}.
        {data.use_instead?.length ? (
          <> Use instead: {data.use_instead.join(", ")}.</>
        ) : null}
      </div>
    );
  }

  const p = data.growth_percentile;
  const lo = data.range?.cagr_min;
  const hi = data.range?.cagr_max;
  const span = lo != null && hi != null ? (hi - lo) * 100 : null;
  const head = data.fragility?.headroom_pp;
  const coh = data.cohort;

  // Where OUR authored case sits against the range the price allows. `null` is
  // "not recorded yet", not "we agree" — so it renders nothing at all rather
  // than an agreement the data does not support.
  const fe = data.feasibility ?? null;
  const bind = fe ? (fe.binding_leg === "margin" ? fe.margin : fe.growth) : null;
  const other = fe ? (fe.binding_leg === "margin" ? fe.growth : fe.margin) : null;
  const curve = fe?.best_on_curve ?? null;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      {/* THE USER's disagreement, not ours. v1.3: with the 2.9 gate failed the
          LLM may not emit a growth rate and the seat did not earn its seat, so
          there is no sanctioned source for an "our view" number -- taking it
          from the Lead Analyst's authored scenarios is exactly how the retired
          pipeline leaked back in (on AVGO that figure fed a DCF the same run
          discarded as unreliable). Nothing renders until the reader has
          authored a number in the Lab. */}
      {dis && dis.position === "off_frontier" && dis.gap_pp != null ? (
        <div
          style={{
            background: "var(--tone-warn-bg)",
            border: "1px solid var(--tone-warn-border)",
            borderRadius: 10,
            padding: "14px 16px",
            display: "flex",
            flexDirection: "column",
            gap: 10,
          }}
        >
          <div style={{ color: "var(--tone-warn)", fontSize: 11, fontWeight: 700, letterSpacing: "0.04em", textTransform: "uppercase" }}>
            Your view says this price is not reachable
          </div>
          <div style={{ fontSize: 14, lineHeight: 1.65, color: "var(--text)" }}>
            You have {symbol} compounding revenue at{" "}
            <strong>{pct(dis.your_cagr)}</strong>. Today&apos;s price is only
            consistent with{" "}
            <strong>{pct(dis.frontier_cagr_lo)}–{pct(dis.frontier_cagr_hi)}</strong>{" "}
            — your view sits{" "}
            <strong>{dis.gap_pp.toFixed(1)}pp {dis.direction}</strong> the range
            the price allows.
          </div>
          {dis.disagreement?.value_under_our_view != null && dis.disagreement?.spot != null ? (
            <div style={{ fontSize: 13, lineHeight: 1.6, color: "var(--text-2)" }}>
              On your numbers the same model that reproduces today&apos;s{" "}
              {usd(dis.disagreement.spot)} returns{" "}
              <strong>{usd(dis.disagreement.value_under_our_view)}</strong>. That
              is the arithmetic consequence of the gap above — not a target,
              not a forecast
              {dis.disagreement.holding_fixed ? `, and it holds ${dis.disagreement.holding_fixed}` : ""}.
            </div>
          ) : null}
        </div>
      ) : null}


      <div style={{ fontSize: 14, lineHeight: 1.65, color: "var(--text)" }}>
        For today&apos;s price to be right, {symbol} has to compound revenue at{" "}
        <strong>{pct(data.implied_5y_cagr)}</strong> for five years
        {p != null ? (
          <>
            {" "}
            — the <strong>p{Math.round(p * 100)}</strong> of what its reference
            class has actually delivered
          </>
        ) : null}
        .
      </div>

      {/* The judgement on the path above: is it reachable, and WHICH leg is the
          hard one. Growth alone blurs the distinction that matters — a price can
          demand extraordinary growth on a completely ordinary margin assumption,
          and which of the two is binding is the whole of the reader's decision.
          Absent when no cohort prior resolves; absence is not a pass. */}
      {fe && fe.binding_percentile != null ? (
        <div
          style={{
            borderLeft: `2px solid ${
              fe.verdict === "not_supported" ? "var(--tone-bad)"
              : fe.verdict === "demanding" ? "var(--tone-warn)"
              : "var(--tone-good)"}`,
            paddingLeft: 12,
            fontSize: 13,
            lineHeight: 1.65,
            color: "var(--text-2)",
          }}
        >
          <div style={{ color: "var(--text)", fontWeight: 600, marginBottom: 4 }}>
            {fe.verdict === "not_supported"
              ? "That is more than this reference class has delivered."
              : fe.verdict === "demanding"
              ? "That is demanding, but not unprecedented."
              : "That is an ordinary requirement."}
          </div>

          {/* The headline above already gives the GROWTH percentile, so repeating
              it here is noise. When MARGIN binds, the headline has not said it and
              the number has to appear. */}
          The binding constraint is{" "}
          <strong>{fe.binding_leg === "margin" ? "margin" : "revenue growth"}</strong>
          {fe.binding_leg === "margin" ? (
            <>
              , at the{" "}
              <strong>p{Math.round((fe.binding_percentile ?? 0) * 100)}</strong> of
              what companies like this actually did
            </>
          ) : null}
          .{" "}
          {fe.burden === "reachability" ? (
            <>At that level the burden sits on <em>reachability</em> — doubting it
            is close to the default reading, and it is the price that needs the
            argument.</>
          ) : (
            <>At that level the burden sits on <em>disagreement</em> — the price
            asks for nothing unusual, so doubting it is the claim that needs a
            mechanism.</>
          )}

          {/* The other leg, stated WITHOUT the comparison it invites. The point
              being scored is the min-Mahalanobis solution -- chosen to sit as
              close to the cohort centre as the price allows -- so the split
              between the legs is a property of that choice, not evidence about
              the business. Measured: across the See-it-live names the prior
              point's margin percentile sits at p36-p65 while the SAME frontiers'
              endpoints span p8-p95. Saying "the stretch is in one leg, not both"
              read as a finding and was an artifact of the allocation. */}
          {fe.both_legs_scored && other ? (
            <div style={{ marginTop: 6 }}>
              At this point on the curve, {fe.binding_leg === "growth" ? "margin" : "revenue growth"}{" "}
              sits at p{Math.round(other.percentile * 100)} of the same reference
              class. That split is not evidence in itself — this is the least
              unusual point the price allows, so it is chosen to keep the other
              leg near the middle.
            </div>
          ) : fe.both_legs_scored === false ? (
            <div style={{ marginTop: 6, color: "var(--muted)", fontSize: 12 }}>
              Only one leg could be scored against a reference class; the other is
              unmeasured, not cleared.
            </div>
          ) : null}

          {/* Whole-curve robustness. The percentile above is one point's; this
              says whether ANY point on the curve is easier. Measured across the
              See-it-live names the answer is no by 0-1pp, so the default line is
              "there is no way out by trading" — which is a stronger claim than
              the single point can make, not a hedge on it. */}
          {curve ? (
            <div style={{ marginTop: 6 }}>
              {curve.materially_easier ? (
                <>
                  The curve does offer an easier combination: with{" "}
                  <strong>
                    {curve.margin_delta_pp != null && curve.margin_delta_pp >= 0 ? "+" : ""}
                    {curve.margin_delta_pp?.toFixed(1)}pp
                  </strong>{" "}
                  of margin the hardest leg falls to{" "}
                  <strong>p{Math.round(curve.percentile * 100)}</strong>.
                </>
              ) : (
                <>
                  No point on this curve is materially easier — the best
                  available combination still requires{" "}
                  <strong>p{Math.round(curve.percentile * 100)}</strong>. Trading
                  growth for margin moves the difficulty, it does not remove it.
                </>
              )}
            </div>
          ) : null}

          {bind?.low_confidence || bind?.fell_back ? (
            <div style={{ marginTop: 6, color: "var(--muted)", fontSize: 12 }}>
              Reference class is {bind.cohort_n ?? "—"} companies
              {bind.fell_back ? ", matched more coarsely than we'd like" : ""}
              {bind.low_confidence ? " — read the percentile as directional" : ""}.
            </div>
          ) : null}
        </div>
      ) : null}

      <table style={{ borderCollapse: "collapse", fontSize: 13, fontVariantNumeric: "tabular-nums" }}>
        <thead>
          <tr style={{ color: "var(--muted)", textAlign: "right" }}>
            <th style={{ textAlign: "left", padding: "4px 12px 4px 0", fontWeight: 500 }}>Year</th>
            <th style={{ padding: "4px 0 4px 12px", fontWeight: 500 }}>Revenue</th>
            <th style={{ padding: "4px 0 4px 12px", fontWeight: 500 }}>Growth</th>
            <th style={{ padding: "4px 0 4px 12px", fontWeight: 500 }}>EBITDA margin</th>
          </tr>
        </thead>
        <tbody>
          {data.required_path.map((r) => (
            <tr key={r.year} style={{ borderTop: "1px solid var(--border-soft)" }}>
              <td style={{ padding: "6px 12px 6px 0", color: "var(--text-2)" }}>FY+{r.year}</td>
              <td style={{ padding: "6px 0 6px 12px", textAlign: "right" }}>{usd(r.revenue)}</td>
              <td style={{ padding: "6px 0 6px 12px", textAlign: "right" }}>{pct(r.revenue_growth)}</td>
              <td style={{ padding: "6px 0 6px 12px", textAlign: "right" }}>{pct(r.ebitda_margin)}</td>
            </tr>
          ))}
        </tbody>
      </table>

      {dis && dis.position === "on_frontier" ? (
        <div style={{ fontSize: 13, lineHeight: 1.6, color: "var(--text-2)" }}>
          Your view — {symbol} compounding at <strong>{pct(dis.your_cagr)}</strong>{" "}
          — sits <em>inside</em> that range. You are not disagreeing with the
          price about the business; you are choosing a point among those it
          already allows.
        </div>
      ) : null}

      {span != null ? (
        <div style={{ fontSize: 13, lineHeight: 1.6, color: "var(--text-2)" }}>
          Growth and margin are substitutes here: the same price is consistent
          with anything from <strong>{pct(lo)}</strong> to <strong>{pct(hi)}</strong>{" "}
          revenue growth ({span.toFixed(1)}pp wide), depending on where margin
          lands. The figure above is one point on that range — the least unusual
          against base rates, <em>not</em> the one the price identifies.
        </div>
      ) : null}

      {head != null ? (
        <div style={{ fontSize: 13, lineHeight: 1.6, color: "var(--text-2)" }}>
          {head <= 10 ? (
            <>
              <strong style={{ color: "var(--tone-warn)" }}>Fragile to one print.</strong>{" "}
              Year-one growth has only {head.toFixed(1)}pp of room before the
              remaining years need more than this reference class has produced.
            </>
          ) : (
            <>
              <strong>Resilient to a single miss.</strong> Year-one growth could
              come in {head.toFixed(0)}pp light before the remaining years would
              need more than this reference class has produced.
            </>
          )}
        </div>
      ) : null}

      {/* The WHY, when we have one. It sits AFTER the numbers deliberately: the
          deterministic read is the claim, and this explains it rather than
          carrying it. A narration can only restate figures the engine supplied
          — it cannot author one — so nothing here can disagree with the table
          above. Absent for most names until the cache is filled, and the block
          reads fine without it. */}
      {data.narration?.why ? (
        <div
          style={{
            fontSize: 13,
            lineHeight: 1.7,
            color: "var(--text-2)",
            borderLeft: "2px solid var(--border-strong)",
            paddingLeft: 12,
          }}
        >
          <div style={{ color: "var(--muted)", fontSize: 11, letterSpacing: "0.04em", textTransform: "uppercase", marginBottom: 6 }}>
            What would have to go right
          </div>
          {data.narration.why}
          {data.narration.cited_claim_ids?.length ? (
            <div style={{ color: "var(--muted)", fontSize: 11, marginTop: 8 }}>
              Drawn from {data.narration.cited_claim_ids.length} cited filing and
              transcript claims.
            </div>
          ) : null}
        </div>
      ) : null}

      {/* The reference class is the whole basis of the percentile above, so its
          weaknesses belong next to it rather than in a methodology page. */}
      {coh?.n != null ? (
        <div style={{ fontSize: 12, color: "var(--muted)", lineHeight: 1.55 }}>
          Reference class: {coh.n} companies
          {coh.level ? `, matched on ${coh.level}` : ""}
          {coh.fell_back ? " (a coarser match than we'd like — no close cohort had enough history)" : ""}
          {coh.low_confidence ? " · small sample, read the percentile as directional" : ""}
          .
        </div>
      ) : null}
    </div>
  );
}
