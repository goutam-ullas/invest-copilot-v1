"use client";

import { useCallback, useEffect, useState } from "react";
import { sectorDetail } from "@/lib/client";
import { useChat } from "@/providers/ChatProvider";
import {
  BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, Cell, ReferenceLine,
} from "recharts";
import { getChartColors, getGridColors, getSeriesColors, getTooltipStyle } from "@/components/charts/theme";
import { isRedesignOn } from "@/lib/useRedesign";

type Company = {
  symbol: string;
  pe_fwd: number | null;
  ev_ebitda: number | null;
  mom_12m: number | null;
  score_total: number | null;
  score_quality: number | null;
  score_value: number | null;
  score_momentum: number | null;
  market_cap: number | null;
  verdict: string | null;
  conviction: number | null;
};

type Holding = {
  symbol: string;
  qty: number | null;
  mkt_value: number | null;
  weight: number | null;
  name: string | null;
};

type SectorData = {
  ok: boolean;
  regime: any;
  sector: any;
  top_companies: Company[];
  portfolio_holdings: Holding[];
  all_sector_valuations: { sector: string; median_pe: number | null; median_ev_ebitda: number | null }[];
};

const REC_LABELS: Record<string, string> = {
  overweight: "Conditions favor this sector",
  neutral: "No strong signal either way",
  underweight: "Headwinds ahead",
};

function fmtCap(v: number | null): string {
  if (!v) return "—";
  if (v >= 1e12) return `$${(v / 1e12).toFixed(1)}T`;
  if (v >= 1e9) return `$${(v / 1e9).toFixed(0)}B`;
  if (v >= 1e6) return `$${(v / 1e6).toFixed(0)}M`;
  return `$${v.toLocaleString()}`;
}

type Props = {
  sector: string;
  onBack: () => void;
  onOpenResearch: (symbol: string) => void;
};

export function SectorDetailPage({ sector, onBack, onOpenResearch }: Props) {
  const [data, setData] = useState<SectorData | null>(null);
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState<"thesis" | "valuation" | "companies" | "risk">("thesis");
  const { sendMessage, toggleChatDrawer } = useChat();

  const askDawo = useCallback((prompt: string) => {
    toggleChatDrawer();
    sendMessage(prompt, { screen: "opportunities" });
  }, [sendMessage, toggleChatDrawer]);

  useEffect(() => {
    setLoading(true);
    sectorDetail(sector)
      .then((d) => setData(d as SectorData))
      .catch(() => setData(null))
      .finally(() => setLoading(false));
  }, [sector]);

  if (loading) return <div className="sdLoading">Loading {sector} research...</div>;
  if (!data?.ok || !data.sector) return <div className="sdLoading">Sector data not available.</div>;

  const s = data.sector;
  const v = s.valuations || {};
  const rb = s.revision_breadth;
  const rec = REC_LABELS[s.recommendation] || "Neutral";

  return (
    <div className="sectorDetail">
      {/* Header */}
      <div className="sdHeader">
        <button className="sdBack" onClick={onBack}>← Back to sectors</button>
        <h1 className="sdTitle rd-display">{sector}</h1>
        <div className="sdSubtitle">
          <span className="sdRec">{rec}</span>
          {v.valuation_label && <span className="sdValLabel rd-num">{v.median_pe}× P/E · {v.valuation_label}</span>}
        </div>
      </div>

      {/* Tabs */}
      <div className="sdTabs">
        {(["thesis", "valuation", "companies", "risk"] as const).map((t) => (
          <button key={t} className={`sdTab${tab === t ? " sdTabActive" : ""}`} onClick={() => setTab(t)}>
            {t === "thesis" ? "Thesis" : t === "valuation" ? "Valuation" : t === "companies" ? "Companies" : "Risk"}
          </button>
        ))}
      </div>

      {/* Tab content */}
      <div className="sdContent">
        {tab === "thesis" && <ThesisTab sector={s} rb={rb} askDawo={askDawo} holdings={data.portfolio_holdings} />}
        {tab === "valuation" && <ValuationTab sector={s} allSectors={data.all_sector_valuations} currentSector={sector} />}
        {tab === "companies" && <CompaniesTab companies={data.top_companies} holdings={data.portfolio_holdings} onOpenResearch={onOpenResearch} />}
        {tab === "risk" && <RiskTab sector={s} askDawo={askDawo} />}
      </div>
    </div>
  );
}

