"use client";

/**
 * Track-Along honest-labeling system (design §4) — NON-NEGOTIABLE.
 *
 * Every number on either surface carries a truthful frame: PAPER vs LIVE, BACKTEST vs SEALED-FORWARD,
 * maturity state, and the realistic-vs-optimistic haircut. These are the reusable primitives so the
 * label vocabulary is identical everywhere. All tokens from globals.css (theme-aware, light+dark).
 */

import React from "react";

type Tone = "accent" | "warn" | "good" | "bad" | "muted";
const TONE: Record<Tone, { bg: string; fg: string; border: string }> = {
  accent: { bg: "var(--accent-bg)", fg: "var(--accent-text, #4ea1d3)", border: "var(--accent-border)" },
  warn: { bg: "var(--tone-warn-bg)", fg: "var(--tone-warn)", border: "var(--tone-warn-border)" },
  good: { bg: "var(--tone-good-bg)", fg: "var(--tone-good)", border: "var(--tone-good-border)" },
  bad: { bg: "var(--tone-bad-bg)", fg: "var(--tone-bad)", border: "var(--tone-bad-border)" },
  muted: { bg: "var(--card2)", fg: "var(--muted)", border: "var(--border)" },
};

export function LabelChip({ label, tone = "muted", title }: { label: string; tone?: Tone; title?: string }) {
  const t = TONE[tone];
  return (
    <span
      title={title}
      style={{
        display: "inline-block", padding: "2px 8px", borderRadius: 999, fontSize: "0.66rem",
        fontWeight: 700, background: t.bg, color: t.fg, border: `1px solid ${t.border}`,
        letterSpacing: "0.02em", whiteSpace: "nowrap",
      }}
    >
      {label}
    </span>
  );
}

/** PAPER — everything on both surfaces is a model book; no capital moved. */
export function PaperChip() {
  return <LabelChip label="PAPER" tone="muted" title="Target weights on a model book — no trade was placed and no capital moved." />;
}

/** Forward-sealed vs backtest vs unverified — the seal-timing honesty guard. */
export function ProvenanceChip({ provenance }: { provenance?: string | null }) {
  if (provenance === "forward") return <LabelChip label="SEALED FORWARD" tone="accent" title="Sealed before its outcome existed — genuine forward prediction." />;
  if (provenance === "backtest") return <LabelChip label="BACKTEST" tone="warn" title="Sealed after its outcome window — shown for transparency, never counted as forward validation." />;
  if (provenance === "unverified") return <LabelChip label="UNVERIFIED SEAL" tone="warn" title="Seal timing unknown (legacy) — cannot be proven forward, so excluded from forward performance." />;
  return null;
}

/** LLM provenance — the current-LLM-only honesty guard. */
export function LlmChip({ provenance, model }: { provenance?: string | null; model?: string }) {
  if (provenance === "llm_current") return <LabelChip label={`LLM · ${model ?? "current"}`} tone="accent" title="Signals generated with the current production frontier LLM — the live LLM pod." />;
  if (provenance === "llm_dated") return <LabelChip label="DATED LLM" tone="warn" title="Signals from a dated backtest/pilot model (gpt-4o) — archival only, never the live LLM record." />;
  if (provenance === "deterministic") return <LabelChip label="Deterministic" tone="muted" title="No LLM in the signal — a factor/price/flow pod." />;
  return null;
}

const STATUS_TONE: Record<string, Tone> = { sealed: "accent", matured: "warn", settled: "good" };
export function StatusChip({ status }: { status: string }) {
  const label = status.charAt(0).toUpperCase() + status.slice(1);
  return <LabelChip label={label} tone={STATUS_TONE[status] ?? "muted"} />;
}

/** A metric that isn't matured yet shows a "filling up" bar, not a number (design §4.4). */
export function MaturityBar({ pct, label }: { pct: number; label?: string }) {
  const clamped = Math.max(0, Math.min(100, pct));
  return (
    <div>
      <div style={{ height: 5, borderRadius: 3, background: "var(--bg-inset)", overflow: "hidden" }}>
        <div style={{ width: `${clamped}%`, height: "100%", background: "var(--accent, #4ea1d3)", borderRadius: 3 }} />
      </div>
      {label && <div style={{ fontSize: "0.66rem", color: "var(--muted)", marginTop: 4 }}>{label}</div>}
    </div>
  );
}

