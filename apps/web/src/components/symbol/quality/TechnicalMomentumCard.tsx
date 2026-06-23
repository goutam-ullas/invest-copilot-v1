"use client";

import React, { useState } from "react";
import type { AdvancedTechnicals, TechInterpretation } from "@/lib/symbolTypes";
import { Jargon } from "@/components/shared/Jargon";

const TONE_COLOR: Record<string, string> = {
  good: "var(--tone-good, #22c55e)",
  warn: "var(--tone-warn, #f59e0b)",
  bad: "var(--tone-bad, #f87171)",
  info: "var(--tone-info, #60a5fa)",
};

function fmtStoch(k?: number | null, d?: number | null): string {
  const parts: string[] = [];
  if (k != null) parts.push(`%K: ${k.toFixed(0)}`);
  if (d != null) parts.push(`%D: ${d.toFixed(0)}`);
  if (!parts.length) return "—";
  let tag = "";
  if (k != null) {
    if (k > 80) tag = " (overbought)";
    else if (k < 20) tag = " (oversold)";
  }
  return parts.join(", ") + tag;
}

function fmtPrice(v?: number | null): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return `$${v.toFixed(2)}`;
}

function InterpretationItem({ item }: { item: TechInterpretation }) {
  const color = TONE_COLOR[item.tone] || TONE_COLOR.info;
  return (
    <div style={{ display: "flex", gap: 10, alignItems: "flex-start" }}>
      <span
        style={{
          width: 8,
          height: 8,
          borderRadius: "50%",
          background: color,
          flexShrink: 0,
          marginTop: 5,
        }}
      />
      <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
        <span style={{ fontWeight: 600, fontSize: "0.8rem", color: "var(--text)" }}>
          {item.label}
        </span>
        <span style={{ fontSize: "0.72rem", color: "var(--text-2)", lineHeight: 1.4 }}>
          {item.detail}
        </span>
      </div>
    </div>
  );
}

export function TechnicalMomentumCard({
  technicals,
  gated,
}: {
  technicals?: AdvancedTechnicals | null;
  gated?: boolean;
}) {
  const [showRaw, setShowRaw] = useState(true);

  if (!technicals) return null;

  const interps = technicals.interpretations || [];
  const hasRawData =
    technicals.macd_signal_str != null ||
    technicals.bb_pct_b != null ||
    technicals.stoch_k != null ||
    technicals.obv_trend != null;

  if (interps.length === 0 && !hasRawData) return null;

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
          fontSize: "0.7rem",
          fontWeight: 700,
          textTransform: "uppercase",
          letterSpacing: "0.06em",
          color: "var(--muted)",
          marginBottom: 10,
        }}
      >
        Price Momentum Signals
      </div>

      {/* Interpretations */}
      {interps.length > 0 ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          {interps.map((item) => (
            <InterpretationItem key={item.id} item={item} />
          ))}
        </div>
      ) : (
        <div
          style={{
            fontSize: "0.76rem",
            color: "var(--muted)",
            lineHeight: 1.4,
          }}
        >
          No notable momentum patterns right now
        </div>
      )}

      {/* Expandable raw data (Pro only) */}
      {hasRawData && (
        <>
          <button
            type="button"
            onClick={() => setShowRaw((o) => !o)}
            style={{
              background: "transparent",
              border: "none",
              padding: 0,
              cursor: "pointer",
              fontFamily: "inherit",
              fontSize: "0.66rem",
              color: "var(--muted)",
              marginTop: 10,
            }}
          >
            {showRaw ? "Hide technical details" : "Technical details"}
          </button>
          {showRaw && (
            <div style={{ marginTop: 8 }}>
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
                  Raw indicator values available on Pro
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
                  {technicals.macd_signal_str != null && (
                    <>
                      <span style={{ color: "var(--muted)" }}>
                        <Jargon term="macd" />
                      </span>
                      <span style={{ fontWeight: 600, color: "var(--text)" }}>
                        {technicals.macd_signal_str.replace(/_/g, " ")}
                      </span>
                      <span />
                    </>
                  )}
                  {technicals.bb_pct_b != null && (
                    <>
                      <span style={{ color: "var(--muted)" }}>
                        <Jargon term="bollinger_bands" />
                      </span>
                      <span className="rd-num" style={{ fontWeight: 600, color: "var(--text)" }}>
                        %B: {technicals.bb_pct_b.toFixed(2)}
                        {technicals.bb_squeeze ? " (squeeze)" : ""}
                      </span>
                      <span />
                    </>
                  )}
                  {technicals.obv_trend != null && (
                    <>
                      <span style={{ color: "var(--muted)" }}>
                        <Jargon term="obv" />
                      </span>
                      <span style={{ fontWeight: 600, color: "var(--text)" }}>
                        {technicals.obv_trend}
                        {technicals.obv_divergence ? " (divergence)" : ""}
                      </span>
                      <span />
                    </>
                  )}
                  {technicals.stoch_k != null && (
                    <>
                      <span style={{ color: "var(--muted)" }}>
                        <Jargon term="stochastic" />
                      </span>
                      <span className="rd-num" style={{ fontWeight: 600, color: "var(--text)" }}>
                        {fmtStoch(technicals.stoch_k, technicals.stoch_d)}
                      </span>
                      <span />
                    </>
                  )}
                  {technicals.volume_climax != null && (
                    <>
                      <span style={{ color: "var(--muted)" }}>Volume climax</span>
                      <span style={{ fontWeight: 600, color: "var(--text)" }}>
                        {technicals.volume_climax.replace(/_/g, " ")}
                      </span>
                      <span />
                    </>
                  )}
                  {(technicals.pivot_s1 != null || technicals.pivot_r1 != null) && (
                    <>
                      <span style={{ color: "var(--muted)" }}>
                        <Jargon term="pivot_levels" />
                      </span>
                      <span className="rd-num" style={{ fontWeight: 600, color: "var(--text)" }}>
                        S1: {fmtPrice(technicals.pivot_s1)} / R1: {fmtPrice(technicals.pivot_r1)}
                      </span>
                      <span />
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
