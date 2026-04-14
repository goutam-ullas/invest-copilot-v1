"use client";

import { useEffect, useState } from "react";
import { getTooltipStyle } from "../charts/theme";
import {
  LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer,
} from "recharts";
import { stockPriceHistory, analystResearch, stockForensic, updatePosition, deletePosition, getTaxUnrealized, fetchEtfReference } from "@/lib/client";
import type { UnrealizedGainEntry } from "@/lib/types";
import { useFormat } from "@/lib/useFormat";
import { useAuth } from "@/providers/AuthProvider";

function formatSignalValue(val: any): string {
  if (val === null || val === undefined) return "\u2014";
  if (typeof val === "number") return val.toFixed(2);
  if (typeof val === "boolean") return val ? "Yes" : "No";
  if (typeof val === "string") return val;
  if (typeof val === "object") {
    if ("value" in val) return formatSignalValue(val.value);
    if ("score" in val) return formatSignalValue(val.score);
    if ("label" in val) return String(val.label);
    const keys = Object.keys(val);
    if (keys.length === 0) return "\u2014";
    return `${keys[0]}: ${formatSignalValue(val[keys[0]])}`;
  }
  return String(val);
}

/** Determine signal sentiment: true=good, false=bad, null=neutral */
function getSignalSentiment(val: any): boolean | null {
  if (val === null || val === undefined) return null;
  // Object with explicit positive field (from API)
  if (typeof val === "object" && "positive" in val) return val.positive;
  // Boolean
  if (typeof val === "boolean") return val;
  // String keyword matching
  const text = (typeof val === "string" ? val : typeof val === "object" && "value" in val ? String(val.value) : typeof val === "object" && "label" in val ? String(val.label) : formatSignalValue(val)).toLowerCase();
  const POSITIVE = ["strong", "healthy", "growing", "positive", "improving", "stable", "good", "clean", "raised", "bullish", "high", "expanding", "solid", "robust", "favorable"];
  const NEGATIVE = ["weak", "declining", "negative", "deteriorating", "poor", "flag", "lowered", "bearish", "low", "shrinking", "concern", "risk", "warning", "stressed"];
  if (POSITIVE.some(w => text.includes(w))) return true;
  if (NEGATIVE.some(w => text.includes(w))) return false;
  return null;
}

function signalColor(val: any): string {
  const s = getSignalSentiment(val);
  if (s === true) return "var(--tone-good)";
  if (s === false) return "var(--tone-bad)";
  return "var(--tone-warn)";
}

type Props = {
  symbol: string;
  onOpenResearch: (symbol: string) => void;
  holdingData?: any;
  onClose?: () => void;
  onRefresh?: () => void;
};

const RANGES = [
  { key: "1m", label: "1M", days: 30 },
  { key: "3m", label: "3M", days: 90 },
  { key: "6m", label: "6M", days: 180 },
  { key: "1y", label: "1Y", days: 365 },
] as const;

