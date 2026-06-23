"use client";

import React from "react";

type Props = {
  data: any;
  symbol?: string;
};

export function OptionsSignalCard({ data, symbol }: Props) {
  if (!data) return null;

  const iv = data.iv_surface;
  const gamma = data.dealer_gamma;
  const flow = data.options_flow;
  const credit = data.credit_quality;
  const regime = data.credit_regime;
  const sym = symbol || data.symbol || "???";

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      {/* IV Surface */}
      {iv && (
        <Section label="Implied Volatility Surface">
          <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 8 }}>
            <MetricTile label="30d IV" valueNum value={iv.atm_iv_30d != null ? `${(iv.atm_iv_30d * 100).toFixed(1)}%` : "—"} />
            <MetricTile label="90d IV" valueNum value={iv.atm_iv_90d != null ? `${(iv.atm_iv_90d * 100).toFixed(1)}%` : "—"} />
            <MetricTile
              label="Term Structure"
              valueNum
              value={iv.term_structure_slope != null ? `${iv.term_structure_slope > 0 ? "+" : ""}${(iv.term_structure_slope * 100).toFixed(1)}pp` : "—"}
              sublabel={iv.term_structure_slope > 0 ? "Contango (calm)" : iv.term_structure_slope < 0 ? "Backwardation (stressed)" : "Flat"}
            />
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 10, marginTop: 8 }}>
            <SkewBadge label={iv.skew_label} />
            {iv.risk_reversal_25d != null && (
              <span style={{ fontSize: "0.72rem", color: "var(--muted)" }}>
                25Δ Risk Reversal: <span className="rd-num">{(iv.risk_reversal_25d * 100).toFixed(1)}</span> vol pts
              </span>
            )}
          </div>
        </Section>
      )}

      {/* Dealer Gamma */}
      {gamma && (
        <Section label="Dealer Gamma Positioning">
          <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 8 }}>
            <MetricTile
              label="Net Gamma"
              valueNum
              value={gamma.net_gamma_usd != null ? `$${abbreviate(gamma.net_gamma_usd)}` : "—"}
              tone={gamma.gamma_label === "positive_gamma" ? "good" : "bad"}
            />
            <MetricTile
              label="Positioning"
              value={gamma.gamma_label === "positive_gamma" ? "Long Gamma" : "Short Gamma"}
              sublabel={gamma.gamma_label === "positive_gamma" ? "Dampens moves" : "Amplifies moves"}
              tone={gamma.gamma_label === "positive_gamma" ? "good" : "bad"}
            />
            <MetricTile
              label="Flip Point"
              valueNum
              value={gamma.flip_point != null ? `$${gamma.flip_point.toFixed(0)}` : "—"}
              sublabel="Price magnet"
            />
          </div>

          {/* Gamma Ladder — horizontal bars */}
          {gamma.gamma_ladder?.length > 0 && (
            <div style={{ marginTop: 8 }}>
              <GammaLadder ladder={gamma.gamma_ladder} currentPrice={gamma.underlying_price} />
            </div>
          )}

          {gamma.positioning_summary && (
            <p style={{ fontSize: "0.74rem", color: "var(--text-2)", margin: "8px 0 0", lineHeight: 1.5 }}>
              {gamma.positioning_summary}
            </p>
          )}
        </Section>
      )}

      {/* Options Flow */}
      {flow && (
        <Section label="Options Flow">
          <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 8 }}>
            <MetricTile
              label="Flow Direction"
              value={flow.label === "bullish_flow" ? "Bullish" : flow.label === "bearish_flow" ? "Bearish" : "Neutral"}
              tone={flow.label === "bullish_flow" ? "good" : flow.label === "bearish_flow" ? "bad" : undefined}
            />
            <MetricTile
              label="Unusual Call $"
              valueNum
              value={flow.call_unusual_prem_usd ? `$${abbreviate(flow.call_unusual_prem_usd)}` : "—"}
            />
            <MetricTile
              label="Unusual Put $"
              valueNum
              value={flow.put_unusual_prem_usd ? `$${abbreviate(flow.put_unusual_prem_usd)}` : "—"}
            />
          </div>
          {flow.put_call_volume_ratio != null && (
            <span style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 4 }}>
              Put/Call ratio: <span className="rd-num">{flow.put_call_volume_ratio.toFixed(2)}</span>
              {flow.put_call_volume_ratio > 1.2 ? " (elevated put demand)" : flow.put_call_volume_ratio < 0.7 ? " (call-heavy)" : ""}
            </span>
          )}
        </Section>
      )}

      {/* Credit Quality */}
      {(credit || regime) && (
        <Section label="Credit Signal">
          <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 8 }}>
            {credit && (
              <MetricTile
                label={`${sym} Quality`}
                value={credit.credit_quality?.replace("_", " ") || "—"}
                tone={credit.distress_flag ? "bad" : credit.credit_quality === "investment_grade" ? "good" : undefined}
              />
            )}
            {regime && (
              <>
                <MetricTile
                  label="BAA-AAA Spread"
                  valueNum
                  value={regime.baa_aaa_spread_bps != null ? `${regime.baa_aaa_spread_bps} bps` : "—"}
                />
                <MetricTile
                  label="Credit Regime"
                  value={regime.credit_regime || "—"}
                  tone={regime.credit_regime === "normal" ? "good" : regime.credit_regime === "crisis" || regime.credit_regime === "stress" ? "bad" : undefined}
                />
              </>
            )}
          </div>
        </Section>
      )}

      {/* Empty state */}
      {!iv && !gamma && !flow && !credit && !regime && (
        <div style={{ fontSize: "0.8rem", color: "var(--muted)", padding: 12 }}>
          No options data available for {sym}. Options signals require an active options chain.
        </div>
      )}
    </div>
  );
}

