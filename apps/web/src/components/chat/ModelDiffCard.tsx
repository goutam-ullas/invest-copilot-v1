"use client";

/**
 * ModelDiffCard — inline chat renderer for the copilot `compare_my_assumptions`
 * tool (M2.2 round-trip: export → edit → re-import → diff).
 *
 * The user imports their own model / edited memo; the tool diffs their
 * assumptions against Dawo's base case and reprices the base scenario via the
 * same compute_blend engine. This card surfaces:
 *   1. the repriced headline (Dawo's expected → your expected + direction)
 *   2. the one-line answer
 *   3. a side-by-side diff table (assumption · Dawo · you · direction)
 *   4. an "Open in valuation panel →" affordance that mounts the ValuationPanel
 *      with the user's assumptions PRE-APPLIED.
 *
 * Neutral/accent tokens only — color is reserved for the numeric move and the
 * per-row higher/lower direction.
 */

import React from "react";
import { exportComparison, type CompareResult } from "@/lib/client";
import { Card } from "@/components/ds/Card";

function fmtVal(v: number | null | undefined, isPct?: boolean): string {
  if (v == null || !Number.isFinite(v)) return "—";
  if (isPct) return `${(v * 100).toFixed(1)}%`;
  return `${v.toFixed(v < 100 ? 1 : 0)}×`;
}

function fmtMoney(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return `$${v.toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
}

export function ModelDiffCard({
  result,
  onOpenPanel,
  openLabel = "Open in valuation panel →",
}: {
  result: CompareResult;
  /** Desktop only — opens the ValuationPanel with the user's deltas pre-applied. */
  onOpenPanel?: () => void;
  /** Label for the open affordance — overridden when an on-screen brief
   *  consumes the deltas instead of a canvas. */
  openLabel?: string;
}) {
  // Graceful failure (no verdict on file / no assumptions) — plain message.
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
        {result.answer || "I couldn't compare that model."}
      </Card>
    );
  }

  const prior = result?.analyst_expected;
  const next = result?.new_expected;
  const matches = !!result?.matches;
  const movePct =
    typeof prior === "number" && typeof next === "number" && prior
      ? (next / prior - 1) * 100
      : null;
  const dir = movePct == null ? "flat" : movePct > 0.1 ? "up" : movePct < -0.1 ? "down" : "flat";
  const moveColor = dir === "up" ? "var(--tone-good)" : dir === "down" ? "var(--tone-bad)" : "var(--text)";
  const diffs = result?.diffs || [];
  const hasContrib = diffs.some((d) => typeof d.contribution === "number");

  return (
    <Card
      gap={0}
      padding="0"
      style={{
        borderRadius: 10,
        overflow: "hidden",
      }}
    >
      <div style={{ padding: "11px 13px 9px", display: "flex", flexDirection: "column", gap: 6 }}>
        <div style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
          <span className="rd-sechead" style={{ fontSize: "0.62rem", fontWeight: 700, letterSpacing: "0.06em", textTransform: "uppercase", color: "var(--muted)" }}>
            Your model vs Dawo · {result?.symbol}
          </span>
        </div>

        {!matches && typeof next === "number" && (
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
            {movePct != null && dir !== "flat" && (
              <span className="rd-num" style={{ fontSize: "0.8rem", fontWeight: 600, color: moveColor, fontVariantNumeric: "tabular-nums" }}>
                ({movePct > 0 ? "+" : ""}{movePct.toFixed(0)}%)
              </span>
            )}
          </div>
        )}

        <div style={{ fontSize: "0.82rem", color: "var(--text)", lineHeight: 1.45 }}>
          {result?.answer}
        </div>
      </div>

      {/* Diff table: assumption · Dawo · you (+ $ impact for catalyst odds) */}
      {diffs.length > 0 && (
        <div style={{ padding: "4px 13px 10px", borderTop: "1px solid var(--border-soft, var(--border))" }}>
          {/* Mobile review (C4): horizontal-scroll wrapper for the 3-4 col diff table. */}
          <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.74rem" }}>
            <thead>
              <tr style={{ color: "var(--muted)", textAlign: "left" }}>
                <th style={{ fontWeight: 600, padding: "6px 0", fontSize: "0.64rem", textTransform: "uppercase", letterSpacing: "0.04em" }}>{hasContrib ? "Driver" : "Assumption"}</th>
                <th style={{ fontWeight: 600, padding: "6px 8px", textAlign: "right", fontSize: "0.64rem", textTransform: "uppercase", letterSpacing: "0.04em" }}>Dawo</th>
                <th style={{ fontWeight: 600, padding: "6px 0", textAlign: "right", fontSize: "0.64rem", textTransform: "uppercase", letterSpacing: "0.04em" }}>You</th>
                {hasContrib && <th style={{ fontWeight: 600, padding: "6px 0 6px 8px", textAlign: "right", fontSize: "0.64rem", textTransform: "uppercase", letterSpacing: "0.04em" }}>$ impact</th>}
              </tr>
            </thead>
            <tbody>
              {diffs.map((d) => {
                const c = d.direction === "higher" ? "var(--tone-good)" : d.direction === "lower" ? "var(--tone-bad)" : "var(--text)";
                const contrib = d.contribution;
                const cc = typeof contrib === "number" ? (contrib > 0 ? "var(--tone-good)" : contrib < 0 ? "var(--tone-bad)" : "var(--text-2)") : "var(--text-2)";
                return (
                  <tr key={d.key} style={{ borderTop: "1px solid var(--border-soft, var(--border))" }}>
                    <td style={{ padding: "6px 0", color: "var(--text-2)" }}>{d.label}</td>
                    <td className="rd-num" style={{ padding: "6px 8px", textAlign: "right", color: "var(--text-2)", fontVariantNumeric: "tabular-nums" }}>
                      {fmtVal(d.analyst_value, d.is_pct)}
                    </td>
                    <td className="rd-num" style={{ padding: "6px 0", textAlign: "right", color: c, fontWeight: 600, fontVariantNumeric: "tabular-nums" }}>
                      {d.direction === "higher" ? "↑ " : d.direction === "lower" ? "↓ " : ""}{fmtVal(d.your_value, d.is_pct)}
                    </td>
                    {hasContrib && (
                      <td className="rd-num" style={{ padding: "6px 0 6px 8px", textAlign: "right", color: cc, fontWeight: 600, fontVariantNumeric: "tabular-nums" }}>
                        {typeof contrib === "number" ? `${contrib > 0 ? "+" : contrib < 0 ? "−" : ""}$${Math.abs(contrib).toFixed(0)}` : "—"}
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
          </div>
        </div>
      )}

      {diffs.length > 0 && (
        <button
          type="button"
          onClick={() => { void exportComparison(result).catch(() => {}); }}
          title="Download this comparison as a Markdown memo"
          style={{
            display: "block", width: "100%", textAlign: "left",
            padding: "8px 13px", borderTop: "1px solid var(--border-soft, var(--border))",
            background: "transparent", border: "none", cursor: "pointer",
            fontFamily: "inherit", fontSize: "0.74rem", fontWeight: 600,
            color: "var(--text-2, var(--muted))",
          }}
        >
          ↓ Download comparison (.md)
        </button>
      )}

      {onOpenPanel && !matches && (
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
    </Card>
  );
}
