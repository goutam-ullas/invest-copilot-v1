"use client";

import { useEffect, useState, useCallback, useRef } from "react";
import { useChat } from "@/providers/ChatProvider";
import {
  portfolioXray, portfolioRiskAnalytics, portfolioFactorExposure, portfolioMetrics,
  portfolioPerformance, portfolioPositions, portfolioStressTestAll, portfolioEnrichedHoldings,
  portfolioReview,
} from "@/lib/client";
import {
  LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, Area, AreaChart,
  BarChart, Bar, CartesianGrid, ReferenceLine, Cell, Legend,
} from "recharts";
// Inline chart components moved to CopilotPanel

type Props = {
  onOpenResearch: (symbol: string) => void;
  onDataReady?: (data: { positions: any[]; totalValue: number; attentionItems: any[]; missingSectors: string[] }) => void;
};

type Section = "snapshot" | "attention" | "performance" | "risk" | "next_steps";

const SECTION_LABELS: Record<Section, string> = {
  snapshot: "Overview", attention: "Attention", performance: "Performance",
  risk: "Risk", next_steps: "Next Steps",
};


export function AnalysisTerminal({ onOpenResearch, onDataReady }: Props) {
  const { streaming, sendMessage, clearSuggestions } = useChat();

  const [activeSection, setActiveSection] = useState<Section>("snapshot");
  const [reviewData, setReviewData] = useState<any>(null);
  const [xray, setXray] = useState<any>(null);
  const [risk, setRisk] = useState<any>(null);
  const [factors, setFactors] = useState<any>(null);
  const [metricsData, setMetricsData] = useState<any>(null);
  const [perfData, setPerfData] = useState<any>(null);
  const [positions, setPositions] = useState<any[]>([]);
  const [dataLoading, setDataLoading] = useState(true);
  const [sortCol, setSortCol] = useState<string>("weight");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [perfWindow, setPerfWindow] = useState("year");
  const [stressData, setStressData] = useState<any>(null);
  const [enrichedHoldings, setEnrichedHoldings] = useState<any[]>([]);
  const [hoveredSector, setHoveredSector] = useState<{ name: string; weight: number; x: number; y: number } | null>(null);
  const donutRef = useRef<HTMLDivElement>(null);


  // Load portfolio data
  useEffect(() => {
    (async () => {
      try {
        const [x, r, f, m, pos, perf, stress, enriched, review] = await Promise.allSettled([
          portfolioXray().catch(() => null), portfolioRiskAnalytics().catch(() => null),
          portfolioFactorExposure().catch(() => null), portfolioMetrics().catch(() => null),
          portfolioPositions().catch(() => null), portfolioPerformance("year").catch(() => null),
          portfolioStressTestAll().catch(() => null), portfolioEnrichedHoldings().catch(() => null),
          portfolioReview().catch(() => null),
        ]);
        if (x.status === "fulfilled" && x.value) setXray(x.value?.xray || x.value);
        if (r.status === "fulfilled" && r.value) setRisk(r.value);
        if (f.status === "fulfilled" && f.value) setFactors(f.value);
        if (m.status === "fulfilled" && m.value) setMetricsData(m.value);
        if (pos.status === "fulfilled" && pos.value) setPositions(pos.value?.positions || []);
        if (perf.status === "fulfilled" && perf.value) setPerfData(perf.value);
        if (stress.status === "fulfilled" && stress.value) setStressData(stress.value);
        if (enriched.status === "fulfilled" && enriched.value) setEnrichedHoldings(enriched.value?.holdings || []);
        if (review.status === "fulfilled" && review.value) setReviewData(review.value);
      } finally { setDataLoading(false); }
    })();
  }, []);

  // Notify parent about loaded data (for Actions panel)
  useEffect(() => {
    if (!dataLoading && positions.length > 0 && onDataReady) {
      onDataReady({
        positions,
        totalValue: metricsData?.total_value || metricsData?.totalValue ||
          positions.reduce((sum: number, p: any) => sum + (p.mkt_value || 0), 0),
        attentionItems: reviewData?.review?.attention_items || [],
        missingSectors: xray?.missing_sectors || [],
      });
    }
  }, [dataLoading, positions, metricsData, reviewData, xray, onDataReady]);

  // Reload performance on window change
  useEffect(() => {
    portfolioPerformance(perfWindow).then((d) => d && setPerfData(d)).catch(() => {});
  }, [perfWindow]);


  // Section refs for scroll tracking
  const scrollRef = useRef<HTMLDivElement>(null);
  const sectionRefs = useRef<Record<string, HTMLElement | null>>({});
  const setSectionRef = useCallback((id: string) => (el: HTMLElement | null) => { sectionRefs.current[id] = el; }, []);

  // IntersectionObserver for active section tracking
  useEffect(() => {
    const observer = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        if (entry.isIntersecting) {
          setActiveSection(entry.target.id as Section);
          break;
        }
      }
    }, { root: scrollRef.current, rootMargin: "-10% 0px -80% 0px", threshold: 0 });
    Object.values(sectionRefs.current).forEach((el) => el && observer.observe(el));
    return () => observer.disconnect();
  }, [dataLoading]);

  const scrollToSection = (id: Section) => {
    sectionRefs.current[id]?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  // ── Actions ──────────────────────────────────────────────────────
  const investigate = useCallback(async (question: string) => {
    if (streaming) return;
    clearSuggestions();
    sendMessage(question);
  }, [streaming, clearSuggestions, sendMessage]);


  // ── Derived data ──────────────────────────────────────────────────
  const conc = xray?.concentration || {};
  const hhi = conc.hhi || 0;
  const maxSingle = conc.max_single;
  const topPct = typeof maxSingle === "object" ? (maxSingle.weight > 1 ? maxSingle.weight : maxSingle.weight * 100) : 0;
  const topSym = typeof maxSingle === "object" ? maxSingle.symbol : "";
  const missingSectors = xray?.missing_sectors || [];
  const rawSW = xray?.sector_weights || [];
  const totalSW = rawSW.reduce((s: number, sw: any) => s + (sw.weight || 0), 0);
  const swIsFraction = totalSW > 0 && totalSW <= 2.0;
  const sectorWeights = rawSW.map((sw: any) => ({ ...sw, weight: swIsFraction ? sw.weight * 100 : sw.weight }));
  const var95 = risk?.portfolio_var_95 || 0;
  const tilts = factors?.tilts_json || {};
  // Use realized beta from performance as canonical source (consistent everywhere)
  let betaRaw: any = perfData?.metrics?.beta;
  if (!betaRaw) { betaRaw = tilts?.beta; if (betaRaw && typeof betaRaw === "object") betaRaw = betaRaw.portfolio ?? betaRaw.tilt ?? betaRaw.value; }
  if (!betaRaw && risk?.portfolio_beta) betaRaw = risk.portfolio_beta;
  const beta = betaRaw && !isNaN(Number(betaRaw)) ? Number(betaRaw) : null;
  const posCount = xray?.concentration?.position_count || positions.length || 0;
  const totalValue = (metricsData?.total_value ?? metricsData?.totalValue ??
    positions.reduce((sum: number, p: any) => sum + (p.mkt_value || 0), 0)) ||
    enrichedHoldings.reduce((sum: number, h: any) => sum + (h.mkt_value || 0), 0);
  const dayPL = metricsData?.day_change || 0;
  const dayPLPct = metricsData?.day_change_pct || 0;

  // Sorted positions for tables
  const sortedPositions = [...positions].sort((a, b) => {
    const aVal = sortCol === "weight" ? (a.mkt_value || 0) / (totalValue || 1) :
      sortCol === "pnl_pct" ? ((a.mkt_price || 0) - (a.avg_cost || 0)) / (a.avg_cost || 1) :
      sortCol === "mkt_value" ? (a.mkt_value || 0) :
      sortCol === "symbol" ? (a.symbol || "").localeCompare(b.symbol || "") : 0;
    const bVal = sortCol === "weight" ? (b.mkt_value || 0) / (totalValue || 1) :
      sortCol === "pnl_pct" ? ((b.mkt_price || 0) - (b.avg_cost || 0)) / (b.avg_cost || 1) :
      sortCol === "mkt_value" ? (b.mkt_value || 0) :
      sortCol === "symbol" ? (b.symbol || "").localeCompare(a.symbol || "") : 0;
    if (sortCol === "symbol") return sortDir === "asc" ? (aVal as number) : -(aVal as number);
    return sortDir === "desc" ? (bVal as number) - (aVal as number) : (aVal as number) - (bVal as number);
  });

  const handleSort = (col: string) => {
    if (sortCol === col) setSortDir(sortDir === "asc" ? "desc" : "asc");
    else { setSortCol(col); setSortDir("desc"); }
  };

  const fmtMoney = (v: number) => v >= 1e6 ? `$${(v/1e6).toFixed(1)}M` : v >= 1e3 ? `$${(v/1e3).toFixed(1)}K` : `$${v.toFixed(0)}`;
  const fmtPct = (v: number) => `${(v * 100).toFixed(1)}%`;
  const fmtPctDelta = (v: number) => { const p = (v * 100).toFixed(2); return v >= 0 ? `+${p}%` : `${p}%`; };


  // ═══════════════════════════════════════════════════════════════════
  // SECTION RENDERERS (one per section of the scrollable report)
  // ═══════════════════════════════════════════════════════════════════

  // Shared computed data for sections
  const sectorCount = sectorWeights.length;
  const totalReturn = perfData?.metrics?.total_return;
  const sharpe = perfData?.metrics?.sharpe_ratio;
  const maxDD = perfData?.metrics?.max_drawdown;
  const attentionItems = reviewData?.review?.attention_items || [];
  const overallStatus = reviewData?.review?.overall_status || "unknown";
  const flaggedHoldings = enrichedHoldings.filter((h: any) => h.forensic_flag);
  const COLORS = ["#3388CC", "#22c55e", "#f59e0b", "#ef4444", "#8b5cf6", "#06b6d4", "#ec4899", "#14b8a6", "#f97316", "#6366f1", "#84cc16"];
  const SP500_SECTORS: Record<string, number> = {
    "Technology": 32, "Healthcare": 12, "Financial Services": 13, "Consumer Cyclical": 10,
    "Communication Services": 9, "Industrials": 8, "Consumer Defensive": 6,
    "Energy": 4, "Utilities": 2, "Real Estate": 2, "Basic Materials": 2,
  };

  // Stress chart data — backend returns { scenario, estimated_total_loss_pct (already %), benchmark_impact_pct (already %) }
  const scenarios = stressData?.scenarios || stressData?.results || [];
  const stressChartData = (Array.isArray(scenarios) ? scenarios : Object.entries(stressData?.scenarios || {}).map(([name, data]: [string, any]) => ({
    scenario: name,
    // Backend fields: estimated_total_loss_pct and benchmark_impact_pct are already in % form
    estimated_total_loss_pct: data?.estimated_total_loss_pct ?? null,
    benchmark_impact_pct: data?.benchmark_impact_pct ?? null,
    // Fallback fields from other shapes (already fraction-based, need *100)
    portfolio_impact: data?.portfolio_impact ?? null,
    benchmark_impact: data?.benchmark_impact ?? null,
  }))).map((s: any) => {
    // Determine portfolio loss % — prefer the already-% fields, then multiply fraction fields by 100
    const portPct = s.estimated_total_loss_pct ?? (s.portfolio_impact != null ? s.portfolio_impact * 100 : s.impact != null ? s.impact * 100 : 0);
    const benchPct = s.benchmark_impact_pct ?? (s.benchmark_impact != null ? s.benchmark_impact * 100 : s.sp500_impact != null ? s.sp500_impact * 100 : 15);
    return {
      name: (s.scenario || s.name || "Unknown").replace(/_/g, " ").replace(/\b\w/g, (c: string) => c.toUpperCase()),
      portfolio: -Math.abs(portPct as number),
      benchmark: -Math.abs(benchPct as number),
    };
  }).filter((s: any) => s.portfolio !== 0).slice(0, 4);

  // Performance chart data
  const perfChartData = (perfData?.dates || []).map((d: string, i: number) => ({
    label: new Date(d).toLocaleDateString("en-US", { month: "short", day: "numeric" }),
    portfolio: ((perfData?.portfolio_return_series?.[i] || 0) * 100),
    spy: ((perfData?.benchmarks?.SPY?.[i] || 0) * 100),
  }));

  // Drawdown data
  const drawdownData: { label: string; portfolio: number; spy: number }[] = [];
  if (perfData?.portfolio_return_series && perfData?.dates) {
    let maxPort = -Infinity, maxSpy = -Infinity;
    for (let i = 0; i < perfData.dates.length; i++) {
      const pNav = 1 + (perfData.portfolio_return_series[i] || 0);
      const sNav = 1 + (perfData.benchmarks?.SPY?.[i] || 0);
      maxPort = Math.max(maxPort, pNav);
      maxSpy = Math.max(maxSpy, sNav);
      drawdownData.push({
        label: new Date(perfData.dates[i]).toLocaleDateString("en-US", { month: "short", day: "numeric" }),
        portfolio: ((pNav / maxPort - 1) * 100),
        spy: ((sNav / maxSpy - 1) * 100),
      });
    }
  }

  // Monthly returns heatmap data
  const monthlyReturns: Record<string, Record<string, number>> = {};
  if (perfData?.dates && perfData?.portfolio_return_series) {
    for (let i = 0; i < perfData.dates.length; i++) {
      const d = new Date(perfData.dates[i]);
      const year = d.getFullYear().toString();
      const month = d.getMonth();
      if (!monthlyReturns[year]) monthlyReturns[year] = {};
      monthlyReturns[year][month] = perfData.portfolio_return_series[i] || 0;
    }
    const years = Object.keys(monthlyReturns).sort();
    for (const year of years) {
      const months = Object.keys(monthlyReturns[year]).map(Number).sort((a, b) => a - b);
      let prev = 0;
      for (const m of months) {
        const curr = monthlyReturns[year][m];
        monthlyReturns[year][m] = ((1 + curr) / (1 + prev) - 1) * 100;
        prev = curr;
      }
    }
  }
  const heatmapYears = Object.keys(monthlyReturns).sort().slice(-5);
  const monthNames = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  const worstScenario = stressChartData.length > 0 ? stressChartData.reduce((a: any, b: any) => a.portfolio < b.portfolio ? a : b) : null;
  // Overweight positions: try from positions first, fall back to enriched holdings
  const overweight = totalValue > 0
    ? sortedPositions.filter((p) => (p.mkt_value || 0) / totalValue > 0.15).map((p) => ({ ...p, weight: (p.mkt_value || 0) / totalValue }))
    : enrichedHoldings.filter((h: any) => (h.current_weight || 0) > 0.15).map((h: any) => ({ ...h, weight: h.current_weight || 0 }));

  // ── Derived: S&P 500 last return for narrative ──
  const spReturn = perfData?.benchmarks?.SPY ? perfData.benchmarks.SPY[perfData.benchmarks.SPY.length - 1] || 0 : null;

  // ── Section: Snapshot ──────────────────────────────────────────
  const renderSnapshot = () => {
    const handleDonutHover = (e: React.MouseEvent<SVGPathElement>, sector: string, weight: number) => {
      if (!donutRef.current) return;
      const rect = donutRef.current.getBoundingClientRect();
      setHoveredSector({ name: sector, weight, x: e.clientX - rect.left, y: e.clientY - rect.top });
    };

    return (
    <section className="rptSection">
      <h2 className="rptSectionTitle">Overall Assessment</h2>
      <p className="rptNarrative">
        {totalValue > 0 ? <>Your <strong>{fmtMoney(totalValue)}</strong> portfolio holds</> : "Your portfolio holds"} {posCount} positions across {sectorCount} of 11 sectors.
        {totalReturn != null && totalReturn < -0.02 && spReturn != null
          ? ` It's been a challenging period — you're down ${Math.abs(totalReturn * 100).toFixed(1)}%${spReturn >= 0 ? `, while the S&P 500 is up ${(spReturn * 100).toFixed(1)}%` : `, compared to the S&P 500's ${(spReturn * 100).toFixed(1)}%`}.`
          : totalReturn != null && totalReturn >= 0.02
          ? ` Your portfolio is up ${(totalReturn * 100).toFixed(1)}%${spReturn != null ? ` ${totalReturn > spReturn ? "ahead of" : "trailing"} the S&P 500's ${(spReturn * 100).toFixed(1)}%` : ""}.`
          : totalReturn != null ? ` Returns are roughly flat at ${fmtPctDelta(totalReturn)}.` : ""}
        {beta != null && beta > 1.2 ? ` Your portfolio moves ${((beta - 1) * 100).toFixed(0)}% more than the market on average, which amplifies both gains and losses.` : ""}
        {hhi > 1500 ? ` Concentration is elevated — your top holding (${topSym}) accounts for ${topPct.toFixed(0)}% of your portfolio, which is ${topPct > 20 ? "well above" : "above"} the typical 3-5% single-stock weight.` : ""}
      </p>

      {/* Donut + Benchmark side-by-side */}
      <div className="rptSnapshotGrid">
        <div>
          <div className="rptChartLabel">Sector Allocation</div>
          <div ref={donutRef} style={{ position: "relative" }}>
            <svg viewBox="0 0 200 200" className="rptDonut">
              {(() => {
                let cumAngle = 0;
                return sectorWeights.map((s: any, i: number) => {
                  const pct = s.weight / 100;
                  const startAngle = cumAngle; cumAngle += pct * 360;
                  const r = 80, cx = 100, cy = 100;
                  const startRad = (startAngle - 90) * Math.PI / 180;
                  const endRad = (cumAngle - 90) * Math.PI / 180;
                  const largeArc = pct > 0.5 ? 1 : 0;
                  const x1 = cx + r * Math.cos(startRad), y1 = cy + r * Math.sin(startRad);
                  const x2 = cx + r * Math.cos(endRad), y2 = cy + r * Math.sin(endRad);
                  return (
                    <path key={i} d={`M ${cx} ${cy} L ${x1} ${y1} A ${r} ${r} 0 ${largeArc} 1 ${x2} ${y2} Z`}
                      fill={COLORS[i % COLORS.length]} opacity={hoveredSector?.name === s.sector ? 1 : 0.85}
                      style={{ cursor: "pointer", transition: "opacity 0.15s" }}
                      onMouseEnter={(e) => handleDonutHover(e, s.sector, s.weight)}
                      onMouseMove={(e) => handleDonutHover(e, s.sector, s.weight)}
                      onMouseLeave={() => setHoveredSector(null)}
                    />
                  );
                });
              })()}
              <circle cx="100" cy="100" r="45" fill="var(--bg)" />
              <text x="100" y="96" textAnchor="middle" fill="var(--fg)" fontSize="16" fontWeight="700">{sectorCount}</text>
              <text x="100" y="112" textAnchor="middle" fill="var(--muted)" fontSize="9">sectors</text>
            </svg>
            {hoveredSector && (
              <div className="rptDonutTooltip" style={{ left: hoveredSector.x, top: hoveredSector.y - 10 }}>
                {hoveredSector.name}: {hoveredSector.weight.toFixed(1)}%
              </div>
            )}
          </div>
          <div className="rptSectorLegend">
            {sectorWeights.slice(0, 6).map((s: any, i: number) => (
              <div key={s.sector} className="rptSectorLegendItem">
                <span style={{ color: COLORS[i % COLORS.length] }}>●</span>
                <span className="rptSectorLegendName">{s.sector}</span>
                <span className="rptSectorLegendPct">{s.weight.toFixed(1)}%</span>
              </div>
            ))}
          </div>
        </div>
        {/* Compact benchmark comparison */}
        {sectorWeights.length > 0 && (
          <div>
            <div className="rptChartLabel">vs S&P 500</div>
            <table className="anTable anTableCompact">
              <thead><tr><th className="anTh">Sector</th><th className="anTh anThRight">You</th><th className="anTh anThRight">S&P</th><th className="anTh" style={{ width: 100 }}>Delta</th></tr></thead>
              <tbody>
                {sectorWeights.map((s: any, i: number) => {
                  const spWeight = SP500_SECTORS[s.sector] || 0;
                  const diff = s.weight - spWeight;
                  return (
                    <tr key={s.sector} className="anTr">
                      <td className="anTd"><span style={{ color: COLORS[i % COLORS.length], marginRight: 6 }}>●</span>{s.sector}</td>
                      <td className="anTd anTdRight">{s.weight.toFixed(0)}%</td>
                      <td className="anTd anTdRight" style={{ color: "var(--muted)" }}>{spWeight}%</td>
                      <td className="anTd"><div style={{ display: "flex", alignItems: "center", gap: 4 }}><div style={{ width: Math.min(Math.abs(diff) * 2, 50), height: 7, borderRadius: 3, background: diff > 0 ? "#3388CC" : "#ef4444", opacity: 0.7 }} /><span style={{ fontSize: "0.68rem", color: diff > 0 ? "#3388CC" : "#ef4444" }}>{diff > 0 ? "+" : ""}{diff.toFixed(0)}%</span></div></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {missingSectors.length > 0 && (
              <div style={{ marginTop: 8, fontSize: "0.75rem", color: "var(--muted)" }}>No exposure: {missingSectors.join(", ")}</div>
            )}
          </div>
        )}
      </div>

      {/* Key metrics with interpretation */}
      <div className="rptMetricsRow">
        <div className="rptMetric">
          <span className="rptMetricLabel">YTD Return</span>
          <span className={`rptMetricValue ${totalReturn != null && totalReturn >= 0 ? "anGreen" : "anRed"}`}>{totalReturn != null ? fmtPctDelta(totalReturn) : "—"}</span>
          <span className="rptMetricInterp">{totalReturn != null && spReturn != null ? (totalReturn > spReturn ? "Beating the market" : "Trailing the market") : ""}</span>
        </div>
        <div className="rptMetric">
          <span className="rptMetricLabel">Beta</span>
          <span className={`rptMetricValue ${beta && beta > 1.3 ? "anRed" : ""}`}>{beta?.toFixed(2) || "—"}</span>
          <span className="rptMetricInterp">{beta ? (beta > 1.2 ? "More volatile than market" : beta < 0.8 ? "Less volatile than market" : "Moves with the market") : ""}</span>
        </div>
        <div className="rptMetric">
          <span className="rptMetricLabel">Concentration</span>
          <span className={`rptMetricValue ${hhi > 2000 ? "anRed" : hhi > 1500 ? "rptAmber" : "anGreen"}`}>{hhi > 2000 ? "High" : hhi > 1500 ? "Moderate" : "Low"}</span>
          <span className="rptMetricInterp">{hhi > 2000 ? "Top-heavy — consider diversifying" : hhi > 1500 ? "A few positions dominate" : "Well spread across holdings"}</span>
        </div>
      </div>
    </section>
  );
  };

  // ── Section: Attention (merged with Quality) ─────────────────
  // Derive attention items client-side if backend review is empty
  const derivedAttentionItems = (() => {
    if (attentionItems.length > 0) return attentionItems;
    if (dataLoading) return [];
    const items: any[] = [];
    for (const p of sortedPositions) {
      const weight = totalValue > 0 ? (p.mkt_value || 0) / totalValue * 100 : 0;
      if (weight > 20) {
        items.push({ severity: "high", type: "concentration", title: `${p.symbol} is ${weight.toFixed(0)}% of your portfolio`, explanation: `High single-stock concentration. A 30% drop in ${p.symbol} would cost ~${(weight * 0.30).toFixed(1)}% of your portfolio.`, symbol: p.symbol });
      } else if (weight > 15) {
        items.push({ severity: "medium", type: "concentration", title: `${p.symbol} is ${weight.toFixed(0)}% of your portfolio`, explanation: `Notable position concentration. Consider whether this is intentional.`, symbol: p.symbol });
      }
    }
    if (missingSectors.length >= 3) {
      items.push({ severity: "medium", type: "missing_sectors", title: `Missing ${missingSectors.length} sectors`, explanation: `No exposure to: ${missingSectors.slice(0, 3).join(", ")}${missingSectors.length > 3 ? ` +${missingSectors.length - 3} more` : ""}` });
    }
    if (hhi > 1500) {
      items.push({ severity: hhi > 2000 ? "high" : "medium", type: "concentration", title: `Portfolio HHI: ${hhi.toLocaleString()} (Concentrated)`, explanation: `HHI above 1,500 indicates concentrated portfolio. S&P 500 HHI is ~50.` });
    }
    return items;
  })();
  const renderAttention = () => {
    const highCount = derivedAttentionItems.filter((i: any) => i.severity === "high").length;
    const medCount = derivedAttentionItems.filter((i: any) => i.severity === "medium").length;
    return (
    <section className="rptSection">
      <h2 className="rptSectionTitle">
        {derivedAttentionItems.length === 0 ? "All Clear" : "What Needs Attention"}
        {derivedAttentionItems.length > 0 && <span className="rptBadgeCount">{derivedAttentionItems.length}</span>}
      </h2>
      {derivedAttentionItems.length === 0 && <p className="rptNarrative">No critical issues detected. Your portfolio looks well-balanced with no concentration risks or quality flags.</p>}
      {derivedAttentionItems.length > 0 && (
        <p className="rptNarrative">
          {highCount > 0
            ? `There ${highCount === 1 ? "is" : "are"} ${highCount} high-priority item${highCount > 1 ? "s" : ""} that need${highCount === 1 ? "s" : ""} your attention${medCount > 0 ? ` and ${medCount} worth monitoring` : ""}.`
            : `No critical issues, but ${derivedAttentionItems.length} item${derivedAttentionItems.length > 1 ? "s" : ""} worth keeping an eye on.`}
          {derivedAttentionItems[0]?.title ? ` Most pressing: ${derivedAttentionItems[0].title.toLowerCase()}.` : ""}
        </p>
      )}
      {derivedAttentionItems.map((item: any, i: number) => (
        <div key={i} className={`rptAttentionCard rptAttentionCard--${item.severity || "medium"}`}>
          <div className="rptAttentionTitle">{item.title}</div>
          <div className="rptAttentionDetail">{item.explanation || item.detail}</div>
          {item.symbol && <button className="rptExploreBtn" onClick={() => investigate(`Tell me more about the ${item.type || "risk"} issue with ${item.symbol}`)} disabled={streaming}>Explore →</button>}
          {!item.symbol && item.type === "missing_sectors" && <button className="rptExploreBtn" onClick={() => investigate("Screen for quality stocks in my missing sectors")} disabled={streaming}>Find stocks →</button>}
        </div>
      ))}
      {/* Quality flags (merged from Quality tab) */}
      {flaggedHoldings.length > 0 && (
        <>
          <h3 className="rptSectionTitle" style={{ marginTop: 24, fontSize: "1rem" }}>Quality Flags</h3>
          <p className="rptNarrative">{flaggedHoldings.length} of {posCount} holdings have forensic quality flags.</p>
          {flaggedHoldings.map((h: any) => (
            <div key={h.symbol} className="rptAttentionCard rptAttentionCard--high">
              <div className="rptAttentionTitle">{h.symbol}</div>
              <div className="rptAttentionDetail">{
                h.forensic_detail === "manipulation_flag" ? "Potential earnings manipulation detected (Beneish M-score outside normal range)" :
                h.forensic_detail === "quality_flag" ? "Low financial quality score (Piotroski F-score below threshold)" :
                h.forensic_detail === "accruals_flag" ? "High accruals ratio — earnings quality concern" :
                h.forensic_detail || "Forensic quality flag detected"
              }</div>
              <button className="rptExploreBtn" onClick={() => investigate(`Run a full forensic quality check on ${h.symbol}`)} disabled={streaming}>Deep forensic →</button>
            </div>
          ))}
        </>
      )}
    </section>
  );
  };

  // (Exposure section merged into Snapshot)

  // ── Section: Performance (from Performance tab — full with heatmap) ──
  const renderPerformanceSection = () => (
    <section className="rptSection">
      <h2 className="rptSectionTitle">Performance</h2>
      <div className="anPerfWindows">
        {["week", "month", "quarter", "ytd", "year", "3y", "all"].map((w) => (
          <button key={w} className={`anPerfWindowBtn ${perfWindow === w ? "anPerfWindowActive" : ""}`} onClick={() => setPerfWindow(w)}>
            {w === "week" ? "1W" : w === "month" ? "1M" : w === "quarter" ? "3M" : w === "ytd" ? "YTD" : w === "year" ? "1Y" : w === "3y" ? "3Y" : "All"}
          </button>
        ))}
      </div>
      {perfChartData.length > 0 && (
        <div className="anChartWrap" style={{ marginTop: 12 }}>
          <ResponsiveContainer width="100%" height={280}>
            <LineChart data={perfChartData} margin={{ top: 10, right: 10, left: 0, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" />
              <XAxis dataKey="label" tick={{ fill: "#888", fontSize: 11 }} tickLine={false} interval="preserveStartEnd" minTickGap={60} />
              <YAxis tick={{ fill: "#888", fontSize: 11 }} tickLine={false} tickFormatter={(v: number) => `${v.toFixed(0)}%`} />
              <Tooltip contentStyle={{ background: "#1a1b1e", border: "1px solid #333", borderRadius: 8, fontSize: 12, color: "#e8eaed" }} labelStyle={{ color: "#9ca3af" }} itemStyle={{ color: "#e8eaed" }} formatter={(v: number, name: string) => [`${v.toFixed(2)}%`, name === "portfolio" ? "Portfolio" : "S&P 500"]} />
              <Legend wrapperStyle={{ fontSize: 11 }} formatter={(v: string) => v === "portfolio" ? "Portfolio" : "S&P 500"} />
              <Line type="monotone" dataKey="portfolio" stroke="#3388CC" strokeWidth={2} dot={false} name="portfolio" />
              <Line type="monotone" dataKey="spy" stroke="#888" strokeWidth={1.5} dot={false} strokeDasharray="4 4" name="spy" />
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
      {perfData?.metrics && (
        <div className="anPerfMetrics" style={{ marginTop: 16 }}>
          {([
            ["Total Return", perfData.metrics.total_return, "pct"],
            ["Annualized", perfData.metrics.annualized_return, "pct"],
            ["Sharpe", perfData.metrics.sharpe_ratio, "negative_bad"],
            ["Sortino", perfData.metrics.sortino_ratio, "negative_bad"],
            ["Beta", perfData.metrics.beta, "neutral"],
            ["Alpha", perfData.metrics.alpha, "pct"],
            ["Max Drawdown", perfData.metrics.max_drawdown, "pct"],
            ["Volatility", perfData.metrics.volatility, "neutral"],
          ] as [string, number | null, string][]).map(([label, val, colorType]) => {
            let colorClass = "";
            if (val != null) {
              if (colorType === "pct") colorClass = val >= 0 ? "anGreen" : "anRed";
              else if (colorType === "negative_bad") colorClass = val < 0 ? "anRed" : "";
            }
            const isPct = colorType === "pct";
            return (
              <div key={label} className="anPerfMetric">
                <div className="anPerfMetricLabel">{label}</div>
                <div className={`anPerfMetricValue ${colorClass}`}>
                  {val != null ? (isPct ? fmtPctDelta(val) : val.toFixed(2)) : "—"}
                </div>
              </div>
            );
          })}
        </div>
      )}
      {heatmapYears.length > 0 && (
        <div style={{ marginTop: 20 }}>
          <div className="rptChartLabel">Monthly Returns</div>
          <div className="anHeatmap">
            <div className="anHeatRow anHeatHeader">
              <div className="anHeatCell anHeatYearCell" />
              {monthNames.map((m) => <div key={m} className="anHeatCell anHeatMonthLabel">{m}</div>)}
            </div>
            {heatmapYears.map((year) => (
              <div key={year} className="anHeatRow">
                <div className="anHeatCell anHeatYearCell">{year}</div>
                {Array.from({ length: 12 }, (_, m) => {
                  const val = monthlyReturns[year]?.[m];
                  if (val == null) return <div key={m} className="anHeatCell anHeatEmpty" />;
                  const intensity = Math.min(Math.abs(val) / 10, 1);
                  const bg = val >= 0 ? `rgba(34,197,94,${0.15 + intensity * 0.6})` : `rgba(239,68,68,${0.15 + intensity * 0.6})`;
                  return <div key={m} className="anHeatCell" style={{ background: bg }} title={`${monthNames[m]} ${year}: ${val.toFixed(1)}%`}>{val.toFixed(1)}</div>;
                })}
              </div>
            ))}
          </div>
        </div>
      )}
    </section>
  );

  // ── Section: Risk (from Risk tab — quant table + charts) ──
  const riskDataAvailable = !!(var95 || risk?.portfolio_cvar_95);
  const renderRiskSection = () => (
    <section className="rptSection">
      <h2 className="rptSectionTitle">Risk Profile</h2>
      <p className="rptNarrative">
        {worstScenario
          ? <>In the worst stress scenario (<strong>{worstScenario.name.toLowerCase()}</strong>), your portfolio would lose {Math.abs(worstScenario.portfolio).toFixed(0)}%{totalValue > 0 ? <> — that{"\u2019"}s roughly {fmtMoney(totalValue * Math.abs(worstScenario.portfolio) / 100)} of your current value</> : ""}, compared to {Math.abs(worstScenario.benchmark).toFixed(0)}% for the S&P 500.</>
          : "Stress test scenarios are loading or unavailable."}
        {var95 ? ` On a normal bad day (1-in-20), you could lose up to ${(var95 * 100).toFixed(1)}%${totalValue > 0 ? ` (${fmtMoney(totalValue * var95)})` : ""}.` : ""}
        {beta && beta > 1.2 ? ` Your portfolio amplifies market moves by ${((beta - 1) * 100).toFixed(0)}%, so market downturns hit harder.` : ""}
        {beta && beta < 0.8 ? ` Your portfolio is defensive — it moves less than the market, cushioning downturns but also limiting upside.` : ""}
      </p>
      {!riskDataAvailable && (
        <div className="rptCallout rptCalloutInfo">
          Risk metrics like VaR and CVaR require sufficient price history to calculate. These will populate as your portfolio ages or when market data becomes available.
        </div>
      )}
      <div className="anRiskGrid">
        <div>
          <table className="anTable anTableCompact">
            <thead><tr><th className="anTh">Metric</th><th className="anTh anThRight">Value</th><th className="anTh">What it means</th></tr></thead>
            <tbody>
              {([
                ["VaR (95%)", var95 ? `${(var95*100).toFixed(2)}%` : "—", var95 ? "Worst daily loss 19 out of 20 days" : "Needs price history"],
                ["CVaR (95%)", risk?.portfolio_cvar_95 ? `${(risk.portfolio_cvar_95*100).toFixed(2)}%` : "—", risk?.portfolio_cvar_95 ? "Average loss on the worst days" : "Needs price history"],
                ["Beta", beta?.toFixed(2) || "—", beta ? (beta > 1.2 ? `${((beta - 1) * 100).toFixed(0)}% more volatile than S&P 500` : beta < 0.8 ? `${((1 - beta) * 100).toFixed(0)}% less volatile than S&P 500` : "Moves roughly with the market") : ""],
                ["HHI", hhi.toLocaleString(), hhi > 2000 ? "Highly concentrated" : hhi > 1500 ? "Moderately concentrated" : "Well diversified"],
              ] as [string, string, string][]).map(([label, val, interp]) => (
                <tr key={label} className="anTr">
                  <td className="anTd">{label}</td>
                  <td className={`anTd anTdRight ${val.startsWith("-") ? "anRed" : ""}`}>{val}</td>
                  <td className="anTd rptMetricInterp">{interp}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {risk?.max_correlated_pair && (
            <div className="anCorrelationHighlight" style={{ marginTop: 12 }}>
              <div style={{ fontSize: "0.75rem", color: "var(--muted)", marginBottom: 4 }}>Most correlated pair</div>
              <span className="anCorrSymbols">{risk.max_correlated_pair.pair?.[0]} ↔ {risk.max_correlated_pair.pair?.[1]}</span>
              <span className="anCorrValue">{risk.max_correlated_pair.correlation?.toFixed(2)}</span>
              <div className="rptMetricInterp" style={{ marginTop: 4 }}>
                {risk.max_correlated_pair.correlation > 0.9 ? "These move almost identically — limited diversification benefit" :
                 risk.max_correlated_pair.correlation > 0.7 ? "Highly correlated — they tend to move together" : "Moderately correlated"}
              </div>
            </div>
          )}
        </div>
        <div>
          {stressChartData.length > 0 && (
            <div className="anChartWrap">
              <div className="rptChartLabel">Stress Test Scenarios</div>
              <ResponsiveContainer width="100%" height={200}>
                <BarChart data={stressChartData} layout="vertical" margin={{ top: 5, right: 10, left: 90, bottom: 5 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" horizontal={false} />
                  <XAxis type="number" tick={{ fill: "#888", fontSize: 10 }} tickFormatter={(v: number) => `${v.toFixed(0)}%`} />
                  <YAxis type="category" dataKey="name" tick={{ fill: "#ccc", fontSize: 11 }} width={85} />
                  <Tooltip contentStyle={{ background: "#1a1b1e", border: "1px solid #333", borderRadius: 8, fontSize: 11, color: "#e8eaed" }} labelStyle={{ color: "#9ca3af" }} itemStyle={{ color: "#e8eaed" }} formatter={(v: number, name: string) => [`${v.toFixed(1)}%`, name === "portfolio" ? "Portfolio" : "S&P 500"]} />
                  <Bar dataKey="portfolio" name="portfolio" radius={[0, 4, 4, 0]}>{stressChartData.map((_: any, i: number) => <Cell key={i} fill="#ef4444" fillOpacity={0.8} />)}</Bar>
                  <Bar dataKey="benchmark" name="benchmark" radius={[0, 4, 4, 0]}>{stressChartData.map((_: any, i: number) => <Cell key={i} fill="#888" fillOpacity={0.4} />)}</Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
          {drawdownData.length > 0 && (
            <div className="anChartWrap" style={{ marginTop: 12 }}>
              <div className="rptChartLabel">Drawdown</div>
              <ResponsiveContainer width="100%" height={180}>
                <AreaChart data={drawdownData} margin={{ top: 5, right: 10, left: 0, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" />
                  <XAxis dataKey="label" tick={{ fill: "#888", fontSize: 9 }} tickLine={false} interval="preserveStartEnd" minTickGap={60} />
                  <YAxis tick={{ fill: "#888", fontSize: 9 }} tickLine={false} tickFormatter={(v: number) => `${v.toFixed(0)}%`} />
                  <ReferenceLine y={0} stroke="#444" />
                  <Area type="monotone" dataKey="portfolio" stroke="#ef4444" fill="#ef4444" fillOpacity={0.15} strokeWidth={1.5} />
                  <Area type="monotone" dataKey="spy" stroke="#888" fill="transparent" strokeWidth={1} strokeDasharray="4 4" />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>
      </div>
      <div className="rptToolRow">
        <button className="anToolBtn" onClick={() => investigate("Run a Monte Carlo simulation on my portfolio")} disabled={streaming}>
          <span className="anToolBtnLabel">Monte Carlo</span><span className="anToolBtnDesc">5,000-path simulation</span>
        </button>
        <button className="anToolBtn" onClick={() => investigate("Replay historical market crises on my portfolio — 2008, COVID, 2022, 2018")} disabled={streaming}>
          <span className="anToolBtnLabel">Historical Replay</span><span className="anToolBtnDesc">2008, COVID, 2022</span>
        </button>
        <button className="anToolBtn" onClick={() => investigate("Show me the full correlation analysis of my portfolio")} disabled={streaming}>
          <span className="anToolBtnLabel">Correlation</span><span className="anToolBtnDesc">Find hidden clusters</span>
        </button>
      </div>
    </section>
  );

  // (Quality section merged into Attention)

  // ── Section: What to Investigate ──
  const factorTiltSummary = (() => {
    const keys = ["momentum", "value", "quality", "growth", "risk"] as const;
    const entries = keys.map((k) => {
      const raw = tilts[k];
      const tilt = typeof raw === "object" ? (raw?.tilt || raw?.portfolio || 0) : (raw || 0);
      return { factor: k, tilt: Number(tilt) };
    }).filter((e) => Math.abs(e.tilt) > 0.15);
    if (entries.length === 0) return null;
    const strongest = entries.reduce((a, b) => Math.abs(a.tilt) > Math.abs(b.tilt) ? a : b);
    return strongest;
  })();

  const renderNextSteps = () => (
    <section className="rptSection">
      <h2 className="rptSectionTitle">What to Investigate</h2>
      <p className="rptNarrative">
        Based on the analysis above, here are areas worth exploring further to improve your risk-adjusted returns.
      </p>
      {overweight.length > 0 && (
        <div className="rptObsGroup">
          <div className="rptObsGroupTitle">Concentration Risks</div>
          <p className="rptObsNarrative">
            {overweight.length === 1
              ? `${overweight[0].symbol} makes up ${(overweight[0].weight * 100).toFixed(0)}% of your portfolio. A single bad earnings report or sector downturn could significantly impact your wealth.`
              : `${overweight.length} positions each account for over 15% of your portfolio. This concentrated bet amplifies both upside and downside.`}
          </p>
          {overweight.map((p: any) => (
            <div key={p.symbol} className="rptObsItem">
              <span className="rptObsSymbol">{p.symbol}</span>
              <span className="rptObsValue">{(p.weight * 100).toFixed(1)}% of portfolio</span>
              <span className="rptObsContext">A 30% drop = {((p.weight * 30)).toFixed(1)}% portfolio loss</span>
              <button className="rptExploreBtn" onClick={() => investigate(`Should I trim my ${p.symbol} position? It's ${(p.weight * 100).toFixed(0)}% of my portfolio.`)} disabled={streaming}>Evaluate trimming →</button>
            </div>
          ))}
        </div>
      )}
      {missingSectors.length > 0 && (
        <div className="rptObsGroup">
          <div className="rptObsGroupTitle">Diversification Opportunities</div>
          <p className="rptObsNarrative">
            You have no exposure to {missingSectors.length} sector{missingSectors.length > 1 ? "s" : ""} that make up roughly {missingSectors.reduce((sum: number, s: string) => sum + (SP500_SECTORS[s] || 3), 0)}% of the S&P 500.
            Adding exposure could reduce portfolio volatility without sacrificing returns.
          </p>
          {missingSectors.slice(0, 5).map((sector: string) => (
            <div key={sector} className="rptObsItem">
              <span className="rptObsSymbol">{sector}</span>
              <span className="rptObsValue">0% exposure</span>
              <span className="rptObsContext">S&P 500 weight: {SP500_SECTORS[sector] || "2-5"}%</span>
            </div>
          ))}
          <button className="rptExploreBtn" onClick={() => investigate(`Screen for quality stocks in my missing sectors: ${missingSectors.join(", ")}`)} disabled={streaming}>Find stocks in missing sectors →</button>
        </div>
      )}
      {factorTiltSummary && (
        <div className="rptObsGroup">
          <div className="rptObsGroupTitle">Style Bias</div>
          <p className="rptObsNarrative">
            Your portfolio tilts heavily toward <strong>{factorTiltSummary.factor}</strong> ({factorTiltSummary.tilt > 0 ? "+" : ""}{factorTiltSummary.tilt.toFixed(2)}).
            {factorTiltSummary.factor === "growth" ? " Growth stocks tend to underperform when interest rates rise." : ""}
            {factorTiltSummary.factor === "momentum" ? " Momentum strategies can reverse sharply during market regime changes." : ""}
            {factorTiltSummary.factor === "value" ? " Value tilts can lag during tech-driven rallies but outperform in downturns." : ""}
            {factorTiltSummary.factor === "risk" ? " High risk tilt means your portfolio is taking more systematic risk than average." : ""}
            {factorTiltSummary.factor === "quality" ? " Quality bias is generally defensive — high-quality companies tend to hold up better in downturns." : ""}
          </p>
          <button className="rptExploreBtn" onClick={() => investigate("Analyze my portfolio's factor tilts and suggest how to rebalance them")} disabled={streaming}>Analyze factor exposure →</button>
        </div>
      )}
      {overweight.length === 0 && missingSectors.length === 0 && !factorTiltSummary && (
        <div className="rptCallout rptCalloutInfo">
          Your portfolio appears well-diversified with no major concentration issues or style biases. Consider reviewing periodically as market conditions change.
        </div>
      )}
    </section>
  );

  // ═══════════════════════════════════════════════════════════════════
  // RENDER — Single scrollable Intelligence Report
  // ═══════════════════════════════════════════════════════════════════
  return (
    <div className="anRoot">
      {/* ── Portfolio Header ──────────────────────────── */}
      <div className="anHeader">
        <div className="anHeaderLeft">
          <span className="anHeaderValue">{dataLoading ? "—" : (totalValue > 0 ? fmtMoney(totalValue) : "—")}</span>
          {!dataLoading && dayPL !== 0 && (
            <span className={`anHeaderDelta ${dayPL >= 0 ? "anGreen" : "anRed"}`}>
              {dayPL >= 0 ? "+" : ""}{fmtMoney(Math.abs(dayPL))} ({fmtPctDelta(dayPLPct / 100)})
            </span>
          )}
        </div>
        <div className="anHeaderRight">
          <span className="anHeaderStat">{dataLoading ? "..." : `${posCount} positions`}</span>
        </div>
      </div>

      {/* ── Section Jump Bar ──────────────────────────── */}
      <div className="anJumpBar">
        {(Object.keys(SECTION_LABELS) as Section[]).map((s) => (
          <button
            key={s}
            className={`anJumpBtn ${activeSection === s ? "anJumpBtnActive" : ""}`}
            onClick={() => scrollToSection(s)}
          >
            {SECTION_LABELS[s]}
          </button>
        ))}
      </div>

      {/* ── Intelligence Report (all sections) ────────── */}
      <div className="anContent" ref={scrollRef}>
        {dataLoading ? (
          <div className="anEmpty">Loading portfolio data...</div>
        ) : (
          <div className="anReport">
            {/* These render functions return JSX for each section */}
            <div id="snapshot" ref={setSectionRef("snapshot")}>{renderSnapshot()}</div>
            <div id="attention" ref={setSectionRef("attention")}>{renderAttention()}</div>
            <div id="performance" ref={setSectionRef("performance")}>{renderPerformanceSection()}</div>
            <div id="risk" ref={setSectionRef("risk")}>{renderRiskSection()}</div>
            <div id="next_steps" ref={setSectionRef("next_steps")}>{renderNextSteps()}</div>
          </div>
        )}
      </div>
    </div>
  );
}
