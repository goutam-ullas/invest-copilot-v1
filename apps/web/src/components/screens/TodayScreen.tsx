"use client";

import { useEffect, useState } from "react";
import { portfolioMetrics, getAdvisorInsights, earningsCalendar, portfolioStrategy } from "@/lib/client";
import type { Screen } from "@/components/layout/AppLayout";

type Props = {
  onOpenResearch: (symbol: string) => void;
  onNavigate: (s: Screen) => void;
};

/**
 * TodayScreen — 30-second daily check-in.
 *
 * Designed for a quick morning glance:
 * 1. Portfolio value + day change (reassurance)
 * 2. Status: "All clear" or "N items need attention" (anxiety-reducing)
 * 3. New opportunities tied to portfolio gaps (not random picks)
 * 4. Since yesterday: conviction changes, upcoming earnings
 */
export function TodayScreen({ onOpenResearch, onNavigate }: Props) {
  const [metrics, setMetrics] = useState<any>(null);
  const [insights, setInsights] = useState<any[]>([]);
  const [earnings, setEarnings] = useState<any[]>([]);
  const [strategy, setStrategy] = useState<any>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const [m, ins, earn, strat] = await Promise.allSettled([
          portfolioMetrics(),
          getAdvisorInsights(),
          earningsCalendar(),
          portfolioStrategy().catch(() => null),
        ]);
        if (cancelled) return;
        if (m.status === "fulfilled") setMetrics(m.value);
        if (ins.status === "fulfilled") setInsights(ins.value?.insights || []);
        if (earn.status === "fulfilled") setEarnings(earn.value?.items || earn.value || []);
        if (strat.status === "fulfilled" && strat.value) setStrategy(strat.value);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  const totalValue = metrics?.total_value || metrics?.totalValue || 0;
  const dayChange = metrics?.day_change || metrics?.dayChange || 0;
  const dayChangePct = metrics?.day_change_pct || metrics?.dayChangePct || 0;

  const urgentInsights = insights.filter((i: any) => i.urgency === "high" || i.urgency === "medium");
  const normalInsights = insights.filter((i: any) => i.urgency !== "high" && i.urgency !== "medium");

  // Opportunities from strategy (sector gap fills)
  const opportunities = (strategy?.trades || [])
    .filter((t: any) => t.action === "BUY NEW")
    .slice(0, 2);

  const greeting = new Date().getHours() < 12 ? "morning" : new Date().getHours() < 17 ? "afternoon" : "evening";

  if (loading) {
    return <div className="screenLoading">Loading your portfolio...</div>;
  }

  // No portfolio case
  if (!totalValue || totalValue === 0) {
    return (
      <div className="todayScreen">
        <div className="todayHeader">
          <h1 className="todayGreeting">Good {greeting}.</h1>
        </div>
        <div className="todayCard todayCardEmpty">
          <h3>Import your portfolio to get started</h3>
          <p>Upload a CSV or connect your broker — Dawo will analyze every position and tell you what needs attention.</p>
          <button className="todayPrimaryBtn" onClick={() => onNavigate("portfolio")}>
            Import portfolio →
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="todayScreen">
      {/* ── Portfolio Value + Day Change ────────────────────────── */}
      <div className="todayHeader">
        <h1 className="todayGreeting">Good {greeting}.</h1>
        <div className="todayPortfolioSummary">
          <span className="todayValue">
            ${totalValue.toLocaleString(undefined, { maximumFractionDigits: 0 })}
          </span>
          <span className={`todayChange ${dayChange >= 0 ? "positive" : "negative"}`}>
            {dayChange >= 0 ? "+" : ""}
            {dayChange.toLocaleString(undefined, { maximumFractionDigits: 0 })}
            {" "}({dayChangePct >= 0 ? "+" : ""}{(dayChangePct * 100).toFixed(1)}%)
          </span>
        </div>
      </div>

      {/* ── Status: All Clear or Needs Attention ──────────────── */}
      {urgentInsights.length === 0 ? (
        <div className="todayCard todayCardAllClear">
          <div className="todayStatusIcon">✅</div>
          <div>
            <h3 className="todayCardTitle">Your portfolio looks fine</h3>
            <p className="todayCardDetail">
              Nothing needs urgent attention. Dawo is monitoring all your positions.
            </p>
          </div>
          <button className="todayTextBtn" onClick={() => onNavigate("portfolio")}>
            See full review →
          </button>
        </div>
      ) : (
        <section className="todaySection">
          <h2 className="todaySectionTitle">
            <span className="todayDot todayDotRed" />
            {urgentInsights.length === 1 ? "1 item needs your attention" : `${urgentInsights.length} items need your attention`}
          </h2>
          {urgentInsights.map((ins: any, i: number) => (
            <div key={i} className="todayCard todayCardUrgent">
              <div className="todayCardHeader">
                {ins.symbol && <span className="todayCardTicker">{ins.symbol}</span>}
                <span className="todayCardHeadline">{ins.headline || ins.title}</span>
              </div>
              <p className="todayCardDetail">{ins.detail || ins.body}</p>
              {ins.action && <span className="todayCardAction">{ins.action}</span>}
            </div>
          ))}
          <button className="todayPrimaryBtn" onClick={() => onNavigate("portfolio")}>
            Review now →
          </button>
        </section>
      )}

      {/* ── New Opportunities (portfolio-relevant, not random) ── */}
      {opportunities.length > 0 && (
        <section className="todaySection">
          <h2 className="todaySectionTitle">
            <span className="todayDot todayDotBlue" />
            New opportunity
          </h2>
          {opportunities.map((opp: any, i: number) => {
            const gapReason = (opp.reason || "")
              .replace("fills_", "")
              .replace("_gap", "")
              .replace(/_/g, " ");
            return (
              <div key={i} className="todayCard todayCardOpportunity" onClick={() => onOpenResearch(opp.symbol)}>
                <div className="todayCardHeader">
                  <span className="todayCardTicker">{opp.symbol}</span>
                  <span className="todayCardHeadline">
                    Would add {gapReason} exposure you&apos;re missing
                  </span>
                </div>
                <span className="todayCardAction">Research {opp.symbol} →</span>
              </div>
            );
          })}
        </section>
      )}

      {/* ── Since Yesterday ────────────────────────────────────── */}
      {(normalInsights.length > 0 || earnings.length > 0) && (
        <section className="todaySection">
          <h2 className="todaySectionTitle">Updates</h2>
          {normalInsights.slice(0, 3).map((ins: any, i: number) => (
            <div key={i} className="todayCard todayCardLight" onClick={() => ins.symbol && onOpenResearch(ins.symbol)}>
              <p className="todayCardDetail">
                {ins.symbol && <strong>{ins.symbol} </strong>}
                {ins.headline || ins.title}
              </p>
            </div>
          ))}
          {earnings.length > 0 && (
            <div className="todayCard todayCardLight">
              <p className="todayCardDetail">
                <strong>Earnings this week:</strong>{" "}
                {earnings.slice(0, 4).map((e: any) => e.symbol).join(", ")}
                {earnings.length > 4 && ` +${earnings.length - 4} more`}
              </p>
            </div>
          )}
        </section>
      )}

      {/* ── Full Review CTA ────────────────────────────────────── */}
      <div className="todayCard todayCardReview" onClick={() => onNavigate("portfolio")}>
        <p className="todayCardDetail">
          Dawo has analyzed your portfolio and found insights about concentration, exposure, and opportunities.
        </p>
        <button className="todayPrimaryBtn" onClick={() => onNavigate("portfolio")}>
          See full portfolio review →
        </button>
      </div>
    </div>
  );
}
