"use client";

/**
 * OpportunityCard — single unified design used everywhere an
 * opportunity surfaces (Opportunities tab grid, Research → Explore
 * Next, Portfolio Overview "Ideas worth a look" teaser).
 *
 * 2026-05-20 — Compact + Standard + Expanded three-variant API
 * collapsed into a single canonical card. The Standard variant's
 * Dawo + Street comparison rows are now folded into the Expanded
 * variant's richer layout (Why-Now + scenario bar + conviction
 * bar + Watch-out + tags), giving every surface the same fully
 * informed card. The legacy `variant` prop is gone; callers just
 * render `<OpportunityCard opportunity={o} onOpenResearch={…} />`.
 *
 * Section order, top to bottom:
 *   1. Header — symbol · sector · UPSIDE callout (right)
 *   2. Channel badge
 *   3. Why Now callout (when present)
 *   4. Channel reason (1-2 lines)
 *   5. Scenario bar (Bear / Base / Bull with $ targets)
 *   6. Dawo + Street comparison rows
 *   7. Conviction bar
 *   8. Watch out for (Risk + Test / Falsifier)
 *   9. Tags row + Deep badge
 *  10. Research → CTA
 */

import { useState } from "react";
import type { UnifiedOpportunity } from "@/lib/types";
import { ChannelBadge } from "./ChannelBadge";
import { CompanyHoverCard } from "@/components/shared/CompanyHoverCard";
import { ScenarioDistribution } from "./ScenarioDistribution";
import { convictionColor, convictionLabel, streetRatingLabel } from "@/lib/signals";
import { VerdictTrustLine } from "@/components/symbol/shared/VerdictTrustLine";

export type ResearchContext = {
  source: "opportunity" | "holding" | "search" | "copilot" | "onboarding" | "theme";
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
  onOpenResearch: (symbol: string, context?: ResearchContext) => void;
  /** Compare mode (rendered only when onToggleCompare is provided). */
  compareSelected?: boolean;
  onToggleCompare?: (symbol: string, e: React.MouseEvent) => void;
  /** Watchlist toggle (rendered only when onToggleWatchlist is provided). */
  isWatched?: boolean;
  onToggleWatchlist?: (symbol: string, e: React.MouseEvent) => void;
  onAskDawo?: (prompt: string) => void;
  highlighted?: boolean;
};

// ── Helpers ──────────────────────────────────────────────────────────────────

