"use client";

/**
 * Stage two: the investment policy statement.
 *
 * The rebalancing path expires — it is this quarter's execution against
 * today's lots at today's prices. The policy does not: what you hold, why,
 * what would take you out of it, and how you rebalance when it drifts. It is
 * the document worth re-reading in two years, or handing to someone who has
 * to decide on your behalf.
 *
 * Every field is authored by the user. The lab supplied evidence and checked
 * arithmetic; nothing here proposes a mix, a band or a cadence. That is why a
 * policy statement is the right final artifact for this product — one written
 * *by* an adviser *for* a client is advice, and one a person writes for
 * themselves with the numbers checked is a record.
 *
 * Versions are kept rather than overwritten, so a policy that changed in March
 * and again in September shows both.
 */

import React from "react";
import {
  commitIps,
  getIps,
  getPositionSeed,
  setTransitionTarget,
  type IpsVersion,
  type PositionSeed,
  type TransitionPath,
  type TransitionPlan,
  type TrueConcentration,
} from "@/lib/client";
import { TYPE, SPACE } from "@/components/ds/tokens";
import type { TaxCostSignal } from "./PlanAdaptiveGuide";
import type { RouteChoice } from "./PathStage";
import type { PlanDecisionImpact } from "./PlanDecisionImpact";
import { PolicyDocument } from "./PolicyDocument";
import { Card, Caveat, ErrorNote, SectionHeading, money, pct } from "./shared";
import { primaryButton } from "./shared";
import { trackEvent } from "@/providers/PostHogProvider";

const CADENCES: [string, string][] = [
  ["quarterly", "Every quarter"],
  ["semiannual", "Twice a year"],
  ["annual", "Once a year"],
  ["on_drift_only", "Only when it drifts"],
];

const REVISIT_SUGGESTIONS = [
  "My income stops depending on the same companies my savings do.",
  "I need this money sooner than I planned.",
  "The reason I wrote above stops being true.",
  "A holding grows past a share I am comfortable with.",
];

const ROUTE_INPUT_RATIONALE = "Target selected for route pricing.";