// ─── Sub-components ───────────────────────────────────────────────

function Section({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <div style={{
        fontSize: "0.64rem",
        fontWeight: 700,
        letterSpacing: "0.06em",
        textTransform: "uppercase",
        color: "var(--muted)",
        marginBottom: 6,
      }}>
        {label}
      </div>
      {children}
    </div>
  );
}

function MetricTile({ label, value, sublabel, tone, valueNum }: {
  label: string;
  value: string;
  sublabel?: string;
  tone?: "good" | "bad";
  valueNum?: boolean;
}) {
  const color = tone === "good" ? "var(--tone-good)" : tone === "bad" ? "var(--tone-bad)" : "var(--text)";
  return (
    <div style={{
      padding: "6px 8px",
      borderRadius: 6,
      background: "var(--card2, var(--surface, rgba(255,255,255,0.03)))",
      border: "1px solid var(--border-soft, var(--border))",
    }}>
      <div style={{ fontSize: "0.6rem", fontWeight: 600, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.04em" }}>
        {label}
      </div>
      <div className={valueNum ? "rd-num" : undefined} style={{ fontSize: "0.82rem", fontWeight: 600, color, fontVariantNumeric: "tabular-nums", marginTop: 2 }}>
        {value}
      </div>
      {sublabel && (
        <div style={{ fontSize: "0.62rem", color: "var(--muted)", marginTop: 1 }}>{sublabel}</div>
      )}
    </div>
  );
}

function SkewBadge({ label }: { label?: string }) {
  if (!label || label === "unknown") return null;
  const tone = label === "bullish" ? "good" : label === "bearish" ? "bad" : undefined;
  const bg = tone === "good" ? "rgba(74,222,128,0.12)" : tone === "bad" ? "rgba(248,113,113,0.12)" : "rgba(255,255,255,0.06)";
  const color = tone === "good" ? "var(--tone-good)" : tone === "bad" ? "var(--tone-bad)" : "var(--text-2)";
  return (
    <span style={{
      padding: "2px 8px",
      borderRadius: 4,
      fontSize: "0.68rem",
      fontWeight: 600,
      background: bg,
      color,
      textTransform: "capitalize",
    }}>
      {label} skew
    </span>
  );
}

function GammaLadder({ ladder, currentPrice }: { ladder: { strike: number; gamma_usd: number }[]; currentPrice?: number }) {
  if (!ladder.length) return null;
  const maxAbs = Math.max(...ladder.map(r => Math.abs(r.gamma_usd)));
  if (maxAbs === 0) return null;

  // Show top 8 by magnitude
  const top = [...ladder].sort((a, b) => Math.abs(b.gamma_usd) - Math.abs(a.gamma_usd)).slice(0, 8);
  top.sort((a, b) => a.strike - b.strike);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
      {top.map((r) => {
        const pct = (r.gamma_usd / maxAbs) * 100;
        const isPositive = r.gamma_usd > 0;
        const isCurrentStrike = currentPrice && Math.abs(r.strike - currentPrice) < currentPrice * 0.02;
        return (
          <div key={r.strike} style={{ display: "flex", alignItems: "center", gap: 4, height: 18 }}>
            <span className="rd-num" style={{
              width: 44,
              fontSize: "0.62rem",
              fontWeight: isCurrentStrike ? 700 : 500,
              fontVariantNumeric: "tabular-nums",
              color: isCurrentStrike ? "var(--accent)" : "var(--muted)",
              textAlign: "right",
              flexShrink: 0,
            }}>
              ${r.strike}
            </span>
            <div style={{ flex: 1, height: 12, position: "relative", borderRadius: 2, overflow: "hidden", background: "rgba(255,255,255,0.03)" }}>
              <div style={{
                position: "absolute",
                left: isPositive ? "50%" : `${50 + pct / 2}%`,
                width: `${Math.abs(pct) / 2}%`,
                height: "100%",
                background: isPositive ? "rgba(74,222,128,0.5)" : "rgba(248,113,113,0.5)",
                borderRadius: 2,
              }} />
              <div style={{ position: "absolute", left: "50%", top: 0, bottom: 0, width: 1, background: "var(--border)" }} />
            </div>
            <span className="rd-num" style={{
              width: 52,
              fontSize: "0.58rem",
              fontVariantNumeric: "tabular-nums",
              color: isPositive ? "var(--tone-good)" : "var(--tone-bad)",
              textAlign: "right",
              flexShrink: 0,
            }}>
              {isPositive ? "+" : ""}{abbreviate(r.gamma_usd)}
            </span>
          </div>
        );
      })}
    </div>
  );
}

function abbreviate(n: number): string {
  const abs = Math.abs(n);
  if (abs >= 1e9) return `${(n / 1e9).toFixed(1)}B`;
  if (abs >= 1e6) return `${(n / 1e6).toFixed(1)}M`;
  if (abs >= 1e3) return `${(n / 1e3).toFixed(0)}K`;
  return n.toFixed(0);
}
