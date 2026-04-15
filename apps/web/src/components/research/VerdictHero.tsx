"use client";

import { viewLabel, viewColor, convictionColor, convictionLabel, fmtMktCap } from "@/lib/signals";
import { ScorecardDisplay } from "./ScorecardDisplay";
import type { ResearchContext } from "@/components/opportunities/OpportunityCard";

type Props = {
  symbol: string;
  name?: string | null;
  sector?: string | null;
  industry?: string | null;
  price?: number | null;
  dayChangePct?: number | null;
  view?: string | null;
  conviction?: number | null;
  upsidePct?: number | null;
  targetBase?: number | null;
  scorecard?: Record<string, any> | null;
  isEtf?: boolean;
  context?: ResearchContext | null;
};

export function VerdictHero({
  symbol,
  name,
  sector,
  industry,
  price,
  dayChangePct,
  view,
  conviction,
  upsidePct,
  targetBase,
  scorecard,
  isEtf,
  context,
}: Props) {
  const vLabel = view ? viewLabel(view) : null;
  const vColor = view ? viewColor(view) : "var(--muted)";
  const convPct = conviction ?? null;
  const convColor = convPct != null ? convictionColor(convPct) : "var(--muted)";
  const convLbl = convPct != null ? convictionLabel(convPct) : null;

  // Format upside
  const upside = upsidePct != null
    ? (upsidePct < 5 ? (upsidePct * 100).toFixed(1) : upsidePct.toFixed(1))
    : null;

  return (
    <div style={{ padding: "20px 0 16px", borderBottom: "1px solid var(--border)" }}>
      {/* Row 1: Symbol + Name + Sector */}
      <div style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap", marginBottom: 8 }}>
        <span style={{ fontSize: "1.2rem", fontWeight: 800, color: "var(--text)", letterSpacing: "-0.02em" }}>
          {name || symbol}
        </span>
        {name && (
          <span style={{ fontSize: "0.82rem", fontWeight: 600, color: "var(--muted)" }}>({symbol})</span>
        )}
        {isEtf && (
          <span style={{ fontSize: "0.6rem", fontWeight: 700, color: "var(--accent, #1A8FD4)", background: "rgba(26,143,212,0.12)", borderRadius: 4, padding: "2px 6px", letterSpacing: "0.04em" }}>ETF</span>
        )}
        <span style={{ fontSize: "0.72rem", color: "var(--muted)" }}>
          {[sector, industry].filter(Boolean).join(" \u00B7 ")}
        </span>
      </div>

      {/* Row 2: Price + Verdict badge */}
      <div style={{ display: "flex", alignItems: "center", gap: 14, marginBottom: 16 }}>
        {price != null && (
          <span style={{ fontSize: "1.4rem", fontWeight: 700, color: "var(--text)" }}>
            ${price.toFixed(2)}
          </span>
        )}
        {dayChangePct != null && (
          <span style={{ fontSize: "0.82rem", fontWeight: 600, color: dayChangePct >= 0 ? "var(--tone-good)" : "var(--tone-bad)" }}>
            {dayChangePct >= 0 ? "+" : ""}{dayChangePct.toFixed(2)}%
          </span>
        )}
        {vLabel && (
          <span style={{
            display: "inline-flex",
            padding: "5px 16px",
            borderRadius: 18,
            background: `${vColor}20`,
            border: `1px solid ${vColor}50`,
            color: vColor,
            fontSize: "0.78rem",
            fontWeight: 800,
            letterSpacing: "0.04em",
            textTransform: "uppercase" as const,
          }}>
            {vLabel}
          </span>
        )}
      </div>

      {/* Scorecard */}
      <ScorecardDisplay scorecard={scorecard} />

      {/* Conviction bar + Upside */}
      {convPct != null && (
        <div style={{ display: "flex", alignItems: "center", gap: 14, marginTop: 16 }}>
          <div style={{ flex: 1, maxWidth: 320 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <span style={{ fontSize: "0.68rem", color: "var(--muted)", fontWeight: 600, minWidth: 60 }}>Conviction</span>
              <div style={{ flex: 1, background: "rgba(255,255,255,0.08)", borderRadius: 4, height: 8, overflow: "hidden" }}>
                <div style={{ width: `${convPct}%`, background: convColor, height: "100%", borderRadius: 4 }} />
              </div>
              <span style={{ fontSize: "1rem", fontWeight: 700, color: convColor, minWidth: 36, textAlign: "right" }}>{convPct}%</span>
              <span style={{ fontSize: "0.68rem", color: convColor, fontWeight: 600, letterSpacing: "0.06em", textTransform: "uppercase" as const, minWidth: 56 }}>{convLbl}</span>
            </div>
          </div>
          {upside != null && targetBase != null && (
            <div style={{ textAlign: "right" }}>
              <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginBottom: 2 }}>Upside to target</div>
              <div style={{ fontSize: "0.92rem", fontWeight: 700, color: "var(--tone-good)" }}>
                +{upside}% (${targetBase.toFixed(0)})
              </div>
            </div>
          )}
        </div>
      )}

      {/* Context bar */}
      {context && (
        <ContextBar context={context} />
      )}
    </div>
  );
}

