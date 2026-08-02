"use client";

/**
 * ReverseDcfCard — Phase 5.5d readout. Two stat tiles + divergence bar.
 *
 * Answers: "what growth rate is the market pricing in, and how does
 * that compare to consensus / our model?"
 *
 * ── 2026-08-02: THIS CARD NO LONGER RENDERS A VALUATION VERDICT ───────────
 * It used to colour the implied growth rate on a good/warn/bad scale (>=15%
 * red, >=8% amber, below green), subtitle it "High expectations", paint the
 * axis green->amber->red, and colour the consensus gap by sign under a
 * variable literally named `overvalued`. Every one of those encodes the claim
 * "high implied growth => expensive => avoid".
 *
 * That claim was MEASURED on 736 point-in-time cells (9 annual anchors, 96
 * symbols, 2017-2025) and is not supported:
 *
 *   - the implied bar is largely a STYLE EXPOSURE, rho -0.53 to quality-value
 *     and +0.30 to momentum. Residualised against those, its raw +0.172 IC
 *     falls to +0.079 (CI90 [-0.008, +0.154]) against a measured null floor of
 *     +0.056 on the same cells;
 *   - the RAW relationship runs the OPPOSITE way to the colouring: higher
 *     implied growth preceded HIGHER forward returns over that window;
 *   - the value gap itself has no measurable skill in either direction
 *     (-0.018, CI90 [-0.080, +0.048], inside the null band);
 *   - and a survivorship-free universe attenuates what is left by 2.7x.
 *
 * See services/api/docs/forecasting/implied-bar-ic-results.md.
 *
 * The NUMBERS stay: "the growth rate that makes a DCF equal today's price" is
 * a well-defined, useful fact, and the comparison to consensus is real
 * information about disagreement. What is gone is the part that told the user
 * what to conclude from it. Colouring a factor loading red is publishing a
 * style tilt as a valuation judgement.
 * ─────────────────────────────────────────────────────────────────────────
 */

import React from "react";
import type { ReverseDcf } from "@/lib/symbolTypes";
import { SectionHeader } from "./ScenarioBars";
import { DataGapBand } from "./DataGapBand";

export type ReverseDcfCardProps = {
  reverseDcf?: ReverseDcf | null;
  modelGrowthPct?: number | null; // Dawo's base_growth assumption, if known
};

export function ReverseDcfCard({ reverseDcf, modelGrowthPct }: ReverseDcfCardProps) {
  if (!reverseDcf) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <SectionHeader title="Reverse DCF" hint="Market-implied 5y growth rate" />
        <DataGapBand
          title="Reverse DCF"
          explains="Backs out the revenue growth rate the market is currently pricing into this stock, then compares it to Street consensus. A large gap signals optimism or skepticism baked into the quote."
          gap="Requires the symbol's WACC + NTM EPS + consensus growth. Pipeline should produce one on every Dawo Research run — absence typically means the reverse_dcf tool returned null."
        />
      </div>
    );
  }

  const implied = reverseDcf.implied_growth_5y;
  const consensus = reverseDcf.consensus_growth_ntm;
  const gapBps = reverseDcf.implied_minus_consensus_bps;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader title="Reverse DCF" hint="Market-implied 5y growth rate" />
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "auto 1fr",
          gap: 16,
          padding: "14px 16px",
          background: "var(--card, #16181c)",
          border: "1px solid var(--border, rgba(255,255,255,0.08))",
          borderRadius: 10,
        }}
      >
        <div style={{ display: "flex", flexDirection: "column", gap: 10, minWidth: 180 }}>
          {/* No `tone`. A growth rate is not good or bad — see the header note. */}
          <StatTile
            label="Market-implied growth (5y)"
            value={typeof implied === "number" ? `${(implied * 100).toFixed(1)}%` : "—"}
            subtitle="What today's price has to assume"
          />
          {/* 2026-05-15 gave this the same tone scale as implied growth "so the
              two cards read consistently". Both are gone: consistency with an
              unsupported claim is not a reason to keep it. */}
          {typeof consensus === "number" && (
            <StatTile
              label="Consensus NTM growth"
              value={`${(consensus * 100).toFixed(1)}%`}
              subtitle="Street average"
            />
          )}
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 10, justifyContent: "center" }}>
          {typeof gapBps === "number" && typeof implied === "number" && typeof consensus === "number" ? (
            <DivergenceBar
              impliedPct={implied * 100}
              consensusPct={consensus * 100}
              modelPct={typeof modelGrowthPct === "number" ? modelGrowthPct * 100 : null}
              gapBps={gapBps}
            />
          ) : (
            <div style={{ fontSize: "0.76rem", color: "var(--muted)", fontStyle: "italic" }}>
              Consensus growth not available for direct comparison.
            </div>
          )}
          {reverseDcf.interpretation && (
            <div
              style={{
                fontSize: "0.76rem",
                color: "var(--text)",
                opacity: 0.88,
                lineHeight: 1.45,
              }}
            >
              {reverseDcf.interpretation}
            </div>
          )}
          {/* Says out loud what the colours used to imply. Removing a
              misleading signal without replacing it leaves the reader to
              supply the same conclusion from habit. */}
          <div
            style={{
              fontSize: "0.7rem",
              color: "var(--muted)",
              lineHeight: 1.45,
              borderTop: "1px solid var(--border-soft, var(--border))",
              paddingTop: 6,
            }}
          >
            A gap either way is disagreement, not a verdict. We tested this bar
            against realised 12-month returns on 736 point-in-time cells: it
            behaves mostly as a growth/momentum tilt, and a high implied rate did
            not predict weaker returns. Read it as what the price assumes — not
            as cheap or expensive.
          </div>
        </div>
      </div>
    </div>
  );
}

