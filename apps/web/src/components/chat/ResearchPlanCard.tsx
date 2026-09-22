"use client";

/**
 * ResearchPlanCard — inline renderer for the agentic flagship `run_research_plan`
 * tool. Dawo did the multi-step work in one call (screen → per-symbol verdicts →
 * portfolio fit → ranked allocation + phased entry plan); this card SHOWS THAT
 * WORK: a steps strip, a candidate verdict table (incl. skipped, with reasons),
 * the allocation (the hero), the phased schedule, portfolio-fit notes, and an
 * always-present research-not-advice disclaimer.
 *
 * Tokens only; color reserved for the LA view chips (genuine signal).
 */

import React from "react";
import { exportResearchPlan } from "@/lib/client";
import { Card } from "@/components/ds/Card";

type View = string | null | undefined;
type Candidate = {
  symbol: string; sector?: string; view?: View; conviction_score?: number | null;
  upside_pct?: number | null; risk_reward_ratio?: number | null; freshness?: string;
  verdict_age_days?: number | null; thesis_one_liner?: string; included?: boolean; skip_reason?: string;
};
type Alloc = {
  symbol: string; pct_of_plan: number; dollars?: number; conviction_score?: number | null;
  view?: View; upside_pct?: number | null; positioning_rationale?: string;
};
type Phase = { tranche: number; symbols: string[]; day_offset: number; note?: string };
type Step = { label: string; status?: string; note?: string };

export type ResearchPlanResult = {
  ok?: boolean;
  gated?: boolean; upgrade_feature?: string; user_message?: string;
  screen?: { query?: string; candidates_found?: number; criteria_summary?: string | null };
  steps?: Step[];
  candidates?: Candidate[];
  allocation?: Alloc[];
  cash_buffer_pct?: number;
  phasing?: Phase[] | null;
  portfolio_fit?: { current_hhi?: number | null; fills_gaps?: string[]; concentration_warnings?: string[] };
  overall_rationale?: string;
  objective?: string | null;
  amount_usd?: number | null;
  synthesis_source?: string;
  disclaimer?: string;
};

function viewColor(v: View): string {
  const u = (v || "").toUpperCase();
  return u === "POSITIVE" ? "var(--tone-good)" : u === "NEGATIVE" ? "var(--tone-bad)" : "var(--text-2)";
}
function pctStr(v?: number | null): string {
  if (v == null || !Number.isFinite(v)) return "—";
  const p = Math.abs(v) <= 1.5 ? v * 100 : v;
  return `${p >= 0 ? "+" : ""}${p.toFixed(0)}%`;
}
function money(v?: number | null): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return `$${Math.round(v).toLocaleString()}`;
}
const STEP_GLYPH: Record<string, string> = { done: "✓", running: "◐", skipped: "–" };

