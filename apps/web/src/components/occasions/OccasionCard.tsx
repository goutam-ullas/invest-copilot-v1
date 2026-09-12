"use client";

/**
 * The occasion card — the unit of work the whole product is measured on.
 *
 * It names what happened to a holding, says what that changed about what the
 * price assumes, and offers three one-tap ways out. Each one emits a different
 * signal, and each one resolves the occasion:
 *
 *   Show me why →              opens the Brief at the changed section
 *   Ask <a real question>      opens chat with a question worth tapping
 *   Nothing's changed for me   the cheapest honest capture there is
 *
 * That third affordance is the design's central move. Asking a user to compose
 * a conviction is asking for the rarest behaviour in consumer software; asking
 * them to dismiss a card with a reason attached is asking for the commonest.
 * Both produce the same record.
 *
 * "Learn more" is deliberately absent. If we cannot name the question, we have
 * not understood the occasion well enough to have interrupted them.
 */

import { useCallback, useEffect, useState } from "react";
import {
  markOccasionOpened, resolveOccasion, getImpliedExpectations, getSymbolCase,
  type Occasion, type OccasionResolution,
} from "@/lib/client";
import { trackEvent } from "@/providers/PostHogProvider";

export type OccasionCardProps = {
  occasion: Occasion;
  /** Suggested question, generated per symbol from named drivers. */
  question?: string | null;
  /** What the price now assumes, already phrased by the caller. */
  priceLine?: string | null;
  onOpen?: (symbol: string, section?: string) => void;
  onAsk?: (symbol: string, prompt: string) => void;
  onResolved?: (id: number | string) => void;
};

const hoursSince = (iso?: string | null): number | null => {
  if (!iso) return null;
  const t = Date.parse(iso.replace(" ", "T"));
  if (Number.isNaN(t)) return null;
  return Math.max(0, (Date.now() - t) / 36e5);
};

