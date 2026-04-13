"use client";

import { useCallback, useEffect, useState } from "react";
import { analystResearch, stockForensic, stockCatalysts, stockComps, stockInsider, stockForwardModel, stockThesisHistory, fetchEtfReference, filingSentiment, fetchPriceSnapshot } from "@/lib/client";
import type { ForensicSignalsResponse, CatalystItem, FilingSentimentResponse, DebateOutput } from "@/lib/types";
import type { EtfReference } from "@/lib/client";
import { InfoTooltip } from "@/components/shared/InfoTooltip";
import { LoadingState } from "@/components/shared/LoadingState";
import { EtfResearchCard } from "./EtfResearchCard";
import { useFormat } from "@/lib/useFormat";
import { fmtCurrency, fmtDate } from "@/lib/format";
import { useAuth } from "@/providers/AuthProvider";
import UpgradeGate from "@/app/components/UpgradeGate";

// ── Helpers ──────────────────────────────────────────────────────────────────

function viewBadge(view: string) {
  const v = (view || "").toUpperCase();
  const colorMap: Record<string, string> = {
    POSITIVE: "var(--tone-good)", BUY: "var(--tone-good)",
    NEGATIVE: "var(--tone-bad)", SELL: "var(--tone-bad)",
  };
  const color = colorMap[v] || "var(--accent)";
  const label = v === "POSITIVE" ? "BUY" : v === "NEGATIVE" ? "SELL" : v || "HOLD";
  return (
    <span style={{ display: "inline-flex", padding: "4px 12px", borderRadius: 16, background: `${color}20`, border: `1px solid ${color}50`, color, fontSize: "0.72rem", fontWeight: 700, letterSpacing: "0.04em", textTransform: "uppercase" as const }}>
      {label}
    </span>
  );
}

function convictionBar(pct: number) {
  const color = pct >= 60 ? "var(--tone-good)" : pct >= 40 ? "var(--tone-warn)" : "var(--tone-bad)";
  const label = pct >= 75 ? "Very High" : pct >= 60 ? "High" : pct >= 40 ? "Moderate" : "Low";
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 10, marginTop: 6 }}>
      <div style={{ flex: 1, background: "rgba(255,255,255,0.08)", borderRadius: 4, height: 8, overflow: "hidden" }}>
        <div style={{ width: `${pct}%`, background: color, height: "100%", borderRadius: 4 }} />
      </div>
      <div style={{ fontSize: "1.1rem", fontWeight: 700, color, minWidth: 36, textAlign: "right" }}>{pct}%</div>
      <div style={{ fontSize: "0.72rem", color, fontWeight: 600, letterSpacing: "0.06em", textTransform: "uppercase" as const, minWidth: 64 }}>{label}</div>
    </div>
  );
}

function fmtMktCap(v: number | null | undefined, cc?: (n: number) => string): string {
  if (!v || v <= 0) return "\u2014";
  if (cc) return cc(v);
  if (v >= 1e12) return `\$${(v / 1e12).toFixed(2)}T`;
  if (v >= 1e9) return `\$${(v / 1e9).toFixed(1)}B`;
  if (v >= 1e6) return `\$${(v / 1e6).toFixed(0)}M`;
  return `\$${v.toFixed(0)}`;
}

function signalLabel(v: any): { text: string; positive: boolean | null } {
  if (v == null) return { text: "\u2014", positive: null };
  // Object with explicit positive field from API
  if (typeof v === "object" && "positive" in v) {
    const text = String(v.value || v.label || v.score || "—");
    return { text, positive: v.positive };
  }
  const POSITIVE = ["strong", "healthy", "growing", "positive", "improving", "stable", "good", "clean", "raised", "bullish", "high", "expanding", "solid", "robust", "favorable"];
  const NEGATIVE = ["weak", "declining", "negative", "deteriorating", "poor", "flag", "lowered", "bearish", "low", "shrinking", "concern", "risk", "warning", "stressed", "risky"];
  if (typeof v === "string") {
    if (v === "unknown") return { text: "Insufficient data", positive: null };
    const lc = v.toLowerCase();
    const pos = POSITIVE.some(w => lc.includes(w));
    const neg = NEGATIVE.some(w => lc.includes(w));
    return { text: v, positive: pos ? true : neg ? false : null };
  }
  if (typeof v === "object") {
    const label = String(v.label || v.value || "unknown");
    if (label === "unknown") return { text: "Insufficient data", positive: null };
    const lc = label.toLowerCase();
    const pos = POSITIVE.some(w => lc.includes(w));
    const neg = NEGATIVE.some(w => lc.includes(w));
    return { text: label, positive: pos ? true : neg ? false : null };
  }
  return { text: String(v), positive: null };
}

function scoreColor(score: number | null | undefined): string {
  if (score == null) return "var(--muted)";
  if (score >= 70) return "var(--tone-good)";
  if (score >= 50) return "var(--tone-warn)";
  return "var(--tone-bad)";
}

// ── Sub-components ───────────────────────────────────────────────────────────

function Section({ title, children }: { title: React.ReactNode; children: React.ReactNode }) {
  return (
    <div style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 14, padding: "22px 24px", marginBottom: 14 }}>
      {title && <div style={{ fontSize: "0.72rem", letterSpacing: "0.08em", textTransform: "uppercase" as const, color: "var(--muted)", fontWeight: 600, marginBottom: 14 }}>{title}</div>}
      {children}
    </div>
  );
}

function MetricCell({ label, value }: { label: string; value: string }) {
  return (
    <div style={{ background: "rgba(255,255,255,0.04)", borderRadius: 8, padding: "12px 14px", textAlign: "center" as const }}>
      <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 4 }}>{label}</div>
      <div style={{ fontSize: "0.95rem", fontWeight: 600, color: "var(--text)" }}>{value}</div>
    </div>
  );
}

function SignalRow({ label, signal }: { label: string; signal: { text: string; positive: boolean | null } }) {
  const color = signal.positive === true ? "var(--tone-good)" : signal.positive === false ? "var(--tone-bad)" : "var(--tone-warn)";
  const dot = "\u25cf";
  return (
    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "10px 0", borderBottom: "1px solid var(--border)" }}>
      <div style={{ fontSize: "0.84rem", color: "var(--text)", fontWeight: 500 }}>{label}</div>
      <div style={{ display: "flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
        <span style={{ fontSize: "0.88rem", fontWeight: 600, color }}>{signal.text}</span>
        <span style={{ fontSize: "0.65rem", color }}>{dot}</span>
      </div>
    </div>
  );
}

function ScoreCell({ label, value }: { label: string; value: number | string | null | undefined }) {
  const num = typeof value === "number" ? value : (typeof value === "string" ? parseFloat(value) : null);
  const display = num != null && !isNaN(num) ? Math.round(num).toString() : "\u2014";
  return (
    <div style={{ textAlign: "center" as const, padding: "10px 8px" }}>
      <div style={{ fontSize: "1.5rem", fontWeight: 700, color: scoreColor(num), letterSpacing: "-0.02em" }}>{display}</div>
      <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 4, letterSpacing: "0.04em" }}>{label}</div>
    </div>
  );
}

