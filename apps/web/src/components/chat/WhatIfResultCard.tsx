"use client";

/**
 * WhatIfResultCard — inline chat renderer for the copilot `whatif_valuation`
 * tool (Interactive Valuation, Phase 5).
 *
 * The tool maps a natural-language clause ("what if NVDA datacenter growth
 * stalls") → grounded, clamped DCF assumption deltas, reprices the
 * blended/expected fair value, and returns the structured overrides. This card
 * surfaces:
 *   1. the one-line answer headline (prior → new expected + direction)
 *   2. the resolved change in plain English (interpretation)
 *   3. the rationale (why these deltas follow from the clause)
 *   4. the resolved assumptions as chips
 *   5. an "Open in valuation panel →" affordance (desktop) that mounts the
 *      ValuationPanel with the overrides PRE-APPLIED.
 *
 * Neutral/accent tokens only — color is reserved for genuine risk, so the
 * up/down move uses tone-good/tone-bad ONLY on the numeric delta itself.
 */

import React from "react";
import { Card } from "@/components/ds/Card";

type WhatIfResult = {
  ok?: boolean;
  symbol?: string;
  clause?: string;
  answer?: string;
  interpretation?: string | null;
  rationale?: string | null;
  target_scenario?: string;
  prior_expected?: number | null;
  new_expected?: number | null;
  overrides?: {
    scenario?: string;
    deltas?: Record<string, number>;
    weights?: Record<string, number> | null;
    probabilities?: Record<string, number> | null;
    label?: string;
  };
  error?: string;
  reason?: string;
};

const DELTA_LABEL: Record<string, string> = {
  revenue_growth_cagr: "Revenue growth",
  margin_y5: "EBITDA margin",
  wacc_override: "Discount rate",
  terminal_growth: "Terminal growth",
  exit_multiple: "Exit multiple",
};

function fmtDelta(key: string, v: number): string {
  if (key === "exit_multiple") return `${v.toFixed(0)}×`;
  return `${(v * 100).toFixed(key === "wacc_override" || key === "terminal_growth" ? 1 : 0)}%`;
}

