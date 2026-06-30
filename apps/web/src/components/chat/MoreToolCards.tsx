"use client";

/**
 * MoreToolCards — Phase 1.5 + Phase 2 chat tool-result cards (2026-06-30).
 *
 *   • PortfolioWhatIfCard  — `portfolio_what_if` (before → after + tax)
 *   • PeerComparisonCard    — `peer_comparison` (peers + forward estimates)
 *   • MomentumCard          — `estimate_momentum` (agent vs Street)
 *   • TechnicalsCard        — `advanced_technicals` (trend / momentum / levels)
 *
 * These tools previously fell through to GenericToolResult (raw JSON). Built
 * on toolPrimitives for one consistent visual language. Defensive throughout.
 */

import React from "react";
import { Card } from "@/components/ds/Card";
import {
  Section,
  MetricGrid,
  MetricTile,
  RankedList,
  Chips,
  fmtPct,
  fmtPctPlain,
  fmtScore,
  fmtHHI,
  fmtMoney,
  toneReturn,
  humanize,
  num,
  type Metric,
  type RankedRow,
  type Tone,
} from "./toolPrimitives";

function CardHead({ label, sub }: { label: string; sub?: string }) {
  return (
    <div style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
      <div className="rd-sechead" style={{ fontSize: "0.62rem", fontWeight: 800, letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--muted)" }}>
        {label}
      </div>
      {sub && <span style={{ fontSize: "0.62rem", color: "var(--muted)" }}>{sub}</span>}
    </div>
  );
}

function Headline({ text }: { text?: string }) {
  if (!text || typeof text !== "string" || !text.trim()) return null;
  return <div style={{ fontSize: "0.82rem", color: "var(--text)", lineHeight: 1.5 }}>{text.trim()}</div>;
}

// Force-routed cards (hasRichRenderer) must never render blank; a valid-but-
// empty payload degrades to this muted line instead of `null`.
function EmptyLine({ text }: { text: string }) {
  return <div style={{ fontSize: "0.78rem", color: "var(--muted)", lineHeight: 1.5 }}>{text}</div>;
}

// ─── PortfolioWhatIfCard ────────────────────────────────────────────

export function PortfolioWhatIfCard({ data }: { data: any }) {
  if (!data || typeof data !== "object") return null;
  const before = data.before || {};
  const after = data.after || {};
  const delta = data.delta || {};
  // Only render if we actually have a before/after to compare.
  if (!Object.keys(before).length && !Object.keys(after).length) {
    return <EmptyLine text={typeof data.interpretation === "string" ? data.interpretation : "No change modeled."} />;
  }

  const changes: string[] = (Array.isArray(data.changes_applied) ? data.changes_applied : [])
    .map((c: any) => {
      const verb = humanize(String(c.action || ""));
      const sym = String(c.symbol || "").toUpperCase();
      if (c.amount != null) return `${verb} ${sym} ${fmtMoney(c.amount)}`;
      if (c.to_pct != null) return `${verb} ${sym} → ${c.to_pct}%`;
      return `${verb} ${sym}`;
    })
    .filter(Boolean);

  // before → after deltas (defensive about HHI units: 0-1 or 0-10000).
  const rows: { label: string; before?: number; after?: number; fmt: (v: number) => string }[] = [
    { label: "Total value", before: num(before.total_value) ?? undefined, after: num(after.total_value) ?? undefined, fmt: (v: number) => fmtMoney(v) },
    { label: "Positions", before: num(before.positions) ?? undefined, after: num(after.positions) ?? undefined, fmt: (v: number) => `${Math.round(v)}` },
    { label: "HHI", before: num(before.hhi) ?? undefined, after: num(after.hhi) ?? undefined, fmt: (v: number) => fmtHHI(v) },
    { label: "Sectors", before: num(before.sectors_covered) ?? undefined, after: num(after.sectors_covered) ?? undefined, fmt: (v: number) => `${Math.round(v)}` },
  ].filter((r) => r.after != null || r.before != null);

  const freed = num(delta.freed_capital);
  const tax = Array.isArray(data.tax_context) ? data.tax_context : [];

  return (
    <Card gap={10} padding="10px 12px" style={{ borderRadius: 8 }}>
      <CardHead label="What-if" sub="modeled change" />
      {changes.length > 0 && <Chips items={changes} />}
      <Headline text={data.interpretation} />
      {rows.length > 0 && (
        <Section label="Before → after">
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(110px, 1fr))", gap: 6 }}>
            {rows.map((r) => (
              <MetricTile
                key={r.label}
                label={r.label}
                value={r.after != null ? r.fmt(r.after) : "—"}
                tone="muted"
                sub={r.before != null ? `from ${r.fmt(r.before)}` : undefined}
              />
            ))}
          </div>
        </Section>
      )}
      {freed != null && freed !== 0 && (
        <div style={{ fontSize: "0.76rem", color: "var(--muted)" }}>
          Freed capital: <strong style={{ color: "var(--text)" }}>{fmtMoney(freed)}</strong>
        </div>
      )}
      {tax.length > 0 && (
        <Section label="Tax impact">
          <RankedList
            rows={tax.map((t: any): RankedRow => ({
              primary: `${humanize(String(t.action || ""))} ${String(t.symbol || "").toUpperCase()}`,
              secondary: t.note ? String(t.note) : undefined,
            }))}
          />
        </Section>
      )}
    </Card>
  );
}

