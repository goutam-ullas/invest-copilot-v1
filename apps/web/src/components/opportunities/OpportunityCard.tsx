"use client";

import type { UnifiedOpportunity } from "@/lib/types";
import { ChannelBadge } from "./ChannelBadge";
import { ScenarioBar } from "./ScenarioBar";
import { convictionColor, convictionLabel, convictionTier, streetRatingLabel } from "@/lib/signals";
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

// \u2500\u2500 Helpers for the Street consensus row \u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500
type StreetSummary = {
  rating: string;
  ratingColor: string;
  buyPct: number | null;
  total: number;
  targetMean: number | null;
  targetUpsidePct: number | null;
};

function streetSummary(o: UnifiedOpportunity, currentPrice: number | null): StreetSummary | null {
  const sc = o.sell_side_consensus;
  if (!sc) return null;

  // Counts can be on `sc` directly (lib/types AnalystIdea.sell_side_consensus
  // exposes them) or absent for cold names. Cast through `any` because the
  // type spec doesn't enumerate them all.
  const c = sc as any;
  const sb = Number(c.strong_buy_count ?? c.strongBuyCount ?? 0) || 0;
  const b = Number(c.buy_count ?? c.buyCount ?? 0) || 0;
  const h = Number(c.hold_count ?? c.holdCount ?? 0) || 0;
  const s = Number(c.sell_count ?? c.sellCount ?? 0) || 0;
  const ss = Number(c.strong_sell_count ?? c.strongSellCount ?? 0) || 0;
  const total = sb + b + h + s + ss;
  const buyPct = total > 0 ? Math.round(((sb + b) / total) * 100) : null;

  // Rating: prefer the explicit string field; fall back to the
  // numeric `consensus_rating` (1-5 scale) via streetRatingLabel.
  let rating: string;
  if (typeof sc.rating === "string" && sc.rating.trim()) {
    rating = sc.rating.toUpperCase();
  } else if (typeof (c.consensus_rating ?? c.consensusRating) === "number") {
    rating = streetRatingLabel(c.consensus_rating ?? c.consensusRating).toUpperCase();
  } else if (buyPct != null) {
    // Final fallback: infer from buy_pct so we never render an empty Street row when we have counts.
    rating = buyPct >= 70 ? "BUY" : buyPct >= 30 ? "HOLD" : "SELL";
  } else {
    return null;
  }

  // Color the rating word by tone.
  const r = rating.toUpperCase();
  const ratingColor =
    r === "STRONG BUY" || r === "BUY"
      ? "var(--tone-good, #4ade80)"
      : r === "SELL" || r === "STRONG SELL"
      ? "var(--tone-bad, #f87171)"
      : "var(--muted)";

  const targetMean =
    typeof sc.target_mean === "number"
      ? sc.target_mean
      : typeof (c.targetMean ?? c.target_consensus ?? c.targetConsensus) === "number"
      ? (c.targetMean ?? c.target_consensus ?? c.targetConsensus)
      : null;

  const targetUpsidePct =
    targetMean != null && currentPrice != null && currentPrice > 0
      ? ((targetMean - currentPrice) / currentPrice) * 100
      : null;

  return { rating, ratingColor, buyPct, total, targetMean, targetUpsidePct };
}