// ─── Thesis Tab ─────────────────────────────────────────────────────

function ThesisTab({ sector: s, rb, askDawo, holdings }: { sector: any; rb: any; askDawo: (p: string) => void; holdings: Holding[] }) {
  return (
    <div className="sdSection">
      {/* Narrative */}
      {(s.market_implied_view || s.priced_in_summary) && (
        <div className="sdNarrative">
          {s.market_implied_view && <p>{s.market_implied_view}</p>}
          {s.priced_in_summary && <p>{s.priced_in_summary}</p>}
        </div>
      )}

      {/* Revision breadth */}
      {rb && rb.sample_size >= 5 && (
        <div className="sdCard">
          <div className="sdCardLabel rd-sechead">Earnings revisions (60 days)</div>
          <div className="sdCardRow">
            <span className="rd-num">{rb.pct_up.toFixed(0)}% raised</span>
            <span className="rd-num">{rb.pct_down.toFixed(0)}% lowered</span>
            <span className="rd-num" style={{ fontWeight: 600 }}>Net {rb.net > 0 ? "+" : ""}{rb.net.toFixed(0)}%</span>
          </div>
          <div className="sdCardMeta">
            {rb.net > 10 ? "Analysts are becoming more optimistic about earnings in this sector." :
             rb.net < -10 ? "Analysts are cutting earnings expectations — a cautious signal." :
             "Mixed revision activity — no clear direction from analysts."}
          </div>
        </div>
      )}

      {/* Score breakdown */}
      <div className="sdCard">
        <div className="sdCardLabel rd-sechead">What drives this view</div>
        <div className="sdFactors">
          <Factor label="Macro environment" score={s.macro_fit} />
          <Factor label="Cycle positioning" score={s.cycle_fit} />
          <Factor label="Industry trends" score={s.industry_fit} />
        </div>
      </div>

      {/* Portfolio connection */}
      {holdings.length > 0 && (
        <div className="sdCard">
          <div className="sdCardLabel rd-sechead">Your holdings in {s.sector}</div>
          {holdings.map((h) => (
            <div key={h.symbol} className="sdHolding">
              <span className="sdHoldingSym">{h.symbol}</span>
              <span className="sdHoldingName">{h.name}</span>
              <span className="sdHoldingVal rd-num">{h.weight != null ? `${(h.weight * 100).toFixed(1)}%` : "—"}</span>
            </div>
          ))}
        </div>
      )}

      <button className="sdAskDawo" onClick={() => askDawo(`Deep dive on ${s.sector}. What's the strongest bull case and what's the biggest risk I should watch?`)}>
        Ask Dawo for a deeper take
      </button>
    </div>
  );
}

function Factor({ label, score }: { label: string; score: number | null }) {
  if (score == null) return null;
  const desc = score > 0.1 ? "Supportive" : score < -0.1 ? "Headwind" : "Neutral";
  return (
    <div className="sdFactor">
      <span className="sdFactorLabel">{label}</span>
      <span className="sdFactorValue">{desc}</span>
    </div>
  );
}

// ─── Valuation Tab ──────────────────────────────────────────────────

