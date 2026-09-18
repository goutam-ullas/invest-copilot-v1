/**
 * Today — the native daily-brief surface (Mobile Phase 2).
 *
 * Mirrors the web's 4-tier Today surface (UpdatesScreen + MorningBriefCard) as a
 * single scrollable column (mobile has no side panel):
 *   1. Header (Today + date)
 *   2. Hero — pulse + Dawo's headline + 3 metrics (value / today % / vs S&P)
 *   3. Market card + Portfolio card
 *   4. Dawo's analysis (the Analyst's Note)
 *   5. Research worth a look (reused OpportunityCard)
 *   6. What changed (insights feed — needs-attention lead + category buckets)
 *
 * All data comes from @dawo/core; all color from useTheme() tokens (no hex).
 * Deferred to a later phase (see scope spec): dwell read-tracking, reactions,
 * per-type insight icons, swipe-to-dismiss, streaks.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import {
  ScrollView, RefreshControl, View, Pressable, Text, StyleSheet, Linking,
} from "react-native";
import { useQuery } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import {
  getMorningBrief, getInsightsFeed, opportunities, markBriefRead, actOnInsight,
  type MorningBrief, type AnalystNote, type MarketSnapshot, type InsightFeedItem,
  type ThesisHealthGated, type UnifiedOpportunity,
} from "@dawo/core";
import { space, radius, fontSize, type ThemeTokens } from "@dawo/tokens";
import { Screen, Section, Card, Txt, Pill, Button, SkeletonCard, EmptyState, useTheme } from "../../ui";
import { OpportunityCard } from "../../components/OpportunityCard";
import { haptic } from "../../lib/haptic";

/* ── constants (ported from web UpdatesScreen / MorningBriefCard) ─────── */
const PULSE_LABEL: Record<string, string> = { strong: "On track", steady: "Steady", attention: "Needs a look" };
const _SHORT_DAY = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const STATUS_RANK: Record<string, number> = { threatened: 0, watch: 1, playing_out: 2, on_track: 3 };
const INDEX_LABEL: Record<string, string> = { SPY: "S&P 500", QQQ: "Nasdaq", DIA: "Dow" };
const CHANNEL_PRIORITY = ["highest_upside", "portfolio_fit", "contrarian", "goal_alignment"];

const CATEGORY_ORDER = ["thesis", "earnings", "filings", "price", "portfolio"] as const;
const CATEGORY_LABELS: Record<string, string> = {
  thesis: "Thesis & quality", earnings: "Earnings & analyst", filings: "Filings & events",
  price: "Price & market", portfolio: "Portfolio & goals",
};
const CATEGORY_DEFAULT_OPEN: Record<string, boolean> = {
  thesis: true, earnings: true, filings: true, price: false, portfolio: false,
};
const TYPE_CATEGORY: Record<string, string> = {
  forensic_flag: "thesis", view_change: "thesis", conviction_change: "thesis",
  thesis_updated: "thesis", variant_perception_changed: "thesis", target_change: "thesis",
  earnings_beat_miss: "earnings", earnings_upcoming: "earnings", rating_change: "earnings",
  consensus_shifted: "earnings", estimate_revision: "earnings",
  filing_dropped: "filings", material_event: "filings", catalyst_window: "filings",
  insider_transaction: "filings", splits_corp_action: "filings",
  big_price_move: "price", fifty_two_week_extreme: "price", sector_move: "price",
  macro_regime_change: "price", market_context: "price", news_sentiment: "price",
  short_interest_change: "price",
  portfolio_milestone: "portfolio", concentration_drift: "portfolio", goal_behind: "portfolio",
  goal_on_track: "portfolio", goal_milestone_hit: "portfolio", action_reminder: "portfolio",
};
const categoryFor = (type: string) => TYPE_CATEGORY[type] ?? "price";
const isHigh = (u?: string) => ["high", "act_now"].includes((u || "").toLowerCase());

const DOW = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/* ── helpers ──────────────────────────────────────────────────────────── */
const pct = (n: number) => `${n >= 0 ? "+" : ""}${n.toFixed(1)}%`;
const toneFor = (t: ThemeTokens, n: number) => (n >= 0 ? t.toneGood : t.toneBad);
const pulseTone = (t: ThemeTokens, p?: string) =>
  p === "strong" ? t.toneGood : p === "attention" ? t.toneBad : t.toneWarn;