function fmtUpside(v: number | null | undefined): string {
  // DB canonical form is fraction (0.14 = +14%). Multiply by 100
  // for display. Signed: negative upside renders with a minus sign.
  if (v == null) return "—";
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

// Word-boundary truncate. Avoids mid-word cuts at hard char limits.
function truncateAtWord(s: string, max: number): string {
  if (!s || s.length <= max) return s;
  const slice = s.slice(0, max);
  const lastSpace = slice.lastIndexOf(" ");
  const trimmed = lastSpace > max * 0.75 ? slice.slice(0, lastSpace) : slice;
  return trimmed.trimEnd() + "…";
}

// View chip — Positive / Neutral / Negative tone styling.
function viewChipStyles(view: string | null | undefined): {
  bg: string;
  fg: string;
  arrow: string;
} | null {
  if (!view) return null;
  const v = view.toUpperCase();
  if (v === "POSITIVE") return { bg: "rgba(34,197,94,0.10)", fg: "var(--tone-good)", arrow: "↑" };
  if (v === "NEGATIVE") return { bg: "rgba(248,113,113,0.10)", fg: "var(--tone-bad)", arrow: "↓" };
  if (v === "NEUTRAL") return { bg: "var(--bg-inset)", fg: "var(--muted)", arrow: "→" };
  return null;
}

// Dawo's assessment — Positive / Neutral / Negative. Read as Dawo's read of
// the name, never a buy/sell instruction (the chip sits in a row already
// labelled "Dawo", so the bare directional word is unambiguous + crisp).
function viewLabel(view: string): string {
  const v = (view || "").toUpperCase();
  if (v === "POSITIVE") return "Positive";
  if (v === "NEGATIVE") return "Negative";
  return "Neutral";
}

// ── Street summary ───────────────────────────────────────────────────────────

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

  let rating: string;
  if (typeof sc.rating === "string" && sc.rating.trim()) {
    rating = sc.rating.toUpperCase();
  } else if (typeof (c.consensus_rating ?? c.consensusRating) === "number") {
    rating = streetRatingLabel(c.consensus_rating ?? c.consensusRating).toUpperCase();
  } else if (buyPct != null) {
    rating = buyPct >= 70 ? "BUY" : buyPct >= 30 ? "HOLD" : "SELL";
  } else {
    return null;
  }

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

// ── Comparison row (Dawo / Street) ───────────────────────────────────────────

function ComparisonRow({
  label,
  verdictChip,
  upsidePct,
  upsideCaption,
  upsideTooltip,
}: {
  label: string;
  verdictChip: React.ReactNode;
  upsidePct: number | null;
  upsideCaption: string;
  upsideTooltip?: string;
}) {
  const hasUpside = typeof upsidePct === "number" && Number.isFinite(upsidePct);
  const arrow = !hasUpside ? "" : upsidePct! > 0 ? "↑" : upsidePct! < 0 ? "↓" : "→";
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
        className="rd-sechead"
        style={{
          fontSize: "0.56rem",
          fontWeight: 700,
          letterSpacing: "0.1em",
          textTransform: "uppercase" as const,
          color: "var(--muted)",
          flexShrink: 0,
          minWidth: 44,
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
            gap: 4,
            marginLeft: "auto",
            flexShrink: 0,
            fontVariantNumeric: "tabular-nums",
          }}
        >
          <span className="rd-num" style={{ color, fontWeight: 700, fontSize: "0.82rem" }}>
            <span aria-hidden style={{ marginRight: 1 }}>{arrow}</span>
            {upsidePct! >= 0 ? "+" : ""}
            {fmtUpside(upsidePct!).replace(/^[+-]/, "")}
          </span>
          <span style={{ fontSize: "0.62rem", color: "var(--muted)", fontWeight: 500 }}>
            {upsideCaption}
          </span>
        </span>
      )}
    </div>
  );
}

// ── Header upside callout ────────────────────────────────────────────────────

function HeaderUpside({
  upsidePct,
  upsidePctAtAnalysis,
}: {
  upsidePct: number | null | undefined;
  upsidePctAtAnalysis?: number | null | undefined;
}) {
  if (upsidePct == null) return null;
  const showAnchor =
    upsidePctAtAnalysis != null &&
    Number.isFinite(upsidePctAtAnalysis) &&
    Math.abs(upsidePctAtAnalysis - upsidePct) >= 0.03;
  return (
    <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-end", gap: 1 }}>
      <span
        className="rd-sechead"
        style={{
          fontSize: "0.55rem",
          color: "var(--muted)",
          letterSpacing: "0.06em",
          textTransform: "uppercase",
          fontWeight: 700,
        }}
      >
        Upside
      </span>
      <span
        className="rd-num"
        title="Implied upside to Dawo's 12-month expected target vs current price — probability-weighted across bull / base / bear scenarios. The Undervalued / Fair / Overvalued verdict is the primary signal."
        style={{
          fontSize: "0.82rem",
          fontWeight: 700,
          color: upsideColor(upsidePct),
          lineHeight: 1.1,
        }}
      >
        {fmtUpside(upsidePct)}
      </span>
      {showAnchor && (
        <span
          className="rd-num"
          title={`Upside at analysis time was ${fmtUpside(upsidePctAtAnalysis!)}. Live value reflects today's close.`}
          style={{ fontSize: "0.6rem", color: "var(--muted)", fontWeight: 600, marginTop: 1 }}
        >
          was {fmtUpside(upsidePctAtAnalysis!)}
        </span>
      )}
    </div>
  );
}

// ── Main card ────────────────────────────────────────────────────────────────

