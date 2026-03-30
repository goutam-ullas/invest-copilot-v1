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
import { LoadingState } from "@/components/shared/LoadingState";
// Inline chart components moved to CopilotPanel

type Props = {
  onOpenResearch: (symbol: string) => void;
  onDataReady?: (data: { positions: any[]; totalValue: number; attentionItems: any[]; missingSectors: string[] }) => void;
};

type Section = "snapshot" | "attention" | "performance" | "risk" | "observations";

const SECTION_LABELS: Record<Section, string> = {
  snapshot: "Snapshot", attention: "Attention", performance: "Performance",
  risk: "Risk", observations: "Observations",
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


  // Load portfolio data progressively — show UI as soon as core data arrives
  useEffect(() => {
    let mounted = true;

    // Core data: positions + metrics + xray (fast, needed for initial render)
    const loadCore = async () => {
      const [pos, m, x] = await Promise.allSettled([
        portfolioPositions().catch(() => null),
        portfolioMetrics().catch(() => null),
        portfolioXray().catch(() => null),
      ]);
      if (!mounted) return;
      if (pos.status === "fulfilled" && pos.value) setPositions(pos.value?.positions || []);
      if (m.status === "fulfilled" && m.value) setMetricsData(m.value);
      if (x.status === "fulfilled" && x.value) setXray(x.value?.xray || x.value);
      setDataLoading(false);
    };

    // Secondary data: loaded in background, updates UI as each resolves
    const loadSecondary = () => {
      portfolioRiskAnalytics().then((d) => mounted && d && setRisk(d)).catch(() => {});
      portfolioFactorExposure().then((d) => mounted && d && setFactors(d)).catch(() => {});
      portfolioPerformance("year").then((d) => mounted && d && setPerfData(d)).catch(() => {});
      portfolioEnrichedHoldings().then((d) => mounted && d && setEnrichedHoldings(d?.holdings || [])).catch(() => {});
      portfolioReview().then((d) => mounted && d && setReviewData(d)).catch(() => {});
      // Stress test is slow (90s timeout) — load independently
      portfolioStressTestAll().then((d) => mounted && d && setStressData(d)).catch(() => {});
    };

    loadCore();
    loadSecondary();

    return () => { mounted = false; };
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
  const totalValue = metricsData?.total_value || metricsData?.totalValue ||
    positions.reduce((sum: number, p: any) => sum + (p.mkt_value || 0), 0);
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

  // Stress chart data
  const scenarios = stressData?.scenarios || stressData?.results || [];
  const stressChartData = (Array.isArray(scenarios) ? scenarios : Object.entries(stressData?.scenarios || {}).map(([name, data]: [string, any]) => ({
    scenario: name, portfolio_impact: data?.portfolio_impact, benchmark_impact: data?.benchmark_impact,
  }))).map((s: any) => ({
    name: (s.scenario || s.name || "Unknown").replace(/_/g, " ").replace(/\b\w/g, (c: string) => c.toUpperCase()),
    portfolio: ((s.portfolio_impact || s.impact || 0) * 100),
    benchmark: ((s.benchmark_impact || s.sp500_impact || -0.15) * 100),
  })).slice(0, 4);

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
  const overweight = sortedPositions.filter((p) => totalValue ? (p.mkt_value || 0) / totalValue > 0.15 : false).map((p) => ({ ...p, weight: (p.mkt_value || 0) / (totalValue || 1) }));

  // ── Section: Snapshot ──────────────────────────────────────────
  const renderSnapshot = () => (
    <section className="rptSection">
      <h2 className="rptSectionTitle">Portfolio Snapshot</h2>
      <p className="rptNarrative">
        Your {fmtMoney(totalValue)} portfolio holds {posCount} positions across {sectorCount} of 11 sectors.
        {totalReturn != null && ` Year-to-date return: ${fmtPctDelta(totalReturn)} vs S&P 500's ${perfData?.benchmarks?.SPY ? fmtPctDelta(perfData.benchmarks.SPY[perfData.benchmarks.SPY.length - 1] || 0) : "—"}.`}
        {sharpe != null && ` Sharpe ratio: ${sharpe.toFixed(2)}.`}
      </p>
      <div className="rptChartRow">
        <div className="rptChartHalf">
          <div className="rptChartLabel">Sector Allocation</div>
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
                return <path key={i} d={`M ${cx} ${cy} L ${x1} ${y1} A ${r} ${r} 0 ${largeArc} 1 ${x2} ${y2} Z`} fill={COLORS[i % COLORS.length]} opacity={0.85} />;
              });
            })()}
            <circle cx="100" cy="100" r="45" fill="var(--bg)" />
            <text x="100" y="96" textAnchor="middle" fill="var(--fg)" fontSize="16" fontWeight="700">{sectorCount}</text>
            <text x="100" y="112" textAnchor="middle" fill="var(--muted)" fontSize="9">sectors</text>
          </svg>
        </div>
        {/* Sector legend + key stats */}
        <div className="rptChartHalf">
          <div className="rptSectorLegend">
            {sectorWeights.slice(0, 6).map((s: any, i: number) => (
                <div key={s.sector} className="rptSectorLegendItem">
                  <span style={{ color: COLORS[i % COLORS.length] }}>●</span>
                  <span className="rptSectorLegendName">{s.sector}</span>
                  <span className="rptSectorLegendPct">{s.weight.toFixed(1)}%</span>
                </div>
            ))}
          </div>
          {totalReturn != null && (
            <div className="rptYtdSummary">
              <span className={totalReturn >= 0 ? "anGreen" : "anRed"}>{fmtPctDelta(totalReturn)}</span>
              <span className="rptMuted"> YTD vs S&P 500 </span>
              <span className="rptMuted">{perfData?.benchmarks?.SPY ? fmtPctDelta(perfData.benchmarks.SPY[perfData.benchmarks.SPY.length - 1] || 0) : "—"}</span>
            </div>
          )}
        </div>
      </div>
      {/* S&P 500 comparison table (merged from Exposure) */}
      {sectorWeights.length > 0 && (
        <table className="anTable anTableCompact" style={{ marginTop: 16 }}>
          <thead><tr><th className="anTh">Sector</th><th className="anTh anThRight">Weight</th><th className="anTh anThRight">S&P 500</th><th className="anTh" style={{ width: 120 }}>vs Benchmark</th></tr></thead>
          <tbody>
            {sectorWeights.map((s: any, i: number) => {
              const spWeight = SP500_SECTORS[s.sector] || 0;
              const diff = s.weight - spWeight;
              return (
                <tr key={s.sector} className="anTr">
                  <td className="anTd"><span style={{ color: COLORS[i % COLORS.length], marginRight: 6 }}>●</span>{s.sector}</td>
                  <td className="anTd anTdRight">{s.weight.toFixed(1)}%</td>
                  <td className="anTd anTdRight" style={{ color: "var(--muted)" }}>{spWeight}%</td>
                  <td className="anTd"><div style={{ display: "flex", alignItems: "center", gap: 4 }}><div style={{ width: Math.min(Math.abs(diff) * 2, 60), height: 8, borderRadius: 4, background: diff > 0 ? "#3388CC" : "#ef4444", opacity: 0.7 }} /><span style={{ fontSize: "0.68rem", color: diff > 0 ? "#3388CC" : "#ef4444" }}>{diff > 0 ? "+" : ""}{diff.toFixed(1)}%</span></div></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {missingSectors.length > 0 && (
        <div style={{ marginTop: 8, fontSize: "0.78rem", color: "var(--muted)" }}>Missing: {missingSectors.join(", ")}</div>
      )}
      <div className="rptMetricsRow">
        <div className="rptMetric"><span className="rptMetricLabel">YTD Return</span><span className={`rptMetricValue ${totalReturn != null && totalReturn >= 0 ? "anGreen" : "anRed"}`}>{totalReturn != null ? fmtPctDelta(totalReturn) : "—"}</span></div>
        <div className="rptMetric"><span className="rptMetricLabel">Beta</span><span className={`rptMetricValue ${beta && beta > 1.3 ? "anRed" : ""}`}>{beta?.toFixed(2) || "—"}</span></div>
        <div className="rptMetric"><span className="rptMetricLabel">Concentration</span><span className={`rptMetricValue ${hhi > 2000 ? "anRed" : hhi > 1500 ? "rptAmber" : "anGreen"}`}>{hhi > 2000 ? "High" : hhi > 1500 ? "Moderate" : "Low"}</span></div>
      </div>
    </section>
  );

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
  const renderAttention = () => (
    <section className="rptSection">
      <h2 className="rptSectionTitle">
        {derivedAttentionItems.length === 0 ? "All Clear" : "What Needs Attention"}
        {derivedAttentionItems.length > 0 && <span className="rptBadgeCount">{derivedAttentionItems.length}</span>}
      </h2>
      {derivedAttentionItems.length === 0 && <p className="rptNarrative">No critical issues detected. Your portfolio looks balanced.</p>}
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
  const renderRiskSection = () => (
    <section className="rptSection">
      <h2 className="rptSectionTitle">Risk Profile</h2>
      {worstScenario && (
        <p className="rptNarrative">
          In a <strong>{worstScenario.name.toLowerCase()}</strong>, your portfolio would lose {Math.abs(worstScenario.portfolio).toFixed(0)}% vs the market's {Math.abs(worstScenario.benchmark).toFixed(0)}%.
          {beta && beta > 1.3 && ` Your beta of ${beta.toFixed(2)} means ${beta.toFixed(1)}× the market's volatility.`}
        </p>
      )}
      <div className="anRiskGrid">
        <div>
          <table className="anTable anTableCompact">
            <thead><tr><th className="anTh">Metric</th><th className="anTh anThRight">Value</th></tr></thead>
            <tbody>
              {([
                ["VaR (95%)", var95 ? `${(var95*100).toFixed(2)}%` : "—"],
                ["CVaR (95%)", risk?.portfolio_cvar_95 ? `${(risk.portfolio_cvar_95*100).toFixed(2)}%` : "—"],
                ["Diversification", risk?.diversification_ratio?.toFixed(2) || "—"],
                ["HHI", hhi.toLocaleString()],
              ] as [string, string][]).map(([label, val]) => (
                <tr key={label} className="anTr"><td className="anTd">{label}</td><td className={`anTd anTdRight ${val.startsWith("-") ? "anRed" : ""}`}>{val}</td></tr>
              ))}
            </tbody>
          </table>
          {risk?.max_correlated_pair && (
            <div className="anCorrelationHighlight" style={{ marginTop: 12 }}>
              <span className="anCorrSymbols">{risk.max_correlated_pair.pair?.[0]} ↔ {risk.max_correlated_pair.pair?.[1]}</span>
              <span className="anCorrValue">{risk.max_correlated_pair.correlation?.toFixed(2)}</span>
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

  // ── Section: Observations (benchmark comparisons) ──
  const renderObservations = () => (
    <section className="rptSection">
      <h2 className="rptSectionTitle">Portfolio Observations</h2>
      <p className="rptNarrative rptMuted">How your portfolio compares to benchmarks.</p>
      {overweight.length > 0 && (
        <div className="rptObsGroup">
          <div className="rptObsGroupTitle">Overweight Positions</div>
          {overweight.map((p: any) => (
            <div key={p.symbol} className="rptObsItem">
              <span className="rptObsSymbol">{p.symbol}</span>
              <span className="rptObsValue">{(p.weight * 100).toFixed(1)}% of portfolio</span>
              <span className="rptObsContext">Typical single-stock weight in diversified portfolio: 3-5%</span>
            </div>
          ))}
        </div>
      )}
      {missingSectors.length > 0 && (
        <div className="rptObsGroup">
          <div className="rptObsGroupTitle">Sector Gaps vs S&P 500</div>
          {missingSectors.slice(0, 5).map((sector: string) => (
            <div key={sector} className="rptObsItem">
              <span className="rptObsSymbol">{sector}</span>
              <span className="rptObsValue">0% exposure</span>
              <span className="rptObsContext">S&P 500 weight: {SP500_SECTORS[sector] || "2-5"}%</span>
            </div>
          ))}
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
          <span className="anHeaderValue">{dataLoading ? "—" : (totalValue ? fmtMoney(totalValue) : "—")}</span>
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
          <LoadingState message="Analyzing your portfolio..." variant="screen" showProgress />
        ) : (
          <div className="anReport">
            {/* These render functions return JSX for each section */}
            <div id="snapshot" ref={setSectionRef("snapshot")}>{renderSnapshot()}</div>
            <div id="attention" ref={setSectionRef("attention")}>{renderAttention()}</div>
            <div id="performance" ref={setSectionRef("performance")}>{renderPerformanceSection()}</div>
            <div id="risk" ref={setSectionRef("risk")}>{renderRiskSection()}</div>
            <div id="observations" ref={setSectionRef("observations")}>{renderObservations()}</div>
          </div>
        )}
      </div>
    </div>
  );
}