// ── Types for API response ──────────────────────────────────────────────────

interface BullBearCase {
  title: string;
  body: string;
}

interface ResearchResponse {
  research: any;
  narrative: {
    summary: string;
    thesis: string;
    risks: string;
    quotes: any[];
    catalysts: string[];
    red_flags: string[];
    bull_cases: BullBearCase[];
    bear_cases: BullBearCase[];
  };
  signals: any;
  facts: any;
  price_snapshot: any;
  target_range: any;
  upside_pct: number | null;
  why_now: string;
  scenarios: any;
  monitoring: any;
  scorecard: any;
  forensic: any;
  valuation: any;
  debate: DebateOutput | null;
}

// ── Main Component ───────────────────────────────────────────────────────────

export function StockResearchCard({ symbol }: { symbol: string }) {
  const { fmtC, fmtCC } = useFormat();
  const { planTier } = useAuth();
  const [data, setData] = useState<ResearchResponse | null>(null);
  const [forensic, setForensic] = useState<ForensicSignalsResponse | null>(null);
  const [catalysts, setCatalysts] = useState<CatalystItem[]>([]);
  const [etfRef, setEtfRef] = useState<EtfReference | null>(null);
  const [sentiment, setSentiment] = useState<FilingSentimentResponse | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    Promise.allSettled([
      analystResearch(symbol),
      stockForensic(symbol),
      stockCatalysts(symbol),
      fetchEtfReference(symbol),
      filingSentiment(symbol),
    ]).then(([r, f, c, e, s]) => {
      const resData = r.status === "fulfilled" ? r.value as any : null;
      setData(resData);
      setForensic(f.status === "fulfilled" ? f.value : null);
      setCatalysts(c.status === "fulfilled" ? (Array.isArray(c.value) ? c.value : []) : []);
      setEtfRef(e.status === "fulfilled" ? e.value : null);
      setSentiment(s.status === "fulfilled" ? s.value : null);
      setLoading(false);

      // Fallback: if key metrics (beta, 52w) are missing, fetch standalone price snapshot
      const ps = resData?.price_snapshot || resData?.research?.price_snapshot || {};
      if (resData?.research && ps.beta == null && ps["52w_high"] == null) {
        fetchPriceSnapshot(symbol).then((snap) => {
          if (snap?.ok && snap.price_snapshot) {
            setData((prev: any) => prev ? { ...prev, price_snapshot: { ...ps, ...snap.price_snapshot } } : prev);
          }
        }).catch(() => {});
      }
    });
  }, [symbol]);

  if (loading) {
    return <LoadingState message={`Analyzing ${symbol}...`} variant="card" showProgress />;
  }

  if (!data?.research) {
    return (
      <div style={{ padding: 40, textAlign: "center", color: "var(--muted)" }}>
        <div style={{ fontSize: "1.1rem", fontWeight: 600, marginBottom: 8 }}>No research available</div>
        <div style={{ fontSize: "0.88rem" }}>Analysis for {symbol} hasn't been generated yet. Ask Dawo to analyze it.</div>
      </div>
    );
  }

  const research = data.research;
  const narrative = data.narrative || {} as any;
  const ck = research.checklist_json || {};
  const price = data.price_snapshot?.price || research.price_snapshot?.price;
  const target = data.target_range || research.target_range;
  const upside = data.upside_pct ?? research.upside_pct;
  const conviction = research.conviction ?? null;
  const _mergedSignals = data.signals || ck.signals_merged || {};
  // Enrich with checklist-level signals not included in the 4-key merge (momentum, sector momentum)
  const signals: Record<string, any> = {
    ..._mergedSignals,
    ...(!_mergedSignals.price_momentum_signal && ck.price_momentum_signal ? { price_momentum_signal: ck.price_momentum_signal } : {}),
    ...(!_mergedSignals.sector_momentum_signal && ck.sector_momentum_signal ? { sector_momentum_signal: ck.sector_momentum_signal } : {}),
  };
  const scorecard = data.scorecard || {};

  // Valuation metrics — merge all sources: valuation (backfilled) > price_snapshot > checklist
  // Filter out null/undefined values so higher-priority sources don't clobber valid data
  // from lower-priority sources (e.g. valuation_metrics.beta=null shouldn't overwrite price_snapshot.beta)
  const _nonNull = (obj: Record<string, any>) => Object.fromEntries(Object.entries(obj).filter(([, v]) => v != null));
  const val = data.valuation || ck.valuation || {};
  const ps = data.price_snapshot || research.price_snapshot || {};
  const allMetrics: Record<string, any> = { ..._nonNull(ck), ..._nonNull(ps), ..._nonNull(val) };

  const mktCap = allMetrics.market_cap;
  const beta = allMetrics.beta;
  const high52 = allMetrics["52w_high"];
  const low52 = allMetrics["52w_low"];
  const divYield = allMetrics.div_yield;
  const metrics = [
    { label: "Fwd P/E", value: val.pe_fwd ? `${Number(val.pe_fwd).toFixed(1)}x` : "\u2014" },
    { label: "EV/EBITDA", value: val.ev_ebitda ? `${Number(val.ev_ebitda).toFixed(1)}x` : "\u2014" },
    { label: "FCF Yield", value: val.fcf_yield && Number(val.fcf_yield) !== 0 ? `${(Number(val.fcf_yield) * 100).toFixed(1)}%` : "\u2014" },
    { label: "Mkt Cap", value: fmtMktCap(mktCap, fmtCC) },
    { label: "Beta", value: beta ? Number(beta).toFixed(2) : "\u2014" },
    { label: "52w High", value: high52 ? fmtC(Number(high52)) : "\u2014" },
    { label: "52w Low", value: low52 ? fmtC(Number(low52)) : "\u2014" },
    { label: "Div Yield", value: divYield ? `${Number(divYield).toFixed(1)}%` : "\u2014" },
  ];

  // Signal rows
  const signalRows = [
    { label: "Revenue trend", signal: signalLabel(signals.revenue_trend) },
    { label: "Profitability / FCF", signal: signalLabel(signals.profitability_fcf) },
    { label: "Balance sheet", signal: signalLabel(signals.balance_sheet) },
    { label: "Guidance outlook", signal: signalLabel(signals.guidance_outlook) },
    { label: "Momentum", signal: signalLabel(signals.momentum || signals.price_momentum_signal) },
  ];

  // Quotes from narrative or checklist
  const quotes = narrative.quotes || ck.quotes || [];

  // Thesis text + risks
  const thesisText = narrative.thesis || research.thesis || "";
  const risksText = narrative.risks || research.risks || "";
  const whyNow = data.why_now || research.why_now || "";

  // Bull/bear cases — normalize strings to {title, body} objects, then filter
  const normalizeCases = (raw: any[]): BullBearCase[] =>
    raw
      .map((c: any) => (typeof c === "string" ? { title: "", body: c } : c))
      .filter((c: any) => c?.title?.trim?.() || c?.body?.trim?.());

  let bullCases: BullBearCase[] = normalizeCases(narrative.bull_cases || ck.bull_cases || []);
  let bearCases: BullBearCase[] = normalizeCases(narrative.bear_cases || ck.bear_cases || []);

  // Debate agent output (active_coverage only)
  const debate: DebateOutput | null = data.debate || ck.debate || null;

  // Fallback: extract bull/bear from debate adjudication if top-level cases empty
  if (!bullCases.length && debate?.adjudication?.bull_cases) {
    bullCases = normalizeCases(debate.adjudication.bull_cases);
  }
  if (!bearCases.length && debate?.adjudication?.bear_cases) {
    bearCases = normalizeCases(debate.adjudication.bear_cases);
  }

  // Scenarios
  const scenarios = data.scenarios || ck.scenarios;

  // Monitoring
  const monitoring = data.monitoring || ck.monitoring;

  // Forensic — prefer inline from API, fallback to separate fetch
  const forensicData = data.forensic || (forensic ? { beneish_m: forensic.beneish_m, beneish_flag: forensic.beneish_flag, piotroski_f: forensic.piotroski_f, accruals_ratio: forensic.accruals_ratio } : null);

  // Route ALL ETFs to dedicated EtfResearchCard for ETF-native analysis
  if (etfRef) {
    return <EtfResearchCard symbol={symbol} />;
  }

  return (
    <div>
      {/* Header */}
      <Section title="">
        <div style={{ display: "flex", flexWrap: "wrap", gap: 20, alignItems: "flex-start", justifyContent: "space-between" }}>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 12, marginBottom: 6 }}>
              <div style={{ fontSize: "1.5rem", fontWeight: 700, letterSpacing: "-0.02em" }}>{research.name || symbol}</div>
              <div style={{ fontSize: "0.85rem", color: "var(--muted)", fontWeight: 500 }}>{symbol}</div>
            </div>
            {price && (
              <div style={{ fontSize: "2rem", fontWeight: 700, letterSpacing: "-0.03em", marginBottom: 8 }}>
                {fmtC(Number(price))}
              </div>
            )}
            {viewBadge(research.view || "NEUTRAL")}
          </div>
          <div style={{ minWidth: 200 }}>
            <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 6, letterSpacing: "0.08em", textTransform: "uppercase" as const, fontWeight: 600 }}>Conviction</div>
            {conviction != null ? convictionBar(conviction) : <div style={{ fontSize: "0.84rem", color: "var(--muted)" }}>—</div>}
            {((scenarios?.bear?.price || scenarios?.base?.price) || (target && (target.target_low || target.target_base))) && (
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 8, marginTop: 16 }}>
                {[
                  { label: "Bear", val: scenarios?.bear?.price ?? target?.target_low, color: "var(--tone-bad)" },
                  { label: "Base", val: scenarios?.base?.price ?? target?.target_base, color: "var(--accent)" },
                  { label: "Bull", val: scenarios?.bull?.price ?? target?.target_high, color: "var(--tone-good)" },
                ].map((t) => (
                  <div key={t.label} style={{ textAlign: "center" as const }}>
                    <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 2 }}>{t.label}</div>
                    <div style={{ fontSize: "0.95rem", fontWeight: 700, color: t.color }}>
                      {t.val ? fmtC(Number(t.val), undefined, { maximumFractionDigits: 0, minimumFractionDigits: 0 }) : "\u2014"}
                    </div>
                  </div>
                ))}
              </div>
            )}
            {upside != null && (
              <div style={{ fontSize: "0.78rem", color: "var(--muted)", textAlign: "center" as const, marginTop: 8 }}>
                Upside: <span style={{ color: Number(upside) >= 0 ? "var(--tone-good)" : "var(--tone-bad)", fontWeight: 600 }}>
                  {Number(upside) >= 0 ? "+" : ""}{Number(upside).toFixed(1)}%
                </span>
              </div>
            )}
          </div>
        </div>
      </Section>

      {/* Thesis */}
      {thesisText && (
        <Section title="Investment thesis">
          {thesisText.split("\n").map((line: string, i: number) => (
            <p key={i} style={{ fontSize: "0.91rem", lineHeight: 1.7, color: "var(--text)", margin: "0 0 10px" }}>
              {line}
            </p>
          ))}
          {whyNow && (
            <div style={{ padding: "12px 16px", background: "var(--accent-subtle)", borderRadius: 8, border: "1px solid rgba(91,143,185,0.18)", marginTop: 12 }}>
              <div style={{ fontSize: "0.72rem", color: "var(--accent)", fontWeight: 700, letterSpacing: "0.1em", textTransform: "uppercase" as const, marginBottom: 5 }}>Why now</div>
              <div style={{ fontSize: "0.87rem", color: "var(--text)", lineHeight: 1.6 }}>{whyNow}</div>
            </div>
          )}
        </Section>
      )}

      {/* Scenarios */}
      {scenarios && (scenarios.bear || scenarios.base || scenarios.bull) && (
        <Section title="Scenarios">
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 12 }}>
            {[
              { key: "bear", label: "Bear", color: "var(--tone-bad)", scenario: scenarios.bear },
              { key: "base", label: "Base", color: "var(--accent)", scenario: scenarios.base },
              { key: "bull", label: "Bull", color: "var(--tone-good)", scenario: scenarios.bull },
            ].map(({ key, label, color, scenario }) => scenario && (
              <div key={key} style={{ background: `${color}08`, border: `1px solid ${color}25`, borderRadius: 8, padding: "14px 12px" }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
                  <div style={{ fontSize: "0.72rem", color, fontWeight: 700, letterSpacing: "0.08em", textTransform: "uppercase" as const }}>{label}</div>
                  {scenario.weight != null && (
                    <div style={{ fontSize: "0.78rem", color, fontWeight: 600 }}>{Math.round(scenario.weight * 100)}%</div>
                  )}
                </div>
                {scenario.price != null && (
                  <div style={{ fontSize: "1.1rem", fontWeight: 700, color, marginBottom: 6 }}>{fmtC(Number(scenario.price), undefined, { maximumFractionDigits: 0, minimumFractionDigits: 0 })}</div>
                )}
                {scenario.trigger && (
                  <div style={{ fontSize: "0.78rem", color: "var(--muted)", lineHeight: 1.5 }}>{scenario.trigger}</div>
                )}
              </div>
            ))}
          </div>
        </Section>
      )}

      {/* Bull & Bear Cases — only standalone when no debate (debate section renders them with richer context) */}
      {(bullCases.length > 0 || bearCases.length > 0) && !debate && (
        <Section title="Bull & bear cases">
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 20 }}>
            {bullCases.length > 0 && (
              <div>
                <div style={{ fontSize: "0.72rem", color: "var(--tone-good)", fontWeight: 600, letterSpacing: "0.08em", textTransform: "uppercase" as const, marginBottom: 12 }}>Bull cases</div>
                {bullCases.map((c, i) => (
                  <div key={i} style={{ marginBottom: 14 }}>
                    <div style={{ display: "flex", gap: 6, alignItems: "flex-start" }}>
                      <span style={{ color: "var(--tone-good)", fontSize: "0.72rem", marginTop: 3, flexShrink: 0 }}>{"\u25b2"}</span>
                      <div>
                        {c.title?.trim() && <div style={{ fontSize: "0.84rem", fontWeight: 600, color: "var(--text)", marginBottom: 3 }}>{c.title}</div>}
                        <div style={{ fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.55 }}>{c.body}</div>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
            {bearCases.length > 0 && (
              <div>
                <div style={{ fontSize: "0.72rem", color: "var(--tone-bad)", fontWeight: 600, letterSpacing: "0.08em", textTransform: "uppercase" as const, marginBottom: 12 }}>Bear cases</div>
                {bearCases.map((c, i) => (
                  <div key={i} style={{ marginBottom: 14 }}>
                    <div style={{ display: "flex", gap: 6, alignItems: "flex-start" }}>
                      <span style={{ color: "var(--tone-bad)", fontSize: "0.72rem", marginTop: 3, flexShrink: 0 }}>{"\u25bc"}</span>
                      <div>
                        {c.title?.trim() && <div style={{ fontSize: "0.84rem", fontWeight: 600, color: "var(--text)", marginBottom: 3 }}>{c.title}</div>}
                        <div style={{ fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.55 }}>{c.body}</div>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </Section>
      )}

      {/* Debate Analysis — only renders for active_coverage symbols */}
      {debate && debate.adjudication && (
        <Section title="Debate analysis">
          {/* Probability gauge */}
          {debate.adjudication.probability_bull != null && (() => {
            const pct = Math.round(debate.adjudication.probability_bull * 100);
            const bearPct = 100 - pct;
            return (
              <div style={{ marginBottom: 18 }}>
                <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
                  <span style={{ fontSize: "0.72rem", color: "var(--tone-good)", fontWeight: 600, letterSpacing: "0.06em", textTransform: "uppercase" as const }}>Bull {pct}%</span>
                  <span style={{ fontSize: "0.72rem", color: "var(--tone-bad)", fontWeight: 600, letterSpacing: "0.06em", textTransform: "uppercase" as const }}>Bear {bearPct}%</span>
                </div>
                <div style={{ display: "flex", height: 8, borderRadius: 4, overflow: "hidden", background: "rgba(248,113,113,0.25)" }}>
                  <div style={{ width: `${pct}%`, background: "linear-gradient(90deg, rgba(74,222,128,0.7), rgba(74,222,128,0.3))", borderRadius: "4px 0 0 4px" }} />
                </div>
              </div>
            );
          })()}

          {/* Bull/bear cases — use pre-normalized bullCases/bearCases (handles strings + objects) */}
          {(() => {
            // Use already-normalized bullCases/bearCases from top-level (line 271-282)
            // which handles both string[] and {title,body}[] formats via normalizeCases()
            const adj = debate.adjudication;
            const bullItems = bullCases.length
              ? bullCases
              : adj.why_bull_wins
                ? [{ title: "Bull case", body: adj.why_bull_wins }]
                : null;
            const bearItems = bearCases.length
              ? bearCases
              : adj.why_bear_wins
                ? [{ title: "Bear case", body: adj.why_bear_wins }]
                : null;
            if (!bullItems && !bearItems) return null;
            return (
              <div style={{ display: "grid", gridTemplateColumns: bullItems && bearItems ? "1fr 1fr" : "1fr", gap: 12, marginBottom: 18 }}>
                {bullItems && (
                  <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                    {bullItems.map((c, i) => (
                      <div key={i} style={{ padding: "12px 14px", background: "rgba(74,222,128,0.05)", border: "1px solid rgba(74,222,128,0.15)", borderRadius: 8 }}>
                        <div style={{ fontSize: "0.72rem", color: "var(--tone-good)", fontWeight: 600, letterSpacing: "0.06em", textTransform: "uppercase" as const, marginBottom: 8 }}>{c.title || "Bull case"}</div>
                        {c.body && <div style={{ fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.55 }}>{c.body}</div>}
                      </div>
                    ))}
                  </div>
                )}
                {bearItems && (
                  <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                    {bearItems.map((c, i) => (
                      <div key={i} style={{ padding: "12px 14px", background: "rgba(248,113,113,0.05)", border: "1px solid rgba(248,113,113,0.15)", borderRadius: 8 }}>
                        <div style={{ fontSize: "0.72rem", color: "var(--tone-bad)", fontWeight: 600, letterSpacing: "0.06em", textTransform: "uppercase" as const, marginBottom: 8 }}>{c.title || "Bear case"}</div>
                        {c.body && <div style={{ fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.55 }}>{c.body}</div>}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            );
          })()}

          {/* Key disagreements */}
          {debate.adjudication.key_disagreements && debate.adjudication.key_disagreements.length > 0 && (
            <div style={{ marginBottom: 18 }}>
              <div style={{ fontSize: "0.72rem", color: "var(--accent)", fontWeight: 600, letterSpacing: "0.06em", textTransform: "uppercase" as const, marginBottom: 10 }}>Key disagreements</div>
              {debate.adjudication.key_disagreements.map((d, i) => (
                <div key={i} style={{ display: "flex", gap: 8, alignItems: "flex-start", marginBottom: 8 }}>
                  <span style={{ color: "var(--accent)", fontSize: "0.65rem", marginTop: 4, flexShrink: 0 }}>{"\u25c6"}</span>
                  <span style={{ fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.55 }}>{d}</span>
                </div>
              ))}
            </div>
          )}

          {/* Primary risk callout */}
          {debate.adjudication.primary_risk && (
            <div style={{ padding: "10px 14px", background: "rgba(248,113,113,0.06)", border: "1px solid rgba(248,113,113,0.15)", borderRadius: 8, display: "flex", gap: 8, alignItems: "flex-start" }}>
              <span style={{ fontSize: "0.9rem", flexShrink: 0 }}>{"\u26a0\ufe0f"}</span>
              <div>
                <div style={{ fontSize: "0.72rem", color: "var(--tone-bad)", fontWeight: 600, letterSpacing: "0.06em", textTransform: "uppercase" as const, marginBottom: 4 }}>Key risk to thesis</div>
                <div style={{ fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.55 }}>{debate.adjudication.primary_risk}</div>
              </div>
            </div>
          )}
        </Section>
      )}

      {/* Risks (legacy format or when bear_cases unavailable) */}
      {risksText && bearCases.length === 0 && (
        <Section title="Risk factors">
          {risksText.split("\n").map((line: string, i: number) => (
            <p key={i} style={{ fontSize: "0.88rem", lineHeight: 1.65, color: "var(--muted)", margin: "0 0 8px" }}>
              {line}
            </p>
          ))}
        </Section>
      )}

      {/* Scorecard */}
      {Object.keys(scorecard).length > 0 && (
        <Section title="Scorecard">
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(80px, 1fr))", gap: 8 }}>
            {scorecard.composite_score != null && <ScoreCell label="Composite" value={scorecard.composite_score} />}
            {scorecard.quality_score != null && <ScoreCell label="Quality" value={scorecard.quality_score} />}
            {scorecard.valuation_score != null && <ScoreCell label="Valuation" value={scorecard.valuation_score} />}
            {scorecard.risk_score != null && <ScoreCell label="Risk" value={scorecard.risk_score} />}
            {scorecard.data_quality_score != null && <ScoreCell label="Evidence" value={scorecard.data_quality_score} />}
            {scorecard.momentum_3m != null && (
              <div style={{ textAlign: "center" as const, padding: "10px 8px" }}>
                <div style={{ fontSize: "1.5rem", fontWeight: 700, color: Number(scorecard.momentum_3m) >= 0 ? "var(--tone-good)" : "var(--tone-bad)", letterSpacing: "-0.02em" }}>
                  {Number(scorecard.momentum_3m) >= 0 ? "+" : ""}{Number(scorecard.momentum_3m).toFixed(1)}%
                </div>
                <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 4, letterSpacing: "0.04em" }}>Momentum</div>
              </div>
            )}
          </div>
        </Section>
      )}

      {/* Key Metrics */}
      <Section title="Key metrics">
        <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 12 }}>
          {metrics.map((m) => <MetricCell key={m.label} {...m} />)}
        </div>
      </Section>

      {/* Financial Signals */}
      <Section title="Financial signals">
        {signalRows.map((s) => <SignalRow key={s.label} {...s} />)}
      </Section>

      {/* Evidence Quotes */}
      {quotes.length > 0 && (
        <Section title="Supporting evidence">
          {quotes.slice(0, 3).map((q: any, i: number) => (
            <div key={i} style={{ padding: "14px 0", borderBottom: i < Math.min(quotes.length, 3) - 1 ? "1px solid var(--border)" : "none" }}>
              {q.quote && (
                <blockquote style={{ margin: "0 0 10px", padding: "0 0 0 14px", borderLeft: "3px solid rgba(91,143,185,0.4)", fontSize: "0.85rem", color: "var(--text)", lineHeight: 1.65, fontStyle: "italic" }}>
                  {q.quote}
                </blockquote>
              )}
              {q.why_it_matters && (
                <div style={{ display: "flex", gap: 8, alignItems: "flex-start" }}>
                  <span style={{ color: "var(--accent)", fontSize: "0.72rem", fontWeight: 700, marginTop: 1, flexShrink: 0 }}>INSIGHT</span>
                  <span style={{ fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.55 }}>{q.why_it_matters}</span>
                </div>
              )}
            </div>
          ))}
        </Section>
      )}

      {/* Forensic Health */}
      {forensicData && (forensicData.beneish_m != null || forensicData.piotroski_f != null) && (
        <Section title="Forensic health check">
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14 }}>
            <div style={{ padding: "14px 16px", background: forensicData.beneish_flag ? "rgba(248,113,113,0.06)" : "rgba(74,222,128,0.06)", border: `1px solid ${forensicData.beneish_flag ? "rgba(248,113,113,0.2)" : "rgba(74,222,128,0.2)"}`, borderRadius: 8 }}>
              <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 2 }}>Beneish M-Score<InfoTooltip text="Detects potential earnings manipulation using 8 financial ratios from annual filings. Score > −2.22 flags higher risk. Source: SEC EDGAR XBRL data." /></div>
              <div style={{ fontSize: "0.75rem", color: "var(--muted)", marginBottom: 10 }}>Earnings manipulation detector</div>
              <div style={{ display: "flex", alignItems: "baseline", gap: 10 }}>
                <div style={{ fontSize: "2rem", fontWeight: 700, color: forensicData.beneish_flag ? "var(--tone-bad)" : "var(--tone-good)" }}>
                  {forensicData.beneish_m?.toFixed(2) ?? "\u2014"}
                </div>
                <div style={{ fontSize: "0.9rem", fontWeight: 600, color: forensicData.beneish_flag ? "var(--tone-bad)" : "var(--tone-good)" }}>
                  {forensicData.beneish_flag ? "Flag" : "Clean"}
                </div>
              </div>
            </div>
            {(() => {
              const pf = forensicData.piotroski_f ?? 0;
              const pColor = pf >= 7 ? "var(--tone-good)" : pf >= 4 ? "var(--tone-warn)" : "var(--tone-bad)";
              const pBg = pf >= 7 ? "rgba(74,222,128,0.06)" : pf >= 4 ? "rgba(251,191,36,0.06)" : "rgba(248,113,113,0.06)";
              const pBorder = pf >= 7 ? "rgba(74,222,128,0.2)" : pf >= 4 ? "rgba(251,191,36,0.2)" : "rgba(248,113,113,0.2)";
              const pLabel = pf >= 7 ? "Strong" : pf >= 4 ? "Moderate" : "Weak";
              return (
              <div style={{ padding: "14px 16px", background: pBg, border: `1px solid ${pBorder}`, borderRadius: 8 }}>
                <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 2 }}>Piotroski F-Score<InfoTooltip text="Measures financial strength using 9 binary tests across profitability, leverage, and efficiency. Score 7-9 = Strong, 4-6 = Moderate, 0-3 = Weak. Source: SEC EDGAR." /></div>
                <div style={{ fontSize: "0.75rem", color: "var(--muted)", marginBottom: 10 }}>Financial strength (0-9)</div>
                <div style={{ display: "flex", alignItems: "baseline", gap: 10 }}>
                  <div style={{ fontSize: "2rem", fontWeight: 700, color: pColor }}>
                    {forensicData.piotroski_f ?? "\u2014"}/9
                  </div>
                  <div style={{ fontSize: "0.9rem", fontWeight: 600, color: pColor }}>
                    {pLabel}
                  </div>
                </div>
              </div>
              );
            })()}
          </div>
          <div className="forensicDisclaimer">Forensic signals are automated heuristics based on public filings. They flag areas for further research, not definitive findings.</div>
        </Section>
      )}

      {/* Management Sentiment */}
      {sentiment && sentiment.management_tone && (
        <UpgradeGate feature="deep_research" currentTier={planTier ?? "starter"}>
        <Section title={<>Management sentiment<InfoTooltip text="AI analysis of management tone and guidance direction from the latest 10-K/10-Q filing. Powered by Claude NLP on SEC EDGAR filings." /></>}>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14 }}>
            <div style={{ padding: "14px 16px", background: "rgba(255,255,255,0.03)", border: "1px solid var(--border)", borderRadius: 8 }}>
              <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 6 }}>Tone</div>
              <div style={{ fontSize: "1.1rem", fontWeight: 700, color: sentiment.management_tone === "confident" ? "var(--tone-good)" : sentiment.management_tone === "defensive" ? "var(--tone-bad)" : "var(--tone-warn)", textTransform: "capitalize" }}>
                {sentiment.management_tone}
              </div>
            </div>
            <div style={{ padding: "14px 16px", background: "rgba(255,255,255,0.03)", border: "1px solid var(--border)", borderRadius: 8 }}>
              <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 6 }}>Guidance</div>
              <div style={{ fontSize: "1.1rem", fontWeight: 700, color: sentiment.guidance_direction === "raised" ? "var(--tone-good)" : sentiment.guidance_direction === "lowered" ? "var(--tone-bad)" : "var(--tone-warn)", textTransform: "capitalize" }}>
                {sentiment.guidance_direction === "raised" ? "Raised \u2191" : sentiment.guidance_direction === "lowered" ? "Lowered \u2193" : sentiment.guidance_direction === "maintained" ? "Maintained \u2192" : "Not given"}
              </div>
            </div>
          </div>
          {sentiment.key_themes && sentiment.key_themes.length > 0 && (
            <div style={{ marginTop: 12, display: "flex", gap: 8, flexWrap: "wrap" }}>
              {sentiment.key_themes.map((t, i) => (
                <span key={i} style={{ padding: "4px 12px", borderRadius: 16, background: "rgba(51,136,204,0.1)", border: "1px solid rgba(51,136,204,0.2)", color: "var(--accent)", fontSize: "0.78rem", fontWeight: 500 }}>
                  {t}
                </span>
              ))}
            </div>
          )}
          {sentiment.sentiment_score != null && (
            <div style={{ marginTop: 12, display: "flex", alignItems: "center", gap: 12 }}>
              <div style={{ flex: 1, background: "rgba(255,255,255,0.06)", borderRadius: 6, height: 6, overflow: "hidden", position: "relative" }}>
                <div style={{ position: "absolute", left: `${((sentiment.sentiment_score + 1) / 2) * 100}%`, top: -2, width: 10, height: 10, borderRadius: "50%", background: sentiment.sentiment_score > 0.2 ? "var(--tone-good)" : sentiment.sentiment_score < -0.2 ? "var(--tone-bad)" : "var(--tone-warn)", transform: "translateX(-50%)" }} />
              </div>
              <span style={{ fontSize: "0.82rem", fontWeight: 600, color: sentiment.sentiment_score > 0.2 ? "var(--tone-good)" : sentiment.sentiment_score < -0.2 ? "var(--tone-bad)" : "var(--tone-warn)" }}>
                {sentiment.sentiment_score > 0 ? "+" : ""}{sentiment.sentiment_score.toFixed(2)}
              </span>
            </div>
          )}
        </Section>
        </UpgradeGate>
      )}

      {/* Sell-Side Consensus */}
      {ck?.sell_side_pt != null && (
        <UpgradeGate feature="deep_research" currentTier={planTier ?? "starter"}>
        <Section title={<>Sell-side consensus<InfoTooltip text="Aggregated analyst ratings and 12-month price targets from sell-side coverage. Source: Financial Modeling Prep, refreshed daily." /></>}>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 14 }}>
            {[
              { label: "Low", v: ck.sell_side_pt_low, color: "var(--tone-bad)" },
              { label: "Consensus", v: ck.sell_side_pt, color: "var(--accent)" },
              { label: "High", v: ck.sell_side_pt_high, color: "var(--tone-good)" },
            ].map((t) => (
              <div key={t.label} style={{ textAlign: "center", padding: "10px 0" }}>
                <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginBottom: 4 }}>{t.label}</div>
                <div style={{ fontSize: "1.2rem", fontWeight: 700, color: t.color }}>
                  {t.v != null ? `$${Math.round(Number(t.v)).toLocaleString("en-US")}` : "\u2014"}
                </div>
              </div>
            ))}
          </div>
          <div style={{ display: "flex", gap: 16, marginTop: 10, justifyContent: "center" }}>
            {ck.num_analysts != null && (
              <span style={{ fontSize: "0.78rem", color: "var(--muted)" }}>{ck.num_analysts} analysts</span>
            )}
            {ck.analyst_buy_pct != null && (
              <span style={{ fontSize: "0.78rem", color: "var(--muted)" }}>{Math.round(ck.analyst_buy_pct * 100)}% Buy</span>
            )}
            {ck.sell_side_dispersion != null && (
              <span style={{ fontSize: "0.78rem", color: ck.sell_side_dispersion > 0.5 ? "var(--tone-warn)" : "var(--muted)" }}>
                Dispersion: {ck.sell_side_dispersion > 0.5 ? "High" : ck.sell_side_dispersion > 0.25 ? "Moderate" : "Low"}
              </span>
            )}
          </div>
        </Section>
        </UpgradeGate>
      )}

      {/* Implied Growth (Reverse DCF) */}
      {val?.reverse_dcf_implied_growth != null && (
        <Section title="What the market expects">
          <div style={{ padding: "14px 16px", background: "rgba(255,255,255,0.03)", border: "1px solid var(--border)", borderRadius: 8, display: "flex", alignItems: "center", gap: 16 }}>
            <div>
              <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 4 }}>Implied annual growth</div>
              <div style={{ fontSize: "1.8rem", fontWeight: 700, color: val.reverse_dcf_implied_growth > 0.15 ? "var(--tone-warn)" : "var(--accent)" }}>
                {(val.reverse_dcf_implied_growth * 100).toFixed(1)}%
              </div>
            </div>
            <div style={{ fontSize: "0.8rem", color: "var(--muted)", lineHeight: 1.5, flex: 1 }}>
              Based on current price and free cash flow, the market is pricing in {(val.reverse_dcf_implied_growth * 100).toFixed(1)}% annual growth for the next 5 years.
              {val.reverse_dcf_implied_growth > 0.20 && " This is aggressive — any growth slowdown could pressure the stock."}
              {val.reverse_dcf_implied_growth < 0.05 && " This is conservative — upside if growth exceeds expectations."}
            </div>
          </div>
        </Section>
      )}

      {/* Catalysts */}
      {catalysts.length > 0 && (
        <Section title="Upcoming catalysts">
          {catalysts.slice(0, 5).map((c, i) => (
            <div key={i} style={{ padding: "10px 0", borderBottom: i < Math.min(catalysts.length, 5) - 1 ? "1px solid var(--border)" : "none" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <span style={{ fontSize: "0.84rem", color: "var(--text)", fontWeight: 500 }}>{c.description || c.event_type}</span>
                {c.expected_date && <span style={{ fontSize: "0.78rem", color: "var(--muted)" }}>{c.expected_date}</span>}
              </div>
              {c.relevance_reason && (
                <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginTop: 4 }}>{c.relevance_reason}</div>
              )}
            </div>
          ))}
        </Section>
      )}

      {/* Thesis Monitoring */}
      {monitoring && (monitoring.falsifier || (monitoring.watch_triggers && monitoring.watch_triggers.length > 0)) && (
        <Section title="Thesis monitoring">
          {monitoring.falsifier && (
            <div style={{ padding: "12px 16px", background: "rgba(248,113,113,0.06)", border: "1px solid rgba(248,113,113,0.15)", borderRadius: 8, marginBottom: 12 }}>
              <div style={{ fontSize: "0.72rem", color: "var(--tone-bad)", fontWeight: 700, letterSpacing: "0.1em", textTransform: "uppercase" as const, marginBottom: 5 }}>Thesis falsifier</div>
              <div style={{ fontSize: "0.85rem", color: "var(--text)", lineHeight: 1.6 }}>{monitoring.falsifier}</div>
            </div>
          )}
          {monitoring.watch_triggers && monitoring.watch_triggers.length > 0 && (
            <div>
              <div style={{ fontSize: "0.72rem", color: "var(--muted)", fontWeight: 600, letterSpacing: "0.08em", textTransform: "uppercase" as const, marginBottom: 8 }}>Watch triggers</div>
              {monitoring.watch_triggers.map((t: string, i: number) => (
                <div key={i} style={{ display: "flex", gap: 8, alignItems: "flex-start", marginBottom: 6 }}>
                  <span style={{ color: "var(--tone-warn)", fontSize: "0.72rem", marginTop: 3, flexShrink: 0 }}>{"\u25c9"}</span>
                  <span style={{ fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.55 }}>{t}</span>
                </div>
              ))}
            </div>
          )}
        </Section>
      )}

      {/* Deep Research — lazy-loaded expandable sections */}
      <DeepSection title="Comparable companies" symbol={symbol} loader={stockComps} renderFn={renderComps} />
      <DeepSection title="Insider activity" symbol={symbol} loader={stockInsider} renderFn={renderInsider} />
      <DeepSection title="Forward model" symbol={symbol} loader={stockForwardModel} renderFn={renderForwardModel} />
      <DeepSection title="Thesis history" symbol={symbol} loader={stockThesisHistory} renderFn={renderThesisHistory} />

      {/* Upgrade CTA for Starter users */}
      {(data as any)?.gated && (
        <div style={{
          margin: "16px 0",
          padding: "20px 24px",
          background: "rgba(106,198,142,0.06)",
          border: "1px solid rgba(106,198,142,0.2)",
          borderRadius: 8,
          textAlign: "center",
        }}>
          <div style={{ fontSize: "0.95rem", fontWeight: 700, marginBottom: 6 }}>
            Full research available for {symbol}
          </div>
          <div style={{ fontSize: "0.82rem", color: "var(--muted)", marginBottom: 14, lineHeight: 1.5 }}>
            Forensic checks, valuation models, sell-side consensus, management sentiment, bear/bull scenarios, and price targets.
          </div>
          <a
            href="/pricing"
            style={{
              display: "inline-block",
              padding: "9px 24px",
              background: "var(--accent)",
              color: "#fff",
              borderRadius: 8,
              fontSize: "0.85rem",
              fontWeight: 600,
              textDecoration: "none",
            }}
          >
            Unlock full research — start 14-day free trial
          </a>
        </div>
      )}

      {/* Disclosure */}
      <div style={{ fontSize: "0.72rem", color: "rgba(107,114,128,0.5)", padding: "16px 0", lineHeight: 1.5 }}>
        AI-generated research for informational purposes only. Not financial advice.
        Past results do not guarantee future returns. All investments involve risk.
      </div>
    </div>
  );
}