// universe_us names carry exchange boilerplate ("Adobe Inc. - Common Stock",
// "Roblox Corporation Class A Common Stock") — strip it for a clean label.
function cleanCompanyName(n: string): string {
  const cleaned = n
    .replace(/\s*[-–—]?\s*(Class\s+[A-Z]\s+)?(Common Stock|Ordinary Shares?|Common Shares?|American Depositary Shares?|Depositary Shares?)\b.*$/i, "")
    .replace(/[\s,\-–—]+$/, "")
    .trim();
  return cleaned || n;
}

export function OpportunityCard({ opportunity: o, onOpenResearch, compareSelected, onToggleCompare, isWatched, onToggleWatchlist, onAskDawo, highlighted }: Props) {
  const [expanded, setExpanded] = useState(false);
  const conv = o.conviction ?? null;
  const currentPrice = o.live_price ?? o.price_snapshot?.price ?? null;
  const targetBase = o.target_range?.target_base ?? null;
  const view = o.view ?? null;
  const vChip = viewChipStyles(view);
  const street = streetSummary(o, currentPrice);
  // Whether the probability-distribution chart has data to render. Used to
  // reserve a fixed-height slot (chart or placeholder) so the chart and every
  // row below it line up across cards in the grid.
  const hasScenario = !!(o.scenario_probabilities && o.per_scenario_blended_prices);

  const dawoUpsideTooltip =
    o.upside_pct != null &&
    o.upside_pct_at_analysis != null &&
    Math.abs((o.upside_pct_at_analysis ?? 0) - (o.upside_pct ?? 0)) >= 0.03
      ? `Upside at analysis: ${fmtUpside(o.upside_pct_at_analysis)}. Today's live: ${fmtUpside(o.upside_pct)}.`
      : `Implied upside to Dawo's 12-month target ($${typeof targetBase === "number" ? targetBase.toFixed(0) : "—"}) vs current price ($${typeof currentPrice === "number" ? currentPrice.toFixed(0) : "—"}).`;

  return (
    <div
      className={`opportunityCard${highlighted ? " oppCardHighlighted" : ""}`}
      role="button"
      tabIndex={0}
      title={`Open ${o.symbol} research →`}
      onClick={() => onOpenResearch(o.symbol, buildContext(o))}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onOpenResearch(o.symbol, buildContext(o)); }
      }}
      style={{
        background: "var(--card, #12121e)",
        border: "1px solid var(--border)",
        borderRadius: 14,
        padding: "18px 20px",
        cursor: "pointer",
        transition: "border-color 0.15s",
        position: "relative",
        overflow: "hidden",
      }}
      onMouseEnter={(e) => (e.currentTarget.style.borderColor = "rgba(26,143,212,0.4)")}
      onMouseLeave={(e) => (e.currentTarget.style.borderColor = "var(--border)")}
    >
      {/* 1. Header — symbol + sector left, UPSIDE callout right */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12, marginBottom: 10 }}>
        <div style={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
            {/* Compare checkbox — small, inline beside the symbol name. */}
            {onToggleCompare && (
              <button
                onClick={(e) => { e.stopPropagation(); onToggleCompare(o.symbol, e); }}
                title={compareSelected ? "Remove from comparison" : "Add to comparison"}
                aria-label={compareSelected ? "Remove from comparison" : "Add to comparison"}
                style={{
                  width: 14, height: 14, borderRadius: 3,
                  border: `1.5px solid ${compareSelected ? "var(--accent, #1A8FD4)" : "var(--border)"}`,
                  background: compareSelected ? "var(--accent, #1A8FD4)" : "var(--bg-inset)",
                  color: compareSelected ? "#fff" : "transparent",
                  cursor: "pointer",
                  display: "inline-flex",
                  alignItems: "center",
                  justifyContent: "center",
                  fontSize: "0.5rem",
                  fontWeight: 700,
                  padding: 0,
                  flexShrink: 0,
                  opacity: compareSelected ? 1 : 0.55,
                  transition: "opacity 0.15s, border-color 0.15s",
                }}
                onMouseEnter={(e) => { e.currentTarget.style.opacity = "1"; }}
                onMouseLeave={(e) => { e.currentTarget.style.opacity = compareSelected ? "1" : "0.55"; }}
              >
                {compareSelected ? "✓" : ""}
              </button>
            )}
            <CompanyHoverCard
              symbol={o.symbol}
              fallback={{ name: o.name, sector: o.sector, industry: o.industry, market_cap: o.market_cap }}
            >
              <span className="rd-display" style={{
                fontSize: "0.95rem", fontWeight: 700, color: "var(--text)",
                textDecoration: "underline dotted", textUnderlineOffset: 3,
                textDecorationColor: "var(--border-strong, var(--muted))",
              }}>{o.symbol}</span>
            </CompanyHoverCard>
            {o.data_depth === "deep" && (
              <span
                aria-hidden
                title="Deep analysis"
                style={{ width: 5, height: 5, borderRadius: "50%", background: "var(--tone-good)", flexShrink: 0 }}
              />
            )}
            {o.sector && (
              <span style={{ fontSize: "0.72rem", color: "var(--muted)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                {o.sector}
              </span>
            )}
          </div>
          {/* Always render this line (nbsp fallback) so the header is the
              same height whether or not a company name is present — keeps the
              sections below aligned across cards. */}
          <span style={{ fontSize: "0.72rem", color: "var(--muted)", overflow: "hidden",
            textOverflow: "ellipsis", whiteSpace: "nowrap", maxWidth: "100%" }}>
            {o.name ? cleanCompanyName(o.name) : " "}
          </span>
          <div style={{ display: "flex", gap: 10, alignItems: "center", marginTop: 1 }}>
            <span style={{ fontSize: "0.72rem", fontWeight: 700, color: "var(--accent, #1A8FD4)" }}>
              Research &rarr;
            </span>
            {onAskDawo && (
              <span
                role="button"
                onClick={(e) => { e.stopPropagation(); onAskDawo(`Walk me through the case for ${o.symbol}. What's the conviction based on and what are the risks?`); }}
                style={{ fontSize: "0.68rem", fontWeight: 600, color: "var(--muted)", cursor: "pointer", opacity: 0.7 }}
                onMouseEnter={(e) => { (e.target as HTMLElement).style.opacity = "1"; (e.target as HTMLElement).style.color = "var(--text)"; }}
                onMouseLeave={(e) => { (e.target as HTMLElement).style.opacity = "0.7"; (e.target as HTMLElement).style.color = "var(--muted)"; }}
                title={`Ask Dawo about ${o.symbol}`}
              >
                Ask Dawo
              </span>
            )}
            {/* Secondary: peek the thesis inline without leaving the feed
                (the card body itself now opens the board). */}
            <span
              role="button"
              onClick={(e) => { e.stopPropagation(); setExpanded(p => !p); }}
              style={{ fontSize: "0.68rem", fontWeight: 600, color: "var(--muted)", cursor: "pointer", opacity: 0.7 }}
              onMouseEnter={(e) => { (e.target as HTMLElement).style.opacity = "1"; (e.target as HTMLElement).style.color = "var(--text)"; }}
              onMouseLeave={(e) => { (e.target as HTMLElement).style.opacity = "0.7"; (e.target as HTMLElement).style.color = "var(--muted)"; }}
              title={expanded ? "Hide the inline preview" : "Preview the thesis without leaving the feed"}
            >
              {expanded ? "Hide ▴" : "Preview ▾"}
            </span>
          </div>
        </div>
        <div style={{ display: "flex", alignItems: "flex-start", gap: 8, flexShrink: 0 }}>
          {onToggleWatchlist && (
            <button
              onClick={(e) => { e.stopPropagation(); onToggleWatchlist(o.symbol, e); }}
              title={isWatched ? "Remove from watchlist" : "Add to watchlist"}
              aria-label={isWatched ? "Remove from watchlist" : "Add to watchlist"}
              aria-pressed={!!isWatched}
              style={{
                background: "none",
                border: "none",
                cursor: "pointer",
                padding: 0,
                fontSize: "1rem",
                lineHeight: 1,
                color: isWatched ? "var(--accent, #1A8FD4)" : "var(--muted)",
                opacity: isWatched ? 1 : 0.6,
                transition: "opacity 0.15s, color 0.15s",
              }}
              onMouseEnter={(e) => { e.currentTarget.style.opacity = "1"; }}
              onMouseLeave={(e) => { e.currentTarget.style.opacity = isWatched ? "1" : "0.6"; }}
            >
              {isWatched ? "★" : "☆"}
            </button>
          )}
          <HeaderUpside upsidePct={o.upside_pct} upsidePctAtAnalysis={o.upside_pct_at_analysis} />
        </div>
      </div>

      {/* 2. Channel badge */}
      <ChannelBadge channel={o.channel} />

      {/* 3. Why Now callout — fixed-height slot (body clamped to 2 lines) so
             the chart and rows below align across cards. When there's no
             why_now, the slot is reserved as blank space. */}
      <div style={{ height: 72, margin: "10px 0" }}>
        {o.why_now && (
          <div style={{
            height: "100%",
            boxSizing: "border-box",
            padding: "8px 12px",
            background: "rgba(26,143,212,0.06)",
            border: "1px solid rgba(26,143,212,0.15)",
            borderRadius: 8,
            fontSize: "0.78rem",
            color: "var(--text)",
            lineHeight: 1.4,
            overflow: "hidden",
          }}>
            <span className="rd-sechead" style={{ fontSize: "0.6rem", fontWeight: 700, color: "var(--accent, #1A8FD4)", letterSpacing: "0.08em", textTransform: "uppercase" as const, display: "block", marginBottom: 3 }}>Why it&rsquo;s interesting</span>
            <span style={{
              display: "-webkit-box",
              WebkitLineClamp: 2,
              WebkitBoxOrient: "vertical" as const,
              overflow: "hidden",
            }}>{o.why_now}</span>
          </div>
        )}
      </div>

      {/* 4. Channel reason / Summary — fixed 3-line height, always rendered,
             so the chart below starts at the same place on every card. */}
      <p style={{ fontSize: "0.8rem", color: "var(--text)", lineHeight: 1.5, margin: "8px 0", height: "3.6rem", overflow: "hidden", display: "-webkit-box", WebkitLineClamp: 3, WebkitBoxOrient: "vertical" as const }}>
        {o.channel_reason || o.summary || " "}
      </p>

      {/* 5. Probability-distribution-over-price (bear/base/bull placed at their
             $ targets; curve height = probability; dashed line = current price).
             Wrapped in a fixed-height slot — with a placeholder when scenario
             data is absent — so the chart and every row below it align across
             cards. */}
      <div style={{ height: 92, overflow: "hidden", display: "flex", alignItems: "center" }}>
        {hasScenario ? (
          <div style={{ width: "100%" }}>
            <ScenarioDistribution
              probabilities={o.scenario_probabilities}
              prices={o.per_scenario_blended_prices}
              distribution={o.price_distribution}
              currentPrice={currentPrice}
            />
          </div>
        ) : (
          <span style={{ width: "100%", textAlign: "center", fontSize: "0.66rem", color: "var(--muted)", fontStyle: "italic" }}>
            Scenario distribution unavailable
          </span>
        )}
      </div>

      {/* 6. Dawo + Street comparison */}
      <div style={{ display: "flex", flexDirection: "column", gap: 4, marginTop: 12 }}>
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
                {viewLabel(view)}
              </span>
            ) : null
          }
          upsidePct={o.upside_pct ?? null}
          upsideCaption="12-mo target"
          upsideTooltip={dawoUpsideTooltip}
        />
        {street ? (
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
                  <span className="rd-num" style={{ color: "var(--muted)", fontSize: "0.66rem", fontWeight: 500 }}>
                    {"·"} {street.buyPct}% buy of {street.total}
                  </span>
                )}
              </span>
            }
            upsidePct={street.targetUpsidePct != null ? street.targetUpsidePct / 100 : null}
            upsideCaption="avg PT"
            upsideTooltip={street.targetMean != null ? `Average sell-side price target: $${street.targetMean.toFixed(0)}.` : undefined}
          />
        ) : (
          <div
            style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0 }}
            title="No sell-side analyst coverage from our data sources (FMP / Finnhub) for this symbol."
          >
            <span
              className="rd-sechead"
              style={{
                fontSize: "0.56rem",
                fontWeight: 700,
                letterSpacing: "0.1em",
                textTransform: "uppercase" as const,
                color: "var(--muted)",
                flexShrink: 0,
                minWidth: 44,
              }}
            >
              Street
            </span>
            <span style={{ fontSize: "0.7rem", color: "var(--muted)", fontStyle: "italic" }}>
              No analyst coverage
            </span>
          </div>
        )}
      </div>

      {/* 7. Conviction bar */}
      {conv != null && (
        <div style={{ display: "flex", alignItems: "center", gap: 8, margin: "12px 0 0" }}>
          <span className="rd-sechead" style={{ fontSize: "0.6rem", color: "var(--muted)", letterSpacing: "0.06em", textTransform: "uppercase" as const, fontWeight: 700, minWidth: 56 }}>
            Conviction
          </span>
          <div style={{ flex: 1, background: "var(--bg-inset)", borderRadius: 3, height: 6, overflow: "hidden" }}>
            <div style={{ width: `${Math.max(0, Math.min(100, conv))}%`, background: convictionColor(conv), height: "100%", borderRadius: 3 }} />
          </div>
          <span className="rd-num" style={{ fontSize: "0.72rem", fontWeight: 700, color: convictionColor(conv), minWidth: 28 }}>{conv}%</span>
          <span style={{ fontSize: "0.6rem", color: convictionColor(conv), fontWeight: 600, textTransform: "uppercase" as const }}>{convictionLabel(conv)}</span>
        </div>
      )}

      {/* 8. Watch out for — Risk + Test/Falsifier */}
      {(o.primary_risk || o.falsifier) && (
        <div
          className="oppWatchOut"
          style={{
            display: "flex",
            flexDirection: "column",
            gap: 4,
            margin: "8px 0 4px",
            padding: "8px 12px",
            background: "var(--bg-inset)",
            border: "1px solid var(--border, rgba(255,255,255,0.08))",
            borderRadius: 6,
            fontSize: "0.78rem",
            color: "var(--text)",
            lineHeight: 1.4,
            overflow: "hidden",
          }}
        >
          <div
            className="rd-sechead"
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
            <div style={{ display: "flex", gap: 6, alignItems: "flex-start" }}>
              <span
                className="rd-sechead"
                style={{
                  fontSize: "0.58rem",
                  fontWeight: 700,
                  color: "var(--tone-bad, #f87171)",
                  textTransform: "uppercase",
                  letterSpacing: "0.04em",
                  flexShrink: 0,
                  paddingTop: 1,
                  minWidth: 32,
                }}
              >
                Risk
              </span>
              <span style={{ display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical" as const, overflow: "hidden" }}>
                {truncateAtWord(o.primary_risk, 120)}
              </span>
            </div>
          )}
          {o.falsifier && (
            <div style={{ display: "flex", gap: 6, alignItems: "flex-start" }}>
              <span
                className="rd-sechead"
                style={{
                  fontSize: "0.58rem",
                  fontWeight: 700,
                  color: "var(--tone-warn, #fbbf24)",
                  textTransform: "uppercase",
                  letterSpacing: "0.04em",
                  flexShrink: 0,
                  paddingTop: 1,
                  minWidth: 32,
                }}
              >
                Test
              </span>
              <span style={{ display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical" as const, overflow: "hidden" }}>
                {truncateAtWord(o.falsifier, 120)}
              </span>
            </div>
          )}
        </div>
      )}

      {/* 9. Tags row.
          2026-05-20 — `Deep` badge retired here. The data-depth dot
          next to the symbol in the header still conveys the same
          info without duplicating it as a tag. */}
      {o.portfolio_tags && o.portfolio_tags.length > 0 && (
        <div style={{ display: "flex", gap: 5, flexWrap: "wrap", marginTop: 10 }}>
          {o.portfolio_tags.map((tag) => (
            <span key={tag} style={{ fontSize: "0.62rem", fontWeight: 600, color: "var(--accent, #1A8FD4)", background: "rgba(26,143,212,0.08)", borderRadius: 4, padding: "2px 6px" }}>
              {tag}
            </span>
          ))}
        </div>
      )}

      {/* Expanded detail — thesis, risks, actions. stopPropagation so reading
          the preview doesn't bubble to the card's open-board click; the footer
          "Open Board →" button is the explicit open from here. */}
      {expanded && (
        <div onClick={(e) => e.stopPropagation()} style={{ marginTop: 12, borderTop: "1px solid var(--border-soft, var(--border))", paddingTop: 12 }}>
          {/* S3 — the trust anchor. Shows Dawo's matured calls on this name, or
              (young feed) an honest link to the public methodology/ledger. */}
          <VerdictTrustLine symbol={o.symbol} />
          {o.thesis && (
            <div style={{ marginBottom: 10 }}>
              <div className="rd-sechead" style={{ fontSize: "0.6rem", fontWeight: 700, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 4 }}>Thesis</div>
              <div style={{ fontSize: "0.76rem", color: "var(--text-2)", lineHeight: 1.5 }}>{typeof o.thesis === "string" && o.thesis.length > 300 ? o.thesis.slice(0, 300) + "..." : o.thesis}</div>
            </div>
          )}
          {o.variant_perception && (
            <div style={{ marginBottom: 10 }}>
              <div className="rd-sechead" style={{ fontSize: "0.6rem", fontWeight: 700, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 4 }}>Variant perception</div>
              <div style={{ fontSize: "0.76rem", color: "var(--text-2)", lineHeight: 1.5 }}>{o.variant_perception}</div>
            </div>
          )}
          {o.key_risks && o.key_risks.length > 0 && (
            <div style={{ marginBottom: 10 }}>
              <div className="rd-sechead" style={{ fontSize: "0.6rem", fontWeight: 700, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 4 }}>Key risks</div>
              <ul style={{ margin: 0, paddingLeft: 16, fontSize: "0.72rem", color: "var(--text-2)", lineHeight: 1.5 }}>
                {(o.key_risks as string[]).slice(0, 3).map((r, i) => <li key={i}>{r}</li>)}
              </ul>
            </div>
          )}
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 8 }}>
            {/* C1 "front door -> capture": the terminal act on an idea is to
                author YOUR view, not to buy. Opens the brief, where the
                candidate-mode capture form ("Would buy / Watching / Pass,
                because ->") lives for a name you don't own. */}
            <button
              type="button"
              onClick={(e) => { e.stopPropagation(); onOpenResearch(o.symbol, buildContext(o)); }}
              style={{ padding: "4px 12px", borderRadius: 6, fontSize: "0.72rem", fontWeight: 600, border: "1px solid var(--accent)", background: "var(--accent-bg)", color: "var(--accent)", cursor: "pointer", fontFamily: "inherit" }}
            >
              Author your view →
            </button>
            {onAskDawo && (
              <button
                type="button"
                onClick={(e) => { e.stopPropagation(); onAskDawo(`Deep dive on ${o.symbol}. Is the thesis justified?`); }}
                style={{ padding: "4px 12px", borderRadius: 6, fontSize: "0.72rem", fontWeight: 500, border: "1px solid var(--border)", background: "transparent", color: "var(--text-2)", cursor: "pointer", fontFamily: "inherit" }}
              >
                Ask Dawo
              </button>
            )}
            {onToggleWatchlist && (
              <button
                type="button"
                onClick={(e) => { e.stopPropagation(); onToggleWatchlist(o.symbol, e as any); }}
                style={{ padding: "4px 12px", borderRadius: 6, fontSize: "0.72rem", fontWeight: 500, border: "1px solid var(--border)", background: "transparent", color: isWatched ? "var(--accent)" : "var(--text-2)", cursor: "pointer", fontFamily: "inherit" }}
              >
                {isWatched ? "★ Saved" : "☆ Save"}
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
