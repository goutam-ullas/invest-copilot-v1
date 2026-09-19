"use client";

/**
 * YourViewCard — the "make the analysis your own" payoff. Once the user edits
 * the model and compares to Dawo, this twin shows THEIR verdict + fair value
 * beside Dawo's, with the delta and a "why we differ" breakdown of the
 * assumptions they changed. Persisted via "Save my model" — so the user leaves
 * with their own counter-thesis, not just Dawo's call.
 */

import React, { useState } from "react";
import { verdictFromUpside } from "./verdictFromUpside";
import type { AssumptionDiff } from "@/lib/client";

export type YourViewSummary = {
  /** The user's repriced expected fair value. */
  expected: number | null;
  /** Dawo's published expected (the anchor). */
  dawoExpected: number | null;
  /** The assumptions/odds the user changed (from the Compare result). */
  changed: AssumptionDiff[];
  hasEdits: boolean;
  /** True once persisted via "Save my model". */
  saved?: boolean;
  /** Live save lifecycle — lets the Idea Lab's pinned Save button reflect the
   *  in-flight state ("Saving…"/"✓ Saved"/error) without owning the persist. */
  saveState?: "idle" | "saving" | "saved" | "error";
  /** Idea Lab unified blend — the user's repriced scenario ladder, so the pin's
   *  "Your" card can render its own bear/base/bull rail. Null per-scenario when
   *  the user didn't move that scenario (e.g. catalyst-only edits) → the card
   *  falls back to Dawo's ladder + the moved expected. */
  bear?: number | null;
  base?: number | null;
  bull?: number | null;
  /** Optional precomputed verdict word (Positive/Neutral/Negative) for the pin
   *  readout; derivable from `expected` vs price when absent. */
  verdict?: string | null;
  /** Idea Lab dual-reset — a persisted "saved model" exists and is active for
   *  this symbol this session (true once rehydrated; cleared by "Reset to Dawo").
   *  Drives whether the pin offers "Revert to saved" alongside "Reset to Dawo". */
  savedModelActive?: boolean;
  /** The saved model's repriced expected fair value (the Revert target), for the
   *  pin's "Revert to saved" affordance. Null when no saved model is active. */
  savedExpected?: number | null;
  /** True when the current live view EQUALS the saved model (no unsaved session
   *  edits on top). When a saved model is active and this is false, the user has
   *  unsaved edits → "Revert to saved" is offered. */
  viewMatchesSaved?: boolean;
  /** The effective scenario probabilities used in the live repriced blend — the
   *  user's edited odds when they moved them, else Dawo's baseline. Threaded so
   *  the Idea Lab pin can weight its client-side "Your view (est.)" distribution
   *  overlay (the scenario-mixture). Absent → the pin falls back to 0.25/0.5/0.25. */
  probabilities?: { bear: number; base: number; bull: number };
  /** Idea Lab "Run simulation" — the REAL on-demand server Monte Carlo over the
   *  user's edited assumptions (replaces the client-side estimate with a SOLID
   *  curve). `stale` is true once the user edited again past the version the sim
   *  ran at — the pin then reverts to the dashed estimate and re-enables the
   *  button. Null → the user hasn't run a sim (or it was cleared by reset/revert/
   *  symbol-change). Absent on non-lab / flag-off emits → those paths unchanged. */
  userSim?: {
    kde: { x: number[]; y: number[] };
    samplesCount: number;
    expected: number | null;
    stale: boolean;
  } | null;
  /** True while the on-demand Monte Carlo is in flight (the pin's button shows
   *  "Simulating…"). Absent on non-lab / flag-off emits. */
  simLoading?: boolean;
};

