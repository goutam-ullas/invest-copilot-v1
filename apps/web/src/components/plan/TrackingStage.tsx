"use client";

/**
 * Stage six: what would change your mind.
 *
 * The plan is worth something only if it survives contact with the next
 * twelve months. What makes that likely is not a reminder — it is having
 * written down, in advance and while calm, the specific thing that would
 * make the decision wrong. So the screen shows the reason back to the
 * person first, then the conditions that would call it into question.
 */

import React, { useEffect, useState } from "react";
import { getIps, type TransitionPath, type TransitionPlan, type TrueConcentration } from "@/lib/client";
import type { RouteChoice } from "./PathStage";
import {
  SAVED_REVISIT_TRIGGER_EVENT,
  classifySavedRevisitTriggers,
  readSavedRevisitTriggers,
  type ClassifiedRevisitTrigger,
} from "@/lib/manualConcentration";
import { Card, Caveat, SectionHeading, money, pct } from "./shared";
import { SLEEVE_COLOURS } from "./FrontierStage";
import type { PlanDecisionImpact } from "./PlanDecisionImpact";
import type { WorkspaceDecisionCandidate } from "@/lib/workspaceOrganizer";

const SLEEVE_ORDER = [
  "global_equity", "nominal_bonds", "inflation_linked_bonds",
  "gold", "broad_commodities", "cash",
] as const;

const SLEEVE_LABELS: Record<string, string> = {
  global_equity: "Global equity",
  nominal_bonds: "Nominal bonds",
  inflation_linked_bonds: "Inflation-linked",
  gold: "Gold",
  broad_commodities: "Commodities",
  cash: "Cash",
};

