"use client";

import React from "react";
import { SPACE, TYPE } from "@/components/ds/tokens";
import { Card } from "./shared";
import { REPLACEMENT_CHOICES, type ReplacementMode } from "./PlanDecisionImpact";

export function ReplacementChoicePanel({
  value,
  onChange,
  disabled = false,
}: {
  value: ReplacementMode;
  onChange: (mode: ReplacementMode) => void;
  disabled?: boolean;
}) {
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
                  gap: 4,
                  opacity: disabled ? 0.6 : 1,
                }}
              >
                <span style={{ ...TYPE.bodyStrong, color: active ? "var(--accent-text)" : "var(--text)" }}>{choice.label}</span>
                <span style={{ ...TYPE.caption, fontSize: "0.76rem", lineHeight: 1.45 }}>{choice.body}</span>
              </button>
            );
          })}
        </div>
      </div>
    </Card>
  );
}
