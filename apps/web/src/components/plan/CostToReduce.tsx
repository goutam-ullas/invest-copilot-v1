"use client";

/**
 * "What would it cost me to cut this down?"
 *
 * The tax path's own front door. The full path answers *how do I get to the
 * target I chose*, which needs a target. This answers the question that comes
 * before it and is the one actually keeping the position in place: someone
 * knows their employer stock is too big, and has not moved because they do not
 * know what the tax bill would be.
 *
 * Two things are refused rather than approximated. Without purchase history
 * there is no lot arithmetic, so it says import your transactions instead of
 * producing a confident guess. And when the lots on file cover less than the
 * position is worth, the gap is shown — a tidy cost for a sale that cannot
 * actually be completed is worse than no number.
 */

import React from "react";
import { getCostToReduce, type ReduceCost, type ReduceLot, type TrueConcentration } from "@/lib/client";
import { SPACE, TYPE } from "@/components/ds/tokens";
import { Card, Caveat, Stat, money, pct } from "./shared";
import { CompareBars } from "@/components/charts/Bars";

function lotDate(iso: string | null): string {
  if (!iso) return "undated";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString("en-GB", { month: "short", year: "numeric" });
}
function shares(q: number): string {
  return `${q % 1 === 0 ? q.toFixed(0) : q.toFixed(2)} sh`;
}
function treatment(l: ReduceLot): string {
  if (l.term === null) return "pooled";
  if (l.term === "long") return "long-term";
  return l.days_to_long_term != null && l.days_to_long_term > 0
    ? `short-term · long-term in ${l.days_to_long_term} days`
    : "short-term";
}

/** The steps someone actually thinks in: a third off, half, most of it. */
function targets(current: number): number[] {
  return [0.20, 0.10, 0.05]
    .filter((t) => t < current - 0.005)
    .concat(current > 0.25 ? [] : []);
}

