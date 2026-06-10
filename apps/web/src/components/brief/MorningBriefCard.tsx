"use client";

import { useEffect, useState, useRef, useCallback } from "react";
import { fetchMorningBrief, markBriefRead } from "@/lib/client";
import type {
  MorningBrief,
  ThesisHealthItem,
  ThesisHealthGated,
  TopMover,
  CalendarEvent,
  DailyInsight,
  DailyInsightGated,
  SuggestedAction,
  BriefStreak,
} from "@/lib/types";

const PULSE_EMOJI: Record<string, string> = {
  strong: "\u{1F7E2}",   // 🟢
  steady: "\u{1F7E1}",   // 🟡
  attention: "\u{1F534}", // 🔴
};

const PULSE_LABEL: Record<string, string> = {
  strong: "Strong",
  steady: "Steady",
  attention: "Attention",
};

const STATUS_EMOJI: Record<string, string> = {
  on_track: "✅",     // ✅
  watch: "⚠️",  // ⚠️
  threatened: "\u{1F534}", // 🔴
  playing_out: "\u{1F3AF}", // 🎯
};

const STATUS_LABEL: Record<string, string> = {
  on_track: "On Track",
  watch: "Watch",
  threatened: "Threatened",
  playing_out: "Playing Out",
};

const STATUS_COLOR: Record<string, string> = {
  on_track: "var(--tone-good)",
  playing_out: "var(--tone-good)",
  watch: "var(--tone-warn)",
  threatened: "var(--tone-bad)",
};

type Props = {
  onOpenSymbol?: (symbol: string) => void;
  onNavigate?: (screen: string) => void;
  portfolioValue?: number;
  portfolioDayChange?: number;
  portfolioDayChangePct?: number;
};