function StandardCard({ opportunity: o, onOpenResearch }: Omit<Props, "variant">) {
  // Two parallel rows \u2014 Dawo's view + Street consensus \u2014 let the user
  // see at a glance both what we think AND what the market thinks. The
  // arrow next to each upside number anchors what the percentage means
  // (target upside, not YTD return).
  const conv = o.conviction ?? null;
  const currentPrice = o.live_price ?? o.price_snapshot?.price ?? null;
  const targetBase = o.target_range?.target_base ?? null;
  const view = o.view ?? null;
  const vChip = viewChipStyles(view);
  const street = streetSummary(o, currentPrice);

  const dawoUpsideTooltip =
    o.upside_pct != null &&
    o.upside_pct_at_analysis != null &&
    Math.abs((o.upside_pct_at_analysis ?? 0) - (o.upside_pct ?? 0)) >= 0.03
      ? `Upside at analysis: ${fmtUpside(o.upside_pct_at_analysis)}. Today's live: ${fmtUpside(o.upside_pct)}.`
      : `Implied upside to Dawo's 12-month target ($${typeof targetBase === "number" ? targetBase.toFixed(0) : "\u2014"}) vs current price ($${typeof currentPrice === "number" ? currentPrice.toFixed(0) : "\u2014"}).`;

  return (
    <div
      onClick={() => onOpenResearch(o.symbol, buildContext(o))}
      style={{
        background: "var(--card, #12121e)",
        border: "1px solid var(--border)",
        borderRadius: 12,
        padding: "12px 14px",
        cursor: "pointer",
        transition: "border-color 0.15s",
      }}
      onMouseEnter={(e) => (e.currentTarget.style.borderColor = "rgba(26,143,212,0.4)")}
      onMouseLeave={(e) => (e.currentTarget.style.borderColor = "var(--border)")}
    >
      {/* Row 1 \u2014 identity */}
      <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8, minWidth: 0 }}>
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

      {/* Row 2 \u2014 Dawo's view */}
      <ComparisonRow
        label="Dawo"
        verdictChip={
          vChip && view ? (
            <span
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 3,
                fontSize: "0.62rem",
                fontWeight: 800,
                letterSpacing: "0.06em",
                padding: "2px 7px",
                borderRadius: 4,
                background: vChip.bg,
                color: vChip.fg,
                textTransform: "uppercase" as const,
                whiteSpace: "nowrap",
              }}
              title={`Dawo view: ${view}`}
            >
              {(() => {
                const v = String(view).toUpperCase();
                if (v === "POSITIVE") return "UNDERVALUED";
                if (v === "NEGATIVE") return "OVERVALUED";
                return "FAIR VALUE";
              })()}
            </span>
          ) : null
        }
        rightExtra={
          conv != null && convictionTier(conv) ? (
            <span
              title={`Conviction ${Math.round(conv)} / 100`}
              style={{
                display: "inline-flex",
                alignItems: "center",
                fontSize: "0.58rem",
                fontWeight: 700,
                letterSpacing: "0.06em",
                padding: "2px 7px",
                borderRadius: 4,
                background: `${convictionColor(conv)}14`,
                border: `1px solid ${convictionColor(conv)}40`,
                color: convictionColor(conv),
                whiteSpace: "nowrap",
              }}
            >
              {convictionTier(conv)} CONVICTION
            </span>
          ) : null
        }
        upsidePct={o.upside_pct ?? null}
        upsideCaption="12-mo target"
        upsideTooltip={dawoUpsideTooltip}
      />

      {/* Row 3 \u2014 Street consensus. When `streetSummary()` returns null,
          render a muted placeholder so the row structure stays intact
          and the user understands the absence (rather than the row
          silently disappearing). Common cause: symbol outside FMP /
          Finnhub coverage \u2014 micro-cap, recent IPO, non-US listing. */}
      {street ? (
        <div style={{ marginTop: 4 }}>
          <ComparisonRow
            label="Street"
            verdictChip={
              <span
                style={{
                  display: "inline-flex",
                  alignItems: "baseline",
                  gap: 6,
                  fontSize: "0.74rem",
                  whiteSpace: "nowrap",
                }}
              >
                <span style={{ color: street.ratingColor, fontWeight: 800, letterSpacing: "0.04em" }}>
                  {street.rating}
                </span>
                {street.buyPct != null && street.total > 0 && (
                  <span style={{ color: "var(--muted)", fontSize: "0.66rem", fontWeight: 500 }}>
                    {"\u00B7"} {street.buyPct}% buy of {street.total}
                  </span>
                )}
              </span>
            }
            upsidePct={
              street.targetUpsidePct != null ? street.targetUpsidePct / 100 : null
            }
            upsideCaption="avg PT"
            upsideTooltip={
              street.targetMean != null
                ? `Average sell-side price target: $${street.targetMean.toFixed(0)}.`
                : undefined
            }
          />
        </div>
      ) : (
        <div
          style={{
            marginTop: 4,
            display: "flex",
            alignItems: "center",
            gap: 6,
            minWidth: 0,
          }}
          title="No sell-side analyst coverage from our data sources (FMP / Finnhub) for this symbol."
        >
          <span
            style={{
              fontSize: "0.56rem",
              fontWeight: 700,
              letterSpacing: "0.1em",
              textTransform: "uppercase" as const,
              color: "var(--muted)",
              flexShrink: 0,
            }}
          >
            Street
          </span>
          <span
            style={{
              fontSize: "0.7rem",
              color: "var(--muted)",
              fontStyle: "italic",
            }}
          >
            No analyst coverage
          </span>
        </div>
      )}

      {/* Row 4 \u2014 price anchor */}
      {currentPrice != null && targetBase != null && (
        <div style={{ marginTop: 6, fontSize: "0.7rem", color: "var(--muted)", fontVariantNumeric: "tabular-nums" }}>
          {fmtCurrency(currentPrice, "USD", "en-US", { maximumFractionDigits: currentPrice >= 100 ? 0 : 2 })}
          {" \u2192 "}
          <span style={{ color: "var(--text)", fontWeight: 600 }}>
            {fmtCurrency(targetBase, "USD", "en-US", { maximumFractionDigits: targetBase >= 100 ? 0 : 2 })}
          </span>
          <span style={{ marginLeft: 4, opacity: 0.7 }}>Dawo base</span>
        </div>
      )}

      {/* Row 5 \u2014 channel + reason */}
      <div style={{ display: "flex", alignItems: "flex-start", gap: 6, flexWrap: "wrap", marginTop: 10 }}>
        <ChannelBadge channel={o.channel} showTooltip={false} compact />
        {(o.channel_reason || o.summary) && (
          <p
            style={{
              flex: 1,
              minWidth: 0,
              fontSize: "0.76rem",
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

      {/* Row 6 \u2014 risk */}
      {o.primary_risk && (
        <p style={{ fontSize: "0.7rem", color: "rgba(248,113,113,0.85)", margin: "8px 0 0", lineHeight: 1.4 }}>
          {"\u26A0"} {o.primary_risk}
        </p>
      )}
    </div>
  );
}

/**
 * ComparisonRow \u2014 shared horizontal layout for the Dawo and Street rows.
 *
 *   [LABEL]  [verdict chip]   ... [arrow + upside %]  [caption]   [extra]
 *
 * Identical structure across both rows so the eye scans them as a
 * paired comparison.
 */
function ComparisonRow({
  label,
  verdictChip,
  upsidePct,
  upsideCaption,
  upsideTooltip,
  rightExtra,
}: {
  label: string;
  verdictChip: React.ReactNode;
  upsidePct: number | null;
  upsideCaption: string;
  upsideTooltip?: string;
  rightExtra?: React.ReactNode;
}) {
  const hasUpside = typeof upsidePct === "number" && Number.isFinite(upsidePct);
  const arrow = !hasUpside ? "" : upsidePct! > 0 ? "\u2191" : upsidePct! < 0 ? "\u2193" : "\u2192";
  const color = !hasUpside
    ? "var(--muted)"
    : upsidePct! > 0
    ? "var(--tone-good, #4ade80)"
    : upsidePct! < 0
    ? "var(--tone-bad, #f87171)"
    : "var(--muted)";
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0, flexWrap: "wrap" }}>
      <span
        style={{
          fontSize: "0.56rem",
          fontWeight: 700,
          letterSpacing: "0.1em",
          textTransform: "uppercase" as const,
          color: "var(--muted)",
          flexShrink: 0,
        }}
      >
        {label}
      </span>
      <span style={{ display: "inline-flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
        {verdictChip}
      </span>
      {hasUpside && (
        <span
          title={upsideTooltip}
          style={{
            display: "inline-flex",
            alignItems: "baseline",
            gap: 3,
            marginLeft: "auto",
            flexShrink: 0,
            fontVariantNumeric: "tabular-nums",
          }}
        >
          <span style={{ color, fontWeight: 700, fontSize: "0.82rem" }}>
            <span aria-hidden style={{ marginRight: 1 }}>{arrow}</span>
            {upsidePct! >= 0 ? "+" : ""}
            {fmtUpside(upsidePct!).replace(/^[+-]/, "")}
          </span>
        </span>
      )}
      {rightExtra && <span style={{ flexShrink: 0 }}>{rightExtra}</span>}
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