export function TrackingStage({
  plan,
  currency,
  refreshKey = 0,
  route,
  routeChoice,
  concentration,
  decisionImpact,
  decisionCandidate,
  decisionTargetWeight,
}: {
  plan: TransitionPlan;
  currency: string;
  refreshKey?: number;
  route?: TransitionPath | null;
  routeChoice?: RouteChoice | null;
  concentration?: TrueConcentration | null;
  decisionImpact?: PlanDecisionImpact | null;
  decisionCandidate?: WorkspaceDecisionCandidate | null;
  decisionTargetWeight?: number | null;
}) {
  const target = plan.target?.weights ?? {};
  const position = plan.position;
  // The band the person set in the policy (register item 36): the trigger
  // quotes it rather than a number written into the copy.
  const [band, setBand] = useState<number | null>(null);
  const [nameLimit, setNameLimit] = useState<number | null>(null);
  const [policyRationale, setPolicyRationale] = useState<string | null>(null);
  const [policyDate, setPolicyDate] = useState<string | null>(null);
  const [authoredRevisit, setAuthoredRevisit] = useState<string[]>([]);
  const [acceptedRoute, setAcceptedRoute] = useState<RouteChoice | null>(routeChoice ?? null);
  const [quickTriggers, setQuickTriggers] = useState<ClassifiedRevisitTrigger[]>([]);
  useEffect(() => {
    let alive = true;
    getIps(plan.id, { decisionKey: decisionCandidate?.id ?? null }).then((r: any) => {
      if (!alive) return;
      if (!r?.current) {
        setBand(null);
        setNameLimit(null);
        setPolicyRationale(null);
        setPolicyDate(null);
        setAuthoredRevisit([]);
        setAcceptedRoute(routeChoice ?? null);
        return;
      }
      setBand(r.current.drift_band_pct != null ? Number(r.current.drift_band_pct) : null);
      setNameLimit(r.current.single_name_limit_pct != null ? Number(r.current.single_name_limit_pct) : null);
      setPolicyRationale(r.current.rationale ?? null);
      setPolicyDate(r.current.created_at ?? null);
      setAuthoredRevisit(Array.isArray(r.current.revisit) ? r.current.revisit.filter(Boolean) : []);
      setAcceptedRoute((r.current.evidence?.accepted_route as RouteChoice | undefined) ?? routeChoice ?? null);
    }).catch(() => undefined);
    return () => { alive = false; };
  }, [decisionCandidate?.id, plan.id, refreshKey, routeChoice]);

  useEffect(() => {
    const load = () => {
      try {
        setQuickTriggers(classifySavedRevisitTriggers(readSavedRevisitTriggers(window.localStorage)));
      } catch {
        setQuickTriggers([]);
      }
    };
    load();
    window.addEventListener(SAVED_REVISIT_TRIGGER_EVENT, load);
    return () => window.removeEventListener(SAVED_REVISIT_TRIGGER_EVENT, load);
  }, []);

  const bandWords = band == null ? "the band you set" : `${band % 1 === 0 ? band.toFixed(0) : band.toFixed(1)} points`;
  const unpriced = position?.unpriced ?? [];
  const targetHeadline = plan.target?.risk_point?.trim() || "Target mix";
  const targetEquityShare = plan.target?.equity_share ?? target.global_equity ?? null;
  const recordedRationale = policyRationale || plan.rationale || "No decision reason recorded yet.";
  const recordedDate = policyDate ?? plan.updated_at;
  const isClusterDecision = decisionCandidate?.targetKind === "cluster";
  const savedClusterTarget = isClusterDecision
    ? decisionCandidate.symbols.reduce((sum, symbol) => sum + Number(plan.target?.position_targets?.[symbol] ?? 0), 0)
    : null;
  const clusterTargetWeight = acceptedRoute?.kind === "hold" && decisionCandidate?.weightPct != null
    ? decisionCandidate.weightPct / 100
    : decisionTargetWeight ?? (savedClusterTarget && savedClusterTarget > 0 ? savedClusterTarget : null);
  const clusterLabel = decisionCandidate?.title.split("·")[0]?.trim() || "Selected cluster";

  return (
    <div style={{ display: "grid", gap: 24 }}>
      <SectionHeading
        lede="Written down now, while none of it is happening — the only time it can be written honestly. These are the conditions that will bring you back to this plan."
      />

      <Card>
        <div style={{ padding: 16, display: "grid", gap: 18 }}>
          <div style={{ fontSize: "0.62rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600 }}>
            What you decided, and why
          </div>
          <blockquote
            style={{
              margin: 0,
              fontSize: "0.95rem",
              lineHeight: 1.65,
              color: "var(--text)",
              borderLeft: "3px solid var(--accent)",
              paddingLeft: 18,
              maxWidth: "62ch",
            }}
          >
            {recordedRationale}
          </blockquote>
          {isClusterDecision ? (
            <div style={{ display: "grid", gap: 9, maxWidth: 560 }}>
              <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
                <span style={{ fontSize: "1.05rem", fontWeight: 650 }}>{clusterLabel}</span>
                <span style={{ fontSize: "0.82rem", color: "var(--text-2)", fontVariantNumeric: "tabular-nums" }}>{pct(clusterTargetWeight, 1)} combined maximum</span>
              </div>
              <div style={{ display: "flex", gap: 7, flexWrap: "wrap", fontSize: "0.74rem", color: "var(--text-2)" }}>
                {decisionCandidate.symbols.map((symbol) => <span key={symbol}>{symbol}</span>)}
              </div>
              <div style={{ fontSize: "0.72rem", color: "var(--muted)", lineHeight: 1.5 }}>Unrelated holdings keep their own targets.</div>
            </div>
          ) : (
            <div style={{ display: "grid", gap: 10, maxWidth: 460 }}>
              <div style={{ display: "flex", alignItems: "baseline", gap: 10 }}>
                <span style={{ fontSize: "1.05rem", fontWeight: 650, fontVariantNumeric: "tabular-nums" }}>
                  {targetHeadline}
                </span>
                {targetEquityShare != null && (
                  <span style={{ fontSize: "0.74rem", color: "var(--muted)" }}>
                    {pct(targetEquityShare, 0)} global equity
                  </span>
                )}
              </div>
              <div
                style={{ display: "flex", height: 9, borderRadius: 5, overflow: "hidden", background: "var(--card2)" }}
                aria-hidden
              >
                {SLEEVE_ORDER.filter((k) => (target[k] ?? 0) > 0.0001).map((key) => (
                  <div key={key} style={{ width: `${(target[key] ?? 0) * 100}%`, background: SLEEVE_COLOURS[key] }} />
                ))}
              </div>
              <div style={{ display: "flex", gap: 14, flexWrap: "wrap", fontSize: "0.74rem", color: "var(--text-2)" }}>
                {SLEEVE_ORDER.filter((k) => (target[k] ?? 0) > 0.0001).map((key) => (
                  <span key={key} style={{ fontVariantNumeric: "tabular-nums" }}>
                    {SLEEVE_LABELS[key]} {pct(target[key] ?? 0, 0)}
                  </span>
                ))}
              </div>
            </div>
          )}
          {acceptedRoute && (
            <div
              style={{
                display: "flex",
                gap: 10,
                alignItems: "baseline",
                flexWrap: "wrap",
                padding: "10px 12px",
                borderRadius: 8,
                background: "var(--accent-bg, rgba(26,143,212,0.1))",
                border: "1px solid var(--accent-border, var(--border))",
                maxWidth: 560,
              }}
            >
              <span style={{ fontSize: "0.62rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--accent-text)", fontWeight: 700 }}>
                Accepted route
              </span>
              <strong style={{ fontSize: "0.82rem", color: "var(--text)" }}>{acceptedRoute.label}</strong>
              {acceptedRoute.totalCost != null && (
                <span style={{ fontSize: "0.76rem", color: "var(--text-2)", fontVariantNumeric: "tabular-nums" }}>
                  {money(acceptedRoute.totalCost, currency)} estimated explicit cost
                </span>
              )}
            </div>
          )}
          <div style={{ fontSize: "0.7rem", color: "var(--muted)" }}>
            Recorded {new Date(recordedDate).toLocaleDateString()} against the{" "}
            {position?.holding_count ?? "—"} priced holdings then, {money(position?.total_value ?? null, currency)}
            {unpriced.length > 0
              ? `; ${unpriced.map((u) => u.symbol).join(", ")} had no price and ${unpriced.length === 1 ? "is" : "are"} not counted, so the header's total can differ`
              : "; the header values the same holdings at today's prices, so its total can differ"}.
          </div>
        </div>
      </Card>

      <DecisionMonitoringSummary
        decisionImpact={decisionImpact}
        concentration={concentration}
        acceptedRoute={acceptedRoute}
        route={route}
        authoredRevisit={authoredRevisit}
        nameLimit={nameLimit}
        band={band}
        currency={currency}
        decisionCandidate={decisionCandidate}
        clusterTargetWeight={clusterTargetWeight}
      />

      <div>
        <div style={{ fontSize: "0.62rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600, marginBottom: 12 }}>
          Monitor conditions
        </div>
        <div style={{ display: "grid", gap: 12 }}>
          {quickTriggers.length > 0 && (
            <Card>
              <div style={{ padding: "16px 20px", display: "grid", gap: 10 }}>
                <div style={{ fontSize: "0.62rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600 }}>
                  Saved from quick check
                </div>
                <div style={{ display: "grid", gap: 10 }}>
                  {quickTriggers.slice(0, 3).map((trigger) => (
                    <div key={trigger.id} style={{ display: "grid", gap: 4, paddingBottom: 10, borderBottom: "1px solid var(--border-soft, var(--border))" }}>
                      <div style={{ fontSize: "0.82rem", fontWeight: 650, color: "var(--text)" }}>
                        {trigger.symbol}: {trigger.label} · {trigger.stateLabel} · {trigger.timingLabel}
                      </div>
                      <div style={{ fontSize: "0.76rem", color: "var(--text-2)", lineHeight: 1.55 }}>
                        {trigger.note} At save time, all-in exposure was {pct(trigger.exposurePct / 100, 1)} against a {pct(trigger.targetWeightPct / 100, 0)} target.
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </Card>
          )}
          {authoredRevisit.length > 0 && (
            <Card>
              <div style={{ padding: "16px 20px", display: "grid", gap: 10 }}>
                <div style={{ fontSize: "0.62rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600 }}>
                  Written into this plan
                </div>
                <div style={{ display: "grid", gap: 8 }}>
                  {authoredRevisit.map((line, index) => (
                    <div key={`${index}-${line}`} style={{ display: "grid", gap: 4, paddingBottom: 8, borderBottom: "1px solid var(--border-soft, var(--border))" }}>
                      <div style={{ fontSize: "0.82rem", fontWeight: 650, color: "var(--text)" }}>
                        Revisit when
                      </div>
                      <div style={{ fontSize: "0.78rem", color: "var(--text-2)", lineHeight: 1.65, maxWidth: "66ch" }}>
                        {line}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </Card>
          )}
          <PortfolioWatchFacts route={route} concentration={concentration} currency={currency} />
          <Trigger
            title={isClusterDecision ? `${clusterLabel} drifts past the recorded range` : "Drift back past your target"}
            body={isClusterDecision
              ? `If the combined weight across ${decisionCandidate.symbols.join(", ")} moves more than ${bandWords} from the recorded ${pct(clusterTargetWeight, 1)} level, reopen this cluster decision. Unrelated holdings do not count toward it.`
              : `If the mix moves more than ${bandWords} away from what you chose, the plan you wrote is no longer the plan you are holding. That usually happens by the position growing, not by you doing anything.`}
          />
          {nameLimit != null && (
            <Trigger
              title={`A name back above your ${nameLimit}% limit`}
              body={
                `You wrote that no single company should be more than ${nameLimit}% of the portfolio, ` +
                `counting grants and what your funds hold. A name crossing that line, by growing or by ` +
                `vesting, is the policy asking to be re-read, not a sale.`
              }
            />
          )}
          {!isClusterDecision && (
            <Trigger
              title="A vest date"
              body={
                `New shares land at their full value and reset the concentration you just ` +
                `spent a year reducing. The vest calendar is this plan's real clock.`
              }
            />
          )}
          <Trigger
            title="A lot crossing into long-term treatment"
            body={
              `The same sale costs a different amount either side of that date. It is the ` +
              `one place where a few weeks of waiting changes the arithmetic materially.`
            }
          />
          <Trigger
            title="The reason above stops being true"
            body={
              `You changed employer, the salary stopped depending on the same company, the ` +
              `time horizon moved. The mix should follow the reason rather than outliving it.`
            }
          />
        </div>
      </div>

      <Caveat>
        None of these is a signal to trade. They are the conditions under which it is worth
        re-opening this plan and reading back what you wrote, which is a different thing.
      </Caveat>
    </div>
  );
}

type MonitoringItem = {
  label: string;
  status: "watching" | "needs_record" | "review";
  title: string;
  body: string;
};

function monitoringTone(status: MonitoringItem["status"]): string {
  if (status === "watching") return "var(--tone-good)";
  if (status === "needs_record") return "var(--tone-bad)";
  return "var(--tone-warn)";
}

function monitoringStatusLabel(status: MonitoringItem["status"]): string {
  if (status === "watching") return "Watching";
  if (status === "needs_record") return "Needs record";
  return "Review";
}

function decisionMonitorItems({
  decisionImpact,
  concentration,
  acceptedRoute,
  route,
  authoredRevisit,
  nameLimit,
  band,
  currency,
  decisionCandidate,
  clusterTargetWeight,
}: {
  decisionImpact?: PlanDecisionImpact | null;
  concentration?: TrueConcentration | null;
  acceptedRoute?: RouteChoice | null;
  route?: TransitionPath | null;
  authoredRevisit: string[];
  nameLimit: number | null;
  band: number | null;
  currency: string;
  decisionCandidate?: WorkspaceDecisionCandidate | null;
  clusterTargetWeight?: number | null;
}): MonitoringItem[] {
  const symbol = decisionImpact?.symbol ?? concentration?.symbol ?? "the focused holding";
  const reduced = decisionImpact ? (decisionImpact.movedWeight ?? 0) > 0.0005 : false;
  const added = decisionImpact ? (decisionImpact.addWeight ?? 0) > 0.0005 : false;
  const hasChange = reduced || added;
  const dataGaps = decisionImpact?.dataGaps ?? [];
  const routeFacts: string[] = [];
  if (route?.lots_approaching_long_term?.length) routeFacts.push(`${route.lots_approaching_long_term.length} tax-lot date${route.lots_approaching_long_term.length === 1 ? "" : "s"}`);
  if (route?.wash_sales?.applies) routeFacts.push("wash-sale window");
  const appliedRules = route?.cross_border_flags?.filter((flag) => flag.applied !== false).length ?? 0;
  if (appliedRules) routeFacts.push(`${appliedRules} personal tax rule${appliedRules === 1 ? "" : "s"}`);
  const clusterDecision = decisionCandidate?.targetKind === "cluster";
  const clusterLabel = decisionCandidate?.title.split("·")[0]?.trim() || "Selected cluster";

  return [
    {
      label: "Decision",
      status: clusterDecision || decisionImpact || concentration?.ok ? "watching" : "needs_record",
      title: clusterDecision
        ? `${clusterLabel} recorded at ${pct(clusterTargetWeight, 1)} combined`
        : decisionImpact
        ? added
          ? `${symbol} increased to ${pct(decisionImpact.targetWeight, 1)}`
          : reduced
            ? `${symbol} reduced to ${pct(decisionImpact.targetWeight, 1)}`
            : `${symbol} kept at ${pct(decisionImpact.targetWeight, 1)}`
        : concentration?.ok && concentration.symbol
          ? `${concentration.symbol} starts at ${pct(concentration.combined_weight ?? concentration.broker_weight, 1)}`
          : "No position decision attached",
      body: clusterDecision
        ? `${decisionCandidate.symbols.join(", ")} are monitored as one named cluster; unrelated holdings are outside this decision.`
        : decisionImpact
        ? added
          ? `${money(decisionImpact.dollarsAdded, decisionImpact.currency)} of new exposure is part of the record; Dawo should reopen it if funding source or research support changes.`
          : reduced
            ? `${money(decisionImpact.dollarsReduced, decisionImpact.currency)} was the modeled reduction; Dawo watches whether the remaining size, replacement, and route still fit.`
            : "This is a deliberate hold/no-change record; Dawo watches the reason and thresholds rather than a trade."
        : "The record can still watch drift and written triggers, but the position-level decision is not fully described.",
    },
    {
      label: "Route",
      status: acceptedRoute || route?.already_at_target ? "watching" : "needs_record",
      title: acceptedRoute
        ? acceptedRoute.label
        : route?.already_at_target
          ? "Already at target"
          : "No accepted route",
      body: acceptedRoute
        ? `${acceptedRoute.totalCost != null ? `${money(acceptedRoute.totalCost, currency)} estimated explicit cost. ` : ""}${routeFacts.length ? `Dawo also watches ${routeFacts.join(", ")}.` : "Dawo watches whether the accepted trade-off still fits."}`
        : route?.already_at_target
          ? "No sale route is required unless the portfolio drifts away from the record."
          : "Choose or save a route so the record knows which tax and timing trade-off was accepted.",
    },
    {
      label: "Watch rules",
      status: authoredRevisit.length > 0 ? "watching" : "needs_record",
      title: authoredRevisit.length > 0
        ? `${authoredRevisit.length} written condition${authoredRevisit.length === 1 ? "" : "s"}`
        : "No authored condition yet",
      body: authoredRevisit.length > 0
        ? "These user-authored conditions are the first triggers Dawo should use to bring this decision back."
        : "Add at least one condition that would make the decision worth reopening.",
    },
    {
      label: "Decision thresholds",
      status: clusterTargetWeight != null || nameLimit != null || band != null ? "watching" : "review",
      title: [
        clusterDecision && clusterTargetWeight != null ? `${pct(clusterTargetWeight, 1)} cluster maximum` : null,
        nameLimit != null ? `${nameLimit}% name limit` : null,
        band != null ? `${band % 1 === 0 ? band.toFixed(0) : band.toFixed(1)} point drift band` : null,
      ].filter(Boolean).join(" · ") || "No numeric threshold yet",
      body: clusterTargetWeight != null || nameLimit != null || band != null
        ? "Dawo can compare future portfolio state against explicit thresholds, not just calendar reminders."
        : "The record has watch text, but no numeric threshold for single-name size or drift.",
    },
    {
      label: "Data confidence",
      status: dataGaps.length ? "review" : "watching",
      title: dataGaps.length ? `${dataGaps.length} gap${dataGaps.length === 1 ? "" : "s"} to acknowledge` : "Evidence attached",
      body: dataGaps.length
        ? `Reopen or reprice when ${dataGaps.join(", ")} becomes available.`
        : hasChange
          ? "The saved record includes the decision impact, research read, route context, and replacement intent."
          : "The saved record has enough context to monitor a deliberate hold or no-change decision.",
    },
  ];
}

function DecisionMonitoringSummary({
  decisionImpact,
  concentration,
  acceptedRoute,
  route,
  authoredRevisit,
  nameLimit,
  band,
  currency,
  decisionCandidate,
  clusterTargetWeight,
}: {
  decisionImpact?: PlanDecisionImpact | null;
  concentration?: TrueConcentration | null;
  acceptedRoute?: RouteChoice | null;
  route?: TransitionPath | null;
  authoredRevisit: string[];
  nameLimit: number | null;
  band: number | null;
  currency: string;
  decisionCandidate?: WorkspaceDecisionCandidate | null;
  clusterTargetWeight?: number | null;
}) {
  const items = decisionMonitorItems({
    decisionImpact,
    concentration,
    acceptedRoute,
    route,
    authoredRevisit,
    nameLimit,
    band,
    currency,
    decisionCandidate,
    clusterTargetWeight,
  });
  const needsRecord = items.find((item) => item.status === "needs_record");
  const reviewCount = items.filter((item) => item.status === "review").length;

  return (
    <Card>
      <div style={{ padding: "16px 20px", display: "grid", gap: 14 }}>
        <div style={{ display: "flex", justifyContent: "space-between", gap: 12, alignItems: "flex-start", flexWrap: "wrap" }}>
          <div style={{ display: "grid", gap: 5, minWidth: 260, flex: "1 1 520px" }}>
            <div style={{ fontSize: "0.62rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 700 }}>
              What Dawo will watch
            </div>
            <div style={{ fontSize: "1rem", lineHeight: 1.35, color: "var(--text)", fontWeight: 700 }}>
              The record is now a set of monitoring jobs, not a note.
            </div>
            <div style={{ fontSize: "0.78rem", color: "var(--text-2)", lineHeight: 1.6, maxWidth: "72ch" }}>
              {needsRecord
                ? `Finish the ${needsRecord.label.toLowerCase()} before treating this as fully watchable.`
                : reviewCount
                  ? `${reviewCount} item${reviewCount === 1 ? "" : "s"} should be reviewed as data improves, but Dawo has enough to monitor the decision.`
                  : "Dawo has the decision, route, watch rules, thresholds, and evidence context needed to monitor this record."}
            </div>
          </div>
        </div>

        <div style={{ display: "grid", gap: 8, gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))" }}>
          {items.map((item) => (
            <div key={item.label} style={{
              display: "grid",
              gap: 6,
              minWidth: 0,
              border: "1px solid var(--border-soft, var(--border))",
              borderLeft: `3px solid ${monitoringTone(item.status)}`,
              borderRadius: 8,
              background: "var(--card2)",
              padding: "10px 11px",
            }}>
              <div style={{ display: "flex", gap: 8, justifyContent: "space-between", alignItems: "center" }}>
                <span style={{ fontSize: "0.62rem", letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 700 }}>{item.label}</span>
                <span style={{
                  border: `1px solid ${monitoringTone(item.status)}`,
                  borderRadius: 999,
                  color: monitoringTone(item.status),
                  padding: "2px 6px",
                  fontSize: "0.61rem",
                  fontWeight: 760,
                  whiteSpace: "nowrap",
                }}>
                  {monitoringStatusLabel(item.status)}
                </span>
              </div>
              <div style={{ color: "var(--text)", fontSize: "0.84rem", fontWeight: 700, lineHeight: 1.3 }}>{item.title}</div>
              <div style={{ color: "var(--text-2)", fontSize: "0.74rem", lineHeight: 1.45 }}>{item.body}</div>
            </div>
          ))}
        </div>
      </div>
    </Card>
  );
}

function Trigger({ title, body }: { title: string; body: string }) {
  return (
    <Card>
      <div style={{ padding: "16px 20px", display: "grid", gap: 6 }}>
        <div style={{ fontSize: "0.8rem", fontWeight: 600, color: "var(--text)" }}>{title}</div>
        <div style={{ fontSize: "0.78rem", color: "var(--text-2)", lineHeight: 1.65, maxWidth: "66ch" }}>{body}</div>
      </div>
    </Card>
  );
}

function PortfolioWatchFacts({
  route,
  concentration,
  currency,
}: {
  route?: TransitionPath | null;
  concentration?: TrueConcentration | null;
  currency: string;
}) {
  const items: { title: string; body: string }[] = [];
  if (concentration?.ok && concentration.notable && concentration.symbol) {
    items.push({
      title: `${concentration.symbol} concentration`,
      body: `All-in exposure was ${pct(concentration.combined_weight ?? concentration.broker_weight, 1)} when this plan was written. Reopen the plan if grants, fund look-through, or price moves take it back above the chosen comfort level.`,
    });
  }
  if (route?.lots_approaching_long_term?.length) {
    const soonest = route.lots_approaching_long_term
      .slice()
      .sort((a, b) => a.days_to_long_term - b.days_to_long_term)[0];
    items.push({
      title: "Tax-lot date",
      body: `${soonest.symbol} has a lot crossing into long-term treatment in ${soonest.days_to_long_term} days; ${money(soonest.market_value, currency)} is tied to that timing.`,
    });
  }
  const lossesToProtect = route?.wash_sales?.losses_to_protect ?? [];
  if (lossesToProtect.length > 0) {
    const atStake = lossesToProtect.reduce((sum, item) => sum + Math.abs(item.loss_at_stake ?? 0), 0);
    items.push({
      title: route?.wash_sales?.rule ?? "Loss-sale window",
      body: `${money(atStake, currency)} of losses depend on keeping the clean window intact. Reopen the plan before any repurchase inside that window.`,
    });
  }
  const excludedLots = route?.currency?.excluded_lots ?? [];
  if (excludedLots.length > 0) {
    items.push({
      title: "Missing currency lots",
      body: `${excludedLots.length} lot${excludedLots.length === 1 ? "" : "s"} were excluded from currency conversion. Reprice the route when their native currency or basis is fixed.`,
    });
  }
  const appliedRules = route?.cross_border_flags?.filter((flag) => flag.applied !== false) ?? [];
  if (appliedRules.length > 0) {
    items.push({
      title: "Personal tax rules",
      body: `${appliedRules.length} residence or cross-border rule${appliedRules.length === 1 ? "" : "s"} applied to this route. Reopen if residence, filing status, or account location changes.`,
    });
  }

  if (items.length === 0) return null;

  return (
    <Card>
      <div style={{ padding: "16px 20px", display: "grid", gap: 10 }}>
        <div style={{ fontSize: "0.62rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600 }}>
          From this portfolio and route
        </div>
        <div style={{ display: "grid", gap: 10 }}>
          {items.map((item) => (
            <div key={item.title} style={{ display: "grid", gap: 4, paddingBottom: 8, borderBottom: "1px solid var(--border-soft, var(--border))" }}>
              <div style={{ fontSize: "0.82rem", fontWeight: 650, color: "var(--text)" }}>{item.title}</div>
              <div style={{ fontSize: "0.78rem", color: "var(--text-2)", lineHeight: 1.65, maxWidth: "66ch" }}>{item.body}</div>
            </div>
          ))}
        </div>
      </div>
    </Card>
  );
}