const fmtUsd = (n: number) =>
  "$" + Math.round(n).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ",");

function relTime(iso?: string | null): string {
  if (!iso) return "";
  const norm = /Z$|[+]\d\d:?\d\d$|[-]\d\d:\d\d$/.test(iso) ? iso : iso + "Z";
  const then = new Date(norm).getTime();
  if (Number.isNaN(then)) return "";
  const m = Math.floor((Date.now() - then) / 60000);
  if (m < 1) return "now";
  if (m < 60) return `${m}m`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h`;
  return `${Math.floor(h / 24)}d`;
}

/** Channel-diverse Ideas picker — ported from web UpdatesScreen. */
function pickIdeas(all: UnifiedOpportunity[]): UnifiedOpportunity[] {
  const positive = all.filter((o) => !o.held && (o.view ?? "").toUpperCase() === "POSITIVE");
  if (!positive.length) return [];
  const byScore = [...positive].sort((a, b) => (b.opportunity_score ?? 0) - (a.opportunity_score ?? 0));
  const topByChannel = new Map<string, UnifiedOpportunity>();
  for (const o of byScore) if (o.channel && !topByChannel.has(o.channel)) topByChannel.set(o.channel, o);
  const picked: UnifiedOpportunity[] = [];
  const seen = new Set<string>();
  const add = (o?: UnifiedOpportunity) => {
    if (o && !seen.has(o.symbol) && picked.length < 5) { seen.add(o.symbol); picked.push(o); }
  };
  add(byScore[0]);
  for (const ch of [...CHANNEL_PRIORITY, ...topByChannel.keys()]) add(topByChannel.get(ch));
  for (const o of byScore) add(o);
  return picked;
}

/* ── tiny inline primitives ───────────────────────────────────────────── */
/** Inline tappable ticker (raw Text so it flows inside a paragraph). */
function Tkr({ t, s, onPress, tone }: { t: ThemeTokens; s: string; onPress: (x: string) => void; tone?: string }) {
  return <Text onPress={() => onPress(s)} style={{ color: tone ?? t.accentText, fontWeight: "700" }}>{s}</Text>;
}
function Label({ children }: { children: React.ReactNode }) {
  return (
    <Txt variant="caption" tone="muted" weight="700" style={{ textTransform: "uppercase", letterSpacing: 0.6, marginBottom: 6 }}>
      {children}
    </Txt>
  );
}
function SubLabel({ children }: { children: React.ReactNode }) {
  return (
    <Txt variant="caption" tone="muted" weight="700" style={{ textTransform: "uppercase", letterSpacing: 0.5 }}>
      {children}
    </Txt>
  );
}

/* ── screen ───────────────────────────────────────────────────────────── */
export default function TodayScreen() {
  const t = useTheme();
  const router = useRouter();

  const openSymbol = (sym?: string | null) => { if (sym) { haptic.light(); router.push(`/symbol/${sym}`); } };
  const openChatAsk = (ask: string, symbol?: string | null) =>
    router.push(`/chat?ask=${encodeURIComponent(ask)}${symbol ? `&symbol=${symbol}` : ""}`);

  const briefQ = useQuery({ queryKey: ["brief", "morning"], queryFn: () => getMorningBrief() });
  const feedQ = useQuery({ queryKey: ["insights", "feed", 7, 50], queryFn: () => getInsightsFeed(7, 50) });
  const ideasQ = useQuery({ queryKey: ["opportunities", "today", 10], queryFn: () => opportunities(10) });

  // Fire-and-forget brief-read once the brief lands (streaks are off in prod).
  const readFired = useRef(false);
  useEffect(() => {
    const b = briefQ.data;
    if (!readFired.current && b?.ok && !b.empty && !b.skipped) {
      readFired.current = true;
      markBriefRead().catch(() => {});
    }
  }, [briefQ.data]);

  const [expandedCats, setExpandedCats] = useState<Record<string, boolean>>(CATEGORY_DEFAULT_OPEN);
  const [showAllNeeds, setShowAllNeeds] = useState(false);
  const toggleCat = (c: string) => setExpandedCats((p) => ({ ...p, [c]: !p[c] }));

  const brief = briefQ.data;
  const feedItems = feedQ.data?.items ?? [];
  const ideas = ideasQ.data?.opportunities ?? [];

  const refreshing = briefQ.isFetching || feedQ.isFetching || ideasQ.isFetching;
  const onRefresh = () => { briefQ.refetch(); feedQ.refetch(); ideasQ.refetch(); };

  const briefEmpty = brief?.empty === true;
  const briefUsable = !!brief && brief.ok && !brief.empty && !brief.skipped;
  const snap = brief?.market_snapshot;

  const today = new Date();
  const dateStr = `${DOW[today.getDay()]}, ${MON[today.getMonth()]} ${today.getDate()}`;

  return (
    <Screen edges={[]}>
      <ScrollView
        contentContainerStyle={{ padding: space.lg, gap: space.md, paddingBottom: space.xxl }}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} tintColor={t.accent} />}
      >
        {/* Date — the "Today" title + bell now live in the top bar */}
        <Txt variant="caption" tone="muted">{dateStr}</Txt>

        {/* 2–4. Brief tiers */}
        {briefQ.isLoading ? (
          <SkeletonCard lines={5} />
        ) : briefEmpty ? (
          <EmptyState
            icon="☀"
            title="Nothing on your book yet"
            subtitle="Import or connect a portfolio to get your morning brief"
            actionLabel="Go to Portfolio"
            onAction={() => router.push("/portfolio")}
          />
        ) : brief?.market_only ? (
          <>
            {snap && snap.available ? (
              <MarketCard t={t} snap={snap} onOpenSymbol={openSymbol} onNavigate={() => router.push("/market")} />
            ) : null}
            {brief.narrative ? (
              <AnalystNoteSection t={t} note={brief.narrative} onOpenSymbol={openSymbol} />
            ) : null}
            <Card>
              <Pressable onPress={() => router.push("/portfolio")}>
                <Txt weight="700" tone="accent">Connect your portfolio →</Txt>
                <Txt variant="small" tone="muted" style={{ marginTop: 4 }}>
                  Import or link your holdings to get your own daily brief — thesis health, your movers, and what changed.
                </Txt>
              </Pressable>
            </Card>
          </>
        ) : briefUsable ? (
          <>
            <Hero t={t} brief={brief} updatesCount={feedItems.length} />
            {snap && snap.available ? (
              <MarketCard t={t} snap={snap} onOpenSymbol={openSymbol} onNavigate={() => router.push("/market")} />
            ) : null}
            <PortfolioCard t={t} brief={brief} onOpenSymbol={openSymbol} />
            {brief.narrative ? (
              <AnalystNoteSection t={t} note={brief.narrative} onOpenSymbol={openSymbol} />
            ) : null}
          </>
        ) : briefQ.isError ? (
          <Card><Txt tone="muted" variant="small">Couldn't load your brief — pull to refresh.</Txt></Card>
        ) : null}

        {/* 5. Research */}
        <IdeasStrip
          ideas={ideas}
          loading={ideasQ.isLoading}
          error={ideasQ.isError}
          onSeeAll={() => router.push("/opportunities")}
        />

        {/* 6. What changed */}
        <WhatChangedFeed
          t={t}
          items={feedItems}
          loading={feedQ.isLoading}
          error={feedQ.isError}
          gated={feedQ.data?.gated}
          expandedCats={expandedCats}
          toggleCat={toggleCat}
          showAllNeeds={showAllNeeds}
          setShowAllNeeds={setShowAllNeeds}
          onOpenSymbol={openSymbol}
          openChatAsk={openChatAsk}
        />
      </ScrollView>
    </Screen>
  );
}

/* ── Tier 1 — Hero ────────────────────────────────────────────────────── */
function Hero({ t, brief, updatesCount }: { t: ThemeTokens; brief: MorningBrief; updatesCount: number }) {
  const pulse = brief.pulse ?? "steady";
  const recap = brief.portfolio_recap ?? {};
  const dash = brief.thesis_dashboard;
  const atRisk = Array.isArray(dash)
    ? dash.filter((d) => d.status === "threatened" || d.status === "watch").length
    : 0;
  const earnings = (brief.calendar ?? []).filter((e) => (e.event_type ?? "") === "earnings").length;

  const summaryClause = useMemo(() => {
    const parts: string[] = [];
    if (atRisk > 0) parts.push(`${atRisk} ${atRisk === 1 ? "thesis" : "theses"} to review`);
    if (earnings > 0) parts.push(`${earnings} ${earnings === 1 ? "name reports" : "names report"} this week`);
    if (updatesCount > 0) parts.push(`${updatesCount} update${updatesCount === 1 ? "" : "s"}`);
    return parts.length ? parts.join(" · ") : "Nothing needs your attention today.";
  }, [atRisk, earnings, updatesCount]);

  const headline = (brief.narrative?.headline ?? "").trim() || summaryClause;
  const dot = pulseTone(t, pulse);

  const value = recap.total_value;
  const dayPct = recap.day_change_pct;
  const spyPct = recap.spy_change_pct;
  const wtdPct = recap.wtd_change_pct;
  const dayRel = typeof dayPct === "number" && typeof spyPct === "number" ? dayPct - spyPct : null;

  // Market-status-aware labelling. The two-tile [week + day] template is the
  // default whenever a meaningful week exists (open hours, after-close, weekend,
  // mid-week): the day metric is today's LIVE move when open and the last close
  // when closed. Only the genuine 1-session-this-week case (period_type
  // "last_day") falls back to a single day + vs-S&P.
  const mctx = recap.market_context;
  const closed = mctx?.is_market_open === false;
  const showWtd = typeof wtdPct === "number" && mctx != null && mctx.period_type !== "last_day";
  const weekLabel = mctx?.period_type === "week" ? (mctx?.period_label ?? "This week") : "This week";
  let dayLabel = "Today";
  if (closed) {
    const iso = mctx?.last_trading_date;
    const d = iso ? new Date(iso + "T12:00:00") : null;
    dayLabel = d ? `${_SHORT_DAY[d.getDay()] ?? "Last"} close` : "Last close";
  }

  return (
    <View style={{ gap: 10 }}>
      <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
        <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: dot }} />
        <Txt variant="caption" weight="700" style={{ color: dot, textTransform: "uppercase", letterSpacing: 0.6 }}>
          {PULSE_LABEL[pulse] ?? "Steady"}
        </Txt>
        {closed ? (
          <Txt variant="caption" weight="600" style={{ color: t.muted, marginLeft: "auto" }}>Markets closed</Txt>
        ) : null}
      </View>
      <Txt variant="body" weight="700">{headline}</Txt>
      <View style={{ flexDirection: "row", gap: space.sm }}>
        {typeof value === "number" && value > 0 ? <Metric t={t} label="Portfolio" value={fmtUsd(value)} /> : null}
        {showWtd && typeof wtdPct === "number" ? (
          <>
            <Metric t={t} label={weekLabel} value={pct(wtdPct)} color={toneFor(t, wtdPct)} />
            {typeof dayPct === "number" ? <Metric t={t} label={dayLabel} value={pct(dayPct)} color={toneFor(t, dayPct)} /> : null}
          </>
        ) : (
          <>
            {typeof dayPct === "number" ? <Metric t={t} label={dayLabel} value={pct(dayPct)} color={toneFor(t, dayPct)} /> : null}
            {dayRel !== null ? <Metric t={t} label="vs S&P 500" value={pct(dayRel)} color={toneFor(t, dayRel)} /> : null}
          </>
        )}
      </View>
    </View>
  );
}

function Metric({ t, label, value, color }: { t: ThemeTokens; label: string; value: string; color?: string }) {
  return (
    <View
      style={{
        flex: 1, backgroundColor: t.card, borderColor: t.border,
        borderWidth: StyleSheet.hairlineWidth, borderRadius: radius.md,
        paddingVertical: 8, paddingHorizontal: 10,
      }}
    >
      <Txt variant="caption" tone="muted">{label}</Txt>
      <Txt variant="subtitle" weight="700" style={{ color: color ?? t.text, fontVariant: ["tabular-nums"] }}>{value}</Txt>
    </View>
  );
}

/* ── Tier 2a — Market ─────────────────────────────────────────────────── */
function MarketCard({
  t, snap, onOpenSymbol, onNavigate,
}: { t: ThemeTokens; snap: MarketSnapshot; onOpenSymbol: (s?: string | null) => void; onNavigate: () => void }) {
  const idx = snap.index ?? {};
  const idxKeys = Object.keys(idx);
  const rot = snap.rotation;
  const moves = (snap.notable_moves ?? []).slice(0, 5);

  const riskBits: string[] = [];
  if (snap.regime?.regime) riskBits.push(String(snap.regime.regime).replace(/_/g, " "));
  const bp = snap.breadth?.pct_positive_mom_12m;
  if (typeof bp === "number") riskBits.push(bp >= 60 ? "breadth broad" : bp < 40 ? "breadth weak" : "breadth mixed");
  if (snap.vix?.band) riskBits.push(`VIX ${snap.vix.band}`);

  const hasRot = !!rot && ((rot.leading?.length ?? 0) > 0 || (rot.lagging?.length ?? 0) > 0);

  return (
    <Card>
      <Label>The market</Label>
      {snap.headline ? <Txt variant="small" weight="700" style={{ marginBottom: 6 }}>{snap.headline}</Txt> : null}
      {idxKeys.length ? (
        <Txt variant="caption" tone="muted" style={{ marginBottom: 6 }}>
          {idxKeys.map((k, i) => (
            <Text key={k}>
              {(INDEX_LABEL[k] ?? k) + " "}
              <Text style={{ color: toneFor(t, idx[k].change_pct), fontWeight: "700" }}>{pct(idx[k].change_pct)}</Text>
              {i < idxKeys.length - 1 ? "    " : ""}
            </Text>
          ))}
        </Txt>
      ) : null}
      {hasRot ? (
        <View style={{ marginBottom: 6 }}>
          {rot!.leading?.length ? (
            <Pressable onPress={onNavigate}>
              <Txt variant="caption" tone="muted">
                Leading: <Text style={{ color: t.accentText, fontWeight: "700" }}>{rot!.leading.slice(0, 2).join(", ")}</Text>
              </Txt>
            </Pressable>
          ) : null}
          {rot!.lagging?.length ? (
            <Txt variant="caption" tone="muted">Lagging: {rot!.lagging.slice(0, 2).join(", ")}</Txt>
          ) : null}
        </View>
      ) : null}
      {moves.length ? (
        <Txt variant="caption" tone="muted" style={{ marginBottom: 6 }}>
          Notable: {moves.map((mv, i) => (
            <Text key={mv.symbol}>
              <Tkr t={t} s={mv.symbol} onPress={onOpenSymbol} />
              <Text style={{ color: toneFor(t, mv.change_pct), fontWeight: "700" }}>{" " + pct(mv.change_pct)}</Text>
              {i < moves.length - 1 ? "    " : ""}
            </Text>
          ))}
        </Txt>
      ) : null}
      {riskBits.length ? <Txt variant="caption" tone="muted">{riskBits.join(" · ")}</Txt> : null}
    </Card>
  );
}

/* ── Tier 2b — Portfolio ──────────────────────────────────────────────── */
function PortfolioCard({ t, brief, onOpenSymbol }: { t: ThemeTokens; brief: MorningBrief; onOpenSymbol: (s?: string | null) => void }) {
  const recap = brief.portfolio_recap ?? {};
  const movers = (recap.top_movers ?? []).slice(0, 4);
  const dash = brief.thesis_dashboard;
  const gated = !!dash && !Array.isArray(dash);
  const cal = (brief.calendar ?? []).slice(0, 4);
  const positioning = brief.market_snapshot?.positioning;

  let thesisNode: React.ReactNode = null;
  if (gated) {
    const g = dash as ThesisHealthGated;
    thesisNode = (
      <Txt variant="caption" tone="muted">
        {g.count} {g.count === 1 ? "thesis" : "theses"} tracked · <Text style={{ color: t.accentText, fontWeight: "700" }}>on Pro</Text>
      </Txt>
    );
  } else if (Array.isArray(dash) && dash.length) {
    const sorted = [...dash].sort((a, b) => (STATUS_RANK[a.status] ?? 9) - (STATUS_RANK[b.status] ?? 9));
    const atRisk = sorted.filter((d) => d.status === "threatened" || d.status === "watch");
    const onTrack = sorted.length - atRisk.length;
    const shown = Math.min(3, atRisk.length);
    if (atRisk.length) {
      thesisNode = (
        <Txt variant="caption" tone="muted">
          {atRisk.slice(0, 3).map((d, i) => (
            <Text key={d.symbol}>
              <Tkr t={t} s={d.symbol} onPress={onOpenSymbol} tone={t.toneBad} />
              {i < shown - 1 ? ", " : ""}
            </Text>
          ))}
          {" at risk"}{onTrack > 0 ? ` · ${onTrack} on track` : ""}
        </Txt>
      );
    } else {
      thesisNode = <Txt variant="caption" tone="good">All {sorted.length} {sorted.length === 1 ? "thesis" : "theses"} on track</Txt>;
    }
  }

  return (
    <Card>
      <Label>Your portfolio</Label>
      {movers.length ? (
        <Txt variant="caption" tone="muted" style={{ marginBottom: 6 }}>
          Movers: {movers.map((mv, i) => (
            <Text key={mv.symbol}>
              <Tkr t={t} s={mv.symbol} onPress={onOpenSymbol} />
              <Text style={{ color: toneFor(t, mv.change_pct), fontWeight: "700" }}>{" " + pct(mv.change_pct)}</Text>
              {i < movers.length - 1 ? "    " : ""}
            </Text>
          ))}
        </Txt>
      ) : null}
      {thesisNode ? <View style={{ marginBottom: 6 }}>{thesisNode}</View> : null}
      {cal.length ? (
        <Txt variant="caption" tone="muted" style={{ marginBottom: positioning ? 6 : 0 }}>
          This week: {cal.map((ev, i) => (
            <Text key={`${ev.symbol}-${i}`}>
              <Tkr t={t} s={ev.symbol} onPress={onOpenSymbol} />
              {ev.date ? ` ${ev.date}` : ""}{i < cal.length - 1 ? "    " : ""}
            </Text>
          ))}
        </Txt>
      ) : null}
      {positioning ? (
        <View
          style={{
            backgroundColor: t.toneWarnBg, borderColor: t.toneWarnBorder,
            borderWidth: StyleSheet.hairlineWidth, borderRadius: radius.sm,
            paddingVertical: 6, paddingHorizontal: 10, marginTop: 4,
          }}
        >
          <Txt variant="caption" style={{ color: t.toneWarn }}>{positioning}</Txt>
        </View>
      ) : null}
      {gated ? (
        <Txt variant="caption" tone="muted" style={{ marginTop: 8 }}>
          Thesis health is a Pro feature — see whether each thesis is intact, under pressure, or playing out.
        </Txt>
      ) : null}
    </Card>
  );
}

/* ── Tier 3 — Dawo's analysis (Analyst's Note) ────────────────────────── */
function AnalystNoteSection({ t, note, onOpenSymbol }: { t: ThemeTokens; note: AnalystNote; onOpenSymbol: (s?: string | null) => void }) {
  const news = note.market_news ?? [];
  const stocks = note.stock_notes ?? [];
  const watch = note.watch_items ?? [];
  const pitch = note.idea_pitch;

  return (
    <View style={{ gap: 12 }}>
      <Label>Dawo's analysis</Label>
      {note.market_take ? <Txt variant="small" weight="700">{note.market_take}</Txt> : null}

      {news.length ? (
        <View style={{ gap: 4 }}>
          <SubLabel>What's moving markets</SubLabel>
          {news.map((n, i) => (
            <Txt key={i} variant="caption" tone="muted">
              <Text style={{ color: t.text, fontWeight: "700" }}>{n.headline}. </Text>{n.analysis}
            </Txt>
          ))}
        </View>
      ) : null}

      {note.portfolio_read ? <Txt variant="small">{note.portfolio_read}</Txt> : null}

      {stocks.length ? (
        <View style={{ gap: 8 }}>
          <SubLabel>What stands out</SubLabel>
          {stocks.map((s, i) => (
            <View key={`${s.symbol}-${i}`} style={{ gap: 2 }}>
              <Txt variant="small"><Tkr t={t} s={s.symbol} onPress={onOpenSymbol} /> — {s.body}</Txt>
              <Text
                onPress={() => onOpenSymbol(s.symbol)}
                style={{ color: t.accentText, fontWeight: "700", fontSize: fontSize.caption }}
              >
                View {s.symbol} research →
              </Text>
            </View>
          ))}
        </View>
      ) : null}

      {pitch && pitch.body ? (
        <View style={{ gap: 4 }}>
          <SubLabel>Worth a look</SubLabel>
          <Txt variant="small"><Tkr t={t} s={pitch.symbol} onPress={onOpenSymbol} /> — {pitch.body}</Txt>
        </View>
      ) : null}

      {watch.length ? (
        <View style={{ gap: 4 }}>
          <SubLabel>What I'm watching</SubLabel>
          {watch.map((w, i) => (
            <Txt key={i} variant="caption" tone="muted">
              {w.symbol ? <><Tkr t={t} s={w.symbol} onPress={onOpenSymbol} /> — </> : null}{w.body}
            </Txt>
          ))}
        </View>
      ) : null}
    </View>
  );
}

/* ── Tier 5 — Research ────────────────────────────────────────────────── */
function IdeasStrip({
  ideas, loading, error, onSeeAll,
}: { ideas: UnifiedOpportunity[]; loading: boolean; error: boolean; onSeeAll: () => void }) {
  const picks = useMemo(() => pickIdeas(ideas), [ideas]);
  if (loading) return <Section title="Research worth a look"><SkeletonCard lines={3} /></Section>;
  if (error || !picks.length) return null; // silent when there's nothing to pitch
  return (
    <Section title="Research worth a look">
      {picks.map((p) => <OpportunityCard key={p.symbol} idea={p} />)}
      <Pressable onPress={onSeeAll}>
        <Txt variant="caption" tone="accent" weight="700">See all research →</Txt>
      </Pressable>
    </Section>
  );
}

/* ── Tier 6 — What changed ────────────────────────────────────────────── */
function WhatChangedFeed({
  t, items, loading, error, gated, expandedCats, toggleCat, showAllNeeds, setShowAllNeeds, onOpenSymbol, openChatAsk,
}: {
  t: ThemeTokens;
  items: InsightFeedItem[];
  loading: boolean;
  error: boolean;
  gated?: boolean;
  expandedCats: Record<string, boolean>;
  toggleCat: (c: string) => void;
  showAllNeeds: boolean;
  setShowAllNeeds: (fn: (v: boolean) => boolean) => void;
  onOpenSymbol: (s?: string | null) => void;
  openChatAsk: (ask: string, symbol?: string | null) => void;
}) {
  const sorted = useMemo(
    () => [...items].sort((a, b) =>
      new Date(b.created_at || b.insight_date || 0).getTime() - new Date(a.created_at || a.insight_date || 0).getTime()),
    [items],
  );
  const needs = sorted.filter((i) => isHigh(i.urgency));
  const byCat: Record<string, InsightFeedItem[]> = {};
  for (const i of sorted) {
    if (isHigh(i.urgency)) continue;
    (byCat[categoryFor(i.type)] ??= []).push(i);
  }

  if (loading) return <Section title="What changed"><SkeletonCard lines={3} /></Section>;
  if (error) {
    return (
      <Section title="What changed">
        <Card><Txt tone="muted" variant="small">Couldn't load updates — pull to refresh.</Txt></Card>
      </Section>
    );
  }
  if (!sorted.length) {
    return (
      <Section title="What changed">
        <Card>
          <Txt tone="muted" variant="small">
            Nothing new on your holdings today — we'll surface earnings, ratings, filings and big moves here.
          </Txt>
        </Card>
      </Section>
    );
  }

  const needsShown = showAllNeeds ? needs : needs.slice(0, 5);

  return (
    <Section title="What changed">
      {gated ? (
        <Pressable onPress={() => Linking.openURL("https://dawo.ai/#upgrade")}>
          <View
            style={{
              backgroundColor: t.accentBg, borderColor: t.accentBorder,
              borderWidth: StyleSheet.hairlineWidth, borderRadius: radius.md,
              padding: 10, marginBottom: space.sm,
            }}
          >
            <Txt variant="caption" tone="accent" weight="700">Some updates are gated — upgrade to Pro to see them all →</Txt>
          </View>
        </Pressable>
      ) : null}

      {needs.length ? (
        <View style={{ marginBottom: space.sm }}>
          <Txt variant="caption" tone="bad" weight="700" style={{ marginBottom: 6 }}>Needs attention · {needs.length}</Txt>
          {needsShown.map((i) => (
            <InsightRow key={i.id} t={t} insight={i} onOpenSymbol={onOpenSymbol} openChatAsk={openChatAsk} />
          ))}
          {needs.length > 5 ? (
            <Pressable onPress={() => setShowAllNeeds((v) => !v)}>
              <Txt variant="caption" tone="accent" weight="700" style={{ marginTop: 4 }}>
                {showAllNeeds ? "Show fewer ▾" : `+${needs.length - 5} more ›`}
              </Txt>
            </Pressable>
          ) : null}
        </View>
      ) : null}

      {CATEGORY_ORDER.map((cat) => {
        const list = byCat[cat];
        if (!list || !list.length) return null;
        const open = expandedCats[cat];
        return (
          <View key={cat} style={{ marginBottom: 4 }}>
            <Pressable
              onPress={() => toggleCat(cat)}
              style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center", paddingVertical: 6 }}
            >
              <Txt variant="caption" weight="700" tone="muted">{CATEGORY_LABELS[cat]} · {list.length}</Txt>
              <Txt variant="caption" tone="muted">{open ? "▾" : "›"}</Txt>
            </Pressable>
            {open ? list.map((i) => (
              <InsightRow key={i.id} t={t} insight={i} onOpenSymbol={onOpenSymbol} openChatAsk={openChatAsk} />
            )) : null}
          </View>
        );
      })}
    </Section>
  );
}

function InsightRow({
  t, insight, onOpenSymbol, openChatAsk,
}: { t: ThemeTokens; insight: InsightFeedItem; onOpenSymbol: (s?: string | null) => void; openChatAsk: (ask: string, symbol?: string | null) => void }) {
  const [expanded, setExpanded] = useState(false);
  const urg = (insight.urgency || "").toLowerCase();
  const bar = isHigh(insight.urgency) ? t.toneBad : urg === "low" ? t.bgInset : t.toneWarn;

  const onCta = () => {
    actOnInsight(insight.id).catch(() => {});
    if (insight.action_type === "navigate_chat" && insight.action) openChatAsk(insight.action, insight.symbol);
    else if (insight.symbol) onOpenSymbol(insight.symbol);
  };
  const ctaLabel =
    insight.action_type === "navigate_chat" && insight.action
      ? insight.action
      : insight.symbol
      ? `Research ${insight.symbol}`
      : null;

  return (
    <Pressable onPress={() => { haptic.light(); setExpanded((e) => !e); }}>
      <Card padded={false} style={{ marginBottom: 8 }}>
        {/* inner clip keeps the 3px bar inside the radius without killing the Card's iOS shadow */}
        <View style={{ borderRadius: radius.lg, overflow: "hidden" }}>
          <View style={{ flexDirection: "row" }}>
            <View style={{ width: 3, backgroundColor: bar }} />
            <View style={{ flex: 1, padding: space.md, gap: 4 }}>
              <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
                {insight.symbol ? <Pill tone="accent">{insight.symbol}</Pill> : null}
                <Txt variant="caption" tone="muted">{relTime(insight.created_at || insight.insight_date)}</Txt>
              </View>
              <Txt variant="small" weight="700">{insight.headline}</Txt>
              {insight.detail ? (
                <Txt variant="caption" tone="muted" numberOfLines={expanded ? undefined : 1}>{insight.detail}</Txt>
              ) : null}
              {ctaLabel ? (
                <View style={{ alignSelf: "flex-start", marginTop: 4 }}>
                  <Button title={ctaLabel} variant="secondary" onPress={onCta} />
                </View>
              ) : null}
            </View>
          </View>
        </View>
      </Card>
    </Pressable>
  );
}
