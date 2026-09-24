"use client";

import React from "react";
import { SPACE, TYPE } from "@/components/ds/tokens";
import { Card, money, pct } from "./shared";
import { REPLACEMENT_CHOICES, type PlanDecisionImpact, type ReplacementMode, type ReplacementScenario } from "./PlanDecisionImpact";

export function ReplacementChoicePanel({
  value,
  onChange,
  disabled = false,
  impact,
}: {
  value: ReplacementMode;
  onChange: (mode: ReplacementMode) => void;
  disabled?: boolean;
  impact?: PlanDecisionImpact | null;
}) {
  const scenarioByMode = new Map((impact?.replacementScenarios ?? []).map((scenario) => [scenario.mode, scenario]));

  return (
    <Card>
      <div style={{ display: "grid", gap: SPACE.md }}>
        <div style={{ display: "grid", gap: 4 }}>
          <div style={TYPE.microLabel}>Replacement intent</div>
          <div style={{ ...TYPE.bodyStrong, lineHeight: 1.4 }}>
            If you reduce the largest position, what should the freed-up money do?
          </div>
        </div>
        <div style={{ display: "grid", gap: 8, gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))" }}>
          {REPLACEMENT_CHOICES.map((choice) => {
            const active = choice.key === value;
            const scenario = scenarioByMode.get(choice.key) ?? null;
            return (
              <button
                key={choice.key}
                type="button"
                disabled={disabled}
                onClick={() => onChange(choice.key)}
                style={{
                  appearance: "none",
                  textAlign: "left",
                  border: `1px solid ${active ? "var(--accent)" : "var(--border)"}`,
                  borderRadius: 8,
                  background: active ? "var(--accent-bg, rgba(26,143,212,0.12))" : "var(--card2)",
                  color: "var(--text)",
                  padding: "9px 10px",
                  cursor: disabled ? "not-allowed" : "pointer",
                  display: "grid",
                  gap: 7,
                  opacity: disabled ? 0.6 : 1,
                }}
              >
                <span style={{ ...TYPE.bodyStrong, color: active ? "var(--accent-text)" : "var(--text)" }}>{choice.label}</span>
                <span style={{ ...TYPE.caption, fontSize: "0.76rem", lineHeight: 1.45 }}>{choice.body}</span>
                {scenario && <ScenarioMini scenario={scenario} currency={impact?.currency ?? "USD"} />}
              </button>
            );
          })}
        </div>
      </div>
    </Card>
  );
}

function ScenarioMini({ scenario, currency }: { scenario: ReplacementScenario; currency: string }) {
  const candidates = scenario.candidates.slice(0, 2).map((candidate) => candidate.symbol).join(", ");
  const avoid = scenario.avoid.slice(0, 3).join(", ");
  return (
    <span style={{ display: "grid", gap: 5 }}>
      <span style={{ ...TYPE.caption, fontSize: "0.72rem", lineHeight: 1.4 }}>
        {scenario.summary}
      </span>
      <span style={{ display: "flex", gap: 5, flexWrap: "wrap" }}>
        {scenario.afterThemeWeight != null && <MiniFact label="Theme after" value={pct(scenario.afterThemeWeight, 1)} />}
        {scenario.afterCashWeight != null && scenario.mode === "cash" && <MiniFact label="Cash after" value={pct(scenario.afterCashWeight, 1)} />}
        {scenario.evidenceBackedDollars != null && <MiniFact label="Evidence-backed" value={money(scenario.evidenceBackedDollars, currency)} />}
      </span>
      {avoid && (
        <span style={{ ...TYPE.caption, fontSize: "0.7rem", lineHeight: 1.35 }}>
          Avoid adding to: {avoid}
        </span>
      )}
      {candidates && (
        <span style={{ ...TYPE.caption, fontSize: "0.7rem", lineHeight: 1.35 }}>
          Inspect: {candidates}
        </span>
      )}
    </span>
  );
}

function MiniFact({ label, value }: { label: string; value: string }) {
  return (
    <span style={{
      display: "inline-flex",
      gap: 4,
      border: "1px solid var(--border-soft)",
      borderRadius: 999,
      padding: "2px 6px",
      fontSize: "0.66rem",
      color: "var(--text-2)",
      background: "var(--surface)",
    }}>
      <span>{label}</span>
      <b style={{ color: "var(--text)", fontVariantNumeric: "tabular-nums" }}>{value}</b>
    </span>
  );
}
