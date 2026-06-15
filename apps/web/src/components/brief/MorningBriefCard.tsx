"use client";

import { useEffect, useState, useRef, useCallback } from "react";
import { fetchMorningBrief, markBriefRead } from "@/lib/client";
import type {
  MorningBrief,
  AnalystNote,
  MarketSnapshot,
  ThesisHealthItem,
  ThesisHealthGated,
  CalendarEvent,
  DailyInsight,
  DailyInsightGated,
  TopMover,
} from "@/lib/types";

const ATTENTION_CAP = 4;

// Tight redesign (2026-06-14): one borderless column on the Today surface,
// led by a pulse summary line. No nested card, no streak, no price-hero.
// Color = signal only (thesis status + pulse), never decorative.

const PULSE_LABEL: Record<string, string> = {
  strong: "On track",
  steady: "Steady",
  attention: "Needs a look",
};

const PULSE_TONE: Record<string, string> = {
  strong: "var(--tone-good)",
  steady: "var(--tone-warn)",
  attention: "var(--tone-bad)",
};

const STATUS_LABEL: Record<string, string> = {
  on_track: "On track",
  watch: "Watch",
  threatened: "At risk",
  playing_out: "Playing out",
};

const STATUS_COLOR: Record<string, string> = {
  on_track: "var(--tone-good)",
  playing_out: "var(--tone-good)",
  watch: "var(--tone-warn)",
  threatened: "var(--tone-bad)",
};

// Lower = surfaces first. Problems before confirmations.
const STATUS_RANK: Record<string, number> = {
  threatened: 0, watch: 1, playing_out: 2, on_track: 3,
};

type Props = {
  onOpenSymbol?: (symbol: string) => void;
  onNavigate?: (screen: string) => void;
  portfolioValue?: number;
  portfolioDayChange?: number;
  portfolioDayChangePct?: number;
  /** Count of items in the "What changed" feed, for the summary clause. */
  updatesCount?: number;
};

const LABEL: React.CSSProperties = {
  fontSize: "0.6rem", letterSpacing: "0.1em", textTransform: "uppercase",
  color: "var(--muted)", fontWeight: 700, marginBottom: 6,
};