// ── Deep Research Expandable Section ─────────────────────────────────────────

function DeepSection({
  title,
  symbol,
  loader,
  renderFn,
}: {
  title: string;
  symbol: string;
  loader: (sym: string) => Promise<any>;
  renderFn: (data: any) => React.ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);
  const [gated, setGated] = useState(false);

  const fetchData = useCallback(async () => {
    setLoading(true);
    setError(false);
    setGated(false);
    try {
      const res = await loader(symbol);
      setData(res);
    } catch (e: any) {
      // Detect 403 (Pro-gated) vs real errors
      const status = e?.status ?? e?.response?.status;
      if (status === 403) {
        setGated(true);
      } else {
        setError(true);
      }
    } finally {
      setLoading(false);
    }
  }, [loader, symbol]);

  const toggle = useCallback(async () => {
    if (!open && data === null && !gated) {
      await fetchData();
    }
    setOpen((prev) => !prev);
  }, [open, data, gated, fetchData]);

  const retry = useCallback(async () => {
    setData(null);
    await fetchData();
  }, [fetchData]);

  return (
    <div style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 14, marginBottom: 14, overflow: "hidden" }}>
      <button
        onClick={toggle}
        style={{
          width: "100%",
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          padding: "14px 24px",
          background: "none",
          border: "none",
          color: "var(--text)",
          cursor: "pointer",
          fontSize: "0.72rem",
          fontWeight: 600,
          letterSpacing: "0.12em",
          textTransform: "uppercase",
        }}
      >
        <span>{title}</span>
        <span style={{ fontSize: "0.9rem", color: "var(--muted)", transition: "transform 0.2s", transform: open ? "rotate(180deg)" : "none" }}>▾</span>
      </button>
      {open && (
        <div style={{ padding: "0 24px 18px" }}>
          {loading && <div style={{ color: "var(--muted)", fontSize: "0.84rem" }}>Loading...</div>}
          {error && (
            <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
              <span style={{ color: "var(--tone-bad)", fontSize: "0.84rem" }}>Data unavailable.</span>
              <button
                onClick={(e) => { e.stopPropagation(); retry(); }}
                style={{ fontSize: "0.78rem", fontWeight: 600, color: "var(--accent, #1A8FD4)", background: "none", border: "none", cursor: "pointer", padding: 0, textDecoration: "underline" }}
              >
                Retry
              </button>
            </div>
          )}
          {gated && (
            <div style={{ padding: "12px 0", textAlign: "center" }}>
              <div style={{ fontSize: "0.84rem", color: "var(--muted)", marginBottom: 6 }}>Available on Pro plan</div>
              <a
                href="/pricing"
                style={{ fontSize: "0.8rem", fontWeight: 600, color: "var(--accent, #1A8FD4)", textDecoration: "none" }}
              >
                Start 14-day free trial →
              </a>
            </div>
          )}
          {!loading && !error && !gated && data != null && renderFn(data)}
          {!loading && !error && !gated && data != null && (typeof data === "object") && Object.keys(data).length === 0 && (
            <div style={{ color: "var(--muted)", fontSize: "0.84rem" }}>No data available.</div>
          )}
        </div>
      )}
    </div>
  );
}