export function HoldingDetail({ symbol, onOpenResearch, holdingData, onClose, onRefresh }: Props) {
  const { fmtC, fmtCC, fmtD, fmtDS } = useFormat();
  const { planTier } = useAuth();
  const isPro = planTier === "pro" || planTier === "investor" || planTier === "advisor";
  const stockCcy = holdingData?.local_currency || "USD";
  const [priceData, setPriceData] = useState<any[]>([]);
  const [research, setResearch] = useState<any>(null);
  const [forensic, setForensic] = useState<any>(null);
  const [range, setRange] = useState<string>("3m");
  const [loading, setLoading] = useState(true);
  const [taxLots, setTaxLots] = useState<UnrealizedGainEntry[]>([]);
  const [etfRef, setEtfRef] = useState<any>(null);

  // Edit form state
  const [editing, setEditing] = useState(false);
  const [editQty, setEditQty] = useState<string>("");
  const [editCost, setEditCost] = useState<string>("");
  const [saving, setSaving] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);

  const handleSave = async () => {
    setSaving(true);
    try {
      const updates: { qty?: number; avg_cost?: number } = {};
      if (editQty) updates.qty = parseFloat(editQty);
      if (editCost) updates.avg_cost = parseFloat(editCost);
      await updatePosition(symbol, updates);
      setEditing(false);
      onRefresh?.();
    } catch (e) {
      alert("Failed to update position");
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async () => {
    setSaving(true);
    try {
      await deletePosition(symbol);
      onClose?.();
      onRefresh?.();
    } catch (e) {
      alert("Failed to delete position");
    } finally {
      setSaving(false);
    }
  };

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setLoading(true);
      try {
        const [priceResp, researchResp, forensicResp, taxResp, etfResp] = await Promise.allSettled([
          stockPriceHistory(symbol),
          analystResearch(symbol),
          isPro ? stockForensic(symbol) : Promise.resolve(null),
          isPro ? getTaxUnrealized() : Promise.resolve(null),
          fetchEtfReference(symbol),
        ]);
        if (cancelled) return;
        if (priceResp.status === "fulfilled" && priceResp.value) {
          const resp = priceResp.value;
          // Convert dates + price_series arrays to objects
          const dates = resp.dates || [];
          const prices = resp.price_series || [];
          setPriceData(dates.map((d: string, i: number) => ({ date: d, close: prices[i] })));
        }
        if (researchResp.status === "fulfilled") {
          setResearch(researchResp.value);
        }
        if (forensicResp.status === "fulfilled" && forensicResp.value) {
          setForensic(forensicResp.value);
        }
        if (taxResp.status === "fulfilled" && taxResp.value && taxResp.value.positions) {
          const symUpper = symbol.toUpperCase();
          setTaxLots(taxResp.value.positions.filter((p: UnrealizedGainEntry) => p.symbol === symUpper));
        }
        if (etfResp.status === "fulfilled" && etfResp.value) {
          setEtfRef(etfResp.value);
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [symbol]);

  // Filter price data by range, auto-widen if selected range has no data
  const rangeDays = RANGES.find(r => r.key === range)?.days || 90;
  const cutoff = new Date();
  cutoff.setDate(cutoff.getDate() - rangeDays);
  const rangeFiltered = priceData
    .filter((p: any) => new Date(p.date || p.ts) >= cutoff)
    .map((p: any) => ({ date: p.date || p.ts, close: p.close || p.price }));
  // If selected range has <2 points but we have data in a wider range, show all
  const filteredPrices = rangeFiltered.length >= 2
    ? rangeFiltered
    : priceData.length >= 2
      ? priceData.map((p: any) => ({ date: p.date || p.ts, close: p.close || p.price }))
      : rangeFiltered;

  const lastPrice = filteredPrices.length > 0 ? filteredPrices[filteredPrices.length - 1].close : null;
  const firstPrice = filteredPrices.length > 0 ? filteredPrices[0].close : null;
  const priceChange = lastPrice && firstPrice ? lastPrice - firstPrice : 0;
  const priceChangePct = firstPrice ? (priceChange / firstPrice) * 100 : 0;

  // ETF detection
  const isEtf = etfRef != null;

  // Research data (fall back to holdingData for enriched fields)
  const thesis = research?.thesis || research?.summary || holdingData?.thesis || null;
  const view = research?.analyst_view || research?.view || holdingData?.analyst_view_raw || null;
  const conviction = research?.conviction || holdingData?.conviction || null;
  const signals = research?.signals || {};

  // Header fallbacks: prefer research, fall back to holdingData
  const companyName = research?.company_name || holdingData?.company_name || holdingData?.name || "";
  const sector = research?.sector || holdingData?.sector || "";
  const industry = holdingData?.industry || "";

  // Price fallbacks: prefer chart-derived price, fall back to holdingData
  const displayPrice = lastPrice || holdingData?.mkt_price || holdingData?.price || null;
  const displayChangePct = lastPrice ? priceChangePct : (holdingData?.day_change_pct || 0);
  const displayChangePositive = lastPrice ? priceChange >= 0 : (holdingData?.day_change_pct || 0) >= 0;

  return (
    <div className="holdingDetail">
      {/* Header */}
      <div className="hdHeader">
        <div>
          <h2 className="hdSymbol">{symbol}</h2>
          {companyName && <span className="hdCompany">{companyName}</span>}
          {isEtf && (
            <span className="hdSectorTag" style={{ background: "rgba(21,120,181,0.15)", color: "var(--accent)" }}>ETF</span>
          )}
          {sector && !isEtf && <span className="hdSectorTag">{sector}</span>}
          {isEtf && etfRef.asset_class && <span className="hdSectorTag">{etfRef.asset_class}</span>}
          {industry && !sector && !isEtf && <span className="hdSectorTag">{industry}</span>}
        </div>
        {displayPrice && (
          <div className="hdPriceBlock">
            <span className="hdPrice">{fmtC(displayPrice, stockCcy)}</span>
            <span className={`hdPriceChange ${displayChangePositive ? "positive" : "negative"}`}>
              {displayChangePositive ? "+" : ""}{displayChangePct.toFixed(1)}%{lastPrice ? ` (${range})` : " today"}
            </span>
          </div>
        )}
      </div>

      {/* Position context (if holding data available) */}
      {holdingData && (
        <div className="hdPositionGrid">
          <div className="hdPositionItem">
            <span className="hdPositionLabel">Shares</span>
            <span className="hdPositionValue">{(holdingData.qty || 0).toLocaleString()}</span>
          </div>
          <div className="hdPositionItem">
            <span className="hdPositionLabel">Avg Cost</span>
            <span className="hdPositionValue">{fmtC(holdingData.avg_cost || 0, stockCcy)}</span>
          </div>
          <div className="hdPositionItem">
            <span className="hdPositionLabel">Mkt Value</span>
            <span className="hdPositionValue">{fmtC(holdingData.mkt_value || 0, stockCcy, { maximumFractionDigits: 0, minimumFractionDigits: 0 })}</span>
          </div>
          <div className="hdPositionItem">
            <span className="hdPositionLabel">P&L</span>
            <span className={`hdPositionValue ${(holdingData.unrealized_pnl || 0) >= 0 ? "positive" : "negative"}`}>
              {(holdingData.unrealized_pnl || 0) >= 0 ? "+" : "-"}{fmtC(Math.abs(holdingData.unrealized_pnl || 0), stockCcy, { maximumFractionDigits: 0, minimumFractionDigits: 0 })}
            </span>
          </div>
          <div className="hdPositionItem">
            <span className="hdPositionLabel">Weight</span>
            <span className="hdPositionValue">{(holdingData.current_weight || 0).toFixed(1)}%</span>
          </div>
        </div>
      )}

      {/* Tax lot info — Pro only */}
      {isPro && taxLots.length > 0 && (
        <div className="hdStats" style={{ marginTop: 0, marginBottom: 8 }}>
          <h3 className="hdSectionTitle">Tax lots</h3>
          {(() => {
            const stLots = taxLots.filter(l => l.term === "short");
            const ltLots = taxLots.filter(l => l.term === "long");
            const stGain = stLots.reduce((s, l) => s + l.total_gain, 0);
            const ltGain = ltLots.reduce((s, l) => s + l.total_gain, 0);
            const minDaysToLT = stLots.length > 0
              ? Math.min(...stLots.map(l => l.days_to_long_term))
              : null;
            const maxHoldingDays = Math.max(...taxLots.map(l => l.holding_days));
            return (
              <>
                <div className="hdStatsGrid">
                  <div className="hdStatItem">
                    <span className="hdStatLabel">Lots</span>
                    <span className="hdStatValue">{taxLots.length}</span>
                  </div>
                  <div className="hdStatItem">
                    <span className="hdStatLabel">Held</span>
                    <span className="hdStatValue">
                      {maxHoldingDays >= 365
                        ? `${(maxHoldingDays / 365).toFixed(1)}y`
                        : `${maxHoldingDays}d`}
                    </span>
                  </div>
                  {stLots.length > 0 && (
                    <div className="hdStatItem">
                      <span className="hdStatLabel">Short-term</span>
                      <span className={`hdStatValue ${stGain >= 0 ? "positive" : "negative"}`}>
                        {stGain >= 0 ? "+" : ""}{fmtC(stGain, stockCcy, { maximumFractionDigits: 0, minimumFractionDigits: 0 })}
                      </span>
                    </div>
                  )}
                  {ltLots.length > 0 && (
                    <div className="hdStatItem">
                      <span className="hdStatLabel">Long-term</span>
                      <span className={`hdStatValue ${ltGain >= 0 ? "positive" : "negative"}`}>
                        {ltGain >= 0 ? "+" : ""}{fmtC(ltGain, stockCcy, { maximumFractionDigits: 0, minimumFractionDigits: 0 })}
                      </span>
                    </div>
                  )}
                  {minDaysToLT != null && minDaysToLT > 0 && (
                    <div className="hdStatItem">
                      <span className="hdStatLabel">Next long-term in</span>
                      <span className="hdStatValue" style={{ color: "var(--accent)" }}>
                        {minDaysToLT}d
                      </span>
                    </div>
                  )}
                </div>
                {taxLots.length <= 6 && (
                  <div style={{ marginTop: 10, display: "flex", flexDirection: "column", gap: 4 }}>
                    {taxLots.map((lot, i) => (
                      <div key={lot.lot_id || i} style={{
                        display: "flex", justifyContent: "space-between", alignItems: "center",
                        fontSize: "0.75rem", padding: "5px 8px",
                        background: "rgba(255,255,255,0.03)", borderRadius: 6,
                      }}>
                        <span style={{ color: "var(--muted)" }}>
                          {lot.qty} @ {fmtCC(lot.buy_price, stockCcy)} · {lot.buy_date?.slice(0, 10)}
                        </span>
                        <span style={{ display: "flex", gap: 8, alignItems: "center" }}>
                          <span className={lot.total_gain >= 0 ? "positive" : "negative"} style={{ fontWeight: 600 }}>
                            {lot.total_gain >= 0 ? "+" : ""}{fmtC(lot.total_gain, stockCcy, { maximumFractionDigits: 0, minimumFractionDigits: 0 })}
                          </span>
                          <span style={{
                            padding: "1px 6px", borderRadius: 4, fontSize: "0.68rem", fontWeight: 600,
                            background: lot.term === "long" ? "rgba(74,222,128,0.12)" : "rgba(251,191,36,0.12)",
                            color: lot.term === "long" ? "#4ade80" : "#fbbf24",
                          }}>
                            {lot.term === "long" ? "LT" : "ST"}
                          </span>
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </>
            );
          })()}
        </div>
      )}

      {/* Mini chart — positioned after position/tax context, before analyst opinion */}
      <div className="hdChartSection">
        <div className="hdChartRanges">
          {RANGES.map(r => (
            <button
              key={r.key}
              className={`perfChartWindowBtn ${range === r.key ? "perfChartWindowActive" : ""}`}
              onClick={() => setRange(r.key)}
            >
              {r.label}
            </button>
          ))}
        </div>
        <div className="hdChart">
          {loading ? (
            <div className="perfChartLoading">Loading...</div>
          ) : filteredPrices.length < 2 ? (
            <div className="perfChartEmpty" style={{ textAlign: "center", padding: "24px 16px" }}>
              {displayPrice ? (
                <>
                  <div style={{ fontSize: "1.5rem", fontWeight: 700, marginBottom: 4 }}>{fmtC(displayPrice, stockCcy)}</div>
                  <div style={{ fontSize: "0.78rem", color: "var(--muted)" }}>Current price · Historical chart data unavailable</div>
                </>
              ) : (
                <div>Price data unavailable</div>
              )}
            </div>
          ) : (
            <ResponsiveContainer width="100%" height={180}>
              <LineChart data={filteredPrices} margin={{ top: 8, right: 8, bottom: 0, left: 8 }}>
                <XAxis
                  dataKey="date"
                  tick={{ fontSize: 10, fill: "#6b7280" }}
                  tickFormatter={(v: string) => fmtDS(v)}
                  axisLine={false}
                  tickLine={false}
                  minTickGap={40}
                />
                <YAxis
                  tick={{ fontSize: 10, fill: "#6b7280" }}
                  tickFormatter={(v: number) => fmtC(v, stockCcy, { maximumFractionDigits: 0, minimumFractionDigits: 0 })}
                  axisLine={false}
                  tickLine={false}
                  width={50}
                  domain={["auto", "auto"]}
                />
                <Tooltip
                  {...getTooltipStyle()}
                  labelFormatter={(v: string) => fmtD(v)}
                  formatter={(v: number) => [fmtC(v, stockCcy), "Price"]}
                />
                <Line
                  type="monotone"
                  dataKey="close"
                  stroke={priceChange >= 0 ? "#4ade80" : "#f87171"}
                  strokeWidth={2}
                  dot={false}
                />
              </LineChart>
            </ResponsiveContainer>
          )}
        </div>
      </div>

      {/* ETF Overview — only for ETFs */}
      {isEtf && (
        <div className="hdStats">
          <h3 className="hdSectionTitle">ETF Overview</h3>
          <div className="hdStatsGrid">
            {etfRef.expense_ratio != null && (
              <div className="hdStatItem">
                <span className="hdStatLabel">Expense Ratio</span>
                <span className="hdStatValue">{(etfRef.expense_ratio * 100).toFixed(2)}%</span>
              </div>
            )}
            {etfRef.dividend_yield != null && (
              <div className="hdStatItem">
                <span className="hdStatLabel">Dividend Yield</span>
                <span className="hdStatValue">{(etfRef.dividend_yield * 100).toFixed(2)}%</span>
              </div>
            )}
            {etfRef.aum != null && (
              <div className="hdStatItem">
                <span className="hdStatLabel">AUM</span>
                <span className="hdStatValue">
                  {etfRef.aum >= 1e9
                    ? `$${(etfRef.aum / 1e9).toFixed(1)}B`
                    : etfRef.aum >= 1e6
                      ? `$${(etfRef.aum / 1e6).toFixed(0)}M`
                      : fmtC(etfRef.aum)}
                </span>
              </div>
            )}
            {etfRef.risk_level && (
              <div className="hdStatItem">
                <span className="hdStatLabel">Risk Level</span>
                <span className="hdStatValue">{etfRef.risk_level}</span>
              </div>
            )}
            {etfRef.asset_class && (
              <div className="hdStatItem">
                <span className="hdStatLabel">Asset Class</span>
                <span className="hdStatValue">{etfRef.asset_class}</span>
              </div>
            )}
            {etfRef.index_tracked && (
              <div className="hdStatItem">
                <span className="hdStatLabel">Tracks</span>
                <span className="hdStatValue">{etfRef.index_tracked}</span>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Analyst snapshot — hide for ETFs (they don't have debate analysis) */}
      {!isEtf && (view || conviction || thesis) && (() => {
        // Unified bull/bear extraction: narrative first, then debate.adjudication fallback
        const narrative = research?.narrative || {};
        const debateAdj = (research?.debate?.adjudication || {}) as any;
        const normCases = (raw: any) => {
          if (!Array.isArray(raw)) return [];
          return raw.map((c: any) => typeof c === "string" ? { title: "", body: c } : c)
                     .filter((c: any) => c?.title?.trim?.() || c?.body?.trim?.());
        };
        const bullItems = normCases(narrative.bull_cases || debateAdj.bull_cases || []);
        const bearItems = normCases(narrative.bear_cases || debateAdj.bear_cases || []);
        // Also try legacy string fallbacks
        if (bullItems.length === 0 && debateAdj.why_bull_wins) bullItems.push({ title: "Bull case", body: debateAdj.why_bull_wins });
        if (bearItems.length === 0 && debateAdj.why_bear_wins) bearItems.push({ title: "Bear case", body: debateAdj.why_bear_wins });
        const probabilityBull = debateAdj.probability_bull ?? narrative.probability_bull ?? null;
        const primaryRisk = debateAdj.primary_risk ?? narrative.primary_risk ?? null;
        const bullPct = probabilityBull != null ? Math.round(probabilityBull * 100) : null;
        const bearPct = bullPct != null ? 100 - bullPct : null;

        return (
        <div className="hdAnalyst">
          <h3 className="hdSectionTitle">Dawo&apos;s view</h3>
          <div className="hdAnalystRow">
            {view && (
              <span className={`holdingsVerdict ${view === "POSITIVE" ? "verdictPositive" : view === "NEGATIVE" ? "verdictNegative" : "verdictNeutral"}`}>
                {view === "POSITIVE" ? "Undervalued" : view === "NEGATIVE" ? "Overweight" : "Fair value"}
              </span>
            )}
            {conviction && (
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <div className="holdingsConvBar" style={{ width: 80 }}>
                  <div className="holdingsConvFill" style={{ width: `${conviction}%`, background: conviction >= 60 ? 'var(--tone-good)' : conviction >= 40 ? 'var(--tone-warn)' : 'var(--tone-bad)' }} />
                </div>
                <span style={{ fontSize: "0.75rem", color: "var(--muted)" }}>{conviction}%</span>
              </div>
            )}
          </div>
          {thesis && <p className="hdThesis">{typeof thesis === "string" ? thesis : thesis.thesis || thesis.summary || ""}</p>}

          {/* Compact debate teaser: probability gauge + primary risk + link to full analysis */}
          {(bullPct != null || primaryRisk || bullItems.length > 0 || bearItems.length > 0) && (
            <div style={{ marginTop: 8 }}>
              {/* Probability gauge bar */}
              {bullPct != null && bearPct != null && (
                <div style={{ marginBottom: 6 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 3 }}>
                    <span style={{ fontSize: "0.72rem", fontWeight: 600, color: "#4ade80" }}>Bull {bullPct}%</span>
                    <span style={{ fontSize: "0.72rem", fontWeight: 600, color: "#f87171" }}>{bearPct}% Bear</span>
                  </div>
                  <div style={{ display: "flex", height: 8, borderRadius: 4, overflow: "hidden", background: "rgba(255,255,255,0.08)" }}>
                    <div style={{ width: `${bullPct}%`, background: "#4ade80", borderRadius: "4px 0 0 4px", transition: "width 0.4s ease" }} />
                    <div style={{ width: `${bearPct}%`, background: "#f87171", borderRadius: "0 4px 4px 0", transition: "width 0.4s ease" }} />
                  </div>
                </div>
              )}
              {/* Primary risk callout */}
              {primaryRisk && (
                <p style={{ fontSize: "0.78rem", color: "rgba(248,113,113,0.85)", margin: "0 0 6px", lineHeight: 1.4 }}>
                  {"\u26a0"} {primaryRisk}
                </p>
              )}
              {/* Teaser link to full cases in deep research */}
              {(bullItems.length > 0 || bearItems.length > 0) && (
                <button
                  onClick={() => onOpenResearch(symbol)}
                  style={{
                    background: "none", border: "none", padding: 0, cursor: "pointer",
                    fontSize: "0.78rem", color: "var(--accent)", fontWeight: 500,
                    display: "flex", alignItems: "center", gap: 4,
                  }}
                >
                  See {bullItems.length} bull and {bearItems.length} bear case{bearItems.length !== 1 ? "s" : ""} in full analysis &rarr;
                </button>
              )}
            </div>
          )}
        </div>
        );
      })()}

      {/* Key signals — hide for ETFs */}
      {!isEtf && signals && Object.keys(signals).length > 0 && (
        <div className="hdStats">
          <h3 className="hdSectionTitle">Key signals</h3>
          <div className="hdStatsGrid">
            {Object.entries(signals).slice(0, 5).map(([key, val]) => {
              const SIGNAL_LABELS: Record<string, string> = {
                balance_sheet: "Balance Sheet",
                revenue_trend: "Revenue Trend",
                profitability_fcf: "Profitability / FCF",
                earnings_accrual_signal: "Earnings Quality",
                interest_coverage_signal: "Interest Coverage",
                working_capital_signal: "Working Capital",
                guidance: "Guidance",
              };
              const label = SIGNAL_LABELS[key] || key.replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase());
              return (
              <div key={key} className="hdStatItem">
                <span className="hdStatLabel">{label}</span>
                <span className="hdStatValue" style={{ color: signalColor(val) }}>{formatSignalValue(val)}</span>
              </div>
            );
            })}
          </div>
        </div>
      )}

      {/* Forensic quality check — Pro only, hide for ETFs */}
      {!isEtf && isPro && forensic && (
        <div className="hdStats">
          <h3 className="hdSectionTitle">Quality Check</h3>
          <div className="hdStatsGrid">
            {forensic.beneish_m != null && (
              <div className="hdStatItem">
                <span className="hdStatLabel">Beneish M-Score</span>
                <span className={`hdStatValue ${forensic.beneish_flag ? "negative" : "positive"}`}>
                  {forensic.beneish_m.toFixed(2)} {forensic.beneish_flag ? "\u26A0 Flag" : "\u2713 Clean"}
                </span>
              </div>
            )}
            {forensic.piotroski_f != null && (
              <div className="hdStatItem">
                <span className="hdStatLabel">Piotroski F-Score</span>
                <span className={`hdStatValue ${forensic.piotroski_f < 4 ? "negative" : forensic.piotroski_f >= 7 ? "positive" : "warn"}`}>
                  {forensic.piotroski_f}/9
                </span>
              </div>
            )}
            {forensic.accruals_ratio != null && (
              <div className="hdStatItem">
                <span className="hdStatLabel">Accruals Ratio</span>
                <span className={`hdStatValue ${forensic.accruals_flag ? "negative" : "positive"}`}>
                  {(forensic.accruals_ratio * 100).toFixed(1)}%
                </span>
              </div>
            )}
            {forensic.cash_conversion != null && (
              <div className="hdStatItem">
                <span className="hdStatLabel">Cash Conversion</span>
                <span className={`hdStatValue ${forensic.cash_conversion >= 0.8 ? "positive" : forensic.cash_conversion >= 0.5 ? "warn" : "negative"}`}>
                  {(forensic.cash_conversion * 100).toFixed(0)}%
                </span>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Edit / Delete controls — low-frequency action, placed after analysis sections */}
      {holdingData && (
        <div className="hdEditSection">
          {!editing ? (
            <div className="hdEditActions">
              <button className="hdEditBtn" onClick={() => {
                setEditQty(String(holdingData.qty || ""));
                setEditCost(String(holdingData.avg_cost || ""));
                setEditing(true);
              }}>
                Edit position
              </button>
              {!confirmDelete ? (
                <button className="hdDeleteBtn" onClick={() => setConfirmDelete(true)}>
                  Remove
                </button>
              ) : (
                <span className="hdDeleteConfirm">
                  <span>Remove {symbol}?</span>
                  <button className="hdDeleteYes" onClick={handleDelete} disabled={saving}>Yes</button>
                  <button className="hdDeleteNo" onClick={() => setConfirmDelete(false)}>No</button>
                </span>
              )}
            </div>
          ) : (
            <div className="hdEditForm">
              <div className="hdEditRow">
                <label className="hdEditLabel">Shares</label>
                <input type="number" className="hdEditInput" value={editQty} onChange={e => setEditQty(e.target.value)} />
              </div>
              <div className="hdEditRow">
                <label className="hdEditLabel">Avg cost</label>
                <input type="number" className="hdEditInput" value={editCost} onChange={e => setEditCost(e.target.value)} step="0.01" />
              </div>
              <div className="hdEditBtns">
                <button className="hdSaveBtn" onClick={handleSave} disabled={saving}>{saving ? "Saving..." : "Save"}</button>
                <button className="hdCancelBtn" onClick={() => setEditing(false)}>Cancel</button>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Upgrade nudge for Starter — show locked sections */}
      {!isPro && !loading && (
        <div style={{
          margin: "10px 0",
          padding: "12px 16px",
          background: "rgba(51,136,204,0.06)",
          border: "1px solid rgba(51,136,204,0.18)",
          borderRadius: 8,
        }}>
          <div style={{ fontSize: "0.82rem", fontWeight: 600, marginBottom: 4 }}>
            Pro analysis for {symbol}
          </div>
          <div style={{ fontSize: "0.75rem", color: "var(--muted)", lineHeight: 1.5, marginBottom: 10 }}>
            Quality checks (Beneish, Piotroski), all signals, valuation models, sell-side consensus, and management sentiment.
          </div>
          <a
            href="/pricing"
            style={{
              display: "inline-block",
              padding: "8px 20px",
              background: "var(--accent)",
              color: "#fff",
              borderRadius: 8,
              fontSize: "0.82rem",
              fontWeight: 600,
              textDecoration: "none",
            }}
          >
            Upgrade to Pro
          </a>
        </div>
      )}

      {/* Empty research state */}
      {!view && !conviction && !thesis && !loading && Object.keys(signals).length === 0 && (
        <div className="hdNoResearch">
          {holdingData && (
            <div className="hdStatsGrid" style={{ marginBottom: 12 }}>
              {holdingData.day_change_pct != null && (
                <div className="hdStatItem">
                  <span className="hdStatLabel">Today</span>
                  <span className={`hdStatValue ${holdingData.day_change_pct >= 0 ? "positive" : "negative"}`}>
                    {holdingData.day_change_pct >= 0 ? "+" : ""}{holdingData.day_change_pct.toFixed(2)}%
                  </span>
                </div>
              )}
              {holdingData.forensic_flag && (
                <div className="hdStatItem">
                  <span className="hdStatLabel">Quality</span>
                  <span className="hdStatValue negative">{"\u26A0"} {holdingData.forensic_detail || "Flag"}</span>
                </div>
              )}
              {holdingData.sector && (
                <div className="hdStatItem">
                  <span className="hdStatLabel">Sector</span>
                  <span className="hdStatValue">{holdingData.sector}</span>
                </div>
              )}
            </div>
          )}
          <p style={{ color: "var(--muted)", fontSize: "0.82rem", marginBottom: 4 }}>Full analysis not yet generated for {symbol}.</p>
          <p className="hdNoResearchHint">Ask Dawo to analyze it or click the button below.</p>
        </div>
      )}

      {/* Deep research CTA with scenario preview */}
      {(() => {
        const scenarios = research?.scenarios;
        const bearTarget = scenarios?.bear?.target_price || scenarios?.bear?.price;
        const baseTarget = scenarios?.base?.target_price || scenarios?.base?.price;
        const bullTarget = scenarios?.bull?.target_price || scenarios?.bull?.price;
        const hasTargets = bearTarget || baseTarget || bullTarget;
        return (
          <div>
            {hasTargets && (
              <div style={{
                display: "flex", justifyContent: "center", gap: 16,
                fontSize: "0.75rem", color: "var(--muted)", marginBottom: 6,
              }}>
                {bearTarget && <span>Bear <span style={{ color: "#f87171", fontWeight: 600 }}>{fmtC(bearTarget, stockCcy)}</span></span>}
                {baseTarget && <span>Base <span style={{ color: "var(--accent)", fontWeight: 600 }}>{fmtC(baseTarget, stockCcy)}</span></span>}
                {bullTarget && <span>Bull <span style={{ color: "#4ade80", fontWeight: 600 }}>{fmtC(bullTarget, stockCcy)}</span></span>}
              </div>
            )}
            <button className="hdResearchBtn" onClick={() => onOpenResearch(symbol)}>
              Full deep research on {symbol} &rarr;
            </button>
          </div>
        );
      })()}
    </div>
  );
}
