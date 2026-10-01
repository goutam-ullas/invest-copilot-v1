"use client";

/**
 * Stage five: what getting there costs.
 *
 * This is the screen the product exists for. Everywhere else has a free
 * equivalent; nowhere shows a person the routes out of a concentrated
 * position with the tax attached to each one.
 *
 * The routes are laid out as columns of equal weight. No card is larger, no
 * border is brighter, nothing is labelled as sensible. The trade is described
 * from the computed route economics, because staged execution is not always
 * the lower-tax route once lots, rates and repeated trading costs are counted.
 */

import React from "react";
import { getTransitionPath, type TransitionPath, type TransitionRoute } from "@/lib/client";
import { Card, Caveat, ErrorNote, SectionHeading, Stat, money, pct, signedPct } from "./shared";
import { primaryButton } from "./shared";
import { trackEvent } from "@/providers/PostHogProvider";
import { TAX_PATH_REVIEW } from "@/lib/taxReviewStatus";

const SLEEVE_LABELS: Record<string, string> = {
  global_equity: "Global public equity",
  nominal_bonds: "High-quality nominal bonds",
  inflation_linked_bonds: "Inflation-linked bonds",
  gold: "Gold",
  broad_commodities: "Broad commodities",
  cash: "Cash and short sovereigns",
};

type RouteNarrative = { lede: string; note: string | null };

export type RouteChoice = {
  id: string;
  kind: "sale" | "contribution" | "hold";
  years: number;
  label: string;
  totalCost: number | null;
  estimatedTax: number | null;
  transactionCost: number;
  exposureNote: string;
  requiredContribution?: number | null;
  monthlyContribution?: number | null;
  selectedAt: string;
};

function routeExplicitCost(route: TransitionRoute): number | null {
  const cost = route.total_cost_of_route ?? route.total_estimated_tax;
  return typeof cost === "number" && Number.isFinite(cost) ? cost : null;
}

function routeLabel(route: TransitionRoute): string {
  if (route.years <= 1) return "all at once";
  return `${route.years}-year route`;
}

export function contributionRouteMath(
  gap: Pick<TransitionPath["gap"], "total_value" | "name_reductions" | "position_targets">,
  monthlyContribution: number,
): { requiredContribution: number | null; months: number | null } {
  const namedLegs = gap.name_reductions ?? [];
  const currentNamedValue = namedLegs.reduce((sum, leg) => sum + Number(leg.current_value ?? 0), 0);
  const targetNamedWeight = Object.values(gap.position_targets ?? {}).reduce((sum, weight) => sum + Number(weight || 0), 0);
  const requiredContribution = currentNamedValue > 0 && targetNamedWeight > 0
    ? Math.max(0, currentNamedValue / targetNamedWeight - gap.total_value)
    : null;
  return {
    requiredContribution,
    months: requiredContribution != null && monthlyContribution > 0
      ? Math.ceil(requiredContribution / monthlyContribution)
      : null,
  };
}

