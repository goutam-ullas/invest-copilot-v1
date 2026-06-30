"use client";

/**
 * ToolCardsExtra — second batch of chat tool-result cards (2026-06-30),
 * covering the remaining backlog that previously fell to GenericToolResult:
 *
 *   • SymbolIntelCard    — symbol_intel (multi-signal intelligence grid)
 *   • OpportunitiesCard  — get_opportunities (ranked verdict ideas)
 *   • EtfAnalysisCard    — etf_analysis (expense / holdings / allocation / perf)
 *   • SectorLensCard     — sector_lens (sector medians + top names)
 *   • SupplyChainCard    — supply_chain_map (customer/supplier concentration)
 *   • SuperinvestorCard  — superinvestor_holdings (holders or holdings)
 *   • IpoVerdictCard     — ipo_verdict (pricing call + targets + bull/bear)
 *   • StressRankingCard  — portfolio_stress_ranking (vulnerability ranking)
 *   • MarketPulseCard    — market_pulse (regime / breadth / rotation)
 *
 * Built on toolPrimitives. Defensive throughout; every block degrades to null
 * on missing data and the cards return a graceful line (never blank) when
 * force-routed via hasRichRenderer.
 */

import React from "react";
import { Card } from "@/components/ds/Card";
import {
  Section,
  MetricGrid,
  MetricTile,
  WeightBars,
  RankedList,
  Chips,
  VerdictPill,
  viewTone,
  fmtPct,
  fmtPctPlain,
  fmtScore,
  fmtMoney,
  humanize,
  num,
  type Metric,
  type RankedRow,
  type Tone,
} from "./toolPrimitives";

function CardHead({ label, sub, right }: { label: string; sub?: string; right?: React.ReactNode }) {
  return (
    <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: 8 }}>
      <div style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
        <div className="rd-sechead" style={{ fontSize: "0.62rem", fontWeight: 800, letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--muted)" }}>
          {label}
        </div>
        {sub && <span style={{ fontSize: "0.62rem", color: "var(--muted)" }}>{sub}</span>}
      </div>
      {right}
    </div>
  );
}
function Empty({ text }: { text: string }) {
  return <div style={{ fontSize: "0.78rem", color: "var(--muted)", lineHeight: 1.5 }}>{text}</div>;
}
function Line({ children }: { children: React.ReactNode }) {
  return <div style={{ fontSize: "0.74rem", color: "var(--muted)", lineHeight: 1.5 }}>{children}</div>;
}
function shorten(s: any, n = 80): string | undefined {
  if (typeof s !== "string" || !s.trim()) return undefined;
  return s.length > n ? s.slice(0, n - 1) + "…" : s;
}

// ─── SymbolIntelCard (symbol_intel) ─────────────────────────────────

