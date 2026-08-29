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
  type ImpliedExpectations as Data,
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

export default function ImpliedExpectations({ symbol }: { symbol: string }) {
  const [data, setData] = useState<Data | null>(null);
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

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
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
