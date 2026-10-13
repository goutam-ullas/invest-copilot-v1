"use client";

import { useEffect, useState, useRef, useCallback } from "react";
import { fetchMorningBrief, markBriefRead } from "@/lib/client";
import { Card } from "@/components/ds/Card";
import type {
  MorningBrief,
  AnalystNote,
  MarketSnapshot,
  ThesisHealthItem,
  ThesisHealthGated,
  CalendarEvent,
  TopMover,
} from "@/lib/types";

// Today IA (2026-06-15): one home per facet. Hero + metrics → side-by-side
// Market | Portfolio cards (structured facts) → Dawo's analysis (prose).
// Numbers live in the hero/cards, interpretation in the note, events in the
// "What changed" list (UpdatesScreen). Color = signal only, never decorative.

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

// Lower = more urgent (sorts at-risk theses threatened-first).
const STATUS_RANK: Record<string, number> = { threatened: 0, watch: 1, playing_out: 2, on_track: 3 };

type Props = {
  onOpenSymbol?: (symbol: string) => void;
  onNavigate?: (screen: string) => void;
  portfolioValue?: number;
  portfolioDayChange?: number;
  portfolioDayChangePct?: number;
  /** Count of items in the "What changed" feed, for the hero fallback clause. */
  updatesCount?: number;
};

const LABEL: React.CSSProperties = {
  fontSize: "0.6rem", letterSpacing: "0.1em", textTransform: "uppercase",
  color: "var(--muted)", fontWeight: 700, marginBottom: 8,
};

const symLink: React.CSSProperties = {
  background: "none", border: "none", padding: 0, cursor: "pointer", fontFamily: "inherit",
};

const pct = (n: number) => `${n >= 0 ? "+" : ""}${n.toFixed(1)}%`;
const tone = (n: number) => (n >= 0 ? "var(--tone-good)" : "var(--tone-bad)");
const _DAY_SHORT = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const _lastTradingDayLabel = (isoDate?: string) => {
  if (!isoDate) return "Last close";
  const d = new Date(isoDate + "T12:00:00");
  const name = _DAY_SHORT[d.getDay()] || "Fri";
  return `Last close · ${name} ${d.getMonth() + 1}/${d.getDate()}`;
};

// ── Tier 1: a single metric tile ─────────────────────────────────────────
// Mirrors the StatGrid tile shape (label → .rd-num value), but keeps the
// signal color + the vs-S&P "sub" line that StatGrid doesn't model — so the
// number adopts the redesign face flag-on, byte-identical flag-off.
function Metric({ label, value, color, sub }: { label: string; value: string; color?: string; sub?: string }) {
  return (
    <div style={{ background: "var(--card2, var(--bg-inset))", borderRadius: 8, padding: "8px 12px" }}>
      <div style={{ fontSize: "0.68rem", color: "var(--muted)" }}>{label}</div>
      <div className="rd-num" style={{ fontSize: "1.05rem", fontWeight: 600, color: color || "var(--text)", fontVariantNumeric: "tabular-nums" }}>{value}</div>
      {sub && <div className="rd-num" style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 2, fontVariantNumeric: "tabular-nums" }}>{sub}</div>}
    </div>
  );
}