// The Analyst's Note — the synthesized narrative brief, rendered as authored
// prose (lede → portfolio read → single-stock notes → idea pitch → watch
// items). Leads the Today surface when present; the deterministic sections
// move below as the evidence layer. Tokens only; the only accent is on the
// "View research →" evidence affordances (matches the existing card vocab).
function AnalystNoteBlock({ note, onOpenSymbol }: { note: AnalystNote; onOpenSymbol?: (s: string) => void }) {
  const symLink: React.CSSProperties = {
    background: "none", border: "none", padding: 0, cursor: "pointer",
    fontFamily: "inherit", fontWeight: 600, color: "var(--text)", fontSize: "inherit",
  };
  const evidenceLink: React.CSSProperties = {
    background: "none", border: "none", padding: "2px 0 0", cursor: "pointer",
    fontFamily: "inherit", fontSize: "0.72rem", color: "var(--accent)",
  };
  const pitch = note.idea_pitch;
  return (
    <div>
      {note.market_take && (
        <p style={{ fontSize: "0.92rem", fontWeight: 600, color: "var(--text)", lineHeight: 1.5, margin: "0 0 10px" }}>
          {note.market_take}
        </p>
      )}
      {Array.isArray(note.market_news) && note.market_news.length > 0 && (
        <div style={{ marginBottom: 12 }}>
          <div style={LABEL}>What&apos;s moving markets</div>
          {note.market_news.map((m, i) => (
            <p key={i} style={{ fontSize: "0.84rem", color: "var(--text-2)", lineHeight: 1.5, margin: "0 0 8px" }}>
              <span style={{ fontWeight: 700, color: "var(--text)" }}>{m.headline}. </span>
              {m.analysis}
            </p>
          ))}
        </div>
      )}
      {note.portfolio_read && (
        <p style={{ fontSize: "0.84rem", color: "var(--text-2)", lineHeight: 1.55, margin: "0 0 14px" }}>
          {note.portfolio_read}
        </p>
      )}
      {Array.isArray(note.stock_notes) && note.stock_notes.length > 0 && (
        <div style={{ marginBottom: 12 }}>
          <div style={LABEL}>What stands out</div>
          {note.stock_notes.map((n, i) => (
            <div key={`${n.symbol}-${i}`} style={{ marginBottom: 8 }}>
              <p style={{ fontSize: "0.84rem", color: "var(--text-2)", lineHeight: 1.5, margin: 0 }}>
                {n.symbol && (
                  <button onClick={() => onOpenSymbol?.(n.symbol)} style={{ ...symLink, marginRight: 6 }}>{n.symbol}</button>
                )}
                <span>{n.body}</span>
              </p>
              {n.symbol && (
                <button onClick={() => onOpenSymbol?.(n.symbol)} style={evidenceLink}>View research →</button>
              )}
            </div>
          ))}
        </div>
      )}
      {pitch && pitch.body && (
        <div style={{ marginBottom: 12 }}>
          <div style={LABEL}>Worth a look</div>
          <p style={{ fontSize: "0.84rem", color: "var(--text-2)", lineHeight: 1.5, margin: 0 }}>
            {pitch.symbol && (
              <button onClick={() => onOpenSymbol?.(pitch.symbol)} style={{ ...symLink, marginRight: 6 }}>{pitch.symbol}</button>
            )}
            <span>{pitch.body}</span>
          </p>
        </div>
      )}
      {Array.isArray(note.watch_items) && note.watch_items.length > 0 && (
        <div>
          <div style={LABEL}>What I&apos;m watching</div>
          {note.watch_items.map((w, i) => (
            <p key={i} style={{ fontSize: "0.82rem", color: "var(--text-2)", lineHeight: 1.5, margin: "0 0 6px" }}>
              {w.symbol && (
                <button onClick={() => onOpenSymbol?.(w.symbol!)} style={{ ...symLink, marginRight: 6 }}>{w.symbol}</button>
              )}
              <span>{w.body}</span>
            </p>
          ))}
        </div>
      )}
    </div>
  );
}

// "The market" — a calm, analytical broad-market read paired with the
// portfolio summary: headline → index → sector rotation → notable moves →
// risk gauge → a per-user positioning line. Analytical, not a gainers casino.
const INDEX_LABEL: Record<string, string> = { SPY: "S&P 500", QQQ: "Nasdaq", DIA: "Dow" };

