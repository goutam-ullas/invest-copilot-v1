"use client";

import React from "react";
import { SPACE, TYPE } from "@/components/ds/tokens";
import { Card, Caveat, money, pct, signedPct } from "./shared";
import type { PlanDecisionImpact } from "./PlanDecisionImpact";
import { makeRankedInsight, type RankedInsight } from "@/lib/insightPolicy";
import { InsightFeedback } from "@/components/insights/InsightFeedback";

function toneColor(tone: "good" | "warn" | "bad" | "neutral" | undefined): string {
  if (tone === "good") return "var(--tone-good)";
  if (tone === "warn") return "var(--tone-warn)";
  if (tone === "bad") return "var(--tone-bad)";
  return "var(--text-2)";
}

function driverLevel(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return "—";
  return `${value > 0 ? "+" : ""}${(value * 100).toFixed(0)}%`;
}

function listNames(names: Array<{ symbol: string; weight: number; correlation?: number }>, limit = 3): string {
  if (!names.length) return "none found";
  return names.slice(0, limit).map((item) => item.symbol).join(", ");
}

function decisionDeltaInsight(impact: PlanDecisionImpact): RankedInsight {
  const moved = (impact.movedWeight ?? 0) > 0.0005;
  const added = (impact.addWeight ?? 0) > 0.0005;
  const symbol = impact.symbol ?? "this holding";
  const riskReduction = impact.drawdownBefore != null && impact.drawdownAfter != null
    ? Math.max(0, Math.abs(impact.drawdownBefore) - Math.abs(impact.drawdownAfter))
    : null;
  const relatedExposure = impact.hidden.themeWeight ?? impact.hidden.correlatedWeight;

  if (added) {
    return makeRankedInsight({
      id: `decision:${symbol}:add:${impact.targetWeight ?? "draft"}`,
      headline: relatedExposure
        ? `Adding ${money(impact.dollarsAdded, impact.currency)} to ${symbol} also adds to a ${pct(relatedExposure, 1)} related-exposure cluster.`
        : `Adding ${money(impact.dollarsAdded, impact.currency)} to ${symbol} has no funding source yet.`,
      whyItMatters: relatedExposure
        ? "The position may look like one company, but the portfolio is already carrying the same underlying bet elsewhere."
        : "The target is not a complete decision until Dawo can show what is sold, diluted, or replaced to fund it.",
      context: `${symbol} would move from ${pct(impact.currentWeight, 1)} to ${pct(impact.targetWeight, 1)}.`,
      dimensions: {
        novelty: relatedExposure ? 0.88 : 0.6,
        materiality: Math.min(1, (impact.addWeight ?? 0) / 0.15),
        decisionLeverage: 0.94,
        confidence: relatedExposure ? 0.76 : 0.9,
        obviousness: relatedExposure ? 0.05 : 0.2,
      },
    });
  }
  if (moved) {
    return makeRankedInsight({
      id: `decision:${symbol}:trim:${impact.targetWeight ?? "draft"}`,
      headline: impact.taxPoint
        ? riskReduction != null
          ? `An estimated ${money(impact.taxPoint.total_cost, impact.currency)} frees ${money(impact.dollarsReduced, impact.currency)} and removes ${pct(riskReduction, 1)} of a 30% ${symbol} shock.`
          : `An estimated ${money(impact.taxPoint.total_cost, impact.currency)} frees ${money(impact.dollarsReduced, impact.currency)} from ${symbol}.`
        : `This target frees ${money(impact.dollarsReduced, impact.currency)}, but the cost cannot be trusted until the tax lots are complete.`,
      whyItMatters: relatedExposure
        ? `${pct(relatedExposure, 1)} remains tied to related exposure, so trimming ${symbol} alone may not remove the portfolio's underlying bet.`
        : `The remaining question is whether ${impact.replacement.label.toLowerCase()} is the right destination for the released capital.`,
      context: `${symbol} would move from ${pct(impact.currentWeight, 1)} to ${pct(impact.targetWeight, 1)}.`,
      dimensions: {
        novelty: impact.taxPoint ? 0.93 : 0.72,
        materiality: Math.min(1, (impact.movedWeight ?? 0) / 0.15),
        decisionLeverage: 0.98,
        confidence: impact.taxPoint ? Math.max(0.55, impact.taxCoverage ?? 0.7) : 0.48,
        obviousness: 0.02,
      },
    });
  }
  return makeRankedInsight({
    id: `decision:${symbol}:unchanged`,
    headline: `The current target changes neither capital nor portfolio risk from ${symbol}.`,
    whyItMatters: "Move the target to compare a real decision; otherwise this remains a review of the existing position.",
    context: `${symbol} remains ${pct(impact.currentWeight, 1)} of the portfolio.`,
    dimensions: {
      novelty: 0.22,
      materiality: 0.18,
      decisionLeverage: 0.58,
      confidence: 0.98,
      obviousness: 0.72,
    },
  });
}