// ── Deep Research Renderers ──────────────────────────────────────────────────

function renderComps(data: any): React.ReactNode {
  const rawComps = data?.comps || data?.comparables || data;
  const comps = rawComps?.peers || (Array.isArray(rawComps) ? rawComps : []);
  if (!comps.length) return <div style={{ color: "var(--muted)", fontSize: "0.84rem" }}>No comparable companies found.</div>;
  return (
    <div style={{ display: "grid", gap: 8 }}>
      {comps.slice(0, 8).map((c: any, i: number) => (
        <div key={i} style={{ display: "flex", justifyContent: "space-between", padding: "8px 0", borderBottom: "1px solid var(--border)", fontSize: "0.84rem" }}>
          <span style={{ fontWeight: 600, color: "var(--text)" }}>{c.symbol || c.ticker}</span>
          <div style={{ display: "flex", gap: 16, color: "var(--muted)" }}>
            {c.pe_fwd != null && <span>P/E {Number(c.pe_fwd).toFixed(1)}x</span>}
            {c.ev_ebitda != null && <span>EV/EBITDA {Number(c.ev_ebitda).toFixed(1)}x</span>}
            {c.market_cap != null && <span>{c.market_cap >= 1e9 ? `$${(c.market_cap / 1e9).toFixed(0)}B` : c.market_cap >= 1e6 ? `$${(c.market_cap / 1e6).toFixed(0)}M` : `$${Math.round(c.market_cap).toLocaleString("en-US")}`}</span>}
          </div>
        </div>
      ))}
    </div>
  );
}