// ─── PeerComparisonCard ─────────────────────────────────────────────

export function PeerComparisonCard({ data }: { data: any }) {
  if (!data || typeof data !== "object") return null;
  if (data.is_etf) return null; // ETF message → let generic handle the note
  const comps = data.comps || {};
  const peers: string[] = Array.isArray(comps.peer_symbols) ? comps.peer_symbols : [];
  const fe = data.forward_estimates && typeof data.forward_estimates === "object" ? data.forward_estimates : {};
  const symbol = data.symbol ? String(data.symbol).toUpperCase() : "";

  const rows: RankedRow[] = Object.keys(fe).map((sym): RankedRow => {
    const e = fe[sym] || {};
    const eps = num(e.eps_fwd);
    const rev = num(e.rev_fwd);
    const parts = [eps != null ? `EPS ${fmtMoney(eps)}` : null, rev != null ? `Rev ${fmtMoney(rev)}` : null].filter(Boolean);
    return {
      primary: String(sym).toUpperCase() + (sym.toUpperCase() === symbol ? " · this" : ""),
      secondary: parts.length ? parts.join(" · ") : undefined,
    };
  });

  if (peers.length === 0 && rows.length === 0) return <EmptyLine text="No peer set available for this name yet." />;

  return (
    <Card gap={10} padding="10px 12px" style={{ borderRadius: 8 }}>
      <CardHead label="Peer comparison" sub={symbol} />
      {peers.length > 0 && (
        <Section label="Peers">
          <Chips items={peers.map((p) => String(p).toUpperCase())} />
        </Section>
      )}
      {rows.length > 0 && (
        <Section label="Forward estimates">
          <RankedList rows={rows} max={12} />
        </Section>
      )}
    </Card>
  );
}

// ─── MomentumCard (estimate_momentum) ───────────────────────────────

function viewTone(view?: string): Tone {
  const v = String(view || "").toUpperCase();
  if (v === "POSITIVE") return "good";
  if (v === "NEGATIVE") return "bad";
  return "muted";
}

export function MomentumCard({ data }: { data: any }) {
  if (!data || typeof data !== "object") return null;
  const holdings = Array.isArray(data.holdings) ? data.holdings : [];
  const s = data.summary || {};
  if (holdings.length === 0 && !Object.keys(s).length) return <EmptyLine text="No forward-estimate coverage on your holdings yet." />;

  const summary: Metric[] = [];
  if (num(s.total_stocks_with_estimates) != null) summary.push({ label: "Covered", value: `${s.total_stocks_with_estimates}` });
  if (num(s.wide_street_disagreement) != null) summary.push({ label: "Wide disagreement", value: `${s.wide_street_disagreement}`, tone: s.wide_street_disagreement > 0 ? "warn" : "muted" });
  if (num(s.thin_coverage) != null) summary.push({ label: "Thin coverage", value: `${s.thin_coverage}`, tone: s.thin_coverage > 0 ? "warn" : "muted" });
  if (num(s.agent_above_street) != null) summary.push({ label: "Above Street", value: `${s.agent_above_street}` });
  if (num(s.agent_below_street) != null) summary.push({ label: "Below Street", value: `${s.agent_below_street}` });

  const rows: RankedRow[] = holdings.slice(0, 12).map((h: any): RankedRow => {
    const gap = num(h.agent_vs_street_gap);
    const view = h.view ? String(h.view) : null;
    const flags = Array.isArray(h.flags) ? h.flags.map((f: string) => humanize(f)) : [];
    const sec = [view, flags.length ? flags.join(", ") : null].filter(Boolean).join(" · ");
    return {
      primary: String(h.symbol || "—").toUpperCase(),
      secondary: sec || undefined,
      value: gap != null ? `${gap >= 0 ? "+" : ""}${fmtPctPlain(Math.abs(gap))} vs St` : undefined,
      valueTone: gap != null ? (gap > 0 ? "good" : gap < 0 ? "bad" : "muted") : "muted",
    };
  });

  return (
    <Card gap={10} padding="10px 12px" style={{ borderRadius: 8 }}>
      <CardHead label="Estimate momentum" sub="Dawo vs the Street" />
      {summary.length > 0 && <MetricGrid items={summary} minTile={84} />}
      {rows.length > 0 && (
        <Section label="Where Dawo differs from consensus">
          <RankedList rows={rows} max={12} />
        </Section>
      )}
    </Card>
  );
}

