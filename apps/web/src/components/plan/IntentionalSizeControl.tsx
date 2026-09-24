"use client";

import React from "react";
import { SPACE, TYPE } from "@/components/ds/tokens";
import type { TrueConcentration } from "@/lib/client";
import { Card, pct } from "./shared";

function currentWeight(concentration: TrueConcentration | null): number | null {
  const weight = concentration?.combined_weight ?? concentration?.broker_weight;
  return typeof weight === "number" && Number.isFinite(weight) ? weight : null;
}

function optionList(current: number): Array<{ label: string; value: number }> {
  const base = [
    { label: "Current", value: current },
    { label: "20%", value: 0.2 },
    { label: "15%", value: 0.15 },
    { label: "10%", value: 0.1 },
    { label: "5%", value: 0.05 },
  ];
  const seen = new Set<string>();
  return base
    .filter((option) => option.value <= current + 0.002 && option.value >= 0)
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
  const selected = Math.min(current, Math.max(0, value ?? current));
  const moved = Math.max(0, current - selected);
  const options = optionList(current);

  return (
    <Card>
      <div style={{ display: "grid", gap: SPACE.md }}>
        <div style={{ display: "grid", gap: 4 }}>
          <div style={TYPE.microLabel}>Intentional size</div>
          <div style={{ ...TYPE.bodyStrong, fontSize: "1rem", lineHeight: 1.4 }}>
            After this decision, I want {symbol} to be no more than {pct(selected, 1)} of the portfolio.
          </div>
          <div style={{ ...TYPE.caption, maxWidth: "72ch", lineHeight: 1.55 }}>
            This is the decision input. The panels below update as you change it: dollars reduced, drawdown exposure,
            tax cost, research support, and what similar exposure remains.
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
            max={Math.round(current * 100)}
            step={1}
            value={Math.round(selected * 100)}
            onChange={(event) => onChange(Number(event.target.value) / 100)}
            aria-label={`${symbol} target size as percent of portfolio`}
            style={{ width: "100%", accentColor: "var(--accent)" }}
          />
          <div style={{ display: "flex", justifyContent: "space-between", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
            <div style={{ ...TYPE.caption, ...TYPE.numeric }}>
              Current {pct(current, 1)}
              {moved > 0.0005 ? <> · reduce by {pct(moved, 1)}</> : <> · no reduction selected</>}
            </div>
            <label style={{ display: "flex", gap: 5, alignItems: "center", ...TYPE.caption }}>
              <span>Target</span>
              <input
                type="number"
                min={0}
                max={Math.round(current * 100)}
                step={1}
                value={Math.round(selected * 100)}
                onChange={(event) => onChange(Math.min(current, Math.max(0, Number(event.target.value) / 100)))}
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
            disabled={!canPrice || pricing || moved <= 0.0005}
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
              cursor: canPrice && !pricing && moved > 0.0005 ? "pointer" : "not-allowed",
              opacity: canPrice && !pricing && moved > 0.0005 ? 1 : 0.55,
            }}
          >
            {pricing ? "Pricing this target..." : `Price ${pct(selected, 0)} as the target`}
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
