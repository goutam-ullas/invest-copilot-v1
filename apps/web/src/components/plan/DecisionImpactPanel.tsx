"use client";

import React from "react";
import { SPACE, TYPE } from "@/components/ds/tokens";
import { Card, Caveat, money, pct, signedPct } from "./shared";
import type { PlanDecisionImpact } from "./PlanDecisionImpact";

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
  const symbol = impact.symbol ?? "this holding";
  const evidence = impact.evidence;
  const hidden = impact.hidden;

  return (
    <Card>
      <div style={{ display: "grid", gap: SPACE.md }}>
        <div style={{ display: "flex", justifyContent: "space-between", gap: SPACE.md, alignItems: "baseline", flexWrap: "wrap" }}>
          <div style={{ display: "grid", gap: 4 }}>
            <div style={TYPE.microLabel}>If you do this</div>
            <div style={{ ...TYPE.bodyStrong, fontSize: "1rem" }}>
              {moved
                ? `${symbol} moves from ${pct(impact.currentWeight, 1)} to ${pct(impact.targetWeight, 1)}.`
                : `${symbol} stays at ${pct(impact.currentWeight, 1)} unless you choose a lower target.`}
            </div>
          </div>
          {loading && <div style={{ ...TYPE.caption, color: "var(--muted)" }}>Refreshing insights...</div>}
        </div>

        <div style={{ display: "grid", gap: 8, gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))" }}>
          <ImpactTile
            label="Dollars kept"
            value={money(impact.dollarsKept, impact.currency)}
            detail={moved ? `${money(impact.dollarsReduced, impact.currency)} would be freed up` : "No sale implied yet"}
          />
          <ImpactTile
            label="30% name drawdown"
            value={`${signedPct(impact.drawdownBefore, 1)} -> ${signedPct(impact.drawdownAfter, 1)}`}
            detail="Estimated portfolio hit from this one name"
            tone={moved ? "good" : "neutral"}
          />
          <ImpactTile
            label="Tax cost at target"
            value={moved && impact.taxPoint ? money(impact.taxPoint.total_cost, impact.currency) : "—"}
            detail={impact.taxPoint && moved
              ? `${money(impact.taxPoint.sell_value, impact.currency)} sale; ${pct(impact.taxCoverage, 0)} lot coverage`
              : "Choose a lower size to price a sale"}
            tone={impact.taxPoint && moved ? "warn" : "neutral"}
          />
          <ImpactTile
            label="Replacement intent"
            value={impact.replacement.label}
            detail={impact.replacement.read}
            tone={impact.replacement.tone}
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

        {impact.dataGaps.length > 0 && (
          <Caveat>
            Still waiting on {impact.dataGaps.join(", ")}. The decision can be drafted now, but those data gaps should be resolved before saving the final record.
          </Caveat>
        )}
      </div>
    </Card>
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