function MarketSnapshotBlock({ snap, onOpenSymbol, onNavigate }: {
  snap: MarketSnapshot;
  onOpenSymbol?: (s: string) => void;
  onNavigate?: (s: string) => void;
}) {
  if (!snap?.available) return null;
  const idx = snap.index || {};
  const idxSyms = Object.keys(idx);
  const rot = snap.rotation;
  const moves = snap.notable_moves || [];
  const link: React.CSSProperties = { background: "none", border: "none", padding: 0, cursor: "pointer", fontFamily: "inherit" };
  const riskBits: string[] = [];
  if (snap.regime?.regime) riskBits.push(String(snap.regime.regime).replace(/_/g, " "));
  if (snap.breadth?.pct_positive_mom_12m != null) {
    const p = snap.breadth.pct_positive_mom_12m;
    riskBits.push(p >= 60 ? "breadth broad" : p < 40 ? "breadth weak" : "breadth mixed");
  }
  if (snap.vix?.band) riskBits.push(`VIX ${snap.vix.band}`);

  return (
    <div style={{ marginTop: 12, paddingTop: 12, borderTop: "1px solid var(--border-soft, var(--border))" }}>
      <div style={LABEL}>The market</div>
      {snap.headline && (
        <div style={{ fontSize: "0.82rem", color: "var(--text)", lineHeight: 1.45, marginBottom: 6 }}>{snap.headline}</div>
      )}
      {idxSyms.length > 0 && (
        <div style={{ display: "flex", gap: 14, alignItems: "baseline", flexWrap: "wrap", marginBottom: 6 }}>
          {idxSyms.map((s) => (
            <span key={s} style={{ fontSize: "0.78rem", color: "var(--muted)" }}>
              {INDEX_LABEL[s] || s}{" "}
              <span style={{ fontWeight: 600, fontVariantNumeric: "tabular-nums", color: idx[s].change_pct >= 0 ? "var(--tone-good)" : "var(--tone-bad)" }}>
                {idx[s].change_pct >= 0 ? "+" : ""}{idx[s].change_pct.toFixed(1)}%
              </span>
            </span>
          ))}
        </div>
      )}
      {rot && ((rot.leading?.length ?? 0) > 0 || (rot.lagging?.length ?? 0) > 0) && (
        <div style={{ fontSize: "0.78rem", color: "var(--text-2)", marginBottom: 6 }}>
          {rot.leading?.length ? (
            <>Leading: <button onClick={() => onNavigate?.("opportunities")} style={{ ...link, color: "var(--text-2)", fontWeight: 600 }}>{rot.leading.slice(0, 2).join(", ")}</button></>
          ) : null}
          {rot.lagging?.length ? <span style={{ color: "var(--muted)" }}> · Lagging: {rot.lagging.slice(0, 2).join(", ")}</span> : null}
        </div>
      )}
      {moves.length > 0 && (
        <div style={{ display: "flex", gap: 10, alignItems: "baseline", flexWrap: "wrap", marginBottom: 6 }}>
          <span style={{ fontSize: "0.7rem", color: "var(--muted)" }}>Notable:</span>
          {moves.map((m) => (
            <button key={m.symbol} onClick={() => onOpenSymbol?.(m.symbol)} style={{ ...link, display: "inline-flex", gap: 4, alignItems: "baseline" }}>
              <span style={{ fontSize: "0.76rem", fontWeight: 600, color: "var(--text)" }}>{m.symbol}</span>
              <span style={{ fontSize: "0.74rem", fontWeight: 600, fontVariantNumeric: "tabular-nums", color: m.change_pct >= 0 ? "var(--tone-good)" : "var(--tone-bad)" }}>
                {m.change_pct >= 0 ? "+" : ""}{m.change_pct.toFixed(1)}%
              </span>
            </button>
          ))}
        </div>
      )}
      {riskBits.length > 0 && (
        <div style={{ fontSize: "0.74rem", color: "var(--muted)" }}>{riskBits.join(" · ")}</div>
      )}
      {snap.positioning && (
        <div style={{ fontSize: "0.78rem", color: "var(--tone-warn)", marginTop: 6 }}>{snap.positioning}</div>
      )}
    </div>
  );
}

