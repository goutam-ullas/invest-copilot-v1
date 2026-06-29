"use client";

/**
 * PortfolioVerdictCard — B1 (holistic-agentic build, 2026-06-29).
 *
 * Surfaces the persisted Portfolio Review Agent verdict atop the Portfolio
 * screen: a holistic KEEP / REBALANCE / PIVOT read, the single highest-leverage
 * fix ("the one thing"), the ordered priorities, cross-holding conflicts, and a
 * portfolio-level bear case. Research, not advice — the user decides.
 *
 * Read-only display (the agent populates it via the nightly job / on-demand
 * trigger). An optional onAsk routes the user into chat to interrogate it.
 */

import type { PortfolioAgentReview } from "@/lib/client";

const VERDICT_TONE: Record<string, { bg: string; border: string; text: string; label: string }> = {
  KEEP: { bg: "var(--tone-good-bg)", border: "var(--tone-good-border)", text: "var(--tone-good)", label: "Keep" },
  REBALANCE: { bg: "var(--tone-warn-bg)", border: "var(--tone-warn-border)", text: "var(--tone-warn)", label: "Rebalance" },
  PIVOT: { bg: "var(--tone-bad-bg)", border: "var(--tone-bad-border)", text: "var(--tone-bad)", label: "Pivot" },
};

export function PortfolioVerdictCard({
  review,
  onAsk,
}: {
  review: PortfolioAgentReview;
  onAsk?: (prompt: string) => void;
}) {
  const v = (review.verdict || "").toUpperCase();
  const tone = VERDICT_TONE[v] || { bg: "var(--card2)", border: "var(--border)", text: "var(--text-2)", label: v || "Review" };
  const priorities = review.priorities || [];
  const conflicts = review.cross_holding_conflicts || [];

  return (
    <div
      style={{
        border: `1px solid ${tone.border}`,
        background: tone.bg,
        borderRadius: 12,
        padding: "14px 16px",
        marginBottom: 12,
      }}
    >
      <div style={{ display: "flex", alignItems: "baseline", gap: 10, flexWrap: "wrap" }}>
        <span
          style={{
            fontSize: "0.66rem", textTransform: "uppercase", letterSpacing: "0.06em",
            color: "var(--muted)", fontWeight: 600,
          }}
        >
          Dawo's portfolio read
        </span>
        <span
          style={{
            fontSize: "0.78rem", fontWeight: 700, color: tone.text,
            border: `1px solid ${tone.border}`, borderRadius: 999, padding: "1px 10px",
          }}
        >
          {tone.label}
        </span>
        {review.confidence != null && (
          <span style={{ fontSize: "0.72rem", color: "var(--muted)" }}>
            conviction {Math.round(review.confidence)}/100
          </span>
        )}
      </div>

      {review.the_one_thing && (
        <div style={{ marginTop: 8 }}>
          <span style={{ fontSize: "0.72rem", color: "var(--muted)" }}>The one thing to address: </span>
          <span style={{ fontSize: "0.95rem", color: "var(--text)", fontWeight: 600 }}>
            {review.the_one_thing}
          </span>
        </div>
      )}

      {priorities.length > 0 && (
        <ol style={{ margin: "10px 0 0", paddingLeft: 18, color: "var(--text-2)", fontSize: "0.84rem" }}>
          {priorities.slice(0, 4).map((p, i) => (
            <li key={i} style={{ marginBottom: 3 }}>{p}</li>
          ))}
        </ol>
      )}

      {conflicts.length > 0 && (
        <div style={{ marginTop: 10, fontSize: "0.8rem", color: "var(--text-2)" }}>
          <span style={{ color: "var(--tone-warn)", fontWeight: 600 }}>Cross-holding conflicts: </span>
          {conflicts.slice(0, 3).join(" · ")}
        </div>
      )}

      {review.portfolio_bear_case && (
        <details style={{ marginTop: 10 }}>
          <summary style={{ cursor: "pointer", fontSize: "0.78rem", color: "var(--muted)" }}>
            What could go wrong (portfolio bear case)
          </summary>
          <div style={{ marginTop: 6, fontSize: "0.82rem", color: "var(--text-2)", lineHeight: 1.4 }}>
            {review.portfolio_bear_case}
          </div>
        </details>
      )}

      <div style={{ display: "flex", alignItems: "center", gap: 12, marginTop: 12, flexWrap: "wrap" }}>
        {onAsk && (
          <button
            type="button"
            onClick={() => onAsk(`Walk me through your portfolio read — why ${tone.label.toLowerCase()}, and what's the one thing to fix?`)}
            style={{
              background: "transparent", border: `1px solid ${tone.border}`, color: tone.text,
              borderRadius: 8, padding: "5px 12px", fontSize: "0.8rem", cursor: "pointer",
              fontFamily: "inherit", fontWeight: 600,
            }}
          >
            Ask Dawo about this →
          </button>
        )}
        <span style={{ fontSize: "0.68rem", color: "var(--muted)" }}>
          Research, not advice · your call. {review.run_ts ? `Reviewed ${String(review.run_ts).slice(0, 10)}.` : ""}
        </span>
      </div>
    </div>
  );
}

export default PortfolioVerdictCard;
