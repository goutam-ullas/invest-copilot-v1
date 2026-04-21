"use client";

import type { UnifiedOpportunity } from "@/lib/types";
import { ChannelBadge } from "./ChannelBadge";
import { convictionColor, convictionLabel } from "@/lib/signals";

export type ResearchContext = {
  source: "opportunity" | "holding" | "search" | "copilot";
  channel?: string;
  channel_reason?: string;
  portfolio_tags?: string[];
  opportunity_score?: number;
  portfolio_fit_score?: number;
  why_now?: string;
  // Holding context
  qty?: number;
  avg_cost?: number;
  mkt_value?: number;
  unrealized_pnl?: number;
  weight_pct?: number;
};

type Props = {
  opportunity: UnifiedOpportunity;
  variant: "compact" | "standard" | "expanded";
  onOpenResearch: (symbol: string, context?: ResearchContext) => void;
  /** Compare mode (expanded variant only) */
  compareSelected?: boolean;
  onToggleCompare?: (symbol: string, e: React.MouseEvent) => void;
};

function fmtUpside(v: number | null | undefined): string {
  // Phase 7.22/F2: DB canonical form is fraction (0.14 = +14%). Always
  // multiply by 100 for display. The old `v < 5 ? v * 100 : v` heuristic
  // was a band-aid for the mixed-units write-path bug (Phase 7.22/F1)
  // which is now fixed. Heuristic removed so a real +5% upside renders
  // as +5%, not +500%.
  if (v == null) return "\u2014";
  const pct = v * 100;
  const sign = pct >= 0 ? "+" : "";
  return `${sign}${pct.toFixed(0)}%`;
}

function buildContext(opp: UnifiedOpportunity): ResearchContext {
  return {
    source: "opportunity",
    channel: opp.channel,
    channel_reason: opp.channel_reason,
    portfolio_tags: opp.portfolio_tags,
    opportunity_score: opp.opportunity_score,
    portfolio_fit_score: opp.portfolio_fit_score,
    why_now: opp.why_now ?? undefined,
  };
}

// ── Compact variant ──────────────────────────────────────────────────────────