export function MorningBriefCard({ onOpenSymbol, onNavigate, portfolioValue, portfolioDayChange, portfolioDayChangePct, updatesCount }: Props) {
  const [brief, setBrief] = useState<MorningBrief | null>(null);
  const [loading, setLoading] = useState(true);
  const [showOnTrack, setShowOnTrack] = useState(false);
  const [showAllAttn, setShowAllAttn] = useState(false);
  const markedRef = useRef(false);

  useEffect(() => {
    fetchMorningBrief().then(setBrief).catch(() => {}).finally(() => setLoading(false));
  }, []);

  const markRead = useCallback(() => {
    if (markedRef.current) return;
    markedRef.current = true;
    markBriefRead().catch(() => {});
  }, []);

  // Mark read after a short dwell (no collapse/expand anymore — the brief
  // is the always-visible lead of the Today surface).
  useEffect(() => {
    if (brief?.ok && !brief.empty && !brief.skipped) {
      const t = setTimeout(markRead, 8_000);
      return () => clearTimeout(t);
    }
  }, [brief, markRead]);

  if (loading) {
    return (
      <div style={{ padding: "4px 0 14px", animation: "pulse 1.5s ease-in-out infinite" }}>
        <div style={{ height: 14, background: "var(--card2, var(--bg-inset))", borderRadius: 6, width: "55%", marginBottom: 10 }} />
        <div style={{ height: 11, background: "var(--card2, var(--bg-inset))", borderRadius: 5, width: "38%" }} />
      </div>
    );
  }

  if (!brief?.ok || brief.empty || brief.skipped) return null;

  const { portfolio_recap: recapRaw, thesis_dashboard, calendar, daily_insight,
          suggested_action, pulse } = brief;
  const narrative = brief.narrative;
  const marketSnapshot = brief.market_snapshot;

  const recap = { ...recapRaw };
  if (portfolioValue != null) recap.total_value = portfolioValue;
  if (portfolioDayChange != null) recap.day_change = portfolioDayChange;
  if (portfolioDayChangePct != null) recap.day_change_pct = portfolioDayChangePct;

  const isThesisGated = thesis_dashboard && "gated" in thesis_dashboard;
  const isInsightGated = daily_insight && "gated" in daily_insight;

  // Rank thesis rows: problems first, on-track collapsed.
  const thesisItems: ThesisHealthItem[] =
    !isThesisGated && Array.isArray(thesis_dashboard)
      ? [...thesis_dashboard].sort((a, b) => (STATUS_RANK[a.status] ?? 9) - (STATUS_RANK[b.status] ?? 9))
      : [];
  const attention = thesisItems.filter((t) => t.status === "threatened" || t.status === "watch");
  const onTrack = thesisItems.filter((t) => t.status !== "threatened" && t.status !== "watch");

  // Pulse summary clause synthesised from the brief's own data.
  const earningsCount = (calendar || []).filter((e) => e.event_type === "earnings").length;
  const parts: string[] = [];
  if (attention.length) parts.push(`${attention.length} ${attention.length === 1 ? "thesis" : "theses"} to review`);
  if (earningsCount) parts.push(`${earningsCount} ${earningsCount === 1 ? "name reports" : "names report"} this week`);
  if (updatesCount && updatesCount > 0) parts.push(`${updatesCount} update${updatesCount === 1 ? "" : "s"}`);
  const summaryClause = parts.length ? parts.join(" · ") : "Nothing needs your attention.";

  const verdict = PULSE_LABEL[pulse] || PULSE_LABEL.steady;
  const verdictTone = PULSE_TONE[pulse] || PULSE_TONE.steady;
  const hasValue = typeof recap.total_value === "number" && recap.total_value > 0;

  const thesisRow = (item: ThesisHealthItem, first: boolean) => (
    <button
      key={item.symbol}
      onClick={() => onOpenSymbol?.(item.symbol)}
      style={{
        display: "flex", alignItems: "baseline", gap: 8, padding: "6px 0", width: "100%",
        background: "none", border: "none",
        borderTop: first ? "none" : "1px solid var(--border-soft, var(--border))",
        cursor: "pointer", textAlign: "left",
      }}
    >
      <span aria-hidden style={{ width: 6, height: 6, borderRadius: "50%", flexShrink: 0, alignSelf: "center", background: STATUS_COLOR[item.status] }} />
      <span style={{ fontWeight: 600, fontSize: "0.82rem", color: "var(--text)", width: 50, flexShrink: 0 }}>{item.symbol}</span>
      <span style={{ fontSize: "0.68rem", fontWeight: 600, color: STATUS_COLOR[item.status], width: 64, flexShrink: 0 }}>
        {STATUS_LABEL[item.status]}
      </span>
      <span style={{ fontSize: "0.78rem", color: "var(--muted)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", flex: 1, minWidth: 0 }}>
        {item.reason}
      </span>
    </button>
  );

  return (
    <div style={{ marginBottom: 14 }}>
      {/* The crisp at-a-glance summary leads; the written Analyst's Note
          follows below under a "Dawo's read" divider. */}
      {/* Snapshot: pulse verdict + (optional) top movers. Value is context, not hero. */}
      <div style={{ paddingBottom: 10, borderBottom: "1px solid var(--border-soft, var(--border))" }}>
        <div style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
          <span aria-hidden style={{ width: 8, height: 8, borderRadius: "50%", flexShrink: 0, alignSelf: "center", background: verdictTone }} />
          <span style={{ fontSize: "0.9rem", fontWeight: 700, color: "var(--text)" }}>{verdict}</span>
          <span style={{ fontSize: "0.8rem", color: "var(--text-2)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", minWidth: 0 }}>
            · {summaryClause}
          </span>
          {hasValue && (
            <span style={{ marginLeft: "auto", fontSize: "0.76rem", color: "var(--muted)", whiteSpace: "nowrap", flexShrink: 0, fontVariantNumeric: "tabular-nums" }}>
              ${recap.total_value.toLocaleString(undefined, { maximumFractionDigits: 0 })}
              {typeof recap.day_change_pct === "number" && (
                <> · {recap.day_change_pct >= 0 ? "+" : ""}{recap.day_change_pct.toFixed(1)}%</>
              )}
            </span>
          )}
        </div>
        {/* Today's movers — compact, tone-coded (the one place daily price action lives). */}
        {Array.isArray(recap.top_movers) && recap.top_movers.length > 0 && (
          <div style={{ display: "flex", alignItems: "baseline", gap: 12, marginTop: 8, flexWrap: "wrap" }}>
            <span style={{ ...LABEL, marginBottom: 0 }}>Movers</span>
            {recap.top_movers.slice(0, 4).map((m: TopMover) => (
              <button
                key={m.symbol}
                onClick={() => onOpenSymbol?.(m.symbol)}
                style={{ display: "inline-flex", alignItems: "baseline", gap: 5, background: "none", border: "none", padding: 0, cursor: "pointer", fontFamily: "inherit" }}
              >
                <span style={{ fontSize: "0.78rem", fontWeight: 600, color: "var(--text)" }}>{m.symbol}</span>
                <span style={{ fontSize: "0.76rem", fontWeight: 600, fontVariantNumeric: "tabular-nums", color: m.change_pct >= 0 ? "var(--tone-good)" : "var(--tone-bad)" }}>
                  {m.change_pct >= 0 ? "+" : ""}{m.change_pct.toFixed(1)}%
                </span>
              </button>
            ))}
          </div>
        )}
      </div>

      {/* The market — broad-market read paired with the portfolio snapshot. */}
      {marketSnapshot && (
        <MarketSnapshotBlock snap={marketSnapshot} onOpenSymbol={onOpenSymbol} onNavigate={onNavigate} />
      )}

      {/* Your theses — the trust + relevance lead; problems first, on-track collapsed. */}
      {thesis_dashboard && (
        <div style={{ marginTop: 12, position: "relative", ...(isThesisGated ? { filter: "blur(3px)", pointerEvents: "none" as const } : {}) }}>
          <div style={LABEL}>Your theses</div>
          {!isThesisGated && (
            <>
              {(showAllAttn ? attention : attention.slice(0, ATTENTION_CAP)).map((t, i) => thesisRow(t, i === 0))}
              {attention.length > ATTENTION_CAP && (
                <button
                  onClick={() => setShowAllAttn((v) => !v)}
                  style={{ padding: "5px 0 0 14px", fontSize: "0.74rem", color: "var(--muted)", background: "none", border: "none", cursor: "pointer", textAlign: "left" }}
                >
                  {showAllAttn ? "Show fewer ▴" : `+${attention.length - ATTENTION_CAP} more to review ›`}
                </button>
              )}
              {onTrack.length > 0 && (
                <>
                  <button
                    onClick={() => setShowOnTrack((v) => !v)}
                    style={{ padding: "5px 0 0 14px", fontSize: "0.74rem", color: "var(--muted)", background: "none", border: "none", cursor: "pointer", textAlign: "left" }}
                  >
                    {attention.length === 0 ? "All " : ""}{onTrack.length} {onTrack.length === 1 && attention.length > 0 ? "other" : attention.length === 0 ? (onTrack.length === 1 ? "thesis" : "theses") : "others"} on track {showOnTrack ? "▴" : "›"}
                  </button>
                  {showOnTrack && <div style={{ marginTop: 2 }}>{onTrack.map((t, i) => thesisRow(t, i === 0))}</div>}
                </>
              )}
            </>
          )}
          {isThesisGated && (
            <div style={{ padding: "10px 0", fontSize: "0.82rem", color: "var(--muted)" }}>
              {(thesis_dashboard as ThesisHealthGated).count} positions tracked
            </div>
          )}
        </div>
      )}
      {isThesisGated && (
        <div style={{ marginTop: -56, marginBottom: 8, textAlign: "center", padding: "12px" }}>
          <div style={{ fontSize: "0.8rem", fontWeight: 600, color: "var(--text)" }}>Thesis health is a Pro feature</div>
          <div style={{ fontSize: "0.74rem", color: "var(--muted)", marginTop: 2 }}>See whether each thesis is intact, under pressure, or playing out.</div>
        </div>
      )}

      {/* This week — compact inline earnings row. */}
      {calendar && calendar.length > 0 && (
        <div style={{ marginTop: 12, paddingTop: 12, borderTop: "1px solid var(--border-soft, var(--border))", display: "flex", alignItems: "baseline", gap: 8 }}>
          <span style={{ ...LABEL, marginBottom: 0, flexShrink: 0 }}>This week</span>
          <span style={{ fontSize: "0.8rem", color: "var(--muted)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", minWidth: 0 }}>
            {calendar.slice(0, 5).map((ev: CalendarEvent, i: number) => (
              <span key={`${ev.symbol}-${i}`}>
                {i > 0 && " · "}
                <button onClick={() => onOpenSymbol?.(ev.symbol)} style={{ background: "none", border: "none", padding: 0, cursor: "pointer", fontWeight: 600, color: "var(--text)", fontFamily: "inherit", fontSize: "0.8rem" }}>{ev.symbol}</button>
                {" "}{ev.date}
              </span>
            ))}
          </span>
        </div>
      )}

      {/* Your focus — one observation + the single suggested action. */}
      {(suggested_action || (daily_insight && (daily_insight as DailyInsight).headline) || isInsightGated) && (
        <div style={{ marginTop: 12, paddingTop: 12, borderTop: "1px solid var(--border-soft, var(--border))" }}>
          <div style={LABEL}>Your focus</div>
          {daily_insight && !isInsightGated && (daily_insight as DailyInsight).headline && (
            <div style={{ fontSize: "0.8rem", color: "var(--text-2)", lineHeight: 1.45, marginBottom: suggested_action ? 8 : 0 }}>
              {(daily_insight as DailyInsight).headline}
              {(daily_insight as DailyInsight).detail && (
                <span style={{ color: "var(--muted)" }}> — {(daily_insight as DailyInsight).detail}</span>
              )}
            </div>
          )}
          {isInsightGated && (
            <div style={{ fontSize: "0.78rem", color: "var(--muted)", fontStyle: "italic", marginBottom: suggested_action ? 8 : 0 }}>
              {(daily_insight as DailyInsightGated).headline} — full insight on Pro
            </div>
          )}
          {suggested_action && (
            <button
              onClick={() => {
                if (suggested_action.symbol) onOpenSymbol?.(suggested_action.symbol);
                else if (suggested_action.target_screen) onNavigate?.(suggested_action.target_screen);
              }}
              style={{
                width: "100%", display: "flex", alignItems: "center", gap: 8,
                padding: "8px 10px", borderRadius: 8,
                background: "var(--accent-bg, rgba(26,143,212,0.08))",
                border: "1px solid var(--accent-border, rgba(26,143,212,0.2))",
                cursor: "pointer", textAlign: "left",
              }}
            >
              <span aria-hidden style={{ color: "var(--accent)", fontSize: "0.9rem", lineHeight: 1 }}>→</span>
              <span style={{ fontSize: "0.8rem", color: "var(--text)", fontWeight: 500 }}>{suggested_action.reason}</span>
            </button>
          )}
        </div>
      )}

      {/* Dawo's read — the written Analyst's Note, below the at-a-glance summary. */}
      {narrative && (
        <>
          <div style={{ display: "flex", alignItems: "center", gap: 8, margin: "16px 0 12px" }}>
            <span style={{ ...LABEL, marginBottom: 0 }}>Dawo&apos;s read</span>
            <span style={{ flex: 1, height: 1, background: "var(--border-soft, var(--border))" }} />
          </div>
          <AnalystNoteBlock note={narrative} onOpenSymbol={onOpenSymbol} />
        </>
      )}
    </div>
  );
}
