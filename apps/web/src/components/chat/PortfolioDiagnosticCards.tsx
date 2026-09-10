"use client";

/**
 * PortfolioDiagnosticCards — rich renderers for the portfolio-analytics tools
 * that previously rendered as a bare "Done" chip → raw-JSON GenericToolResult:
 *
 *   • FactorTiltsCard       — `factor_attribution` (tilts_json + loadings)
 *   • ConcentrationCard      — `concentration_analysis` (HHI, sectors, flags)
 *   • PortfolioDiagnosticCard — `diagnose_portfolio` one-shot (composes both
 *                               + risk-adjusted return + stress + attention)
 *
 * Added 2026-06-30 to close the "factor tilt + concentration show no panel"
 * gap. Built on toolPrimitives so the visual language matches the existing
 * PortfolioSummaryResult / risk cards. Defensive: every block degrades to
 * null on missing/odd data; never throws.
 */

import React from "react";
import { Card } from "@/components/ds/Card";
import {
  Section,
  MetricGrid,
  WeightBars,
  TiltBars,
  RankedList,
  RiskFlagList,
  Chips,
  fmtPct,
  fmtPctPlain,
  fmtScore,
  fmtHHI,
  fmtMoney,
  toneSharpe,
  toneMaxDD,
  toneVolatility,
  toneReturn,
  toneHHI,
  toneLoss,
  humanize,
  num,
  type Metric,
  type TiltItem,
  type RankedRow,
} from "./toolPrimitives";

// ─── Shared helpers ─────────────────────────────────────────────────

// Factor order for a stable, professional read (matches the LA's framing).
const FACTOR_ORDER = ["beta", "growth", "value", "momentum", "quality", "size", "risk"];

function normalizeTilts(tiltsJson: any): TiltItem[] {
  if (!tiltsJson || typeof tiltsJson !== "object") return [];
  const keys = Object.keys(tiltsJson);
  keys.sort((a, b) => {
    const ia = FACTOR_ORDER.indexOf(a);
    const ib = FACTOR_ORDER.indexOf(b);
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
  });
  const out: TiltItem[] = [];
  for (const k of keys) {
    const v = tiltsJson[k];
    if (!v || typeof v !== "object") continue;
    const tilt = num(v.tilt);
    if (tilt == null) continue;
    out.push({
      label: k,
      tilt,
      portfolio: num(v.portfolio) ?? undefined,
      benchmark: num(v.benchmark) ?? undefined,
      displayLabel: v.label ? humanize(String(v.label)) : undefined,
    });
  }
  return out;
}

function topContributorRows(tc: any): RankedRow[] {
  const list = Array.isArray(tc) ? tc : [];
  return list.slice(0, 5).map((c: any): RankedRow => {
    const sym = c?.symbol || c?.ticker || c?.name || "—";
    const contrib = num(c?.contribution) ?? num(c?.contribution_pct) ?? num(c?.weight) ?? null;
    const factor = c?.factor || c?.dimension;
    return {
      primary: String(sym).toUpperCase(),
      secondary: factor ? humanize(String(factor)) : undefined,
      value: contrib != null ? fmtPctPlain(contrib) : undefined,
    };
  });
}

// max_correlated_pair can be {symbol_a, symbol_b, correlation} | {pair:[a,b], correlation} | [a,b,corr]
function describeCorrPair(p: any): { label: string; corr: number } | null {
  if (!p) return null;
  let a: any, b: any, corr: any;
  if (Array.isArray(p)) {
    [a, b, corr] = p;
  } else if (typeof p === "object") {
    a = p.symbol_a ?? p.a ?? (Array.isArray(p.pair) ? p.pair[0] : p.symbol1);
    b = p.symbol_b ?? p.b ?? (Array.isArray(p.pair) ? p.pair[1] : p.symbol2);
    corr = p.correlation ?? p.corr ?? p.value;
  }
  const c = num(corr);
  if (!a || !b || c == null) return null;
  return { label: `${String(a).toUpperCase()} ↔ ${String(b).toUpperCase()}`, corr: c };
}

// ─── FactorTiltsCard ────────────────────────────────────────────────

