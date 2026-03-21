"use client";

import { useEffect, useState } from "react";
import { getAdvisorInsights, ideasToday, earningsCalendar } from "@/lib/client";
import type { AnalystIdea, EarningsCalendarItem } from "@/lib/types";

type InsightItem = {
  id: number;
  type: string;
  symbol: string | null;
  headline: string;
  detail: string | null;
  action: string | null;
  urgency: string;
};

export function DailyBriefCard() {
  const [insights, setInsights] = useState<InsightItem[]>([]);
  const [ideas, setIdeas] = useState<AnalystIdea[]>([]);
  const [earnings, setEarnings] = useState<EarningsCalendarItem[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    Promise.allSettled([
      getAdvisorInsights(),
      ideasToday(5),
      earningsCalendar(),
    ]).then(([ins, id, earn]) => {
      setInsights(ins.status === "fulfilled" && Array.isArray((ins.value as any)?.insights) ? (ins.value as any).insights : []);
      setIdeas(id.status === "fulfilled" && Array.isArray((id.value as any)?.ideas) ? (id.value as any).ideas : []);
      setEarnings(earn.status === "fulfilled" && Array.isArray(earn.value) ? earn.value : []);
      setLoading(false);
    });
  }, []);

  if (loading) {
    return <div style={{ padding: 40, textAlign: "center", color: "var(--muted)" }}>Loading brief...</div>;
  }

  const hasContent = insights.length > 0 || ideas.length > 0 || earnings.length > 0;

  if (!hasContent) {
    return (
      <div style={{ padding: 40, textAlign: "center", color: "var(--muted)" }}>
        <div style={{ fontSize: "1.1rem", fontWeight: 600, marginBottom: 8 }}>No brief available</div>
        <div style={{ fontSize: "0.88rem" }}>Your daily brief will appear here once your portfolio is analyzed.</div>
      </div>
    );
  }

  // Separate portfolio pulse from holding-level insights
  const pulseInsights = insights.filter(ins => ins.type === "portfolio_pulse" || ins.type === "portfolio_all_clear");
  const holdingInsights = insights.filter(ins => ins.type !== "portfolio_pulse" && ins.type !== "portfolio_all_clear");
  const isAllClear = pulseInsights.length > 0 && pulseInsights.every(p => p.type === "portfolio_all_clear");

  return (
    <div>
      {/* Portfolio Pulse — always first */}
      {pulseInsights.length > 0 && (
        <div style={{
          background: isAllClear ? "rgba(34,197,94,0.04)" : "var(--card)",
          border: `1px solid ${isAllClear ? "rgba(34,197,94,0.25)" : "var(--border)"}`,
          borderRadius: 14,
          padding: "22px 24px",
          marginBottom: 14,
        }}>
          <div style={{ fontSize: "0.7rem", letterSpacing: "0.12em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600, marginBottom: 14 }}>Portfolio Pulse</div>
          {pulseInsights.map((ins) => (
            <div key={ins.id} style={{ padding: "8px 0" }}>
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <span style={{ fontSize: isAllClear ? "1rem" : "0.9rem" }}>
                  {isAllClear ? "✅" : "⚠️"}
                </span>
                <span style={{ fontSize: "0.92rem", fontWeight: 600, color: "var(--text)" }}>{ins.headline}</span>
              </div>
              {ins.detail && <div style={{ fontSize: "0.82rem", color: "var(--muted)", marginTop: 6, marginLeft: 26, lineHeight: 1.5 }}>{ins.detail}</div>}
            </div>
          ))}
        </div>
      )}

      {/* Holding-level alerts */}
      {holdingInsights.length > 0 && (
        <div style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 14, padding: "22px 24px", marginBottom: 14 }}>
          <div style={{ fontSize: "0.7rem", letterSpacing: "0.12em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600, marginBottom: 14 }}>Alerts</div>
          {holdingInsights.slice(0, 5).map((ins) => (
            <div key={ins.id} style={{ padding: "10px 0", borderBottom: "1px solid var(--border)" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <span style={{ fontSize: "0.88rem", fontWeight: 600, color: "var(--text)" }}>{ins.headline}</span>
                {ins.urgency === "high" && (
                  <span style={{ fontSize: "0.68rem", fontWeight: 600, color: "var(--tone-warn)", textTransform: "uppercase", letterSpacing: "0.05em" }}>urgent</span>
                )}
              </div>
              {ins.detail && <div style={{ fontSize: "0.82rem", color: "var(--muted)", marginTop: 4, lineHeight: 1.5 }}>{ins.detail}</div>}
            </div>
          ))}
        </div>
      )}

      {/* Top Ideas */}
      {ideas.length > 0 && (
        <div style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 14, padding: "22px 24px", marginBottom: 14 }}>
          <div style={{ fontSize: "0.7rem", letterSpacing: "0.12em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600, marginBottom: 14 }}>Top ideas today</div>
          {ideas.slice(0, 5).map((idea) => {
            const viewColor = idea.view === "POSITIVE" ? "var(--tone-good)" : idea.view === "NEGATIVE" ? "var(--tone-bad)" : "var(--accent)";
            return (
              <div key={idea.symbol} style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "10px 0", borderBottom: "1px solid var(--border)" }}>
                <div>
                  <div style={{ fontSize: "0.88rem", fontWeight: 600, color: "var(--text)" }}>{idea.symbol}</div>
                  {idea.summary && <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginTop: 2, maxWidth: 300, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{idea.summary}</div>}
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                  {idea.conviction != null && (
                    <span style={{ fontSize: "0.82rem", fontWeight: 600, color: "var(--muted)" }}>{idea.conviction}</span>
                  )}
                  <span style={{ fontSize: "0.72rem", fontWeight: 700, color: viewColor, textTransform: "uppercase" }}>
                    {idea.view === "POSITIVE" ? "BUY" : idea.view === "NEGATIVE" ? "SELL" : "HOLD"}
                  </span>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Upcoming Events */}
      {earnings.length > 0 ? (
        <div style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 14, padding: "22px 24px" }}>
          <div style={{ fontSize: "0.7rem", letterSpacing: "0.12em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600, marginBottom: 14 }}>Upcoming events</div>
          {earnings.slice(0, 6).map((e, i) => (
            <div key={i} style={{ display: "flex", justifyContent: "space-between", padding: "8px 0", borderBottom: i < Math.min(earnings.length, 6) - 1 ? "1px solid var(--border)" : "none" }}>
              <span style={{ fontSize: "0.84rem", fontWeight: 500, color: "var(--text)" }}>{e.symbol}</span>
              <span style={{ fontSize: "0.78rem", color: "var(--muted)" }}>{e.report_date || "TBD"}</span>
            </div>
          ))}
        </div>
      ) : ideas.length === 0 && holdingInsights.length === 0 ? null : (
        <div style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 14, padding: "22px 24px" }}>
          <div style={{ fontSize: "0.7rem", letterSpacing: "0.12em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600, marginBottom: 14 }}>Upcoming events</div>
          <div style={{ fontSize: "0.84rem", color: "var(--muted)", padding: "8px 0" }}>No upcoming events for your holdings.</div>
        </div>
      )}
    </div>
  );
}
