"use client";

import { useCallback, useEffect, useState } from "react";
import { portfolioReview } from "@/lib/client";
import { useFormat } from "@/lib/useFormat";
import { useAuth } from "@/providers/AuthProvider";
import type {
  PortfolioReviewResponse,
  PortfolioReviewAttentionItem,
  PortfolioReviewAction,
} from "@/lib/types";

/* ── Helpers ── */

function fmtDollars(v: number | null | undefined): string {
  if (v == null) return "\u2014";
  const abs = Math.abs(v);
  const sign = v < 0 ? "-" : "";
  if (abs >= 1e9) return `${sign}$${(abs / 1e9).toFixed(2)}B`;
  if (abs >= 1e6) return `${sign}$${(abs / 1e6).toFixed(2)}M`;
  if (abs >= 1e3) return `${sign}$${(abs / 1e3).toFixed(1)}K`;
  return `${sign}$${abs.toFixed(0)}`;
}

function severityDot(severity: string): string {
  if (severity === "high") return "\u{1F534}";
  if (severity === "medium") return "\u{1F7E1}";
  return "\u{1F7E2}";
}

function severityBorder(severity: string): string {
  if (severity === "high") return "rgba(239,68,68,0.3)";
  if (severity === "medium") return "rgba(234,179,8,0.3)";
  return "rgba(34,197,94,0.3)";
}

function severityBg(severity: string): string {
  if (severity === "high") return "rgba(239,68,68,0.06)";
  if (severity === "medium") return "rgba(234,179,8,0.06)";
  return "rgba(34,197,94,0.06)";
}

/* ── Sub-components ── */

function SectionHeader({ children }: { children: React.ReactNode }) {
  return (
    <div style={{
      fontSize: "0.7rem",
      fontWeight: 700,
      textTransform: "uppercase",
      letterSpacing: "0.08em",
      color: "var(--muted)",
      marginBottom: 12,
      paddingBottom: 6,
      borderBottom: "1px solid rgba(255,255,255,0.06)",
    }}>
      {children}
    </div>
  );
}

function SummarySection({ summary }: { summary: NonNullable<PortfolioReviewResponse["review"]>["summary"] }) {
  const topNames = summary.top_holdings.slice(0, 3).map(h => h.symbol).join(", ");
  const topWeight = summary.top_holdings.slice(0, 3).reduce((s, h) => s + h.weight_pct, 0);
  const topSector = summary.sector_concentration[0];

  return (
    <div style={{ marginBottom: 24 }}>
      <SectionHeader>What you own</SectionHeader>
      <p style={{ fontSize: "0.95rem", color: "var(--text)", lineHeight: 1.65, margin: 0 }}>
        {fmtDollars(summary.total_value)} across {summary.account_count} account{summary.account_count !== 1 ? "s" : ""}, {summary.position_count} positions.
        {summary.top_holdings.length >= 3 && (
          <> Your top 3 ({topNames}) are {topWeight.toFixed(0)}% of everything.</>
        )}
        {topSector && topSector.weight_pct > 30 && (
          <> {topSector.weight_pct.toFixed(0)}% is in {topSector.sector}.</>
        )}
      </p>
    </div>
  );
}