/** The realistic-vs-optimistic haircut table (design §4.2) — always adjacent to any backtest number. */
const HAIRCUT_ROWS = [
  { component: "Equity leg (long/short)", backtest: "~1.3 Sharpe (n≈19)", realistic: "~0.6",
    why: "Deterministic proxy, single regime, borrow/impact costs, no live edge yet proven." },
  { component: "Blended multi-strat book", backtest: "~1.15–1.5 (equal-capital, in-sample)", realistic: "~1.0",
    why: "Pods are drawdown insurance, not Sharpe boosters; a QV-only book already ties the diversified one out-of-sample." },
  { component: "Drawdown", backtest: "~ −4% (backtest, smooth)", realistic: "size for ~ −15%",
    why: "Backtests understate tails; crisis-fragile pods (merger-arb, FX carry) cluster losses." },
  { component: "Market beta / correlation", backtest: "≈ 0 by design", realistic: "≈ 0 (this one holds)",
    why: "The value is diversification, NOT beating the S&P. Index funds win bull markets; this book is meant to not move with them." },
];

export function HaircutTable() {
  return (
    <div style={{ overflowX: "auto" }}>
      <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.78rem", minWidth: 560 }}>
        <thead>
          <tr style={{ color: "var(--muted)", textAlign: "left" }}>
            <th style={{ padding: "6px 12px 6px 0", fontWeight: 600 }}>Component</th>
            <th style={{ padding: "6px 12px", fontWeight: 600 }}>Backtest (optimistic)</th>
            <th style={{ padding: "6px 12px", fontWeight: 600 }}>Honest realistic estimate</th>
            <th style={{ padding: "6px 0 6px 12px", fontWeight: 600 }}>Why the haircut</th>
          </tr>
        </thead>
        <tbody>
          {HAIRCUT_ROWS.map((r) => (
            <tr key={r.component} style={{ borderTop: "1px solid var(--border-soft)" }}>
              <td style={{ padding: "9px 12px 9px 0", fontWeight: 700, color: "var(--text)" }}>{r.component}</td>
              <td style={{ padding: "9px 12px", color: "var(--tone-warn)" }}>{r.backtest}</td>
              <td style={{ padding: "9px 12px", color: "var(--text)", fontWeight: 700 }}>{r.realistic}</td>
              <td style={{ padding: "9px 0 9px 12px", color: "var(--muted)", lineHeight: 1.5 }}>{r.why}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Canonical disclosure blocks (design §4.3) — exact language, prominent (not a buried footer). */
export function DisclosureBlock({ kind }: { kind: "hypothetical" | "not_advice" | "paper" | "diversification" }) {
  const COPY: Record<string, { title: string; body: string; tone: Tone }> = {
    hypothetical: {
      title: "Hypothetical performance",
      tone: "warn",
      body: "Hypothetical or simulated performance results have inherent limitations. Unlike an actual performance record, simulated results do not represent actual trading and are designed with the benefit of hindsight. Because trades were not executed, results may over- or under-compensate for factors such as lack of liquidity, transaction costs, and slippage. No representation is being made that any account will or is likely to achieve profits or losses similar to those shown. Past performance — actual or hypothetical — is not indicative of future results.",
    },
    paper: {
      title: "Paper / prop book",
      tone: "muted",
      body: "Paper/prop book — target weights only. No trade was placed and no capital moved. In-sample construction; the sealed forward record is the only performance arbiter.",
    },
    not_advice: {
      title: "Not investment advice",
      tone: "muted",
      body: "Dawo publishes research and a model track record for education and information. It is not investment advice, not a recommendation to buy or sell any security, and not personalized to your situation. Dawo does not manage money, hold customer assets, or place trades. You are solely responsible for your own investment decisions. Consult a licensed financial adviser before investing.",
    },
    diversification: {
      title: "Judge it on diversification, not on winning",
      tone: "accent",
      body: "This book is designed to have near-zero correlation to the stock market. In a rising market, a plain S&P 500 index fund will usually beat it. The point is not to beat the index — it's to make money in a way that doesn't depend on the index going up. Judge it on whether it diversifies, not on whether it 'wins.'",
    },
  };
  const c = COPY[kind];
  const t = TONE[c.tone];
  return (
    <div style={{ padding: "12px 14px", background: t.bg, border: `1px solid ${t.border}`, borderRadius: 8 }}>
      <div style={{ fontSize: "0.72rem", fontWeight: 800, color: t.fg, marginBottom: 4, textTransform: "uppercase", letterSpacing: "0.04em" }}>
        {c.title}
      </div>
      <div style={{ fontSize: "0.78rem", color: "var(--text)", lineHeight: 1.55 }}>{c.body}</div>
    </div>
  );
}