// The `tone` prop is REMOVED, not merely unused. Leaving an optional
// good/warn/bad on a growth-rate tile is an invitation to pass it again, and
// the next person to do so would have no way of knowing it encodes a claim
// that was measured and did not hold.
function StatTile({
  label,
  value,
  subtitle,
}: {
  label: string;
  value: string;
  subtitle?: string;
}) {
  const color = "var(--text)";
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
      <div
        style={{
          fontSize: "0.58rem",
          textTransform: "uppercase",
          letterSpacing: "0.06em",
          color: "var(--muted)",
        }}
      >
        {label}
      </div>
      <div
        className="rd-num"
        style={{
          fontSize: "1.4rem",
          fontWeight: 700,
          color,
          lineHeight: 1.1,
          fontVariantNumeric: "tabular-nums",
        }}
      >
        {value}
      </div>
      {subtitle && (
        <div style={{ fontSize: "0.66rem", color: "var(--muted)" }}>{subtitle}</div>
      )}
    </div>
  );
}

function DivergenceBar({
  impliedPct,
  consensusPct,
  modelPct,
  gapBps,
}: {
  impliedPct: number;
  consensusPct: number;
  modelPct: number | null;
  gapBps: number;
}) {
  // Range: -5% to max(impliedPct, consensusPct, 25)+5 for headroom
  const all = [impliedPct, consensusPct, modelPct].filter(
    (v): v is number => typeof v === "number",
  );
  const minV = Math.min(-5, Math.min(...all));
  const maxV = Math.max(25, Math.max(...all)) + 5;
  const span = maxV - minV;
  const pos = (v: number) => ((v - minV) / span) * 100;

  // Was `overvalued = gapBps > 0`, painting the gap red above consensus and
  // green below. On 736 PIT cells the gap has no measurable skill in either
  // direction, so the sign is not a verdict and is no longer coloured as one.
  // The marker stays the PROMINENT one to read, but it must NOT be --accent:
  // the Dawo marker below already uses it, so both rendered identically and the
  // reader could not tell "what the market assumes" from "what Dawo assumes" —
  // the one distinction this chart exists to draw. Caught by looking at it in
  // both themes; a type-check cannot see a colour collision.
  const gapColor = "var(--text)";

  return (
    <div style={{ position: "relative", height: 52 }}>
      {/* Neutral track. The old green→amber→red gradient made "further right"
          mean "worse", which is the claim the measurement does not support. */}
      <div
        style={{
          position: "absolute",
          top: 22,
          left: 0,
          right: 0,
          height: 6,
          background: "var(--border-strong, var(--border))",
          borderRadius: 3,
        }}
      />
      {/* Consensus marker */}
      <Marker x={pos(consensusPct)} label="Cons." sub={`${consensusPct.toFixed(1)}%`} color="var(--muted)" />
      {/* Implied marker (prominent) */}
      <Marker
        x={pos(impliedPct)}
        label="Market"
        sub={`${impliedPct.toFixed(1)}%`}
        color={gapColor}
        primary
      />
      {/* Model marker (Dawo) */}
      {typeof modelPct === "number" && (
        <Marker
          x={pos(modelPct)}
          label="Dawo"
          sub={`${modelPct.toFixed(1)}%`}
          color="var(--accent, #1A8FD4)"
        />
      )}
      {/* Gap annotation */}
      <div
        className="rd-num"
        style={{
          position: "absolute",
          top: -2,
          right: 0,
          fontSize: "0.62rem",
          color: gapColor,
          fontWeight: 700,
        }}
      >
        {gapBps > 0 ? "+" : ""}
        {gapBps} bps
      </div>
    </div>
  );
}

function Marker({
  x,
  label,
  sub,
  color,
  primary,
}: {
  x: number;
  label: string;
  sub: string;
  color: string;
  primary?: boolean;
}) {
  return (
    <div
      style={{
        position: "absolute",
        top: 10,
        left: `${x}%`,
        transform: "translateX(-50%)",
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        gap: 2,
      }}
    >
      <div
        style={{
          width: primary ? 10 : 6,
          height: primary ? 10 : 6,
          borderRadius: "50%",
          background: color,
          boxShadow: primary ? `0 0 0 2px var(--bg, #0a0b0d)` : undefined,
          marginTop: primary ? 5 : 7,
        }}
      />
      <div
        style={{
          fontSize: "0.58rem",
          color,
          fontWeight: primary ? 700 : 500,
          textTransform: "uppercase",
          letterSpacing: "0.04em",
          marginTop: 2,
          whiteSpace: "nowrap",
        }}
      >
        {label} <span className="rd-num">{sub}</span>
      </div>
    </div>
  );
}