// ── Tier 3: the Analyst's Note (prose interpretation) ────────────────────
function AnalystNoteBlock({ note, onOpenSymbol }: { note: AnalystNote; onOpenSymbol?: (s: string) => void }) {
  const sym: React.CSSProperties = { ...symLink, fontWeight: 600, color: "var(--text)", fontSize: "inherit" };
  const evidence: React.CSSProperties = { ...symLink, padding: "2px 0 0", fontSize: "0.72rem", color: "var(--accent)" };
  const pitch = note.idea_pitch;
  return (
    <div>
      {note.market_take && (
        <p style={{ fontSize: "0.92rem", fontWeight: 600, color: "var(--text)", lineHeight: 1.5, margin: "0 0 10px" }}>{note.market_take}</p>
      )}
      {Array.isArray(note.market_news) && note.market_news.length > 0 && (
        <div style={{ marginBottom: 12 }}>
          <div className="rd-sechead" style={LABEL}>What&apos;s moving markets</div>
          {note.market_news.map((m, i) => (
            <p key={i} style={{ fontSize: "0.84rem", color: "var(--text-2)", lineHeight: 1.5, margin: "0 0 8px" }}>
              <span style={{ fontWeight: 700, color: "var(--text)" }}>{m.headline}. </span>{m.analysis}
            </p>
          ))}
        </div>
      )}
      {note.portfolio_read && (
        <p style={{ fontSize: "0.84rem", color: "var(--text-2)", lineHeight: 1.55, margin: "0 0 14px" }}>{note.portfolio_read}</p>
      )}
      {Array.isArray(note.stock_notes) && note.stock_notes.length > 0 && (
        <div style={{ marginBottom: 12 }}>
          <div className="rd-sechead" style={LABEL}>What stands out</div>
          {note.stock_notes.map((n, i) => (
            <div key={`${n.symbol}-${i}`} style={{ marginBottom: 8 }}>
              <p style={{ fontSize: "0.84rem", color: "var(--text-2)", lineHeight: 1.5, margin: 0 }}>
                {n.symbol && <button onClick={() => onOpenSymbol?.(n.symbol)} style={{ ...sym, marginRight: 6 }}>{n.symbol}</button>}
                <span>{n.body}</span>
              </p>
              {n.symbol && <button onClick={() => onOpenSymbol?.(n.symbol)} style={evidence}>View research →</button>}
            </div>
          ))}
        </div>
      )}
      {pitch && pitch.body && (
        <div style={{ marginBottom: 12 }}>
          <div className="rd-sechead" style={LABEL}>Worth a look</div>
          <p style={{ fontSize: "0.84rem", color: "var(--text-2)", lineHeight: 1.5, margin: 0 }}>
            {pitch.symbol && <button onClick={() => onOpenSymbol?.(pitch.symbol)} style={{ ...sym, marginRight: 6 }}>{pitch.symbol}</button>}
            <span>{pitch.body}</span>
          </p>
        </div>
      )}
      {Array.isArray(note.watch_items) && note.watch_items.length > 0 && (
        <div>
          <div className="rd-sechead" style={LABEL}>What I&apos;m watching</div>
          {note.watch_items.map((w, i) => (
            <p key={i} style={{ fontSize: "0.82rem", color: "var(--text-2)", lineHeight: 1.5, margin: "0 0 6px" }}>
              {w.symbol && <button onClick={() => onOpenSymbol?.(w.symbol!)} style={{ ...sym, marginRight: 6 }}>{w.symbol}</button>}
              <span>{w.body}</span>
            </p>
          ))}
        </div>
      )}
    </div>
  );
}

// ── Tier 2a: the Market card (broad-market facts only) ───────────────────
const INDEX_LABEL: Record<string, string> = { SPY: "S&P 500", QQQ: "Nasdaq", DIA: "Dow" };

function MarketCard({ snap, onOpenSymbol, onNavigate }: {
  snap: MarketSnapshot; onOpenSymbol?: (s: string) => void; onNavigate?: (s: string) => void;
}) {
  if (!snap?.available) return null;
  const idx = snap.index || {};
  const idxSyms = Object.keys(idx);
  const rot = snap.rotation;
  const moves = snap.notable_moves || [];
  const riskBits: string[] = [];
  if (snap.regime?.regime) riskBits.push(String(snap.regime.regime).replace(/_/g, " "));
  if (snap.breadth?.pct_positive_mom_12m != null) {
    const p = snap.breadth.pct_positive_mom_12m;
    riskBits.push(p >= 60 ? "breadth broad" : p < 40 ? "breadth weak" : "breadth mixed");
  }
  if (snap.vix?.band) riskBits.push(`VIX ${snap.vix.band}`);

  return (
    <Card gap={0}>
      <div className="rd-sechead" style={LABEL}>The market</div>
      {idxSyms.length > 0 && (
        <div style={{ display: "flex", gap: 14, alignItems: "baseline", flexWrap: "wrap", marginBottom: 8 }}>
          {idxSyms.map((s) => (
            <span key={s} style={{ fontSize: "0.8rem", color: "var(--text-2)" }}>
              {INDEX_LABEL[s] || s}{" "}
              <span className="rd-num" style={{ fontWeight: 600, fontVariantNumeric: "tabular-nums", color: tone(idx[s].change_pct) }}>{pct(idx[s].change_pct)}</span>
            </span>
          ))}
        </div>
      )}
      {rot && ((rot.leading?.length ?? 0) > 0 || (rot.lagging?.length ?? 0) > 0) && (
        <div style={{ fontSize: "0.78rem", color: "var(--text-2)", marginBottom: 8, lineHeight: 1.5 }}>
          {rot.leading?.length ? (
            <>Leading: <button onClick={() => onNavigate?.("opportunities")} style={{ ...symLink, color: "var(--text-2)", fontWeight: 600 }}>{rot.leading.slice(0, 2).join(", ")}</button></>
          ) : null}
          {rot.lagging?.length ? <span style={{ color: "var(--muted)" }}>{rot.leading?.length ? <br /> : null}Lagging: {rot.lagging.slice(0, 2).join(", ")}</span> : null}
        </div>
      )}
      {moves.length > 0 && (
        <div style={{ display: "flex", gap: 10, alignItems: "baseline", flexWrap: "wrap", marginBottom: 8 }}>
          <span style={{ fontSize: "0.7rem", color: "var(--muted)" }}>Notable:</span>
          {moves.map((m) => (
            <button key={m.symbol} onClick={() => onOpenSymbol?.(m.symbol)} style={{ ...symLink, display: "inline-flex", gap: 4, alignItems: "baseline" }}>
              <span style={{ fontSize: "0.76rem", fontWeight: 600, color: "var(--text)" }}>{m.symbol}</span>
              <span className="rd-num" style={{ fontSize: "0.74rem", fontWeight: 600, fontVariantNumeric: "tabular-nums", color: tone(m.change_pct) }}>{pct(m.change_pct)}</span>
            </button>
          ))}
        </div>
      )}
      {riskBits.length > 0 && <div style={{ fontSize: "0.74rem", color: "var(--muted)" }}>{riskBits.join(" · ")}</div>}
    </Card>
  );
}

