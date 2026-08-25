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
  if (provenance === "unverified") return <LabelChip label="SEAL TIME UNKNOWN" tone="warn" title="We cannot prove when this one was sealed, so it is excluded from the forward record. Shown rather than dropped." />;
  return null;
}

/** LLM provenance — the current-LLM-only honesty guard. */
export function LlmChip({ provenance, model }: { provenance?: string | null; model?: string }) {
  if (provenance === "llm_current") return <LabelChip label={`LLM · ${model ?? "current"}`} tone="accent" title="Produced by the model currently in production — the live record." />;
  if (provenance === "llm_dated") return <LabelChip label="DATED LLM" tone="warn" title="Produced by an older model during earlier testing. Kept for the record, never counted as live." />;
  if (provenance === "deterministic") return <LabelChip label="Deterministic" tone="muted" title="No model involved — a rules-based strategy on prices, fundamentals or flows." />;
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

/** What the backtests do and do not support.
 *
 *  This was a four-column before/after table — our optimistic number, our
 *  honest one, and why we had cut it. That framing is about us, and each row
 *  compared a different kind of quantity, so nothing lined up: a Sharpe
 *  against a percentage against "FULL equity beta". These are the same facts
 *  as one claim each, in one voice, with the qualification that belongs to it.
 */
const FINDINGS: { claim: string; detail: string; verdict: "supported" | "not_supported" | "caution" }[] = [
  {
    verdict: "caution",
    claim: "The long-only equity strategy beat a like-for-like universe by about 1.8% a year.",
    detail:
      "Measured over 259 months against an equal-weight, sector-matched universe. Two things belong with that number. It does not survive a penalty for the nine variants we tried — on that test it scores 0.887 where 0.95 is the bar, so it only clears if you assume we picked the winning version in advance. And it is a comparison against a matched universe, not against the market: outright, the same holdings returned 9.8% a year while the market returned 12.4%.",
  },
  {
    verdict: "not_supported",
    claim: "The long/short version does not work once shorting is priced realistically.",
    detail:
      "Its returns came from small, cheap companies that frequently cannot be borrowed at any price. It needs borrowing to cost under roughly 0.46% a year to stay significant, which is cheaper than large companies actually cost to borrow. Retired.",
  },
  {
    verdict: "not_supported",
    claim: "No combined figure is published for running the strategies together.",
    detail:
      "None of the return-seeking strategies currently beats what the best of 22 attempts would produce by chance alone. Averaging strategies whose individual edges are not established does not produce one.",
  },
  {
    verdict: "caution",
    claim: "The worst fall measured is 20.7%, and the real one should be assumed worse.",
    detail:
      "Several strategies fail in the same conditions rather than independently — merger arbitrage fell 43% in 2008, credit carry 18%, currency carry 17% — so losses arrive together rather than cancelling out.",
  },
  {
    verdict: "caution",
    claim: "This is not market-neutral. Anyone holding it takes the full fall of the market.",
    detail:
      "The long-only book sits on top of an equity allocation rather than beside it. Its own worst figure, −9.2%, is how far it fell behind its benchmark — not what a holder lost. In 2008 the market itself fell more than 50%. The protective strategies offset part of that, and are kept for how they behave in a crisis rather than for their return.",
  },
];

export function HaircutTable() {
  const TONE = {
    supported: { fg: "var(--tone-good)", label: "Holds up" },
    caution: { fg: "var(--tone-warn)", label: "With caveats" },
    not_supported: { fg: "var(--tone-bad)", label: "Does not hold up" },
  } as const;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14, marginTop: 4 }}>
      {FINDINGS.map((f) => (
        <div key={f.claim} style={{ display: "grid", gap: 4 }}>
          <div style={{ fontSize: "0.68rem", fontWeight: 700, letterSpacing: "0.08em", textTransform: "uppercase", color: TONE[f.verdict].fg }}>
            {TONE[f.verdict].label}
          </div>
          <div style={{ fontSize: "0.9rem", fontWeight: 600, color: "var(--text)", lineHeight: 1.45 }}>
            {f.claim}
          </div>
          <div style={{ fontSize: "0.83rem", color: "var(--text-2)", lineHeight: 1.6, maxWidth: "68ch" }}>
            {f.detail}
          </div>
        </div>
      ))}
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


/** Turn an internal strategy id into something a reader can follow.
 *
 *  These ids are how the engine names a book — `qv_factor:v1 — quality+value,
 *  long/short` — and they were being rendered straight onto a public page.
 *  Unknown ids fall back to a tidied version of themselves rather than being
 *  hidden, so a new strategy shows up readable-ish instead of disappearing.
 */
const STRATEGY_NAMES: Record<string, string> = {
  merger_arb: "Merger arbitrage",
  fx_carry: "Currency carry",
  cot_positioning: "Futures positioning",
  futures_tsmom: "Futures trend",
  qv_factor: "Quality and value",
  credit_carry: "Credit carry",
  carry_curve: "Bond curve carry",
  long_vol_tail: "Long volatility",
  long_vol_tail_mt: "Long volatility",
  macro_rotation: "Macro rotation",
  gold_tom: "Gold, turn of month",
  ftd_pod: "Failure to deliver",
  event_pead: "Post-earnings drift",
  trend_pod: "Trend following",
  rotation_pod: "Sector rotation",
  riskparity_pod: "Risk parity",
  equity_pod: "Equity factors",
  blind_reconcile: "Blind reconcile",
  holistic: "Holistic read",
  structured: "Structured read",
};

export function strategyName(raw: string): string {
  if (!raw) return raw;
  // `qv_factor:v1 — quality+value, long/short` → id, version, trailing note
  const [head, ...rest] = raw.split("—");
  const note = rest.join("—").trim();
  const id = head.split(":")[0].trim();
  const known = STRATEGY_NAMES[id];
  const base = known ?? id.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
  return note ? `${base} — ${note}` : base;
}