export function FactorTiltsCard({
  data,
  embedded = false,
}: {
  data: any;
  embedded?: boolean;
}) {
  if (!data || typeof data !== "object") return null;
  if (data.ok === false) {
    return embedded ? (
      <NotAvailable reason={data.error || data.message} what="Factor tilts" />
    ) : (
      <Card gap={6} padding="10px 12px" style={{ borderRadius: 8 }}>
        <NotAvailable reason={data.error || data.message} what="Factor tilts" />
      </Card>
    );
  }

  // Accept both the raw factor_attribution shape and the diagnose factor_tilts sub-shape.
  const tiltsJson = data.tilts_json ?? data.tilts ?? null;
  const tilts = normalizeTilts(tiltsJson);
  const navBeta = num(data.nav_capm_beta);
  const loading = num(data.market_factor_loading);
  const activeRisk = num(data.active_risk);
  const contribRows = topContributorRows(data.top_contributors_json ?? data.top_contributors);

  if (tilts.length === 0 && contribRows.length === 0) {
    return embedded ? (
      <NotAvailable what="Factor tilts" />
    ) : (
      <Card gap={6} padding="10px 12px" style={{ borderRadius: 8 }}>
        <NotAvailable what="Factor tilts" />
      </Card>
    );
  }

  const metrics: Metric[] = [];
  if (navBeta != null) metrics.push({ label: "Portfolio β (CAPM)", value: fmtScore(navBeta), tone: Math.abs(navBeta - 1) < 0.2 ? "muted" : navBeta > 1.2 ? "warn" : "good" });
  if (activeRisk != null) metrics.push({ label: "Active risk", value: fmtPctPlain(activeRisk) });
  if (loading != null) metrics.push({ label: "Mkt-factor loading", value: fmtScore(loading), sub: "weighted avg β" });

  const body = (
    <>
      {!embedded && (
        <CardHead label="Factor tilts" sub="vs benchmark · z-score deviation" />
      )}
      {metrics.length > 0 && <MetricGrid items={metrics} minTile={110} />}
      {tilts.length > 0 && (
        <Section label="Factor exposure">
          <TiltBars items={tilts} />
        </Section>
      )}
      {contribRows.length > 0 && (
        <Section label="Top contributors">
          <RankedList rows={contribRows} />
        </Section>
      )}
      <Caveat text="Overweight / underweight vs the benchmark — neither is inherently good or bad; it's the active risk you're taking. Research, not advice." />
    </>
  );

  if (embedded) return <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>{body}</div>;
  return (
    <Card gap={10} padding="10px 12px" style={{ borderRadius: 8 }}>
      {body}
    </Card>
  );
}

// ─── ConcentrationCard ──────────────────────────────────────────────

// xray emits weights in mixed units: max_single.weight / top_5_weight are
// PERCENT (e.g. 23.4); top_holdings weight_pct is PERCENT; risk thresholds
// below are fractions. Normalize to a 0-1 fraction for tone comparisons.
function asFraction(v: number | null | undefined): number | null {
  const n = num(v);
  if (n == null) return null;
  return Math.abs(n) <= 1.5 ? n : n / 100;
}

// Pulls the metric tiles out of the (raw OR look-through) concentration dict.
function concentrationMetrics(conc: any, extra: {
  effectivePositions?: number | null;
  diversificationRatio?: number | null;
  var95?: number | null;
  cvar95?: number | null;
}): Metric[] {
  const m: Metric[] = [];
  if (!conc || typeof conc !== "object") conc = {};
  const lookThrough = conc.analysis_method === "look_through";
  const alloc = conc.etf_allocation || {};

  const hhi = num(conc.hhi);
  if (hhi != null) {
    m.push({ label: lookThrough ? "Look-through HHI" : "HHI", value: fmtHHI(hhi), tone: toneHHI(hhi), sub: conc.hhi_label ? humanize(String(conc.hhi_label)) : undefined });
  }
  const top5 = num(conc.top_5_weight) ?? num(alloc.top_5_weight);
  const top5f = asFraction(top5);
  if (top5 != null) m.push({ label: "Top-5 weight", value: fmtPctPlain(top5), tone: top5f != null && top5f > 0.6 ? "bad" : top5f != null && top5f > 0.45 ? "warn" : "good" });

  // max_single is a dict {symbol, weight%} on the raw path, a float on the ETF path.
  const ms = conc.max_single;
  const maxSym = ms && typeof ms === "object" ? ms.symbol : null;
  const maxVal = ms && typeof ms === "object" ? num(ms.weight) : (num(ms) ?? num(alloc.max_single_etf));
  const maxF = asFraction(maxVal);
  if (maxVal != null) {
    m.push({
      label: "Max single",
      value: maxSym ? `${String(maxSym).toUpperCase()} ${fmtPctPlain(maxVal)}` : fmtPctPlain(maxVal),
      tone: maxF != null && maxF > 0.25 ? "bad" : maxF != null && maxF > 0.15 ? "warn" : "good",
    });
  }
  if (typeof conc.sector_count === "number") m.push({ label: "Sectors", value: `${conc.sector_count}`, tone: conc.sector_count >= 8 ? "good" : conc.sector_count >= 5 ? "warn" : "bad" });

  if (lookThrough && num(conc.total_underlying_securities) != null) {
    m.push({ label: "Underlying", value: `${Math.round(num(conc.total_underlying_securities)!).toLocaleString()}`, sub: "securities (look-through)" });
  }

  if (extra.effectivePositions != null) m.push({ label: "Effective positions", value: fmtScore(extra.effectivePositions, 1), sub: "diversification" });
  if (extra.diversificationRatio != null) m.push({ label: "Diversification", value: fmtScore(extra.diversificationRatio), tone: extra.diversificationRatio >= 1.5 ? "good" : extra.diversificationRatio >= 1.2 ? "warn" : "bad" });
  if (extra.var95 != null) m.push({ label: "VaR 95%", value: fmtPctPlain(extra.var95), tone: toneLoss(extra.var95) });
  if (extra.cvar95 != null) m.push({ label: "CVaR 95%", value: fmtPctPlain(extra.cvar95), tone: toneLoss(extra.cvar95) });
  return m;
}

