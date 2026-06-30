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
import {
  Section as PSection,
  MetricGrid as PMetricGrid,
  RankedList as PRankedList,
  Chips as PChips,
  humanize as pHumanize,
  type Metric as PMetric,
  type RankedRow as PRankedRow,
} from "./toolPrimitives";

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
  { key: "bull_items", label: "Bull evidence", tone: "good" },
  { key: "bear_cases", label: "Bear case", tone: "bad" },
  { key: "bear_items", label: "Bear evidence", tone: "bad" },
  { key: "risks", label: "Risks", tone: "warn" },
  { key: "risk_factors", label: "Risk factors", tone: "warn" },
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

  // Auto-structure the remaining (unconsumed) fields into readable sections
  // instead of a raw-JSON dump. Computed once; reused for renderedSomething.
  const autoBlocks = buildAutoBlocks(result);

  // Whether we surfaced anything human-readable; if not, fall straight to raw.
  const renderedSomething = !!(verdict || headline || metrics.length || sections.length || autoBlocks.length);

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

      {/* Auto-structured remaining fields (long-tail tools w/o a bespoke card) */}
      <AutoSections blocks={autoBlocks} />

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
          const title = o.title ?? o.label ?? o.name ?? o.category ?? o.firm ?? o.drug;
          const body = o.body ?? o.text ?? o.description ?? o.detail ?? o.risk ?? o.thesis ?? o.rebuttal ?? o.reinforcement;
          if (title || body) return { title, body };
        }
        return null;
      })
      .filter((x): x is SectionItem => x != null);
  }
  if (typeof v === "string") return [v];
  return [];
}

// ─── Auto-structure (Phase 3, 2026-06-30) ───────────────────────────
// For long-tail tools without a bespoke card (sector flows, IPO family,
// superinvestor, supply-chain, market pulse, rankings, opportunities…),
// render the remaining structured fields as readable sections instead of
// dumping raw JSON. Purely additive: only consumes fields the recognized-
// field path above didn't already render. Defensive + bounded.

const CONSUMED_STATIC = new Set<string>([
  ...HIDE_KEYS,
  ...VERDICT_KEYS,
  ...HEADLINE_KEYS,
  "conviction_score", "conviction", "target_base", "target_price", "fair_value",
  "expected_price", "upside_pct", "risk_reward_ratio", "time_to_catalyst_days",
  "bull_cases", "bull_items", "bear_cases", "bear_items", "risks", "risk_factors", "catalysts",
  "freshness", "caveat", "warning", "note", "current_price", "price", "price_snapshot",
  "available", "count", "as_of", "today", "citation_guidance", "guidance", "methodology",
  "interpretation_guidance", "sector_benchmark_meta", "reason", "answer", "mode", "days",
  "direction", "ok", "error", "verification", "evidence_ledger_v2", "citations", "evidence_provenance",
]);

const MAX_AUTO_BLOCKS = 12;
const MAX_ROWS = 8;

function isPlainObject(v: unknown): v is Record<string, any> {
  return !!v && typeof v === "object" && !Array.isArray(v);
}
function isScalar(v: unknown): boolean {
  return v == null || typeof v === "number" || typeof v === "string" || typeof v === "boolean";
}
function allScalarLeaves(o: Record<string, any>): boolean {
  return Object.values(o).every(isScalar);
}

function fmtAuto(key: string, value: any): string {
  if (typeof value === "boolean") return value ? "Yes" : "No";
  const n = num(value);
  if (n != null && typeof value !== "string") {
    if (/pct|percent|upside|drawdown|margin|yield|_return$|^return|allocation|expansion/i.test(key)) return fmtPct(n);
    if (/usd|aum|proceeds|revenue_ttm|inflow|outflow|net_flow|burn_rate/i.test(key)) return fmtMoney(n);
    if (/^rank$|rotation_rank/i.test(key)) return `#${Math.round(n)}`;
    return n.toLocaleString(undefined, { maximumFractionDigits: 2 });
  }
  const s = String(value);
  return /^[a-z]+(_[a-z]+)+$/.test(s) ? titleCase(s) : s;
}

const PRIMARY_KEYS = ["symbol", "ticker", "company_name", "name", "investor_name", "investor", "firm", "drug", "sector", "country", "scenario", "title", "label", "category"];
function structPrimary(o: Record<string, any>): string {
  for (const k of PRIMARY_KEYS) if (o[k]) return String(o[k]);
  return "—";
}
const VALUE_KEYS: { keys: string[]; fmt: (v: number) => string }[] = [
  { keys: ["weight_pct", "weight", "upside_potential", "estimated_upside", "concentration_pct", "short_pct", "top3_customer_pct", "float_expansion_pct"], fmt: fmtPct },
  { keys: ["net_flow_usd", "position_value", "expected_proceeds", "revenue_ttm", "target_price"], fmt: fmtMoney },
  { keys: ["conviction", "score", "score_total", "stress_score", "quality_score", "portfolio_fit_score", "agreement_score"], fmt: (v) => v.toLocaleString(undefined, { maximumFractionDigits: 1 }) },
  { keys: ["rank", "rotation_rank"], fmt: (v) => `#${Math.round(v)}` },
];
function structValue(o: Record<string, any>): string | undefined {
  for (const group of VALUE_KEYS) {
    for (const k of group.keys) {
      const n = num(o[k]);
      if (n != null) return group.fmt(n);
    }
  }
  return undefined;
}
const SECONDARY_KEYS = ["view", "trend", "flow_direction", "recommendation", "primary_risk", "severity", "sentiment_trend", "status", "credibility", "sector", "industry", "consensus_rating", "regime", "thesis_short", "downside_scenario", "pricing_verdict"];
function structSecondary(o: Record<string, any>): string | undefined {
  const parts: string[] = [];
  for (const k of SECONDARY_KEYS) {
    const v = o[k];
    if (typeof v === "string" && v.trim() && !PRIMARY_KEYS.includes(k)) {
      let s = /^[a-z]+(_[a-z]+)+$/.test(v) ? titleCase(v) : v;
      if (s.length > 70) s = s.slice(0, 67) + "…";
      parts.push(s);
    }
    if (parts.length >= 2) break;
  }
  return parts.length ? parts.join(" · ") : undefined;
}

