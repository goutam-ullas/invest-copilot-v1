"use client";

/**
 * GenericToolResult — verdict-first fallback renderer for any tool result
 * that doesn't have a bespoke rich card yet.
 *
 * Replaces the old `<pre>{JSON.stringify(result)}</pre>` dump that showed
 * non-professional users raw JSON (and worse, leaked internal LLM-directive
 * fields like `guidance`). Surfaces, in plain language:
 *   1. a verdict pill (view / recommendation / stance), if present
 *   2. a plain-English headline (summary / thesis / message …)
 *   3. a row of key numbers (conviction, target, upside …)
 *   4. labeled bull/bear/risk/catalyst sections, if present
 *   5. a freshness/caveat line
 *   6. raw data, collapsed behind a "Show data" toggle for the curious
 *
 * Field-driven and defensive — never throws on unexpected shapes; anything
 * it doesn't recognize falls into the collapsed raw section.
 */

import React, { useState } from "react";
import { sanePrice } from "@/lib/format";

type Tone = "good" | "warn" | "bad" | "muted";
const TONE_COLOR: Record<Tone, string> = {
  good: "var(--tone-good, #4ade80)",
  warn: "var(--tone-warn, #fbbf24)",
  bad: "var(--tone-bad, #f87171)",
  muted: "var(--muted)",
};

// Internal / directive / plumbing keys that must NEVER be shown to the user.
const HIDE_KEYS = new Set([
  "guidance", "type", "ok", "source", "today", "run_ts", "model_version",
  "depth", "symbol", "next_actions", "workflow_stage", "is_etf",
]);

const VERDICT_KEYS = ["view", "verdict", "recommendation", "stance", "signal", "rating"];
const HEADLINE_KEYS = [
  "headline", "summary", "thesis_one_liner", "thesis", "message",
  "interpretation", "narrative", "rationale", "conclusion", "plain_english",
];
// label-formatted numeric/short fields, in display order
const METRIC_FIELDS: { key: string; label: string; fmt: (v: any) => string }[] = [
  { key: "conviction_score", label: "Conviction", fmt: (v) => `${Math.round(num(v) ?? 0)}/100` },
  { key: "conviction", label: "Conviction", fmt: (v) => `${Math.round(num(v) ?? 0)}/100` },
  { key: "target_base", label: "Target", fmt: (v) => fmtMoney(v) },
  { key: "target_price", label: "Target", fmt: (v) => fmtMoney(v) },
  { key: "fair_value", label: "Fair value", fmt: (v) => fmtMoney(v) },
  { key: "expected_price", label: "Expected", fmt: (v) => fmtMoney(v) },
  { key: "upside_pct", label: "Upside", fmt: (v) => fmtPct(v) },
  { key: "risk_reward_ratio", label: "Risk/reward", fmt: (v) => `${(num(v) ?? 0).toFixed(1)}:1` },
  { key: "time_to_catalyst_days", label: "Catalyst in", fmt: (v) => `${Math.round(num(v) ?? 0)}d` },
];
// arrays of {title, body} | strings → labeled sections
const SECTION_FIELDS: { key: string; label: string; tone: Tone }[] = [
  { key: "bull_cases", label: "Bull case", tone: "good" },
  { key: "bear_cases", label: "Bear case", tone: "bad" },
  { key: "risks", label: "Risks", tone: "warn" },
  { key: "catalysts", label: "Catalysts", tone: "muted" },
];
const CAVEAT_KEYS = ["freshness", "caveat", "warning", "note"];

function num(v: unknown): number | null {
  if (v == null || v === "") return null;
  const n = typeof v === "number" ? v : Number(v);
  return Number.isFinite(n) ? n : null;
}
function fmtMoney(v: unknown): string {
  const n = num(v);
  if (n == null) return "—";
  return `$${n.toLocaleString(undefined, { maximumFractionDigits: n < 10 ? 2 : 0 })}`;
}
function fmtPct(v: unknown): string {
  const n = num(v);
  if (n == null) return "—";
  // Heuristic: |x|<=1.5 means a fraction (0.12 → 12%); else already percent.
  const pct = Math.abs(n) <= 1.5 ? n * 100 : n;
  return `${pct >= 0 ? "+" : ""}${pct.toFixed(1)}%`;
}

