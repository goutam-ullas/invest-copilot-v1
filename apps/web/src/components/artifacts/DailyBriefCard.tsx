"use client";

import { useEffect, useState } from "react";
import { getAdvisorInsights, earningsCalendar } from "@/lib/client";
import type { EarningsCalendarItem } from "@/lib/types";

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
  const [insightsGated, setInsightsGated] = useState<{ gated: boolean; count: number }>({ gated: false, count: 0 });
  const [earnings, setEarnings] = useState<EarningsCalendarItem[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    Promise.allSettled([
      getAdvisorInsights(),
      earningsCalendar(),
    ]).then(([ins, earn]) => {
      const insVal = ins.status === "fulfilled" ? (ins.value as any) : null;
      setInsights(insVal && Array.isArray(insVal.insights) ? insVal.insights : []);
      if (insVal?.gated) setInsightsGated({ gated: true, count: insVal.count ?? 0 });
      setEarnings(earn.status === "fulfilled" && Array.isArray(earn.value) ? earn.value : []);
      setLoading(false);
    });
  }, []);

  if (loading) {
    return <div style={{ padding: 40, textAlign: "center", color: "var(--muted)" }}>Loading pulse...</div>;
  }

  // Separate portfolio pulse from holding-level / market context insights
  const pulseInsights = insights.filter(ins => ins.type === "portfolio_pulse" || ins.type === "portfolio_all_clear");
  const eventInsights = insights.filter(ins =>
    ins.type !== "portfolio_pulse" && ins.type !== "portfolio_all_clear" && ins.type !== "market_context"
  );
  const marketInsights = insights.filter(ins => ins.type === "market_context");

  const hasContent = insights.length > 0 || earnings.length > 0;
  const isAllClear = pulseInsights.length > 0 && pulseInsights.every(p => p.type === "portfolio_all_clear");

  // Default state: reassuring, not empty
  if (!hasContent) {
    return (
      <div style={{
        background: "rgba(34,197,94,0.04)",
        border: "1px solid rgba(34,197,94,0.25)",
        borderRadius: 14,
        padding: "32px 24px",
        textAlign: "center",
      }}>
        <div style={{ fontSize: "1.2rem", marginBottom: 8 }}>✅</div>
        <div style={{ fontSize: "1rem", fontWeight: 600, color: "var(--text)", marginBottom: 6 }}>Your portfolio looks stable</div>
        <div style={{ fontSize: "0.85rem", color: "var(--muted)", lineHeight: 1.5 }}>
          Nothing needs attention today. Your daily pulse will surface alerts when something matters.
        </div>
      </div>
    );
  }

  return (
    <div>
      {/* Layer 1: Portfolio Status — always first */}
      <div style={{
        background: isAllClear ? "rgba(34,197,94,0.04)" : "var(--card)",
        border: `1px solid ${isAllClear ? "rgba(34,197,94,0.25)" : "var(--border)"}`,
        borderRadius: 14,
        padding: "22px 24px",
        marginBottom: 14,
      }}>
        <div style={{ fontSize: "0.7rem", letterSpacing: "0.12em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600, marginBottom: 14 }}>Portfolio Status</div>
        {pulseInsights.length > 0 ? pulseInsights.map((ins) => (
          <div key={ins.id} style={{ padding: "8px 0" }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <span style={{ fontSize: isAllClear ? "1rem" : "0.9rem" }}>
                {isAllClear ? "✅" : "⚠️"}
              </span>
              <span style={{ fontSize: "0.92rem", fontWeight: 600, color: "var(--text)" }}>{ins.headline}</span>
            </div>
            {ins.detail && <div style={{ fontSize: "0.82rem", color: "var(--muted)", marginTop: 6, marginLeft: 26, lineHeight: 1.5 }}>{ins.detail}</div>}
          </div>
        )) : (
          <div style={{ display: "flex", alignItems: "center", gap: 8, padding: "8px 0" }}>
            <span style={{ fontSize: "1rem" }}>✅</span>
            <span style={{ fontSize: "0.92rem", fontWeight: 600, color: "var(--text)" }}>Your portfolio looks stable. Nothing needs attention today.</span>
          </div>
        )}
      </div>

      {/* Layer 2: Portfolio Events — threshold-triggered, for holdings */}
      {eventInsights.length > 0 && (
        <div style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 14, padding: "22px 24px", marginBottom: 14 }}>
          <div style={{ fontSize: "0.7rem", letterSpacing: "0.12em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600, marginBottom: 14 }}>Portfolio Events</div>
          {eventInsights.slice(0, 5).map((ins) => (
            <div key={ins.id} style={{ padding: "10px 0", borderBottom: "1px solid var(--border)" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <span style={{ fontSize: "0.88rem", fontWeight: 600, color: "var(--text)" }}>{ins.headline}</span>
                {ins.urgency === "high" && (
                  <span style={{ fontSize: "0.68rem", fontWeight: 600, color: "var(--tone-warn)", textTransform: "uppercase", letterSpacing: "0.05em" }}>urgent</span>
                )}
              </div>
              {ins.detail && <div style={{ fontSize: "0.82rem", color: "var(--muted)", marginTop: 4, lineHeight: 1.5 }}>{ins.detail}</div>}
              {ins.action && <div style={{ fontSize: "0.8rem", color: "var(--accent)", marginTop: 4 }}>{ins.action}</div>}
            </div>
          ))}
        </div>
      )}

      {/* Layer 3: Market Context That Matters — portfolio-relevant only */}
      {marketInsights.length > 0 && (
        <div style={{ background: "rgba(10,132,255,0.03)", border: "1px solid rgba(10,132,255,0.12)", borderRadius: 14, padding: "22px 24px", marginBottom: 14 }}>
          <div style={{ fontSize: "0.7rem", letterSpacing: "0.12em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600, marginBottom: 14 }}>Market Context</div>
          {marketInsights.slice(0, 2).map((ins) => (
            <div key={ins.id} style={{ padding: "10px 0", borderBottom: "1px solid rgba(10,132,255,0.08)" }}>
              <div style={{ fontSize: "0.88rem", fontWeight: 600, color: "var(--text)" }}>{ins.headline}</div>
              {ins.detail && <div style={{ fontSize: "0.82rem", color: "var(--muted)", marginTop: 4, lineHeight: 1.5 }}>{ins.detail}</div>}
              {ins.action && <div style={{ fontSize: "0.8rem", color: "var(--accent)", marginTop: 4 }}>{ins.action}</div>}
            </div>
          ))}
        </div>
      )}

      {/* Gated insights CTA for Starter */}
      {insightsGated.gated && insightsGated.count > insights.length && (
        <div style={{
          textAlign: "center",
          padding: "14px 20px",
          marginBottom: 14,
          background: "rgba(106,198,142,0.06)",
          border: "1px dashed rgba(106,198,142,0.25)",
          borderRadius: 10,
        }}>
          <span style={{ fontSize: "0.84rem", fontWeight: 600, color: "#6ac68e" }}>
            +{insightsGated.count - insights.length} more alert{insightsGated.count - insights.length !== 1 ? "s" : ""} today
          </span>
          <span style={{ fontSize: "0.8rem", color: "var(--muted)", marginLeft: 8 }}>
            — <a href="/pricing" style={{ color: "#6ac68e", textDecoration: "underline" }}>upgrade to Pro</a>
          </span>
        </div>
      )}

      {/* Upcoming Events — earnings for held stocks */}
      {earnings.length > 0 && (
        <div style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 14, padding: "22px 24px" }}>
          <div style={{ fontSize: "0.7rem", letterSpacing: "0.12em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600, marginBottom: 14 }}>Upcoming Earnings</div>
          {earnings.slice(0, 6).map((e, i) => (
            <div key={i} style={{ display: "flex", justifyContent: "space-between", padding: "8px 0", borderBottom: i < Math.min(earnings.length, 6) - 1 ? "1px solid var(--border)" : "none" }}>
              <span style={{ fontSize: "0.84rem", fontWeight: 500, color: "var(--text)" }}>{e.symbol}</span>
              <span style={{ fontSize: "0.78rem", color: "var(--muted)" }}>{e.report_date || "TBD"}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
