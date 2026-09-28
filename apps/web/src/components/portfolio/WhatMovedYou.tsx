"use client";

/**
 * What moved your portfolio — the whole-book answer to the per-stock one.
 *
 * A symbol page already explains its own chart: here is a move, here is what
 * drove it, here is whether it was just the market. The portfolio chart
 * offered a line and nothing else, so the most common question anyone has
 * looking at it — *why did it do that?* — had no answer on the screen.
 *
 * The most useful line here is frequently the calming one. "Down 4.1%, and
 * the market was down 4.1%" tells somebody the fall was not theirs, which is
 * the single most common reason people do something they later regret. So the
 * market attribution is rendered as prominently as the move itself, and never
 * asserted when the benchmark could not be read.
 *
 * A day whose prices cover too little of the book is not shown at all. Summing
 * whatever happened to be priced each day produced phantom crashes — a -78%
 * day on a book where 3% of the money reported — and a caveat under a wrong
 * number does not repair the number.
 */

import React from "react";
import { getPortfolioMoves, type PortfolioMove, type PortfolioMoves } from "@/lib/client";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const WINDOW_LABELS: Record<string, string> = {
  week: "1W",
  month: "1M",
  quarter: "3M",
  ytd: "YTD",
  year: "1Y",
  "1y": "1Y",
  "5y": "5Y",
  all: "All",
};

function day(iso: string): string {
  const [y, m, d] = iso.slice(0, 10).split("-");
  return `${MONTHS[Number(m) - 1] ?? m} ${Number(d)}${y !== String(new Date().getFullYear()) ? ` ${y}` : ""}`;
}
const pp = (n: number) => `${n > 0 ? "+" : ""}${n.toFixed(1)}%`;

export function WhatMovedYou({ window = "ytd" }: { window?: string }) {
  const [data, setData] = React.useState<PortfolioMoves | null>(null);
  const [open, setOpen] = React.useState(false);

  React.useEffect(() => {
    let cancelled = false;
    setOpen(false);
    setData(null);
    getPortfolioMoves(window)
      .then((res) => !cancelled && res?.ok && setData(res))
      .catch(() => undefined);
    return () => { cancelled = true; };
  }, [window]);

  const orderedMoves = React.useMemo(
    () => [...(data?.moves ?? [])].sort((a, b) => b.date.localeCompare(a.date)),
    [data?.moves],
  );

  if (!data?.ok) return null;
  const shown = open ? orderedMoves : orderedMoves.slice(0, 3);
  const period = WINDOW_LABELS[window] ?? window.toUpperCase();

  return (
    <section
      style={{
        border: "1px solid var(--border)", background: "var(--card)",
        borderRadius: 8, padding: "14px 16px", display: "grid", gap: 10, marginTop: 12,
      }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 10, flexWrap: "wrap" }}>
        <div style={{ fontWeight: 700, fontSize: "0.92rem" }}>What moved the portfolio</div>
        <div style={{ fontSize: "0.7rem", color: "var(--muted)" }}>
          {period} · newest first · moves over {data.threshold_pct}%
        </div>
      </div>

      {shown.length > 0 ? (
        <div style={{ display: "grid", gap: 12 }}>
          {shown.map((m) => <Move key={m.date} move={m} />)}
        </div>
      ) : (
        <div style={{ fontSize: "0.78rem", color: "var(--text-2)", lineHeight: 1.5 }}>
          No portfolio move exceeded {data.threshold_pct}% in {period}.
        </div>
      )}

      {orderedMoves.length > 3 && (
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          style={{
            appearance: "none", background: "none", border: "none", padding: 0,
            color: "var(--accent)", fontSize: "0.76rem", cursor: "pointer", justifySelf: "start",
          }}
        >
          {open ? "Show fewer" : `Show all ${orderedMoves.length}`}
        </button>
      )}

      <div style={{ fontSize: "0.7rem", color: "var(--muted)", lineHeight: 1.5 }}>
        {data.basis}
      </div>
    </section>
  );
}

function Move({ move }: { move: PortfolioMove }) {
  const down = move.change < 0;
  const b = move.benchmark;

  return (
    <div data-testid="portfolio-move" style={{ display: "grid", gap: 4, borderTop: "1px solid var(--border-soft)", paddingTop: 10 }}>
      <div style={{ display: "flex", gap: 9, alignItems: "baseline", flexWrap: "wrap" }}>
        <span style={{ fontSize: "0.78rem", color: "var(--muted)", fontVariantNumeric: "tabular-nums" }}>
          {day(move.date)}
        </span>
        <span
          style={{
            fontWeight: 700, fontSize: "0.95rem", fontVariantNumeric: "tabular-nums",
            color: down ? "var(--tone-bad)" : "var(--tone-good)",
          }}
        >
          {pp(move.change_points)}
        </span>

        {/* The calming line, given the same weight as the number itself. */}
        {b.available && b.market_driven && (
          <span style={{ fontSize: "0.74rem", color: "var(--text-2)" }}>
            the market was {pp((b.change ?? 0) * 100)} — this was not you
          </span>
        )}
        {b.available && !b.market_driven && (
          <span style={{ fontSize: "0.74rem", color: "var(--text-2)" }}>
            {pp(b.excess_points ?? 0)} against the market
          </span>
        )}
        {!b.available && (
          <span style={{ fontSize: "0.72rem", color: "var(--muted)" }}>
            no benchmark on file for this day
          </span>
        )}
      </div>

      <div style={{ display: "flex", gap: 10, flexWrap: "wrap", fontSize: "0.78rem" }}>
        {move.top_contributors.map((c) => (
          <span key={c.symbol} style={{ color: "var(--text-2)", fontVariantNumeric: "tabular-nums" }}>
            <strong style={{ color: "var(--text)" }}>{c.symbol}</strong>{" "}
            {pp(c.contribution_points)}
          </span>
        ))}
      </div>

      <div style={{ fontSize: "0.72rem", color: "var(--muted)", lineHeight: 1.5 }}>
        {move.breadth.broad
          ? `Broad — ${move.breadth.moved_with} of ${move.breadth.of} holdings moved the same way.`
          : `Concentrated — ${move.breadth.moved_with} of ${move.breadth.of} holdings moved that way.`}
        {move.coverage < 0.995 && (
          <> Covers {Math.round(move.coverage * 100)}% of the book — the rest had no
            close on one of the two days.</>
        )}
      </div>
    </div>
  );
}