export function routeNarrativeFor(path: Pick<TransitionPath, "routes">, currency = "USD"): RouteNarrative {
  const priced = path.routes
    .map((route) => ({ route, cost: routeExplicitCost(route) }))
    .filter((entry): entry is { route: TransitionRoute; cost: number } => entry.cost != null);
  const immediate = priced.find((entry) => entry.route.years === 1) ?? priced[0] ?? null;

  if (priced.length < 2 || !immediate) {
    return {
      lede: "The sale routes differ in how quickly exposure comes down, when gains are realised, and how many trades it takes. Keeping the position or redirecting new money remain available below.",
      note: null,
    };
  }

  const cheapest = priced.reduce((best, entry) => (entry.cost < best.cost ? entry : best), priced[0]);
  const costs = priced.map((entry) => entry.cost);
  const lowCost = Math.min(...costs);
  const highCost = Math.max(...costs);
  const effectivelyTied = highCost - lowCost < Math.max(25, Math.abs(immediate.cost) * 0.01);

  if (effectivelyTied) {
    return {
      lede: "The sale routes have similar estimated explicit costs; the main difference is how long concentration remains above the rule. You can also keep and watch or redirect new money.",
      note: "When cost is roughly tied, read the route by exposure time and execution risk rather than by a tax-savings story.",
    };
  }

  if (cheapest.route.years <= immediate.route.years) {
    const nextHigher = priced
      .filter((entry) => entry.route.years > immediate.route.years)
      .sort((a, b) => a.cost - b.cost)[0];
    const comparison = nextHigher
      ? ` ${routeLabel(nextHigher.route)} estimates ${money(nextHigher.cost, currency)} versus ${money(immediate.cost, currency)} all at once.`
      : "";
    return {
      lede: "Among the sale routes, the fastest route is also the lowest explicit cost under today's lot and tax assumptions; staging mainly buys time, not savings.",
      note: `Staging is not automatically a tax saver here.${comparison} It leaves concentration above target longer and can cost more when later lots, tax rates or repeated trading costs dominate.`,
    };
  }

  return {
    lede: "Among the sale routes, staging lowers estimated explicit cost but leaves concentration above target longer.",
    note: `The cheapest route is ${routeLabel(cheapest.route)} at ${money(cheapest.cost, currency)}, versus ${money(immediate.cost, currency)} all at once. The gap is the price of time, taxes and exposure.`,
  };
}

function isGenericRouteTradeoffNote(note: string): boolean {
  return note.toLowerCase().includes("paying less tax and reaching your target sooner");
}

function routeChoiceFor(route: TransitionRoute): RouteChoice {
  return {
    id: `sale:${route.years}`,
    kind: "sale",
    years: route.years,
    label: route.label,
    totalCost: route.total_cost_of_route ?? null,
    estimatedTax: route.total_estimated_tax ?? null,
    transactionCost: route.total_transaction_cost,
    exposureNote: route.exposure_note,
    selectedAt: new Date().toISOString(),
  };
}