type DecisionChecklistItem = {
  label: string;
  status: "supported" | "needs_work" | "watch" | "neutral";
  value: string;
  body: string;
};

function checklistTone(status: DecisionChecklistItem["status"]): "good" | "warn" | "bad" | "neutral" {
  if (status === "supported") return "good";
  if (status === "needs_work") return "bad";
  if (status === "watch") return "warn";
  return "neutral";
}

function checklistStatusLabel(status: DecisionChecklistItem["status"]): string {
  if (status === "supported") return "Supported";
  if (status === "needs_work") return "Needs work";
  if (status === "watch") return "Watch";
  return "Not active";
}

function decisionChecklist(impact: PlanDecisionImpact): DecisionChecklistItem[] {
  const moved = (impact.movedWeight ?? 0) > 0.0005;
  const added = (impact.addWeight ?? 0) > 0.0005;
  const changed = moved || added;
  const deliberateHold = impact.targetSelected && !changed;
  const evidence = impact.evidence;
  const hidden = impact.hidden;
  const hasHiddenExposure = Boolean(hidden.themeWeight || hidden.correlatedWeight);
  const researchStatus: DecisionChecklistItem["status"] =
    evidence.tone === "good" ? "supported" : evidence.tone === "bad" ? "needs_work" : "watch";
  const routeStatus: DecisionChecklistItem["status"] = added
    ? "needs_work"
    : moved
      ? impact.taxPoint ? "watch" : "needs_work"
      : "neutral";
  const replacementStatus: DecisionChecklistItem["status"] = added
    ? "needs_work"
    : moved
      ? impact.replacement.scenario?.mode === "custom_mix"
        ? "watch"
        : impact.replacement.scenario?.candidates.length || impact.replacement.scenario?.mode === "cash"
          ? "supported"
          : "watch"
      : "neutral";
  const recordStatus: DecisionChecklistItem["status"] = !impact.targetSelected
    ? "neutral"
    : impact.dataGaps.length > 0
      ? "watch"
      : "supported";

  return [
    {
      label: "Research",
      status: researchStatus,
      value: evidence.hasUserView ? "View saved" : evidence.tone === "good" ? "Read clears" : evidence.tone === "bad" ? "Read weak" : "Read needed",
      body: evidence.detail,
    },
    {
      label: added ? "Funding source" : moved ? "Route math" : "Target",
      status: routeStatus,
      value: added
        ? money(impact.dollarsAdded, impact.currency)
        : moved && impact.taxPoint
          ? money(impact.taxPoint.total_cost, impact.currency)
          : moved
            ? "Missing lots"
            : "No trade",
      body: added
        ? "Choose where the added capital comes from before this can be a trusted plan."
        : moved && impact.taxPoint
          ? `Sale math is visible for ${money(impact.taxPoint.sell_value, impact.currency)} sold; tax coverage is ${pct(impact.taxCoverage, 0)}.`
          : moved
            ? "The target implies selling, but the tax-cost map is not complete enough yet."
            : "The target equals the current size, so there is nothing to route yet.",
    },
    {
      label: "Related exposure",
      status: hasHiddenExposure ? "watch" : "supported",
      value: hidden.themeWeight
        ? pct(hidden.themeWeight, 1)
        : hidden.correlatedWeight
          ? pct(hidden.correlatedWeight, 1)
          : "No cluster",
      body: hidden.themeWeight
        ? `${hidden.themeLabel ?? "The theme"} still matters; inspect ${hidden.themeTopHoldings.slice(0, 3).join(", ") || "the related names"}.`
        : hidden.correlatedWeight
          ? `${listNames(hidden.correlatedNames)} move closely enough that the single-name target may understate the real exposure.`
          : "No theme or correlation cluster is currently driving this decision.",
    },
    {
      label: added ? "Add discipline" : moved ? "Replacement" : deliberateHold ? "No-change case" : "Target",
      status: replacementStatus,
      value: added
        ? "Source first"
        : moved
          ? impact.replacement.label
          : deliberateHold
            ? "Current size retained"
            : "Choose a size",
      body: added
        ? "Increasing the largest name should be paired with a funding source and a read that supports more size."
        : moved
          ? impact.replacement.read
          : deliberateHold
            ? "The target matches today’s size. Record why keeping it is intentional and what would reopen the decision."
            : "Set a target size to turn this from a review into a decision record.",
    },
    {
      label: "Decision record",
      status: recordStatus,
      value: !impact.targetSelected ? "Choose a target" : impact.dataGaps.length ? `Resolve ${impact.dataGaps.length} gaps` : "Ready to record",
      body: !impact.targetSelected
        ? "Choose a target before saving; otherwise Dawo only knows you reviewed the position."
        : impact.dataGaps.length
          ? `Resolve or acknowledge ${impact.dataGaps.join(", ")} before treating this as final.`
          : deliberateHold
            ? "The current size can become a saved decision once its reason and revisit conditions are written."
            : "The decision has enough context to become a saved watch record.",
    },
  ];
}