// ─── TechnicalsCard (advanced_technicals) ───────────────────────────

function rsiTone(v: number): Tone {
  if (v >= 70) return "warn";
  if (v <= 30) return "warn";
  return "good";
}

export function TechnicalsCard({ data }: { data: any }) {
  if (!data || typeof data !== "object") return null;
  if (data.available === false) return null;
  const symbol = data.symbol ? String(data.symbol).toUpperCase() : "";

  const trend: Metric[] = [];
  if (num(data.ma50) != null) trend.push({ label: "MA50", value: fmtMoney(data.ma50) });
  if (num(data.ma200) != null) trend.push({ label: "MA200", value: fmtMoney(data.ma200) });
  if (data.ma_cross) trend.push({ label: "MA cross", value: humanize(String(data.ma_cross)), tone: /golden/i.test(String(data.ma_cross)) ? "good" : /death/i.test(String(data.ma_cross)) ? "bad" : "muted" });
  if (typeof data.price_above_sma200 === "boolean") trend.push({ label: "vs SMA200", value: data.price_above_sma200 ? "Above" : "Below", tone: data.price_above_sma200 ? "good" : "bad" });
  if (data.macd_signal_str) trend.push({ label: "MACD", value: humanize(String(data.macd_signal_str)), tone: /bull/i.test(String(data.macd_signal_str)) ? "good" : /bear/i.test(String(data.macd_signal_str)) ? "bad" : "muted" });

  const mom: Metric[] = [];
  for (const [k, lab] of [["price_momentum_1m", "1M"], ["price_momentum_3m", "3M"], ["price_momentum_6m", "6M"], ["price_momentum_12m", "12M"]] as const) {
    const v = num(data[k]);
    if (v != null) mom.push({ label: lab, value: fmtPct(v), tone: toneReturn(v) });
  }

  const osc: Metric[] = [];
  if (num(data.rsi_14) != null) osc.push({ label: "RSI-14", value: fmtScore(data.rsi_14, 0), tone: rsiTone(num(data.rsi_14)!) });
  if (num(data.stoch_k) != null) osc.push({ label: "Stoch %K", value: fmtScore(data.stoch_k, 0), tone: data.stoch_signal === "overbought" || data.stoch_signal === "oversold" ? "warn" : "muted", sub: data.stoch_signal ? humanize(String(data.stoch_signal)) : undefined });
  if (num(data.bb_pct_b) != null) osc.push({ label: "Bollinger %B", value: fmtScore(data.bb_pct_b), tone: data.bb_squeeze ? "warn" : "muted", sub: data.bb_squeeze ? "squeeze" : undefined });
  if (num(data.drawdown_52w) != null) osc.push({ label: "52w drawdown", value: fmtPct(data.drawdown_52w), tone: "muted" });

  const levels: Metric[] = [];
  if (num(data.pivot_s1) != null) levels.push({ label: "Support S1", value: fmtMoney(data.pivot_s1) });
  if (num(data.pivot) != null) levels.push({ label: "Pivot", value: fmtMoney(data.pivot) });
  if (num(data.pivot_r1) != null) levels.push({ label: "Resistance R1", value: fmtMoney(data.pivot_r1) });

  if (!trend.length && !mom.length && !osc.length && !levels.length) return <EmptyLine text="No technical signals available for this name yet." />;

  return (
    <Card gap={10} padding="10px 12px" style={{ borderRadius: 8 }}>
      <CardHead label="Technicals" sub={symbol} />
      {trend.length > 0 && <Section label="Trend"><MetricGrid items={trend} minTile={92} /></Section>}
      {mom.length > 0 && <Section label="Momentum"><MetricGrid items={mom} minTile={70} /></Section>}
      {osc.length > 0 && <Section label="Oscillators"><MetricGrid items={osc} minTile={92} /></Section>}
      {levels.length > 0 && <Section label="Key levels"><MetricGrid items={levels} minTile={92} /></Section>}
    </Card>
  );
}