export function ResearchPlanCard({
  result, onOpenPanel,
}: {
  result: ResearchPlanResult;
  onOpenPanel?: () => void;
}) {
  const sub = "0.62rem", muted = "var(--muted)";

  // Pro-gated preview (show-don't-hide).
  if (result?.gated) {
    return (
      <Card gap={0} padding="12px 14px" style={{ borderRadius: 10 }}>
        <div className="rd-sechead" style={{ fontSize: sub, fontWeight: 700, letterSpacing: "0.06em", textTransform: "uppercase", color: muted, marginBottom: 6 }}>
          Research plan · Pro
        </div>
        <div style={{ fontSize: "0.82rem", color: "var(--text)", lineHeight: 1.45 }}>
          {result.user_message || "Building a full research plan is a Pro feature."}
        </div>
        <a href="/pricing" style={{ display: "inline-block", marginTop: 8, fontSize: "0.76rem", fontWeight: 600, color: "var(--accent)", textDecoration: "none" }}>
          Upgrade to Pro →
        </a>
      </Card>
    );
  }

  // Failed / unbuildable plan — surface the message instead of a blank card.
  if (result?.ok === false) {
    return (
      <Card gap={0} padding="12px 14px" style={{ borderRadius: 10 }}>
        <div className="rd-sechead" style={{ fontSize: sub, fontWeight: 700, letterSpacing: "0.06em", textTransform: "uppercase", color: muted, marginBottom: 6 }}>
          Research plan
        </div>
        <div style={{ fontSize: "0.82rem", color: "var(--text-2)", lineHeight: 1.45 }}>
          {result.user_message || "I couldn't build a research plan for that. Tell me the holding, ticker, or portfolio question you want researched."}
        </div>
      </Card>
    );
  }

  const alloc = result?.allocation || [];
  const cands = result?.candidates || [];
  const included = cands.filter((c) => c.included);
  const skipped = cands.filter((c) => !c.included);
  const maxPct = Math.max(1, ...alloc.map((a) => a.pct_of_plan || 0));
  const fit = result?.portfolio_fit;

  return (
    <Card gap={0} padding="0" style={{ borderRadius: 10, overflow: "hidden" }}>
      {/* Header */}
      <div style={{ padding: "11px 13px 8px", display: "flex", flexDirection: "column", gap: 4 }}>
        <div style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
          <span className="rd-sechead" style={{ fontSize: sub, fontWeight: 700, letterSpacing: "0.06em", textTransform: "uppercase", color: muted }}>
            Research plan
          </span>
          {result?.screen?.candidates_found != null && (
            <span style={{ fontSize: sub, color: muted }}>{result.screen.candidates_found} candidates · {included.length} analyzed</span>
          )}
          {result?.amount_usd ? (
            <span style={{ fontSize: sub, color: muted }}>· deploying {money(result.amount_usd)}</span>
          ) : null}
        </div>
        {result?.screen?.query && (
          <div style={{ fontSize: "0.78rem", color: "var(--text-2)" }}>
            “{result.screen.query}”{result.objective ? ` · ${result.objective}` : ""}
          </div>
        )}
      </div>

      {/* Shows-its-work steps */}
      {result?.steps && result.steps.length > 0 && (
        <div style={{ padding: "0 13px 8px", display: "flex", flexDirection: "column", gap: 3 }}>
          {result.steps.map((s, i) => (
            <div key={i} style={{ fontSize: "0.72rem", color: s.status === "skipped" ? muted : "var(--text-2)", display: "flex", gap: 6 }}>
              <span style={{ color: s.status === "done" ? "var(--tone-good)" : muted }}>{STEP_GLYPH[s.status || "done"] || "·"}</span>
              <span>{s.label}{s.note ? <span style={{ color: muted }}> — {s.note}</span> : null}</span>
            </div>
          ))}
        </div>
      )}

      {/* Allocation — the hero */}
      {alloc.length > 0 && (
        <div style={{ padding: "8px 13px", borderTop: "1px solid var(--border-soft, var(--border))" }}>
          <div className="rd-sechead" style={{ fontSize: sub, fontWeight: 700, letterSpacing: "0.05em", textTransform: "uppercase", color: muted, marginBottom: 6 }}>
            Suggested allocation{result?.cash_buffer_pct ? ` · ${result.cash_buffer_pct}% cash` : ""}
          </div>
          {alloc.map((a) => (
            <div key={a.symbol} style={{ marginBottom: 7 }}>
              <div style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
                <span style={{ fontWeight: 700, color: "var(--text)", minWidth: 52 }}>{a.symbol}</span>
                <span style={{ fontSize: "0.72rem", fontWeight: 600, color: viewColor(a.view) }}>{(a.view || "").toUpperCase()}</span>
                <span className="rd-num" style={{ marginLeft: "auto", fontVariantNumeric: "tabular-nums", fontWeight: 700, color: "var(--text)" }}>
                  {a.pct_of_plan?.toFixed(1)}%{a.dollars != null ? <span style={{ color: muted, fontWeight: 500 }}> · {money(a.dollars)}</span> : null}
                </span>
              </div>
              {/* weight bar */}
              <div style={{ height: 4, background: "var(--card2, var(--surface))", borderRadius: 3, marginTop: 3, overflow: "hidden" }}>
                <div style={{ width: `${((a.pct_of_plan || 0) / maxPct) * 100}%`, height: "100%", background: "var(--accent)", opacity: 0.7 }} />
              </div>
              {a.positioning_rationale && (
                <div style={{ fontSize: "0.7rem", color: muted, marginTop: 2, lineHeight: 1.4 }}>{a.positioning_rationale}</div>
              )}
            </div>
          ))}
        </div>
      )}

      {/* Phased entry */}
      {result?.phasing && result.phasing.length > 0 && (
        <div style={{ padding: "8px 13px", borderTop: "1px solid var(--border-soft, var(--border))" }}>
          <div className="rd-sechead" style={{ fontSize: sub, fontWeight: 700, letterSpacing: "0.05em", textTransform: "uppercase", color: muted, marginBottom: 4 }}>
            Phased entry
          </div>
          {result.phasing.map((p) => (
            <div key={p.tranche} style={{ fontSize: "0.74rem", color: "var(--text-2)", marginBottom: 2 }}>
              <strong style={{ color: "var(--text)" }}>Tranche {p.tranche}</strong>
              <span style={{ color: muted }}> · day +{p.day_offset}</span> · {p.symbols.join(", ")}
              {p.note ? <span style={{ color: muted }}> ({p.note})</span> : null}
            </div>
          ))}
        </div>
      )}

      {/* Candidate detail table */}
      {included.length > 0 && (
        <details style={{ padding: "6px 13px 8px", borderTop: "1px solid var(--border-soft, var(--border))" }}>
          <summary style={{ fontSize: "0.72rem", color: muted, cursor: "pointer" }}>
            How each candidate scored{skipped.length ? ` (+${skipped.length} not covered yet)` : ""}
          </summary>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.72rem", marginTop: 6 }}>
            <thead>
              <tr style={{ color: muted, textAlign: "left" }}>
                <th style={{ fontWeight: 600, padding: "3px 0" }}>Symbol</th>
                <th style={{ fontWeight: 600, padding: "3px 6px" }}>View</th>
                <th style={{ fontWeight: 600, padding: "3px 6px", textAlign: "right" }}>Conv.</th>
                <th style={{ fontWeight: 600, padding: "3px 6px", textAlign: "right" }}>Upside</th>
                <th style={{ fontWeight: 600, padding: "3px 0", textAlign: "right" }}>R/R</th>
              </tr>
            </thead>
            <tbody>
              {included.map((c) => (
                <tr key={c.symbol} style={{ borderTop: "1px solid var(--border-soft, var(--border))" }}>
                  <td style={{ padding: "3px 0", color: "var(--text)", fontWeight: 600 }}>{c.symbol}</td>
                  <td style={{ padding: "3px 6px", color: viewColor(c.view), fontWeight: 600 }}>{(c.view || "").toUpperCase()}</td>
                  <td className="rd-num" style={{ padding: "3px 6px", textAlign: "right", color: "var(--text-2)", fontVariantNumeric: "tabular-nums" }}>{c.conviction_score != null ? Math.round(c.conviction_score) : "—"}</td>
                  <td className="rd-num" style={{ padding: "3px 6px", textAlign: "right", color: "var(--text-2)", fontVariantNumeric: "tabular-nums" }}>{pctStr(c.upside_pct)}</td>
                  <td className="rd-num" style={{ padding: "3px 0", textAlign: "right", color: "var(--text-2)", fontVariantNumeric: "tabular-nums" }}>{c.risk_reward_ratio != null ? `${Number(c.risk_reward_ratio).toFixed(1)}:1` : "—"}</td>
                </tr>
              ))}
              {skipped.map((c) => (
                <tr key={c.symbol} style={{ borderTop: "1px solid var(--border-soft, var(--border))", opacity: 0.55 }}>
                  <td style={{ padding: "3px 0", color: "var(--text-2)" }}>{c.symbol}</td>
                  <td colSpan={4} style={{ padding: "3px 6px", color: muted, fontStyle: "italic" }}>{c.skip_reason || "skipped"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      )}

      {/* Portfolio fit + overall rationale */}
      {(fit?.fills_gaps?.length || fit?.concentration_warnings?.length || result?.overall_rationale) && (
        <div style={{ padding: "8px 13px", borderTop: "1px solid var(--border-soft, var(--border))", fontSize: "0.76rem", color: "var(--text-2)", lineHeight: 1.45 }}>
          {result?.overall_rationale && <div>{result.overall_rationale}</div>}
          {fit?.fills_gaps && fit.fills_gaps.length > 0 && (
            <div style={{ marginTop: 4, color: muted }}>Fills portfolio gaps: {fit.fills_gaps.join(", ")}</div>
          )}
          {fit?.concentration_warnings && fit.concentration_warnings.length > 0 && (
            <div style={{ marginTop: 2, color: "var(--tone-warn)" }}>{fit.concentration_warnings.join(" · ")}</div>
          )}
        </div>
      )}

      {(result?.allocation?.length || result?.candidates?.length) ? (
        <button
          type="button"
          onClick={() => { void exportResearchPlan(result).catch(() => {}); }}
          title="Download this research plan as a Markdown memo"
          style={{ display: "block", width: "100%", textAlign: "left", padding: "8px 13px",
            borderTop: "1px solid var(--border-soft, var(--border))", background: "transparent",
            border: "none", cursor: "pointer", fontFamily: "inherit", fontSize: "0.74rem", fontWeight: 600, color: "var(--text-2, var(--muted))" }}
        >
          ↓ Download plan (.md)
        </button>
      ) : null}

      {/* Disclaimer */}
      {result?.disclaimer && (
        <div style={{ padding: "7px 13px", borderTop: "1px solid var(--border-soft, var(--border))", fontSize: "0.66rem", color: muted, lineHeight: 1.4 }}>
          {result.disclaimer}
        </div>
      )}

      {onOpenPanel && (
        <button
          type="button"
          onClick={onOpenPanel}
          style={{ display: "block", width: "100%", textAlign: "left", padding: "8px 13px",
            borderTop: "1px solid var(--border-soft, var(--border))", background: "transparent",
            border: "none", cursor: "pointer", fontFamily: "inherit", fontSize: "0.74rem", fontWeight: 600, color: "var(--accent)" }}
        >
          Open in panel →
        </button>
      )}
    </Card>
  );
}