// portfolio_summary supplies a `biggest_position` {symbol, weight(fraction)}.
function biggestPositionTile(conc: any): Metric | null {
  const bp = conc?.biggest_position;
  if (bp?.symbol && num(bp.weight) != null) {
    const f = asFraction(num(bp.weight))!;
    return { label: "Biggest position", value: `${String(bp.symbol).toUpperCase()} ${fmtPctPlain(num(bp.weight))}`, tone: f > 0.25 ? "bad" : f > 0.15 ? "warn" : "good" };
  }
  return null;
}

export function ConcentrationCard({ data, embedded = false }: { data: any; embedded?: boolean }) {
  if (!data || typeof data !== "object") return null;

  const conc = data.concentration || {};
  const sectorWeights = Array.isArray(data.sector_weights) ? data.sector_weights : [];
  const missingSectors = Array.isArray(data.missing_sectors) ? data.missing_sectors : [];
  const riskFlags = Array.isArray(data.risk_flags) ? data.risk_flags : [];
  const topHoldings = Array.isArray(conc.top_holdings) ? conc.top_holdings : [];

  const metrics = concentrationMetrics(conc, {
    effectivePositions: num(data.effective_positions),
    diversificationRatio: num(data.diversification_ratio),
    var95: num(data.portfolio_var_95),
    cvar95: num(data.portfolio_cvar_95),
  });
  const bp = biggestPositionTile(conc);
  if (bp) metrics.push(bp);

  const corr = describeCorrPair(data.max_correlated_pair);

  const sectorBarItems = sectorWeights
    .map((s: any) => ({ label: s.sector ?? s.label ?? s.name, weight: num(s.weight) ?? 0 }))
    .filter((s: any) => s.label);

  const holdingRows: RankedRow[] = topHoldings.slice(0, 8).map((h: any): RankedRow => {
    const w = num(h.weight_pct) ?? num(h.weight);
    const f = asFraction(w);
    return {
      primary: String(h.symbol ?? h.ticker ?? h.name ?? "—").toUpperCase(),
      value: w != null ? fmtPctPlain(w) : undefined,
      valueTone: f != null && f > 0.1 ? "warn" : "muted",
    };
  });

  const body = (
    <>
      {!embedded && <CardHead label="Concentration" sub="diversification & correlation" />}
      {metrics.length > 0 && <MetricGrid items={metrics} minTile={100} />}
      {corr && (
        <div style={{ fontSize: "0.74rem", color: "var(--muted)" }}>
          Most-correlated pair: <strong style={{ color: "var(--text)" }}>{corr.label}</strong> ({corr.corr.toFixed(2)})
        </div>
      )}
      {sectorBarItems.length > 0 && (
        <Section label="Sector mix · top 8">
          <WeightBars items={sectorBarItems} />
        </Section>
      )}
      {holdingRows.length > 0 && (
        <Section label="Top holdings (look-through)">
          <RankedList rows={holdingRows} />
        </Section>
      )}
      {riskFlags.length > 0 && (
        <Section label={`Risk flags · ${riskFlags.length}`}>
          <RiskFlagList flags={riskFlags} />
        </Section>
      )}
      {missingSectors.length > 0 && (
        <Section label="Underweight / missing sectors">
          <Chips items={missingSectors} />
        </Section>
      )}
    </>
  );

  if (embedded) return <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>{body}</div>;

  // Anchor color reflects the worst risk flag.
  const worst = (riskFlags as any[]).reduce((w: string, f: any) => {
    const order: Record<string, number> = { red: 0, yellow: 1, green: 2 };
    return (order[f?.level] ?? 3) < (order[w] ?? 3) ? String(f?.level ?? w) : w;
  }, "green");
  const accent = worst === "red" ? "var(--tone-bad, #f87171)" : "var(--border-strong, var(--border))";
  return (
    <Card gap={10} padding="10px 12px" style={{ borderRadius: 8, borderLeft: `3px solid ${accent}` }}>
      {body}
    </Card>
  );
}

