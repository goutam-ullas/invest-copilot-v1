"use client";

/**
 * XeExplainCard — chat renderer for the Expectations-Engine interrogation tools
 * (XE UX Phase B, ship-dark). One card per tool `type`, REUSING the same
 * `symbol/hero/xe/*` components as the Brief hero so a number seen in chat is
 * byte-identical to the number on the panel:
 *   explain_priced_in                 → variant/answer + p_beat pill
 *   explain_fair_value_distribution   → FairValueBand
 *   explain_return_decomposition      → ExpectedReturnBar
 *   explain_scenario_drivers          → TriggerChips + per-scenario readout
 *   explain_driver_posterior          → mean ± sd + p_exceed
 *
 * The engine-authored answer line is always shown (the agent's own synthesis
 * carries the prose); the reused visual makes it concrete. Tokens only.
 * Returns null on a non-ok / no-engine result so the caller's friendly-message
 * path handles it (RiskToolResultCard's error/friendly pill).
 */
import React from "react";
import { FairValueBand } from "@/components/symbol/hero/xe/FairValueBand";
import { ExpectedReturnBar } from "@/components/symbol/hero/xe/ExpectedReturnBar";
import { TriggerChips } from "@/components/symbol/hero/xe/TriggerChips";

function pctText(x?: number | null, digits = 1): string {
  if (typeof x !== "number" || !Number.isFinite(x)) return "—";
  return `${x >= 0 ? "+" : ""}${(x * 100).toFixed(digits)}%`;
}

function AnswerLine({ text }: { text?: string | null }) {
  if (!text) return null;
  return (
    <p style={{ margin: 0, fontSize: "0.86rem", lineHeight: 1.5, color: "var(--text)" }}>
      {text}
    </p>
  );
}

function Eyebrow({ children }: { children: React.ReactNode }) {
  return (
    <div
      style={{
        fontSize: "0.6rem",
        fontWeight: 700,
        letterSpacing: "0.06em",
        textTransform: "uppercase",
        color: "var(--muted)",
      }}
    >
      {children}
    </div>
  );
}

function Shell({ children }: { children: React.ReactNode }) {
  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 12,
        padding: "12px 14px",
        background: "var(--card)",
        border: "1px solid var(--border)",
        borderRadius: 10,
      }}
    >
      {children}
    </div>
  );
}

export function XeExplainCard({ tool, result }: { tool: string; result: any }) {
  const r = result as any;
  if (!r || typeof r !== "object" || r.ok === false) return null;

  const symbol: string = r.symbol || "";

  if (tool === "explain_fair_value_distribution") {
    const q = r.quantiles || {};
    return (
      <Shell>
        <Eyebrow>{symbol} · fair-value distribution</Eyebrow>
        <AnswerLine text={r.answer} />
        <FairValueBand p10={q.p10} p50={q.p50} p90={q.p90} spot={r.spot} />
        {typeof r.p_beat_sector_pct === "number" && (
          <div style={{ fontSize: "0.74rem", color: "var(--text-2)" }}>
            {Math.round(r.p_beat_sector_pct)}% chance it beats its sector over the horizon.
          </div>
        )}
      </Shell>
    );
  }

  if (tool === "explain_return_decomposition") {
    const er = r.expected_return || {};
    return (
      <Shell>
        <Eyebrow>{symbol} · expected-return decomposition</Eyebrow>
        <AnswerLine text={r.answer} />
        <ExpectedReturnBar
          carry={er.carry}
          fundamental={er.fundamental}
          rerating={er.rerating}
          total={er.expected_return}
        />
      </Shell>
    );
  }

  if (tool === "explain_scenario_drivers") {
    const scenarios = Array.isArray(r.scenarios) ? r.scenarios : [];
    return (
      <Shell>
        <Eyebrow>{symbol} · scenario drivers</Eyebrow>
        <AnswerLine text={r.answer} />
        {scenarios.length > 0 && (
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            {scenarios.map((s: any, i: number) => (
              <div
                key={`${s.kind}-${i}`}
                style={{ display: "flex", gap: 8, alignItems: "baseline", flexWrap: "wrap" }}
              >
                <span
                  style={{
                    fontSize: "0.6rem",
                    fontWeight: 800,
                    textTransform: "uppercase",
                    color:
                      s.kind === "bear" ? "var(--tone-bad)"
                      : s.kind === "bull" ? "var(--tone-good)"
                      : "var(--text-2)",
                    minWidth: 34,
                  }}
                >
                  {s.kind}
                </span>
                <span style={{ fontSize: "0.78rem", color: "var(--text-2)" }}>
                  {s.dominant_driver ? `driven by ${s.dominant_driver}` : "mixed drivers"}
                  {s.driver_readout ? ` — ${s.driver_readout}` : ""}
                </span>
              </div>
            ))}
          </div>
        )}
        <TriggerChips scenarios={scenarios} />
      </Shell>
    );
  }

  if (tool === "explain_driver_posterior") {
    const p = r.posterior || {};
    return (
      <Shell>
        <Eyebrow>{symbol} · {r.label || r.driver} posterior</Eyebrow>
        <AnswerLine text={r.answer} />
        <div style={{ display: "flex", gap: 18, flexWrap: "wrap" }}>
          <Stat label="mean" value={pctText(p.mean)} />
          {typeof p.sd === "number" && <Stat label="± 1σ" value={pctText(p.sd, 2)} />}
          {typeof r.p_exceed === "number" && (
            <Stat label="beats base rate" value={`${Math.round(r.p_exceed * 100)}%`} />
          )}
        </div>
      </Shell>
    );
  }

  // explain_priced_in (and any other engine explain type) — answer + gap/pbeat
  return (
    <Shell>
      <Eyebrow>{symbol} · what&apos;s priced in</Eyebrow>
      <AnswerLine text={r.answer} />
      <div style={{ display: "flex", gap: 18, flexWrap: "wrap" }}>
        {typeof r.fv_vs_spot_gap === "number" && (
          <Stat
            label="fair value vs price"
            value={pctText(r.fv_vs_spot_gap)}
            tone={r.fv_vs_spot_gap >= 0 ? "good" : "bad"}
          />
        )}
        {typeof r.p_beat_sector_pct === "number" && (
          <Stat label="beats sector" value={`${Math.round(r.p_beat_sector_pct)}%`} />
        )}
      </div>
    </Shell>
  );
}

function Stat({
  label,
  value,
  tone,
}: {
  label: string;
  value: string;
  tone?: "good" | "bad";
}) {
  const color =
    tone === "good" ? "var(--tone-good)" : tone === "bad" ? "var(--tone-bad)" : "var(--text)";
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
      <span style={{ fontSize: "0.62rem", color: "var(--muted)" }}>{label}</span>
      <span style={{ fontSize: "0.9rem", fontWeight: 700, color, fontVariantNumeric: "tabular-nums" }}>
        {value}
      </span>
    </div>
  );
}

/** Tool names this card renders. */
export const XE_EXPLAIN_TOOLS = new Set<string>([
  "explain_priced_in",
  "explain_fair_value_distribution",
  "explain_driver_posterior",
  "explain_return_decomposition",
  "explain_scenario_drivers",
]);