function nextActionFromChecklist(impact: PlanDecisionImpact, items: DecisionChecklistItem[]): string {
  const moved = (impact.movedWeight ?? 0) > 0.0005;
  const added = (impact.addWeight ?? 0) > 0.0005;
  const blocker = items.find((item) => item.status === "needs_work");
  if (blocker) {
    if (blocker.label === "Research") return "Open the read before saving this target.";
    if (blocker.label === "Funding source") return "Use the mix lab to choose what funds the increase.";
    if (blocker.label === "Route math") return "Load tax lots before trusting the route cost.";
    return blocker.body;
  }
  if (added) return "If the read supports more size, model the funding source in the mix lab next.";
  if (moved) return "Compare the replacement intent, then price the route.";
  if (impact.targetSelected) return "Record why the current size remains intentional and what would make you revisit it.";
  return "Move the target to test an increase, reduction, or deliberate no-change record.";
}

export function DecisionImpactPanel({
  impact,
  loading = false,
  onOpenResearch,
}: {
  impact: PlanDecisionImpact;
  loading?: boolean;
  onOpenResearch?: (symbol: string) => void;
}) {
  const moved = (impact.movedWeight ?? 0) > 0.0005;
  const added = (impact.addWeight ?? 0) > 0.0005;
  const symbol = impact.symbol ?? "this holding";
  const evidence = impact.evidence;
  const hidden = impact.hidden;
  const insight = decisionDeltaInsight(impact);
  const checklist = decisionChecklist(impact);
  const nextAction = nextActionFromChecklist(impact, checklist);

  return (
    <Card>
      <div style={{ display: "grid", gap: SPACE.md }}>
        <div style={{ display: "flex", justifyContent: "space-between", gap: SPACE.md, alignItems: "baseline", flexWrap: "wrap" }}>
          <div style={{ display: "grid", gap: 4 }}>
            <div style={TYPE.microLabel}>What Dawo found</div>
            <div style={{ ...TYPE.bodyStrong, fontSize: "1rem" }}>
              {insight.headline}
            </div>
            <div style={{ ...TYPE.caption, lineHeight: 1.55, maxWidth: "72ch" }}>
              {insight.whyItMatters}
            </div>
            {insight.context && <div style={{ ...TYPE.caption, color: "var(--muted)" }}>{insight.context}</div>}
            <InsightFeedback insightId={insight.id} surface="decisions" score={insight.score} />
          </div>
          {loading && <div style={{ ...TYPE.caption, color: "var(--muted)" }}>Refreshing insights...</div>}
        </div>

        <DecisionReadout items={checklist} nextAction={nextAction} />

        <div style={{ display: "grid", gap: 8, gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))" }}>
          <ImpactTile
            label={added ? "Dollars to add" : "Dollars kept"}
            value={added ? money(impact.dollarsAdded, impact.currency) : money(impact.dollarsKept, impact.currency)}
            detail={added
              ? `${money(impact.dollarsKept, impact.currency)} would be held in this name after the add`
              : moved
                ? `${money(impact.dollarsReduced, impact.currency)} would be freed up`
                : "No trade implied yet"}
          />
          <ImpactTile
            label="30% name drawdown"
            value={`${signedPct(impact.drawdownBefore, 1)} -> ${signedPct(impact.drawdownAfter, 1)}`}
            detail="Estimated portfolio hit from this one name"
            tone={moved ? "good" : "neutral"}
          />
          <ImpactTile
            label={added ? "Add path" : "Tax cost at target"}
            value={added ? money(impact.dollarsAdded, impact.currency) : moved && impact.taxPoint ? money(impact.taxPoint.total_cost, impact.currency) : "—"}
            detail={added
              ? "No sale tax is created, but the add should be tested against research support, cash source, and related exposure."
              : impact.taxPoint && moved
                ? `${money(impact.taxPoint.sell_value, impact.currency)} sale; ${pct(impact.taxCoverage, 0)} lot coverage`
                : "Choose a lower size to price a sale"}
            tone={added ? "warn" : impact.taxPoint && moved ? "warn" : "neutral"}
          />
          <ImpactTile
            label={moved ? "Replacement intent" : "Whole-mix check"}
            value={added ? "Model the source of the add" : moved ? impact.replacement.label : "Test the portfolio shape"}
            detail={added
              ? `Decide where the extra ${money(impact.dollarsAdded, impact.currency)} should come from, and whether the whole portfolio still behaves the way you want.`
              : moved
                ? impact.replacement.read
                : "No trade is implied yet. Use the mix lab if the decision is about the whole portfolio, not only this name."}
            tone={added ? "warn" : moved ? impact.replacement.tone : "neutral"}
          />
        </div>

        <div style={{ display: "grid", gap: SPACE.md, gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))" }}>
          <InsightBlock
            label="Research support"
            title={evidence.label}
            body={evidence.detail}
            tone={evidence.tone}
            footer={evidence.driverLabel
              ? `${evidence.driverLabel}: needs ${driverLevel(evidence.priceNeeds)} · trend ${driverLevel(evidence.trend)} · print ${driverLevel(evidence.lastPrint)}`
              : undefined}
            action={impact.symbol && onOpenResearch ? {
              label: `Open ${impact.symbol} research`,
              onClick: () => onOpenResearch(impact.symbol!),
            } : undefined}
          />

          <InsightBlock
            label="Hidden exposure"
            title={hidden.themeWeight
              ? `${pct(hidden.themeWeight, 1)} tied to ${hidden.themeLabel}`
              : hidden.correlatedWeight
                ? `${pct(hidden.correlatedWeight, 1)} in highly correlated names`
                : "No hidden cluster found yet"}
            body={hidden.themeWeight
              ? `Top names in this theme: ${hidden.themeTopHoldings.slice(0, 4).join(", ") || "not listed"}.`
              : hidden.correlatedWeight
                ? `Closest names found in the correlation matrix: ${listNames(hidden.correlatedNames)}.`
                : hidden.sectorWeight
                  ? `${pct(hidden.sectorWeight, 1)} is in ${hidden.sectorLabel}; theme/correlation data is still filling in.`
                  : "Dawo will use x-ray, theme and correlation data when available."}
            tone={hidden.themeWeight || hidden.correlatedWeight ? "warn" : "neutral"}
            footer={hidden.correlatedNames.length
              ? `Correlation cluster: ${hidden.correlatedNames.slice(0, 3).map((n) => `${n.symbol} ${(n.correlation * 100).toFixed(0)}%`).join(" · ")}`
              : undefined}
          />
        </div>

        {moved && impact.replacement.scenario && (
          <ReplacementDesignBlock
            impact={impact}
            onOpenResearch={onOpenResearch}
          />
        )}

        {impact.dataGaps.length > 0 && (
          <Caveat>
            Still waiting on {impact.dataGaps.join(", ")}. The decision can be drafted now, but those data gaps should be resolved before saving the final record.
          </Caveat>
        )}
      </div>
    </Card>
  );
}

