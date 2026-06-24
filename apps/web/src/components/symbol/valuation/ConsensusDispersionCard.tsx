"use client";

import React, { useState } from "react";
import type { ConsensusDispersion } from "@/lib/symbolTypes";
import { Jargon } from "@/components/shared/Jargon";

const SIGNAL_CONFIG: Record<string, { tone: string; chip: string; verdict: (sym: string) => string }> = {
  low: {
    tone: "var(--tone-good, #22c55e)",
    chip: "Analysts agree",
    verdict: (sym) => `Wall Street broadly agrees on ${sym}’s earnings outlook`,
  },
  moderate: {
    tone: "var(--tone-warn, #f59e0b)",
    chip: "Some disagreement",
    verdict: (sym) => `Analysts are somewhat split on ${sym}’s earnings — estimates vary meaningfully`,
  },
  high: {
    tone: "var(--tone-bad, #f87171)",
    chip: "Wide disagreement",
    verdict: (sym) => `Analysts can’t agree on ${sym} — treat any single estimate with caution`,
  },
};

function fmtEps(v?: number | null): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return `$${v.toFixed(2)}`;
}

export function ConsensusDispersionCard({
  dispersion,
  symbol,
  gated,
}: {
  dispersion?: ConsensusDispersion | null;
  symbol: string;
  gated?: boolean;
}) {
  const [open, setOpen] = useState(true);

  if (!dispersion || !dispersion.dispersion_signal) return null;

  const sig = dispersion.dispersion_signal;
  const cfg = SIGNAL_CONFIG[sig] || SIGNAL_CONFIG.moderate;
  const conviction = dispersion.consensus_conviction;
  const hasDetail =
    dispersion.eps_est_high != null ||
    dispersion.eps_dispersion != null ||
    dispersion.num_analysts != null;

  return (
    <div
      style={{
        padding: "14px 16px",
        background: "var(--card, #16181c)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderRadius: 10,
      }}
    >
      {/* Header */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 8,
          marginBottom: 8,
        }}
      >
        <span
          className="rd-sechead"
          style={{
            fontSize: "0.7rem",
            fontWeight: 700,
            textTransform: "uppercase",
            letterSpacing: "0.06em",
            color: "var(--muted)",
          }}
        >
          Analyst Agreement
        </span>
        <Jargon term="consensus_dispersion" iconOnly />
        <span
          style={{
            fontSize: "0.62rem",
            fontWeight: 700,
            color: cfg.tone,
            padding: "2px 7px",
            borderRadius: 4,
            background: `color-mix(in srgb, ${cfg.tone} 12%, transparent)`,
            border: `1px solid color-mix(in srgb, ${cfg.tone} 25%, transparent)`,
          }}
        >
          {cfg.chip}
        </span>
        {conviction && (
          <span
            style={{
              fontSize: "0.6rem",
              color: "var(--muted)",
              marginLeft: "auto",
            }}
          >
            Conviction: {conviction}
          </span>
        )}
      </div>

      {/* Verdict line */}
      <div
        style={{
          fontSize: "0.82rem",
          color: "var(--text)",
          lineHeight: 1.4,
          marginBottom: hasDetail ? 6 : 0,
        }}
      >
        {cfg.verdict(symbol)}
      </div>

      {/* Expandable detail (Pro only) */}
      {hasDetail && (
        <>
          <button
            type="button"
            onClick={() => setOpen((o) => !o)}
            style={{
              background: "transparent",
              border: "none",
              padding: 0,
              cursor: "pointer",
              fontFamily: "inherit",
              fontSize: "0.66rem",
              color: "var(--muted)",
              marginTop: 4,
            }}
          >
            {open ? "Hide details" : "Show details"}
          </button>
          {open && (
            <div style={{ marginTop: 8, fontSize: "0.74rem" }}>
              {gated ? (
                <div
                  style={{
                    padding: "8px 12px",
                    background: "var(--surface, var(--card2))",
                    border: "1px solid var(--border-soft, var(--border))",
                    borderRadius: 6,
                    color: "var(--muted)",
                    fontSize: "0.68rem",
                  }}
                >
                  EPS range, dispersion, and analyst count available on Pro
                </div>
              ) : (
                <div
                  style={{
                    display: "grid",
                    gridTemplateColumns: "auto 1fr auto",
                    gap: "6px 12px",
                    color: "var(--text-2)",
                    fontSize: "0.72rem",
                    lineHeight: 1.5,
                  }}
                >
                  {dispersion.eps_est_high != null &&
                    dispersion.eps_est_low != null && (
                      <>
                        <span style={{ color: "var(--muted)" }}>EPS range</span>
                        <span className="rd-num" style={{ fontWeight: 600, color: "var(--text)" }}>
                          {fmtEps(dispersion.eps_est_low)} – {fmtEps(dispersion.eps_est_high)}
                        </span>
                        <span style={{ color: "var(--muted)", fontSize: "0.64rem" }}>
                          low to high estimate
                        </span>
                      </>
                    )}
                  {dispersion.eps_dispersion != null && (
                    <>
                      <span style={{ color: "var(--muted)" }}>Dispersion</span>
                      <span className="rd-num" style={{ fontWeight: 600, color: "var(--text)" }}>
                        {dispersion.eps_dispersion.toFixed(2)}
                      </span>
                      <span style={{ color: "var(--muted)", fontSize: "0.64rem" }}>
                        range / mean
                      </span>
                    </>
                  )}
                  {dispersion.num_analysts != null && (
                    <>
                      <span style={{ color: "var(--muted)" }}>Analysts covering</span>
                      <span className="rd-num" style={{ fontWeight: 600, color: "var(--text)" }}>
                        {dispersion.num_analysts}
                      </span>
                      <span />
                    </>
                  )}
                  {conviction && (
                    <>
                      <span style={{ color: "var(--muted)" }}>
                        <Jargon term="consensus_conviction_composite" label="Conviction" />
                      </span>
                      <span style={{ fontWeight: 600, color: "var(--text)" }}>
                        {conviction}
                      </span>
                      <span style={{ color: "var(--muted)", fontSize: "0.64rem" }}>
                        depth + agreement + revisions
                      </span>
                    </>
                  )}
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