function fmtMoney(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return `$${v.toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
}
function fmtVal(v: number | null | undefined, isPct?: boolean): string {
  if (v == null || !Number.isFinite(v)) return "—";
  if (isPct) return `${(v * 100).toFixed(1)}%`;
  return `${v.toFixed(v < 100 ? 1 : 0)}×`;
}

/** Plain-English summary of which drivers the user moved — "Raised revenue
 *  growth; cut FY5 margin". Caps at two named drivers + "N more".
 *  Exported so ThreeWayCompare can reuse the same "why we differ" phrasing
 *  without rebuilding the diff-summary logic. */
export function summarizeDrivers(changed: AssumptionDiff[]): string {
  if (!changed.length) return "Reweighted the scenarios";
  const join = (arr: string[]) =>
    arr.length <= 2 ? arr.join(" and ") : `${arr.slice(0, 2).join(", ")} and ${arr.length - 2} more`;
  const lower = (s: string) => s.charAt(0).toLowerCase() + s.slice(1);
  const raised = changed.filter((d) => d.direction === "higher").map((d) => lower(d.label));
  const cut = changed.filter((d) => d.direction === "lower").map((d) => lower(d.label));
  const parts: string[] = [];
  if (raised.length) parts.push(`raised ${join(raised)}`);
  if (cut.length) parts.push(`cut ${join(cut)}`);
  if (!parts.length) parts.push(`changed ${join(changed.map((d) => lower(d.label)))}`);
  const s = parts.join("; ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export function YourViewCard({
  symbol,
  yourView,
  currentPrice,
  onAdjust,
}: {
  symbol: string;
  yourView: YourViewSummary;
  currentPrice: number | null;
  /** Jump to the Valuation tab editors (where Save lives). */
  onAdjust?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const { label, upsidePct } = verdictFromUpside(yourView.expected, currentPrice);
  const toneColor = label === "MODEL ABOVE PRICE" ? "var(--tone-good)" : label === "MODEL BELOW PRICE" ? "var(--tone-bad)" : "var(--text)";
  const toneBg = label === "MODEL ABOVE PRICE" ? "var(--tone-good-bg, rgba(74,222,128,0.15))" : label === "MODEL BELOW PRICE" ? "var(--tone-bad-bg, rgba(248,113,113,0.15))" : "var(--card2, rgba(127,127,127,0.08))";
  const toneBorder = label === "MODEL ABOVE PRICE" ? "var(--tone-good-border, rgba(74,222,128,0.3))" : label === "MODEL BELOW PRICE" ? "var(--tone-bad-border, rgba(248,113,113,0.3))" : "var(--border)";

  const dawo = yourView.dawoExpected;
  const deltaVsDawo = (yourView.expected != null && dawo != null && dawo) ? (yourView.expected / dawo - 1) * 100 : null;
  const changed = yourView.changed || [];

  // "What changed" one-liner: which drivers you moved → the impact on fair
  // value + whether your edit flips the verdict vs Dawo's.
  const dawoLabel = dawo != null ? verdictFromUpside(dawo, currentPrice).label : null;
  const flips = dawoLabel != null && label !== dawoLabel;
  const deltaWord =
    deltaVsDawo == null
      ? ""
      : Math.abs(deltaVsDawo) < 0.5
        ? "in line with Dawo"
        : `${Math.abs(deltaVsDawo).toFixed(0)}% ${deltaVsDawo < 0 ? "below" : "above"} Dawo`;
  const verdictPhrase = flips
    ? `flips your read to ${label.toLowerCase()} (Dawo: ${(dawoLabel || "").toLowerCase()})`
    : `keeps it ${label.toLowerCase()}`;
  const whatChanged = `${summarizeDrivers(changed)} — model value ${deltaWord}${deltaWord ? ", " : ""}${verdictPhrase}.`;

  return (
    <div
      className="rd-motion"
      style={{
        border: "1px solid var(--accent-border, var(--border))",
        background: "var(--accent-bg, var(--card))",
        borderRadius: 12,
        padding: "12px 14px",
        display: "flex",
        flexDirection: "column",
        gap: 8,
        marginTop: 12,
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        <span style={{ fontSize: "0.66rem", fontWeight: 700, letterSpacing: "0.06em", textTransform: "uppercase", color: "var(--accent)" }}>
          Your view
        </span>
        <span style={{ fontSize: "0.7rem", color: "var(--muted)" }}>· your reworked model of {symbol}</span>
        {yourView.saved && (
          <span style={{ fontSize: "0.66rem", fontWeight: 600, color: "var(--tone-good)" }}>✓ saved</span>
        )}
        {/* Reset/Save live in the Idea Lab pin now (single control). This card is
            the read-only "why you differ" detail — no duplicate Reset here. */}
        {onAdjust && (
          <button
            type="button"
            onClick={onAdjust}
            style={{
              marginLeft: "auto",
              fontSize: "0.68rem", fontWeight: 600, color: "var(--accent)",
              background: "transparent", border: "1px solid var(--accent-border, var(--border))",
              borderRadius: 6, padding: "2px 9px", cursor: "pointer", fontFamily: "inherit",
            }}
          >
            Adjust / Save →
          </button>
        )}
      </div>

      {/* Twin readout — Dawo's fair value beside YOUR repriced fair value.
          This is your counter-thesis vs Dawo; it is separate from (and does
          not replace) the Dawo-vs-Street consensus grid above. */}
      <div style={{ display: "flex", alignItems: "stretch", gap: 12, flexWrap: "wrap" }}>
        {dawo != null && (
          <>
            <div style={{ minWidth: 92 }}>
              <div style={{ fontSize: "0.6rem", fontWeight: 700, letterSpacing: "0.06em", textTransform: "uppercase", color: "var(--muted)", marginBottom: 3 }}>
                Dawo
              </div>
              <div className="rd-num" style={{ fontSize: "1.05rem", fontWeight: 700, color: "var(--text-2)", fontVariantNumeric: "tabular-nums" }}>
                {fmtMoney(dawo)}
              </div>
            </div>
            <div style={{ display: "flex", flexDirection: "column", justifyContent: "center", alignItems: "center", gap: 1 }}>
              <span aria-hidden style={{ color: "var(--muted)", fontSize: "0.95rem", lineHeight: 1 }}>→</span>
              {deltaVsDawo != null && Math.abs(deltaVsDawo) >= 0.5 && (
                <span className="rd-num" style={{ fontSize: "0.6rem", fontWeight: 700, color: deltaVsDawo >= 0 ? "var(--tone-good)" : "var(--tone-bad)" }}>
                  {deltaVsDawo >= 0 ? "+" : ""}{deltaVsDawo.toFixed(0)}%
                </span>
              )}
            </div>
          </>
        )}
        <div style={{ minWidth: 130 }}>
          <div style={{ fontSize: "0.6rem", fontWeight: 700, letterSpacing: "0.06em", textTransform: "uppercase", color: "var(--accent)", marginBottom: 3 }}>
            Your view
          </div>
          <div style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
            <span className="rd-num" style={{ fontSize: "1.18rem", fontWeight: 700, color: "var(--text)", fontVariantNumeric: "tabular-nums" }}>
              {fmtMoney(yourView.expected)}
            </span>
            <span className="rd-display" style={{
              padding: "2px 8px", borderRadius: 5, fontSize: "0.64rem", fontWeight: 700,
              background: toneBg, color: toneColor, border: `1px solid ${toneBorder}`,
            }}>
              {label}
            </span>
            {upsidePct != null && (
              <span className="rd-num" style={{ fontSize: "0.72rem", fontWeight: 600, color: upsidePct >= 0 ? "var(--tone-good)" : "var(--tone-bad)", fontVariantNumeric: "tabular-nums" }}>
                {upsidePct > 0 ? "+" : ""}{upsidePct.toFixed(0)}% vs price
              </span>
            )}
          </div>
        </div>
      </div>

      {/* "What changed" — the plain-English payoff of your edits: which drivers
          you moved, the impact vs Dawo, and whether it flips the verdict. */}
      {yourView.hasEdits && (
        <div style={{ fontSize: "0.74rem", color: "var(--text-2)", lineHeight: 1.5 }}>
          {whatChanged}
        </div>
      )}

      {changed.length > 0 && (
        <>
          <button
            type="button"
            onClick={() => setOpen((o) => !o)}
            style={{
              alignSelf: "flex-start", fontSize: "0.7rem", fontWeight: 600, color: "var(--text-2, var(--muted))",
              background: "transparent", border: "none", padding: 0, cursor: "pointer", fontFamily: "inherit",
            }}
          >
            {open ? "Hide what you changed ▴" : "Why we differ ▾"}
          </button>
          {open && (
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.72rem" }}>
              <thead>
                <tr style={{ color: "var(--muted)", textAlign: "left" }}>
                  <th style={{ fontWeight: 600, padding: "4px 0", fontSize: "0.62rem", textTransform: "uppercase", letterSpacing: "0.04em" }}>Input</th>
                  <th style={{ fontWeight: 600, padding: "4px 8px", textAlign: "right", fontSize: "0.62rem", textTransform: "uppercase" }}>Dawo</th>
                  <th style={{ fontWeight: 600, padding: "4px 0", textAlign: "right", fontSize: "0.62rem", textTransform: "uppercase" }}>You</th>
                </tr>
              </thead>
              <tbody>
                {changed.map((d) => {
                  const c = d.direction === "higher" ? "var(--tone-good)" : d.direction === "lower" ? "var(--tone-bad)" : "var(--text)";
                  return (
                    <tr key={d.key} style={{ borderTop: "1px solid var(--border-soft, var(--border))" }}>
                      <td style={{ padding: "4px 0", color: "var(--text-2)" }}>{d.label}</td>
                      <td className="rd-num" style={{ padding: "4px 8px", textAlign: "right", color: "var(--text-2)", fontVariantNumeric: "tabular-nums" }}>{fmtVal(d.analyst_value, d.is_pct)}</td>
                      <td className="rd-num" style={{ padding: "4px 0", textAlign: "right", color: c, fontWeight: 600, fontVariantNumeric: "tabular-nums" }}>
                        {d.direction === "higher" ? "↑ " : d.direction === "lower" ? "↓ " : ""}{fmtVal(d.your_value, d.is_pct)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </>
      )}
    </div>
  );
}