// ── Context bar (opportunity or holding) ─────────────────────────────────────

function ContextBar({ context }: { context: ResearchContext }) {
  if (context.source === "opportunity") {
    return (
      <div style={{
        marginTop: 14,
        padding: "8px 12px",
        background: "rgba(26,143,212,0.05)",
        border: "1px solid rgba(26,143,212,0.12)",
        borderRadius: 8,
        display: "flex",
        flexWrap: "wrap",
        alignItems: "center",
        gap: 8,
        fontSize: "0.75rem",
        color: "var(--text)",
      }}>
        {context.channel && (
          <span style={{
            fontSize: "0.62rem",
            fontWeight: 700,
            color: "var(--accent, #1A8FD4)",
            background: "rgba(26,143,212,0.12)",
            borderRadius: 6,
            padding: "2px 8px",
            textTransform: "uppercase" as const,
            letterSpacing: "0.04em",
          }}>
            {context.channel.replace(/_/g, " ")}
          </span>
        )}
        {context.opportunity_score != null && (
          <span>Score: <strong>{context.opportunity_score}</strong></span>
        )}
        {context.portfolio_tags?.map((tag) => (
          <span key={tag} style={{ fontSize: "0.65rem", color: "var(--accent, #1A8FD4)", background: "rgba(26,143,212,0.08)", borderRadius: 4, padding: "1px 6px" }}>
            {tag}
          </span>
        ))}
      </div>
    );
  }

  if (context.source === "holding") {
    return (
      <div style={{
        marginTop: 14,
        padding: "8px 12px",
        background: "rgba(255,255,255,0.03)",
        border: "1px solid var(--border)",
        borderRadius: 8,
        display: "flex",
        flexWrap: "wrap",
        alignItems: "center",
        gap: 12,
        fontSize: "0.75rem",
        color: "var(--muted)",
      }}>
        {context.qty != null && <span>You hold <strong style={{ color: "var(--text)" }}>{context.qty} shares</strong></span>}
        {context.mkt_value != null && <span>${context.mkt_value.toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>}
        {context.unrealized_pnl != null && (
          <span style={{ color: context.unrealized_pnl >= 0 ? "var(--tone-good)" : "var(--tone-bad)", fontWeight: 600 }}>
            {context.unrealized_pnl >= 0 ? "+" : ""}${context.unrealized_pnl.toLocaleString(undefined, { maximumFractionDigits: 0 })}
          </span>
        )}
        {context.weight_pct != null && <span>{context.weight_pct.toFixed(1)}% of portfolio</span>}
      </div>
    );
  }

  return null;
}
