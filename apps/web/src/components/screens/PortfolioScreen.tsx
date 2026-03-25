"use client";

import { useEffect, useState, useMemo } from "react";
import {
  portfolioMetrics, portfolioEnrichedHoldings, portfolioPositions,
  portfolioRiskAnalytics, portfolioFactorExposure,
  portfolioXray, portfolioReview,
} from "@/lib/client";
import type { EnrichedHolding, PortfolioReviewAttentionItem } from "@/lib/types";
import { PerformanceChart } from "@/components/portfolio/PerformanceChart";
import { ExplanationBlock } from "@/components/shared/ExplanationBlock";

type Props = {
  onOpenResearch: (symbol: string) => void;
  onOpenHoldingDetail?: (symbol: string) => void;
  onOpenContribution?: () => void;
};

type SortKey = "weight" | "pnl" | "dayChange" | "value" | "conviction" | "symbol";
type SortDir = "asc" | "desc";

export function PortfolioScreen({ onOpenResearch, onOpenHoldingDetail, onOpenContribution }: Props) {
  const [metrics, setMetrics] = useState<any>(null);
  const [holdings, setHoldings] = useState<EnrichedHolding[]>([]);
  const [risk, setRisk] = useState<any>(null);
  const [factors, setFactors] = useState<any>(null);
  const [xray, setXray] = useState<any>(null);
  const [review, setReview] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [sortKey, setSortKey] = useState<SortKey>("weight");
  const [sortDir, setSortDir] = useState<SortDir>("desc");
  const [expandedSection, setExpandedSection] = useState<string | null>(null);
  const [expandedFlag, setExpandedFlag] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState("");

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const results = await Promise.allSettled([
          portfolioMetrics(),
          portfolioEnrichedHoldings(),
          portfolioPositions(),
          portfolioRiskAnalytics().catch(() => null),
          portfolioFactorExposure().catch(() => null),
          portfolioXray().catch(() => null),
          portfolioReview().catch(() => null),
        ]);
        if (cancelled) return;
        if (results[0].status === "fulfilled") setMetrics(results[0].value);

        // Merge enriched holdings with positions day_change data
        let enriched: EnrichedHolding[] = [];
        if (results[1].status === "fulfilled") {
          enriched = results[1].value?.holdings || results[1].value || [];
        }
        if (results[2].status === "fulfilled") {
          const posItems = results[2].value?.items || [];
          const posMap = new Map<string, any>();
          for (const p of posItems) {
            if (p.symbol) posMap.set(p.symbol.toUpperCase(), p);
          }
          for (const h of enriched) {
            const pos = posMap.get(h.symbol?.toUpperCase());
            if (pos) {
              h.day_change_pct = pos.day_change_pct ?? null;
              h.price = pos.price ?? h.mkt_price ?? null;
            }
          }
        }
        setHoldings(enriched);

        if (results[3].status === "fulfilled" && results[3].value) setRisk(results[3].value);
        if (results[4].status === "fulfilled" && results[4].value) setFactors(results[4].value);
        if (results[5].status === "fulfilled" && results[5].value) setXray(results[5].value?.xray || results[5].value);
        if (results[6].status === "fulfilled" && results[6].value) setReview(results[6].value?.review || null);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  // Computed values
  const totalValue = metrics?.total_value || metrics?.totalValue || 0;
  const totalPnl = holdings.reduce((s, h) => s + (h.unrealized_pnl || 0), 0);
  const dayChange = holdings.reduce((s, h) => {
    const price = h.price || h.mkt_price || 0;
    const pct = h.day_change_pct || 0;
    const prevPrice = pct !== 0 ? price / (1 + pct / 100) : price;
    const qty = h.qty || 0;
    return s + (price - prevPrice) * qty;
  }, 0);
  const dayChangePct = totalValue > 0 ? (dayChange / (totalValue - dayChange)) * 100 : 0;

  const riskFlags = xray?.risk_flags || [];
  const concentration = xray?.concentration || {};
  const missingSectors = xray?.missing_sectors || [];
  const factorTilts = factors?.tilts_json || factors || {};
  const beta = factorTilts?.beta?.portfolio || factorTilts?.beta || null;

  // Attention items from review endpoint
  const attentionItems: PortfolioReviewAttentionItem[] = review?.attention_items || [];
  const overallStatus = review?.overall_status || (attentionItems.length > 0 ? "attention_needed" : "all_clear");

  // Sort + filter holdings
  const handleSort = (key: SortKey) => {
    if (key === sortKey) {
      setSortDir(sortDir === "desc" ? "asc" : "desc");
    } else {
      setSortKey(key);
      setSortDir("desc");
    }
  };

  const filtered = useMemo(() => {
    if (!searchQuery.trim()) return holdings;
    const q = searchQuery.toLowerCase();
    return holdings.filter(h =>
      h.symbol?.toLowerCase().includes(q) ||
      h.sector?.toLowerCase().includes(q) ||
      h.industry?.toLowerCase().includes(q)
    );
  }, [holdings, searchQuery]);

  const sorted = useMemo(() => {
    const mult = sortDir === "desc" ? -1 : 1;
    return [...filtered].sort((a, b) => {
      let av = 0, bv = 0;
      switch (sortKey) {
        case "symbol": return mult * (a.symbol || "").localeCompare(b.symbol || "");
        case "weight": av = a.current_weight || 0; bv = b.current_weight || 0; break;
        case "pnl": av = a.unrealized_pnl || 0; bv = b.unrealized_pnl || 0; break;
        case "dayChange": av = a.day_change_pct || 0; bv = b.day_change_pct || 0; break;
        case "value": av = a.mkt_value || 0; bv = b.mkt_value || 0; break;
        case "conviction": av = a.conviction || 0; bv = b.conviction || 0; break;
      }
      return (av - bv) * mult;
    });
  }, [filtered, sortKey, sortDir]);

  // Sector breakdown
  const sectorEntries = useMemo(() => {
    const sectors: Record<string, number> = {};
    for (const h of holdings) {
      const s = h.sector || "Unknown";
      sectors[s] = (sectors[s] || 0) + ((h.current_weight || 0) / 100);
    }
    return Object.entries(sectors).sort((a, b) => b[1] - a[1]);
  }, [holdings]);

  const toggle = (id: string) => setExpandedSection(expandedSection === id ? null : id);
  const toggleFlag = (id: string) => setExpandedFlag(expandedFlag === id ? null : id);
  const onHoldingClick = (symbol: string) => {
    if (onOpenHoldingDetail) onOpenHoldingDetail(symbol);
    else onOpenResearch(symbol);
  };

  if (loading) return <div className="screenLoading">Analyzing your portfolio...</div>;

  const sortIndicator = (key: SortKey) => {
    if (sortKey !== key) return "";
    return sortDir === "desc" ? " ▾" : " ▴";
  };

  return (
    <div className="portfolioScreen">
      {/* ══════════════════════════════════════════════════════════
          SECTION 1: PORTFOLIO SUMMARY
          ══════════════════════════════════════════════════════════ */}
      <section className="portfolioSummary">
        <div className="portfolioSummaryTop">
          <div className="holdingsMetrics">
            <div className="holdingsMetric">
              <span className="holdingsMetricLabel">Total Value</span>
              <span className="holdingsMetricValue">${totalValue.toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>
            </div>
            <div className="holdingsMetric">
              <span className="holdingsMetricLabel">Day Change</span>
              <span className={`holdingsMetricValue ${dayChange >= 0 ? "positive" : "negative"}`}>
                {dayChange >= 0 ? "+" : ""}{dayChange.toLocaleString(undefined, { maximumFractionDigits: 0 })}
                {" "}({dayChangePct >= 0 ? "+" : ""}{dayChangePct.toFixed(1)}%)
              </span>
            </div>
            <div className="holdingsMetric">
              <span className="holdingsMetricLabel">Unrealized P&L</span>
              <span className={`holdingsMetricValue ${totalPnl >= 0 ? "positive" : "negative"}`}>
                {totalPnl >= 0 ? "+" : ""}${Math.abs(totalPnl).toLocaleString(undefined, { maximumFractionDigits: 0 })}
              </span>
            </div>
            <div className="holdingsMetric">
              <span className="holdingsMetricLabel">Positions</span>
              <span className="holdingsMetricValue">{holdings.length}</span>
            </div>
            {beta && (
              <div className="holdingsMetric">
                <span className="holdingsMetricLabel">Beta</span>
                <span className="holdingsMetricValue">{Number(beta).toFixed(2)}</span>
              </div>
            )}
          </div>

          {/* Contribution CTA */}
          {onOpenContribution && (
            <button className="portfolioContributeBtn" onClick={onOpenContribution}>
              Put money to work →
            </button>
          )}
        </div>

        {/* Key Facts */}
        <div className="holdingsKeyFacts">
          {concentration.max_single && (
            <span className="holdingsKeyFact">Top: <strong>
              {typeof concentration.max_single === "object"
                ? `${concentration.max_single.symbol} (${concentration.max_single.weight > 1 ? concentration.max_single.weight.toFixed(1) : (concentration.max_single.weight * 100).toFixed(1)}%)`
                : String(concentration.max_single)}
            </strong></span>
          )}
          {concentration.hhi && (
            <span className={`holdingsKeyFact ${concentration.hhi > 2000 ? "holdingsKeyFactWarn" : ""}`}>
              Concentration: <strong>{concentration.hhi > 2500 ? "Very high" : concentration.hhi > 1500 ? "High" : "Moderate"}</strong>
            </span>
          )}
          {missingSectors.length > 0 && (
            <span className="holdingsKeyFact">Missing {missingSectors.length} sectors</span>
          )}
        </div>

        {/* Sector Allocation Bar */}
        <div className="holdingsSectors">
          <h3 className="holdingsSectorsTitle">Sector allocation</h3>
          <div className="holdingsSectorBar">
            {sectorEntries.map(([sector, weight]) => (
              <div
                key={sector}
                className={`holdingsSectorSegment ${weight > 0.40 ? "holdingsSectorHigh" : ""}`}
                style={{ flex: weight }}
                title={`${sector}: ${(weight * 100).toFixed(1)}%`}
              >
                <span className="holdingsSectorLabel">
                  {weight > 0.08 ? `${sector.split(" ")[0]} ${(weight * 100).toFixed(0)}%` : ""}
                </span>
              </div>
            ))}
          </div>
          {missingSectors.length > 0 && (
            <p className="holdingsMissingSectors">
              No exposure: {missingSectors.slice(0, 5).join(", ")}{missingSectors.length > 5 ? ` +${missingSectors.length - 5} more` : ""}
            </p>
          )}
        </div>
      </section>

      {/* ══════════════════════════════════════════════════════════
          SECTION 2: PERFORMANCE CHART
          ══════════════════════════════════════════════════════════ */}
      <PerformanceChart />

      {/* ══════════════════════════════════════════════════════════
          SECTION 3: ATTENTION FLAGS
          ══════════════════════════════════════════════════════════ */}
      {attentionItems.length > 0 ? (
        <section className="strategySection">
          <h2 className="strategySectionTitle">
            <span className="todayDot todayDotRed" />
            {attentionItems.length === 1 ? "1 item needs attention" : `${attentionItems.length} items need attention`}
          </h2>

          {attentionItems.map((item, i) => {
            const id = `attn-${i}`;
            const expanded = expandedFlag === id;
            const severityClass = item.severity === "high" ? "attnHigh" : item.severity === "medium" ? "attnMedium" : "attnLow";
            return (
              <div key={id} className={`insightCard ${severityClass}`}>
                <div className="insightHeader" onClick={() => toggleFlag(id)}>
                  <div>
                    <span className="insightHeadline">
                      {item.symbol && <span className="insightSymbol">{item.symbol} — </span>}
                      {item.title}
                    </span>
                    <span className="insightSub">
                      {item.severity === "high" ? "Needs attention" : item.severity === "medium" ? "Worth reviewing" : "Monitor"}
                      {item.urgency === "act_now" && " · Act now"}
                    </span>
                  </div>
                  <span className="insightExpand">{expanded ? "▾" : "▸"}</span>
                </div>
                {expanded && (
                  <div className="insightBody">
                    <ExplanationBlock
                      explanation={item.explanation}
                      if_act={item.if_act}
                      if_ignore={item.if_ignore}
                      assumptions={item.assumptions}
                      uncertainty={item.uncertainty}
                    />
                    <div className="insightActions">
                      {item.symbol && (
                        <button className="insightActionBtn" onClick={() => onOpenResearch(item.symbol!)}>
                          Research {item.symbol} ▸
                        </button>
                      )}
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </section>
      ) : (
        /* Fallback: use xray risk flags if no review data */
        riskFlags.length > 0 ? (
          <section className="strategySection">
            <h2 className="strategySectionTitle">
              <span className="todayDot todayDotRed" />
              Needs attention
            </h2>
            <div className="holdingsRiskFlags">
              {riskFlags.slice(0, 4).map((flag: any, i: number) => (
                <div key={i} className={`holdingsRiskFlag holdingsRiskFlag${flag.level || "info"}`}>
                  <span className="holdingsRiskFlagDot" />
                  <span>{typeof flag === "string" ? flag : flag.message || flag.label || JSON.stringify(flag)}</span>
                </div>
              ))}
            </div>
          </section>
        ) : (
          <section className="strategySection">
            <div className="todayCard todayCardAllClear">
              <div className="todayStatusIcon">✓</div>
              <div>
                <h3 className="todayCardTitle">All {holdings.length} positions reviewed — nothing needs attention</h3>
                <p className="todayCardDetail">
                  Dawo monitors concentration, quality signals, and exposure continuously.
                </p>
              </div>
            </div>
          </section>
        )
      )}

      {/* ══════════════════════════════════════════════════════════
          SECTION 4: EXPANDABLE ANALYTICS
          ══════════════════════════════════════════════════════════ */}
      {risk && risk.available && (
        <div className="holdingsExpandable">
          <button className="holdingsExpandBtn" onClick={() => toggle("risk")}>
            Risk Analytics {expandedSection === "risk" ? "▾" : "▸"}
          </button>
          {expandedSection === "risk" && (
            <div className="holdingsInsightRow">
              <div className="holdingsInsightCard">
                <span className="holdingsInsightLabel">1-Day VaR (95%)</span>
                <span className={`holdingsInsightValue ${(risk.portfolio_var_95 || 0) > 0.03 ? "negative" : ""}`}>
                  {((risk.portfolio_var_95 || 0) * 100).toFixed(1)}%
                </span>
                <span className="holdingsInsightDesc">Max expected daily loss</span>
              </div>
              <div className="holdingsInsightCard">
                <span className="holdingsInsightLabel">CVaR (95%)</span>
                <span className="holdingsInsightValue">
                  {((risk.portfolio_cvar_95 || 0) * 100).toFixed(1)}%
                </span>
                <span className="holdingsInsightDesc">Avg loss on bad days</span>
              </div>
              <div className="holdingsInsightCard">
                <span className="holdingsInsightLabel">Diversification</span>
                <span className={`holdingsInsightValue ${(risk.diversification_ratio || 0) >= 1.2 ? "positive" : ""}`}>
                  {(risk.diversification_ratio || 0).toFixed(2)}x
                </span>
                <span className="holdingsInsightDesc">{(risk.diversification_ratio || 0) >= 1.2 ? "Well diversified" : "Could improve"}</span>
              </div>
              {risk.max_correlated_pair && (
                <div className="holdingsInsightCard">
                  <span className="holdingsInsightLabel">Most Correlated</span>
                  <span className="holdingsInsightValue">
                    {risk.max_correlated_pair.pair?.join(" + ")}
                  </span>
                  <span className="holdingsInsightDesc">{((risk.max_correlated_pair.correlation || 0) * 100).toFixed(0)}% correlation</span>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {factorTilts && Object.keys(factorTilts).length > 0 && (
        <div className="holdingsExpandable">
          <button className="holdingsExpandBtn" onClick={() => toggle("factors")}>
            Factor Profile {expandedSection === "factors" ? "▾" : "▸"}
          </button>
          {expandedSection === "factors" && (
            <div className="holdingsFactors">
              {["momentum", "value", "quality", "growth", "size"].map((f) => {
                const data = factorTilts[f];
                const tilt = typeof data === "object" ? (data?.tilt || data?.portfolio || 0) : (data || 0);
                const absT = Math.abs(Number(tilt));
                return (
                  <div key={f} className="holdingsFactorRow">
                    <span className="holdingsFactorName">{f.charAt(0).toUpperCase() + f.slice(1)}</span>
                    <div className="holdingsFactorBar">
                      <div className="holdingsFactorCenter" />
                      <div
                        className={`holdingsFactorFill ${Number(tilt) >= 0 ? "holdingsFactorPos" : "holdingsFactorNeg"}`}
                        style={{
                          width: `${Math.min(absT * 100, 50)}%`,
                          [Number(tilt) >= 0 ? "left" : "right"]: "50%",
                        }}
                      />
                    </div>
                    <span className={`holdingsFactorValue ${absT > 0.15 ? "holdingsFactorWarn" : ""}`}>
                      {Number(tilt) >= 0 ? "+" : ""}{Number(tilt).toFixed(2)}
                    </span>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* ══════════════════════════════════════════════════════════
          SECTION 5: HOLDINGS TABLE (hybrid broker + analyst)
          ══════════════════════════════════════════════════════════ */}
      <section className="strategySection">
        <div className="holdingsTableHeader">
          <h2 className="strategySectionTitle">All holdings</h2>
          <input
            type="text"
            className="holdingsSearch"
            placeholder="Filter by symbol or sector..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
          />
        </div>

        {/* Desktop table */}
        <div className="htGrid">
          {/* Header row */}
          <div className="htHeaderRow">
            <button className="htHeaderCell htCellSymbol" onClick={() => handleSort("symbol")}>
              Symbol{sortIndicator("symbol")}
            </button>
            <button className="htHeaderCell htCellPrice" onClick={() => handleSort("dayChange")}>
              Price{sortIndicator("dayChange")}
            </button>
            <button className="htHeaderCell htCellNum" onClick={() => handleSort("value")}>
              Value{sortIndicator("value")}
            </button>
            <button className="htHeaderCell htCellNum" onClick={() => handleSort("pnl")}>
              P&L{sortIndicator("pnl")}
            </button>
            <button className="htHeaderCell htCellNum" onClick={() => handleSort("weight")}>
              Weight{sortIndicator("weight")}
            </button>
            <button className="htHeaderCell htCellConv" onClick={() => handleSort("conviction")}>
              Conviction{sortIndicator("conviction")}
            </button>
            <div className="htHeaderCell htCellVerdict">Verdict</div>
          </div>

          {/* Data rows */}
          {sorted.map((h) => {
            const price = h.price || h.mkt_price || 0;
            const dayPct = h.day_change_pct || 0;
            const dayDollar = price && dayPct ? price - price / (1 + dayPct / 100) : 0;
            const pnl = h.unrealized_pnl || 0;
            const pnlPct = h.unrealized_pnl_pct || 0;
            const weight = (h.current_weight || 0);
            const conviction = h.conviction || 0;
            const action = h.analyst_action || "";
            const verdictLabel = action === "BUY" ? "BUY" : action === "SELL" ? "TRIM" : action === "HOLD" ? "HOLD" : "";
            const verdictClass = action === "BUY" ? "verdictBuy" : action === "SELL" ? "verdictTrim" : "verdictHold";

            return (
              <div key={h.symbol} className="htRow" onClick={() => onHoldingClick(h.symbol)}>
                {/* Symbol + sector */}
                <div className="htCellSymbol">
                  <span className="htSymbol">{h.symbol}</span>
                  <span className="htSector">
                    {h.sector || ""}
                    {h.forensic_flag && " · ⚠"}
                  </span>
                </div>

                {/* Price + day change */}
                <div className="htCellPrice">
                  <span className="htPrice">${price.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span>
                  <span className={`htDayChange ${dayPct >= 0 ? "positive" : "negative"}`}>
                    {dayPct >= 0 ? "+" : ""}{dayPct.toFixed(2)}%
                  </span>
                </div>

                {/* Market Value */}
                <div className="htCellNum">
                  <span className="htValue">${(h.mkt_value || 0).toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>
                  <span className="htShares">{(h.qty || 0).toLocaleString(undefined, { maximumFractionDigits: 1 })} shares</span>
                </div>

                {/* P&L */}
                <div className="htCellNum">
                  <span className={`htPnl ${pnl >= 0 ? "positive" : "negative"}`}>
                    {pnl >= 0 ? "+" : ""}${Math.abs(pnl).toLocaleString(undefined, { maximumFractionDigits: 0 })}
                  </span>
                  <span className={`htPnlPct ${pnlPct >= 0 ? "positive" : "negative"}`}>
                    {pnlPct >= 0 ? "+" : ""}{pnlPct.toFixed(1)}%
                  </span>
                </div>

                {/* Weight */}
                <div className="htCellNum">
                  <span className="htWeight">{weight.toFixed(1)}%</span>
                </div>

                {/* Conviction bar */}
                <div className="htCellConv">
                  {conviction > 0 && (
                    <>
                      <div className="holdingsConvBar">
                        <div className="holdingsConvFill" style={{ width: `${conviction}%` }} />
                      </div>
                      <span className="htConvLabel">{conviction}</span>
                    </>
                  )}
                </div>

                {/* Verdict */}
                <div className="htCellVerdict">
                  {verdictLabel && (
                    <span className={`holdingsVerdict ${verdictClass}`}>{verdictLabel}</span>
                  )}
                </div>
              </div>
            );
          })}
        </div>

        {/* Mobile card layout (visible below 768px via CSS) */}
        <div className="htMobileList">
          {sorted.map((h) => {
            const price = h.price || h.mkt_price || 0;
            const dayPct = h.day_change_pct || 0;
            const pnl = h.unrealized_pnl || 0;
            const action = h.analyst_action || "";
            const verdictLabel = action === "BUY" ? "BUY" : action === "SELL" ? "TRIM" : action === "HOLD" ? "HOLD" : "";
            const verdictClass = action === "BUY" ? "verdictBuy" : action === "SELL" ? "verdictTrim" : "verdictHold";

            return (
              <div key={h.symbol} className="htMobileCard" onClick={() => onHoldingClick(h.symbol)}>
                <div className="htMobileTop">
                  <div className="htMobileLeft">
                    <span className="htSymbol">{h.symbol}</span>
                    <span className="htSector">{h.sector || ""}</span>
                  </div>
                  <div className="htMobileRight">
                    <span className="htPrice">${price.toFixed(2)}</span>
                    <span className={`htDayChange ${dayPct >= 0 ? "positive" : "negative"}`}>
                      {dayPct >= 0 ? "+" : ""}{dayPct.toFixed(2)}%
                    </span>
                  </div>
                </div>
                <div className="htMobileBottom">
                  <span className="htShares">${(h.mkt_value || 0).toLocaleString(undefined, { maximumFractionDigits: 0 })} · {(h.qty || 0).toFixed(1)} shares</span>
                  <span className={`htPnl ${pnl >= 0 ? "positive" : "negative"}`}>
                    {pnl >= 0 ? "+" : ""}${Math.abs(pnl).toLocaleString(undefined, { maximumFractionDigits: 0 })}
                  </span>
                  {verdictLabel && (
                    <span className={`holdingsVerdict ${verdictClass}`}>{verdictLabel}</span>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}