function renderInsider(data: any): React.ReactNode {
  const signals = data?.signals || data;
  if (!signals || typeof signals !== "object") return <div style={{ color: "var(--muted)", fontSize: "0.84rem" }}>No insider data.</div>;
  const netBuy = signals.net_buy_90d_usd ?? signals.net_buy_90d;
  const execBuy = signals.exec_buy_count ?? signals.exec_buys;
  const clusterBuy = signals.cluster_buy ?? signals.cluster;
  return (
    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 12 }}>
      <div style={{ textAlign: "center", padding: "12px 8px", background: "rgba(255,255,255,0.04)", borderRadius: 8 }}>
        <div style={{ fontSize: "1.1rem", fontWeight: 700, color: netBuy != null && netBuy > 0 ? "var(--tone-good)" : netBuy != null && netBuy < 0 ? "var(--tone-bad)" : "var(--muted)" }}>
          {netBuy != null ? `$${Math.round(Math.abs(netBuy) / 1000).toLocaleString("en-US")}K` : "—"}
        </div>
        <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 4 }}>Net 90d {netBuy != null && netBuy >= 0 ? "Buy" : "Sell"}</div>
      </div>
      <div style={{ textAlign: "center", padding: "12px 8px", background: "rgba(255,255,255,0.04)", borderRadius: 8 }}>
        <div style={{ fontSize: "1.1rem", fontWeight: 700, color: "var(--text)" }}>{execBuy ?? "—"}</div>
        <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 4 }}>Exec Buys</div>
      </div>
      <div style={{ textAlign: "center", padding: "12px 8px", background: "rgba(255,255,255,0.04)", borderRadius: 8 }}>
        <div style={{ fontSize: "1.1rem", fontWeight: 700, color: clusterBuy ? "var(--tone-good)" : "var(--muted)" }}>{clusterBuy ? "Yes" : "No"}</div>
        <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 4 }}>Cluster Buy</div>
      </div>
    </div>
  );
}