export function PolicyStage({
  plan,
  pendingMix,
  mode = "final",
  onSaved,
  onNext,
  onBuild,
  onPolicySaved,
  concentration,
  taxCost,
  route,
  routeChoice,
  decisionImpact,
}: {
  plan: TransitionPlan;
  pendingMix?: { weights: Record<string, number>; label?: string } | null;
  mode?: "target" | "final";
  onSaved: (plan: TransitionPlan) => void;
  onNext?: () => void;
  onBuild?: () => void;
  onPolicySaved?: () => void;
  concentration?: TrueConcentration | null;
  taxCost?: TaxCostSignal | null;
  route?: TransitionPath | null;
  routeChoice?: RouteChoice | null;
  decisionImpact?: PlanDecisionImpact | null;
}) {
  const [rationale, setRationale] = React.useState(
    plan.rationale?.trim() === ROUTE_INPUT_RATIONALE ? "" : plan.rationale ?? "",
  );
  const [drift, setDrift] = React.useState(5);
  // No single company above this share of the portfolio (register item 34).
  // The headline's "make this my limit" writes the pending value; the policy
  // on record wins once it loads.
  const [nameLimit, setNameLimit] = React.useState<number | null>(() => {
    try { const v = sessionStorage.getItem("dawo_pending_name_limit"); return v ? Number(v) : null; } catch { return null; }
  });
  const [cadence, setCadence] = React.useState("annual");
  const [revisit, setRevisit] = React.useState<string[]>([]);
  const [draftLine, setDraftLine] = React.useState("");
  const [ips, setIps] = React.useState<{ current: IpsVersion; history: IpsVersion[]; note: string } | null>(null);
  const [currentMix, setCurrentMix] = React.useState<PositionSeed | null>(null);
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState<any>(null);

  React.useEffect(() => {
    let cancelled = false;
    getIps(plan.id)
      .then((res) => {
        if (cancelled || !res) return;
        setIps(res);
        setRationale(res.current.rationale?.trim() === ROUTE_INPUT_RATIONALE ? "" : res.current.rationale);
        setDrift(res.current.drift_band_pct ?? 5);
        if (res.current.single_name_limit_pct != null) setNameLimit(Number(res.current.single_name_limit_pct));
        setCadence(res.current.review_cadence);
        setRevisit(res.current.revisit ?? []);
      })
      .catch(() => undefined);
    return () => { cancelled = true; };
  }, [plan.id]);

  React.useEffect(() => {
    if (mode !== "target" || nameLimit == null || plan.target?.weights) return;
    let cancelled = false;
    getPositionSeed(plan.account_id)
      .then((seed) => {
        if (!cancelled && seed?.ok) setCurrentMix(seed);
      })
      .catch(() => undefined);
    return () => { cancelled = true; };
  }, [mode, nameLimit, plan.account_id, plan.target?.weights]);

  const target = plan.target;
  const hasTarget = Boolean(target?.weights || pendingMix?.weights);
  const tooShort = rationale.trim().length < 12 || rationale.trim() === ROUTE_INPUT_RATIONALE;
  const needsRevisit = revisit.length === 0;
  const needsRouteChoice = mode === "final" && hasTarget && !routeChoice && route?.already_at_target !== true;
  const cannotRecord = tooShort || needsRevisit || needsRouteChoice || saving;
  const weights = pendingMix?.weights ?? target?.weights ?? {};
  const hasDecisionRecord = Boolean(
    ips?.current?.revisit?.length &&
    ips.current.rationale.trim() !== ROUTE_INPUT_RATIONALE
  );

  const targetPayload = React.useCallback(() => {
    if (pendingMix?.weights) {
      const positionTargets = decisionImpact?.symbol && decisionImpact.targetSelected && decisionImpact.targetWeight != null
        ? { [decisionImpact.symbol]: decisionImpact.targetWeight }
        : undefined;
      return {
        weights: pendingMix.weights,
        position_targets: positionTargets,
        label: pendingMix.label ?? "My mix",
      };
    }
    if (target?.risk_point) return { risk_point: target.risk_point, position_targets: target.position_targets };
    if (target?.weights) return { weights: target.weights, position_targets: target.position_targets, label: target.name ?? "My mix" };
    return null;
  }, [decisionImpact?.symbol, decisionImpact?.targetSelected, decisionImpact?.targetWeight, pendingMix?.label, pendingMix?.weights, target?.name, target?.position_targets, target?.risk_point, target?.weights]);

  const routeInputRationale = React.useCallback(() => (
    rationale.trim() || plan.rationale?.trim() || ROUTE_INPUT_RATIONALE
  ), [plan.rationale, rationale]);

  const decisionEvidence = React.useCallback(() => {
    const evidence: Record<string, any> = {
      source: "plan_page",
      captured_at: new Date().toISOString(),
    };
    if (decisionImpact) {
      evidence.live_decision_impact = {
        symbol: decisionImpact.symbol,
        current_weight: decisionImpact.currentWeight,
        target_weight: decisionImpact.targetWeight,
        change_weight: decisionImpact.changeWeight,
        moved_weight: decisionImpact.movedWeight,
        add_weight: decisionImpact.addWeight,
        dollars_kept: decisionImpact.dollarsKept,
        dollars_reduced: decisionImpact.dollarsReduced,
        dollars_added: decisionImpact.dollarsAdded,
        tax_cost_at_target: decisionImpact.taxPoint?.total_cost ?? null,
        tax_sell_value: decisionImpact.taxPoint?.sell_value ?? null,
        replacement_mode: decisionImpact.replacement.mode,
        replacement_read: decisionImpact.replacement.read,
        replacement_scenario: decisionImpact.replacement.scenario ? {
          after_theme_weight: decisionImpact.replacement.scenario.afterThemeWeight,
          after_correlated_weight: decisionImpact.replacement.scenario.afterCorrelatedWeight,
          after_cash_weight: decisionImpact.replacement.scenario.afterCashWeight,
          avoid: decisionImpact.replacement.scenario.avoid,
          candidate_symbols: decisionImpact.replacement.scenario.candidates.map((candidate) => candidate.symbol),
          evidence_backed_dollars: decisionImpact.replacement.scenario.evidenceBackedDollars,
        } : null,
        research_support: decisionImpact.evidence.label,
        research_driver: decisionImpact.evidence.driverLabel ?? null,
        hidden_theme: decisionImpact.hidden.themeLabel,
        hidden_theme_weight: decisionImpact.hidden.themeWeight,
        correlated_weight: decisionImpact.hidden.correlatedWeight,
        data_gaps: decisionImpact.dataGaps,
      };
    }
    if (routeChoice) {
      evidence.accepted_route = routeChoice;
    }
    if (route) {
      const priced = route.routes
        .map((candidate) => candidate.total_cost_of_route ?? candidate.total_estimated_tax)
        .filter((n): n is number => typeof n === "number" && Number.isFinite(n));
      evidence.route_context = {
        route_count: route.routes?.length ?? 0,
        already_at_target: route.already_at_target,
        lowest_cost: priced.length ? Math.min(...priced) : null,
        highest_cost: priced.length ? Math.max(...priced) : null,
        lots_approaching_long_term: route.lots_approaching_long_term?.length ?? 0,
        wash_sale_applies: Boolean(route.wash_sales?.applies),
        cross_border_rules: route.cross_border_flags?.filter((flag) => flag.applied !== false).length ?? 0,
        excluded_currency_lots: route.currency?.excluded_lots?.length ?? 0,
      };
    }
    if (concentration?.ok && concentration.symbol) {
      evidence.concentration = {
        symbol: concentration.symbol,
        combined_weight: concentration.combined_weight ?? concentration.broker_weight ?? null,
        notable: concentration.notable,
      };
    }
    return evidence;
  }, [concentration, decisionImpact, route, routeChoice]);

  const dynamicRevisitSuggestions = React.useMemo(() => {
    const lines: string[] = [];
    const symbol = concentration?.symbol ?? decisionImpact?.symbol ?? "the largest holding";
    const limit = nameLimit ?? (decisionImpact?.targetWeight != null ? Math.round(decisionImpact.targetWeight * 100) : null);
    if (limit != null) {
      lines.push(`${symbol} rises above ${limit + 3}% of the portfolio.`);
    }
    if (decisionImpact?.evidence.driverLabel) {
      lines.push(`${decisionImpact.evidence.driverLabel} prints below the bar Dawo says the price needs.`);
    } else {
      lines.push("The research reason for the remaining size stops being true.");
    }
    if (decisionImpact?.hidden.themeLabel && decisionImpact.hidden.themeWeight != null) {
      lines.push(`${decisionImpact.hidden.themeLabel} exposure climbs above ${pct(decisionImpact.hidden.themeWeight + 0.03, 0)} of the portfolio.`);
    } else if (decisionImpact?.hidden.correlatedWeight != null) {
      lines.push(`Highly correlated exposure climbs above ${pct(decisionImpact.hidden.correlatedWeight + 0.03, 0)} of the portfolio.`);
    }
    if (route?.lots_approaching_long_term?.length) {
      lines.push("The near-term tax lots cross into better treatment.");
    }
    if (taxCost?.status && taxCost.status !== "pass") {
      lines.push("Missing tax lots are added and the route cost changes materially.");
    }
    return lines;
  }, [concentration?.symbol, decisionImpact, nameLimit, route?.lots_approaching_long_term?.length, taxCost?.status]);

  const commitTargetAndPriceRoute = async () => {
    const payload = targetPayload();
    if (!payload) return;
    setSaving(true);
    setError(null);
    try {
      if (pendingMix?.weights) {
        const saved = await setTransitionTarget(plan.id, payload, routeInputRationale());
        onSaved(saved.plan);
      }
      if (ips || nameLimit != null) {
        setIps(await commitIps(plan.id, {
          rationale: routeInputRationale(),
          drift_band_pct: drift,
          single_name_limit_pct: nameLimit,
          review_cadence: cadence,
          revisit,
        }));
      }
      trackEvent("target_committed", { plan_id: plan.id, scope: pendingMix?.weights ? "whole_mix" : "policy_limit", has_name_limit: nameLimit != null });
      onNext?.();
    } catch (err) {
      setError(err);
    } finally {
      setSaving(false);
    }
  };

  const commitCurrentMixLimitAndPriceRoute = async () => {
    if (!currentMix?.ok || nameLimit == null) return;
    setSaving(true);
    setError(null);
    try {
      const saved = await setTransitionTarget(
        plan.id,
        { weights: currentMix.weights, label: "Current mix" },
        routeInputRationale(),
      );
      onSaved(saved.plan);
      setIps(await commitIps(plan.id, {
        rationale: routeInputRationale(),
        drift_band_pct: drift,
        single_name_limit_pct: nameLimit,
        review_cadence: cadence,
        revisit,
      }));
      trackEvent("target_committed", { plan_id: plan.id, scope: "portfolio_limit", has_name_limit: true });
      onNext?.();
    } catch (err) {
      setError(err);
    } finally {
      setSaving(false);
    }
  };

  const commit = async () => {
    if (tooShort || needsRevisit) return;
    setSaving(true);
    setError(null);
    try {
      // A mix carried in from the lab becomes the plan's target first —
      // otherwise the statement would describe a mix the plan never recorded.
      const payload = targetPayload();
      if (payload) {
        const saved = await setTransitionTarget(
          plan.id,
          payload,
          rationale.trim(),
        );
        onSaved(saved.plan);
      }
      setIps(await commitIps(plan.id, {
        rationale: rationale.trim(),
        drift_band_pct: drift,
        single_name_limit_pct: nameLimit,
        review_cadence: cadence,
        revisit,
        evidence: decisionEvidence(),
      }));
      trackEvent("decision_saved", {
        plan_id: plan.id,
        revisit_count: revisit.length,
        cadence,
        has_route: Boolean(routeChoice || route?.already_at_target),
        has_position_target: Boolean(plan.target?.position_targets && Object.keys(plan.target.position_targets).length),
      });
      trackEvent("decision_record_saved", {
        plan_id: plan.id,
        revisit_count: revisit.length,
        cadence,
        has_route: Boolean(routeChoice || route?.already_at_target),
        scope: decisionImpact?.symbol ? "position" : "whole_portfolio",
        symbol: decisionImpact?.symbol ?? null,
      });
      trackEvent("watch_created", { plan_id: plan.id, revisit_count: revisit.length, cadence });
      try { sessionStorage.removeItem("dawo_pending_name_limit"); } catch { /* ignore */ }
      onPolicySaved?.();
    } catch (err) {
      setError(err);
    } finally {
      setSaving(false);
    }
  };

  if (!hasTarget && !pendingMix) {
    return (
      <div style={{ display: "grid", gap: SPACE.xl }}>
        <SectionHeading
          lede={mode === "target"
            ? "Choose the destination before looking at tax. Dawo needs a target to price; the reason and watch rules come after you have seen the route."
            : "Save the decision after there is a target. Any single-company limit you set is kept and carried into this record."}
        />
        <Card>
          <div style={{ display: "grid", gap: SPACE.md, maxWidth: 620 }}>
            <div style={TYPE.microLabel}>No target yet</div>
            <p style={{ ...TYPE.body, color: "var(--text-2)", margin: 0, lineHeight: 1.65 }}>
              {nameLimit != null
                ? `Your ${nameLimit}% single-company limit is saved for this draft. You can keep the current asset mix and price only the concentration limit, or change the whole target in Decide.`
                : "Use Decide to choose the destination first. Then Dawo can price the after-tax route and turn the decision into a record."}
            </p>
            {nameLimit != null && currentMix?.ok && (
              <div style={{ display: "grid", gap: SPACE.sm }}>
                <button
                  type="button"
                  onClick={commitCurrentMixLimitAndPriceRoute}
                  disabled={saving}
                  style={{ ...primaryButton, justifySelf: "start", opacity: saving ? 0.5 : 1, cursor: saving ? "not-allowed" : "pointer" }}
                >
                  {saving ? "Saving target..." : "Keep current mix and price this limit →"}
                </button>
                {!currentMix.reliable && currentMix.note && <Caveat>{currentMix.note}</Caveat>}
              </div>
            )}
            {onBuild && (
              <button type="button" onClick={onBuild} style={{ ...chip, justifySelf: "start", borderStyle: "solid", padding: "7px 13px" }}>
                Build target mix →
              </button>
            )}
          </div>
        </Card>
      </div>
    );
  }

  if (mode === "target") {
    return (
      <div style={{ display: "grid", gap: SPACE.xl }}>
        <SectionHeading
          lede="Confirm what Dawo should price. This saves the target and any single-company limit as route inputs; the final reason and watch rules come after the route."
        />
        <PolicyContextCard mode="target" concentration={concentration} taxCost={taxCost} route={route} currency={plan.base_currency} />
        {decisionImpact && <DecisionSummaryCard mode="target" impact={decisionImpact} />}

        <div style={{ display: "grid", gap: SPACE.xl, gridTemplateColumns: "repeat(auto-fit, minmax(290px, 1fr))" }}>
          <Card>
            <div style={{ display: "grid", gap: SPACE.md }}>
              <div style={TYPE.microLabel}>Target to price</div>
              {target?.position_targets && Object.entries(target.position_targets).map(([symbol, weight]) => (
                <div key={symbol} style={{ display: "flex", justifyContent: "space-between", ...TYPE.body, paddingBottom: 8, borderBottom: "1px solid var(--border-soft)" }}>
                  <strong>{symbol} position target</strong>
                  <strong style={TYPE.numeric}>{pct(weight, 1)}</strong>
                </div>
              ))}
              <div style={{ display: "grid", gap: 5 }}>
                {Object.entries(weights)
                  .sort(([, a], [, b]) => (b as number) - (a as number))
                  .map(([asset, weight]) => (
                    <div key={asset} style={{ display: "flex", justifyContent: "space-between", ...TYPE.caption }}>
                      <span style={{ color: "var(--text-2)" }}>{asset.replace(/_/g, " ")}</span>
                      <span style={TYPE.numeric}>{pct(weight as number, 0)}</span>
                    </div>
                  ))}
              </div>
              {target?.source === "researched_point" && target.name && (
                <Caveat>Taken from the researched point “{target.name}”.</Caveat>
              )}
              {(pendingMix || target?.source === "lab_mix") && (
                <Caveat>This is the mix you chose or confirmed; Dawo did not select it.</Caveat>
              )}
            </div>
          </Card>

          <Card>
            <div style={{ display: "grid", gap: SPACE.md }}>
              <div style={TYPE.microLabel}>Concentration limit for pricing</div>
              <label style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                <span style={{ ...TYPE.body, flex: 1 }}>No single company above</span>
                <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                  <input type="number" min={1} max={50} step={1} value={nameLimit ?? ""}
                    placeholder="—"
                    onChange={(e) => setNameLimit(e.target.value === "" ? null : Number(e.target.value))}
                    style={numberInput} aria-label="Single-company limit in percent of the portfolio" />
                  <span style={TYPE.caption}>%</span>
                </span>
              </label>
              {nameLimit == null && (
                <button
                  type="button"
                  onClick={() => setNameLimit(10)}
                  style={{ ...chip, justifySelf: "start", borderStyle: "solid" }}
                >
                  Use 10% as a single-company limit
                </button>
              )}
              <div style={{ ...TYPE.caption, fontSize: "0.72rem", lineHeight: 1.5 }}>
                Optional, but useful when the problem is one company rather than the whole asset mix.
                If set, the route prices bringing each name down to it before measuring the asset classes.
              </div>
              <Caveat>
                This is not the final decision record. It is the input needed so the route
                can show the tax and timing consequences.
              </Caveat>
            </div>
          </Card>
        </div>

        {error && <ErrorNote detail={error} />}

        <div style={{ display: "flex", gap: SPACE.md, alignItems: "center", flexWrap: "wrap" }}>
          <button type="button" onClick={commitTargetAndPriceRoute} disabled={saving}
            style={{ ...primaryButton, opacity: saving ? 0.5 : 1, cursor: saving ? "not-allowed" : "pointer" }}>
            {saving ? "Saving target…" : "Price the route →"}
          </button>
          {onBuild && (
            <button type="button" onClick={onBuild} style={{ ...chip, borderStyle: "solid", padding: "7px 13px" }}>
              Change target mix
            </button>
          )}
        </div>
      </div>
    );
  }

  return (
    <div style={{ display: "grid", gap: SPACE.xl }}>
      <SectionHeading
        lede={route?.already_at_target
          ? "No trade is required for this choice. Write why the current size is intentional and what should make you reconsider it."
          : "Now that the route has shown the tax, timing and concentration trade-off, write the decision you want to come back to. This is the record Dawo can watch."}
      />
        <PolicyContextCard mode="final" concentration={concentration} taxCost={taxCost} route={route} routeChoice={routeChoice} currency={plan.base_currency} />
        {decisionImpact && <DecisionSummaryCard mode="final" impact={decisionImpact} />}
        <DecisionRecordPreview
          decisionImpact={decisionImpact}
          concentration={concentration}
          route={route}
          routeChoice={routeChoice}
          revisit={revisit}
          suggestedRevisit={dynamicRevisitSuggestions}
          nameLimit={nameLimit}
          currency={plan.base_currency}
        />

      <div style={{ display: "grid", gap: SPACE.xl, gridTemplateColumns: "repeat(auto-fit, minmax(290px, 1fr))" }}>
        <div style={{ display: "grid", gap: SPACE.md, alignContent: "start" }}>
          <Card>
            <div style={{ display: "grid", gap: SPACE.md }}>
              <div style={TYPE.microLabel}>What I will hold</div>
              <div style={{ display: "grid", gap: 5 }}>
                {Object.entries(weights)
                  .sort(([, a], [, b]) => (b as number) - (a as number))
                  .map(([asset, weight]) => (
                    <div key={asset} style={{ display: "flex", justifyContent: "space-between", ...TYPE.caption }}>
                      <span style={{ color: "var(--text-2)" }}>{asset.replace(/_/g, " ")}</span>
                      <span style={TYPE.numeric}>{pct(weight as number, 0)}</span>
                    </div>
                  ))}
              </div>
              {target?.source === "researched_point" && target.name && (
                <Caveat>Taken from the researched point “{target.name}”.</Caveat>
              )}
              {(pendingMix || target?.source === "lab_mix") && (
                <Caveat>This is the mix you chose or confirmed; Dawo did not select it.</Caveat>
              )}
            </div>
          </Card>

          <Card>
            <div style={{ display: "grid", gap: SPACE.sm }}>
              <label htmlFor="policy-why" style={{ display: "grid", gap: 4 }}>
                <span style={TYPE.microLabel}>Why this, and not something else</span>
                <span style={{ ...TYPE.caption, maxWidth: "58ch" }}>
                  The sentence that will still make sense in two years, when the
                  percentages alone will not.
                </span>
              </label>
              <textarea
                id="policy-why"
                aria-label="Decision rationale"
                value={rationale}
                onChange={(e) => setRationale(e.target.value)}
                rows={4}
                placeholder="For example: my salary and most of my savings depend on the same company, and I want that to stop being true by the time I am 45."
                style={{
                  background: "var(--input-bg, var(--card2))", color: "var(--text)",
                  border: "1px solid var(--border)", borderRadius: 8,
                  padding: "10px 12px", fontSize: "0.8rem", lineHeight: 1.6,
                  resize: "vertical", fontFamily: "inherit",
                }}
              />
              {tooShort && (
                <div style={{ ...TYPE.caption, color: "var(--tone-warn)" }}>
                  Write at least one clear sentence before this becomes a decision record.
                </div>
              )}
            </div>
          </Card>
        </div>

        <div style={{ display: "grid", gap: SPACE.md, alignContent: "start" }}>
          <Card>
            <div style={{ display: "grid", gap: SPACE.md }}>
              <div style={TYPE.microLabel}>When I will rebalance</div>
              <label style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                <span style={{ ...TYPE.body, flex: 1 }}>When any holding drifts by</span>
                <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                  <input type="number" min={0.5} max={25} step={0.5} value={drift}
                    onChange={(e) => setDrift(Number(e.target.value) || 5)}
                    style={numberInput} aria-label="Drift band in percentage points" />
                  <span style={TYPE.caption}>points</span>
                </span>
              </label>
              <label style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                <span style={{ ...TYPE.body, flex: 1 }}>No single company above</span>
                <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                  <input type="number" min={1} max={50} step={1} value={nameLimit ?? ""}
                    placeholder="—"
                    onChange={(e) => setNameLimit(e.target.value === "" ? null : Number(e.target.value))}
                    style={numberInput} aria-label="Single-company limit in percent of the portfolio" />
                  <span style={TYPE.caption}>%</span>
                </span>
              </label>
              {nameLimit == null && (
                <button
                  type="button"
                  onClick={() => setNameLimit(10)}
                  style={{ ...chip, justifySelf: "start", borderStyle: "solid" }}
                >
                  Use 10% as a single-company limit
                </button>
              )}
              <div style={{ ...TYPE.caption, fontSize: "0.72rem", lineHeight: 1.5 }}>
                Counting unvested grants and what your funds hold of it. Leave it empty and the
                record is in asset classes only; set it and the path prices bringing each name
                down to it, lot by lot, before the classes.
              </div>
              <label style={{ display: "grid", gap: 4 }}>
                <span style={TYPE.body}>And I will look</span>
                <select value={cadence} onChange={(e) => setCadence(e.target.value)}
                  style={selectStyle} aria-label="Review cadence">
                  {CADENCES.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                </select>
              </label>
              <Caveat>
                A band is not a rule you must obey — it is the point at which the plan
                you wrote stops being the plan you are holding.
              </Caveat>
            </div>
          </Card>

          <Card>
            <div style={{ display: "grid", gap: SPACE.md }}>
              <div style={TYPE.microLabel}>What would change my mind</div>
              <div style={{ ...TYPE.caption, maxWidth: "58ch" }}>
                Written now, while none of it is happening — the only time it can be
                written honestly.
              </div>
              {revisit.map((line, index) => (
                <div key={index} style={{ display: "flex", gap: 6, alignItems: "flex-start" }}>
                  <span style={{ ...TYPE.body, flex: 1 }}>{line}</span>
                  <button type="button"
                    onClick={() => setRevisit((prev) => prev.filter((_, i) => i !== index))}
                    aria-label={`Remove: ${line}`}
                    style={{ appearance: "none", background: "none", border: "none", color: "var(--muted)", cursor: "pointer" }}>
                    ×
                  </button>
                </div>
              ))}
              <div style={{ display: "flex", gap: 6 }}>
                <input
                  value={draftLine}
                  onChange={(e) => setDraftLine(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && draftLine.trim()) {
                      setRevisit((prev) => [...prev, draftLine.trim()]);
                      setDraftLine("");
                    }
                  }}
                  placeholder="Add a condition"
                  style={{
                    flex: 1, minWidth: 0,
                    background: "var(--input-bg, var(--card2))", color: "var(--text)",
                    border: "1px solid var(--border)", borderRadius: 7,
                    padding: "5px 9px", fontSize: "0.76rem",
                  }}
                />
                <button type="button"
                  onClick={() => {
                    if (!draftLine.trim()) return;
                    setRevisit((prev) => [...prev, draftLine.trim()]);
                    setDraftLine("");
                  }}
                  style={{ ...chip, borderStyle: "solid" }}>
                  Add
                </button>
              </div>
              <div style={{ display: "flex", gap: 5, flexWrap: "wrap" }}>
                {[...dynamicRevisitSuggestions, ...REVISIT_SUGGESTIONS].filter((s, index, all) => all.indexOf(s) === index && !revisit.includes(s)).map((s) => (
                  <button key={s} type="button"
                    onClick={() => setRevisit((prev) => [...prev, s])}
                    style={{ ...chip, textAlign: "left", maxWidth: 250 }}>
                    + {s}
                  </button>
                ))}
              </div>
              {needsRevisit && (
                <div style={{ ...TYPE.caption, color: "var(--tone-warn)" }}>
                  Add at least one condition, so the plan has a trigger instead of “nothing recorded.”
                </div>
              )}
            </div>
          </Card>
        </div>
      </div>

      {error && <ErrorNote detail={error} />}

      <div style={{ display: "flex", gap: SPACE.md, alignItems: "center", flexWrap: "wrap" }}>
        <button type="button" onClick={commit} disabled={cannotRecord}
          style={{ ...primaryButton, opacity: cannotRecord ? 0.5 : 1, cursor: cannotRecord ? "not-allowed" : "pointer" }}>
          {saving ? "Saving…" : hasDecisionRecord ? "Save a new version" : "Save decision"}
        </button>
        {tooShort && <span style={TYPE.caption}>A decision record needs your reason for the target.</span>}
        {!tooShort && needsRevisit && <span style={TYPE.caption}>Add one condition that would bring you back.</span>}
        {!tooShort && !needsRevisit && needsRouteChoice && <span style={TYPE.caption}>Choose the route you are accepting before saving the decision.</span>}
        {hasDecisionRecord && <span style={TYPE.caption}>Saved. The watch list uses these conditions.</span>}
      </div>

      {/* The document, not a receipt. This is the artifact that gets compared
          to what an adviser hands over — which is the comparison the whole
          product wants to be measured on. */}
      {hasDecisionRecord && ips && (
        <PolicyDocument planId={plan.id} current={ips.current} history={ips.history} />
      )}
    </div>
  );
}

