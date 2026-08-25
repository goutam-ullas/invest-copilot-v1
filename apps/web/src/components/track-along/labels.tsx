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

/** The realistic-vs-optimistic haircut table (design §4.2) — always adjacent to any backtest number.
 *  RESTATED 2026-07-31. These rows are now measured rather than estimated; see
 *  docs/forecasting/restatement-v2-2026-07-31.md. The market-beta row previously said "≈ 0 by
 *  design", which is no longer true and was a risk statement, not a performance one — the long/short
 *  book that made it true has been retired. */
const HAIRCUT_ROWS = [
  // CORRECTED 2026-08-20. The `why` previously ended "Survives ... a penalty for the nine
  // variants tested." That was measured and it is NOT true. Deflated Sharpe on the active
  // series (259 months): 0.9968 at n_trials=1, but 0.887 at n_trials=9 and 0.786 at 22 —
  // it FAILS the 0.95 bar at the nine-variant family `deflated_sharpe.py` itself names.
  // The active return is independently reproduced (+1.80%/yr, IR 0.621, t 2.88 via a simpler
  // construction); what does not survive is the claim that it beats the search that found it.
  { component: "Equity leg (long-only, active)", backtest: "0.73 Sharpe · 1.51% alpha (t 2.90)", realistic: "~1.8%/yr active return vs an equal-weight sector-matched universe",
    why: "Measured over 259 months after removing a look-ahead in the research code, marking delisted companies, and excluding untradeable ones. Two limits belong with the number. It does NOT survive a penalty for the nine variants tested (deflated-Sharpe probability 0.887 against a 0.95 bar; it clears only if you assume the signal was chosen in advance). And it is measured against an equal-weight sector-matched universe, not an index — the same book's ABSOLUTE return is market beta, and it returned 9.8%/yr against a market that returned 12.4%." },
  { component: "Equity leg (long/short) — RETIRED", backtest: "previously ~1.3–1.7 Sharpe", realistic: "0.16 · alpha an exact null (t 0.09)",
    why: "Does not survive the cost and availability of borrowing shares to short. The edge sat in small, cheap companies that often cannot be borrowed at any price; it needs blended borrow under ~46bps to stay significant, below even large-cap rates." },
  { component: "Blended multi-strat book", backtest: "previously ~1.15–1.5 (equal-capital)", realistic: "no figure published",
    why: "None of the return-seeking pods currently beats what the best of 22 tested strategies would show by chance. Averaging strategies whose individual edges are not established does not create one." },
  { component: "Drawdown", backtest: "previously ~ −4% (smooth)", realistic: "−20.7% measured; assume worse",
    why: "The old figure came from code that clipped the worst monthly outcomes, so a real drawdown could never appear. Removing that nearly tripled it. Crisis-fragile pods (merger-arb −43% in 2008, credit carry −18%, FX carry −17%) cluster losses." },
  { component: "Market beta / correlation", backtest: "previously ≈ 0 by design", realistic: "FULL equity beta underneath",
    why: "NO LONGER MARKET-NEUTRAL. The long-only book is an overlay on an equity allocation: its −9.2% is how far it fell behind its benchmark, while a holder still takes the full fall of the market, which exceeded −50% in 2008. The crisis-hedge sleeve offsets part of that and is held on its crisis record, not its Sharpe." },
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