function renderForwardModel(data: any): React.ReactNode {
  const model = data?.model || data;
  if (!model || typeof model !== "object") return <div style={{ color: "var(--muted)", fontSize: "0.84rem" }}>No forward model available.</div>;
  const scenarios = model.scenario_json || model.scenarios;
  const iv = model.intrinsic_value_json || model.intrinsic_value;
  const wacc = model.wacc;
  // Extract base scenario details (revenue, margins, intrinsic value)
  const baseScenario = scenarios?.base || {};
  const revCagr = baseScenario.revenue_cagr;
  const marginY1 = baseScenario.ebitda_margin_y1;
  const marginY5 = baseScenario.ebitda_margin_y5;
  const impliedPrice = baseScenario.implied_price;
  const intrinsicValue = baseScenario.intrinsic_value;
  const terminalValue = baseScenario.terminal_value;
  const metricStyle = { textAlign: "center" as const, padding: "10px 8px", background: "rgba(255,255,255,0.04)", borderRadius: 8 };
  const metricLabel = { fontSize: "0.68rem", color: "var(--muted)", marginBottom: 3 };
  const metricVal = { fontSize: "0.9rem", fontWeight: 600, color: "var(--text)" };
  return (
    <div>
      {/* Key assumptions row */}
      {(wacc != null || revCagr != null || marginY1 != null) && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(80px, 1fr))", gap: 8, marginBottom: 14 }}>
          {wacc != null && (
            <div style={metricStyle}>
              <div style={metricLabel}>WACC</div>
              <div style={metricVal}>{(Number(wacc) * 100).toFixed(1)}%</div>
            </div>
          )}
          {revCagr != null && (
            <div style={metricStyle}>
              <div style={metricLabel}>Rev CAGR</div>
              <div style={metricVal}>{(Number(revCagr) * 100).toFixed(1)}%</div>
            </div>
          )}
          {marginY1 != null && (
            <div style={metricStyle}>
              <div style={metricLabel}>Margin Y1</div>
              <div style={metricVal}>{(Number(marginY1) * 100).toFixed(1)}%</div>
            </div>
          )}
          {marginY5 != null && (
            <div style={metricStyle}>
              <div style={metricLabel}>Margin Y5</div>
              <div style={metricVal}>{(Number(marginY5) * 100).toFixed(1)}%</div>
            </div>
          )}
          {impliedPrice != null && (
            <div style={metricStyle}>
              <div style={metricLabel}>Fair Value</div>
              <div style={{ ...metricVal, color: "var(--accent)" }}>${Math.round(Number(impliedPrice)).toLocaleString("en-US")}</div>
            </div>
          )}
        </div>
      )}
      {/* Scenario prices */}
      {scenarios && typeof scenarios === "object" && (
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 10, marginBottom: 12 }}>
          {["bear", "base", "bull"].map((s) => {
            const scenData = scenarios[s];
            const val = typeof scenData === "object" ? (scenData?.implied_price ?? scenData?.price) : scenData;
            const fallback = iv?.[s];
            const price = val ?? fallback;
            if (price == null) return null;
            const color = s === "bear" ? "var(--tone-bad)" : s === "bull" ? "var(--tone-good)" : "var(--accent)";
            return (
              <div key={s} style={{ textAlign: "center", padding: "14px 8px", background: "rgba(255,255,255,0.04)", borderRadius: 8 }}>
                <div style={{ fontSize: "1.2rem", fontWeight: 700, color }}>{typeof price === "number" ? fmtCurrency(price, "USD", "en-US", { maximumFractionDigits: 0, minimumFractionDigits: 0 }) : price}</div>
                <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 4, textTransform: "capitalize" }}>{s}</div>
              </div>
            );
          })}
        </div>
      )}
      {!scenarios && !iv && (
        <div style={{ color: "var(--muted)", fontSize: "0.84rem" }}>Forward model data is being generated.</div>
      )}
    </div>
  );
}