const chip: React.CSSProperties = {
  appearance: "none", background: "transparent",
  border: "1px solid var(--border)", borderRadius: 999,
  padding: "3px 9px", fontSize: "0.7rem",
  color: "var(--text-2)", cursor: "pointer",
};

const numberInput: React.CSSProperties = {
  width: 58,
  background: "var(--input-bg, var(--card2))",
  color: "var(--text)",
  border: "1px solid var(--border)",
  borderRadius: 6,
  padding: "3px 7px",
  fontSize: "0.76rem",
  fontVariantNumeric: "tabular-nums",
  textAlign: "right",
};

const selectStyle: React.CSSProperties = {
  background: "var(--input-bg, var(--card2))",
  color: "var(--text)",
  border: "1px solid var(--border)",
  borderRadius: 7,
  padding: "5px 9px",
  fontSize: "0.76rem",
};

function PolicyContextCard({
  mode,
  concentration,
  taxCost,
  route,
  routeChoice,
  currency,
}: {
  mode: "target" | "final";
  concentration?: TrueConcentration | null;
  taxCost?: TaxCostSignal | null;
  route?: TransitionPath | null;
  routeChoice?: RouteChoice | null;
  currency: string;
}) {
  const facts: { label: string; body: string; tone?: "warn" | "good" | "accent" }[] = [];
  if (concentration?.ok && concentration.symbol) {
    facts.push({
      label: concentration.notable ? "Concentration" : "Largest name",
      body: `${concentration.symbol} is ${pct(concentration.combined_weight ?? concentration.broker_weight, 1)} all in${concentration.understated_by ? ", including hidden exposure" : ""}.`,
      tone: concentration.notable ? "warn" : "good",
    });
  } else {
    facts.push({
      label: "Decision frame",
      body: "No single company is driving the screen, so the target can stay focused on asset mix or a hold/watch record.",
      tone: "good",
    });
  }
  if (taxCost?.status) {
    facts.push({
      label: "Tax data",
      body: taxCost.status === "pass"
        ? `${pct(taxCost.lotCoverage, 0)} of tax lots are mapped for route pricing.`
        : `${pct(taxCost.lotCoverage, 0)} of tax lots are mapped; ${money(taxCost.unmappedValue ?? null, taxCost.currency ?? currency)} is outside the precise sale math.`,
      tone: taxCost.status === "pass" ? "good" : "warn",
    });
  }
  if (route) {
    const priced = route.routes
      .map((r) => r.total_cost_of_route ?? r.total_estimated_tax)
      .filter((n): n is number => typeof n === "number" && Number.isFinite(n));
    const low = priced.length ? Math.min(...priced) : null;
    const high = priced.length ? Math.max(...priced) : null;
    facts.push({
      label: "Route facts",
      body: route.already_at_target
        ? "The current book is already close enough to the saved target."
        : low != null && high != null
          ? `Route costs span ${money(low, currency)} to ${money(high, currency)} before the final decision is saved.`
          : "Route pricing is available, but some costs could not be fully estimated.",
      tone: route.already_at_target ? "good" : "accent",
    });
    if ((route.lots_approaching_long_term?.length ?? 0) > 0) {
      facts.push({
        label: "Date to respect",
        body: `${route.lots_approaching_long_term?.length ?? 0} lot${route.lots_approaching_long_term?.length === 1 ? "" : "s"} change tax treatment soon.`,
        tone: "warn",
      });
    }
  }
  if (routeChoice) {
    facts.push({
      label: "Accepted route",
      body: `${routeChoice.label}${routeChoice.totalCost != null ? ` at ${money(routeChoice.totalCost, currency)} estimated explicit cost` : ""}. This route choice will be saved with the decision evidence.`,
      tone: "accent",
    });
  }

  return (
    <Card>
      <div style={{ display: "grid", gap: SPACE.md }}>
        <div style={{ display: "grid", gap: 3 }}>
          <div style={TYPE.microLabel}>{mode === "target" ? "Inputs to this target" : "Facts to write into the record"}</div>
          <div style={{ ...TYPE.caption, lineHeight: 1.55, maxWidth: "70ch" }}>
            {mode === "target"
              ? "These are the portfolio facts the target should respect before Dawo prices the route."
              : "These are the route and portfolio facts the saved decision should explain, so the watch list is not generic."}
          </div>
        </div>
        <div style={{ display: "grid", gap: 8 }}>
          {facts.map((fact) => (
            <div key={fact.label} style={{ display: "grid", gap: 3, borderLeft: `3px solid ${fact.tone === "good" ? "var(--tone-good)" : fact.tone === "warn" ? "var(--tone-warn)" : "var(--accent)"}`, paddingLeft: 10 }}>
              <div style={{ ...TYPE.microLabel, fontSize: "0.62rem" }}>{fact.label}</div>
              <div style={{ ...TYPE.caption, color: "var(--text-2)", lineHeight: 1.55 }}>{fact.body}</div>
            </div>
          ))}
        </div>
      </div>
    </Card>
  );
}

