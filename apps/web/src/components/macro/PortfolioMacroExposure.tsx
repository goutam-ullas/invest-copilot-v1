"use client";

/**
 * PortfolioMacroExposure — your portfolio's weighted macro elasticity
 * vs the S&P 500 benchmark, plus sector breakdown + top-sensitive
 * holdings.
 *
 * Renders a "Connect a portfolio" CTA when has_holdings is false.
 */

import React, { useEffect, useState } from "react";
import { fetchPortfolioMacroExposure } from "@/lib/client";
import type { PortfolioMacroExposure as PME } from "@/lib/types";
import { Jargon } from "@/components/shared/Jargon";

function ElasticityBar({ value, max }: { value: number; max: number }) {
  const pct = Math.max(0, Math.min(100, (value / Math.max(0.001, max)) * 100));
  const color = value >= 0.9 ? "#f87171" : value >= 0.6 ? "#fbbf24" : "#4ade80";
  return (
    <div
      style={{
        position: "relative",
        height: 6,
        borderRadius: 999,
        background: "var(--border, rgba(255,255,255,0.10))",
        overflow: "hidden",
      }}
    >
      <div
        style={{
          position: "absolute",
          inset: 0,
          width: `${pct}%`,
          background: color,
          transition: "width 320ms ease-out",
        }}
      />
    </div>
  );
}

export function PortfolioMacroExposure() {
  const [data, setData] = useState<PME | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    fetchPortfolioMacroExposure()
      .then((d) => { if (!cancelled) setData(d); })
      .catch(() => { if (!cancelled) setData(null); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, []);

  if (loading) return null;

  if (!data || !data.has_holdings) {
    return (
      <div
        style={{
          background: "var(--card, #16181c)",
          border: "1px dashed var(--border, rgba(255,255,255,0.10))",
          borderRadius: 12,
          padding: "16px 20px",
          textAlign: "center",
          color: "var(--muted)",
          fontSize: "0.84rem",
        }}
      >
        Connect a portfolio to see how today's macro regime affects your
        specific holdings.
      </div>
    );
  }

  const userE = data.weighted_elasticity ?? 0;
  const benchE = data.benchmark_elasticity;
  const delta = data.delta_pct ?? 0;
  const max = Math.max(userE, benchE, 1.0) + 0.1;
  const isMoreSensitive = delta > 5;
  const isLessSensitive = delta < -5;
  const deltaTone = isMoreSensitive ? "#fbbf24" : isLessSensitive ? "#4ade80" : "var(--muted)";

  return (
    <div
      style={{
        background: "var(--card, #16181c)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderRadius: 12,
        padding: "16px 20px",
        display: "flex",
        flexDirection: "column",
        gap: 14,
      }}
    >
      <div
        className="rd-sechead"
        style={{
          fontSize: "0.76rem",
          textTransform: "uppercase",
          letterSpacing: "0.08em",
          fontWeight: 700,
          color: "var(--text)",
          display: "flex",
          alignItems: "center",
          gap: 6,
        }}
      >
        Your portfolio · macro exposure
        <Jargon term="macro_elasticity" iconOnly />
      </div>

      <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
          <span style={{ fontSize: "0.78rem", color: "var(--muted)" }}>Your book</span>
          <span className="rd-num" style={{ fontSize: "1rem", fontWeight: 700, fontVariantNumeric: "tabular-nums" }}>
            {userE.toFixed(2)}×
          </span>
        </div>
        <ElasticityBar value={userE} max={max} />
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginTop: 4 }}>
          <span style={{ fontSize: "0.78rem", color: "var(--muted)" }}>S&P 500</span>
          <span className="rd-num" style={{ fontSize: "0.9rem", fontWeight: 600, color: "var(--muted)", fontVariantNumeric: "tabular-nums" }}>
            {benchE.toFixed(2)}×
          </span>
        </div>
        <ElasticityBar value={benchE} max={max} />
      </div>

      {data.regime_implication && (
        <div
          style={{
            padding: "10px 12px",
            background: "rgba(26,143,212,0.05)",
            border: "1px solid rgba(26,143,212,0.18)",
            borderRadius: 8,
            fontSize: "0.82rem",
            color: "var(--text)",
            lineHeight: 1.5,
          }}
        >
          <span className="rd-num" style={{ color: deltaTone, fontWeight: 700 }}>
            {delta > 0 ? "+" : ""}{delta.toFixed(1)}% vs S&P:
          </span>{" "}
          {data.regime_implication}
        </div>
      )}

      {data.top_sensitive_holdings && data.top_sensitive_holdings.length > 0 && (
        <div>
          <div
            className="rd-sechead"
            style={{
              fontSize: "0.66rem",
              color: "var(--muted)",
              textTransform: "uppercase",
              letterSpacing: "0.06em",
              fontWeight: 600,
              marginBottom: 6,
            }}
          >
            Top sensitive holdings
          </div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
            {data.top_sensitive_holdings.map((h) => (
              <span
                key={h.symbol}
                title={`${h.symbol} · ${h.sector} · ${h.elasticity.toFixed(1)}× elasticity · ${h.weight_pct.toFixed(1)}% of book`}
                style={{
                  padding: "4px 10px",
                  fontSize: "0.78rem",
                  fontWeight: 600,
                  background: "var(--bg-inset)",
                  border: "1px solid var(--border, rgba(255,255,255,0.08))",
                  borderRadius: 999,
                  color: "var(--text)",
                }}
              >
                {h.symbol}{" "}
                <span className="rd-num" style={{ color: "var(--muted)", fontWeight: 500 }}>
                  {h.elasticity.toFixed(1)}×
                </span>
              </span>
            ))}
          </div>
        </div>
      )}

      {data.sector_breakdown && data.sector_breakdown.length > 0 && (
        <details style={{ marginTop: 4 }}>
          <summary
            style={{
              fontSize: "0.74rem",
              color: "var(--muted)",
              cursor: "pointer",
              userSelect: "none",
              padding: "4px 0",
            }}
          >
            Sector breakdown ({data.sector_breakdown.length})
          </summary>
          <div style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 8 }}>
            {data.sector_breakdown.map((s) => (
              <div
                key={s.sector}
                style={{
                  display: "grid",
                  gridTemplateColumns: "1fr auto auto",
                  gap: 12,
                  fontSize: "0.78rem",
                  padding: "4px 0",
                }}
              >
                <span style={{ color: "var(--text)" }}>{s.sector}</span>
                <span className="rd-num" style={{ color: "var(--muted)", fontVariantNumeric: "tabular-nums" }}>
                  {s.weight_pct.toFixed(1)}%
                </span>
                <span className="rd-num" style={{ color: "var(--muted)", fontVariantNumeric: "tabular-nums", minWidth: 40, textAlign: "right" }}>
                  {s.elasticity.toFixed(1)}×
                </span>
              </div>
            ))}
          </div>
        </details>
      )}
    </div>
  );
}
