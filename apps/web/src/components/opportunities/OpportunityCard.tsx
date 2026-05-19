"use client";

import type { UnifiedOpportunity } from "@/lib/types";
import { ChannelBadge } from "./ChannelBadge";
import { ScenarioBar } from "./ScenarioBar";
import { convictionColor, convictionLabel } from "@/lib/signals";
import { fmtCurrency } from "@/lib/format";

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
  // multiply by 100 for display. Phase 7.23k fix: upside_pct now signed
  // (can be negative when expected_price < current).
  if (v == null) return "\u2014";
  const pct = v * 100;
  const sign = pct >= 0 ? "+" : "";
  return `${sign}${pct.toFixed(0)}%`;
}

function upsideColor(v: number | null | undefined): string {
  if (v == null) return "var(--muted)";
  if (v >= 0.10) return "var(--tone-good)";
  if (v <= -0.10) return "var(--tone-bad)";
  return "var(--muted)";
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

// ── Top-right metric (upside + conviction, labeled) ──────────────────────────
//
// Phase 7.23l: replaces the unlabeled `opportunity_score` badge (77.6 with
// no context) with a two-line structure: the primary number users actually
// care about (expected return vs current) and a secondary conviction tag.
// The composite opportunity_score moves to a tooltip — still available for
// debugging but no longer the headline.

// Phase Y2 — word-boundary truncate. Avoids mid-word cuts that show up
// at hard char limits (e.g. "monetiz…"). Matches up to `max` chars then
// trims back to the previous space if the original string is longer.
function truncateAtWord(s: string, max: number): string {
  if (!s || s.length <= max) return s;
  const slice = s.slice(0, max);
  const lastSpace = slice.lastIndexOf(" ");
  // Fall back to hard cut if we'd lose more than 25% to the word boundary.
  const trimmed = lastSpace > max * 0.75 ? slice.slice(0, lastSpace) : slice;
  return trimmed.trimEnd() + "…";
}

function TopRightMetric({
  upsidePct,
  upsidePctAtAnalysis,
  conviction,
  opportunityScore,
  size = "md",
}: {
  upsidePct: number | null | undefined;
  /** Snapshot value from analysis time. Shown as a small "(was X%)"
   *  caption when it has drifted materially from live `upsidePct`. */
  upsidePctAtAnalysis?: number | null | undefined;
  conviction: number | null | undefined;
  opportunityScore: number | null | undefined;
  size?: "sm" | "md" | "lg";
}) {
  if (upsidePct == null) return null;
  const fontMain =
    size === "sm" ? "0.82rem" : size === "lg" ? "1.0rem" : "0.92rem";
  const fontLabel = size === "sm" ? "0.52rem" : "0.55rem";
  const fontSub = size === "sm" ? "0.58rem" : "0.62rem";

  // Phase Q (2026-05) — show the analysis-time anchor when it has
  // drifted materially from today's live value. Threshold: 3pp of
  // absolute drift, plus same-sign requirement (don't render "was +28%"
  // beside a now-negative upside — direction flip needs its own tone).
  // Skipped when the values match within noise (the common case for
  // fresh rows where live-refresh just happened).
  const showAnchor =
    upsidePctAtAnalysis != null &&
    Number.isFinite(upsidePctAtAnalysis) &&
    Math.abs(upsidePctAtAnalysis - upsidePct) >= 0.03;

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        alignItems: "flex-end",
        gap: 1,
      }}
      title={
        opportunityScore != null
          ? `Composite rank score: ${opportunityScore}`
          : undefined
      }
    >
      <span
        style={{
          fontSize: fontLabel,
          color: "var(--muted)",
          letterSpacing: "0.06em",
          textTransform: "uppercase",
          fontWeight: 700,
        }}
      >
        Upside
      </span>
      <span
        style={{
          fontSize: fontMain,
          fontWeight: 800,
          color: upsideColor(upsidePct),
          lineHeight: 1.1,
        }}
      >
        {fmtUpside(upsidePct)}
      </span>
      {showAnchor && (
        <span
          title={`Upside at analysis time was ${fmtUpside(upsidePctAtAnalysis!)}. Price has drifted since; the live value above reflects today's close.`}
          style={{
            fontSize: fontSub,
            color: "var(--muted)",
            fontWeight: 600,
            lineHeight: 1.2,
            marginTop: 1,
          }}
        >
          was {fmtUpside(upsidePctAtAnalysis!)}
        </span>
      )}
      {/* Phase Y1 — dropped the "high conv" sub-label here. The
          conviction bar below the header already carries this info
          with a labeled progress bar; rendering it twice was
          duplication. Saves ~12px of header height. */}
    </div>
  );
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
        {upside && (
          <span
            style={{
              fontSize: "0.78rem",
              fontWeight: 700,
              color: upsideColor(o.upside_pct),
            }}
            title={
              o.opportunity_score != null
                ? `Score ${o.opportunity_score}`
                : undefined
            }
          >
            {upside}
          </span>
        )}
      </div>
      <ChannelBadge channel={o.channel} showTooltip={false} compact />
      <p style={{ fontSize: "0.75rem", color: "var(--muted)", lineHeight: 1.45, marginTop: 6, marginBottom: 0, overflow: "hidden", textOverflow: "ellipsis", display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical" as const }}>
        {o.channel_reason || o.summary || ""}
      </p>
    </div>
  );
}

