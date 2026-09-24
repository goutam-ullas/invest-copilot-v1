"use client";

import React from "react";
import { SPACE, TYPE } from "@/components/ds/tokens";
import type { TrueConcentration } from "@/lib/client";
import { Card, pct } from "./shared";

function currentWeight(concentration: TrueConcentration | null): number | null {
  const weight = concentration?.combined_weight ?? concentration?.broker_weight;
  return typeof weight === "number" && Number.isFinite(weight) ? weight : null;
}

function optionList(current: number, maxTarget: number): Array<{ label: string; value: number }> {
  const base = [
    { label: "Current", value: current },
    { label: "+5 pts", value: current + 0.05 },
    { label: "30%", value: 0.3 },
    { label: "20%", value: 0.2 },
    { label: "15%", value: 0.15 },
    { label: "10%", value: 0.1 },
  ];
  const seen = new Set<string>();
  return base
    .filter((option) => option.value <= maxTarget + 0.002 && option.value >= 0)
    .filter((option) => {
      const key = String(Math.round(option.value * 1000));
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
}

export function IntentionalSizeControl({
  concentration,
  value,
  onChange,
  onPrice,
  pricing = false,
  canPrice = false,
}: {
  concentration: TrueConcentration | null;
  value: number | null;
  onChange: (value: number) => void;
  onPrice?: () => void;
  pricing?: boolean;
  canPrice?: boolean;
}) {
  const current = currentWeight(concentration);
  const symbol = concentration?.symbol ?? "this holding";
  if (!concentration?.notable || !current || current <= 0) return null;
  const maxTarget = Math.max(0.5, Math.ceil((current + 0.05) * 100) / 100);
  const selected = Math.min(maxTarget, Math.max(0, value ?? current));
  const delta = selected - current;
  const reduction = Math.max(0, -delta);
  const addition = Math.max(0, delta);
  const options = optionList(current, maxTarget);
  const actionVerb = addition > 0.0005 ? "increase" : reduction > 0.0005 ? "reduce" : "keep";

  return (
    <Card>
      <div style={{ display: "grid", gap: SPACE.md }}>
        <div style={{ display: "grid", gap: 4 }}>
          <div style={TYPE.microLabel}>Intentional size</div>
          <div style={{ ...TYPE.bodyStrong, fontSize: "1rem", lineHeight: 1.4 }}>
            After this decision, I want {symbol} around {pct(selected, 1)} of the portfolio.
          </div>
          <div style={{ ...TYPE.caption, maxWidth: "72ch", lineHeight: 1.55 }}>
            This can be a keep, reduce, or increase decision. The panels below update as you change it:
            dollars affected, drawdown exposure, tax or add-path limits, research support, and related exposure.
          </div>
        </div>

        <div style={{ display: "flex", gap: 7, flexWrap: "wrap" }}>
          {options.map((option) => {
            const active = Math.abs(option.value - selected) < 0.002;
            return (
              <button
                key={`${option.label}-${option.value}`}
                type="button"
                onClick={() => onChange(option.value)}
                style={{
                  ...chip,
                  borderColor: active ? "var(--accent)" : "var(--border)",
                  background: active ? "var(--accent-bg, rgba(26,143,212,0.12))" : "transparent",
                  color: active ? "var(--accent-text)" : "var(--text-2)",
                  fontWeight: active ? 740 : 600,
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
            max={Math.round(maxTarget * 100)}
            step={1}
            value={Math.round(selected * 100)}
            onChange={(event) => onChange(Number(event.target.value) / 100)}
            aria-label={`${symbol} target size as percent of portfolio`}
            style={{ width: "100%", accentColor: "var(--accent)" }}
          />
          <div style={{ display: "flex", justifyContent: "space-between", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
            <div style={{ ...TYPE.caption, ...TYPE.numeric }}>
              Current {pct(current, 1)}
              {addition > 0.0005
                ? <> · add {pct(addition, 1)}</>
                : reduction > 0.0005
                  ? <> · reduce by {pct(reduction, 1)}</>
                  : <> · hold size</>}
            </div>
            <label style={{ display: "flex", gap: 5, alignItems: "center", ...TYPE.caption }}>
              <span>Target</span>
              <input
                type="number"
                min={0}
                max={Math.round(maxTarget * 100)}
                step={1}
                value={Math.round(selected * 100)}
                onChange={(event) => onChange(Math.min(maxTarget, Math.max(0, Number(event.target.value) / 100)))}
                style={numberInput}
                aria-label={`${symbol} target size number`}
              />
              <span>%</span>
            </label>
          </div>
        </div>

        {onPrice && (
          <button
            type="button"
            onClick={onPrice}
            disabled={!canPrice || pricing || actionVerb === "keep"}
            style={{
              justifySelf: "start",
              appearance: "none",
              border: "1px solid var(--accent-border, rgba(26,143,212,0.32))",
              background: "var(--accent)",
              color: "#fff",
              borderRadius: 8,
              padding: "8px 13px",
              fontSize: "0.78rem",
              fontWeight: 760,
              cursor: canPrice && !pricing && actionVerb !== "keep" ? "pointer" : "not-allowed",
              opacity: canPrice && !pricing && actionVerb !== "keep" ? 1 : 0.55,
            }}
          >
            {pricing
              ? "Preparing this target..."
              : addition > 0.0005
                ? `Model increasing to ${pct(selected, 0)}`
                : `Price ${pct(selected, 0)} as the target`}
          </button>
        )}
      </div>
    </Card>
  );
}

const chip: React.CSSProperties = {
  appearance: "none",
  border: "1px solid var(--border)",
  borderRadius: 999,
  background: "transparent",
  color: "var(--text-2)",
  padding: "5px 10px",
  fontSize: "0.74rem",
  cursor: "pointer",
};

const numberInput: React.CSSProperties = {
  width: 58,
  background: "var(--input-bg, var(--card2))",
  color: "var(--text)",
  border: "1px solid var(--border)",
  borderRadius: 6,
  padding: "3px 7px",
  fontSize: "0.76rem",
  fontVariantNumeric: "tabular-nums",
  textAlign: "right",
};