function DecisionReadout({
  items,
  nextAction,
}: {
  items: DecisionChecklistItem[];
  nextAction: string;
}) {
  return (
    <div style={{
      display: "grid",
      gap: 10,
      border: "1px solid var(--border)",
      borderRadius: 8,
      padding: "11px",
      background: "var(--card2)",
    }}>
      <div style={{ display: "flex", gap: 10, alignItems: "baseline", justifyContent: "space-between", flexWrap: "wrap" }}>
        <div>
          <div style={TYPE.microLabel}>Decision readout</div>
          <div style={{ ...TYPE.bodyStrong, marginTop: 3 }}>What Dawo can trust, and what still needs a choice.</div>
        </div>
        <div style={{ ...TYPE.caption, color: "var(--accent-text)", fontWeight: 700, maxWidth: 520, lineHeight: 1.45 }}>
          Next: {nextAction}
        </div>
      </div>
      <div style={{ display: "grid", gap: 8, gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))" }}>
        {items.map((item) => (
          <DecisionReadoutItem key={item.label} item={item} />
        ))}
      </div>
    </div>
  );
}

function DecisionReadoutItem({ item }: { item: DecisionChecklistItem }) {
  const tone = checklistTone(item.status);
  return (
    <div style={{
      display: "grid",
      gap: 5,
      border: "1px solid var(--border-soft)",
      borderRadius: 8,
      padding: "9px 10px",
      background: "var(--surface)",
      minWidth: 0,
    }}>
      <div style={{ display: "flex", gap: 6, justifyContent: "space-between", alignItems: "center" }}>
        <span style={TYPE.microLabel}>{item.label}</span>
        <span style={{
          border: `1px solid ${toneColor(tone)}`,
          borderRadius: 999,
          color: toneColor(tone),
          padding: "2px 6px",
          fontSize: "0.62rem",
          fontWeight: 760,
          lineHeight: 1.15,
          whiteSpace: "nowrap",
        }}>
          {checklistStatusLabel(item.status)}
        </span>
      </div>
      <div style={{ ...TYPE.bodyStrong, ...TYPE.numeric, color: toneColor(tone), lineHeight: 1.25 }}>{item.value}</div>
      <div style={{ ...TYPE.caption, fontSize: "0.72rem", lineHeight: 1.38 }}>{item.body}</div>
    </div>
  );
}