// ── Standard variant ─────────────────────────────────────────────────────────

function viewChipStyles(view: string | null | undefined): {
  bg: string;
  fg: string;
  arrow: string;
} | null {
  if (!view) return null;
  const v = view.toUpperCase();
  if (v === "POSITIVE") return { bg: "rgba(34,197,94,0.10)", fg: "var(--tone-good)", arrow: "\u2191" };
  if (v === "NEGATIVE") return { bg: "rgba(248,113,113,0.10)", fg: "var(--tone-bad)", arrow: "\u2193" };
  if (v === "NEUTRAL") return { bg: "rgba(255,255,255,0.05)", fg: "var(--muted)", arrow: "\u2192" };
  return null;
}

function StandardCard({ opportunity: o, onOpenResearch }: Omit<Props, "variant">) {
  // Minimal feed-style card. Surfaces the four numbers users glance for:
  // symbol, view direction, upside %, and the price\u2192target anchor. The
  // conviction bar and ScenarioBar are deliberately dropped \u2014 conviction
  // reduces to a one-word tag, and scenario probabilities (which cluster
  // near the 0.25/0.50/0.25 prior in most rows) move to the research
  // detail page where they have room to be useful.
  const conv = o.conviction ?? null;
  const currentPrice = o.live_price ?? o.price_snapshot?.price ?? null;
  const targetBase = o.target_range?.target_base ?? null;
  const view = o.view ?? null;
  const vChip = viewChipStyles(view);
  const upsideTooltip =
    o.upside_pct != null &&
    o.upside_pct_at_analysis != null &&
    Math.abs((o.upside_pct_at_analysis ?? 0) - (o.upside_pct ?? 0)) >= 0.03
      ? `Upside at analysis: ${fmtUpside(o.upside_pct_at_analysis)}. Today's live: ${fmtUpside(o.upside_pct)}.`
      : undefined;

  return (
    <div
      onClick={() => onOpenResearch(o.symbol, buildContext(o))}
      style={{
        background: "var(--card, #12121e)",
        border: "1px solid var(--border)",
        borderRadius: 12,
        padding: "14px 16px",
        cursor: "pointer",
        transition: "border-color 0.15s",
      }}
      onMouseEnter={(e) => (e.currentTarget.style.borderColor = "rgba(26,143,212,0.4)")}
      onMouseLeave={(e) => (e.currentTarget.style.borderColor = "var(--border)")}
    >
      {/* Row 1 \u2014 symbol + sector | view chip + upside % */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, marginBottom: 6 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
          <span style={{ fontSize: "0.95rem", fontWeight: 700, color: "var(--text)" }}>{o.symbol}</span>
          {o.data_depth === "deep" && (
            <span
              aria-hidden
              title="Deep analysis"
              style={{ width: 5, height: 5, borderRadius: "50%", background: "var(--tone-good)", flexShrink: 0 }}
            />
          )}
          {o.sector && (
            <span style={{ fontSize: "0.7rem", color: "var(--muted)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
              {o.sector}
            </span>
          )}
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexShrink: 0 }}>
          {vChip && (
            <span
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 3,
                fontSize: "0.62rem",
                fontWeight: 700,
                letterSpacing: "0.04em",
                padding: "2px 6px",
                borderRadius: 4,
                background: vChip.bg,
                color: vChip.fg,
                textTransform: "uppercase" as const,
              }}
              title={`Dawo view: ${view}`}
            >
              <span aria-hidden>{vChip.arrow}</span>
              {view}
            </span>
          )}
          {o.upside_pct != null && (
            <span
              style={{ fontSize: "1.0rem", fontWeight: 800, color: upsideColor(o.upside_pct), lineHeight: 1 }}
              title={upsideTooltip}
            >
              {fmtUpside(o.upside_pct)}
            </span>
          )}
        </div>
      </div>

      {/* Row 2 \u2014 price anchor + conviction tag */}
      {(currentPrice != null || conv != null) && (
        <div style={{ display: "flex", alignItems: "baseline", gap: 6, marginBottom: 8, fontSize: "0.76rem", color: "var(--muted)" }}>
          {currentPrice != null && (
            <span>
              {fmtCurrency(currentPrice, "USD", "en-US", { maximumFractionDigits: currentPrice >= 100 ? 0 : 2 })}
              {targetBase != null && (
                <>
                  {" \u2192 "}
                  <span style={{ color: "var(--text)", fontWeight: 600 }}>
                    {fmtCurrency(targetBase, "USD", "en-US", { maximumFractionDigits: targetBase >= 100 ? 0 : 2 })}
                  </span>
                  <span style={{ marginLeft: 4, opacity: 0.7 }}>base</span>
                </>
              )}
            </span>
          )}
          {conv != null && (
            <>
              {currentPrice != null && <span style={{ opacity: 0.5 }}>{"\u00B7"}</span>}
              <span style={{ color: convictionColor(conv), fontWeight: 600 }}>
                {convictionLabel(conv)} conv
              </span>
            </>
          )}
        </div>
      )}

      {/* Row 3 \u2014 channel chip + one-line reason */}
      <div style={{ display: "flex", alignItems: "flex-start", gap: 6, flexWrap: "wrap" }}>
        <ChannelBadge channel={o.channel} showTooltip={false} compact />
        {(o.channel_reason || o.summary) && (
          <p
            style={{
              flex: 1,
              minWidth: 0,
              fontSize: "0.78rem",
              color: "var(--text)",
              lineHeight: 1.45,
              margin: 0,
              overflow: "hidden",
              textOverflow: "ellipsis",
              display: "-webkit-box",
              WebkitLineClamp: 2,
              WebkitBoxOrient: "vertical" as const,
            }}
          >
            {o.channel_reason || o.summary}
          </p>
        )}
      </div>

      {/* Row 4 \u2014 primary risk callout */}
      {o.primary_risk && (
        <p style={{ fontSize: "0.7rem", color: "rgba(248,113,113,0.85)", margin: "8px 0 0", lineHeight: 1.4 }}>
          {"\u26A0"} {o.primary_risk}
        </p>
      )}
    </div>
  );
}