type AutoBlock =
  | { kind: "metrics"; key: string; label?: string; items: { label: string; value: string }[] }
  | { kind: "list"; key: string; label: string; rows: SectionItem[]; ranked: { primary: string; secondary?: string; value?: string }[]; extra: number }
  | { kind: "chips"; key: string; label: string; items: string[] };

function buildAutoBlocks(result: Record<string, any>, depth = 0): AutoBlock[] {
  const blocks: AutoBlock[] = [];
  for (const [key, value] of Object.entries(result)) {
    if (blocks.length >= MAX_AUTO_BLOCKS) break;
    if (depth === 0 && CONSUMED_STATIC.has(key)) continue;
    if (key.startsWith("_") || key.endsWith("_json")) continue;
    if (value == null || value === "") continue;

    if (Array.isArray(value)) {
      if (value.length === 0) continue;
      if (value.every((x) => typeof x === "string")) {
        blocks.push({ kind: "chips", key, label: titleCase(key), items: value.slice(0, 16) });
      } else if (value.some(isPlainObject)) {
        const rows = value.filter(isPlainObject).slice(0, MAX_ROWS).map((o) => ({
          primary: structPrimary(o),
          secondary: structSecondary(o),
          value: structValue(o),
        }));
        if (rows.some((r) => r.primary !== "—" || r.value || r.secondary)) {
          blocks.push({ kind: "list", key, label: titleCase(key), rows: [], ranked: rows, extra: Math.max(0, value.length - MAX_ROWS) });
        }
      }
      continue;
    }

    if (isPlainObject(value)) {
      if (allScalarLeaves(value)) {
        const items = Object.entries(value)
          .filter(([k, v]) => v != null && v !== "" && !k.startsWith("_") && isScalar(v))
          .slice(0, 8)
          .map(([k, v]) => ({ label: titleCase(k), value: fmtAuto(k, v) }));
        if (items.length) blocks.push({ kind: "metrics", key, label: titleCase(key), items });
      } else if (depth < 1) {
        // One level of recursion (e.g. symbol_intel.signals → per-signal grids).
        const nested = buildAutoBlocks(value, depth + 1);
        for (const b of nested) {
          if (blocks.length >= MAX_AUTO_BLOCKS) break;
          blocks.push({ ...b, label: b.label ? `${titleCase(key)} · ${b.label}` : titleCase(key) } as AutoBlock);
        }
      }
      continue;
    }

    // top-level scalar → fold into a single "Details" metrics block
    if (isScalar(value)) {
      let details = blocks.find((b): b is Extract<AutoBlock, { kind: "metrics" }> => b.kind === "metrics" && b.key === "__details");
      if (!details) {
        details = { kind: "metrics", key: "__details", label: undefined, items: [] };
        blocks.push(details);
      }
      if (details.items.length < 8) details.items.push({ label: titleCase(key), value: fmtAuto(key, value) });
    }
  }
  return blocks.filter((b) => (b.kind === "metrics" ? b.items.length : b.kind === "list" ? b.ranked.length : b.items.length) > 0);
}

function AutoSections({ blocks }: { blocks: AutoBlock[] }) {
  if (!blocks.length) return null;
  return (
    <>
      {blocks.map((b, i) => {
        if (b.kind === "metrics") {
          const items: PMetric[] = b.items.map((m) => ({ label: m.label, value: m.value, tone: "muted" }));
          return b.label ? (
            <PSection key={i} label={b.label}><PMetricGrid items={items} minTile={104} /></PSection>
          ) : (
            <PMetricGrid key={i} items={items} minTile={104} />
          );
        }
        if (b.kind === "chips") {
          return <PSection key={i} label={b.label}><PChips items={b.items} /></PSection>;
        }
        const rows: PRankedRow[] = b.ranked.map((r) => ({ primary: r.primary, secondary: r.secondary, value: r.value, valueTone: "muted" }));
        return (
          <PSection key={i} label={b.extra > 0 ? `${b.label} · +${b.extra} more` : b.label}>
            <PRankedList rows={rows} max={MAX_ROWS} />
          </PSection>
        );
      })}
    </>
  );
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