function ReplacementDesignBlock({
  impact,
  onOpenResearch,
}: {
  impact: PlanDecisionImpact;
  onOpenResearch?: (symbol: string) => void;
}) {
  const scenario = impact.replacement.scenario;
  if (!scenario) return null;
  const facts = [
    scenario.afterThemeWeight != null ? { label: "Theme after", value: pct(scenario.afterThemeWeight, 1) } : null,
    scenario.afterCorrelatedWeight != null ? { label: "Correlated outside name", value: pct(scenario.afterCorrelatedWeight, 1) } : null,
    scenario.afterCashWeight != null ? { label: "Cash after", value: pct(scenario.afterCashWeight, 1) } : null,
    scenario.afterEquityWeight != null ? { label: "Equity after", value: pct(scenario.afterEquityWeight, 1) } : null,
    scenario.evidenceBackedDollars != null ? { label: "Evidence-backed to inspect", value: money(scenario.evidenceBackedDollars, impact.currency) } : null,
  ].filter(Boolean) as { label: string; value: string }[];

  return (
    <div style={{
      display: "grid",
      gap: SPACE.md,
      border: "1px solid var(--border)",
      borderRadius: 8,
      padding: "12px",
      background: "var(--card2)",
    }}>
      <div style={{ display: "grid", gap: 4 }}>
        <div style={TYPE.microLabel}>Replacement design</div>
        <div style={{ ...TYPE.bodyStrong, color: toneColor(scenario.tone), lineHeight: 1.35 }}>{scenario.label}</div>
        <div style={{ ...TYPE.caption, lineHeight: 1.5 }}>{scenario.summary}</div>
      </div>

      {facts.length > 0 && (
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          {facts.map((fact) => (
            <span key={fact.label} style={{
              display: "inline-flex",
              gap: 5,
              alignItems: "baseline",
              border: "1px solid var(--border-soft)",
              borderRadius: 999,
              padding: "4px 8px",
              fontSize: "0.7rem",
              color: "var(--text-2)",
              background: "var(--surface)",
            }}>
              <span>{fact.label}</span>
              <b style={{ color: "var(--text)", fontVariantNumeric: "tabular-nums" }}>{fact.value}</b>
            </span>
          ))}
        </div>
      )}

      {(scenario.avoid.length > 0 || scenario.candidates.length > 0) && (
        <div style={{ display: "grid", gap: 8, gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))" }}>
          {scenario.avoid.length > 0 && (
            <div style={miniPanel}>
              <div style={TYPE.microLabel}>Avoid adding to</div>
              <div style={{ ...TYPE.caption, lineHeight: 1.5 }}>
                {scenario.avoid.slice(0, 6).join(", ")}
              </div>
            </div>
          )}
          {scenario.candidates.length > 0 && (
            <div style={miniPanel}>
              <div style={TYPE.microLabel}>Evidence-backed holdings to inspect</div>
              <div style={{ display: "grid", gap: 5 }}>
                {scenario.candidates.slice(0, 4).map((candidate) => (
                  <button
                    key={candidate.symbol}
                    type="button"
                    onClick={() => onOpenResearch?.(candidate.symbol)}
                    disabled={!onOpenResearch}
                    style={{
                      appearance: "none",
                      border: "none",
                      background: "transparent",
                      padding: 0,
                      textAlign: "left",
                      cursor: onOpenResearch ? "pointer" : "default",
                      display: "grid",
                      gap: 2,
                    }}
                  >
                    <span style={{ ...TYPE.bodyStrong, fontSize: "0.78rem" }}>
                      {candidate.symbol} <span style={{ ...TYPE.caption, fontSize: "0.72rem" }}>{candidate.weight != null ? pct(candidate.weight, 1) : ""}</span>
                    </span>
                    <span style={{ ...TYPE.caption, fontSize: "0.7rem", lineHeight: 1.35 }}>
                      {candidate.support}; {candidate.reason}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function ImpactTile({
  label,
  value,
  detail,
  tone = "neutral",
}: {
  label: string;
  value: React.ReactNode;
  detail: React.ReactNode;
  tone?: "good" | "warn" | "bad" | "neutral";
}) {
  return (
    <div style={{
      display: "grid",
      gap: 4,
      border: "1px solid var(--border)",
      borderRadius: 8,
      padding: "9px 10px",
      background: "var(--card2)",
    }}>
      <div style={TYPE.microLabel}>{label}</div>
      <div style={{ ...TYPE.bodyStrong, ...TYPE.numeric, color: toneColor(tone), lineHeight: 1.35 }}>{value}</div>
      <div style={{ ...TYPE.caption, fontSize: "0.74rem", lineHeight: 1.45 }}>{detail}</div>
    </div>
  );
}

function InsightBlock({
  label,
  title,
  body,
  tone,
  footer,
  action,
}: {
  label: string;
  title: string;
  body: string;
  tone: "good" | "warn" | "bad" | "neutral";
  footer?: string;
  action?: { label: string; onClick: () => void };
}) {
  return (
    <div style={{
      display: "grid",
      gap: 6,
      border: "1px solid var(--border)",
      borderLeft: `3px solid ${toneColor(tone)}`,
      borderRadius: 8,
      padding: "10px 12px",
      background: "var(--surface)",
    }}>
      <div style={TYPE.microLabel}>{label}</div>
      <div style={{ ...TYPE.bodyStrong, color: toneColor(tone), lineHeight: 1.35 }}>{title}</div>
      <div style={{ ...TYPE.caption, lineHeight: 1.5 }}>{body}</div>
      {footer && <div style={{ ...TYPE.caption, ...TYPE.numeric, fontSize: "0.72rem" }}>{footer}</div>}
      {action && (
        <button type="button" onClick={action.onClick} style={inlineButton}>
          {action.label} →
        </button>
      )}
    </div>
  );
}

const inlineButton: React.CSSProperties = {
  appearance: "none",
  border: "none",
  background: "transparent",
  color: "var(--accent-text)",
  padding: 0,
  justifySelf: "start",
  font: "inherit",
  fontSize: "0.76rem",
  fontWeight: 740,
  cursor: "pointer",
};

const miniPanel: React.CSSProperties = {
  display: "grid",
  gap: 6,
  border: "1px solid var(--border-soft)",
  borderRadius: 8,
  padding: "8px 9px",
  background: "var(--surface)",
};
