"use client";

import { useCallback, useEffect, useState } from "react";
import { useChat } from "@/providers/ChatProvider";
import { useAuth } from "@/providers/AuthProvider";
import UpgradeGate from "@/app/components/UpgradeGate";
import { useFormat } from "@/lib/useFormat";
import {
  getAdvisorInsights,
  portfolioMetrics,
  portfolioCoverage,
  portfolioEnrichedHoldings,
  ideasToday, opportunities,
  fetchGoals,
  listActionItems,
  portfolioRiskAnalytics,
} from "@/lib/client";
import type { EnrichedHolding, AnalystIdea, UnifiedOpportunity, InvestmentGoal, ActionItem } from "@/lib/types";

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
  const { fmtCC, fmtP: fmtPctFn } = useFormat();
  const { setArtifact } = useChat();
  const { planTier } = useAuth();
  const [loading, setLoading] = useState(true);
  const [insights, setInsights] = useState<Insight[]>([]);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [trades, setTrades] = useState<EnrichedHolding[]>([]);
  const [allHoldings, setAllHoldings] = useState<EnrichedHolding[]>([]);
  const [ideas, setIdeas] = useState<UnifiedOpportunity[]>([]);
  const [goals, setGoals] = useState<InvestmentGoal[]>([]);
  const [actionItems, setActionItems] = useState<ActionItem[]>([]);
  // Gated state for Starter users — backend returns count but no content
  const [insightsGated, setInsightsGated] = useState<{ gated: boolean; count: number }>({ gated: false, count: 0 });
  const [ideasGated, setIdeasGated] = useState<{ gated: boolean; count: number }>({ gated: false, count: 0 });
  const [actionsGated, setActionsGated] = useState(false);
  const [portfolioVaR, setPortfolioVaR] = useState<number | null>(null);
  const [coverageUsed, setCoverageUsed] = useState<number | null>(null);
  const [coverageCap, setCoverageCap] = useState<number | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const results = await Promise.allSettled([
        getAdvisorInsights(),
        portfolioMetrics(),
        portfolioEnrichedHoldings(),
        opportunities(5),
        fetchGoals(),
        listActionItems("pending"),
        portfolioRiskAnalytics(),
      ]);

      // Insights
      if (results[0].status === "fulfilled") {
        const insRes = results[0].value as any;
        if (insRes?.gated) {
          setInsightsGated({ gated: true, count: insRes.count ?? 0 });
          setInsights([]);
        } else if (insRes?.insights) {
          setInsights(insRes.insights.slice(0, 4));
          setInsightsGated({ gated: false, count: 0 });
        }
      }
      // Metrics
      if (results[1].status === "fulfilled" && results[1].value) {
        setMetrics(results[1].value);
      }
      // Holdings — store all for held-symbol filtering, filter trades subset
      if (results[2].status === "fulfilled" && results[2].value?.holdings) {
        const all = results[2].value.holdings as EnrichedHolding[];
        setAllHoldings(all);
        const sorted = [...all]
          .filter((h) => h.delta_weight != null && h.analyst_action)
          .sort((a, b) => Math.abs(b.delta_weight ?? 0) - Math.abs(a.delta_weight ?? 0))
          .slice(0, 4);
        setTrades(sorted);
      }
      // Opportunities — Starter users get first 3 with gated=true and total count
      if (results[3].status === "fulfilled") {
        const oppsRes = results[3].value as any;
        const items = oppsRes?.opportunities ?? oppsRes?.ideas ?? [];
        if (items.length) {
          setIdeas(items.slice(0, 4));
        }
        if (oppsRes?.gated) {
          setIdeasGated({ gated: true, count: oppsRes.count ?? 0 });
        } else {
          setIdeasGated({ gated: false, count: 0 });
        }
      }
      // Goals
      if (results[4].status === "fulfilled" && results[4].value?.goals) {
        setGoals(results[4].value.goals);
      }
      // Action items (may be 403 for Starter — handled by allSettled)
      if (results[5].status === "fulfilled" && results[5].value?.items) {
        setActionItems(results[5].value.items);
        setActionsGated(false);
      } else {
        setActionsGated(true);
      }
      // Risk analytics
      if (results[6]?.status === "fulfilled" && (results[6].value as any)?.portfolio_var_95 != null) {
        setPortfolioVaR((results[6].value as any).portfolio_var_95);
      }
      // Coverage slots
      try {
        const cov = await portfolioCoverage();
        if (cov?.ok) {
          setCoverageUsed(cov.used);
          setCoverageCap(cov.cap);
        }
      } catch { /* silent */ }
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
    return fmtCC(n);
  };

  const fmtPct = (n: number | null | undefined) => {
    if (n == null) return "—";
    return fmtPctFn(n);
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

      {/* Today's Updates — 2026-05-18: the inline insight list is gone;
          this section is now a single navigate-pill into the dedicated
          Updates screen at #updates. Counts come from the same data feed
          to give a glanceable signal even before the user clicks. */}
      {!loading && (
        <div
          className="vizSection vizSectionClickable"
          onClick={() => { try { window.location.hash = "updates"; } catch { /* noop */ } }}
        >
          <div className="vizSectionHeader">
            <span className="vizSectionTitle">Today&apos;s Updates</span>
            <span className="vizViewLink">Open →</span>
          </div>
          {insightsGated.gated ? (
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <span style={{ fontSize: "0.82rem", color: "rgba(255,255,255,0.85)" }}>
                {insightsGated.count} alert{insightsGated.count !== 1 ? "s" : ""} today
              </span>
              <a
                href="/pricing"
                onClick={(e) => e.stopPropagation()}
                style={{ fontSize: "0.72rem", fontWeight: 500, color: "var(--accent, #1A8FD4)", textDecoration: "none" }}
              >
                Upgrade to view →
              </a>
            </div>
          ) : insights.length === 0 ? (
            <div className="vizEmpty">All clear — nothing needs attention today</div>
          ) : (
            <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: "0.82rem" }}>
              <span
                aria-hidden
                style={{
                  display: "inline-block",
                  width: 8,
                  height: 8,
                  borderRadius: 4,
                  background: insights.some((i) => i.urgency === "high")
                    ? "var(--tone-bad, #ef4444)"
                    : "var(--tone-warn, #eab308)",
                }}
              />
              <span style={{ color: "rgba(255,255,255,0.85)" }}>
                {insights.length} update{insights.length !== 1 ? "s" : ""} waiting
              </span>
            </div>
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
              {coverageUsed != null && coverageCap != null && (
                <div className="vizMetricItem" style={{ gridColumn: "1 / -1" }}>
                  <span className="vizMetricLabel">Coverage</span>
                  <span className="vizMetricValue" style={{ fontSize: "0.82rem", color: coverageUsed >= coverageCap ? "var(--tone-warn)" : "var(--muted)" }}>
                    {coverageUsed}/{coverageCap} slots
                  </span>
                </div>
              )}
              {portfolioVaR != null && (
                <UpgradeGate feature="factor_exposure" currentTier={planTier ?? "starter"}>
                <div className="vizMetricItem" style={{ gridColumn: "1 / -1" }}>
                  <span className="vizMetricLabel">1-Day Risk (VaR 95%)</span>
                  <span
                    className="vizMetricValue"
                    style={{ color: Math.abs(portfolioVaR) > 0.03 ? "var(--tone-bad)" : Math.abs(portfolioVaR) > 0.02 ? "var(--tone-warn)" : "var(--muted)" }}
                  >
                    {(Math.abs(portfolioVaR) * 100).toFixed(1)}%
                  </span>
                </div>
                </UpgradeGate>
              )}
            </div>
          )}
        </div>
      )}

      {/* Goals */}
      {!loading && (
        <div
          className="vizSection vizSectionClickable"
          onClick={() => setArtifact({ type: "goal" })}
        >
          <div className="vizSectionHeader">
            <span className="vizSectionTitle">Goals</span>
            {goals.length > 0 && <span className="vizViewLink">View →</span>}
          </div>
          {goals.length > 0 ? (
            goals.map((g) => {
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
            })
          ) : (
            <div className="vizGoalCta">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
              Set a Goal
            </div>
          )}
        </div>
      )}

      {/* Holdings Review — conviction status for what you own */}
      {!loading && trades.length > 0 && (
        <div className="vizSection">
          <div className="vizSectionTitle">Holdings Review</div>
          {(() => {
            const trimItems = trades.filter(t => {
              const a = (t.analyst_action || "").toLowerCase();
              return a.includes("sell") || a.includes("reduce") || a.includes("trim");
            });
            const holdItems = trades.filter(t => {
              const a = (t.analyst_action || "").toLowerCase();
              return !a.includes("sell") && !a.includes("reduce") && !a.includes("trim") && !a.includes("buy") && !a.includes("add");
            });
            const addItems = trades.filter(t => {
              const a = (t.analyst_action || "").toLowerCase();
              return a.includes("buy") || a.includes("add") || a.includes("increase");
            });
            return (
              <>
                {trimItems.slice(0, 2).map((t) => (
                  <div key={t.symbol} className="vizRow" onClick={() => setArtifact({ type: "stock_research", symbol: t.symbol })}>
                    <span className="vizRowSymbol">{t.symbol}</span>
                    <span className="vizRowText" style={{ fontSize: "0.75rem" }}>
                      {t.delta_weight != null ? `${t.delta_weight > 0 ? "+" : ""}${t.delta_weight.toFixed(1)}%` : ""}
                    </span>
                    <span className="vizBadge" style={{ background: "rgba(248,113,113,0.12)", color: "var(--tone-bad)" }}>TRIM</span>
                  </div>
                ))}
                {addItems.slice(0, 2).map((t) => (
                  <div key={t.symbol} className="vizRow" onClick={() => setArtifact({ type: "stock_research", symbol: t.symbol })}>
                    <span className="vizRowSymbol">{t.symbol}</span>
                    <span className="vizRowText" style={{ fontSize: "0.75rem" }}>
                      {t.delta_weight != null ? `${t.delta_weight > 0 ? "+" : ""}${t.delta_weight.toFixed(1)}%` : ""}
                    </span>
                    <span className="vizBadge" style={{ background: "rgba(74,222,128,0.12)", color: "var(--tone-good)" }}>ADD</span>
                  </div>
                ))}
                {holdItems.length > 0 && (
                  <div className="vizRow" style={{ justifyContent: "center" }}>
                    <span className="vizRowText" style={{ fontSize: "0.75rem", color: "var(--muted)" }}>
                      {holdItems.length} holding{holdItems.length !== 1 ? "s" : ""} at target weight
                    </span>
                  </div>
                )}
              </>
            );
          })()}
        </div>
      )}

      {/* Opportunities — unified scored opportunities */}
      {!loading && (
        <div className="vizSection">
          <div className="vizSectionTitle">Opportunities</div>
          {(() => {
            // Already excludes held via backend; filter to POSITIVE as safety
            const opps = ideas.filter(i => !i.held && (i.view || "").toUpperCase() === "POSITIVE");

            if (opps.length === 0 && !ideasGated.gated) {
              return <div className="vizEmpty">Analyzing your portfolio...</div>;
            }

            const chColor = (ch: string) =>
              ch === "high_conviction" ? "var(--tone-good, #4ade80)" : ch === "contrarian" ? "#fbbf24"
              : ch === "portfolio_fit" ? "var(--accent, #1A8FD4)" : "var(--muted, #999)";
            const chLabel = (ch: string) =>
              ch === "high_conviction" ? "HC" : ch === "contrarian" ? "CTR" : ch === "portfolio_fit" ? "FIT" : "MOM";

            return (
              <>
                {opps.slice(0, 4).map((idea) => (
                  <div
                    key={idea.symbol}
                    className="vizRow"
                    onClick={() => setArtifact({ type: "stock_research", symbol: idea.symbol })}
                    title={idea.channel_reason || idea.primary_risk || undefined}
                    style={{ flexWrap: "wrap" }}
                  >
                    <span className="vizRowSymbol">{idea.symbol}</span>
                    <span className="vizRowText" style={{ display: "flex", gap: 4, alignItems: "center" }}>
                      {idea.opportunity_score != null && <span style={{ fontSize: "0.7rem", fontWeight: 600 }}>{idea.opportunity_score}</span>}
                      {idea.upside_pct != null && <span style={{ fontSize: "0.65rem", opacity: 0.7 }}>+{(idea.upside_pct * 100).toFixed(0)}%</span>}
                      {idea.data_depth === "deep" && <span style={{ fontSize: "0.6rem" }} title="Full analyst pipeline">🔬</span>}
                    </span>
                    <span className="vizBadge" style={{ background: `${chColor(idea.channel)}22`, color: chColor(idea.channel), fontSize: "0.6rem", fontWeight: 600 }}>
                      {chLabel(idea.channel)}
                    </span>
                    {(idea.portfolio_tags?.[0] || idea.channel_reason) && (
                      <span style={{ width: "100%", fontSize: "0.6rem", opacity: 0.5, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", marginTop: -2 }}>
                        {idea.portfolio_tags?.[0] || idea.channel_reason}
                      </span>
                    )}
                  </div>
                ))}
                {ideasGated.gated && ideasGated.count > ideas.length && (
                  <div
                    className="vizRow"
                    style={{
                      justifyContent: "center", cursor: "pointer", padding: "6px 8px",
                      borderRadius: 6, background: "rgba(106,198,142,0.08)",
                      border: "1px dashed rgba(106,198,142,0.3)", marginTop: 4,
                    }}
                    onClick={() => window.location.href = "/pricing"}
                  >
                    <span style={{ fontSize: "0.8rem", fontWeight: 600, color: "var(--accent, #1A8FD4)" }}>
                      +{ideasGated.count - ideas.length} more — Upgrade to Pro →
                    </span>
                  </div>
                )}
              </>
            );
          })()}
        </div>
      )}

    </div>
  );
}
