"use client";

/**
 * Door A: "this got concentrated without me deciding it."
 *
 * The Portfolio tab diagnoses a book properly, and needs the book first — a
 * broker connection or a CSV, which is the highest-friction thing we ask for
 * and we ask it before showing anything. This asks for five tickers and rough
 * weights instead, which someone can type from memory before they trust us.
 *
 * Two rules it holds to. It leads with **one question**, not a findings list:
 * eight findings is a homework assignment and gets closed, one question is
 * answerable in a minute. And it says plainly what a sketch cannot reach,
 * because a sketch quietly posing as a full diagnosis is worse than none.
 */

import React from "react";
import { diagnoseSketch, type SketchDiagnosis as Result } from "@/lib/client";

type Row = { symbol: string; weight: string };

const START: Row[] = [
  { symbol: "", weight: "" },
  { symbol: "", weight: "" },
  { symbol: "", weight: "" },
];
const MAX_ROWS = 12;

function pct(v: number, dp = 0) {
  return `${(v * 100).toFixed(dp)}%`;
}

export function SketchDiagnosis({
  onCapture,
  compact = false,
}: {
  /** Called with the symbol the first question is about, if the host offers capture. */
  onCapture?: (symbol: string) => void;
  compact?: boolean;
}) {
  const [rows, setRows] = React.useState<Row[]>(START);
  const [result, setResult] = React.useState<Result | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);

  const filled = rows.filter((r) => r.symbol.trim() && Number(r.weight) > 0);
  const canRun = filled.length >= 2 && !busy;
  const total = filled.reduce((s, r) => s + Number(r.weight || 0), 0);

  function update(i: number, patch: Partial<Row>) {
    setRows((prev) => {
      const next = prev.map((r, j) => (j === i ? { ...r, ...patch } : r));
      // Grow as they fill the last row, so nobody hunts for an "add" button.
      const last = next[next.length - 1];
      if (last.symbol.trim() && next.length < MAX_ROWS) next.push({ symbol: "", weight: "" });
      return next;
    });
  }

  async function run() {
    setBusy(true);
    setError(null);
    try {
      const res = await diagnoseSketch(
        filled.map((r) => ({ symbol: r.symbol.trim().toUpperCase(), weight: Number(r.weight) })),
      );
      setResult(res);
    } catch (err: any) {
      const detail = err?.detail?.detail ?? err?.detail;
      setError(detail?.detail || "Could not read that. Check the tickers and try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div style={{ display: "grid", gap: 20 }}>
      {!result && (
        <div style={{ display: "grid", gap: 12 }}>
          <div style={{ display: "grid", gap: 8 }}>
            {rows.map((row, i) => (
              <div key={i} style={{ display: "flex", gap: 8, alignItems: "center" }}>
                <input
                  aria-label={`Ticker ${i + 1}`}
                  value={row.symbol}
                  onChange={(e) => update(i, { symbol: e.target.value })}
                  placeholder={i === 0 ? "NVDA" : i === 1 ? "MSFT" : "ticker"}
                  spellCheck={false}
                  style={{
                    flex: "1 1 auto", minWidth: 0, padding: "9px 12px", borderRadius: 7,
                    border: "1px solid var(--border)", background: "var(--input-bg)",
                    color: "var(--text)", fontSize: "0.88rem", textTransform: "uppercase",
                  }}
                />
                <div style={{ position: "relative", flex: "0 0 96px" }}>
                  <input
                    aria-label={`Weight ${i + 1} in percent`}
                    value={row.weight}
                    onChange={(e) => update(i, { weight: e.target.value.replace(/[^0-9.]/g, "") })}
                    placeholder={i === 0 ? "30" : "20"}
                    inputMode="decimal"
                    style={{
                      width: "100%", padding: "9px 26px 9px 12px", borderRadius: 7,
                      border: "1px solid var(--border)", background: "var(--input-bg)",
                      color: "var(--text)", fontSize: "0.88rem",
                      fontVariantNumeric: "tabular-nums",
                    }}
                  />
                  <span style={{
                    position: "absolute", right: 10, top: "50%", transform: "translateY(-50%)",
                    fontSize: "0.8rem", color: "var(--muted)", pointerEvents: "none",
                  }}>%</span>
                </div>
              </div>
            ))}
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
            <button
              type="button"
              onClick={run}
              disabled={!canRun}
              style={{
                padding: "10px 18px", borderRadius: 8, border: "none",
                background: canRun ? "var(--accent)" : "var(--card2)",
                color: canRun ? "#fff" : "var(--muted)",
                fontSize: "0.88rem", fontWeight: 600,
                cursor: canRun ? "pointer" : "default",
              }}
            >
              {busy ? "Reading…" : "See what you're holding"}
            </button>
            <span style={{ fontSize: "0.76rem", color: "var(--muted)" }}>
              {filled.length < 2
                ? "Two holdings is enough to start."
                : `Adds to ${total.toFixed(0)}% — rough is fine, it gets rescaled.`}
            </span>
          </div>

          {error && (
            <div style={{ fontSize: "0.82rem", color: "var(--tone-bad)" }}>{error}</div>
          )}
        </div>
      )}

      {result?.ok && (
        <Answer result={result} onCapture={onCapture} onReset={() => setResult(null)} compact={compact} />
      )}
    </div>
  );
}

function Answer({
  result, onCapture, onReset, compact,
}: {
  result: Result;
  onCapture?: (symbol: string) => void;
  onReset: () => void;
  compact: boolean;
}) {
  const q = result.first_question;
  return (
    <div style={{ display: "grid", gap: 18 }}>
      {/* The facts, largest first. */}
      <div style={{ display: "grid", gap: 8 }}>
        {result.standouts.map((s) => (
          <div
            key={s.kind + s.subject}
            style={{
              display: "flex", gap: 10, alignItems: "baseline",
              padding: "11px 14px", borderRadius: 8,
              background: "var(--card2)", border: "1px solid var(--border-soft)",
            }}
          >
            <span style={{
              width: 6, height: 6, borderRadius: "50%", flexShrink: 0,
              background: "var(--accent)", transform: "translateY(-2px)",
            }} />
            <span style={{ fontSize: "0.88rem", color: "var(--text)", lineHeight: 1.5 }}>{s.fact}</span>
          </div>
        ))}
        {result.standouts.length === 0 && (
          <div style={{ fontSize: "0.86rem", color: "var(--text-2)", lineHeight: 1.6 }}>
            Nothing here is concentrated enough to be worth pointing at. That is a
            finding too.
          </div>
        )}
      </div>

      {/* One question. */}
      {q && (
        <div style={{
          display: "grid", gap: 9, padding: "16px 18px", borderRadius: 9,
          background: "var(--accent-bg)", border: "1px solid var(--accent-border)",
        }}>
          <div style={{
            fontSize: "0.68rem", letterSpacing: "0.1em", textTransform: "uppercase",
            color: "var(--accent)", fontWeight: 600,
          }}>
            The question worth answering first
          </div>
          <div style={{ fontSize: "1.02rem", color: "var(--text)", lineHeight: 1.45, fontWeight: 550 }}>
            {q.question}
          </div>
          <div style={{ fontSize: "0.82rem", color: "var(--text-2)", lineHeight: 1.6, maxWidth: "58ch" }}>
            {q.why_this_one}
          </div>
          {onCapture && (
            <button
              type="button"
              onClick={() => onCapture(q.about)}
              style={{
                justifySelf: "start", marginTop: 4, padding: "8px 15px", borderRadius: 7,
                border: "none", background: "var(--accent)", color: "#fff",
                fontSize: "0.83rem", fontWeight: 600, cursor: "pointer",
              }}
            >
              Answer it →
            </button>
          )}
        </div>
      )}

      {!compact && <Breakdown result={result} />}

      {/* What a sketch cannot reach. */}
      <div style={{ display: "grid", gap: 6 }}>
        <div style={{ fontSize: "0.74rem", color: "var(--muted)", fontWeight: 600 }}>
          What this cannot tell you
        </div>
        {result.cannot_say.map((c) => (
          <div key={c} style={{ fontSize: "0.78rem", color: "var(--muted)", lineHeight: 1.55 }}>
            {c}
          </div>
        ))}
        {result.unplaced.note && (
          <div style={{ fontSize: "0.78rem", color: "var(--tone-warn)", lineHeight: 1.55 }}>
            {result.unplaced.symbols.join(", ")} — {result.unplaced.note}
          </div>
        )}
      </div>

      <button
        type="button"
        onClick={onReset}
        style={{
          justifySelf: "start", background: "none", border: "none", padding: 0,
          color: "var(--text-2)", fontSize: "0.8rem", cursor: "pointer",
          textDecoration: "underline", textUnderlineOffset: 3,
        }}
      >
        Change the holdings
      </button>
    </div>
  );
}

function Breakdown({ result }: { result: Result }) {
  const groups: { label: string; data: Record<string, number> }[] = [
    { label: "By sector", data: result.by_sector },
    { label: "By country", data: result.by_country },
  ];
  return (
    <div style={{ display: "grid", gap: 14, gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))" }}>
      {groups.map((g) => (
        Object.keys(g.data).length > 0 && (
          <div key={g.label} style={{ display: "grid", gap: 7 }}>
            <div style={{ fontSize: "0.72rem", letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600 }}>
              {g.label}
            </div>
            {Object.entries(g.data).slice(0, 4).map(([name, share]) => (
              <div key={name} style={{ display: "grid", gap: 3 }}>
                <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.8rem" }}>
                  <span style={{ color: "var(--text-2)" }}>{name}</span>
                  <span style={{ color: "var(--text)", fontVariantNumeric: "tabular-nums" }}>{pct(share)}</span>
                </div>
                <div style={{ height: 4, borderRadius: 2, background: "var(--card2)", overflow: "hidden" }}>
                  <div style={{ width: `${Math.min(100, share * 100)}%`, height: "100%", background: "var(--accent)" }} />
                </div>
              </div>
            ))}
          </div>
        )
      ))}
    </div>
  );
}