function RouteDecisionSummary({ path, currency }: { path: TransitionPath; currency: string }) {
  const priced = path.routes
    .map((route) => ({ route, cost: routeExplicitCost(route) }))
    .filter((entry): entry is { route: TransitionRoute; cost: number } => entry.cost != null)
    .sort((a, b) => a.cost - b.cost);
  const cheapest = priced[0] ?? null;
  const fastest = priced.find((entry) => entry.route.years <= 1) ?? priced[0] ?? null;
  const hasLotDate = path.lots_approaching_long_term.length > 0;
  const hasWash = Boolean(
    path.wash_sales?.applies &&
    ((path.wash_sales.already_disallowed?.length ?? 0) > 0 || (path.wash_sales.losses_to_protect?.length ?? 0) > 0)
  );
  const rules = path.cross_border_flags.filter((flag) => flag.applied !== false);
  const missingCurrencyLots = path.currency.excluded_lots.length;
  const lead =
    cheapest && fastest && cheapest.route.years !== fastest.route.years
      ? `${routeLabel(cheapest.route)} is lowest explicit cost, but ${routeLabel(fastest.route)} reduces exposure fastest.`
      : cheapest
        ? `${routeLabel(cheapest.route)} is the lowest explicit-cost route under the current lot assumptions.`
        : "The route is priced, but some explicit costs could not be estimated from the available data.";

  const facts = [
    cheapest ? { label: "Lowest cost", value: `${routeLabel(cheapest.route)} · ${money(cheapest.cost, currency)}` } : null,
    fastest ? { label: "Fastest de-risking", value: routeLabel(fastest.route) } : null,
    hasLotDate ? { label: "Tax-date cliff", value: `${path.lots_approaching_long_term.length} lot${path.lots_approaching_long_term.length === 1 ? "" : "s"}` } : null,
    hasWash ? { label: "Loss guard", value: path.wash_sales.rule ?? "wash-sale window" } : null,
    rules.length > 0 ? { label: "Personal rules", value: `${rules.length} applies` } : null,
    missingCurrencyLots > 0 ? { label: "Missing FX lots", value: String(missingCurrencyLots) } : null,
  ].filter(Boolean) as { label: string; value: string }[];

  return (
    <Card>
      <div style={{ padding: 16, display: "grid", gap: 14 }}>
        <div style={{ display: "grid", gap: 4 }}>
          <div style={{ fontSize: "0.62rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600 }}>
            Binding trade-off
          </div>
          <div style={{ fontSize: "0.92rem", fontWeight: 680, color: "var(--text)", lineHeight: 1.45 }}>
            {lead}
          </div>
        </div>
        {facts.length > 0 && (
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            {facts.map((fact) => (
              <span key={fact.label} style={{ display: "inline-flex", gap: 6, alignItems: "baseline", border: "1px solid var(--border)", borderRadius: 999, padding: "5px 9px", fontSize: "0.72rem", color: "var(--text-2)", background: "var(--card2)" }}>
                <span>{fact.label}</span>
                <b style={{ color: "var(--text)", fontVariantNumeric: "tabular-nums" }}>{fact.value}</b>
              </span>
            ))}
          </div>
        )}
        <div style={{ fontSize: "0.76rem", color: "var(--text-2)", lineHeight: 1.55, maxWidth: "72ch" }}>
          The decision record should explain why this trade-off is acceptable and which fact should reopen it in Monitor.
        </div>
      </div>
    </Card>
  );
}

export function PathStage({
  planId,
  currency,
  onNext,
  onBackToPolicy,
  onPathLoaded,
  selectedRouteId,
  onRouteSelected,
}: {
  planId: number;
  currency: string;
  onNext: () => void;
  onBackToPolicy?: () => void;
  onPathLoaded?: (path: TransitionPath) => void;
  selectedRouteId?: string | null;
  onRouteSelected?: (choice: RouteChoice) => void;
}) {
  const [path, setPath] = React.useState<TransitionPath | null>(null);
  const [error, setError] = React.useState<any>(null);
  const [loading, setLoading] = React.useState(true);
  const [monthlyContribution, setMonthlyContribution] = React.useState(2000);

  React.useEffect(() => {
    let cancelled = false;
    setLoading(true);
    getTransitionPath(planId, "1,2,3")
      .then((res) => {
        if (cancelled) return;
        setPath(res);
        onPathLoaded?.(res);
        trackEvent("route_priced", {
          plan_id: planId,
          route_count: res.routes.length,
          already_at_target: res.already_at_target,
          has_position_target: Object.keys(res.gap?.position_targets ?? {}).length > 0,
        });
      })
      .catch((err) => !cancelled && setError(err))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [onPathLoaded, planId]);

  if (loading) return <div style={{ color: "var(--muted)", padding: 40 }}>Working out the routes…</div>;
  if (error) return <PathBlocked error={error} />;
  if (!path) return null;

  if (path.already_at_target) {
    return (
      <div style={{ display: "grid", gap: 24 }}>
        <SectionHeading
          title="No transition under this target"
          lede="The target you recorded matches the current priced book closely enough that no sale is needed."
        />
        <Card>
          <div style={{ padding: 16, display: "grid", gap: 12, color: "var(--text-2)", fontSize: 14, lineHeight: 1.65 }}>
            <div>
              If your real concern is one holding, adjust that position target. Use a
              single-company limit only when the same ceiling should apply to every
              company in the portfolio.
            </div>
            <div>
              If this is intentionally a hold decision, continue to Save & watch and
              record the drift or thesis conditions that would bring you back.
            </div>
          </div>
        </Card>
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          {onBackToPolicy && (
            <button type="button" onClick={onBackToPolicy} style={{ ...primaryButton, background: "transparent", color: "var(--accent)", border: "1px solid var(--border)" }}>
              Adjust target →
            </button>
          )}
          <button type="button" onClick={onNext} style={primaryButton}>
            Save decision →
          </button>
        </div>
      </div>
    );
  }

  const routeNarrative = routeNarrativeFor(path, currency);
  const hasNamedPositionTarget = Object.keys(path.gap.position_targets ?? {}).length > 0;
  const { requiredContribution, months: contributionMonths } = contributionRouteMath(path.gap, monthlyContribution);
  const contributionChoice: RouteChoice | null = requiredContribution != null && requiredContribution > 1
    ? {
        id: "contribution:redirect",
        kind: "contribution",
        years: contributionMonths != null ? Math.max(1, Math.ceil(contributionMonths / 12)) : 0,
        label: "Redirect new money",
        totalCost: 0,
        estimatedTax: 0,
        transactionCost: 0,
        requiredContribution,
        monthlyContribution,
        exposureNote: `${money(requiredContribution, currency)} of new capital outside the selected exposure would dilute it to the target in about ${contributionMonths ?? "an unknown number of"} months, assuming unchanged prices and no withdrawals.`,
        selectedAt: new Date().toISOString(),
      }
    : null;
  const holdChoice: RouteChoice = {
    id: "hold:watch",
    kind: "hold",
    years: 0,
    label: "Keep current exposure",
    totalCost: 0,
    estimatedTax: 0,
    transactionCost: 0,
    exposureNote: "Make no trade now, retain the current exposure, and save a review date plus the evidence that should reopen the decision.",
    selectedAt: new Date().toISOString(),
  };

  return (
    <div style={{ display: "grid", gap: 28 }}>
      <SectionHeading
        lede={routeNarrative.lede}
      />
      <RouteDecisionSummary path={path} currency={currency} />

      <div role="note" style={{ border: "1px solid var(--tone-warn-border, var(--border))", borderRadius: 8, background: "var(--tone-warn-bg, var(--card2))", padding: "11px 13px", display: "grid", gap: 4, maxWidth: "78ch" }}>
        <strong style={{ fontSize: "0.78rem", color: "var(--text)" }}>{TAX_PATH_REVIEW.label}</strong>
        <span style={{ fontSize: "0.75rem", color: "var(--text-2)", lineHeight: 1.5 }}>{TAX_PATH_REVIEW.shortDisclosure} {TAX_PATH_REVIEW.actionDisclosure}</span>
      </div>

      <Card>
        <div style={{ padding: 16, display: "grid", gap: 16 }}>
          <div style={{ fontSize: "0.62rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600 }}>
            The distance
          </div>
          {path.gap.name_reductions && path.gap.name_reductions.length > 0 && (
            <div style={{ fontSize: "0.8rem", color: "var(--muted)", lineHeight: 1.5 }}>
              {hasNamedPositionTarget
                ? `${path.gap.name_reductions.length === 1 ? "The selected holding moves" : "The selected holdings move"} to the exact position target. The offsetting sleeve row shows where those proceeds remain inside the preserved portfolio mix.`
                : `${path.gap.name_reductions.length === 1 ? "One name is" : `${path.gap.name_reductions.length} names are`} above the ${pct(path.gap.single_name_limit ?? 0, 0)} portfolio-wide limit; they come down to it first.`}
            </div>
          )}
          <div style={{ display: "grid", gap: 12 }}>
            {[...(path.gap.name_reductions ?? []), ...path.gap.legs].map((leg) => (
              <div key={leg.asset_class} style={{ display: "grid", gap: 6 }}>
                <div style={{ display: "flex", justifyContent: "space-between", fontSize: 13.5 }}>
                  <span style={{ color: "var(--text)" }}>
                    {leg.label ?? (
                      hasNamedPositionTarget && leg.delta_value > 0
                        ? `Remaining ${String(SLEEVE_LABELS[leg.asset_class] ?? leg.asset_class).toLowerCase()} sleeve`
                        : SLEEVE_LABELS[leg.asset_class] ?? leg.asset_class
                    )}
                  </span>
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
          Available paths — shown side by side, deliberately unranked
        </div>
        <div
          style={{
            display: "grid",
            gap: 16,
            gridTemplateColumns: `repeat(auto-fit, minmax(240px, 1fr))`,
          }}
        >
          <HoldRouteCard
            choice={holdChoice}
            selected={selectedRouteId === holdChoice.id}
            onSelect={() => {
              trackEvent("route_selected", { plan_id: planId, kind: holdChoice.kind });
              onRouteSelected?.({ ...holdChoice, selectedAt: new Date().toISOString() });
            }}
          />
          {contributionChoice && (
            <ContributionRouteCard
              choice={contributionChoice}
              currency={currency}
              months={contributionMonths}
              monthlyContribution={monthlyContribution}
              onMonthlyContribution={setMonthlyContribution}
              selected={selectedRouteId === contributionChoice.id}
              onSelect={() => {
                trackEvent("route_selected", { plan_id: planId, kind: contributionChoice.kind, required_contribution: requiredContribution, months: contributionMonths });
                onRouteSelected?.({ ...contributionChoice, selectedAt: new Date().toISOString() });
              }}
            />
          )}
          {path.routes.map((route) => (
            <RouteCard
              key={route.years}
              route={route}
              currency={currency}
              selected={selectedRouteId === `sale:${route.years}`}
              onSelect={() => {
                const choice = routeChoiceFor(route);
                trackEvent("route_selected", {
                  plan_id: planId,
                  years: choice.years,
                  total_cost: choice.totalCost,
                  estimated_tax: choice.estimatedTax,
                });
                onRouteSelected?.(choice);
              }}
            />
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

      <WashSaleCard wash={path.wash_sales} currency={currency} />

      {(path.currency.note || path.currency.excluded_note) && (
        <Card>
          <div style={{ padding: 16, display: "grid", gap: 10 }}>
            <div style={{ fontSize: "0.8rem", fontWeight: 600 }}>
              Everything here is in {path.currency.tax_currency}
            </div>
            {path.currency.note && (
              <p style={{ margin: 0, fontSize: "0.78rem", color: "var(--text-2)", lineHeight: 1.6, maxWidth: "66ch" }}>
                {path.currency.note}
                {path.currency.converted.length > 0 && (
                  <> Converted from {path.currency.converted.join(", ")}.</>
                )}
              </p>
            )}
            {path.currency.excluded_note && (
              <p style={{ margin: 0, fontSize: "0.76rem", color: "var(--tone-warn)", lineHeight: 1.6, maxWidth: "66ch" }}>
                {path.currency.excluded_note}
              </p>
            )}
            {path.currency.excluded_lots.length > 0 && (
              <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                {path.currency.excluded_lots.slice(0, 8).map((lot) => (
                  <span
                    key={lot.lot_id}
                    style={{
                      fontSize: "0.7rem", padding: "4px 8px", borderRadius: 6,
                      background: "var(--card2)", border: "1px solid var(--border)",
                      fontVariantNumeric: "tabular-nums",
                    }}
                  >
                    {lot.symbol} · {lot.native_currency ?? "unknown currency"} · {lot.acquired ?? "no date"}
                  </span>
                ))}
              </div>
            )}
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
                {flag.how && (
                  <div style={{ fontSize: "0.74rem", color: "var(--tone-good)", lineHeight: 1.6, maxWidth: "68ch" }}>
                    {flag.how}
                  </div>
                )}
                {flag.not_applied && (
                  <div style={{ fontSize: "0.74rem", color: "var(--tone-warn)", lineHeight: 1.6, maxWidth: "68ch" }}>
                    {flag.not_applied}
                  </div>
                )}
              </div>
            ))}
          </div>
        </Card>
      )}

      <div style={{ display: "grid", gap: 10 }}>
        {routeNarrative.note && <Caveat>{routeNarrative.note}</Caveat>}
        {path.measurement_notes.filter((note) => !isGenericRouteTradeoffNote(note)).map((note) => (
          <Caveat key={note}>{note}</Caveat>
        ))}
        <Caveat>{path.cost_assumption.note}</Caveat>
        <Caveat>{path.cost_assumption.excluded}</Caveat>
      </div>

      <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
        <button
          type="button"
          onClick={onNext}
          disabled={!selectedRouteId}
          style={{ ...primaryButton, opacity: selectedRouteId ? 1 : 0.5, cursor: selectedRouteId ? "pointer" : "not-allowed" }}
        >
          {selectedRouteId ? "Save decision →" : "Choose a route first"}
        </button>
        {!selectedRouteId && (
          <span style={{ fontSize: "0.76rem", color: "var(--text-2)", lineHeight: 1.5 }}>
            Pick the route you would accept so the decision record captures the actual trade-off.
          </span>
        )}
      </div>
    </div>
  );
}

/** The 30-day repurchase rule, in the two states it can be in.
 *
 *  A loss that is already disallowed is a fact about something that happened,
 *  so it is stated plainly and in full. A loss that could still be disallowed
 *  depends on what the person does next, so it is stated as a constraint the
 *  route creates rather than as a problem it has — the difference matters,
 *  because the second one is still theirs to avoid.
 */
function WashSaleCard({
  wash,
  currency,
}: {
  wash: TransitionPath["wash_sales"];
  currency: string;
}) {
  if (!wash?.applies) return null;
  const disallowed = wash.already_disallowed ?? [];
  const atRisk = wash.losses_to_protect ?? [];
  if (disallowed.length === 0 && atRisk.length === 0) return null;

  return (
    <Card>
      <div style={{ padding: 16, display: "grid", gap: 14 }}>
        <div style={{ fontSize: "0.8rem", fontWeight: 600, color: "var(--text)" }}>
          Losses in this route, and what would cancel them
        </div>

        {disallowed.length > 0 && (
          <div style={{ display: "grid", gap: 10 }}>
            {disallowed.map((entry) => (
              <div
                key={entry.symbol}
                style={{
                  display: "grid", gap: 6, padding: "12px 14px", borderRadius: 8,
                  background: "var(--tone-warn-bg)",
                  border: "1px solid var(--tone-warn-border)",
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", gap: 12, fontSize: "0.8rem" }}>
                  <span style={{ fontWeight: 650 }}>{entry.symbol}</span>
                  <span style={{ fontVariantNumeric: "tabular-nums", color: "var(--tone-warn)" }}>
                    {money(entry.loss_at_stake, currency)} at stake
                  </span>
                </div>
                <div style={{ fontSize: "0.76rem", color: "var(--text-2)", lineHeight: 1.6, maxWidth: "66ch" }}>
                  {entry.consequence}
                </div>
                <div style={{ fontSize: "0.72rem", color: "var(--muted)", fontVariantNumeric: "tabular-nums" }}>
                  Bought {entry.purchases_in_window.map((b) => b.trade_date).join(", ")}
                  {wash.window_days ? ` · clear ${wash.window_days} days after ${entry.earliest_clean_sale_date}` : null}
                </div>
              </div>
            ))}
          </div>
        )}

        {atRisk.length > 0 && (
          <div style={{ display: "grid", gap: 6 }}>
            <div style={{ fontSize: "0.74rem", color: "var(--text-2)" }}>
              Losses this route depends on, which you would need to protect:
            </div>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
              {atRisk.slice(0, 10).map((entry) => (
                <span
                  key={`${entry.symbol}-${entry.tax_year}`}
                  style={{
                    fontSize: "0.7rem", padding: "4px 8px", borderRadius: 6,
                    background: "var(--card2)", border: "1px solid var(--border)",
                    fontVariantNumeric: "tabular-nums",
                  }}
                >
                  {entry.symbol} · {money(entry.loss_at_stake, currency)} · {entry.tax_year}
                </span>
              ))}
            </div>
          </div>
        )}

        {wash.constraint && (
          <p style={{ margin: 0, fontSize: "0.78rem", color: "var(--text-2)", lineHeight: 1.6, maxWidth: "68ch" }}>
            {wash.constraint}
          </p>
        )}
        {wash.not_checked && <Caveat>{wash.not_checked}</Caveat>}
      </div>
    </Card>
  );
}

function ContributionRouteCard({
  choice,
  currency,
  months,
  monthlyContribution,
  onMonthlyContribution,
  selected,
  onSelect,
}: {
  choice: RouteChoice;
  currency: string;
  months: number | null;
  monthlyContribution: number;
  onMonthlyContribution: (value: number) => void;
  selected: boolean;
  onSelect: () => void;
}) {
  return (
    <Card style={{ borderColor: selected ? "var(--accent-border, var(--accent))" : undefined, background: selected ? "var(--accent-bg, rgba(26,143,212,0.09))" : undefined }}>
      <div style={{ padding: 16, display: "grid", gap: 16 }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, flexWrap: "wrap" }}>
          <div>
            <div style={{ fontSize: "0.9rem", fontWeight: 650, color: "var(--text)" }}>Redirect new money</div>
            <div style={{ marginTop: 4, fontSize: "0.74rem", color: "var(--muted)", lineHeight: 1.5 }}>Reach the same percentage target without selling, if future contributions go outside the selected exposure.</div>
          </div>
          <button type="button" onClick={onSelect} data-selected-route={selected ? "true" : "false"} style={{ appearance: "none", border: `1px solid ${selected ? "var(--accent)" : "var(--border)"}`, background: selected ? "var(--accent)" : "transparent", color: selected ? "#fff" : "var(--accent-text)", borderRadius: 7, padding: "5px 9px", fontSize: "0.7rem", fontWeight: 700, cursor: "pointer" }}>
            {selected ? "Selected" : "Use contribution route"}
          </button>
        </div>
        <div style={{ display: "grid", gap: 12 }}>
          <Stat label="New capital required" value={money(choice.requiredContribution ?? null, currency)} />
          <Stat label="Estimated sale tax" value={money(0, currency)} hint="No sale is modeled on this route" />
          <label style={{ display: "grid", gap: 5, fontSize: "0.74rem", color: "var(--text-2)" }}>
            Monthly new money
            <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
              <span>{currency}</span>
              <input type="number" min={1} step={100} value={monthlyContribution} onChange={(event) => onMonthlyContribution(Math.max(1, Number(event.target.value) || 1))} style={{ width: 110, border: "1px solid var(--border)", borderRadius: 6, background: "var(--input-bg, var(--card2))", color: "var(--text)", padding: "5px 7px", font: "inherit", fontVariantNumeric: "tabular-nums" }} />
            </span>
          </label>
          <Stat label="Time to target" value={months == null ? "Set a monthly amount" : `${months} month${months === 1 ? "" : "s"}`} hint="Assumes prices, distributions, and withdrawals do not change" />
        </div>
        <div style={{ borderTop: "1px solid var(--border-soft)", paddingTop: 10, color: "var(--text-2)", fontSize: "0.72rem", lineHeight: 1.5 }}>
          This route delays de-risking and requires the new money to avoid the selected names and equivalent exposure. Recheck the estimate as prices and contributions change.
        </div>
      </div>
    </Card>
  );
}

function HoldRouteCard({ choice, selected, onSelect }: { choice: RouteChoice; selected: boolean; onSelect: () => void }) {
  return (
    <Card style={{ borderColor: selected ? "var(--accent-border, var(--accent))" : undefined, background: selected ? "var(--accent-bg, rgba(26,143,212,0.09))" : undefined }}>
      <div style={{ padding: 16, display: "grid", gap: 14 }}>
        <div style={{ display: "flex", justifyContent: "space-between", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
          <div style={{ fontSize: "0.9rem", fontWeight: 650, color: "var(--text)" }}>{choice.label}</div>
          <button type="button" onClick={onSelect} data-selected-route={selected ? "true" : "false"} style={{ appearance: "none", border: `1px solid ${selected ? "var(--accent)" : "var(--border)"}`, background: selected ? "var(--accent)" : "transparent", color: selected ? "#fff" : "var(--accent-text)", borderRadius: 7, padding: "5px 9px", fontSize: "0.7rem", fontWeight: 700, cursor: "pointer" }}>
            {selected ? "Selected" : "Keep and watch"}
          </button>
        </div>
        <div style={{ fontSize: "0.74rem", color: "var(--text-2)", lineHeight: 1.55 }}>{choice.exposureNote}</div>
        <div style={{ display: "grid", gap: 12 }}>
          <Stat label="Sale proceeds" value="None" />
          <Stat label="Estimated sale tax" value="None" />
          <Stat label="Exposure reduction" value="None yet" hint="The saved review conditions become the control" />
        </div>
      </div>
    </Card>
  );
}


function RouteCard({
  route,
  currency,
  selected,
  onSelect,
}: {
  route: TransitionRoute;
  currency: string;
  selected?: boolean;
  onSelect?: () => void;
}) {
  return (
    <Card
      style={{
        borderColor: selected ? "var(--accent-border, var(--accent))" : undefined,
        background: selected ? "var(--accent-bg, rgba(26,143,212,0.09))" : undefined,
      }}
    >
      <div style={{ padding: 16, display: "grid", gap: 16 }}>
        <div style={{ display: "grid", gap: 4 }}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, flexWrap: "wrap" }}>
            <div style={{ fontSize: "0.9rem", fontWeight: 650, color: "var(--text)" }}>{route.label}</div>
            <button
              type="button"
              onClick={onSelect}
              data-selected-route={selected ? "true" : "false"}
              style={{
                appearance: "none",
                border: `1px solid ${selected ? "var(--accent)" : "var(--border)"}`,
                background: selected ? "var(--accent)" : "transparent",
                color: selected ? "#fff" : "var(--accent-text)",
                borderRadius: 999,
                padding: "4px 9px",
                fontSize: "0.7rem",
                fontWeight: 700,
                cursor: "pointer",
              }}
            >
              {selected ? "Selected" : "Use this route"}
            </button>
          </div>
          <div style={{ fontSize: "0.74rem", color: "var(--muted)", lineHeight: 1.5 }}>
            {route.exposure_note}
          </div>
          {route.cost_basis_method === "section_104_pool" && (
            <div style={{ fontSize: "0.7rem", color: "var(--muted)", lineHeight: 1.5 }}>
              Costs pooled per security under Section 104.
            </div>
          )}
        </div>

        <div style={{ display: "grid", gap: 14 }}>
          <Stat label="Gain realised" value={money(route.total_realised_gain, currency)} />
          <Stat
            label="Estimated tax"
            value={route.total_estimated_tax === null ? "not estimated" : money(route.total_estimated_tax, currency)}
            tone={route.total_estimated_tax === null ? undefined : "warn"}
            hint={route.tax_fully_estimated ? undefined : "some steps could not be estimated"}
          />
          <Stat
            label="Trading cost"
            value={money(route.total_transaction_cost, currency)}
            hint={`assumed ${route.cost_bps}bps per trade, paid once per step`}
          />
          {route.total_cost_of_route !== null && (
            <Stat
              label="Tax and trading together"
              value={money(route.total_cost_of_route, currency)}
              tone="warn"
            />
          )}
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
                {step.transaction_cost > 0 && (
                  <span style={{ color: "var(--muted)" }}> · {money(step.transaction_cost, currency)} cost</span>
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
      <SectionHeading title={copy.title} />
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