export function OccasionCard({
  occasion, question, priceLine, onOpen, onAsk, onResolved,
}: OccasionCardProps) {
  const { id, symbol, exposure_pct, headline, kind, altitude } = occasion;
  // A portfolio card is computed per request from policy drift; it has no row
  // to resolve and clears when the drift clears. Offering "nothing's changed
  // for me" on it would be a button that cannot do what it says.
  const isPortfolio = altitude === "portfolio";

  // The card fetches its OWN context rather than taking it from the list.
  // Enriching server-side would make the front door wait on three DCF builds
  // before it could paint anything; this way the headlines land immediately
  // and the analysis fills in behind them. A card that never gets its line is
  // still a usable card.
  const [derived, setDerived] = useState<{ line: string | null; q: string | null }>(
    { line: null, q: null },
  );
  useEffect(() => {
    if (priceLine && question) return;      // caller supplied both
    if (isPortfolio || !symbol) return;     // no single symbol to price
    let live = true;
    Promise.all([getImpliedExpectations(symbol), getSymbolCase(symbol)])
      .then(([xe, kase]) => {
        if (!live) return;
        let line: string | null = null;
        if (xe && xe.invertible && xe.implied_5y_cagr != null) {
          const need = `${(xe.implied_5y_cagr * 100).toFixed(1)}%`;
          const own = xe.own_history?.required_vs_own_ratio;
          // Positional only: the ratio to its own pace is the figure; "demanding"
          // or "undemanding" is a reading the product no longer makes.
          line = own != null
            ? `At this price ${symbol} has to grow revenue ${need} a year for five years — ${own.toFixed(1)}× its own pace.`
            : `At this price ${symbol} has to grow revenue ${need} a year for five years.`;
        }
        const q = (kase as { suggested_questions?: string[] } | null)
          ?.suggested_questions?.[0] ?? null;
        setDerived({ line, q });
      })
      .catch(() => { /* the card stands without them */ });
    return () => { live = false; };
  }, [symbol, priceLine, question, isPortfolio]);

  const shownLine = priceLine ?? derived.line;
  const shownQuestion = question ?? derived.q;

  const emit = useCallback((event: string, extra: Record<string, unknown> = {}) => {
    // Symbol and exposure on every event, or the metric cannot be
    // dollar-weighted downstream.
    trackEvent(event, {
      symbol, kind, altitude: altitude ?? "holding", exposure_pct: exposure_pct ?? null,
      hours_since_surfaced: hoursSince(occasion.surfaced_at), ...extra,
    });
  }, [symbol, kind, exposure_pct, occasion.surfaced_at]);

  const open = useCallback((how: OccasionResolution, section?: string) => {
    void markOccasionOpened(id);
    emit("occasion_opened", { how });
    if (how === "asked" && shownQuestion) {
      onAsk?.(symbol, shownQuestion);
    } else {
      onOpen?.(symbol, section);
    }
    void resolveOccasion(id, how);
    emit("occasion_resolved", { how });
    onResolved?.(id);
  }, [id, shownQuestion, symbol, emit, onAsk, onOpen, onResolved]);

  const dismiss = useCallback(() => {
    void markOccasionOpened(id);
    void resolveOccasion(id, "unchanged");
    emit("occasion_resolved", { how: "unchanged" });
    onResolved?.(id);
  }, [id, emit, onResolved]);

  return (
    <article
      style={{
        background: "var(--card)",
        border: "1px solid var(--border)",
        borderRadius: 12,
        overflow: "hidden",
        marginBottom: 12,
      }}
      aria-label={`Occasion: ${symbol}`}
    >
      <div style={{ padding: "16px 18px 18px" }}>
        <div style={{
          display: "flex", alignItems: "baseline", gap: 10,
          flexWrap: "wrap", marginBottom: 4,
        }}>
          <span style={{ fontSize: 17, fontWeight: 700, letterSpacing: "-0.01em" }}>
            {symbol}
          </span>
          {/* Exposure is on the card because it is the reason this card is
              first. A user should be able to see the ranking, not just obey it. */}
          {exposure_pct != null ? (
            <span className="tnum" style={{
              fontSize: 12, color: "var(--accent)", background: "var(--accent-bg)",
              border: "1px solid var(--accent-border)", borderRadius: 4,
              padding: "1px 7px",
            }}>
              {exposure_pct.toFixed(0)}% of your portfolio
            </span>
          ) : null}
        </div>

        {headline ? (
          <p style={{ fontSize: 15, lineHeight: 1.5, color: "var(--text)", margin: "6px 0 10px" }}>
            {headline}
          </p>
        ) : null}

        {/* The distinctive half: not that it moved, but what that changed
            about what the price requires of the business. */}
        {shownLine ? (
          <p style={{
            fontSize: 14, lineHeight: 1.55, color: "var(--text-2)",
            background: "var(--card2)", borderLeft: "2px solid var(--accent)",
            padding: "10px 13px", borderRadius: "0 6px 6px 0", margin: "0 0 14px",
          }}>
            {shownLine}
          </p>
        ) : null}

        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button
            type="button"
            onClick={() => open("adjusted", "implied")}
            style={{
              fontSize: 13.5, fontWeight: 600, padding: "7px 13px", borderRadius: 7,
              border: "1px solid var(--accent-border)", background: "var(--accent-bg)",
              color: "var(--accent)", cursor: "pointer",
            }}
          >
            Show me why →
          </button>
          {shownQuestion ? (
            <button
              type="button"
              onClick={() => open("asked")}
              style={{
                fontSize: 13.5, padding: "7px 4px", borderRadius: 7,
                border: "none", background: "transparent",
                color: "var(--accent-text, var(--accent))", cursor: "pointer", textAlign: "left", textDecoration: "underline", textUnderlineOffset: 3,
              }}
            >
              Ask: {shownQuestion}
            </button>
          ) : null}
          {!isPortfolio ? (
          <button
            type="button"
            onClick={dismiss}
            style={{
              marginLeft: "auto", fontSize: 13, padding: "7px 6px", borderRadius: 7,
              border: "none", background: "transparent",
              color: "var(--text-2)", cursor: "pointer",
            }}
          >
            Nothing&apos;s changed for me
          </button>
          ) : null}
        </div>
      </div>
    </article>
  );
}

export default OccasionCard;
