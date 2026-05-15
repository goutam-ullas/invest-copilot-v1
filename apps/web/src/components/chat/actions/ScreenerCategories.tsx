"use client";

/**
 * ScreenerCategories — preset screen categories for the "Screen"
 * tool-shortcut button.
 *
 * Replaces the prefill-only behavior where clicking "Screen" set the
 * input to "Screen for stocks that " and left the user to articulate
 * the rest. Now: pick a preset (or fall through to free-text).
 */

import React, { useState } from "react";
import type { ActionPickerProps } from "./types";
import { ActionPanelShell, Chip } from "./StressTestPicker";

type Preset = { key: string; label: string; prompt: string };

const PRESETS: Preset[] = [
  {
    key: "quality_div",
    label: "Quality dividends",
    prompt:
      "Screen for high-quality dividend stocks: ≥3% yield, ≥10% ROIC, Piotroski ≥7, 5y+ dividend track record. Show top 10 with current yield and forward FCF cover.",
  },
  {
    key: "garp",
    label: "Growth at reasonable price",
    prompt:
      "Screen for GARP (growth at a reasonable price): EPS growth ≥15%, PEG <1.5, ROIC ≥12%, market cap >$5B. Show top 10 with growth rate, PEG, and recent revisions.",
  },
  {
    key: "deep_value",
    label: "Deep value",
    prompt:
      "Screen for deep-value stocks: P/E <12, P/B <1.5, FCF yield >7%, Altman Z >1.8 (no distress). Show top 10 with the multiple stack and Beneish M-score.",
  },
  {
    key: "momentum",
    label: "Momentum leaders",
    prompt:
      "Screen for momentum leaders: 6m return >15%, 12m return >25%, above 200-day MA, RSI 50-70 (not overbought). Show top 10 with relative strength vs S&P.",
  },
  {
    key: "defensive",
    label: "Defensive (low-beta)",
    prompt:
      "Screen for defensive stocks: beta <0.8, dividend yield >2%, market cap >$10B, max drawdown 2022 less than -15%. Show top 10 with beta and downside-capture ratio.",
  },
  {
    key: "missing",
    label: "Missing sectors",
    prompt:
      "Screen for quality stocks in sectors I'm under-exposed to. Identify my missing or underweight sectors first, then surface the best 5 names per missing sector by Piotroski + ROIC.",
  },
];

export function ScreenerCategories({ onSubmit, onClose }: ActionPickerProps) {
  const [selected, setSelected] = useState<string | null>(null);

  const submit = () => {
    if (!selected) return;
    const preset = PRESETS.find((p) => p.key === selected);
    if (preset) onSubmit(preset.prompt);
  };

  return (
    <ActionPanelShell
      title="Screen for stocks"
      hint="Pick a preset, or close this and type a free-form screen in the chat."
      onClose={onClose}
      onSubmit={submit}
      submitLabel="Run the screen →"
      submitDisabled={!selected}
    >
      <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
        {PRESETS.map((p) => (
          <Chip
            key={p.key}
            label={p.label}
            active={selected === p.key}
            onClick={() => setSelected((cur) => (cur === p.key ? null : p.key))}
          />
        ))}
      </div>
    </ActionPanelShell>
  );
}