// ── Tier 2b: the Portfolio card (your facts) ─────────────────────────────
function PortfolioCard({ recap, thesisDashboard, isGated, calendar, positioning, onOpenSymbol, useWtd }: {
  recap: MorningBrief["portfolio_recap"];
  thesisDashboard: MorningBrief["thesis_dashboard"];
  isGated: boolean;
  calendar: CalendarEvent[];
  positioning?: string;
  onOpenSymbol?: (s: string) => void;
  useWtd?: boolean;
}) {
  const movers = (recap?.top_movers || []).slice(0, 4);
  const atRisk: ThesisHealthItem[] = !isGated && Array.isArray(thesisDashboard)
    ? [...thesisDashboard]
        .filter((t) => t.status === "threatened" || t.status === "watch")
        .sort((a, b) => (STATUS_RANK[a.status] ?? 9) - (STATUS_RANK[b.status] ?? 9))
    : [];
  const total = !isGated && Array.isArray(thesisDashboard) ? thesisDashboard.length : 0;
  const onTrackCount = total - atRisk.length;
  const cal = (calendar || []).slice(0, 4);

  return (
    <Card gap={0}>
      <div className="rd-sechead" style={LABEL}>Your portfolio</div>

      {movers.length > 0 && (
        <div style={{ display: "flex", gap: 10, alignItems: "baseline", flexWrap: "wrap", marginBottom: 8 }}>
          <span style={{ fontSize: "0.7rem", color: "var(--muted)" }}>Movers:</span>
          {movers.map((m: TopMover) => {
            const mPct = useWtd && m.wtd_change_pct != null ? m.wtd_change_pct : m.change_pct;
            return (
              <button key={m.symbol} onClick={() => onOpenSymbol?.(m.symbol)} style={{ ...symLink, display: "inline-flex", gap: 4, alignItems: "baseline" }}>
                <span style={{ fontSize: "0.76rem", fontWeight: 600, color: "var(--text)" }}>{m.symbol}</span>
                <span className="rd-num" style={{ fontSize: "0.74rem", fontWeight: 600, fontVariantNumeric: "tabular-nums", color: tone(mPct) }}>{pct(mPct)}</span>
              </button>
            );
          })}
        </div>
      )}

      <div style={{ fontSize: "0.78rem", color: "var(--text-2)", marginBottom: 8 }}>
        <span style={{ color: "var(--muted)" }}>Theses: </span>
        {isGated ? (
          <span>{(thesisDashboard as ThesisHealthGated).count} tracked · <span style={{ color: "var(--muted)" }}>on Pro</span></span>
        ) : atRisk.length > 0 ? (
          <>
            {atRisk.slice(0, 3).map((t, i) => (
              <span key={t.symbol}>
                {i > 0 && ", "}
                <button onClick={() => onOpenSymbol?.(t.symbol)} style={{ ...symLink, fontWeight: 600, color: "var(--tone-bad)", fontSize: "0.78rem" }}>{t.symbol}</button>
              </span>
            ))}
            <span style={{ color: "var(--tone-bad)" }}> at risk</span>
            {onTrackCount > 0 && <span style={{ color: "var(--muted)" }}> · {onTrackCount} on track</span>}
          </>
        ) : total > 0 ? (
          <span style={{ color: "var(--tone-good)" }}>all {total} on track</span>
        ) : (
          <span style={{ color: "var(--muted)" }}>no thesis data</span>
        )}
      </div>

      {cal.length > 0 && (
        <div style={{ fontSize: "0.78rem", color: "var(--text-2)", marginBottom: positioning ? 8 : 0 }}>
          <span style={{ color: "var(--muted)" }}>This week: </span>
          {cal.map((ev, i) => (
            <span key={`${ev.symbol}-${i}`}>
              {i > 0 && " · "}
              <button onClick={() => onOpenSymbol?.(ev.symbol)} style={{ ...symLink, fontWeight: 600, color: "var(--text)", fontSize: "0.78rem" }}>{ev.symbol}</button>
              {" "}{ev.date}
            </span>
          ))}
        </div>
      )}

      {positioning && (
        <div style={{ fontSize: "0.76rem", color: "var(--tone-warn)", background: "var(--tone-warn-bg, transparent)", borderRadius: 6, padding: "5px 8px", marginTop: 2 }}>{positioning}</div>
      )}
    </Card>
  );
}

