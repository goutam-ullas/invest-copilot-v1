"use client";

/**
 * RegimeSectorPlaybook — Markets front page, section 2: the base-rate layer.
 *
 * Given the current macro regime, render the regime-conditional 12-month
 * forward sector outcomes (`GET /engines/macro-regime-outcomes`) as a ranked
 * read: "In a {regime} regime, sectors have HISTORICALLY returned … (12m)."
 * Each row = a GICS sector with its mean / median forward return, realized
 * vol, and an `n=` confidence chip (how many historical windows fed the cell).
 *
 * Sectors Dawo is currently leaning into / away from (from the house view's
 * `favored_exposures`) get a small tone badge so the historical base rate and
 * the live house call sit side by side.
 *
 * Research-not-advice: this is HISTORY conditioned on the regime — a base
 * rate, NOT a forecast and NOT a call. Tokens only; color reserved for the
 * signed return (good/bad), the favored/avoid badges, and the n= chip. Renders
 * nothing (graceful) when there are no outcomes (soft404 → null upstream).
 */

import React from "react";
import type { RegimeOutcomes, RegimeOutcomeRow } from "@/lib/types";
import { exposureSectorName } from "@/components/deploy/MacroViewRead";

const SUB = "0.66rem";

/** Format a decimal return (−0.168) as a signed percent string ("−16.8%").
 *  Mirrors MacroViewRead's pctReturn. Returns null for nullish/NaN. */
function pctReturn(v: number | null | undefined): string | null {
  if (v === null || v === undefined || !Number.isFinite(v)) return null;
  const sign = v < 0 ? "−" : v > 0 ? "+" : "";
  return `${sign}${Math.abs(v * 100).toFixed(1)}%`;
}

/** Annualized vol (decimal) → a plain percent string ("14.2%"). Unsigned. */
function pctVol(v: number | null | undefined): string | null {
  if (v === null || v === undefined || !Number.isFinite(v)) return null;
  return `${(v * 100).toFixed(1)}%`;
}

function SecHead({ children }: { children: React.ReactNode }) {
  return (
    <div
      className="rd-sechead"
      style={{ fontSize: SUB, fontWeight: 700, letterSpacing: "0.07em", textTransform: "uppercase", color: "var(--muted)" }}
    >
      {children}
    </div>
  );
}

/** A favored/avoid badge keyed to the house view's lean-into / avoid sets. */
function ExposureBadge({ tone }: { tone: "good" | "warn" }) {
  const fg = tone === "good" ? "var(--tone-good)" : "var(--tone-warn)";
  const bg = tone === "good" ? "var(--tone-good-bg, var(--card2))" : "var(--tone-warn-bg, var(--card2))";
  const bd = tone === "good" ? "var(--tone-good-border, var(--border))" : "var(--tone-warn-border, var(--border))";
  return (
    <span
      style={{
        fontSize: "0.62rem",
        fontWeight: 700,
        letterSpacing: "0.03em",
        textTransform: "uppercase",
        color: fg,
        background: bg,
        border: `1px solid ${bd}`,
        borderRadius: 999,
        padding: "1px 7px",
        whiteSpace: "nowrap",
      }}
    >
      {tone === "good" ? "Lean in" : "Avoid"}
    </span>
  );
}

/** Build the set of bare sector names the house view leans into / avoids, so we
 *  can badge a playbook row when its bucket matches. Reuses MacroViewRead's
 *  exposureSectorName so the names align with the view's chips. */
function buildExposureSet(items: string[] | undefined): Set<string> {
  const out = new Set<string>();
  for (const raw of items || []) {
    const name = exposureSectorName(raw);
    if (name) out.add(name.toLowerCase());
  }
  return out;
}

type Props = {
  data: RegimeOutcomes | null;
  regime: string | null;
  leanInto?: string[];
  avoid?: string[];
  /** The forward horizon to feature (months). Defaults to 12. */
  horizon?: number;
};