// ─── PortfolioDiagnosticCard (the one-shot) ─────────────────────────

function performanceMetrics(perf: any): Metric[] {
  if (!perf || typeof perf !== "object") return [];
  const m: Metric[] = [];
  if (num(perf.total_return) != null) m.push({ label: `Return · ${perf.window || "1Y"}`, value: fmtPct(perf.total_return), tone: toneReturn(num(perf.total_return)!) });
  if (num(perf.sharpe_ratio) != null) m.push({ label: "Sharpe", value: fmtScore(perf.sharpe_ratio), tone: toneSharpe(num(perf.sharpe_ratio)!) });
  if (num(perf.sortino_ratio) != null) m.push({ label: "Sortino", value: fmtScore(perf.sortino_ratio), tone: toneSharpe(num(perf.sortino_ratio)!) });
  if (num(perf.max_drawdown) != null) m.push({ label: "Max DD", value: fmtPct(perf.max_drawdown), tone: toneMaxDD(num(perf.max_drawdown)!) });
  if (num(perf.volatility) != null) m.push({ label: "Volatility", value: fmtPct(perf.volatility), tone: toneVolatility(num(perf.volatility)!) });
  if (num(perf.beta) != null) m.push({ label: "Beta", value: fmtScore(perf.beta), tone: Math.abs(num(perf.beta)! - 1) < 0.2 ? "muted" : num(perf.beta)! > 1.2 ? "warn" : "good" });
  if (num(perf.alpha) != null) m.push({ label: "Alpha", value: fmtPct(perf.alpha), tone: toneReturn(num(perf.alpha)!) });
  return m;
}

function stressRows(stress: any): { rows: RankedRow[]; worst?: string } {
  const scen = Array.isArray(stress?.scenarios) ? stress.scenarios : [];
  const rows: RankedRow[] = scen
    .filter((s: any) => s && (s.scenario || s.scenario_label))
    .map((s: any): RankedRow => {
      const loss = num(s.loss_pct);
      const vsB = num(s.vs_benchmark_pct);
      return {
        primary: humanize(String(s.scenario || s.scenario_label)),
        secondary: vsB != null ? `${fmtPct(vsB)} vs benchmark` : undefined,
        value: loss != null ? fmtPct(loss) : undefined,
        valueTone: loss != null ? toneLoss(loss) : "muted",
      };
    });
  const wc = stress?.worst_case;
  const worst = wc?.scenario || wc?.scenario_label;
  return { rows, worst: worst ? humanize(String(worst)) : undefined };
}

// Generic line extraction for attention_items / actions (shape varies).
function itemPrimary(it: any): string {
  if (typeof it === "string") return it;
  if (!it || typeof it !== "object") return String(it ?? "");
  return String(it.title || it.message || it.text || it.label || it.action || it.headline || it.summary || "—");
}
function itemSecondary(it: any): string | undefined {
  if (!it || typeof it !== "object") return undefined;
  const sym = it.symbol || it.symbols?.[0];
  const detail = it.rationale || it.detail || it.reason || it.why;
  const parts = [sym ? String(sym).toUpperCase() : null, detail ? String(detail) : null].filter(Boolean);
  return parts.length ? parts.join(" · ") : undefined;
}
function itemTone(it: any): string {
  const sev = String(it?.severity || it?.level || it?.priority || "").toLowerCase();
  if (/high|red|urgent|critical/.test(sev)) return "red";
  if (/med|yellow|warn|moderate/.test(sev)) return "yellow";
  return "green";
}