function DecisionSummaryCard({
  mode,
  impact,
}: {
  mode: "target" | "final";
  impact: PlanDecisionImpact;
}) {
  const reduced = (impact.movedWeight ?? 0) > 0.0005;
  const added = (impact.addWeight ?? 0) > 0.0005;
  const hiddenLine = impact.hidden.themeWeight != null
    ? `${pct(impact.hidden.themeWeight, 1)} still tied to ${impact.hidden.themeLabel ?? "the same theme"}`
    : impact.hidden.correlatedWeight != null
      ? `${pct(impact.hidden.correlatedWeight, 1)} remains in highly correlated names`
      : "No related exposure cluster found yet";
  const facts = [
    {
      label: "Target size",
      body: reduced || added
        ? `${impact.symbol ?? "The largest holding"} moves from ${pct(impact.currentWeight, 1)} to ${pct(impact.targetWeight, 1)}.`
        : `${impact.symbol ?? "The largest holding"} stays at ${pct(impact.currentWeight, 1)} under this draft.`,
    },
    {
      label: "Capital affected",
      body: added
        ? `${money(impact.dollarsAdded, impact.currency)} would be added; ${money(impact.dollarsKept, impact.currency)} would be held in the name after the add.`
        : reduced
        ? `${money(impact.dollarsReduced, impact.currency)} would be freed up; ${money(impact.dollarsKept, impact.currency)} remains in the name.`
        : "No sale amount is implied yet.",
    },
    {
      label: "Cost read",
      body: added
        ? "No sale tax is created by the add, but the added size should be checked against research support, funding source, and related exposure."
        : reduced && impact.taxPoint
        ? `${money(impact.taxPoint.total_cost, impact.currency)} estimated all-in cost at the nearest mapped row, with ${pct(impact.taxCoverage, 0)} lot coverage.`
        : "Choose a lower target size to price the tax-cost row.",
    },
    {
      label: "Research read",
      body: impact.evidence.driverLabel
        ? `${impact.evidence.label}: ${impact.evidence.driverLabel}.`
        : impact.evidence.label,
    },
    {
      label: "Related exposure",
      body: hiddenLine,
    },
    {
      label: "Replacement intent",
      body: impact.replacement.read,
    },
  ];

  return (
    <Card>
      <div style={{ display: "grid", gap: SPACE.md }}>
        <div style={{ display: "grid", gap: 3 }}>
          <div style={TYPE.microLabel}>{mode === "target" ? "What this target means" : "Evidence going into the record"}</div>
          <div style={{ ...TYPE.caption, lineHeight: 1.55, maxWidth: "72ch" }}>
            {mode === "target"
              ? "These live facts move with the target. Price the route only when they describe the decision you actually want Dawo to calculate."
              : "These are the facts Dawo will attach to the saved decision so the watch rules are specific, not generic."}
          </div>
        </div>
        <div style={{ display: "grid", gap: 8, gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))" }}>
          {facts.map((fact) => (
            <div key={fact.label} style={{ display: "grid", gap: 4, border: "1px solid var(--border)", borderRadius: 8, padding: "9px 10px", background: "var(--card2)" }}>
              <div style={TYPE.microLabel}>{fact.label}</div>
              <div style={{ ...TYPE.caption, color: "var(--text-2)", lineHeight: 1.5 }}>{fact.body}</div>
            </div>
          ))}
        </div>
        {impact.dataGaps.length > 0 && (
          <Caveat>Before finalizing, resolve or acknowledge: {impact.dataGaps.join(", ")}.</Caveat>
        )}
      </div>
    </Card>
  );
}

