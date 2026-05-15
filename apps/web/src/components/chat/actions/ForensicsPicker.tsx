"use client";

/**
 * ForensicsPicker — multi-symbol picker for the "Forensics" tool
 * shortcut.
 *
 * Replaces the prefill-only behavior where clicking "Forensics" sent
 * "Run forensic checks on my holdings" and left the LLM to figure out
 * which symbols. Now: pick the specific holdings you want to check.
 *
 * The forensic_check tool runs per-symbol, so the LLM will call it
 * once for each picked symbol. The chat renders one ForensicResultCard
 * per response.
 */

import React, { useState } from "react";
import type { ActionPickerProps } from "./types";
import { ActionPanelShell, Chip } from "./StressTestPicker";
import { EmptyState } from "./WhatIfBuilder";

export type ForensicsPickerProps = ActionPickerProps & {
  holdings: { symbol: string; weight?: number | null }[];
};

const MAX_DEFAULT = 8;

export function ForensicsPicker({ onSubmit, onClose, holdings }: ForensicsPickerProps) {
  const sortedHoldings = [...holdings].sort(
    (a, b) => (b.weight ?? 0) - (a.weight ?? 0),
  );
  // Default: top-N holdings selected. Avoids overwhelming a portfolio with
  // 30+ tickers, which would make the LLM run 30 sequential tool calls.
  const [selected, setSelected] = useState<Set<string>>(
    () => new Set(sortedHoldings.slice(0, MAX_DEFAULT).map((h) => h.symbol)),
  );

  const toggle = (sym: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(sym)) next.delete(sym);
      else next.add(sym);
      return next;
    });
  };

  const submit = () => {
    const symbols = sortedHoldings
      .filter((h) => selected.has(h.symbol))
      .map((h) => h.symbol);
    if (symbols.length === 0) return;
    const list =
      symbols.length === 1
        ? symbols[0]
        : symbols.slice(0, -1).join(", ") + " and " + symbols[symbols.length - 1];
    const prompt = `Run forensic checks on ${list}. Flag any concerning Beneish, Piotroski, or Altman scores, plus quality-of-earnings issues like accruals or cash conversion.`;
    onSubmit(prompt);
  };

  return (
    <ActionPanelShell
      title="Forensic checks"
      hint={
        sortedHoldings.length > 0
          ? `Pick which holdings to check. ${selected.size} selected.`
          : "Add holdings first."
      }
      onClose={onClose}
      onSubmit={submit}
      submitLabel="Run checks →"
      submitDisabled={selected.size === 0}
    >
      {sortedHoldings.length === 0 ? (
        <EmptyState>
          Add some holdings (CSV upload or broker connect) and the forensic
          picker will let you pick which symbols to check.
        </EmptyState>
      ) : (
        <div style={{ display: "flex", flexWrap: "wrap", gap: 6, maxHeight: 120, overflowY: "auto" }}>
          {sortedHoldings.map((h) => (
            <Chip
              key={h.symbol}
              label={h.symbol}
              active={selected.has(h.symbol)}
              onClick={() => toggle(h.symbol)}
            />
          ))}
        </div>
      )}
    </ActionPanelShell>
  );
}
