"use client";

import React from "react";
import { SPACE, TYPE } from "@/components/ds/tokens";
import type { WorkspaceDecisionCandidate } from "@/lib/workspaceOrganizer";
import { Card, pct } from "./shared";

function options(current: number): Array<{ label: string; value: number }> {
  const raw = [
    { label: "Keep current", value: current },
    { label: "Reduce 5 pts", value: Math.max(0, current - 0.05) },
    { label: "30%", value: 0.3 },
    { label: "25%", value: 0.25 },
    { label: "20%", value: 0.2 },
    { label: "15%", value: 0.15 },
  ].filter((option) => option.value <= current + 0.0005);
  const seen = new Set<number>();
  return raw.filter((option) => {
    const key = Math.round(option.value * 1000);
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

export function ClusterSizeControl({
  candidate,
  currentWeight,
  value,
  onChange,
  onPrice,
  pricing = false,
  canPrice = false,
}: {
  candidate: WorkspaceDecisionCandidate;
  currentWeight: number;
  value: number | null;
  onChange: (value: number) => void;
  onPrice: () => void;
  pricing?: boolean;
  canPrice?: boolean;
}) {
  const selected = Math.max(0, Math.min(currentWeight, value ?? currentWeight));
  const reduction = Math.max(0, currentWeight - selected);
  return (
    <Card>
      <div style={{ display: "grid", gap: SPACE.md }}>
        <div style={{ display: "grid", gap: 4 }}>
          <div style={TYPE.microLabel}>Combined exposure target</div>
          <div style={{ ...TYPE.bodyStrong, fontSize: "1rem", lineHeight: 1.4 }}>
            After this decision, I want {candidate.title.split("·")[0]?.trim() || "this cluster"} near {pct(selected, 1)} of the portfolio.
          </div>
          <div style={{ ...TYPE.caption, maxWidth: "72ch", lineHeight: 1.55 }}>
            This target applies only to {candidate.symbols.join(", ")}. Dawo preserves their current proportions and prices reductions in those names; it does not impose a limit on unrelated holdings.
          </div>
        </div>

        <div style={{ display: "flex", gap: 7, flexWrap: "wrap" }}>
          {options(currentWeight).map((option) => {
            const active = Math.abs(option.value - selected) < 0.002;
            return (
              <button
                key={`${option.label}-${option.value}`}
                type="button"
                onClick={() => onChange(option.value)}
                style={{
                  appearance: "none",
                  border: `1px solid ${active ? "var(--accent)" : "var(--border)"}`,
                  borderRadius: 7,
                  background: active ? "var(--accent-bg, rgba(26,143,212,0.12))" : "transparent",
                  color: active ? "var(--accent-text)" : "var(--text-2)",
                  padding: "6px 10px",
                  fontSize: "0.74rem",
                  fontWeight: active ? 740 : 600,
                  cursor: "pointer",
                }}
              >
                {option.label}
              </button>
            );
          })}
        </div>

        <div style={{ display: "grid", gap: SPACE.sm }}>
          <input
            type="range"
            min={0}
            max={Math.round(currentWeight * 100)}
            step={1}
            value={Math.round(selected * 100)}
            onChange={(event) => onChange(Number(event.target.value) / 100)}
            aria-label="Combined cluster target as percent of portfolio"
            style={{ width: "100%", accentColor: "var(--accent)" }}
          />
          <div style={{ display: "flex", justifyContent: "space-between", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
            <span style={{ ...TYPE.caption, ...TYPE.numeric }}>
              Current {pct(currentWeight, 1)} · {reduction > 0.0005 ? `reduce by ${pct(reduction, 1)}` : "hold combined size"}
            </span>
            <label style={{ display: "flex", gap: 5, alignItems: "center", ...TYPE.caption }}>
              <span>Target</span>
              <input
                type="number"
                min={0}
                max={Math.round(currentWeight * 100)}
                step={1}
                value={Math.round(selected * 100)}
                onChange={(event) => onChange(Math.min(currentWeight, Math.max(0, Number(event.target.value) / 100)))}
                style={{ width: 58, background: "var(--input-bg, var(--card2))", color: "var(--text)", border: "1px solid var(--border)", borderRadius: 6, padding: "3px 7px", fontSize: "0.76rem", fontVariantNumeric: "tabular-nums", textAlign: "right" }}
                aria-label="Combined cluster target number"
              />
              <span>%</span>
            </label>
          </div>
        </div>

        <button
          type="button"
          onClick={onPrice}
          disabled={!canPrice || pricing}
          style={{ justifySelf: "start", border: "1px solid var(--accent-border, rgba(26,143,212,0.32))", background: "var(--accent)", color: "#fff", borderRadius: 8, padding: "8px 13px", fontSize: "0.78rem", fontWeight: 760, cursor: canPrice && !pricing ? "pointer" : "not-allowed", opacity: canPrice && !pricing ? 1 : 0.55 }}
        >
          {pricing ? "Preparing this target..." : reduction > 0.0005 ? `Price the ${pct(selected, 0)} cluster target` : "Record this combined size"}
        </button>
      </div>
    </Card>
  );
}