function fmtMoney(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return `$${v.toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
}

export function WhatIfResultCard({
  result,
  onOpenPanel,
  openLabel = "Open in valuation panel →",
  onMakeYourCall,
}: {
  result: WhatIfResult;
  /** Desktop only — opens the ValuationPanel with the overrides pre-applied. */
  onOpenPanel?: () => void;
  /** Label for the open affordance — overridden to "Apply in the brief →"
   *  when an on-screen brief will consume the overrides instead of a canvas. */
  openLabel?: string;
  /** CTA plan 3a — present ONLY when this symbol's Brief is open. Surfaces the
   *  hero "Your conviction" capture so the user can author this reprice as their
   *  own call. Additive; never replaces the "Apply in the brief →" CTA above. */
  onMakeYourCall?: () => void;
}) {
  const prior = result?.prior_expected;
  const next = result?.new_expected;
  const movePct =
    typeof prior === "number" && typeof next === "number" && prior
      ? (next / prior - 1) * 100
      : null;
  const dir = !Number.isFinite(movePct) ? "flat" : movePct! > 0.1 ? "up" : movePct! < -0.1 ? "down" : "flat";
  const moveColor = dir === "up" ? "var(--tone-good)" : dir === "down" ? "var(--tone-bad)" : "var(--text)";

  const deltas = result?.overrides?.deltas || {};
  const deltaKeys = Object.keys(deltas).filter((k) => DELTA_LABEL[k]);
  const weights = result?.overrides?.weights || null;
  const probs = result?.overrides?.probabilities || null;
  const scen = result?.overrides?.scenario || result?.target_scenario;

  // Graceful failure state — the tool returns ok:false with a friendly answer
  // (no verdict on file / unmappable clause). Render that message plainly.
  if (result?.ok === false) {
    return (
      <Card
        gap={0}
        padding="10px 12px"
        style={{
          borderRadius: 10,
          fontSize: "0.8rem", color: "var(--text-2, var(--text))", lineHeight: 1.45,
        }}
      >
        {result.answer || "I couldn't run that what-if."}
      </Card>
    );
  }

  return (
    <Card
      gap={0}
      padding="0"
      style={{
        borderRadius: 10,
        overflow: "hidden",
      }}
    >
      {/* Headline: prior → new expected fair value */}
      <div style={{ padding: "11px 13px 9px", display: "flex", flexDirection: "column", gap: 6 }}>
        <div style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
          <span className="rd-sechead" style={{ fontSize: "0.62rem", fontWeight: 700, letterSpacing: "0.06em", textTransform: "uppercase", color: "var(--muted)" }}>
            What-if · {result?.symbol}
          </span>
          {scen && (
            <span style={{ fontSize: "0.62rem", color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.04em" }}>
              {scen} case
            </span>
          )}
        </div>

        {typeof next === "number" && (
          <div style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
            {typeof prior === "number" && (
              <>
                <span className="rd-num" style={{ fontSize: "0.92rem", color: "var(--text-2)", fontVariantNumeric: "tabular-nums" }}>
                  {fmtMoney(prior)}
                </span>
                <span style={{ color: "var(--muted)" }}>→</span>
              </>
            )}
            <span className="rd-num" style={{ fontSize: "1.12rem", fontWeight: 700, color: moveColor, fontVariantNumeric: "tabular-nums" }}>
              {fmtMoney(next)}
            </span>
            {Number.isFinite(movePct) && dir !== "flat" && (
              <span className="rd-num" style={{ fontSize: "0.8rem", fontWeight: 600, color: moveColor, fontVariantNumeric: "tabular-nums" }}>
                ({movePct! > 0 ? "+" : ""}{movePct!.toFixed(0)}%)
              </span>
            )}
          </div>
        )}

        {/* Plain-English answer / interpretation */}
        <div style={{ fontSize: "0.82rem", color: "var(--text)", lineHeight: 1.45 }}>
          {result?.answer}
        </div>
        {result?.interpretation && result.interpretation !== result.answer && (
          <div style={{ fontSize: "0.76rem", color: "var(--text-2)", lineHeight: 1.45 }}>
            {result.interpretation}
          </div>
        )}
        {result?.rationale && (
          <div style={{ fontSize: "0.72rem", color: "var(--muted)", lineHeight: 1.4 }}>
            {result.rationale}
          </div>
        )}
      </div>

      {/* Resolved assumptions as chips */}
      {(deltaKeys.length > 0 || weights || probs) && (
        <div style={{
          padding: "8px 13px", borderTop: "1px solid var(--border-soft, var(--border))",
          display: "flex", flexWrap: "wrap", gap: 6,
        }}>
          {deltaKeys.map((k) => (
            <span key={k} style={{
              fontSize: "0.68rem", fontWeight: 500, color: "var(--text-2, var(--text))",
              background: "var(--card2, var(--surface))",
              border: "1px solid var(--border-soft, var(--border))",
              borderRadius: 6, padding: "2px 8px", whiteSpace: "nowrap",
            }}>
              {DELTA_LABEL[k]} <strong className="rd-num" style={{ color: "var(--text)", fontVariantNumeric: "tabular-nums" }}>{fmtDelta(k, deltas[k])}</strong>
            </span>
          ))}
          {weights && (
            <span style={{
              fontSize: "0.68rem", color: "var(--text-2)",
              background: "var(--card2, var(--surface))",
              border: "1px solid var(--border-soft, var(--border))",
              borderRadius: 6, padding: "2px 8px", whiteSpace: "nowrap",
            }}>
              method weights adjusted
            </span>
          )}
          {probs && (
            <span style={{
              fontSize: "0.68rem", color: "var(--text-2)",
              background: "var(--card2, var(--surface))",
              border: "1px solid var(--border-soft, var(--border))",
              borderRadius: 6, padding: "2px 8px", whiteSpace: "nowrap",
            }}>
              scenario odds shifted
            </span>
          )}
        </div>
      )}

      {/* Open in valuation panel — the wow: mounts ValuationPanel pre-applied */}
      {onOpenPanel && (
        <button
          type="button"
          onClick={onOpenPanel}
          style={{
            display: "block", width: "100%", textAlign: "left",
            padding: "8px 13px", borderTop: "1px solid var(--border-soft, var(--border))",
            background: "transparent", border: "none", cursor: "pointer",
            fontFamily: "inherit", fontSize: "0.74rem", fontWeight: 600,
            color: "var(--accent)",
          }}
        >
          {openLabel}
        </button>
      )}

      {/* CTA plan 3a — "Make this your call →" surfaces the hero conviction
          capture so the reprice can become the user's authored call (the user
          authors it; Dawo only keeps the record — research, not advice). Shown
          ONLY when this symbol's Brief is open. Secondary to the apply CTA. */}
      {onMakeYourCall && (
        <button
          type="button"
          onClick={onMakeYourCall}
          style={{
            display: "block", width: "100%", textAlign: "left",
            padding: "8px 13px", borderTop: "1px solid var(--border-soft, var(--border))",
            background: "transparent", border: "none", cursor: "pointer",
            fontFamily: "inherit", fontSize: "0.74rem", fontWeight: 600,
            color: "var(--text-2, var(--text))",
          }}
        >
          Make this your call →
        </button>
      )}
    </Card>
  );
}
