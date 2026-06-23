"use client";

/**
 * ReverseDcfCard — Phase 5.5d readout. Two stat tiles + divergence bar.
 *
 * Answers: "what growth rate is the market pricing in, and how does
 * that compare to consensus / our model?"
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
          <StatTile
            label="Market-implied growth (5y)"
            value={typeof implied === "number" ? `${(implied * 100).toFixed(1)}%` : "—"}
            tone={typeof implied === "number" ? (implied >= 0.15 ? "bad" : implied >= 0.08 ? "warn" : "good") : undefined}
            subtitle={typeof implied === "number" && implied >= 0.15 ? "High expectations" : "Modest expectations"}
          />
          {typeof consensus === "number" && (
            <StatTile
              label="Consensus NTM growth"
              value={`${(consensus * 100).toFixed(1)}%`}
              // 2026-05-15 — same tone scale as implied growth so the
              // two cards read consistently. ≥15% = warn (peak Street
              // optimism is a fade risk); ≥8% = good (reasonable growth
              // expectation); below = neutral (could be mature / value).
              tone={consensus >= 0.15 ? "warn" : consensus >= 0.08 ? "good" : undefined}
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
        </div>
      </div>
    </div>
  );
}

function StatTile({
  label,
  value,
  subtitle,
  tone,
}: {
  label: string;
  value: string;
  subtitle?: string;
  tone?: "good" | "bad" | "warn";
}) {
  const color =
    tone === "good"
      ? "var(--tone-good, #4ade80)"
      : tone === "bad"
      ? "var(--tone-bad, #f87171)"
      : tone === "warn"
      ? "var(--tone-warn, #fbbf24)"
      : "var(--text)";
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

  const overvalued = gapBps > 0;
  const gapColor = overvalued ? "var(--tone-bad, #f87171)" : "var(--tone-good, #4ade80)";

  return (
    <div style={{ position: "relative", height: 52 }}>
      <div
        style={{
          position: "absolute",
          top: 22,
          left: 0,
          right: 0,
          height: 6,
          background:
            "linear-gradient(90deg, rgba(74,222,128,0.25), rgba(251,191,36,0.25), rgba(248,113,113,0.3))",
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
        {overvalued ? "+" : ""}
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
