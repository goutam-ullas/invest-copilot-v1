"use client";

import { useEffect, useState } from "react";
import { portfolioMetrics, getAdvisorInsights, earningsCalendar, portfolioPositions } from "@/lib/client";
import type { Screen } from "@/components/layout/AppLayout";

type Props = {
  onOpenResearch: (symbol: string) => void;
  onNavigate: (s: Screen) => void;
  onOpenContribution?: () => void;
  onToggleCopilot?: () => void;
};

export function TodayScreen({ onOpenResearch, onNavigate, onOpenContribution, onToggleCopilot }: Props) {
  const [metrics, setMetrics] = useState<any>(null);
  const [insights, setInsights] = useState<any[]>([]);
  const [earnings, setEarnings] = useState<any[]>([]);
  const [movers, setMovers] = useState<{ gainers: any[]; losers: any[] }>({ gainers: [], losers: [] });
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);
  const [lastUpdated] = useState(new Date());

  useEffect(() => {
    let cancelled = false;
    let retried = false;

    const loadData = async () => {
      try {
        const timeout = new Promise<never>((_, reject) => setTimeout(() => reject(new Error("timeout")), 15000));
        await Promise.race([
          (async () => {
            const [m, ins, earn, pos] = await Promise.allSettled([
              portfolioMetrics(),
              getAdvisorInsights(),
              earningsCalendar(),
              portfolioPositions(),
            ]);
            if (cancelled) return;
            if (m.status === "fulfilled") setMetrics(m.value);
            if (ins.status === "fulfilled") setInsights(ins.value?.insights || []);
            if (earn.status === "fulfilled") setEarnings(earn.value?.items || earn.value || []);

            // Compute movers from positions
            if (pos.status === "fulfilled") {
              const items = (pos.value?.items || [])
                .filter((p: any) => p.day_change_pct != null)
                .sort((a: any, b: any) => (b.day_change_pct || 0) - (a.day_change_pct || 0));
              setMovers({
                gainers: items.filter((p: any) => p.day_change_pct > 0).slice(0, 3),
                losers: items.filter((p: any) => p.day_change_pct < 0).slice(-3).reverse(),
              });
            }
            setLoadError(false);
          })(),
          timeout,
        ]);
      } catch {
        if (cancelled) return;
        if (!retried) {
          retried = true;
          setTimeout(loadData, 3000);
          return;
        }
        setLoadError(true);
      } finally {
        if (!cancelled) setLoading(false);
      }
    };

    loadData();
    return () => { cancelled = true; };
  }, []);

  const totalValue = metrics?.total_value || metrics?.totalValue || 0;
  const dayChange = metrics?.day_change || metrics?.dayChange || 0;
  const dayChangePct = metrics?.day_change_pct || metrics?.dayChangePct || 0;

  const urgentInsights = insights.filter((i: any) => i.urgency === "high" || i.urgency === "medium");
  const normalInsights = insights.filter((i: any) => i.urgency !== "high" && i.urgency !== "medium");

  const greeting = new Date().getHours() < 12 ? "morning" : new Date().getHours() < 17 ? "afternoon" : "evening";
  const timeAgo = () => {
    const mins = Math.floor((Date.now() - lastUpdated.getTime()) / 60000);
    return mins < 1 ? "Just now" : `${mins}m ago`;
  };

  if (loading) {
    return <div className="screenLoading">Loading your portfolio...</div>;
  }

  if (loadError) {
    return (
      <div className="screenLoading" style={{ textAlign: "center" }}>
        <div style={{ fontSize: "1rem", fontWeight: 600, marginBottom: 8, color: "var(--tone-warn)" }}>Unable to load portfolio data</div>
        <div style={{ fontSize: "0.85rem", color: "var(--muted)", marginBottom: 16 }}>The server took too long to respond.</div>
        <button
          onClick={() => { setLoadError(false); setLoading(true); window.location.reload(); }}
          style={{ padding: "8px 20px", borderRadius: 8, background: "var(--accent)", color: "#fff", border: "none", cursor: "pointer", fontSize: "0.85rem", fontWeight: 600 }}
        >
          Retry
        </button>
      </div>
    );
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
          <span className="todayTimestamp">Updated {timeAgo()}</span>
        </div>
      </div>

      {/* ── Quick-Access Row ───────────────────────────────────── */}
      <div className="todayQuickAccess">
        <button className="todayQuickBtn" onClick={() => onNavigate("portfolio")}>
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M22 12h-4l-3 9L9 3l-3 9H2"/></svg>
          Review portfolio
        </button>
        {onOpenContribution && (
          <button className="todayQuickBtn todayQuickBtnAccent" onClick={onOpenContribution}>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
            Put money to work
          </button>
        )}
        {onToggleCopilot && (
          <button className="todayQuickBtn" onClick={onToggleCopilot}>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>
            Ask the Analyst
          </button>
        )}
      </div>

      {/* ── Status: All Clear or Needs Attention ──────────────── */}
      {urgentInsights.length === 0 ? (
        <div className="todayCard todayCardAllClear">
          <div className="todayStatusIcon">✓</div>
          <div>
            <h3 className="todayCardTitle">Your portfolio looks fine</h3>
            <p className="todayCardDetail">
              All positions reviewed — nothing needs urgent attention. The Analyst is monitoring continuously.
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

      {/* ── Portfolio Movers ───────────────────────────────────── */}
      {(movers.gainers.length > 0 || movers.losers.length > 0) && (
        <section className="todaySection">
          <h2 className="todaySectionTitle">Today&apos;s movers</h2>
          <div className="todayMoversGrid">
            {movers.gainers.map((p: any) => (
              <div key={p.symbol} className="todayMover todayMoverUp" onClick={() => onOpenResearch(p.symbol)}>
                <span className="todayMoverSymbol">{p.symbol}</span>
                <span className="todayMoverChange positive">+{p.day_change_pct.toFixed(1)}%</span>
              </div>
            ))}
            {movers.losers.map((p: any) => (
              <div key={p.symbol} className="todayMover todayMoverDown" onClick={() => onOpenResearch(p.symbol)}>
                <span className="todayMoverSymbol">{p.symbol}</span>
                <span className="todayMoverChange negative">{p.day_change_pct.toFixed(1)}%</span>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* ── Updates ────────────────────────────────────────────── */}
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
          Dawo has analyzed your portfolio — see concentration, exposure, and opportunities.
        </p>
        <button className="todayPrimaryBtn" onClick={() => onNavigate("portfolio")}>
          See full portfolio review →
        </button>
      </div>
    </div>
  );
}