function ValuationTab({ sector: s, allSectors, currentSector }: { sector: any; allSectors: any[]; currentSector: string }) {
  const v = s.valuations || {};
  const chartData = allSectors
    .filter((x) => x.median_pe != null)
    .sort((a, b) => (b.median_pe || 0) - (a.median_pe || 0));

  // House-style chart palette (theme- + redesign-aware, resolved at render).
  // Batch 3a swapped this chart's CSS-var attrs for getChartColors()/getGrid/
  // getSeries/getTooltip literals, but those helpers are NOT redesign-gated, so
  // flag-OFF prod silently changed (the audit regression). Gate every swapped
  // attr here: flag-ON uses the house-style literal (var() can't resolve in a
  // Recharts SVG attr); flag-OFF restores the EXACT original CSS-var values.
  const rd = isRedesignOn();
  const c = getChartColors();
  const grid = getGridColors();
  const series = getSeriesColors();
  const xAxisTickFill = rd ? c.axis : "var(--muted)";
  const yAxisTickFill = rd ? c.labelFill : "var(--text-2)";
  const refLineStroke = rd ? grid.referenceLine : "var(--border-strong)";
  const refLineLabelFill = rd ? c.axis : "var(--muted)";
  const barCurrentFill = rd ? series.primary : "var(--text)";
  const barOtherFill = rd ? c.mutedBar : "rgba(var(--overlay-rgb), 0.12)";
  const tooltip = rd
    ? getTooltipStyle()
    : {
        contentStyle: { background: "var(--card)", border: "1px solid var(--border)", borderRadius: 6, fontSize: "0.78rem" },
        labelStyle: { color: "var(--text)" },
        itemStyle: { color: "var(--text-2)" },
      };

  return (
    <div className="sdSection">
      {/* Context paragraph */}
      {v.median_pe != null && v.market_median_pe != null && (
        <div className="sdNarrative">
          <p>
            {currentSector} trades at <strong className="rd-num">{v.median_pe}×</strong> next year's earnings
            {v.valuation_label === "expensive" ? `, which is ${Math.round(((v.median_pe / v.market_median_pe) - 1) * 100)}% above` :
             v.valuation_label === "cheap" ? `, which is ${Math.round((1 - (v.median_pe / v.market_median_pe)) * 100)}% below` : ", roughly in line with"}
            {" "}the market average of {v.market_median_pe}×.
            {v.median_ev_ebitda != null && ` On an enterprise value basis, EV/EBITDA is ${v.median_ev_ebitda}×.`}
          </p>
        </div>
      )}

      {/* Sector comparison chart */}
      {chartData.length > 0 && (
        <div className="sdCard">
          <div className="sdCardLabel rd-sechead">P/E across all sectors</div>
          <div style={{ width: "100%", height: Math.max(280, chartData.length * 32) }}>
            <ResponsiveContainer>
              <BarChart data={chartData} layout="vertical" margin={{ left: 120, right: 20, top: 5, bottom: 5 }}>
                <XAxis type="number" tick={{ fill: xAxisTickFill, fontSize: 11 }} axisLine={false} tickLine={false} />
                <YAxis type="category" dataKey="sector" tick={{ fill: yAxisTickFill, fontSize: 12 }} axisLine={false} tickLine={false} width={115} />
                <Tooltip
                  contentStyle={tooltip.contentStyle}
                  labelStyle={tooltip.labelStyle}
                  itemStyle={tooltip.itemStyle}
                  formatter={(val: number) => [`${val.toFixed(1)}×`, "P/E"]}
                />
                {v.market_median_pe && <ReferenceLine x={v.market_median_pe} stroke={refLineStroke} strokeDasharray="3 3" label={{ value: `Mkt ${v.market_median_pe}×`, position: "top", fill: refLineLabelFill, fontSize: 10 }} />}
                <Bar dataKey="median_pe" radius={[0, 3, 3, 0]}>
                  {chartData.map((entry) => (
                    <Cell key={entry.sector} fill={entry.sector === currentSector ? barCurrentFill : barOtherFill} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}
    </div>
  );
}

// ─── Companies Tab ──────────────────────────────────────────────────

function CompaniesTab({ companies, holdings, onOpenResearch }: { companies: Company[]; holdings: Holding[]; onOpenResearch: (s: string) => void }) {
  const heldSyms = new Set(holdings.map((h) => h.symbol));

  // Float held stocks to top
  const sorted = [...companies].sort((a, b) => {
    const aHeld = heldSyms.has(a.symbol) ? 1 : 0;
    const bHeld = heldSyms.has(b.symbol) ? 1 : 0;
    if (aHeld !== bHeld) return bHeld - aHeld;
    return (b.score_total ?? 0) - (a.score_total ?? 0);
  });

  return (
    <div className="sdSection">
      {sorted.length === 0 ? (
        <div className="sdEmpty">No companies found in this sector's screener universe.</div>
      ) : (
        <div className="sdCompanies">
          {sorted.map((c) => {
            const held = heldSyms.has(c.symbol);
            const holdingData = holdings.find((h) => h.symbol === c.symbol);
            return (
              <div key={c.symbol} className={`sdCompany${held ? " sdCompanyHeld" : ""}`} onClick={() => onOpenResearch(c.symbol)}>
                <div className="sdCompanyHeader">
                  <span className="sdCompanySym">{c.symbol}</span>
                  {c.verdict && <span className={`sdVerdict sdVerdict-${c.verdict.toLowerCase()}`}>{c.verdict}</span>}
                  {c.conviction != null && <span className="sdConviction rd-num">{c.conviction}%</span>}
                  {held && <span className="sdHeldBadge">Held</span>}
                </div>
                <div className="sdCompanyMetrics">
                  {c.pe_fwd != null && <span className="rd-num">P/E {c.pe_fwd.toFixed(0)}×</span>}
                  {c.mom_12m != null && <span className="rd-num">12M {c.mom_12m >= 0 ? "+" : ""}{(c.mom_12m * 100).toFixed(0)}%</span>}
                  {fmtCap(c.market_cap) !== "—" && <span className="rd-num">{fmtCap(c.market_cap)}</span>}
                  {held && holdingData?.weight != null && <span className="rd-num">Your weight: {(holdingData.weight * 100).toFixed(1)}%</span>}
                </div>
                <span className="sdResearchLink">Research →</span>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

// ─── Risk Tab ───────────────────────────────────────────────────────

function RiskTab({ sector: s, askDawo }: { sector: any; askDawo: (p: string) => void }) {
  const sectorName = s?.sector || "this";
  const industries = Array.isArray(s?.industries) ? s.industries : [];

  return (
    <div className="sdSection">
      {s?.priced_in_summary ? (
        <div className="sdNarrative">
          <p><strong>Where consensus may be wrong:</strong> {s.priced_in_summary}</p>
        </div>
      ) : (
        <div className="sdEmpty">No specific risk narrative available for this sector.</div>
      )}

      {/* Industries with risks */}
      {industries.length > 0 && (
        <div className="sdCard">
          <div className="sdCardLabel rd-sechead">Industry risks</div>
          {industries.map((ind: any, idx: number) => {
            const risks = Array.isArray(ind?.risks) ? ind.risks : [];
            return (
              <div key={ind?.industry || idx} className="sdIndustryRisk">
                <span className="sdIndustryName">{ind?.industry || "Unknown"}</span>
                {ind?.regulatory_pressure && ind.regulatory_pressure !== "low" && (
                  <span className="sdRiskFlag">Regulatory: {ind.regulatory_pressure}</span>
                )}
                {risks.length > 0 && (
                  <ul className="sdRiskList">
                    {risks.slice(0, 3).map((r: any, i: number) => (
                      <li key={i}>{typeof r === "string" ? r : r?.name || r?.description || JSON.stringify(r)}</li>
                    ))}
                  </ul>
                )}
              </div>
            );
          })}
        </div>
      )}

      <button className="sdAskDawo" onClick={() => askDawo(`What are the biggest risks for the ${sectorName} sector right now? What events should I watch and what would change the outlook?`)}>
        Ask Dawo about risks
      </button>
    </div>
  );
}