function verdictTone(v: string): Tone {
  const s = v.toUpperCase();
  if (/POSITIVE|BUY|BULL|STRONG|OUTPERFORM|OVERWEIGHT/.test(s)) return "good";
  if (/NEGATIVE|SELL|BEAR|WEAK|UNDERPERFORM|UNDERWEIGHT|AVOID/.test(s)) return "bad";
  return "muted";
}

function titleCase(key: string): string {
  return key.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

// Friendly copy for known graceful-failure reasons.
const REASON_COPY: Record<string, string> = {
  no_recent_verdict: "We haven't analyzed this symbol yet. Open its page to run a fresh analysis.",
  feature_disabled: "This analysis isn't available right now.",
};

type SectionItem = { title?: string; body?: string } | string;

export function GenericToolResult({ result }: { result: any }) {
  const [showRaw, setShowRaw] = useState(false);

  if (result == null) {
    return <div style={mutedLine}>No data.</div>;
  }
  if (typeof result === "string") {
    return <div style={{ fontSize: "0.82rem", color: "var(--text)", lineHeight: 1.5 }}>{result}</div>;
  }
  if (typeof result !== "object") {
    return <div style={{ fontSize: "0.82rem", color: "var(--text)" }}>{String(result)}</div>;
  }

  // Graceful failure (ok === false): show a friendly message, never `guidance`.
  if (result.ok === false) {
    const reason = result.reason && REASON_COPY[result.reason];
    const msg = reason || result.error || result.message || "This didn't complete.";
    return (
      <div style={{ fontSize: "0.82rem", color: "var(--text-2, var(--muted))", lineHeight: 1.5 }}>
        {msg}
      </div>
    );
  }

  const verdictKey = VERDICT_KEYS.find((k) => typeof result[k] === "string" && result[k]);
  const verdict = verdictKey ? String(result[verdictKey]) : null;

  const headlineKey = HEADLINE_KEYS.find((k) => typeof result[k] === "string" && result[k].trim());
  const headline = headlineKey ? String(result[headlineKey]).trim() : null;

  // Spot reference for the stress-price sanity guard — drop a scale-broken
  // `expected_price` (the AMD $13-vs-$522 defect) rather than show it as a metric.
  const refPrice = num(result.current_price) ?? num(result.price) ?? num(result.price_snapshot?.price) ?? null;
  const metrics = METRIC_FIELDS
    .filter((m) => result[m.key] != null && !(m.label === "Conviction" && metricsHasConviction(result, m.key)))
    .filter((m) => m.key !== "expected_price" || sanePrice(num(result.expected_price), refPrice) != null)
    .map((m) => ({ label: m.label, value: m.fmt(result[m.key]) }));

  const sections = SECTION_FIELDS
    .map((s) => ({ ...s, items: normalizeSection(result[s.key]) }))
    .filter((s) => s.items.length > 0);

  const caveatKey = CAVEAT_KEYS.find((k) => typeof result[k] === "string" && result[k]);
  const caveat = caveatKey ? String(result[caveatKey]) : null;

  // Whether we surfaced anything human-readable; if not, fall straight to raw.
  const renderedSomething = !!(verdict || headline || metrics.length || sections.length);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      {verdict && (
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <span
            style={{
              fontSize: "0.7rem",
              fontWeight: 700,
              letterSpacing: "0.04em",
              textTransform: "uppercase",
              color: TONE_COLOR[verdictTone(verdict)],
              border: `1px solid ${TONE_COLOR[verdictTone(verdict)] === "var(--muted)" ? "var(--border)" : TONE_COLOR[verdictTone(verdict)]}`,
              borderRadius: 5,
              padding: "2px 8px",
            }}
          >
            {verdict}
          </span>
          {verdictKey && verdictKey !== "view" && (
            <span style={{ fontSize: "0.66rem", color: "var(--muted)" }}>{titleCase(verdictKey)}</span>
          )}
        </div>
      )}

      {headline && (
        <div style={{ fontSize: "0.84rem", color: "var(--text)", lineHeight: 1.5, fontWeight: verdict ? 400 : 600 }}>
          {headline}
        </div>
      )}

      {metrics.length > 0 && (
        <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
          {metrics.map((m, i) => (
            <div
              key={i}
              style={{
                display: "flex",
                flexDirection: "column",
                gap: 1,
                padding: "4px 10px",
                background: "var(--bg-inset)",
                border: "1px solid var(--border-soft, var(--border))",
                borderRadius: 6,
              }}
            >
              <span className="rd-sechead" style={{ fontSize: "0.6rem", fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.04em", color: "var(--muted)" }}>
                {m.label}
              </span>
              <span className="rd-num" style={{ fontSize: "0.84rem", fontWeight: 700, color: "var(--text)", fontVariantNumeric: "tabular-nums" }}>
                {m.value}
              </span>
            </div>
          ))}
        </div>
      )}

      {sections.map((s) => (
        <div key={s.key} style={{ display: "flex", flexDirection: "column", gap: 3 }}>
          <span className="rd-sechead" style={{ fontSize: "0.64rem", fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.05em", color: TONE_COLOR[s.tone] }}>
            {s.label}
          </span>
          <ul style={{ margin: 0, paddingLeft: 16, display: "flex", flexDirection: "column", gap: 2 }}>
            {s.items.slice(0, 4).map((it, i) => (
              <li key={i} style={{ fontSize: "0.78rem", color: "var(--text-2, var(--text))", lineHeight: 1.45 }}>
                {typeof it === "string" ? it : (
                  <>
                    {it.title && <strong style={{ color: "var(--text)", fontWeight: 600 }}>{it.title}: </strong>}
                    {it.body}
                  </>
                )}
              </li>
            ))}
          </ul>
        </div>
      ))}

      {caveat && (
        <div style={{ fontSize: "0.68rem", color: "var(--muted)", fontStyle: "italic" }}>{caveat}</div>
      )}

      {/* Evidence on demand — raw payload tucked behind a toggle, with the
          internal/directive keys stripped out. */}
      <div>
        <button
          type="button"
          onClick={() => setShowRaw((v) => !v)}
          style={{
            fontSize: "0.66rem",
            fontWeight: 600,
            color: "var(--muted)",
            background: "transparent",
            border: "none",
            padding: 0,
            cursor: "pointer",
            fontFamily: "inherit",
          }}
        >
          {showRaw ? "▴ Hide data" : renderedSomething ? "▾ Show data" : "▾ Show details"}
        </button>
        {showRaw && (
          <pre
            style={{
              marginTop: 6,
              fontSize: "0.72rem",
              color: "var(--text-2, var(--muted))",
              whiteSpace: "pre-wrap",
              wordBreak: "break-word",
              maxHeight: 360,
              overflow: "auto",
              background: "var(--bg-inset)",
              padding: "8px 10px",
              borderRadius: 6,
              border: "1px solid var(--border-soft, var(--border))",
            }}
          >
            {JSON.stringify(stripInternal(result), null, 2)}
          </pre>
        )}
      </div>
    </div>
  );
}

// A conviction value can appear under both `conviction_score` and `conviction`;
// only render the first one present so we don't show it twice.
function metricsHasConviction(result: any, thisKey: string): boolean {
  return thisKey === "conviction" && result.conviction_score != null;
}

function normalizeSection(v: unknown): SectionItem[] {
  if (!v) return [];
  if (Array.isArray(v)) {
    return v
      .map((it): SectionItem | null => {
        if (typeof it === "string") return it;
        if (it && typeof it === "object") {
          const o = it as Record<string, any>;
          const title = o.title ?? o.label ?? o.name;
          const body = o.body ?? o.text ?? o.description ?? o.detail;
          if (title || body) return { title, body };
        }
        return null;
      })
      .filter((x): x is SectionItem => x != null);
  }
  if (typeof v === "string") return [v];
  return [];
}

function stripInternal(result: Record<string, any>): Record<string, any> {
  const out: Record<string, any> = {};
  for (const [k, v] of Object.entries(result)) {
    if (HIDE_KEYS.has(k)) continue;
    if (k.startsWith("_")) continue;
    if (k.endsWith("_json")) continue;
    out[k] = v;
  }
  return out;
}

const mutedLine: React.CSSProperties = { fontSize: "0.8rem", color: "var(--muted)" };