function AttentionItem({ item }: { item: PortfolioReviewAttentionItem }) {
  const [expanded, setExpanded] = useState(false);
  const hasDetails = item.if_act || item.if_ignore || item.assumptions;
  const itemType = (item as any).item_type || "risk";

  // Color scheme based on item_type
  const borderColor = itemType === "opportunity" ? "rgba(34,197,94,0.3)"
    : itemType === "goal_alignment" ? "rgba(139,92,246,0.3)"
    : severityBorder(item.severity);
  const bgColor = itemType === "opportunity" ? "rgba(34,197,94,0.04)"
    : itemType === "goal_alignment" ? "rgba(139,92,246,0.04)"
    : severityBg(item.severity);
  const dot = itemType === "opportunity" ? "\u{1F4A1}"
    : itemType === "goal_alignment" ? "\u{1F3AF}"
    : severityDot(item.severity);

  return (
    <div style={{
      padding: "12px 14px",
      borderRadius: 8,
      border: `1px solid ${borderColor}`,
      background: bgColor,
      marginBottom: 8,
    }}>
      <div style={{ fontSize: "0.9rem", fontWeight: 600, color: "var(--text)", marginBottom: 4, display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
        <span>{dot} {item.title}</span>
        {item.urgency && (
          <span style={{
            fontSize: "0.65rem",
            fontWeight: 700,
            textTransform: "uppercase",
            letterSpacing: "0.06em",
            padding: "2px 7px",
            borderRadius: 4,
            ...(item.urgency === "act_now"
              ? { background: "rgba(239,68,68,0.15)", color: "#ef4444" }
              : item.urgency === "monitor"
              ? { background: "rgba(234,179,8,0.12)", color: "#eab308" }
              : { background: "rgba(148,163,184,0.12)", color: "#94a3b8" }),
          }}>
            {item.urgency === "act_now" ? "Act now" : item.urgency === "monitor" ? "Monitor" : "When convenient"}
          </span>
        )}
      </div>
      <div style={{ fontSize: "0.85rem", color: "var(--muted)", lineHeight: 1.55 }}>
        {item.explanation}
      </div>
      {hasDetails && (
        <>
          <button
            onClick={() => setExpanded(!expanded)}
            style={{
              marginTop: 6,
              padding: 0,
              border: "none",
              background: "none",
              color: "var(--accent)",
              fontSize: "0.8rem",
              cursor: "pointer",
              fontWeight: 500,
            }}
          >
            {expanded ? "Hide details ▴" : "Details ▾"}
          </button>
          {expanded && (
            <div style={{ marginTop: 8, fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.6 }}>
              {item.if_act && (
                <div style={{ marginBottom: 4 }}>
                  <span style={{ fontWeight: 600, color: "var(--text)" }}>If you act:</span> {item.if_act}
                </div>
              )}
              {item.if_ignore && (
                <div style={{ marginBottom: 4 }}>
                  <span style={{ fontWeight: 600, color: "var(--text)" }}>If you don't:</span> {item.if_ignore}
                </div>
              )}
              {item.assumptions && (
                <div style={{ fontStyle: "italic", opacity: 0.7 }}>
                  Assumes: {item.assumptions}
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}

function AttentionSection({
  items,
  allClearCount,
}: {
  items: PortfolioReviewAttentionItem[];
  allClearCount: number;
}) {
  const riskItems = items.filter((i) => !(i as any).item_type || (i as any).item_type === "risk");
  const goalItems = items.filter((i) => (i as any).item_type === "goal_alignment");
  const opportunityItems = items.filter((i) => (i as any).item_type === "opportunity");

  return (
    <div style={{ marginBottom: 24 }}>
      <SectionHeader>What needs attention</SectionHeader>
      {items.length === 0 ? (
        <div style={{
          padding: "14px 16px",
          borderRadius: 8,
          border: "1px solid rgba(34,197,94,0.3)",
          background: "rgba(34,197,94,0.06)",
          fontSize: "0.9rem",
          color: "var(--text)",
        }}>
          {"\u{1F7E2}"} Everything looks good. No issues found across {allClearCount} positions.
        </div>
      ) : (
        <>
          {riskItems.map((item, i) => (
            <AttentionItem key={`risk-${i}`} item={item} />
          ))}
          {goalItems.length > 0 && (
            <>
              <div style={{ fontSize: "0.72rem", fontWeight: 600, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.5px", margin: "16px 0 8px", opacity: 0.8 }}>
                Goal alignment
              </div>
              {goalItems.map((item, i) => (
                <AttentionItem key={`goal-${i}`} item={item} />
              ))}
            </>
          )}
          {opportunityItems.length > 0 && (
            <>
              <div style={{ fontSize: "0.72rem", fontWeight: 600, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.5px", margin: "16px 0 8px", opacity: 0.8 }}>
                Opportunities
              </div>
              {opportunityItems.map((item, i) => (
                <AttentionItem key={`opp-${i}`} item={item} />
              ))}
            </>
          )}
          {allClearCount > 0 && (
            <div style={{ fontSize: "0.85rem", color: "var(--muted)", marginTop: 8 }}>
              {"\u{1F7E2}"} No action needed on {allClearCount} of {allClearCount + items.length} positions.
            </div>
          )}
        </>
      )}
    </div>
  );
}

function StrategicInsightsSection({ insights }: { insights: Array<{ type: string; title: string; explanation: string; suggestion?: string }> }) {
  if (!insights?.length) return null;
  return (
    <div style={{ marginBottom: 24 }}>
      <SectionHeader>Strategic Insights</SectionHeader>
      {insights.map((insight, i) => (
        <div
          key={i}
          style={{
            padding: "12px 16px",
            borderRadius: 8,
            border: "1px solid rgba(51,136,204,0.2)",
            background: "rgba(51,136,204,0.04)",
            marginBottom: 8,
          }}
        >
          <div style={{ fontWeight: 600, fontSize: "0.9rem", color: "var(--text)", marginBottom: 4 }}>
            {insight.title}
          </div>
          <div style={{ fontSize: "0.85rem", color: "var(--muted)", lineHeight: 1.5, marginBottom: insight.suggestion ? 8 : 0 }}>
            {insight.explanation}
          </div>
          {insight.suggestion && (
            <div style={{
              fontSize: "0.82rem",
              color: "rgba(51,136,204,0.9)",
              lineHeight: 1.4,
              paddingTop: 6,
              borderTop: "1px solid rgba(255,255,255,0.05)",
            }}>
              {insight.suggestion}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

function ActionCard({ action }: { action: PortfolioReviewAction }) {
  const [expanded, setExpanded] = useState(false);
  const { planTier } = useAuth();
  // Path C extension (2026-05-18) — action-verb badges (Buy/Sell/Hold/Review)
  // are advice-tier framing. For non-Advisor users, swap to research-vocabulary
  // labels and suppress the if-you-act / if-you-don't expandable; those read
  // as advice quanta.
  const isAdvisor = planTier === "advisor";
  const isContribution = action.action_category === "contribution";
  const isHold = action.action_category === "hold";
  const hasDetails = isAdvisor && (action.if_act || action.if_ignore || action.assumptions);

  const borderColor = isHold
    ? "rgba(148,163,184,0.15)"
    : isContribution
    ? "rgba(34,197,94,0.25)"
    : "rgba(255,255,255,0.08)";
  const bgColor = isContribution
    ? "rgba(34,197,94,0.04)"
    : "rgba(255,255,255,0.02)";
  const advisorBadge = isHold
    ? { label: "Hold", color: "rgba(148,163,184,0.7)" }
    : isContribution
    ? { label: "Buy", color: "rgba(34,197,94,0.8)" }
    : action.action_category === "review"
      ? { label: "Review", color: "rgba(234,179,8,0.8)" }
      : { label: "Sell", color: "rgba(239,68,68,0.7)" };
  const researchBadge = isHold
    ? { label: "Fair value", color: "rgba(148,163,184,0.7)" }
    : isContribution
    ? { label: "Constructive view", color: "rgba(34,197,94,0.8)" }
    : action.action_category === "review"
      ? { label: "Worth reviewing", color: "rgba(234,179,8,0.8)" }
      : { label: "Cautious view", color: "rgba(239,68,68,0.7)" };
  const badge = isAdvisor ? advisorBadge : researchBadge;

  return (
    <div style={{
      padding: "14px 16px",
      borderRadius: 8,
      border: `1px solid ${borderColor}`,
      background: bgColor,
      marginBottom: 8,
    }}>
      <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
        <span style={{
          fontSize: "0.65rem",
          fontWeight: 700,
          padding: "2px 6px",
          borderRadius: 4,
          color: badge.color,
          border: `1px solid ${badge.color}`,
          textTransform: "uppercase",
          letterSpacing: "0.05em",
        }}>
          {badge.label}
        </span>
        <span style={{ fontSize: "0.9rem", fontWeight: 600, color: "var(--text)" }}>
          {action.description}
        </span>
      </div>
      <div style={{ fontSize: "0.85rem", color: "var(--muted)", lineHeight: 1.55 }}>
        <span style={{ fontStyle: "italic" }}>Tradeoff:</span> {action.tradeoff}
      </div>
      {action.estimated_tax_impact != null && (
        <div style={{ fontSize: "0.8rem", color: "var(--muted)", marginTop: 4 }}>
          Tax impact: {typeof action.estimated_tax_impact === "number"
            ? fmtDollars(action.estimated_tax_impact)
            : action.estimated_tax_impact}
        </div>
      )}
      {hasDetails && (
        <>
          <button
            onClick={() => setExpanded(!expanded)}
            style={{
              marginTop: 6,
              padding: 0,
              border: "none",
              background: "none",
              color: "var(--accent)",
              fontSize: "0.8rem",
              cursor: "pointer",
              fontWeight: 500,
            }}
          >
            {expanded ? "Hide details ▴" : "Details ▾"}
          </button>
          {expanded && (
            <div style={{ marginTop: 8, fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.6 }}>
              {action.if_act && (
                <div style={{ marginBottom: 4 }}>
                  <span style={{ fontWeight: 600, color: "var(--text)" }}>If you act:</span> {action.if_act}
                </div>
              )}
              {action.if_ignore && (
                <div style={{ marginBottom: 4 }}>
                  <span style={{ fontWeight: 600, color: "var(--text)" }}>If you don't:</span> {action.if_ignore}
                </div>
              )}
              {action.assumptions && (
                <div style={{ fontStyle: "italic", opacity: 0.7 }}>
                  Assumes: {action.assumptions}
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}

function ActionsSection({
  actions,
  overallStatus,
}: {
  actions: PortfolioReviewAction[];
  overallStatus: string;
}) {
  if (actions.length === 0 && overallStatus === "all_clear") {
    return null; // Don't show "what to consider" if everything is clear
  }

  return (
    <div style={{ marginBottom: 16 }}>
      <SectionHeader>What to consider</SectionHeader>
      {actions.length === 0 ? (
        <p style={{ fontSize: "0.85rem", color: "var(--muted)", margin: 0, lineHeight: 1.55 }}>
          No specific actions needed right now. Your portfolio is in good shape.
        </p>
      ) : (
        <>
          {actions.map((action, i) => (
            <ActionCard key={i} action={action} />
          ))}
          <p style={{ fontSize: "0.8rem", color: "var(--muted)", margin: "10px 0 0", lineHeight: 1.55, fontStyle: "italic" }}>
            Or: do nothing. {overallStatus === "optimizations_available"
              ? "These are optimizations, not emergencies."
              : "These items need attention but aren't urgent."}
          </p>
        </>
      )}
    </div>
  );
}

/* ── Main component ── */

export default function PortfolioReviewCard({
  accountId,
  onAskQuestion,
}: {
  accountId?: string;
  onAskQuestion?: (question: string) => void;
}) {
  const { fmtD } = useFormat();
  const [data, setData] = useState<PortfolioReviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await portfolioReview(accountId);
      setData(res);
      if (!res.ok) setError(res.error || "Failed to generate review");
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to load review");
    } finally {
      setLoading(false);
    }
  }, [accountId]);

  useEffect(() => { load(); }, [load]);

  /* ── Loading state ── */
  if (loading) {
    return (
      <div style={{
        padding: 32,
        textAlign: "center",
        color: "var(--muted)",
        fontSize: "0.9rem",
      }}>
        Analyzing your portfolio...
      </div>
    );
  }

  /* ── Error state ── */
  if (error || !data?.review) {
    return (
      <div style={{
        padding: 24,
        borderRadius: 10,
        border: "1px solid rgba(239,68,68,0.2)",
        background: "rgba(239,68,68,0.04)",
        color: "var(--text)",
        fontSize: "0.9rem",
      }}>
        <div style={{ fontWeight: 600, marginBottom: 6 }}>Could not generate review</div>
        <div style={{ color: "var(--muted)" }}>{error || "No portfolio data available. Upload a CSV or connect a brokerage to get started."}</div>
        <button
          onClick={load}
          style={{
            marginTop: 12,
            padding: "8px 16px",
            borderRadius: 6,
            border: "1px solid rgba(255,255,255,0.1)",
            background: "transparent",
            color: "var(--text)",
            cursor: "pointer",
            fontSize: "0.85rem",
          }}
        >
          Retry
        </button>
      </div>
    );
  }

  const { review } = data;

  /* ── Status badge ── */
  const statusLabel =
    review.overall_status === "all_clear"
      ? "All clear"
      : review.overall_status === "optimizations_available"
        ? "Optimizations available"
        : "Needs attention";
  const statusColor =
    review.overall_status === "all_clear"
      ? "rgba(34,197,94,0.8)"
      : review.overall_status === "optimizations_available"
        ? "rgba(234,179,8,0.8)"
        : "rgba(239,68,68,0.8)";

  return (
    <div style={{
      padding: "20px 22px",
      borderRadius: 12,
      border: "1px solid rgba(255,255,255,0.06)",
      background: "var(--card-bg, rgba(255,255,255,0.02))",
    }}>
      {/* Header */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 20 }}>
        <div>
          <div style={{ fontSize: "1.05rem", fontWeight: 700, color: "var(--text)" }}>
            Your Portfolio Review
          </div>
          <div style={{ fontSize: "0.75rem", color: "var(--muted)", marginTop: 2 }}>
            {fmtD(review.generated_at)}
          </div>
        </div>
        <div style={{
          fontSize: "0.7rem",
          fontWeight: 600,
          padding: "4px 10px",
          borderRadius: 20,
          color: statusColor,
          border: `1px solid ${statusColor}`,
        }}>
          {statusLabel}
        </div>
      </div>

      {/* Review sections */}
      <SummarySection summary={review.summary} />
      <AttentionSection items={review.attention_items} allClearCount={review.all_clear_count} />
      <StrategicInsightsSection insights={(review as any).strategic_insights || []} />
      <ActionsSection actions={review.actions} overallStatus={review.overall_status} />

      {/* Follow-up CTA */}
      {onAskQuestion && (
        <button
          onClick={() => onAskQuestion("Tell me more about the findings in my portfolio review")}
          style={{
            width: "100%",
            padding: "10px 16px",
            borderRadius: 8,
            border: "1px solid rgba(255,255,255,0.1)",
            background: "rgba(255,255,255,0.03)",
            color: "var(--muted)",
            cursor: "pointer",
            fontSize: "0.85rem",
            textAlign: "center",
            transition: "background 0.15s, color 0.15s",
          }}
          onMouseEnter={(e) => {
            e.currentTarget.style.background = "rgba(255,255,255,0.06)";
            e.currentTarget.style.color = "var(--text)";
          }}
          onMouseLeave={(e) => {
            e.currentTarget.style.background = "rgba(255,255,255,0.03)";
            e.currentTarget.style.color = "var(--muted)";
          }}
        >
          Ask a question about this review
        </button>
      )}

      {/* Disclaimer */}
      <div style={{
        fontSize: "0.7rem",
        color: "rgba(166,176,192,0.4)",
        marginTop: 16,
        lineHeight: 1.5,
        textAlign: "center",
      }}>
        This is portfolio analysis, not financial advice. Your tax situation, time horizon, and personal circumstances matter. Consult a financial advisor before making changes.
      </div>
    </div>
  );
}
