"use client";

import { useCallback, useEffect, useState } from "react";
import { useChat } from "@/providers/ChatProvider";
import {
  getAdvisorInsights,
  portfolioMetrics,
  portfolioEnrichedHoldings,
  ideasToday,
  fetchGoals,
  listActionItems,
} from "@/lib/client";
import type { EnrichedHolding, AnalystIdea, InvestmentGoal, ActionItem } from "@/lib/types";

type Insight = {
  id: number;
  type: string;
  symbol: string | null;
  headline: string;
  detail: string | null;
  action: string | null;
  urgency: string;
};

type Metrics = {
  total_value?: number | null;
  total_pnl?: number | null;
  total_pnl_pct?: number | null;
};

type VizPanelProps = {
  onClose: () => void;
};

export function VizPanel({ onClose }: VizPanelProps) {
  const { setArtifact } = useChat();
  const [loading, setLoading] = useState(true);
  const [insights, setInsights] = useState<Insight[]>([]);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [trades, setTrades] = useState<EnrichedHolding[]>([]);
  const [ideas, setIdeas] = useState<AnalystIdea[]>([]);
  const [goals, setGoals] = useState<InvestmentGoal[]>([]);
  const [actionItems, setActionItems] = useState<ActionItem[]>([]);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const results = await Promise.allSettled([
        getAdvisorInsights(),
        portfolioMetrics(),
        portfolioEnrichedHoldings(),
        ideasToday(5),
        fetchGoals(),
        listActionItems("pending"),
      ]);

      // Insights
      if (results[0].status === "fulfilled" && results[0].value?.insights) {
        setInsights(results[0].value.insights.slice(0, 4));
      }
      // Metrics
      if (results[1].status === "fulfilled" && results[1].value) {
        setMetrics(results[1].value);
      }
      // Trades — sort by |delta_weight|, take top 4
      if (results[2].status === "fulfilled" && results[2].value?.holdings) {
        const sorted = [...results[2].value.holdings]
          .filter((h) => h.delta_weight != null && h.analyst_action)
          .sort((a, b) => Math.abs(b.delta_weight ?? 0) - Math.abs(a.delta_weight ?? 0))
          .slice(0, 4);
        setTrades(sorted);
      }
      // Ideas
      if (results[3].status === "fulfilled" && results[3].value?.ideas) {
        setIdeas(results[3].value.ideas.slice(0, 4));
      }
      // Goals
      if (results[4].status === "fulfilled" && results[4].value?.goals) {
        setGoals(results[4].value.goals);
      }
      // Action items
      if (results[5].status === "fulfilled" && results[5].value?.items) {
        setActionItems(results[5].value.items);
      }
    } catch {
      // silent — each section handles empty state
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const fmtCurrency = (n: number | null | undefined) => {
    if (n == null) return "—";
    return n >= 1_000_000
      ? `$${(n / 1_000_000).toFixed(1)}M`
      : n >= 1000
        ? `$${(n / 1000).toFixed(1)}K`
        : `$${n.toFixed(0)}`;
  };

  const fmtPct = (n: number | null | undefined) => {
    if (n == null) return "—";
    const pct = n * 100;
    const sign = pct >= 0 ? "+" : "";
    return `${sign}${pct.toFixed(1)}%`;
  };

  const pnlColor = (n: number | null | undefined) =>
    n == null ? "var(--muted)" : n >= 0 ? "var(--tone-good)" : "var(--tone-bad)";

  const actionColor = (action?: string | null) => {
    if (!action) return { bg: "rgba(107,114,128,0.15)", color: "var(--muted)" };
    const a = action.toLowerCase();
    if (a.includes("buy") || a.includes("add") || a.includes("increase"))
      return { bg: "rgba(74,222,128,0.12)", color: "var(--tone-good)" };
    if (a.includes("sell") || a.includes("reduce") || a.includes("trim"))
      return { bg: "rgba(248,113,113,0.12)", color: "var(--tone-bad)" };
    return { bg: "rgba(251,191,36,0.12)", color: "var(--tone-warn)" };
  };

  const viewColor = (view?: string | null) => {
    if (!view) return { bg: "rgba(107,114,128,0.15)", color: "var(--muted)" };
    const v = view.toLowerCase();
    if (v.includes("buy") || v === "bullish")
      return { bg: "rgba(74,222,128,0.12)", color: "var(--tone-good)" };
    if (v.includes("sell") || v === "bearish")
      return { bg: "rgba(248,113,113,0.12)", color: "var(--tone-bad)" };
    return { bg: "rgba(251,191,36,0.12)", color: "var(--tone-warn)" };
  };

  const urgencyClass = (u: string) => {
    if (u === "high") return "vizDotHigh";
    if (u === "medium") return "vizDotMedium";
    return "vizDotLow";
  };

  return (
    <div className="vizPanel">
      {/* Header */}
      <div className="vizPanelHeader">
        <span className="vizPanelTitle">Dashboard</span>
        <div className="vizHeaderActions">
          <button
            className="vizHeaderBtn"
            onClick={refresh}
            aria-label="Refresh"
            title="Refresh"
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M21.5 2v6h-6M2.5 22v-6h6M2 11.5a10 10 0 0 1 18.8-4.3M22 12.5a10 10 0 0 1-18.8 4.2" />
            </svg>
          </button>
          <button
            className="vizHeaderBtn"
            onClick={onClose}
            aria-label="Collapse panel"
            title="Collapse"
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <polyline points="15 18 9 12 15 6" />
            </svg>
          </button>
        </div>
      </div>

      {loading && (
        <div className="vizEmpty">Loading...</div>
      )}

      {/* Today's Updates */}
      {!loading && (
        <div
          className="vizSection vizSectionClickable"
          onClick={() => setArtifact({ type: "daily_brief" })}
        >
          <div className="vizSectionHeader">
            <span className="vizSectionTitle">Today&apos;s Updates</span>
            <span className="vizViewLink">View →</span>
          </div>
          {insights.length === 0 ? (
            <div className="vizEmpty">No alerts today</div>
          ) : (
            insights.map((ins) => (
              <div key={ins.id} className="vizRow">
                <span className={`vizDot ${urgencyClass(ins.urgency)}`} />
                <span className="vizRowText">{ins.headline}</span>
              </div>
            ))
          )}
        </div>
      )}

      {/* Portfolio */}
      {!loading && (
        <div
          className="vizSection vizSectionClickable"
          onClick={() => setArtifact({ type: "portfolio_summary" })}
        >
          <div className="vizSectionHeader">
            <span className="vizSectionTitle">Portfolio</span>
            <span className="vizViewLink">View →</span>
          </div>
          {metrics == null ? (
            <div className="vizEmpty">No portfolio connected</div>
          ) : (
            <div className="vizMetricGrid">
              <div className="vizMetricItem">
                <span className="vizMetricLabel">Value</span>
                <span className="vizMetricValue">
                  {fmtCurrency(metrics.total_value)}
                </span>
              </div>
              <div className="vizMetricItem">
                <span className="vizMetricLabel">P&amp;L</span>
                <span
                  className="vizMetricValue"
                  style={{ color: pnlColor(metrics.total_pnl) }}
                >
                  {fmtCurrency(metrics.total_pnl)}
                </span>
              </div>
              <div className="vizMetricItem" style={{ gridColumn: "1 / -1" }}>
                <span className="vizMetricLabel">Return</span>
                <span
                  className="vizMetricValue"
                  style={{ color: pnlColor(metrics.total_pnl_pct) }}
                >
                  {fmtPct(metrics.total_pnl_pct)}
                </span>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Goals */}
      {!loading && goals.length > 0 && (
        <div
          className="vizSection vizSectionClickable"
          onClick={() => setArtifact({ type: "goal" })}
        >
          <div className="vizSectionHeader">
            <span className="vizSectionTitle">Goals</span>
            <span className="vizViewLink">View →</span>
          </div>
          {goals.map((g) => {
            const pct = g.pct_progress ?? 0;
            const onTrack = g.on_track ?? false;
            return (
              <div key={g.id} className="vizRow" style={{ flexDirection: "column", alignItems: "stretch", gap: 4 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <span className="vizRowText" style={{ fontWeight: 500 }}>{g.name}</span>
                  <span
                    className="vizBadge"
                    style={{
                      background: onTrack ? "rgba(74,222,128,0.12)" : "rgba(251,191,36,0.12)",
                      color: onTrack ? "var(--tone-good)" : "var(--tone-warn)",
                    }}
                  >
                    {onTrack ? "On track" : "Behind"}
                  </span>
                </div>
                <div style={{ width: "100%", height: 4, borderRadius: 2, background: "rgba(255,255,255,0.08)", overflow: "hidden" }}>
                  <div style={{ width: `${Math.min(pct, 100)}%`, height: "100%", borderRadius: 2, background: onTrack ? "var(--tone-good)" : "var(--tone-warn)" }} />
                </div>
                <span style={{ fontSize: "0.7rem", color: "var(--muted)" }}>{pct.toFixed(0)}% of {fmtCurrency(g.target_amount)}</span>
              </div>
            );
          })}
        </div>
      )}

      {/* Action Queue */}
      {!loading && actionItems.length > 0 && (
        <div
          className="vizSection vizSectionClickable"
          onClick={() => setArtifact({ type: "action_queue" })}
        >
          <div className="vizSectionHeader">
            <span className="vizSectionTitle">Action Queue</span>
            <span className="vizViewLink">View →</span>
          </div>
          <div className="vizRow" style={{ justifyContent: "space-between" }}>
            <span className="vizRowText" style={{ fontWeight: 500 }}>
              {actionItems.length} pending
            </span>
            <span
              className="vizBadge"
              style={{
                background: actionItems.some(a => a.urgency === "act_now")
                  ? "rgba(248,113,113,0.12)" : "rgba(251,191,36,0.12)",
                color: actionItems.some(a => a.urgency === "act_now")
                  ? "var(--tone-bad)" : "var(--tone-warn)",
              }}
            >
              {actionItems.filter(a => a.urgency === "act_now").length > 0
                ? `${actionItems.filter(a => a.urgency === "act_now").length} urgent`
                : "No urgent"}
            </span>
          </div>
          {actionItems.slice(0, 2).map((item) => (
            <div key={item.action_id} className="vizRow">
              <span className={`vizDot ${item.urgency === "act_now" ? "vizDotHigh" : item.urgency === "monitor" ? "vizDotMedium" : "vizDotLow"}`} />
              <span className="vizRowText" style={{ fontSize: "0.78rem" }}>
                {item.symbol ? `${item.symbol}: ` : ""}{item.description.slice(0, 35)}{item.description.length > 35 ? "..." : ""}
              </span>
            </div>
          ))}
        </div>
      )}

      {/* Suggested Trades */}
      {!loading && trades.length > 0 && (
        <div className="vizSection">
          <div className="vizSectionTitle">Suggested Trades</div>
          {trades.map((t) => {
            const ac = actionColor(t.analyst_action);
            return (
              <div
                key={t.symbol}
                className="vizRow"
                onClick={() =>
                  setArtifact({ type: "stock_research", symbol: t.symbol })
                }
              >
                <span className="vizRowSymbol">{t.symbol}</span>
                <span className="vizRowText">
                  {t.delta_weight != null
                    ? `${t.delta_weight > 0 ? "+" : ""}${t.delta_weight.toFixed(1)}%`
                    : ""}
                </span>
                <span
                  className="vizBadge"
                  style={{ background: ac.bg, color: ac.color }}
                >
                  {t.analyst_action}
                </span>
              </div>
            );
          })}
        </div>
      )}

      {/* Top Ideas */}
      {!loading && (
        <div className="vizSection">
          <div className="vizSectionTitle">Top Ideas</div>
          {ideas.length === 0 ? (
            <div className="vizEmpty">No ideas yet</div>
          ) : (
            ideas.map((idea) => {
              const vc = viewColor(idea.view);
              return (
                <div
                  key={idea.symbol}
                  className="vizRow"
                  onClick={() =>
                    setArtifact({
                      type: "stock_research",
                      symbol: idea.symbol,
                    })
                  }
                >
                  <span className="vizRowSymbol">{idea.symbol}</span>
                  <span className="vizRowText">
                    {idea.conviction != null
                      ? `Conv ${Math.round(idea.conviction / 20)}/5`
                      : ""}
                  </span>
                  <span
                    className="vizBadge"
                    style={{ background: vc.bg, color: vc.color }}
                  >
                    {idea.view ?? "—"}
                  </span>
                </div>
              );
            })
          )}
        </div>
      )}

    </div>
  );
}