export function RegimeSectorPlaybook({ data, regime, leanInto, avoid, horizon = 12 }: Props) {
  // Graceful: nothing to show without outcomes (soft404 → null).
  const allRows = data?.outcomes || [];
  // Feature the requested horizon; if that horizon has no rows, fall back to
  // whatever horizon IS present (so a 6m-only dataset still renders).
  const horizonRows = allRows.filter((r) => r.horizon_months === horizon);
  const effectiveRows = horizonRows.length > 0 ? horizonRows : allRows;
  if (!data || effectiveRows.length === 0 || !regime) return null;

  const effHorizon = horizonRows.length > 0 ? horizon : (effectiveRows[0]?.horizon_months ?? horizon);

  // Sort by mean forward return, descending (best base rate at the top).
  const rows: RegimeOutcomeRow[] = [...effectiveRows].sort((a, b) => {
    const am = a.fwd_return_mean ?? -1e9;
    const bm = b.fwd_return_mean ?? -1e9;
    return bm - am;
  });

  const leanSet = buildExposureSet(leanInto);
  const avoidSet = buildExposureSet(avoid);

  return (
    <section
      aria-label="Regime sector playbook"
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 14,
        padding: "20px 22px",
        background: "var(--card)",
        border: "1px solid var(--border)",
        borderRadius: 14,
      }}
    >
      <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
        <SecHead>Regime sector playbook</SecHead>
        <h3 style={{ margin: 0, fontSize: "1.02rem", fontWeight: 700, color: "var(--text)", lineHeight: 1.35 }}>
          In a <span style={{ color: "var(--text)" }}>{regime}</span> regime, sectors have historically
          returned… <span style={{ color: "var(--muted)", fontWeight: 600 }}>({effHorizon}m)</span>
        </h3>
        <p style={{ margin: 0, fontSize: "0.78rem", color: "var(--muted)", lineHeight: 1.5 }}>
          Base rates from the historical regime series — conditioned on the regime, not a forecast or a
          call. <span style={{ color: "var(--text-2)" }}>n=</span> is how many historical windows fed each cell.
        </p>
      </div>

      {/* Header row */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "1.6fr 0.9fr 0.9fr 0.8fr 0.6fr",
          gap: 10,
          fontSize: SUB,
          fontWeight: 700,
          letterSpacing: "0.05em",
          textTransform: "uppercase",
          color: "var(--muted)",
          padding: "0 2px 6px",
          borderBottom: "1px solid var(--border-soft, var(--border))",
        }}
      >
        <span>Sector</span>
        <span style={{ textAlign: "right" }}>Mean</span>
        <span style={{ textAlign: "right" }}>Median</span>
        <span style={{ textAlign: "right" }}>Vol</span>
        <span style={{ textAlign: "right" }}>n</span>
      </div>

      {/* Ranked rows */}
      <div style={{ display: "flex", flexDirection: "column" }}>
        {rows.map((r, i) => {
          const key = (r.bucket || "").toLowerCase();
          const isLean = leanSet.has(key);
          const isAvoid = avoidSet.has(key);
          const mean = pctReturn(r.fwd_return_mean);
          const median = pctReturn(r.fwd_return_median);
          const vol = pctVol(r.fwd_vol);
          const meanTone =
            r.fwd_return_mean === null || r.fwd_return_mean === undefined
              ? "var(--text-2)"
              : r.fwd_return_mean < 0
              ? "var(--tone-bad)"
              : "var(--tone-good)";
          return (
            <div
              key={`${r.bucket}-${i}`}
              style={{
                display: "grid",
                gridTemplateColumns: "1.6fr 0.9fr 0.9fr 0.8fr 0.6fr",
                gap: 10,
                alignItems: "center",
                padding: "9px 2px",
                borderBottom: i < rows.length - 1 ? "1px solid var(--border-soft, var(--border))" : "none",
              }}
            >
              <span style={{ display: "inline-flex", alignItems: "center", gap: 8, minWidth: 0 }}>
                <span
                  style={{
                    fontSize: "0.86rem",
                    fontWeight: 600,
                    color: "var(--text)",
                    overflow: "hidden",
                    textOverflow: "ellipsis",
                    whiteSpace: "nowrap",
                  }}
                >
                  {r.bucket}
                </span>
                {isLean && <ExposureBadge tone="good" />}
                {!isLean && isAvoid && <ExposureBadge tone="warn" />}
              </span>
              <span className="rd-num" style={{ textAlign: "right", fontSize: "0.86rem", fontWeight: 700, color: meanTone }}>
                {mean ?? "—"}
              </span>
              <span className="rd-num" style={{ textAlign: "right", fontSize: "0.84rem", color: "var(--text-2)" }}>
                {median ?? "—"}
              </span>
              <span className="rd-num" style={{ textAlign: "right", fontSize: "0.84rem", color: "var(--text-2)" }}>
                {vol ?? "—"}
              </span>
              <span
                className="rd-num"
                title={`${r.sample_n ?? 0} historical ${effHorizon}-month windows`}
                style={{ textAlign: "right", fontSize: "0.74rem", fontWeight: 600, color: "var(--muted)" }}
              >
                {r.sample_n ?? "—"}
              </span>
            </div>
          );
        })}
      </div>

      <div style={{ fontSize: "0.68rem", color: "var(--muted)", lineHeight: 1.5 }}>
        Historical base rates, not advice. Past regime-conditional returns don&apos;t predict future
        results; Dawo never executes trades.
      </div>
    </section>
  );
}
