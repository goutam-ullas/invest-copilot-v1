"use client";

import { useEffect, useState } from "react";
import { portfolioMetrics, getAdvisorInsights, earningsCalendar } from "@/lib/client";
import type { Screen } from "@/components/layout/AppLayout";

type Props = {
  onOpenResearch: (symbol: string) => void;
  onNavigate: (s: Screen) => void;
};

export function TodayFeed({ onOpenResearch, onNavigate }: Props) {
  const [metrics, setMetrics] = useState<any>(null);
  const [insights, setInsights] = useState<any[]>([]);
  const [earnings, setEarnings] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const [m, ins, earn] = await Promise.allSettled([
          portfolioMetrics(),
          getAdvisorInsights(),
          earningsCalendar(),
        ]);
        if (cancelled) return;
        if (m.status === "fulfilled") setMetrics(m.value);
        if (ins.status === "fulfilled") setInsights(ins.value?.insights || []);
        if (earn.status === "fulfilled") setEarnings(earn.value?.items || earn.value || []);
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

  if (loading) {
    return <div className="screenLoading">Loading your portfolio...</div>;
  }

  return (
    <div className="todayFeed">
      {/* Morning Header */}
      <div className="todayHeader">
        <h1 className="todayGreeting">
          Good {new Date().getHours() < 12 ? "morning" : new Date().getHours() < 17 ? "afternoon" : "evening"}.
        </h1>
        {totalValue > 0 ? (
          <div className="todayPortfolioSummary">
            <span className="todayValue">${totalValue.toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>
            <span className={`todayChange ${dayChange >= 0 ? "positive" : "negative"}`}>
              {dayChange >= 0 ? "+" : ""}{dayChange.toLocaleString(undefined, { maximumFractionDigits: 0 })}
              {" "}({dayChangePct >= 0 ? "+" : ""}{(dayChangePct * 100).toFixed(1)}%)
            </span>
          </div>
        ) : (
          <p className="todayEmpty">
            Connect your portfolio to get started.{" "}
            <button className="todayLink" onClick={() => onNavigate("portfolio")}>Upload CSV or connect broker</button>
          </p>
        )}
      </div>

      {/* Attention Items */}
      {urgentInsights.length > 0 && (
        <section className="todaySection">
          <h2 className="todaySectionTitle">
            <span className="todayDot todayDotRed" />
            Needs attention
          </h2>
          {urgentInsights.map((ins: any, i: number) => (
            <div key={i} className="todayCard todayCardUrgent" onClick={() => ins.symbol && onOpenResearch(ins.symbol)}>
              <div className="todayCardHeader">
                {ins.symbol && <span className="todayCardTicker">{ins.symbol}</span>}
                <span className="todayCardHeadline">{ins.headline || ins.title}</span>
              </div>
              <p className="todayCardDetail">{ins.detail || ins.body}</p>
              {ins.action && <span className="todayCardAction">{ins.action}</span>}
            </div>
          ))}
        </section>
      )}

      {/* Insights Summary */}
      <section className="todaySection">
        <h2 className="todaySectionTitle">Portfolio analysis</h2>
        <div className="todayCard todayCardStrategy" onClick={() => onNavigate("portfolio")}>
          <p className="todayCardDetail">
            Dawo has analyzed your portfolio and found insights about concentration, sector exposure, and opportunities you may be missing.
          </p>
          <button className="todayCardBtn" onClick={() => onNavigate("portfolio")}>
            See what Dawo found →
          </button>
        </div>
      </section>

      {/* Earnings This Week */}
      {earnings.length > 0 && (
        <section className="todaySection">
          <h2 className="todaySectionTitle">Earnings this week</h2>
          <div className="todayEarningsList">
            {earnings.slice(0, 5).map((e: any, i: number) => (
              <div key={i} className="todayEarningsItem" onClick={() => onOpenResearch(e.symbol)}>
                <span className="todayEarningsTicker">{e.symbol}</span>
                <span className="todayEarningsDate">{e.date}</span>
                <span className="todayEarningsTime">{e.when || ""}</span>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Other Insights */}
      {normalInsights.length > 0 && (
        <section className="todaySection">
          <h2 className="todaySectionTitle">Portfolio pulse</h2>
          {normalInsights.slice(0, 4).map((ins: any, i: number) => (
            <div key={i} className="todayCard">
              <p className="todayCardDetail">{ins.headline || ins.title}: {ins.detail || ins.body}</p>
            </div>
          ))}
        </section>
      )}
    </div>
  );
}
