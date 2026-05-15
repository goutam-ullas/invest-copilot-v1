"use client";

/**
 * StressTestPicker — multi-select scenarios for the Stress Test
 * tool-shortcut button.
 *
 * 2026-05-15 — first interactive picker. Replaces the prefill-only
 * behavior where clicking "Stress Test" just typed "Run stress test
 * scenarios on my portfolio" into the input.
 *
 * UX:
 *   - Six scenario chips (multi-select).
 *   - Submit assembles a fully-formed prompt the advisor LLM routes
 *     to `stress_test` with the right `scenario` parameter (one of:
 *     covid_2020 / gfc_2008 / dotcom_2000 / rate_shock / stagflation
 *     / "all").
 *   - Empty selection defaults to "all" so a fast user can just submit.
 */

import React, { useState } from "react";
import type { ActionPickerProps } from "./types";

type Scenario = {
  key: string;
  label: string;
  /** Phrase used in the assembled prompt so the LLM picks the right
   *  `scenario` parameter on `stress_test`. */
  promptPhrase: string;
};

const SCENARIOS: Scenario[] = [
  { key: "covid_2020", label: "2020 COVID", promptPhrase: "2020 COVID crash" },
  { key: "gfc_2008", label: "2008 Crisis", promptPhrase: "2008 financial crisis" },
  { key: "dotcom_2000", label: "Tech 2000", promptPhrase: "2000 dot-com bust" },
  { key: "rate_shock", label: "Rate shock", promptPhrase: "+200bps rate shock" },
  { key: "stagflation", label: "Stagflation", promptPhrase: "stagflation scenario" },
  { key: "all", label: "All scenarios", promptPhrase: "all stress scenarios" },
];

export function StressTestPicker({ onSubmit, onClose }: ActionPickerProps) {
  const [selected, setSelected] = useState<Set<string>>(new Set());

  const toggle = (key: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      // "All" is mutually exclusive — selecting it clears others.
      if (key === "all") {
        return next.has("all") ? new Set() : new Set(["all"]);
      }
      // Selecting a specific scenario clears "all".
      next.delete("all");
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const submit = () => {
    const picks = SCENARIOS.filter((s) => selected.has(s.key));
    // Empty → default to all.
    const effective = picks.length > 0 ? picks : [SCENARIOS[SCENARIOS.length - 1]];
    const phrases = effective.map((s) => s.promptPhrase);
    const list = phrases.length === 1 ? phrases[0] : phrases.join(", ");
    const prompt =
      effective.length === 1 && effective[0].key === "all"
        ? "Run stress tests for all major scenarios on my portfolio. Show worst-hit positions and recovery times."
        : `Run stress tests for: ${list} on my portfolio. Show worst-hit positions and recovery times for each scenario.`;
    onSubmit(prompt);
  };

  return (
    <ActionPanelShell
      title="Stress test scenarios"
      hint="Pick one or more — Dawo runs the stress on your live portfolio."
      onClose={onClose}
      onSubmit={submit}
      submitLabel="Run on my portfolio →"
    >
      <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
        {SCENARIOS.map((s) => (
          <Chip
            key={s.key}
            label={s.label}
            active={selected.has(s.key)}
            onClick={() => toggle(s.key)}
          />
        ))}
      </div>
    </ActionPanelShell>
  );
}

// ─── Shared shell + chip primitives ────────────────────────────────
// Local to actions/ so all four pickers share the same look.

export function ActionPanelShell({
  title,
  hint,
  onClose,
  onSubmit,
  submitLabel,
  submitDisabled,
  children,
}: {
  title: string;
  hint?: string;
  onClose: () => void;
  onSubmit: () => void;
  submitLabel: string;
  submitDisabled?: boolean;
  children: React.ReactNode;
}) {
  return (
    <div
      role="dialog"
      aria-label={title}
      style={{
        background: "var(--card2, #1a1c20)",
        border: "1px solid var(--border, rgba(255,255,255,0.10))",
        borderLeft: "3px solid var(--accent, #1A8FD4)",
        borderRadius: 8,
        padding: "10px 12px",
        display: "flex",
        flexDirection: "column",
        gap: 8,
        animation: "actionPanelIn 180ms ease-out",
      }}
    >
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
        <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
          <div
            style={{
              fontSize: "0.66rem",
              fontWeight: 800,
              letterSpacing: "0.08em",
              textTransform: "uppercase",
              color: "var(--accent, #1A8FD4)",
            }}
          >
            {title}
          </div>
          {hint && (
            <div style={{ fontSize: "0.72rem", color: "var(--muted)", lineHeight: 1.4 }}>
              {hint}
            </div>
          )}
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close"
          style={{
            background: "transparent",
            border: "none",
            color: "var(--muted)",
            cursor: "pointer",
            fontSize: "0.95rem",
            lineHeight: 1,
            padding: 2,
          }}
        >
          ✕
        </button>
      </div>

      <div>{children}</div>

      <div style={{ display: "flex", justifyContent: "flex-end" }}>
        <button
          type="button"
          onClick={onSubmit}
          disabled={submitDisabled}
          style={{
            background: submitDisabled ? "rgba(26,143,212,0.3)" : "var(--accent, #1A8FD4)",
            color: "#fff",
            border: "none",
            borderRadius: 6,
            padding: "6px 12px",
            fontSize: "0.78rem",
            fontWeight: 600,
            cursor: submitDisabled ? "not-allowed" : "pointer",
            fontFamily: "inherit",
          }}
        >
          {submitLabel}
        </button>
      </div>
      <style>{`
        @keyframes actionPanelIn {
          from { opacity: 0; transform: translateY(4px); }
          to   { opacity: 1; transform: translateY(0); }
        }
      `}</style>
    </div>
  );
}

export function Chip({
  label,
  active,
  onClick,
}: {
  label: string;
  active: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      style={{
        padding: "4px 10px",
        borderRadius: 16,
        fontSize: "0.74rem",
        fontWeight: active ? 600 : 500,
        border: active
          ? "1px solid var(--accent, #1A8FD4)"
          : "1px solid var(--border, rgba(255,255,255,0.12))",
        background: active ? "rgba(26,143,212,0.12)" : "transparent",
        color: active ? "var(--accent, #1A8FD4)" : "var(--text)",
        cursor: "pointer",
        fontFamily: "inherit",
        transition: "all 0.12s ease",
      }}
    >
      {label}
    </button>
  );
}