export function SymbolIntelCard({ data }: { data: any }) {
  if (!data || typeof data !== "object") return null;
  const sig = data.signals || {};
  const symbol = data.symbol ? String(data.symbol).toUpperCase() : "";
  const tiles: Metric[] = [];

  const c = sig.consensus;
  if (c?.available) {
    const up = num(c.upside_pct);
    tiles.push({ label: "Street consensus", value: c.consensus_rating ? humanize(String(c.consensus_rating)) : "—", tone: viewTone(c.consensus_rating), sub: [num(c.target_price) != null ? `PT ${fmtMoney(c.target_price)}` : null, up != null ? `${fmtPct(up)} upside` : null].filter(Boolean).join(" · ") || undefined });
  }
  const ins = sig.insider;
  if (ins?.available) {
    const nb = num(ins.net_buy_90d_usd), ns = num(ins.net_sell_90d_usd);
    const net = (nb || 0) - (ns || 0);
    tiles.push({ label: "Insider 90d", value: net >= 0 ? `Net buy ${fmtMoney(Math.abs(net))}` : `Net sell ${fmtMoney(Math.abs(net))}`, tone: net > 0 ? "good" : net < 0 ? "bad" : "muted", sub: ins.clustering ? humanize(String(ins.clustering)) : undefined });
  }
  const tr = sig.transcript;
  if (tr?.available) {
    tiles.push({ label: "Mgmt tone", value: tr.management_tone ? humanize(String(tr.management_tone)) : "—", tone: /optim|positive/i.test(String(tr.management_tone)) ? "good" : /caution|negative/i.test(String(tr.management_tone)) ? "warn" : "muted", sub: tr.guidance_direction ? `guidance ${humanize(String(tr.guidance_direction))}` : undefined });
  }
  const nw = sig.news;
  if (nw?.available) {
    tiles.push({ label: "News 30d", value: nw.sentiment_trend ? humanize(String(nw.sentiment_trend)) : `${nw.event_count_30d ?? 0} events`, tone: /positive/i.test(String(nw.sentiment_trend)) ? "good" : /negative/i.test(String(nw.sentiment_trend)) ? "bad" : "muted", sub: shorten(nw.latest_event, 40) });
  }
  const inst = sig.institutional;
  if (inst?.available) {
    const top = Array.isArray(inst.top_holders) && inst.top_holders[0];
    tiles.push({ label: "Institutional", value: inst.qoq_flow ? humanize(String(inst.qoq_flow)) : "—", tone: /accumulat/i.test(String(inst.qoq_flow)) ? "good" : /trim|exit/i.test(String(inst.qoq_flow)) ? "warn" : "muted", sub: top?.institution ? shorten(top.institution, 28) : undefined });
  }
  const sh = sig.short;
  if (sh?.available && num(sh.short_pct) != null) {
    tiles.push({ label: "Short interest", value: `${fmtPctPlain(sh.short_pct)} float`, tone: num(sh.short_pct)! > 0.1 ? "warn" : "muted", sub: sh.short_trend ? humanize(String(sh.short_trend)) : undefined });
  }
  const g = sig.guidance;
  if (g?.available && g.beat_miss_record) {
    tiles.push({ label: "Guidance record", value: shorten(g.beat_miss_record, 22) || "—", tone: g.guidance_credibility === "high" ? "good" : g.guidance_credibility === "low" ? "warn" : "muted" });
  }

  const segs = sig.segments?.available && Array.isArray(sig.segments.by_revenue) ? sig.segments.by_revenue : [];
  const ss = sig.short_seller?.available && Array.isArray(sig.short_seller.reports) ? sig.short_seller.reports : [];
  const pd = sig.pdufa?.available && Array.isArray(sig.pdufa.upcoming_decisions) ? sig.pdufa.upcoming_decisions : [];

  if (tiles.length === 0 && segs.length === 0 && ss.length === 0 && pd.length === 0) {
    return <Empty text={`No signal coverage on file for ${symbol || "this name"} yet.`} />;
  }

  return (
    <Card gap={10} padding="10px 12px" style={{ borderRadius: 8 }}>
      <CardHead label="Symbol intelligence" sub={symbol} />
      {tiles.length > 0 && <MetricGrid items={tiles} minTile={130} />}
      {segs.length > 0 && (
        <Section label="Revenue segments">
          <WeightBars items={segs.map((s: any) => ({ label: String(s.name ?? "—"), weight: num(s.pct) ?? 0 })).filter((s: any) => s.label !== "—")} />
        </Section>
      )}
      {ss.length > 0 && (
        <Section label="Short-seller reports">
          <RankedList rows={ss.map((r: any): RankedRow => ({ primary: String(r.firm ?? "—"), secondary: [r.date, r.credibility ? `${humanize(String(r.credibility))} credibility` : null].filter(Boolean).join(" · ") || undefined }))} />
        </Section>
      )}
      {pd.length > 0 && (
        <Section label="FDA / PDUFA calendar">
          <RankedList rows={pd.map((d: any): RankedRow => ({ primary: String(d.drug ?? "—"), secondary: d.indication ? shorten(d.indication, 40) : undefined, value: d.decision_date ? String(d.decision_date) : undefined }))} />
        </Section>
      )}
    </Card>
  );
}

// ─── OpportunitiesCard (get_opportunities → type "opportunities") ────