function DecisionRecordPreview({
  decisionImpact,
  concentration,
  route,
  routeChoice,
  revisit,
  suggestedRevisit,
  nameLimit,
  currency,
}: {
  decisionImpact?: PlanDecisionImpact | null;
  concentration?: TrueConcentration | null;
  route?: TransitionPath | null;
  routeChoice?: RouteChoice | null;
  revisit: string[];
  suggestedRevisit: string[];
  nameLimit: number | null;
  currency: string;
}) {
  const symbol = decisionImpact?.symbol ?? concentration?.symbol ?? "the selected holding";
  const reduced = decisionImpact ? (decisionImpact.movedWeight ?? 0) > 0.0005 : false;
  const added = decisionImpact ? (decisionImpact.addWeight ?? 0) > 0.0005 : false;
  const watchLines = revisit.length > 0 ? revisit : suggestedRevisit;
  const decisionLine = decisionImpact
    ? added
      ? `${symbol} increases from ${pct(decisionImpact.currentWeight, 1)} to ${pct(decisionImpact.targetWeight, 1)}, with ${money(decisionImpact.dollarsAdded, decisionImpact.currency)} of new exposure to fund.`
      : reduced
        ? `${symbol} moves from ${pct(decisionImpact.currentWeight, 1)} to ${pct(decisionImpact.targetWeight, 1)}, freeing ${money(decisionImpact.dollarsReduced, decisionImpact.currency)} while keeping ${money(decisionImpact.dollarsKept, decisionImpact.currency)} invested.`
        : `${symbol} stays at ${pct(decisionImpact.currentWeight, 1)} unless the written watch conditions are hit.`
    : concentration?.ok && concentration.symbol
      ? `${concentration.symbol} is ${pct(concentration.combined_weight ?? concentration.broker_weight, 1)} of the portfolio when this record is written.`
      : "The saved record will be anchored to the target mix rather than a single company.";
  const routeLine = routeChoice
    ? `${routeChoice.label}${routeChoice.totalCost != null ? `, with ${money(routeChoice.totalCost, currency)} estimated explicit cost` : ""}.`
    : route?.already_at_target
      ? "No trade is required; the record watches the reason for keeping the current size."
      : "Choose a route before saving so the record includes the accepted tax and timing trade-off.";
  const limitLine = nameLimit != null
    ? `No single company above ${nameLimit}% is part of the record.`
    : "No single-company limit is written yet; the record will rely on mix drift and authored watch rules.";

  return (
    <Card>
      <div style={{ display: "grid", gap: SPACE.md }}>
        <div style={{ display: "grid", gap: 3 }}>
          <div style={TYPE.microLabel}>Record preview</div>
          <div style={{ ...TYPE.caption, lineHeight: 1.55, maxWidth: "72ch" }}>
            This is what Dawo can remember and watch after you save: the decision, the route or no-trade choice, and the conditions that make it worth reopening.
          </div>
        </div>
        <div style={{ display: "grid", gap: 8, gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))" }}>
          <PreviewFact label="Decision" body={decisionLine} />
          <PreviewFact label="Route" body={routeLine} />
          <PreviewFact label="Size rule" body={limitLine} />
        </div>
        <div style={{ display: "grid", gap: 6 }}>
          <div style={TYPE.microLabel}>Watch conditions</div>
          {watchLines.length > 0 ? (
            <div style={{ display: "grid", gap: 6 }}>
              {watchLines.slice(0, 3).map((line) => (
                <div key={line} style={{ ...TYPE.caption, color: "var(--text-2)", lineHeight: 1.5 }}>
                  - {line}
                </div>
              ))}
            </div>
          ) : (
            <div style={{ ...TYPE.caption, color: "var(--tone-warn)", lineHeight: 1.5 }}>
              Add at least one condition below so Dawo knows what should bring this record back.
            </div>
          )}
        </div>
      </div>
    </Card>
  );
}

function PreviewFact({ label, body }: { label: string; body: string }) {
  return (
    <div style={{
      display: "grid",
      gap: 4,
      border: "1px solid var(--border)",
      borderRadius: 8,
      background: "var(--card2)",
      padding: "9px 10px",
    }}>
      <div style={TYPE.microLabel}>{label}</div>
      <div style={{ ...TYPE.caption, color: "var(--text-2)", lineHeight: 1.5 }}>{body}</div>
    </div>
  );
}