export function MorningBriefCard({ onOpenSymbol, onNavigate, portfolioValue, portfolioDayChange, portfolioDayChangePct, updatesCount }: Props) {
  const [brief, setBrief] = useState<MorningBrief | null>(null);
  const [loading, setLoading] = useState(true);
  const markedRef = useRef(false);

  useEffect(() => {
    let alive = true;
    let fetchedUtcDay = "";
    const utcDay = () => new Date().toISOString().slice(0, 10);
    const load = () => {
      fetchedUtcDay = utcDay();
      fetchMorningBrief()
        .then((next) => { if (alive) setBrief(next); })
        .catch(() => {})
        .finally(() => { if (alive) setLoading(false); });
    };
    const refreshIfNeeded = () => {
      if (document.visibilityState === "visible" && fetchedUtcDay !== utcDay()) load();
    };
    load();
    const interval = window.setInterval(refreshIfNeeded, 60_000);
    window.addEventListener("focus", refreshIfNeeded);
    window.addEventListener("dawo:data-refresh", load);
    document.addEventListener("visibilitychange", refreshIfNeeded);
    return () => {
      alive = false;
      window.clearInterval(interval);
      window.removeEventListener("focus", refreshIfNeeded);
      window.removeEventListener("dawo:data-refresh", load);
      document.removeEventListener("visibilitychange", refreshIfNeeded);
    };
  }, []);

  const markRead = useCallback(() => {
    if (markedRef.current) return;
    markedRef.current = true;
    markBriefRead().catch(() => {});
  }, []);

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

  const narrative = brief.narrative;
  const marketSnapshot = brief.market_snapshot;

  // No-holdings: a market-only Today — the market read + Dawo's market note + a
  // connect CTA. (Ideas render below, fetched independently by UpdatesScreen.)
  if (brief.market_only) {
    const marketHeadline = (narrative?.headline || marketSnapshot?.headline || "Here's the market today").trim();
    return (
      <div style={{ marginBottom: 14 }}>
        <div style={{ marginBottom: 14 }}>
          <div className="rd-display" style={{ fontSize: "1rem", fontWeight: 600, color: "var(--text)", lineHeight: 1.4 }}>{marketHeadline}</div>
          <div style={{ fontSize: "0.8rem", color: "var(--muted)", marginTop: 4 }}>Daily market facts with a weekly perspective — your portfolio view unlocks when you add holdings.</div>
        </div>
        {marketSnapshot && (
          <div style={{ marginBottom: 16 }}><MarketCard snap={marketSnapshot} onOpenSymbol={onOpenSymbol} onNavigate={onNavigate} /></div>
        )}
        {narrative && (
          <div style={{ marginBottom: 16 }}>
            <div className="rd-sechead" style={LABEL}>Dawo&apos;s weekly perspective</div>
            <AnalystNoteBlock note={narrative} onOpenSymbol={onOpenSymbol} />
          </div>
        )}
        <button
          onClick={() => onNavigate?.("portfolio")}
          style={{ display: "block", width: "100%", textAlign: "left", cursor: "pointer", padding: "12px 14px", borderRadius: 10, border: "1px solid var(--accent-border)", background: "var(--accent-bg)", color: "var(--text)", fontFamily: "inherit" }}
        >
          <strong style={{ color: "var(--accent)", fontSize: "0.88rem" }}>Connect your portfolio →</strong>
          <div style={{ color: "var(--muted)", marginTop: 2, fontSize: "0.8rem" }}>Import or link your holdings for daily facts and a weekly portfolio perspective.</div>
        </button>
      </div>
    );
  }

  const { portfolio_recap: recapRaw, thesis_dashboard, calendar, pulse } = brief;

  const recap = { ...recapRaw };
  if (portfolioValue != null) recap.total_value = portfolioValue;
  if (portfolioDayChange != null) recap.day_change = portfolioDayChange;
  if (portfolioDayChangePct != null) recap.day_change_pct = portfolioDayChangePct;

  const isThesisGated = !!(thesis_dashboard && "gated" in thesis_dashboard);

  // Hero fallback clause (used when the Analyst's Note headline is absent).
  const atRiskCount = !isThesisGated && Array.isArray(thesis_dashboard)
    ? thesis_dashboard.filter((t) => t.status === "threatened" || t.status === "watch").length : 0;
  const earningsCount = (calendar || []).filter((e) => e.event_type === "earnings").length;
  const parts: string[] = [];
  if (atRiskCount) parts.push(`${atRiskCount} ${atRiskCount === 1 ? "thesis" : "theses"} to review`);
  if (earningsCount) parts.push(`${earningsCount} ${earningsCount === 1 ? "name reports" : "names report"} this week`);
  if (updatesCount && updatesCount > 0) parts.push(`${updatesCount} update${updatesCount === 1 ? "" : "s"}`);
  const summaryClause = parts.length ? parts.join(" · ") : "Nothing needs your attention today.";

  const heroLine = (narrative?.headline || "").trim() || summaryClause;
  const verdict = PULSE_LABEL[pulse] || PULSE_LABEL.steady;
  const verdictTone = PULSE_TONE[pulse] || PULSE_TONE.steady;

  const dayPct = typeof recap.day_change_pct === "number" ? recap.day_change_pct : null;
  const spyPct = typeof recap.spy_change_pct === "number" ? recap.spy_change_pct : null;
  const hasValue = typeof recap.total_value === "number" && recap.total_value > 0;

  // Market-context-aware labeling. The two-tile [week + day] template is the
  // default whenever a meaningful week exists — open hours, after-close, weekend,
  // mid-week — so the layout is consistent across the day. Only the genuine
  // 1-session-this-week case (period_type "last_day", e.g. Tue pre-open after a
  // lone Mon session) falls back to the single-day [day · vs S&P] layout, where
  // the week would just duplicate that one day.
  const mctx = recap.market_context as { is_market_open?: boolean; period_label?: string; period_type?: string; last_trading_date?: string } | undefined;
  const showWtd = typeof recap.wtd_change_pct === "number" && mctx != null && mctx.period_type !== "last_day";
  const wtdPct = typeof recap.wtd_change_pct === "number" ? recap.wtd_change_pct : null;
  const spyWtdPct = typeof recap.spy_wtd_change_pct === "number" ? recap.spy_wtd_change_pct : null;
  // Day-metric label: today's LIVE move when the market is open, otherwise the
  // last close ("Last close · Thu 6/18"). Week-metric label: "This week", except
  // the Monday-pre-open / holiday case where the completed prior week is "Last week".
  const dayLabel = mctx && !mctx.is_market_open ? _lastTradingDayLabel(mctx.last_trading_date) : "Today";
  const weekLabel = mctx?.period_type === "week" ? (mctx?.period_label || "This week") : "This week";
  const dayRelPct = dayPct != null && spyPct != null ? dayPct - spyPct : null;
  const wtdRelPct = wtdPct != null && spyWtdPct != null ? wtdPct - spyWtdPct : null;
  const factsAsOf = brief.facts_as_of || mctx?.last_trading_date || null;
  const factsLabel = factsAsOf
    ? new Date(`${factsAsOf}T00:00:00Z`).toLocaleDateString(undefined, { month: "short", day: "numeric", timeZone: "UTC" })
    : null;
  const freshnessTitle = [
    brief.generated_at ? `Facts generated ${brief.generated_at}` : null,
    narrative?.generated_at ? `Perspective generated ${narrative.generated_at}` : null,
  ].filter(Boolean).join(" · ");

  return (
    <div style={{ marginBottom: 14 }}>
      {/* Tier 1 — hero + metrics */}
      <div style={{ marginBottom: 16 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 7, marginBottom: 6 }}>
          <span aria-hidden style={{ width: 8, height: 8, borderRadius: "50%", flexShrink: 0, background: verdictTone }} />
          <span style={{ fontSize: "0.68rem", fontWeight: 700, letterSpacing: "0.08em", textTransform: "uppercase", color: verdictTone }}>{verdict}</span>
          {mctx && !mctx.is_market_open && (
            <span style={{ fontSize: "0.62rem", fontWeight: 600, color: "var(--muted)", background: "var(--surface, var(--card2))", padding: "2px 7px", borderRadius: 4, marginLeft: "auto" }}>Markets closed</span>
          )}
        </div>
        <div className="rd-display" style={{ fontSize: "1rem", fontWeight: 600, color: "var(--text)", lineHeight: 1.4 }}>{heroLine}</div>
        <div title={freshnessTitle || undefined} style={{ fontSize: "0.7rem", color: "var(--muted)", marginTop: 5 }}>
          {factsLabel ? `Facts through ${factsLabel}` : "Facts update daily"} · Weekly perspective
        </div>
        {(hasValue || dayPct != null) && (
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(106px, 1fr))", gap: 10, marginTop: 12 }}>
            {hasValue && (() => {
              // The $ sub pairs with the primary figure: today's $ while open,
              // the week's $ while closed-weekly, bare $ in the closed 1-day case.
              const valueUsesWeek = showWtd && mctx?.is_market_open === false;
              const changeAmt = valueUsesWeek ? (recap.wtd_change ?? recap.day_change) : recap.day_change;
              const periodWord = valueUsesWeek ? weekLabel.toLowerCase() : (mctx && mctx.is_market_open === false ? "" : "today");
              const changeSub = typeof changeAmt === "number" && changeAmt !== 0
                ? `${changeAmt >= 0 ? "+" : "-"}$${Math.abs(changeAmt).toLocaleString(undefined, { maximumFractionDigits: 0 })}${periodWord ? ` ${periodWord}` : ""}`
                : undefined;
              return <Metric label="Portfolio" value={`$${recap.total_value.toLocaleString(undefined, { maximumFractionDigits: 0 })}`} sub={changeSub} />;
            })()}
            {/* Consistent 3-tile structure in every market state:
                [Portfolio] · [This week] · [day], where the day tile relabels
                "Today" (live, while the market is open) ↔ "Last close · …"
                (closed). Previously the 1-session-this-week / no-week case fell
                back to a [day · vs S&P] pair, which changed the layout and
                dropped "This week"; we now always render [This week][day] so
                Today reads identically open or closed. Each tile keeps its
                vs-S&P relative sub. */}
            {wtdPct != null && (
              <Metric label={weekLabel} value={pct(wtdPct)} color={tone(wtdPct)} sub={wtdRelPct != null ? `vs S&P 500 ${pct(wtdRelPct)}` : undefined} />
            )}
            {dayPct != null && (
              <Metric label={dayLabel} value={pct(dayPct)} color={tone(dayPct)} sub={dayRelPct != null ? `vs S&P 500 ${pct(dayRelPct)}` : undefined} />
            )}
          </div>
        )}
      </div>

      {/* Tier 2 — side-by-side Market | Portfolio cards (stack on narrow) */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: 12, marginBottom: 18 }}>
        {marketSnapshot && <MarketCard snap={marketSnapshot} onOpenSymbol={onOpenSymbol} onNavigate={onNavigate} />}
        <PortfolioCard
          recap={recap}
          thesisDashboard={thesis_dashboard}
          isGated={isThesisGated}
          calendar={calendar}
          positioning={marketSnapshot?.positioning}
          onOpenSymbol={onOpenSymbol}
          useWtd={showWtd}
        />
      </div>
      {isThesisGated && (
        <div style={{ fontSize: "0.74rem", color: "var(--muted)", marginTop: -8, marginBottom: 16 }}>
          Thesis health is a Pro feature — see whether each thesis is intact, under pressure, or playing out.
        </div>
      )}

      {/* Tier 3 — Dawo's weekly perspective (prose) */}
      {narrative && (
        <div>
          <div className="rd-sechead" style={LABEL}>Dawo&apos;s weekly perspective</div>
          <AnalystNoteBlock note={narrative} onOpenSymbol={onOpenSymbol} />
        </div>
      )}
    </div>
  );
}