export function CostToReduce({ concentration, onSetLimit }: { concentration: TrueConcentration; onSetLimit?: (weight: number) => void }) {
  const symbol = concentration.symbol;
  const current = concentration.broker_weight ?? 0;
  const options = React.useMemo(() => targets(current), [current]);
  const [to, setTo] = React.useState<number | null>(null);
  const [result, setResult] = React.useState<ReduceCost | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  if (!symbol || options.length === 0) return null;

  const run = async (weight: number) => {
    setTo(weight); setBusy(true); setError(null); setResult(null);
    try {
      setResult(await getCostToReduce({ symbol, to_weight: weight }));
    } catch (err: any) {
      setError(err?.detail?.detail || err?.message || "Could not compute that.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div data-tax-cost-map tabIndex={-1} style={{ scrollMarginTop: 24, outline: "none" }}>
      <Card>
      <div style={{ display: "grid", gap: SPACE.md }}>
        <div style={{ display: "grid", gap: 3 }}>
          <div style={TYPE.cardTitle}>What would it cost to cut this down?</div>
          <div style={{ ...TYPE.caption, lineHeight: 1.55, maxWidth: "58ch" }}>
            Lot by lot, cheapest gain first — the order with the least tax.
            Nothing is sold and nothing is recommended; this is the number, so
            you can decide whether it is worth it.
          </div>
        </div>

        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
          <span style={{ ...TYPE.caption, ...TYPE.numeric }}>
            {symbol} {pct(current, 0)} →
          </span>
          {options.map((weight) => (
            <button
              key={weight}
              type="button"
              onClick={() => run(weight)}
              disabled={busy}
              aria-pressed={to === weight}
              style={{
                appearance: "none",
                background: to === weight ? "var(--accent)" : "transparent",
                color: to === weight ? "#fff" : "var(--text-2)",
                border: `1px solid ${to === weight ? "var(--accent)" : "var(--border)"}`,
                borderRadius: 999, padding: "4px 11px", fontSize: "0.75rem",
                fontWeight: 550, cursor: busy ? "wait" : "pointer",
                fontVariantNumeric: "tabular-nums",
              }}
            >
              {pct(weight, 0)}
            </button>
          ))}
        </div>

        {busy && <div style={TYPE.caption}>Working through your lots…</div>}
        {error && <Caveat>{error}</Caveat>}

        {result?.ok && !result.nothing_to_do && to != null && onSetLimit && (
          <div style={{ ...TYPE.caption, lineHeight: 1.5 }}>
            That figure is the cost; the decision is the policy&apos;s.{" "}
            <button type="button" onClick={() => onSetLimit(to)}
              style={{ appearance: "none", background: "none", border: "none", padding: 0, color: "var(--accent-text)", fontWeight: 600, cursor: "pointer", font: "inherit" }}>
              Write {pct(to, 0)} as my single-company limit →
            </button>
          </div>
        )}
        {result?.ok && result.nothing_to_do && <Caveat>{result.detail}</Caveat>}

        {result?.ok && !result.nothing_to_do && (
          <div style={{ display: "grid", gap: SPACE.md, borderTop: "1px solid var(--border-soft)", paddingTop: SPACE.md }}>
            <div style={{ display: "grid", gap: SPACE.xl, gridTemplateColumns: "repeat(auto-fit, minmax(120px, 1fr))" }}>
              <Stat label="You would sell" value={money(result.sell_value, result.currency)} />
              <Stat
                label="Realised gain"
                value={money(result.realised_gain, result.currency)}
                tone={(result.realised_gain ?? 0) < 0 ? "good" : undefined}
                hint={(result.realised_gain ?? 0) < 0 ? "a loss — usable against other gains" : undefined}
              />
              <Stat label="Estimated tax" value={money(result.estimated_tax, result.currency)} tone="warn" />
              <Stat
                label="All in"
                value={money(result.total_cost, result.currency)}
                tone="warn"
                hint={
                  result.cost_per_pound_moved != null
                    ? `${pct(result.cost_per_pound_moved, 1)} of what you move`
                    : undefined
                }
              />
            </div>

            {/* The lots behind the figure, in the order drawn. No tax column: the
                estimate is progressive on the year's total, so a per-lot split
                would be an allocation dressed as a fact. */}
            {(result.lots?.length ?? 0) > 0 && (
              <div style={{ overflowX: "auto" }}>
                <table className="landingStressTable" style={{ margin: 0, maxWidth: "none", fontSize: "0.78rem" }} aria-label="lots sold, cheapest gain first">
                  <thead>
                    <tr>
                      <th>Lot</th>
                      <th className="num">Sold</th>
                      <th className="num">Proceeds</th>
                      <th className="num">Gain</th>
                      <th>Treatment</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.lots!.map((l, i) => (
                      <tr key={`${l.acquired ?? "lot"}-${i}`}>
                        <td style={{ fontWeight: 500 }}>{lotDate(l.acquired)}{l.fraction_of_lot < 0.999 ? <span style={{ color: "var(--muted)" }}> · part</span> : null}</td>
                        <td className="rd-num">{shares(l.quantity)}</td>
                        <td className="rd-num">{money(l.proceeds, result.currency)}</td>
                        <td className="rd-num" style={{ color: l.realised_gain < 0 ? "var(--tone-good)" : undefined }}>{money(l.realised_gain, result.currency)}</td>
                        <td style={{ color: "var(--muted)" }}>{treatment(l)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {/* The one timing choice the figure turns on, as two bars on one scale.
                Drawn only when waiting changes the figure: two equal bars say
                nothing, so a net-loss sale gets the sentence instead. */}
            {result.if_waited && result.total_cost != null && Math.abs(result.if_waited.total_cost - result.total_cost) < Math.max(1, 0.005 * result.total_cost) && (
              <div style={{ ...TYPE.caption, lineHeight: 1.5 }}>
                {result.if_waited.lots_crossing === 1 ? "One lot crosses" : `${result.if_waited.lots_crossing} lots cross`} into long-term
                treatment within {result.if_waited.days} days; at today&apos;s prices that would not change this figure.
              </div>
            )}
            {result.if_waited && result.total_cost != null && Math.abs(result.if_waited.total_cost - result.total_cost) >= Math.max(1, 0.005 * result.total_cost) && (
              <div style={{ display: "grid", gap: SPACE.sm }}>
                <div style={TYPE.microLabel}>All-in cost, by when you sell</div>
                <CompareBars
                  label={`All-in cost: ${money(result.total_cost, result.currency)} selling today, ${money(result.if_waited.total_cost, result.currency)} in ${result.if_waited.days} days`}
                  rows={[
                    { label: "Sell today", value: money(result.total_cost, result.currency), amt: result.total_cost, tone: "var(--tone-warn)" },
                    { label: `In ${result.if_waited.days} days`, value: money(result.if_waited.total_cost, result.currency), amt: result.if_waited.total_cost, tone: "var(--accent)" },
                  ]}
                />
                <div style={{ ...TYPE.caption, lineHeight: 1.5 }}>{result.if_waited.basis}</div>
              </div>
            )}

            {(result.shortfall ?? 0) > 0.01 && (
              <Caveat>
                Your purchase history only covers {money(result.sell_value, result.currency)} of
                this — {money(result.shortfall, result.currency)} of the position has no lots on
                file, and is not in the figures above. Import the rest of your
                transactions to complete it.
              </Caveat>
            )}

            {result.basis && <Caveat>{result.basis}</Caveat>}
          </div>
        )}
      </div>
      </Card>
    </div>
  );
}