function CompactCard({ opportunity: o, onOpenResearch }: Omit<Props, "variant">) {
  const upside = o.upside_pct != null ? fmtUpside(o.upside_pct) : null;
  return (
    <div
      onClick={() => onOpenResearch(o.symbol, buildContext(o))}
      style={{
        background: "var(--card, #12121e)",
        border: "1px solid var(--border)",
        borderRadius: 10,
        padding: "12px 14px",
        cursor: "pointer",
        transition: "border-color 0.15s",
      }}
      onMouseEnter={(e) => (e.currentTarget.style.borderColor = "rgba(26,143,212,0.4)")}
      onMouseLeave={(e) => (e.currentTarget.style.borderColor = "var(--border)")}
    >
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
        <span style={{ fontSize: "0.88rem", fontWeight: 700, color: "var(--text)" }}>{o.symbol}</span>
        <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
          {o.opportunity_score != null && (
            <span style={{ fontSize: "0.72rem", fontWeight: 700, color: "var(--accent, #1A8FD4)" }}>{o.opportunity_score}</span>
          )}
          {upside && (
            <span style={{ fontSize: "0.72rem", fontWeight: 600, color: "var(--tone-good)" }}>{upside}</span>
          )}
        </span>
      </div>
      <ChannelBadge channel={o.channel} showTooltip={false} compact />
      <p style={{ fontSize: "0.75rem", color: "var(--muted)", lineHeight: 1.45, marginTop: 6, marginBottom: 0, overflow: "hidden", textOverflow: "ellipsis", display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical" as const }}>
        {o.channel_reason || o.summary || ""}
      </p>
    </div>
  );
}

// ── Standard variant ─────────────────────────────────────────────────────────

function StandardCard({ opportunity: o, onOpenResearch }: Omit<Props, "variant">) {
  const conv = o.conviction ?? null;
  const upside = o.upside_pct != null ? fmtUpside(o.upside_pct) : null;
  return (
    <div
      onClick={() => onOpenResearch(o.symbol, buildContext(o))}
      style={{
        background: "var(--card, #12121e)",
        border: "1px solid var(--border)",
        borderRadius: 12,
        padding: "16px 18px",
        cursor: "pointer",
        transition: "border-color 0.15s",
      }}
      onMouseEnter={(e) => (e.currentTarget.style.borderColor = "rgba(26,143,212,0.4)")}
      onMouseLeave={(e) => (e.currentTarget.style.borderColor = "var(--border)")}
    >
      {/* Header */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: 8 }}>
        <div>
          <span style={{ fontSize: "0.92rem", fontWeight: 700, color: "var(--text)" }}>{o.symbol}</span>
          {o.sector && <span style={{ fontSize: "0.72rem", color: "var(--muted)", marginLeft: 8 }}>{o.sector}</span>}
        </div>
        {o.opportunity_score != null && (
          <span style={{ fontSize: "0.84rem", fontWeight: 800, color: "var(--accent, #1A8FD4)" }}>{o.opportunity_score}</span>
        )}
      </div>

      <ChannelBadge channel={o.channel} />

      {/* Reason */}
      <p style={{ fontSize: "0.8rem", color: "var(--text)", lineHeight: 1.5, margin: "10px 0 6px", overflow: "hidden", textOverflow: "ellipsis", display: "-webkit-box", WebkitLineClamp: 3, WebkitBoxOrient: "vertical" as const }}>
        {o.channel_reason || o.summary || ""}
      </p>

      {/* Risk callout */}
      {o.primary_risk && (
        <p style={{ fontSize: "0.72rem", color: "rgba(248,113,113,0.85)", margin: "0 0 8px", lineHeight: 1.4 }}>
          {"\u26A0"} {o.primary_risk}
        </p>
      )}

      {/* Metrics row */}
      <div style={{ display: "flex", alignItems: "center", gap: 12, marginTop: 8 }}>
        {conv != null && (
          <div style={{ flex: 1 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
              <div style={{ flex: 1, background: "rgba(255,255,255,0.08)", borderRadius: 3, height: 5, overflow: "hidden" }}>
                <div style={{ width: `${conv}%`, background: convictionColor(conv), height: "100%", borderRadius: 3 }} />
              </div>
              <span style={{ fontSize: "0.72rem", fontWeight: 700, color: convictionColor(conv), minWidth: 28 }}>{conv}%</span>
            </div>
          </div>
        )}
        {upside && (
          <span style={{ fontSize: "0.78rem", fontWeight: 700, color: "var(--tone-good)" }}>{upside}</span>
        )}
      </div>

      {/* Tags */}
      <div style={{ display: "flex", gap: 5, flexWrap: "wrap", marginTop: 8 }}>
        {o.portfolio_tags?.map((tag) => (
          <span key={tag} style={{ fontSize: "0.62rem", fontWeight: 600, color: "var(--accent, #1A8FD4)", background: "rgba(26,143,212,0.08)", borderRadius: 4, padding: "2px 6px" }}>
            {tag}
          </span>
        ))}
        {o.data_depth === "deep" && (
          <span style={{ fontSize: "0.62rem", fontWeight: 600, color: "var(--tone-good)", background: "rgba(34,197,94,0.08)", borderRadius: 4, padding: "2px 6px" }} title="Full analyst pipeline">
            Deep
          </span>
        )}
      </div>
    </div>
  );
}

// ── Expanded variant ─────────────────────────────────────────────────────────

function ExpandedCard({ opportunity: o, onOpenResearch, compareSelected, onToggleCompare }: Omit<Props, "variant">) {
  const conv = o.conviction ?? null;
  const upside = o.upside_pct != null ? fmtUpside(o.upside_pct) : null;
  const bullPct = o.probability_bull != null ? Math.round(o.probability_bull) : null;

  return (
    <div
      onClick={() => onOpenResearch(o.symbol, buildContext(o))}
      style={{
        background: "var(--card, #12121e)",
        border: "1px solid var(--border)",
        borderRadius: 14,
        padding: "18px 20px",
        cursor: "pointer",
        transition: "border-color 0.15s",
      }}
      onMouseEnter={(e) => (e.currentTarget.style.borderColor = "rgba(26,143,212,0.4)")}
      onMouseLeave={(e) => (e.currentTarget.style.borderColor = "var(--border)")}
    >
      {/* Header */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: 8 }}>
        <div>
          <span style={{ fontSize: "0.95rem", fontWeight: 700, color: "var(--text)" }}>{o.symbol}</span>
          {o.name && <span style={{ fontSize: "0.78rem", color: "var(--muted)", marginLeft: 8 }}>{o.name}</span>}
          {o.sector && <span style={{ fontSize: "0.68rem", color: "var(--muted)", marginLeft: 8 }}>{o.sector}</span>}
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          {o.opportunity_score != null && (
            <span style={{ fontSize: "0.88rem", fontWeight: 800, color: "var(--accent, #1A8FD4)" }}>{o.opportunity_score}</span>
          )}
          {onToggleCompare && (
            <button
              onClick={(e) => { e.stopPropagation(); onToggleCompare(o.symbol, e); }}
              title={compareSelected ? "Remove from comparison" : "Add to comparison"}
              style={{
                width: 20, height: 20, borderRadius: 4,
                border: `1.5px solid ${compareSelected ? "var(--accent, #1A8FD4)" : "rgba(255,255,255,0.2)"}`,
                background: compareSelected ? "var(--accent, #1A8FD4)" : "transparent",
                color: compareSelected ? "#fff" : "transparent",
                cursor: "pointer", display: "inline-flex", alignItems: "center", justifyContent: "center",
                fontSize: "0.65rem", fontWeight: 700, padding: 0, flexShrink: 0,
              }}
            >
              {compareSelected ? "\u2713" : ""}
            </button>
          )}
        </div>
      </div>

      <ChannelBadge channel={o.channel} />

      {/* Why Now callout */}
      {o.why_now && (
        <div style={{
          margin: "10px 0",
          padding: "8px 12px",
          background: "rgba(26,143,212,0.06)",
          border: "1px solid rgba(26,143,212,0.15)",
          borderRadius: 8,
          fontSize: "0.78rem",
          color: "var(--text)",
          lineHeight: 1.5,
        }}>
          <span style={{ fontSize: "0.62rem", fontWeight: 700, color: "var(--accent, #1A8FD4)", letterSpacing: "0.06em", textTransform: "uppercase" as const, display: "block", marginBottom: 3 }}>Why Now</span>
          {o.why_now}
        </div>
      )}

      {/* Reason */}
      <p style={{ fontSize: "0.82rem", color: "var(--text)", lineHeight: 1.55, margin: "8px 0", overflow: "hidden", textOverflow: "ellipsis", display: "-webkit-box", WebkitLineClamp: 3, WebkitBoxOrient: "vertical" as const }}>
        {o.channel_reason || o.summary || ""}
      </p>

      {/* Conviction + Upside */}
      <div style={{ display: "flex", alignItems: "center", gap: 14, margin: "10px 0" }}>
        {conv != null && (
          <div style={{ flex: 1 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
              <span style={{ fontSize: "0.65rem", color: "var(--muted)", minWidth: 24 }}>Conv</span>
              <div style={{ flex: 1, background: "rgba(255,255,255,0.08)", borderRadius: 3, height: 6, overflow: "hidden" }}>
                <div style={{ width: `${conv}%`, background: convictionColor(conv), height: "100%", borderRadius: 3 }} />
              </div>
              <span style={{ fontSize: "0.75rem", fontWeight: 700, color: convictionColor(conv), minWidth: 28 }}>{conv}%</span>
              <span style={{ fontSize: "0.62rem", color: convictionColor(conv), fontWeight: 600, textTransform: "uppercase" as const }}>{convictionLabel(conv)}</span>
            </div>
          </div>
        )}
        {upside && (
          <span style={{ fontSize: "0.82rem", fontWeight: 700, color: "var(--tone-good)" }}>{upside}</span>
        )}
      </div>

      {/* Bull probability */}
      {bullPct != null && (
        <div style={{ margin: "6px 0 10px" }}>
          <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 3 }}>
            <span style={{ fontSize: "0.65rem", fontWeight: 600, color: "#4ade80" }}>Bull {bullPct}%</span>
            <span style={{ fontSize: "0.65rem", fontWeight: 600, color: "#f87171" }}>{100 - bullPct}% Bear</span>
          </div>
          <div style={{ display: "flex", height: 5, borderRadius: 3, overflow: "hidden", background: "rgba(255,255,255,0.08)" }}>
            <div style={{ width: `${bullPct}%`, background: "#4ade80", borderRadius: "3px 0 0 3px" }} />
            <div style={{ width: `${100 - bullPct}%`, background: "#f87171", borderRadius: "0 3px 3px 0" }} />
          </div>
        </div>
      )}

      {/* Risk + Falsifier */}
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", margin: "6px 0" }}>
        {o.primary_risk && (
          <span style={{ fontSize: "0.7rem", color: "rgba(248,113,113,0.85)" }}>
            {"\u26A0"} {o.primary_risk.length > 60 ? o.primary_risk.slice(0, 60) + "\u2026" : o.primary_risk}
          </span>
        )}
        {o.falsifier && (
          <span style={{ fontSize: "0.7rem", color: "rgba(234,179,8,0.85)" }}>
            {"\u2620"} {o.falsifier.length > 50 ? o.falsifier.slice(0, 50) + "\u2026" : o.falsifier}
          </span>
        )}
      </div>

      {/* Tags */}
      <div style={{ display: "flex", gap: 5, flexWrap: "wrap", marginTop: 8 }}>
        {o.portfolio_tags?.map((tag) => (
          <span key={tag} style={{ fontSize: "0.62rem", fontWeight: 600, color: "var(--accent, #1A8FD4)", background: "rgba(26,143,212,0.08)", borderRadius: 4, padding: "2px 6px" }}>
            {tag}
          </span>
        ))}
        {o.data_depth === "deep" && (
          <span style={{ fontSize: "0.62rem", fontWeight: 600, color: "var(--tone-good)", background: "rgba(34,197,94,0.08)", borderRadius: 4, padding: "2px 6px" }} title="Full analyst pipeline">
            Deep
          </span>
        )}
      </div>

      {/* CTA */}
      <div style={{ textAlign: "right", marginTop: 10 }}>
        <span style={{ fontSize: "0.75rem", fontWeight: 600, color: "var(--accent, #1A8FD4)" }}>Research &rarr;</span>
      </div>
    </div>
  );
}

// ── Main export ──────────────────────────────────────────────────────────────

export function OpportunityCard(props: Props) {
  switch (props.variant) {
    case "compact":
      return <CompactCard {...props} />;
    case "standard":
      return <StandardCard {...props} />;
    case "expanded":
      return <ExpandedCard {...props} />;
    default:
      return <StandardCard {...props} />;
  }
}
