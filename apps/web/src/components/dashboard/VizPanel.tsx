"use client";

import { useCallback, useEffect, useState } from "react";
import { useChat } from "@/providers/ChatProvider";
import {
  getAdvisorInsights,
  portfolioMetrics,
  portfolioEnrichedHoldings,
  ideasToday,
} from "@/lib/client";
import type { EnrichedHolding, AnalystIdea } from "@/lib/types";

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
  const { setArtifact, sessions, currentSessionId, switchSession, newSession } = useChat();
  const [loading, setLoading] = useState(true);
  const [insights, setInsights] = useState<Insight[]>([]);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [trades, setTrades] = useState<EnrichedHolding[]>([]);
  const [ideas, setIdeas] = useState<AnalystIdea[]>([]);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const results = await Promise.allSettled([
        getAdvisorInsights(),
        portfolioMetrics(),
        portfolioEnrichedHoldings(),
        ideasToday(5),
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
    const sign = n >= 0 ? "+" : "";
    return `${sign}${n.toFixed(1)}%`;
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
                    ? `${t.delta_weight > 0 ? "+" : ""}${(t.delta_weight * 100).toFixed(1)}%`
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
                      ? `Conv ${idea.conviction}/5`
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

      {/* Recent Chats */}
      <div className="vizSection" style={{ marginTop: "auto" }}>
        <div className="vizSectionHeader">
          <span className="vizSectionTitle">Recent Chats</span>
          <button
            className="vizHeaderBtn"
            onClick={() => newSession()}
            aria-label="New chat"
            title="New chat"
            style={{ fontSize: "0.72rem", fontWeight: 600, color: "var(--accent)" }}
          >
            + New
          </button>
        </div>
        {sessions.length === 0 ? (
          <div className="vizEmpty">No conversations yet</div>
        ) : (
          sessions.slice(0, 6).map((s) => (
            <div
              key={s.id}
              className="vizRow"
              onClick={() => switchSession(s.id)}
              style={
                s.id === currentSessionId
                  ? { background: "rgba(91,143,185,0.08)" }
                  : undefined
              }
            >
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" style={{ flexShrink: 0, color: "var(--muted)" }}>
                <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
              </svg>
              <span className="vizRowText" style={{ color: s.id === currentSessionId ? "var(--text)" : undefined }}>
                {s.title || "New conversation"}
              </span>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