export function PortfolioDiagnosticCard({ data }: { data: any }) {
  if (!data || typeof data !== "object") return null;

  const perf = performanceMetrics(data.risk_adjusted_return);
  const ra = data.risk_analytics || {};
  const factorTilts = data.factor_tilts || {};
  const factorAvailable = factorTilts.available !== false && (factorTilts.tilts || factorTilts.tilts_json);
  const { rows: stress, worst } = stressRows(data.stress);

  const attention = (Array.isArray(data.attention_items) ? data.attention_items : []).slice(0, 8);
  const actions = (Array.isArray(data.actions) ? data.actions : []).slice(0, 5);

  const status = data.overall_status ? humanize(String(data.overall_status)) : null;

  return (
    <Card gap={12} padding="11px 13px" style={{ borderRadius: 8, borderLeft: "3px solid var(--accent-border, var(--border-strong, var(--border)))" }}>
      <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: 8 }}>
        <div className="rd-sechead" style={{ fontSize: "0.66rem", fontWeight: 800, letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--text)" }}>
          Portfolio diagnostic
        </div>
        {status && (
          <span style={{ fontSize: "0.66rem", color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.04em" }}>{status}</span>
        )}
      </div>

      {/* Risk-adjusted return */}
      {perf.length > 0 && (
        <Section label="Risk-adjusted return">
          <MetricGrid items={perf} />
        </Section>
      )}

      {/* Concentration (reuse the embedded card body) */}
      <ConcentrationCard
        data={{
          concentration: data.concentration,
          sector_weights: data.sector_weights,
          missing_sectors: data.missing_sectors,
          diversification_ratio: ra.diversification_ratio,
          max_correlated_pair: ra.max_correlated_pair,
          portfolio_var_95: ra.portfolio_var_95,
          portfolio_cvar_95: ra.portfolio_cvar_95,
        }}
        embedded
      />

      {/* Factor tilts */}
      <Section label="Factor tilts">
        {factorAvailable ? (
          <FactorTiltsCard data={factorTilts} embedded />
        ) : (
          <NotAvailable what="Factor tilts" reason={factorTilts.reason} inline />
        )}
      </Section>

      {/* Stress scenarios */}
      {stress.length > 0 && (
        <Section label="Stress scenarios" right={worst ? <span style={{ fontSize: "0.62rem", color: "var(--tone-bad, #f87171)" }}>worst: {worst}</span> : undefined}>
          <RankedList rows={stress} />
        </Section>
      )}

      {/* Attention items */}
      {attention.length > 0 && (
        <Section label={`Needs attention · ${attention.length}`}>
          <RiskFlagList flags={attention.map((it: any) => ({ level: itemTone(it), message: [itemPrimary(it), itemSecondary(it)].filter(Boolean).join(" — ") }))} />
        </Section>
      )}

      {/* Ranked actions */}
      {actions.length > 0 && (
        <Section label="Scenarios, with the figures">
          <RankedList rows={actions.map((a: any): RankedRow => ({ primary: itemPrimary(a), secondary: itemSecondary(a) }))} />
        </Section>
      )}

      <Caveat text="A complete read of your book across every dimension. Dawo supplies the evidence — the call is yours. Research, not advice." />
    </Card>
  );
}

// ─── Small shared bits ──────────────────────────────────────────────

function CardHead({ label, sub }: { label: string; sub?: string }) {
  return (
    <div style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
      <div className="rd-sechead" style={{ fontSize: "0.62rem", fontWeight: 800, letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--muted)" }}>
        {label}
      </div>
      {sub && <span style={{ fontSize: "0.62rem", color: "var(--muted)" }}>{sub}</span>}
    </div>
  );
}

function Caveat({ text }: { text: string }) {
  return (
    <div style={{ fontSize: "0.66rem", color: "var(--muted)", fontStyle: "italic", lineHeight: 1.5, paddingTop: 4, borderTop: "1px solid var(--border, rgba(255,255,255,0.06))" }}>
      {text}
    </div>
  );
}

function NotAvailable({ what, reason, inline }: { what: string; reason?: string; inline?: boolean }) {
  const msg = reason ? String(reason) : `${what} aren't available for this portfolio yet.`;
  return (
    <div style={{ fontSize: inline ? "0.74rem" : "0.78rem", color: "var(--muted)", lineHeight: 1.5 }}>
      {msg}
    </div>
  );
}
