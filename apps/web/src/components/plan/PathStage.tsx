"use client";

/**
 * Stage five: what getting there costs.
 *
 * This is the screen the product exists for. Everywhere else has a free
 * equivalent; nowhere shows a person the routes out of a concentrated
 * position with the tax attached to each one.
 *
 * The routes are laid out as columns of equal weight. No card is larger, no
 * border is brighter, nothing is labelled as sensible. The trade is stated
 * once in plain words — pay less tax, stay exposed longer — and then the
 * numbers are left to speak.
 */

import React from "react";
import { getTransitionPath, type TransitionPath, type TransitionRoute } from "@/lib/client";
import { Card, Caveat, ErrorNote, SectionHeading, Stat, money, pct, signedPct } from "./shared";
import { primaryButton } from "./PositionStage";

const SLEEVE_LABELS: Record<string, string> = {
  global_equity: "Global public equity",
  nominal_bonds: "High-quality nominal bonds",
  inflation_linked_bonds: "Inflation-linked bonds",
  gold: "Gold",
  broad_commodities: "Broad commodities",
  cash: "Cash and short sovereigns",
};

export function PathStage({
  planId,
  currency,
  onNext,
}: {
  planId: number;
  currency: string;
  onNext: () => void;
}) {
  const [path, setPath] = React.useState<TransitionPath | null>(null);
  const [error, setError] = React.useState<any>(null);
  const [loading, setLoading] = React.useState(true);

  React.useEffect(() => {
    let cancelled = false;
    setLoading(true);
    getTransitionPath(planId, "1,2,3")
      .then((res) => !cancelled && setPath(res))
      .catch((err) => !cancelled && setError(err))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [planId]);

  if (loading) return <div style={{ color: "var(--muted)", padding: 40 }}>Working out the routes…</div>;
  if (error) return <PathBlocked error={error} />;
  if (!path) return null;

  if (path.already_at_target) {
    return (
      <div style={{ display: "grid", gap: 24 }}>
        <SectionHeading eyebrow="Stage three" title="You are already there" />
        <Card>
          <div style={{ padding: 16, color: "var(--text-2)", fontSize: 14 }}>
            Nothing needs to be sold to reach the target you chose. The tracking stage is
            where this becomes useful — it watches for the drift that would change that.
          </div>
        </Card>
        <div>
          <button type="button" onClick={onNext} style={primaryButton}>
            Set what would change your mind →
          </button>
        </div>
      </div>
    );
  }

  const reduce = path.gap.legs.filter((leg) => leg.delta_value < -1);

  return (
    <div style={{ display: "grid", gap: 28 }}>
      <SectionHeading
        eyebrow="Stage three"
        title="What getting there costs"
        lede="Three routes to the same target. They differ only in how fast you take the tax — and how long you stay holding the thing you decided you were over-exposed to."
      />

      <Card>
        <div style={{ padding: 16, display: "grid", gap: 16 }}>
          <div style={{ fontSize: "0.62rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600 }}>
            The distance
          </div>
          <div style={{ display: "grid", gap: 12 }}>
            {path.gap.legs.map((leg) => (
              <div key={leg.asset_class} style={{ display: "grid", gap: 6 }}>
                <div style={{ display: "flex", justifyContent: "space-between", fontSize: 13.5 }}>
                  <span style={{ color: "var(--text)" }}>{SLEEVE_LABELS[leg.asset_class] ?? leg.asset_class}</span>
                  <span style={{ fontVariantNumeric: "tabular-nums", color: "var(--text-2)" }}>
                    {pct(leg.current_weight)} → {pct(leg.target_weight)}
                    <span
                      style={{
                        marginLeft: 12,
                        color: leg.delta_value < 0 ? "var(--tone-bad)" : "var(--tone-good)",
                      }}
                    >
                      {leg.delta_value < 0 ? "sell " : "buy "}
                      {money(Math.abs(leg.delta_value), currency)}
                    </span>
                  </span>
                </div>
                <div style={{ height: 6, background: "var(--card2)", borderRadius: 3, position: "relative" }}>
                  <div
                    style={{
                      position: "absolute", inset: 0, width: `${leg.target_weight * 100}%`,
                      background: "var(--accent-bg, rgba(26,143,212,0.25))", borderRadius: 3,
                    }}
                  />
                  <div
                    style={{
                      position: "absolute", top: 0, bottom: 0, left: `${leg.current_weight * 100}%`,
                      width: 2, background: "var(--text)",
                    }}
                    title={`Currently ${pct(leg.current_weight)}`}
                  />
                </div>
              </div>
            ))}
          </div>
        </div>
      </Card>

      <div>
        <div style={{ fontSize: "0.62rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600, marginBottom: 12 }}>
          The routes — shown side by side, deliberately unranked
        </div>
        <div
          style={{
            display: "grid",
            gap: 16,
            gridTemplateColumns: `repeat(auto-fit, minmax(240px, 1fr))`,
          }}
        >
          {path.routes.map((route) => (
            <RouteCard key={route.years} route={route} currency={currency} />
          ))}
        </div>
      </div>

      {path.lots_approaching_long_term.length > 0 && (
        <Card>
          <div style={{ padding: 16, display: "grid", gap: 12 }}>
            <div style={{ fontSize: "0.8rem", fontWeight: 600, color: "var(--text)" }}>
              Lots about to change tax treatment
            </div>
            <p style={{ margin: 0, fontSize: "0.78rem", color: "var(--text-2)", lineHeight: 1.6, maxWidth: "62ch" }}>
              These holdings cross into long-term treatment shortly. Selling before or after
              that date changes the rate on the same gain — it is the one place where waiting
              a short time changes the arithmetic materially.
            </p>
            <div style={{ display: "grid", gap: 8 }}>
              {path.lots_approaching_long_term.slice(0, 6).map((lot) => (
                <div
                  key={lot.lot_id}
                  style={{
                    display: "flex", justifyContent: "space-between", gap: 12,
                    fontSize: "0.78rem", padding: "10px 12px",
                    background: "var(--card2)", borderRadius: 8,
                  }}
                >
                  <span style={{ fontWeight: 600 }}>{lot.symbol}</span>
                  <span style={{ color: "var(--text-2)", fontVariantNumeric: "tabular-nums" }}>
                    {money(lot.market_value, currency)} · gain {money(lot.unrealised_gain, currency)}
                  </span>
                  <span style={{ color: "var(--tone-warn)", fontVariantNumeric: "tabular-nums" }}>
                    {lot.days_to_long_term} days
                  </span>
                </div>
              ))}
            </div>
          </div>
        </Card>
      )}

      {path.target_translation && (
        <Card>
          <div style={{ padding: 16, display: "grid", gap: 14 }}>
            <div style={{ fontSize: "0.8rem", fontWeight: 600 }}>
              What you would be buying into
            </div>
            <p style={{ margin: 0, fontSize: "0.78rem", color: "var(--text-2)", lineHeight: 1.6, maxWidth: "66ch" }}>
              The sleeves above are categories, not funds. Which specific fund fills each
              one is a decision about a particular security and stays yours.
            </p>
            <div style={{ display: "grid", gap: 10 }}>
              {path.target_translation.sleeves.map((sleeve) => (
                <div key={sleeve.sleeve} style={{ display: "grid", gap: 3 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", fontSize: 13 }}>
                    <span style={{ fontWeight: 550 }}>{sleeve.label}</span>
                    <span style={{ color: "var(--text-2)", fontVariantNumeric: "tabular-nums" }}>
                      {pct(sleeve.weight, 1)}
                    </span>
                  </div>
                  <div style={{ fontSize: "0.74rem", color: "var(--text-2)", lineHeight: 1.5 }}>
                    {sleeve.held_as}
                  </div>
                  {sleeve.friction && (
                    <div style={{ fontSize: "0.7rem", color: "var(--tone-warn)", lineHeight: 1.5 }}>
                      {sleeve.friction.detail}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>
        </Card>
      )}

      {path.cross_border_flags.length > 0 && (
        <Card>
          <div style={{ padding: 16, display: "grid", gap: 14 }}>
            <div style={{ fontSize: "0.8rem", fontWeight: 600 }}>
              Rules that apply to you specifically
            </div>
            {path.cross_border_flags.map((flag) => (
              <div key={flag.regime} style={{ display: "grid", gap: 4 }}>
                <div style={{ fontSize: "0.74rem", fontWeight: 600, color: "var(--accent)" }}>
                  {flag.applies_to}
                </div>
                <div style={{ fontSize: "0.78rem", color: "var(--text-2)", lineHeight: 1.6, maxWidth: "68ch" }}>
                  {flag.consequence}
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}

      <div style={{ display: "grid", gap: 10 }}>
        {path.measurement_notes.map((note) => (
          <Caveat key={note}>{note}</Caveat>
        ))}
      </div>

      <div>
        <button type="button" onClick={onNext} style={primaryButton}>
          Set what would change your mind →
        </button>
      </div>
    </div>
  );
}

function RouteCard({ route, currency }: { route: TransitionRoute; currency: string }) {
  return (
    <Card>
      <div style={{ padding: 16, display: "grid", gap: 16 }}>
        <div style={{ display: "grid", gap: 4 }}>
          <div style={{ fontSize: "0.9rem", fontWeight: 650, color: "var(--text)" }}>{route.label}</div>
          <div style={{ fontSize: "0.74rem", color: "var(--muted)", lineHeight: 1.5 }}>
            {route.exposure_note}
          </div>
        </div>

        <div style={{ display: "grid", gap: 14 }}>
          <Stat label="Gain realised" value={money(route.total_realised_gain, currency)} />
          <Stat
            label="Estimated tax"
            value={route.total_estimated_tax === null ? "not estimated" : money(route.total_estimated_tax, currency)}
            tone={route.total_estimated_tax === null ? undefined : "warn"}
            hint={route.tax_fully_estimated ? undefined : "some steps could not be estimated"}
          />
        </div>

        <div style={{ borderTop: "1px solid var(--border-soft)", paddingTop: 12, display: "grid", gap: 8 }}>
          {route.steps.map((step) => (
            <div
              key={step.step_index}
              style={{ display: "flex", justifyContent: "space-between", fontSize: "0.74rem", color: "var(--text-2)" }}
            >
              <span>{step.tax_year}</span>
              <span style={{ fontVariantNumeric: "tabular-nums" }}>
                {money(step.proceeds, currency)} sold
                {step.estimated_tax !== null && (
                  <span style={{ color: "var(--muted)" }}> · {money(step.estimated_tax, currency)} tax</span>
                )}
              </span>
            </div>
          ))}
        </div>

        {route.unfilled_amount > 1 && (
          <div style={{ fontSize: "0.7rem", color: "var(--tone-warn)" }}>
            {money(route.unfilled_amount, currency)} could not be filled from known lots.
          </div>
        )}
      </div>
    </Card>
  );
}

/** A refusal with a reason. Each of these is fixable by the user, so the
 *  screen says what to do rather than reporting a failure. */
function PathBlocked({ error }: { error: any }) {
  const detail = error?.detail ?? {};
  const code = detail?.error;

  const guidance: Record<string, { title: string; body: string }> = {
    target_not_set: {
      title: "There is no path yet",
      body: "A route needs a destination. Go back to the target stage and choose one.",
    },
    unclassified_holdings: {
      title: "Some holdings are not classified",
      body:
        "The distance to a target expressed in asset classes cannot be computed while some " +
        "holdings have no class on file. Guessing would turn a bond fund into equity and " +
        "compute the wrong path with full confidence, so it stops here instead.",
    },
    no_lot_history: {
      title: "This needs your purchase history",
      body:
        "A tax-aware route needs the dates and prices you bought at. Import your transaction " +
        "history and the routes follow — without it only the distance above is knowable.",
    },
  };

  const copy = guidance[code] ?? {
    title: "The path could not be computed",
    body: String(detail?.detail ?? error?.message ?? "Something went wrong."),
  };

  return (
    <div style={{ display: "grid", gap: 20 }}>
      <SectionHeading eyebrow="Stage three" title={copy.title} />
      <Card>
        <div style={{ padding: 16, fontSize: "0.84rem", lineHeight: 1.7, color: "var(--text-2)", maxWidth: "66ch" }}>
          {copy.body}
          {Array.isArray(detail?.symbols) && detail.symbols.length > 0 && (
            <div style={{ marginTop: 14, display: "flex", flexWrap: "wrap", gap: 6 }}>
              {detail.symbols.map((symbol: string) => (
                <span
                  key={symbol}
                  style={{
                    fontSize: "0.7rem", padding: "4px 8px", borderRadius: 6,
                    background: "var(--card2)", border: "1px solid var(--border)",
                  }}
                >
                  {symbol}
                </span>
              ))}
            </div>
          )}
        </div>
      </Card>
    </div>
  );
}