function renderThesisHistory(data: any): React.ReactNode {
  const versions = data?.versions || (Array.isArray(data) ? data : []);
  if (!versions.length) return <div style={{ color: "var(--muted)", fontSize: "0.84rem" }}>No thesis history.</div>;
  return (
    <div style={{ display: "grid", gap: 10 }}>
      {versions.slice(0, 5).map((v: any, i: number) => {
        const viewColor = (v.view || "").toLowerCase().includes("buy") ? "var(--tone-good)"
          : (v.view || "").toLowerCase().includes("sell") ? "var(--tone-bad)" : "var(--accent)";
        return (
          <div key={i} style={{ padding: "12px 16px", background: "rgba(255,255,255,0.04)", borderRadius: 8, borderLeft: `3px solid ${viewColor}` }}>
            <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 4 }}>
              <span style={{ fontSize: "0.82rem", fontWeight: 600, color: viewColor }}>{v.view || "—"}</span>
              <span style={{ fontSize: "0.72rem", color: "var(--muted)" }}>
                {v.created_at ? fmtDate(v.created_at) : ""}
              </span>
            </div>
            {v.conviction != null && (
              <div style={{ fontSize: "0.78rem", color: "var(--muted)" }}>Conviction: {v.conviction}%</div>
            )}
            {(v.thesis_json?.thesis_statement || v.thesis_summary) && (
              <div style={{ fontSize: "0.82rem", color: "var(--text)", marginTop: 4, lineHeight: 1.5 }}>{v.thesis_json?.thesis_statement || v.thesis_summary}</div>
            )}
          </div>
        );
      })}
    </div>
  );
}
