"use client";

/**
 * WhatIfBuilder — counterfactual scenario builder for the "What-if"
 * tool shortcut.
 *
 * Replaces the prefill-only behavior where clicking "What-if" typed
 * "What if I " into the input and left the user to write the rest in
 * natural language. Now: pick a position, an action, an amount →
 * submit assembles a fully-formed prompt the LLM routes to
 * `portfolio_what_if`.
 */

import React, { useState } from "react";
import type { ActionPickerProps } from "./types";
import { ActionPanelShell } from "./StressTestPicker";

type ActionKind = "sell" | "add" | "hedge";

const ACTION_VERBS: Record<ActionKind, string> = {
  sell: "sold",
  add: "added to my position in",
  hedge: "hedged",
};

export type WhatIfBuilderProps = ActionPickerProps & {
  holdings: { symbol: string; weight?: number | null }[];
};

export function WhatIfBuilder({ onSubmit, onClose, holdings }: WhatIfBuilderProps) {
  const sortedHoldings = [...holdings].sort((a, b) => (b.weight ?? 0) - (a.weight ?? 0));
  const [position, setPosition] = useState<string>(
    sortedHoldings[0]?.symbol || "PORTFOLIO",
  );
  const [action, setAction] = useState<ActionKind>("sell");
  const [amount, setAmount] = useState<number>(25);

  const noHoldings = sortedHoldings.length === 0;

  const submit = () => {
    const pct = Math.max(0, Math.min(100, amount));
    const verb = ACTION_VERBS[action];
    const target =
      position === "PORTFOLIO" ? "my entire portfolio's equity exposure" : position;
    const prompt =
      action === "hedge"
        ? `What if I hedged ${pct}% of my ${target} exposure (e.g. with index puts or a short)? Show portfolio P&L impact, concentration change, and cost of the hedge.`
        : `What if I ${verb} ${pct}% of ${target}? Show portfolio P&L impact, concentration change, sector rebalancing implications, and any tax considerations.`;
    onSubmit(prompt);
  };

  return (
    <ActionPanelShell
      title="What-if scenario"
      hint="Pick a position, an action, and an amount. Dawo simulates the change."
      onClose={onClose}
      onSubmit={submit}
      submitLabel="Run the simulation →"
      submitDisabled={noHoldings}
    >
      {noHoldings ? (
        <EmptyState>
          Add some holdings (CSV upload or broker connect) and the what-if
          builder will know which positions to test.
        </EmptyState>
      ) : (
        <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 6 }}>
          <span style={muted}>What if I</span>
          <Select
            value={action}
            onChange={(v) => setAction(v as ActionKind)}
            options={[
              { value: "sell", label: "sold" },
              { value: "add", label: "added" },
              { value: "hedge", label: "hedged" },
            ]}
          />
          <input
            type="number"
            value={amount}
            onChange={(e) => setAmount(Number(e.target.value) || 0)}
            min={0}
            max={100}
            step={5}
            style={numberInputStyle}
            aria-label="Amount in percent"
          />
          <span style={muted}>% of</span>
          <Select
            value={position}
            onChange={setPosition}
            options={[
              { value: "PORTFOLIO", label: "my whole portfolio" },
              ...sortedHoldings.map((h) => ({
                value: h.symbol,
                label:
                  h.symbol +
                  (typeof h.weight === "number" && h.weight > 0
                    ? ` (${(h.weight * 100).toFixed(1)}%)`
                    : ""),
              })),
            ]}
          />
        </div>
      )}
    </ActionPanelShell>
  );
}

// ─── small primitives ──────────────────────────────────────────────

function Select({
  value,
  onChange,
  options,
}: {
  value: string;
  onChange: (v: string) => void;
  options: { value: string; label: string }[];
}) {
  return (
    <select
      value={value}
      onChange={(e) => onChange(e.target.value)}
      style={{
        background: "rgba(255,255,255,0.04)",
        border: "1px solid var(--border, rgba(255,255,255,0.14))",
        borderRadius: 5,
        color: "var(--text)",
        padding: "3px 6px",
        fontSize: "0.78rem",
        fontFamily: "inherit",
      }}
    >
      {options.map((o) => (
        <option key={o.value} value={o.value}>
          {o.label}
        </option>
      ))}
    </select>
  );
}

const muted: React.CSSProperties = {
  color: "var(--muted)",
  fontSize: "0.78rem",
};

const numberInputStyle: React.CSSProperties = {
  background: "rgba(255,255,255,0.04)",
  border: "1px solid var(--border, rgba(255,255,255,0.14))",
  borderRadius: 5,
  color: "var(--text)",
  padding: "3px 6px",
  fontSize: "0.78rem",
  width: 56,
  textAlign: "right",
  fontFamily: "inherit",
};

export function EmptyState({ children }: { children: React.ReactNode }) {
  return (
    <div
      style={{
        fontSize: "0.78rem",
        color: "var(--muted)",
        lineHeight: 1.5,
        padding: "6px 0",
      }}
    >
      {children}
    </div>
  );
}