export function MorningBriefCard({ onOpenSymbol, onNavigate, portfolioValue, portfolioDayChange, portfolioDayChangePct }: Props) {
  const [brief, setBrief] = useState<MorningBrief | null>(null);
  const [loading, setLoading] = useState(true);
  const [expanded, setExpanded] = useState(false);
  const [markedRead, setMarkedRead] = useState(false);
  const readTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    fetchMorningBrief()
      .then((data) => {
        setBrief(data);
        if (data?.ok && !data.empty && !data.skipped) {
          setExpanded(true);
        }
      })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  const handleMarkRead = useCallback(() => {
    if (markedRead) return;
    setMarkedRead(true);
    markBriefRead().then((res) => {
      if (res?.ok && res.streak && brief) {
        setBrief({ ...brief, streak: res.streak });
      }
    }).catch(() => {});
  }, [markedRead, brief]);

  // Auto-mark read after 10s of being expanded
  useEffect(() => {
    if (expanded && !markedRead && brief?.ok && !brief.empty) {
      readTimerRef.current = setTimeout(handleMarkRead, 10_000);
      return () => {
        if (readTimerRef.current) clearTimeout(readTimerRef.current);
      };
    }
  }, [expanded, markedRead, brief, handleMarkRead]);

  if (loading) {
    return (
      <div style={{
        background: "var(--card)", border: "1px solid var(--border)",
        borderRadius: 14, padding: "24px", marginBottom: 16,
        animation: "pulse 1.5s ease-in-out infinite",
      }}>
        <div style={{ height: 16, background: "var(--surface)", borderRadius: 8, width: "60%", marginBottom: 12 }} />
        <div style={{ height: 12, background: "var(--surface)", borderRadius: 6, width: "40%" }} />
      </div>
    );
  }

  if (!brief?.ok || brief.empty || brief.skipped) {
    return null;
  }

  const { portfolio_recap: recapRaw, thesis_dashboard, calendar, daily_insight,
          suggested_action, pulse, streak } = brief;

  const recap = { ...recapRaw };
  if (portfolioValue != null) recap.total_value = portfolioValue;
  if (portfolioDayChange != null) recap.day_change = portfolioDayChange;
  if (portfolioDayChangePct != null) recap.day_change_pct = portfolioDayChangePct;

  const isThesisDashboardGated = thesis_dashboard && "gated" in thesis_dashboard;
  const isInsightGated = daily_insight && "gated" in daily_insight;

  // Collapsed state
  if (!expanded) {
    return (
      <button
        className="morningBriefCard"
        onClick={() => setExpanded(true)}
        style={{
          width: "100%", display: "flex", alignItems: "center", gap: 12,
          background: "var(--card)", border: "1px solid var(--border)",
          borderRadius: 14, padding: "16px 20px", marginBottom: 16,
          cursor: "pointer", textAlign: "left",
          transition: "border-color 0.15s",
        }}
        onMouseEnter={(e) => (e.currentTarget.style.borderColor = "var(--border-strong)")}
        onMouseLeave={(e) => (e.currentTarget.style.borderColor = "var(--border)")}
      >
        <span style={{ fontSize: "1.1rem" }}>{PULSE_EMOJI[pulse] || PULSE_EMOJI.steady}</span>
        <span style={{ fontSize: "0.88rem", fontWeight: 600, color: "var(--text)", flex: 1 }}>
          Morning Brief
        </span>
        {streak.current > 0 && (
          <span style={{ fontSize: "0.75rem", color: "var(--muted)" }}>
            Day {streak.current}
          </span>
        )}
        <span style={{
          fontSize: "0.85rem", fontWeight: 600,
          color: recap.day_change >= 0 ? "var(--tone-good)" : "var(--tone-bad)",
        }}>
          {recap.day_change >= 0 ? "+" : ""}{recap.day_change_pct.toFixed(2)}%
        </span>
        <span style={{ fontSize: "0.75rem", color: "var(--muted)" }}>
          ▾
        </span>
      </button>
    );
  }

  return (
    <div className="morningBriefCard" style={{
      background: "var(--card)", border: "1px solid var(--border)",
      borderRadius: 14, marginBottom: 16, overflow: "hidden",
    }}>
      {/* Header */}
      <button
        onClick={() => { setExpanded(false); handleMarkRead(); }}
        style={{
          width: "100%", display: "flex", alignItems: "center", gap: 10,
          padding: "16px 20px 12px", background: "none", border: "none",
          cursor: "pointer", textAlign: "left",
        }}
      >
        <span style={{ fontSize: "1.1rem" }}>☀️</span>
        <span style={{ fontSize: "0.92rem", fontWeight: 700, color: "var(--text)", flex: 1 }}>
          Morning Brief
        </span>
        {streak.current > 0 && (
          <span style={{ fontSize: "0.75rem", color: "var(--muted)", fontWeight: 500 }}>
            Day {streak.current}
          </span>
        )}
        <span style={{
          fontSize: "0.75rem", fontWeight: 600, padding: "2px 8px",
          borderRadius: 10, background: pulse === "strong"
            ? "var(--tone-good-bg)" : pulse === "attention"
            ? "var(--tone-bad-bg)" : "var(--tone-warn-bg)",
          color: STATUS_COLOR[pulse === "strong" ? "on_track" : pulse === "attention" ? "threatened" : "watch"],
        }}>
          {PULSE_EMOJI[pulse]} {PULSE_LABEL[pulse]}
        </span>
        <span style={{ fontSize: "0.75rem", color: "var(--muted)" }}>▴</span>
      </button>

      <div style={{ padding: "0 20px 20px" }}>
        {/* Section 1: Portfolio Recap */}
        <div style={{ marginBottom: 18 }}>
          <div style={{ display: "flex", alignItems: "baseline", gap: 12, marginBottom: 8 }}>
            <span style={{ fontSize: "1.25rem", fontWeight: 700, color: "var(--text)" }}>
              ${recap.total_value.toLocaleString(undefined, { maximumFractionDigits: 0 })}
            </span>
            <span style={{
              fontSize: "0.88rem", fontWeight: 600,
              color: recap.day_change >= 0 ? "var(--tone-good)" : "var(--tone-bad)",
            }}>
              {recap.day_change >= 0 ? "+" : ""}${Math.abs(recap.day_change).toLocaleString(undefined, { maximumFractionDigits: 0 })}
              {" "}/ {recap.day_change >= 0 ? "+" : ""}{recap.day_change_pct.toFixed(2)}%
            </span>
          </div>
          <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginBottom: 10 }}>
            vs SPY {recap.spy_change_pct >= 0 ? "+" : ""}{recap.spy_change_pct.toFixed(2)}%
            {recap.day_change_pct > recap.spy_change_pct ? " · outperforming" : recap.day_change_pct < recap.spy_change_pct ? " · underperforming" : " · matching"}
          </div>

          {/* Top Movers */}
          {recap.top_movers.length > 0 && (
            <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
              {recap.top_movers.slice(0, 3).map((m: TopMover) => (
                <button
                  key={m.symbol}
                  onClick={() => onOpenSymbol?.(m.symbol)}
                  style={{
                    display: "flex", alignItems: "center", gap: 6,
                    padding: "6px 10px", borderRadius: 8,
                    background: "var(--surface)", border: "1px solid var(--border)",
                    cursor: "pointer", fontSize: "0.8rem",
                  }}
                >
                  <span style={{ fontWeight: 600, color: "var(--text)" }}>{m.symbol}</span>
                  <span style={{
                    fontWeight: 600,
                    color: m.change_pct >= 0 ? "var(--tone-good)" : "var(--tone-bad)",
                  }}>
                    {m.change_pct >= 0 ? "+" : ""}{m.change_pct.toFixed(1)}%
                  </span>
                </button>
              ))}
            </div>
          )}
        </div>

        {/* Section 2: Thesis Dashboard */}
        {thesis_dashboard && (
          <div style={{
            marginBottom: 18, position: "relative",
            ...(isThesisDashboardGated ? { filter: "blur(3px)", pointerEvents: "none" as const } : {}),
          }}>
            <div style={{
              fontSize: "0.7rem", letterSpacing: "0.12em", textTransform: "uppercase",
              color: "var(--muted)", fontWeight: 600, marginBottom: 10,
            }}>
              Thesis Dashboard
            </div>

            {!isThesisDashboardGated && Array.isArray(thesis_dashboard) && thesis_dashboard.map((item: ThesisHealthItem) => (
              <button
                key={item.symbol}
                onClick={() => onOpenSymbol?.(item.symbol)}
                style={{
                  display: "flex", alignItems: "flex-start", gap: 10,
                  padding: "10px 0", width: "100%",
                  borderBottom: "1px solid var(--border-soft, var(--border))",
                  background: "none", border: "none", borderBottomStyle: "solid",
                  borderBottomWidth: 1, borderBottomColor: "var(--border)",
                  cursor: "pointer", textAlign: "left",
                }}
              >
                <span style={{ fontSize: "0.95rem", flexShrink: 0, marginTop: 1 }}>
                  {STATUS_EMOJI[item.status]}
                </span>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 3 }}>
                    <span style={{ fontWeight: 700, fontSize: "0.85rem", color: "var(--text)" }}>
                      {item.symbol}
                    </span>
                    <span style={{
                      fontSize: "0.72rem", fontWeight: 600, color: STATUS_COLOR[item.status],
                    }}>
                      {STATUS_LABEL[item.status]}
                    </span>
                    {item.conviction_delta !== 0 && (
                      <span style={{
                        fontSize: "0.7rem", color: "var(--muted)",
                      }}>
                        Conv: {item.conviction_delta > 0 ? "+" : ""}{item.conviction_delta}
                      </span>
                    )}
                  </div>
                  <div style={{ fontSize: "0.8rem", color: "var(--muted)", lineHeight: 1.4 }}>
                    {item.reason}
                  </div>
                </div>
              </button>
            ))}

            {isThesisDashboardGated && (
              <div style={{ padding: "16px 0", textAlign: "center" }}>
                <div style={{ fontSize: "0.85rem", color: "var(--muted)" }}>
                  {(thesis_dashboard as ThesisHealthGated).count} positions tracked
                </div>
              </div>
            )}
          </div>
        )}

        {/* Gated overlay for thesis */}
        {isThesisDashboardGated && (
          <div style={{
            position: "relative", marginTop: -80, marginBottom: 18,
            textAlign: "center", padding: "16px",
          }}>
            <div style={{
              fontSize: "0.82rem", fontWeight: 600, color: "var(--text)",
              marginBottom: 4,
            }}>
              Thesis Dashboard is a Pro feature
            </div>
            <div style={{ fontSize: "0.75rem", color: "var(--muted)" }}>
              See whether each investment thesis is intact, under pressure, or playing out.
            </div>
          </div>
        )}

        {/* Section 3: Calendar */}
        {calendar.length > 0 && (
          <div style={{ marginBottom: 18 }}>
            <div style={{
              fontSize: "0.7rem", letterSpacing: "0.12em", textTransform: "uppercase",
              color: "var(--muted)", fontWeight: 600, marginBottom: 10,
            }}>
              This Week
            </div>
            {calendar.slice(0, 4).map((ev: CalendarEvent, i: number) => (
              <div key={`${ev.symbol}-${i}`} style={{
                display: "flex", alignItems: "center", gap: 8,
                padding: "6px 0", fontSize: "0.82rem",
              }}>
                <span>{ev.event_type === "earnings" ? "📅" : "⏱️"}</span>
                <span style={{ color: "var(--text)", fontWeight: 500 }}>{ev.symbol}</span>
                <span style={{ color: "var(--muted)", flex: 1 }}>{ev.detail}</span>
                <span style={{ color: "var(--muted)", fontSize: "0.75rem" }}>{ev.date}</span>
              </div>
            ))}
          </div>
        )}

        {/* Section 4: Daily Insight */}
        {daily_insight && (daily_insight as DailyInsight).headline && (
          <div style={{
            marginBottom: 18, padding: "14px 16px",
            background: "var(--surface)", borderRadius: 10,
            border: "1px solid var(--border)",
          }}>
            <div style={{
              fontSize: "0.7rem", letterSpacing: "0.12em", textTransform: "uppercase",
              color: "var(--muted)", fontWeight: 600, marginBottom: 8,
            }}>
              Daily Insight
            </div>
            <div style={{ fontSize: "0.88rem", fontWeight: 600, color: "var(--text)", marginBottom: 4 }}>
              {isInsightGated
                ? (daily_insight as DailyInsightGated).headline
                : (daily_insight as DailyInsight).headline}
            </div>
            {!isInsightGated && (daily_insight as DailyInsight).detail && (
              <div style={{ fontSize: "0.8rem", color: "var(--muted)", lineHeight: 1.5 }}>
                {(daily_insight as DailyInsight).detail}
              </div>
            )}
            {isInsightGated && (
              <div style={{ fontSize: "0.75rem", color: "var(--muted)", fontStyle: "italic" }}>
                Full insight available on Pro
              </div>
            )}
          </div>
        )}

        {/* Section 5: Suggested Action */}
        {suggested_action && (
          <button
            onClick={() => {
              if (suggested_action.symbol) {
                onOpenSymbol?.(suggested_action.symbol);
              } else if (suggested_action.target_screen) {
                onNavigate?.(suggested_action.target_screen);
              }
            }}
            style={{
              width: "100%", display: "flex", alignItems: "center", gap: 10,
              padding: "12px 16px", borderRadius: 10,
              background: "var(--accent-bg, rgba(26,143,212,0.08))",
              border: "1px solid var(--accent-border, rgba(26,143,212,0.2))",
              cursor: "pointer", textAlign: "left",
            }}
          >
            <span style={{ fontSize: "0.88rem" }}>→</span>
            <span style={{ fontSize: "0.82rem", color: "var(--text)", fontWeight: 500 }}>
              {suggested_action.reason}
            </span>
          </button>
        )}
      </div>
    </div>
  );
}