export function OpportunitiesCard({ data, onOpenResearch }: { data: any; onOpenResearch?: (s: string) => void }) {
  if (!data || typeof data !== "object") return null;
  const ops = Array.isArray(data.opportunities) ? data.opportunities : [];
  if (ops.length === 0) return <Empty text="No fresh opportunities on file right now." />;
  const stale = num(data.stale_count);

  return (
    <Card gap={8} padding="10px 12px" style={{ borderRadius: 8 }}>
      <CardHead label="Opportunities" sub={`${data.count ?? ops.length} ideas`} right={stale != null && stale > 0 ? <span style={{ fontSize: "0.62rem", color: "var(--muted)" }}>{stale} stale</span> : undefined} />
      <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
        {ops.slice(0, 10).map((o: any, i: number) => {
          const sym = String(o.symbol ?? "—").toUpperCase();
          const up = num(o.upside_potential) ?? num(o.estimated_upside);
          const conv = num(o.conviction);
          return (
            <div
              key={`${sym}-${i}`}
              role={onOpenResearch ? "button" : undefined}
              tabIndex={onOpenResearch ? 0 : undefined}
              onClick={onOpenResearch ? () => onOpenResearch(sym) : undefined}
              onKeyDown={onOpenResearch ? (e) => { if (e.key === "Enter") onOpenResearch(sym); } : undefined}
              style={{ display: "flex", flexDirection: "column", gap: 3, padding: "6px 8px", borderRadius: 6, background: "var(--bg-inset)", border: "1px solid var(--border, rgba(255,255,255,0.05))", cursor: onOpenResearch ? "pointer" : "default" }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <strong style={{ fontSize: "0.82rem", color: "var(--text)" }}>{sym}</strong>
                {o.view && <VerdictPill label={String(o.view)} />}
                <span style={{ flex: 1 }} />
                {conv != null && <span className="rd-num" style={{ fontSize: "0.7rem", color: "var(--muted)" }}>{Math.round(conv)} conv</span>}
                {up != null && <span className="rd-num" style={{ fontSize: "0.78rem", fontWeight: 700, color: "var(--text)" }}>{fmtPct(up)}</span>}
              </div>
              {shorten(o.thesis_short, 110) && <span style={{ fontSize: "0.72rem", color: "var(--text-2, var(--muted))", lineHeight: 1.4 }}>{shorten(o.thesis_short, 110)}</span>}
              {o.catalyst && <span style={{ fontSize: "0.64rem", color: "var(--muted)" }}>Catalyst: {shorten(o.catalyst, 60)}</span>}
            </div>
          );
        })}
      </div>
    </Card>
  );
}

// ─── EtfAnalysisCard (etf_analysis) ─────────────────────────────────

export function EtfAnalysisCard({ data }: { data: any }) {
  if (!data || typeof data !== "object") return null;
  if (data.error && !data.name) return <Empty text={String(data.error)} />;
  const sym = data.symbol ? String(data.symbol).toUpperCase() : "";

  const metrics: Metric[] = [];
  if (num(data.expense_ratio) != null) {
    const erFrac = num(data.expense_ratio)! <= 1.5 ? num(data.expense_ratio)! : num(data.expense_ratio)! / 100;
    metrics.push({ label: "Expense ratio", value: fmtPctPlain(data.expense_ratio, 2), tone: erFrac <= 0.002 ? "good" : erFrac > 0.007 ? "warn" : "muted" });
  }
  if (num(data.assets_under_management) != null) metrics.push({ label: "AUM", value: fmtMoney((num(data.assets_under_management)! < 1e6 ? num(data.assets_under_management)! * 1e6 : num(data.assets_under_management)!)) });
  if (num(data.total_holdings) != null) metrics.push({ label: "Holdings", value: `${Math.round(num(data.total_holdings)!).toLocaleString()}` });
  if (num(data.dividend_yield) != null) metrics.push({ label: "Div yield", value: fmtPctPlain(data.dividend_yield) });
  if (num(data.quality_score) != null) metrics.push({ label: "Quality", value: `${Math.round(num(data.quality_score)!)}/100`, tone: num(data.quality_score)! >= 70 ? "good" : num(data.quality_score)! >= 40 ? "warn" : "bad" });

  const perf: Metric[] = [];
  for (const [k, lab] of [["performance_1y", "1Y"], ["performance_3y", "3Y"], ["performance_5y", "5Y"], ["performance_10y", "10Y"]] as const) {
    const v = num(data[k]);
    if (v != null) perf.push({ label: lab, value: fmtPct(v), tone: v >= 0 ? "good" : "bad" });
  }

  const holdings: RankedRow[] = (Array.isArray(data.top_holdings) ? data.top_holdings : []).slice(0, 8).map((h: any): RankedRow => ({
    primary: String(h.symbol ?? h.name ?? "—").toUpperCase(),
    secondary: h.symbol && h.name ? shorten(h.name, 30) : undefined,
    value: num(h.weight_pct) != null ? fmtPctPlain(h.weight_pct) : undefined,
  }));

  // Sector allocation is absolute % (a top-N subset that need not sum to 100),
  // so render the real weights as a ranked list rather than a normalized bar.
  const sectorAlloc: RankedRow[] = data.sector_allocation && typeof data.sector_allocation === "object" && !Array.isArray(data.sector_allocation)
    ? Object.entries(data.sector_allocation)
        .map(([sector, w]): RankedRow => ({ primary: sector, value: num(w) != null ? fmtPctPlain(num(w)) : undefined }))
        .filter((s) => s.value != null)
        .sort((a, b) => (parseFloat(b.value!) || 0) - (parseFloat(a.value!) || 0))
        .slice(0, 8)
    : [];

  if (!metrics.length && !perf.length && !holdings.length) return <Empty text={`No ETF analysis available for ${sym} yet.`} />;

  return (
    <Card gap={10} padding="10px 12px" style={{ borderRadius: 8 }}>
      <CardHead label="ETF analysis" sub={data.name ? shorten(`${sym} · ${data.name}`, 40) : sym} />
      {metrics.length > 0 && <MetricGrid items={metrics} minTile={92} />}
      {perf.length > 0 && <Section label="Performance"><MetricGrid items={perf} minTile={64} /></Section>}
      {sectorAlloc.length > 0 && <Section label="Sector allocation"><RankedList rows={sectorAlloc} /></Section>}
      {holdings.length > 0 && <Section label="Top holdings"><RankedList rows={holdings} /></Section>}
    </Card>
  );
}

// ─── SectorLensCard (sector_lens) ───────────────────────────────────

export function SectorLensCard({ data, onOpenResearch }: { data: any; onOpenResearch?: (s: string) => void }) {
  if (!data || typeof data !== "object") return null;
  if (data.available === false) return <Empty text={String(data.message || `No sector data for ${data.sector || "this sector"}.`)} />;
  const m = data.medians || {};
  const metrics: Metric[] = [];
  if (num(m.pe_fwd) != null) metrics.push({ label: "Fwd P/E", value: fmtScore(m.pe_fwd, 1) });
  if (num(m.ps_fwd) != null) metrics.push({ label: "Fwd P/S", value: fmtScore(m.ps_fwd, 1) });
  if (num(m.ev_ebitda) != null) metrics.push({ label: "EV/EBITDA", value: fmtScore(m.ev_ebitda, 1) });
  if (num(m.rev_cagr_3y) != null) metrics.push({ label: "Rev CAGR 3y", value: fmtPct(m.rev_cagr_3y), tone: num(m.rev_cagr_3y)! > 0 ? "good" : "bad" });
  if (num(m.mom_12m) != null) metrics.push({ label: "Momentum 12m", value: fmtPct(m.mom_12m), tone: num(m.mom_12m)! > 0 ? "good" : "bad" });

  const top: RankedRow[] = (Array.isArray(data.top_by_score) ? data.top_by_score : []).slice(0, 6).map((s: any): RankedRow => ({
    primary: String(s.symbol ?? "—").toUpperCase(),
    secondary: num(s.pe_fwd) != null ? `Fwd P/E ${fmtScore(s.pe_fwd, 1)}` : undefined,
    value: num(s.score) != null ? fmtScore(s.score, 1) : undefined,
    onClick: onOpenResearch && s.symbol ? () => onOpenResearch(String(s.symbol).toUpperCase()) : undefined,
  }));

  if (!metrics.length && !top.length) return <Empty text="No sector lens data available." />;

  return (
    <Card gap={10} padding="10px 12px" style={{ borderRadius: 8 }}>
      <CardHead label="Sector lens" sub={[data.sector, num(data.count) != null ? `${data.count} names` : null].filter(Boolean).join(" · ")} />
      {metrics.length > 0 && <Section label="Sector medians"><MetricGrid items={metrics} minTile={88} /></Section>}
      {top.length > 0 && <Section label="Top by score"><RankedList rows={top} /></Section>}
    </Card>
  );
}

// ─── SupplyChainCard (supply_chain_map) ─────────────────────────────

export function SupplyChainCard({ data, onOpenResearch }: { data: any; onOpenResearch?: (s: string) => void }) {
  if (!data || typeof data !== "object") return null;
  if (data.available === false) return <Empty text={String(data.message || data.error || "No supply-chain data for this name.")} />;
  const sym = data.symbol ? String(data.symbol).toUpperCase() : "";

  const metrics: Metric[] = [];
  if (data.concentration_risk) metrics.push({ label: "Concentration risk", value: humanize(String(data.concentration_risk)), tone: /high/i.test(String(data.concentration_risk)) ? "bad" : /med/i.test(String(data.concentration_risk)) ? "warn" : "good" });
  if (num(data.top3_customer_pct) != null) metrics.push({ label: "Top-3 customers", value: fmtPctPlain(data.top3_customer_pct), tone: num(data.top3_customer_pct)! > (num(data.top3_customer_pct)! <= 1.5 ? 0.5 : 50) ? "warn" : "muted" });
  if (num(data.single_source_count) != null) metrics.push({ label: "Single-source", value: `${data.single_source_count}`, tone: num(data.single_source_count)! > 0 ? "warn" : "good" });

  const row = (x: any): RankedRow => ({
    primary: String(x.name ?? x.symbol ?? "—"),
    secondary: x.symbol && x.name ? String(x.symbol).toUpperCase() : undefined,
    value: num(x.concentration_pct) != null ? fmtPctPlain(x.concentration_pct) : undefined,
    onClick: onOpenResearch && x.symbol ? () => onOpenResearch(String(x.symbol).toUpperCase()) : undefined,
  });
  const customers: RankedRow[] = (Array.isArray(data.customers) ? data.customers : []).slice(0, 8).map(row);
  const suppliers: RankedRow[] = (Array.isArray(data.suppliers) ? data.suppliers : []).slice(0, 8).map(row);

  if (!metrics.length && !customers.length && !suppliers.length) return <Empty text={`No supply-chain map for ${sym} yet.`} />;

  return (
    <Card gap={10} padding="10px 12px" style={{ borderRadius: 8 }}>
      <CardHead label="Supply chain" sub={sym} />
      {metrics.length > 0 && <MetricGrid items={metrics} minTile={108} />}
      {customers.length > 0 && <Section label={`Key customers · ${data.customer_count ?? customers.length}`}><RankedList rows={customers} /></Section>}
      {suppliers.length > 0 && <Section label={`Key suppliers · ${data.supplier_count ?? suppliers.length}`}><RankedList rows={suppliers} /></Section>}
    </Card>
  );
}

// ─── SuperinvestorCard (superinvestor_holdings) ─────────────────────

export function SuperinvestorCard({ data, onOpenResearch }: { data: any; onOpenResearch?: (s: string) => void }) {
  if (!data || typeof data !== "object") return null;
  if (data.available === false) return <Empty text={String(data.message || "No superinvestor data on file.")} />;

  const holders = Array.isArray(data.holders) ? data.holders : [];
  const holdings = Array.isArray(data.holdings) ? data.holdings : [];

  if (holders.length > 0) {
    const rows: RankedRow[] = holders.slice(0, 10).map((h: any): RankedRow => ({
      primary: String(h.investor_name ?? "—"),
      secondary: h.trend ? humanize(String(h.trend)) : undefined,
      value: num(h.weight_pct) != null ? fmtPctPlain(h.weight_pct) : (num(h.position_value) != null ? fmtMoney(h.position_value) : undefined),
      valueTone: /accumulat/i.test(String(h.trend)) ? "good" : /trim|exit/i.test(String(h.trend)) ? "warn" : "muted",
    }));
    return (
      <Card gap={8} padding="10px 12px" style={{ borderRadius: 8 }}>
        <CardHead label="Superinvestor holders" sub={data.symbol ? String(data.symbol).toUpperCase() : undefined} />
        <RankedList rows={rows} max={10} />
      </Card>
    );
  }
  if (holdings.length > 0) {
    const rows: RankedRow[] = holdings.slice(0, 12).map((h: any): RankedRow => ({
      primary: String(h.symbol ?? "—").toUpperCase(),
      secondary: [h.company_name ? shorten(h.company_name, 26) : null, h.sector].filter(Boolean).join(" · ") || undefined,
      value: num(h.weight_pct) != null ? fmtPctPlain(h.weight_pct) : undefined,
      onClick: onOpenResearch && h.symbol ? () => onOpenResearch(String(h.symbol).toUpperCase()) : undefined,
    }));
    return (
      <Card gap={8} padding="10px 12px" style={{ borderRadius: 8 }}>
        <CardHead label="Portfolio" sub={data.investor ? shorten(String(data.investor), 32) : undefined} />
        <RankedList rows={rows} max={12} />
      </Card>
    );
  }
  return <Empty text="No superinvestor holdings on file." />;
}

// ─── IpoVerdictCard (ipo_verdict) ───────────────────────────────────

export function IpoVerdictCard({ data }: { data: any }) {
  if (!data || typeof data !== "object") return null;
  if (data.answer && !data.pricing_verdict) return <Empty text={String(data.answer)} />;
  const sym = data.symbol ? String(data.symbol).toUpperCase() : "";

  const targets: Metric[] = [];
  if (num(data.conviction) != null) targets.push({ label: "Conviction", value: `${Math.round(num(data.conviction)!)}/100` });
  if (num(data.target_first_trade) != null) targets.push({ label: "First trade", value: fmtMoney(data.target_first_trade) });
  if (num(data.target_post_lockup) != null) targets.push({ label: "Post-lockup", value: fmtMoney(data.target_post_lockup) });

  const bull = (Array.isArray(data.bull_cases) ? data.bull_cases : []).slice(0, 3);
  const bear = (Array.isArray(data.bear_cases) ? data.bear_cases : []).slice(0, 3);

  if (!data.pricing_verdict && !targets.length && !bull.length && !bear.length) return <Empty text={`No IPO verdict for ${sym} yet.`} />;

  return (
    <Card gap={10} padding="10px 12px" style={{ borderRadius: 8 }}>
      <CardHead label="IPO verdict" sub={sym} right={data.risk_reward ? <span style={{ fontSize: "0.62rem", color: "var(--muted)" }}>{humanize(String(data.risk_reward))} R/R</span> : undefined} />
      {data.pricing_verdict && (
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <VerdictPill label={humanize(String(data.pricing_verdict))} />
          {data.valuation_vs_peers && <span style={{ fontSize: "0.7rem", color: "var(--muted)" }}>{shorten(data.valuation_vs_peers, 48)}</span>}
        </div>
      )}
      {shorten(data.thesis, 160) && <div style={{ fontSize: "0.82rem", color: "var(--text)", lineHeight: 1.5 }}>{shorten(data.thesis, 160)}</div>}
      {targets.length > 0 && <MetricGrid items={targets} minTile={90} />}
      {bull.length > 0 && <Section label="Bull case"><BulletList items={bull} tone="good" /></Section>}
      {bear.length > 0 && <Section label="Bear case"><BulletList items={bear} tone="bad" /></Section>}
    </Card>
  );
}

// ─── StressRankingCard (portfolio_stress_ranking) ───────────────────

export function StressRankingCard({ data, onOpenResearch }: { data: any; onOpenResearch?: (s: string) => void }) {
  if (!data || typeof data !== "object") return null;
  const holdings = Array.isArray(data.holdings) ? data.holdings : [];
  if (holdings.length === 0) return <Empty text="No stress ranking available — connect holdings first." />;

  const rows: RankedRow[] = holdings.slice(0, 12).map((h: any): RankedRow => {
    const score = num(h.stress_score);
    return {
      primary: String(h.symbol ?? "—").toUpperCase(),
      secondary: [h.primary_risk ? humanize(String(h.primary_risk)) : null, h.recommendation ? humanize(String(h.recommendation)) : null].filter(Boolean).join(" · ") || undefined,
      value: score != null ? `${Math.round(score)}` : undefined,
      valueTone: score != null ? (score >= 70 ? "bad" : score >= 40 ? "warn" : "good") : "muted",
      onClick: onOpenResearch && h.symbol ? () => onOpenResearch(String(h.symbol).toUpperCase()) : undefined,
    };
  });

  return (
    <Card gap={8} padding="10px 12px" style={{ borderRadius: 8 }}>
      <CardHead label="Stress ranking" sub="most vulnerable first" right={data.portfolio_resilience ? <span style={{ fontSize: "0.62rem", color: "var(--muted)" }}>{humanize(String(data.portfolio_resilience))} resilience</span> : undefined} />
      <RankedList rows={rows} max={12} />
    </Card>
  );
}

// ─── MarketPulseCard (market_pulse) ─────────────────────────────────

export function MarketPulseCard({ data }: { data: any }) {
  if (!data || typeof data !== "object") return null;
  if (data.available === false) return <Empty text={String(data.message || "No market read on file.")} />;

  const metrics: Metric[] = [];
  const rp = num(data.recession_prob);
  if (rp != null) metrics.push({ label: "Recession prob", value: fmtPctPlain(rp), tone: rp > (rp <= 1.5 ? 0.4 : 40) ? "bad" : rp > (rp <= 1.5 ? 0.2 : 20) ? "warn" : "good" });
  if (data.rate_trend) metrics.push({ label: "Rates", value: humanize(String(data.rate_trend)) });
  if (num(data.expansion_score) != null) metrics.push({ label: "Expansion score", value: fmtScore(data.expansion_score, 1) });

  const breadth = data.breadth;
  const rotation = data.rotation;
  const signals = Array.isArray(data.active_signals) ? data.active_signals.map((s: string) => humanize(String(s))) : [];

  return (
    <Card gap={10} padding="10px 12px" style={{ borderRadius: 8 }}>
      <CardHead label="Market pulse" sub={data.regime ? humanize(String(data.regime)) : undefined} right={data.as_of ? <span style={{ fontSize: "0.6rem", color: "var(--muted)" }}>{String(data.as_of)}</span> : undefined} />
      {metrics.length > 0 && <MetricGrid items={metrics} minTile={104} />}
      {signals.length > 0 && <Section label="Active signals"><Chips items={signals} /></Section>}
      {breadth?.available && num(breadth.pct_positive_12m) != null && (
        <Line>Breadth: <strong style={{ color: "var(--text)" }}>{fmtPctPlain(breadth.pct_positive_12m)}</strong> of names in 12m uptrend{breadth.breadth_signal ? ` · ${humanize(String(breadth.breadth_signal))}` : ""}</Line>
      )}
      {rotation?.available && (
        <Section label={`Rotation${rotation.rotation_direction ? ` · ${humanize(String(rotation.rotation_direction))}` : ""}`}>
          <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
            {Array.isArray(rotation.leading_sectors) && rotation.leading_sectors.length > 0 && (
              <div style={{ display: "flex", gap: 6, alignItems: "baseline" }}><span style={{ fontSize: "0.62rem", color: "var(--tone-good, var(--muted))", minWidth: 52 }}>Leading</span><Chips items={rotation.leading_sectors.map((s: string) => String(s))} /></div>
            )}
            {Array.isArray(rotation.lagging_sectors) && rotation.lagging_sectors.length > 0 && (
              <div style={{ display: "flex", gap: 6, alignItems: "baseline" }}><span style={{ fontSize: "0.62rem", color: "var(--tone-bad, var(--muted))", minWidth: 52 }}>Lagging</span><Chips items={rotation.lagging_sectors.map((s: string) => String(s))} /></div>
            )}
          </div>
        </Section>
      )}
    </Card>
  );
}

// ─── shared bullet list (IPO bull/bear) ─────────────────────────────

function BulletList({ items, tone }: { items: any[]; tone: Tone }) {
  const dot = tone === "good" ? "var(--tone-good, var(--muted))" : tone === "bad" ? "var(--tone-bad, #f87171)" : "var(--muted)";
  return (
    <ul style={{ margin: 0, padding: 0, listStyle: "none", display: "flex", flexDirection: "column", gap: 3 }}>
      {items.map((it, i) => (
        <li key={i} style={{ display: "flex", gap: 6, alignItems: "flex-start", fontSize: "0.76rem", color: "var(--text-2, var(--text))", lineHeight: 1.45 }}>
          <span aria-hidden style={{ width: 6, minWidth: 6, height: 6, borderRadius: 3, background: dot, marginTop: 6 }} />
          <span>{typeof it === "string" ? it : (it?.title || it?.body || JSON.stringify(it))}</span>
        </li>
      ))}
    </ul>
  );
}