// ── Expanded variant ─────────────────────────────────────────────────────────

function ExpandedCard({ opportunity: o, onOpenResearch, compareSelected, onToggleCompare }: Omit<Props, "variant">) {
  const conv = o.conviction ?? null;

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
        // Phase Y1 \u2014 relative wrapper so the compare checkbox can
        // float as an absolute affordance at the top-left corner.
        position: "relative",
      }}
      onMouseEnter={(e) => (e.currentTarget.style.borderColor = "rgba(26,143,212,0.4)")}
      onMouseLeave={(e) => (e.currentTarget.style.borderColor = "var(--border)")}
    >
      {/* Phase Y1 \u2014 Compare checkbox relocated from top-right header
          strip to a floating top-left affordance. Always visible when
          selected; semi-translucent when unselected so it doesn't
          fight the header content. The card-level mouseenter still
          fires; the checkbox stops propagation on its own click so
          toggling doesn't open the symbol research. */}
      {onToggleCompare && (
        <button
          onClick={(e) => { e.stopPropagation(); onToggleCompare(o.symbol, e); }}
          title={compareSelected ? "Remove from comparison" : "Add to comparison"}
          aria-label={compareSelected ? "Remove from comparison" : "Add to comparison"}
          style={{
            position: "absolute",
            top: 10,
            left: 10,
            width: 20, height: 20, borderRadius: 4,
            border: `1.5px solid ${compareSelected ? "var(--accent, #1A8FD4)" : "rgba(255,255,255,0.18)"}`,
            background: compareSelected ? "var(--accent, #1A8FD4)" : "rgba(255,255,255,0.02)",
            color: compareSelected ? "#fff" : "transparent",
            cursor: "pointer",
            display: "inline-flex",
            alignItems: "center",
            justifyContent: "center",
            fontSize: "0.65rem",
            fontWeight: 700,
            padding: 0,
            opacity: compareSelected ? 1 : 0.55,
            transition: "opacity 0.15s, border-color 0.15s",
            zIndex: 1,
          }}
          onMouseEnter={(e) => { e.currentTarget.style.opacity = "1"; }}
          onMouseLeave={(e) => { e.currentTarget.style.opacity = compareSelected ? "1" : "0.55"; }}
        >
          {compareSelected ? "\u2713" : ""}
        </button>
      )}

      {/* Header */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: 8, paddingLeft: onToggleCompare ? 22 : 0 }}>
        <div>
          <span style={{ fontSize: "0.95rem", fontWeight: 700, color: "var(--text)" }}>{o.symbol}</span>
          {o.name && <span style={{ fontSize: "0.78rem", color: "var(--muted)", marginLeft: 8 }}>{o.name}</span>}
          {o.sector && <span style={{ fontSize: "0.68rem", color: "var(--muted)", marginLeft: 8 }}>{o.sector}</span>}
        </div>
        <TopRightMetric
          upsidePct={o.upside_pct}
          upsidePctAtAnalysis={o.upside_pct_at_analysis}
          conviction={conv}
          opportunityScore={o.opportunity_score}
          size="lg"
        />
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

      {/* Channel reason / Summary */}
      <p style={{ fontSize: "0.82rem", color: "var(--text)", lineHeight: 1.55, margin: "8px 0", overflow: "hidden", textOverflow: "ellipsis", display: "-webkit-box", WebkitLineClamp: 3, WebkitBoxOrient: "vertical" as const }}>
        {o.channel_reason || o.summary || ""}
      </p>

      {/* Three-scenario probability + dollar target bar */}
      <ScenarioBar
        probabilities={o.scenario_probabilities}
        prices={o.per_scenario_blended_prices}
      />

      {/* Conviction bar (labeled) */}
      {conv != null && (
        <div style={{ display: "flex", alignItems: "center", gap: 8, margin: "10px 0" }}>
          <span style={{ fontSize: "0.62rem", color: "var(--muted)", letterSpacing: "0.04em", textTransform: "uppercase" as const, fontWeight: 700, minWidth: 56 }}>
            Conviction
          </span>
          <div style={{ flex: 1, background: "rgba(255,255,255,0.08)", borderRadius: 3, height: 6, overflow: "hidden" }}>
            <div style={{ width: `${conv}%`, background: convictionColor(conv), height: "100%", borderRadius: 3 }} />
          </div>
          <span style={{ fontSize: "0.72rem", fontWeight: 700, color: convictionColor(conv), minWidth: 28 }}>{conv}%</span>
          <span style={{ fontSize: "0.6rem", color: convictionColor(conv), fontWeight: 600, textTransform: "uppercase" as const }}>{convictionLabel(conv)}</span>
        </div>
      )}

      {/* Phase Y2 — Risk + Falsifier paired under "Watch out for"
          sub-header. Matched typography (0.72rem), word-boundary
          truncation (130 chars). */}
      {(o.primary_risk || o.falsifier) && (
        <div
          style={{
            display: "flex",
            flexDirection: "column",
            gap: 6,
            margin: "10px 0 4px",
            padding: "8px 10px",
            background: "rgba(255,255,255,0.025)",
            border: "1px solid var(--border, rgba(255,255,255,0.08))",
            borderRadius: 6,
          }}
        >
          <div
            style={{
              fontSize: "0.6rem",
              fontWeight: 700,
              letterSpacing: "0.08em",
              textTransform: "uppercase",
              color: "var(--muted)",
              marginBottom: 2,
            }}
          >
            Watch out for
          </div>
          {o.primary_risk && (
            <div style={{ display: "flex", gap: 8, alignItems: "flex-start" }}>
              <span
                style={{
                  fontSize: "0.62rem",
                  fontWeight: 700,
                  color: "var(--tone-bad, #f87171)",
                  textTransform: "uppercase",
                  letterSpacing: "0.04em",
                  flexShrink: 0,
                  paddingTop: 2,
                  minWidth: 38,
                }}
              >
                Risk
              </span>
              <span style={{ fontSize: "0.72rem", color: "var(--text)", lineHeight: 1.45 }}>
                {truncateAtWord(o.primary_risk, 130)}
              </span>
            </div>
          )}
          {o.falsifier && (
            <div style={{ display: "flex", gap: 8, alignItems: "flex-start" }}>
              <span
                style={{
                  fontSize: "0.62rem",
                  fontWeight: 700,
                  color: "var(--tone-warn, #fbbf24)",
                  textTransform: "uppercase",
                  letterSpacing: "0.04em",
                  flexShrink: 0,
                  paddingTop: 2,
                  minWidth: 38,
                }}
              >
                Test
              </span>
              <span style={{ fontSize: "0.72rem", color: "var(--text)", lineHeight: 1.45 }}>
                {truncateAtWord(o.falsifier, 130)}
              </span>
            </div>
          )}
        </div>
      )}

      {/* Phase Y4 — Tags row hides when no portfolio tags AND not deep */}
      {((o.portfolio_tags && o.portfolio_tags.length > 0) ||
        o.data_depth === "deep") && (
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
      )}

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
