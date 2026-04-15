"use client";

import { useEffect, useState } from "react";
import {
  LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer,
} from "recharts";
import {
  stockPriceHistory, analystResearch, stockForensic,
  updatePosition, deletePosition, getTaxUnrealized, fetchEtfReference,
} from "@/lib/client";
import type { UnrealizedGainEntry } from "@/lib/types";
import { useFormat } from "@/lib/useFormat";
import { useAuth } from "@/providers/AuthProvider";
import UpgradeGate from "@/app/components/UpgradeGate";
import { viewLabel, viewColor, convictionColor, convictionLabel, signalLabel, getSignalDisplayLabel } from "@/lib/signals";
import { ScorecardDisplay } from "@/components/research/ScorecardDisplay";
import { StockResearchCardV2 } from "@/components/research/StockResearchCardV2";
import type { ResearchContext } from "@/components/opportunities/OpportunityCard";
import { getTooltipStyle } from "../charts/theme";
import { ErrorBoundary } from "@/components/shared/ErrorBoundary";

type Props = {
  symbol: string;
  holdingData?: any;
  onClose?: () => void;
  onRefresh?: () => void;
  onAskDawo?: (prompt: string) => void;
  /** Opportunity context passed through from AppLayout */
  opportunityContext?: ResearchContext | null;
};

const TABS = [
  { key: "overview", label: "Overview" },
  { key: "signals", label: "Signals" },
  { key: "position", label: "Tax & Position" },
  { key: "research", label: "Research" },
] as const;
type TabKey = typeof TABS[number]["key"];

const RANGES = [
  { key: "1m", label: "1M", days: 30 },
  { key: "3m", label: "3M", days: 90 },
  { key: "6m", label: "6M", days: 180 },
  { key: "1y", label: "1Y", days: 365 },
] as const;

export function HoldingDetailV2({ symbol, holdingData, onClose, onRefresh, onAskDawo, opportunityContext }: Props) {
  const { fmtC } = useFormat();
  const { planTier } = useAuth();
  const isPro = planTier === "pro" || planTier === "investor" || planTier === "advisor";

  const [tab, setTab] = useState<TabKey>("overview");
  const [priceData, setPriceData] = useState<any[]>([]);
  const [research, setResearch] = useState<any>(null);
  const [forensic, setForensic] = useState<any>(null);
  const [range, setRange] = useState("3m");
  const [loading, setLoading] = useState(true);
  const [taxLots, setTaxLots] = useState<UnrealizedGainEntry[]>([]);

  // Edit form
  const [editing, setEditing] = useState(false);
  const [editQty, setEditQty] = useState("");
  const [editCost, setEditCost] = useState("");
  const [saving, setSaving] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    Promise.allSettled([
      stockPriceHistory(symbol),
      analystResearch(symbol),
      isPro ? stockForensic(symbol) : Promise.resolve(null),
      isPro ? getTaxUnrealized() : Promise.resolve(null),
    ]).then(([priceResp, researchResp, forensicResp, taxResp]) => {
      if (cancelled) return;
      if (priceResp.status === "fulfilled" && priceResp.value) {
        const resp = priceResp.value;
        const dates = resp.dates || [];
        const prices = resp.price_series || [];
        setPriceData(dates.map((d: string, i: number) => ({ date: d, close: prices[i] })));
      }
      if (researchResp.status === "fulfilled") setResearch(researchResp.value);
      if (forensicResp.status === "fulfilled") setForensic(forensicResp.value);
      if (taxResp.status === "fulfilled" && taxResp.value) {
        const allLots = Array.isArray(taxResp.value) ? taxResp.value : (taxResp.value as any)?.lots || [];
        setTaxLots(allLots.filter((l: any) => l.symbol === symbol));
      }
      setLoading(false);
    });
    return () => { cancelled = true; };
  }, [symbol, isPro]);

  // Derived data
  const r = research?.research || {};
  const name = r.name || holdingData?.company_name || "";
  const sector = r.sector || holdingData?.sector || "";
  const price = research?.price_snapshot?.price || r.price_snapshot?.price || holdingData?.mkt_price || holdingData?.price;
  const dayChange = research?.price_snapshot?.change_pct_1d ?? holdingData?.day_change_pct;
  const view = r.view;
  const conviction = r.conviction;
  const signals = research?.signals || r.checklist_json?.signals_merged || {};
  const debate = research?.debate;
  const bullPct = debate?.adjudication?.probability_bull != null ? Math.round(debate.adjudication.probability_bull * 100) : null;
  const bearPct = bullPct != null ? 100 - bullPct : null;
  const primaryRisk = debate?.adjudication?.primary_risk ?? r.checklist_json?.primary_risk ?? null;
  const scenarios = research?.scenarios || r.checklist_json?.scenarios;
  const bullCases = research?.narrative?.bull_cases || debate?.adjudication?.bull_cases || [];
  const bearCases = research?.narrative?.bear_cases || debate?.adjudication?.bear_cases || [];
  const thesis = research?.narrative?.thesis || r.thesis || "";

  // Position info
  const qty = holdingData?.qty;
  const avgCost = holdingData?.avg_cost;
  const mktValue = holdingData?.mkt_value ?? (qty && price ? qty * price : null);
  const pnl = holdingData?.unrealized_pnl ?? (qty && avgCost && price ? (price - avgCost) * qty : null);
  const pnlPct = avgCost ? ((price - avgCost) / avgCost * 100) : null;
  const weight = holdingData?.current_weight ?? holdingData?.weight_pct;

  // Holding context for research tab
  const holdingContext: ResearchContext = {
    source: "holding",
    qty,
    avg_cost: avgCost,
    mkt_value: mktValue,
    unrealized_pnl: pnl,
    weight_pct: weight,
  };

  // Chart data filtering
  const rangeDays = RANGES.find((r) => r.key === range)?.days || 90;
  const cutoff = new Date(); cutoff.setDate(cutoff.getDate() - rangeDays);
  const cutoffStr = cutoff.toISOString().slice(0, 10);
  let filtered = priceData.filter((d) => d.date >= cutoffStr);
  if (filtered.length < 2 && priceData.length > 0) filtered = priceData;

  const handleSave = async () => {
    setSaving(true);
    try {
      const updates: { qty?: number; avg_cost?: number } = {};
      if (editQty) updates.qty = parseFloat(editQty);
      if (editCost) updates.avg_cost = parseFloat(editCost);
      await updatePosition(symbol, updates);
      setEditing(false);
      onRefresh?.();
    } catch { alert("Failed to update"); }
    finally { setSaving(false); }
  };

  const handleDelete = async () => {
    setSaving(true);
    try { await deletePosition(symbol); onClose?.(); onRefresh?.(); }
    catch { alert("Failed to delete"); }
    finally { setSaving(false); }
  };

  return (
    <div>
      {/* Opportunity context bar */}
      {opportunityContext?.source === "opportunity" && opportunityContext.channel && (
        <div style={{ padding: "8px 12px", background: "rgba(26,143,212,0.05)", border: "1px solid rgba(26,143,212,0.12)", borderRadius: 8, marginBottom: 12, display: "flex", alignItems: "center", gap: 8, fontSize: "0.75rem" }}>
          <span style={{ fontSize: "0.62rem", fontWeight: 700, color: "var(--accent, #1A8FD4)", background: "rgba(26,143,212,0.12)", borderRadius: 6, padding: "2px 8px", textTransform: "uppercase" as const }}>
            {opportunityContext.channel.replace(/_/g, " ")}
          </span>
          <span style={{ color: "var(--muted)" }}>{opportunityContext.channel_reason}</span>
        </div>
      )}

      {/* ═══ Sticky Header ═══ */}
      <div style={{ position: "sticky", top: 0, zIndex: 10, background: "var(--bg, #0a0a14)", paddingBottom: 8, borderBottom: "1px solid var(--border)" }}>
        {/* Row 1: Symbol + Name */}
        <div style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap", marginBottom: 4 }}>
          <span style={{ fontSize: "1.15rem", fontWeight: 800, color: "var(--text)" }}>{name || symbol}</span>
          {name && <span style={{ fontSize: "0.78rem", color: "var(--muted)" }}>({symbol})</span>}
          {sector && <span style={{ fontSize: "0.68rem", color: "var(--muted)" }}>{sector}</span>}
        </div>

        {/* Row 2: Price + Badge + Conviction */}
        <div style={{ display: "flex", alignItems: "center", gap: 12, marginBottom: 8 }}>
          {price != null && <span style={{ fontSize: "1.25rem", fontWeight: 700, color: "var(--text)" }}>{fmtC(Number(price))}</span>}
          {dayChange != null && (
            <span style={{ fontSize: "0.78rem", fontWeight: 600, color: dayChange >= 0 ? "var(--tone-good)" : "var(--tone-bad)" }}>
              {dayChange >= 0 ? "+" : ""}{Number(dayChange).toFixed(2)}%
            </span>
          )}
          {view && (
            <span style={{
              padding: "3px 10px", borderRadius: 14,
              background: `${viewColor(view)}20`, border: `1px solid ${viewColor(view)}50`,
              color: viewColor(view), fontSize: "0.7rem", fontWeight: 700, letterSpacing: "0.04em", textTransform: "uppercase" as const,
            }}>
              {viewLabel(view)}
            </span>
          )}
          {conviction != null && (
            <span style={{ fontSize: "0.75rem", color: convictionColor(conviction), fontWeight: 600 }}>
              {conviction}% {convictionLabel(conviction)}
            </span>
          )}
        </div>

        {/* Row 3: Position context */}
        {qty != null && (
          <div style={{ display: "flex", gap: 16, fontSize: "0.78rem", color: "var(--muted)", flexWrap: "wrap" }}>
            <span>{qty} shares @ {avgCost != null ? fmtC(avgCost) : "\u2014"}</span>
            {mktValue != null && <span>{fmtC(mktValue)}</span>}
            {pnl != null && (
              <span style={{ color: pnl >= 0 ? "var(--tone-good)" : "var(--tone-bad)", fontWeight: 600 }}>
                {pnl >= 0 ? "+" : ""}{fmtC(pnl)} ({pnlPct != null ? `${pnlPct >= 0 ? "+" : ""}${pnlPct.toFixed(1)}%` : ""})
              </span>
            )}
            {weight != null && <span>{weight.toFixed(1)}%</span>}
          </div>
        )}

        {/* Tab bar */}
        <div style={{ display: "flex", gap: 2, marginTop: 10 }}>
          {TABS.map((t) => (
            <button
              key={t.key}
              onClick={() => setTab(t.key)}
              style={{
                padding: "6px 14px",
                fontSize: "0.75rem",
                fontWeight: tab === t.key ? 700 : 500,
                color: tab === t.key ? "#fff" : "var(--muted)",
                background: tab === t.key ? "rgba(26,143,212,0.15)" : "transparent",
                border: tab === t.key ? "1px solid rgba(26,143,212,0.3)" : "1px solid transparent",
                borderRadius: "8px 8px 0 0",
                cursor: "pointer",
              }}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>

      {/* ═══ Tab Content ═══ */}
      <div style={{ paddingTop: 16 }}>
        {/* ── Overview Tab ── */}
        {tab === "overview" && (
          <div>
            {/* Price chart */}
            {filtered.length > 1 && (
              <div style={{ marginBottom: 20 }}>
                <div style={{ display: "flex", gap: 6, marginBottom: 8 }}>
                  {RANGES.map((r) => (
                    <button key={r.key} onClick={() => setRange(r.key)} style={{
                      fontSize: "0.68rem", fontWeight: range === r.key ? 700 : 500,
                      color: range === r.key ? "var(--accent, #1A8FD4)" : "var(--muted)",
                      background: range === r.key ? "rgba(26,143,212,0.1)" : "transparent",
                      border: "none", borderRadius: 6, padding: "3px 8px", cursor: "pointer",
                    }}>
                      {r.label}
                    </button>
                  ))}
                </div>
                <div style={{ width: "100%", height: 180 }}>
                  <ResponsiveContainer>
                    <LineChart data={filtered}>
                      <XAxis dataKey="date" hide />
                      <YAxis domain={["auto", "auto"]} hide />
                      <Tooltip
                        {...getTooltipStyle()}
                        formatter={(v: any) => [`$${Number(v).toFixed(2)}`, "Price"]}
                        labelFormatter={(l) => l}
                      />
                      <Line type="monotone" dataKey="close" stroke="var(--accent, #1A8FD4)" strokeWidth={1.5} dot={false} />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              </div>
            )}

            {/* Bull/Bear gauge */}
            {bullPct != null && bearPct != null && (
              <div style={{ marginBottom: 16 }}>
                <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 4 }}>
                  <span style={{ fontSize: "0.72rem", fontWeight: 600, color: "#4ade80" }}>Bull {bullPct}%</span>
                  <span style={{ fontSize: "0.72rem", fontWeight: 600, color: "#f87171" }}>{bearPct}% Bear</span>
                </div>
                <div style={{ display: "flex", height: 8, borderRadius: 4, overflow: "hidden", background: "rgba(255,255,255,0.08)" }}>
                  <div style={{ width: `${bullPct}%`, background: "#4ade80", borderRadius: "4px 0 0 4px" }} />
                  <div style={{ width: `${bearPct}%`, background: "#f87171", borderRadius: "0 4px 4px 0" }} />
                </div>
              </div>
            )}

            {/* Thesis */}
            {thesis && (
              <div style={{ marginBottom: 16 }}>
                {thesis.split("\n").slice(0, 3).map((line: string, i: number) => (
                  <p key={i} style={{ fontSize: "0.85rem", color: "var(--text)", lineHeight: 1.65, margin: "0 0 8px" }}>{line}</p>
                ))}
              </div>
            )}

            {/* Scenario targets inline */}
            {scenarios && (scenarios.bear || scenarios.base || scenarios.bull) && (
              <div style={{ display: "flex", justifyContent: "space-between", padding: "12px 16px", background: "rgba(255,255,255,0.03)", borderRadius: 8, border: "1px solid var(--border)", marginBottom: 16 }}>
                {[
                  { label: "Bear", s: scenarios.bear, color: "var(--tone-bad)" },
                  { label: "Base", s: scenarios.base, color: "var(--accent)" },
                  { label: "Bull", s: scenarios.bull, color: "var(--tone-good)" },
                ].map(({ label, s, color }) => s?.price != null && (
                  <div key={label} style={{ textAlign: "center" }}>
                    <div style={{ fontSize: "0.62rem", color: "var(--muted)", fontWeight: 600, textTransform: "uppercase" as const }}>{label}</div>
                    <div style={{ fontSize: "1rem", fontWeight: 700, color }}>{fmtC(Number(s.price), undefined, { maximumFractionDigits: 0 })}</div>
                  </div>
                ))}
              </div>
            )}

            {/* Primary risk */}
            {primaryRisk && typeof primaryRisk === "string" && (
              <div style={{ padding: "10px 14px", background: "rgba(248,113,113,0.06)", border: "1px solid rgba(248,113,113,0.15)", borderRadius: 8, marginBottom: 16 }}>
                <span style={{ fontSize: "0.68rem", color: "var(--tone-bad)", fontWeight: 700 }}>{"\u26A0"} </span>
                <span style={{ fontSize: "0.82rem", color: "rgba(248,113,113,0.85)" }}>{primaryRisk}</span>
              </div>
            )}
          </div>
        )}

        {/* ── Signals Tab ── */}
        {tab === "signals" && (
          <div>
            {Object.keys(signals).length > 0 ? (
              Object.entries(signals).slice(0, 6).map(([key, val]) => {
                const s = signalLabel(val);
                const color = s.positive === true ? "var(--tone-good)" : s.positive === false ? "var(--tone-bad)" : "var(--tone-warn)";
                return (
                  <div key={key} style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "10px 0", borderBottom: "1px solid var(--border)" }}>
                    <div style={{ fontSize: "0.84rem", color: "var(--text)", fontWeight: 500 }}>{getSignalDisplayLabel(key)}</div>
                    <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                      <span style={{ fontSize: "0.85rem", fontWeight: 600, color }}>{s.text}</span>
                      <span style={{ fontSize: "0.65rem", color }}>{"\u25CF"}</span>
                    </div>
                  </div>
                );
              })
            ) : (
              <div style={{ fontSize: "0.82rem", color: "var(--muted)", padding: "20px 0" }}>No signal data available yet.</div>
            )}

            {/* Forensic */}
            {forensic && (forensic.beneish_m != null || forensic.piotroski_f != null) && (
              <div style={{ marginTop: 20 }}>
                <div style={{ fontSize: "0.72rem", fontWeight: 700, color: "var(--muted)", letterSpacing: "0.06em", textTransform: "uppercase" as const, marginBottom: 10 }}>Forensic Health</div>
                <UpgradeGate feature="deep_research" currentTier={planTier ?? "starter"}>
                  <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                    {forensic.beneish_m != null && (
                      <div style={{ padding: "12px 14px", background: forensic.beneish_flag ? "rgba(248,113,113,0.06)" : "rgba(74,222,128,0.06)", borderRadius: 8, border: `1px solid ${forensic.beneish_flag ? "rgba(248,113,113,0.2)" : "rgba(74,222,128,0.2)"}` }}>
                        <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginBottom: 4 }}>Beneish M</div>
                        <div style={{ fontSize: "1.4rem", fontWeight: 700, color: forensic.beneish_flag ? "var(--tone-bad)" : "var(--tone-good)" }}>
                          {forensic.beneish_m.toFixed(2)}
                        </div>
                      </div>
                    )}
                    {forensic.piotroski_f != null && (
                      <div style={{ padding: "12px 14px", background: "rgba(255,255,255,0.03)", borderRadius: 8, border: "1px solid var(--border)" }}>
                        <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginBottom: 4 }}>Piotroski F</div>
                        <div style={{ fontSize: "1.4rem", fontWeight: 700, color: forensic.piotroski_f >= 7 ? "var(--tone-good)" : forensic.piotroski_f >= 4 ? "var(--tone-warn)" : "var(--tone-bad)" }}>
                          {forensic.piotroski_f}/9
                        </div>
                      </div>
                    )}
                  </div>
                </UpgradeGate>
              </div>
            )}
          </div>
        )}

        {/* ── Tax & Position Tab ── */}
        {tab === "position" && (
          <div>
            {/* Tax lots */}
            {taxLots.length > 0 && (
              <UpgradeGate feature="deep_research" currentTier={planTier ?? "starter"}>
                <div style={{ marginBottom: 20 }}>
                  <div style={{ fontSize: "0.72rem", fontWeight: 700, color: "var(--muted)", letterSpacing: "0.06em", textTransform: "uppercase" as const, marginBottom: 10 }}>Tax Lots</div>
                  <div style={{ display: "grid", gap: 8 }}>
                    {taxLots.slice(0, 6).map((lot: any, i: number) => (
                      <div key={i} style={{ display: "flex", justifyContent: "space-between", padding: "8px 12px", background: "rgba(255,255,255,0.03)", borderRadius: 8, border: "1px solid var(--border)", fontSize: "0.78rem" }}>
                        <span>{lot.qty} shares @ {fmtC(lot.cost_basis || lot.avg_cost)}</span>
                        <span style={{ color: lot.term === "long" ? "var(--tone-good)" : "var(--tone-warn)" }}>
                          {lot.term === "long" ? "Long-term" : "Short-term"}
                          {lot.days_to_lt != null && lot.term !== "long" && ` (${lot.days_to_lt}d to LT)`}
                        </span>
                        <span style={{ color: (lot.unrealized_gain ?? 0) >= 0 ? "var(--tone-good)" : "var(--tone-bad)", fontWeight: 600 }}>
                          {(lot.unrealized_gain ?? 0) >= 0 ? "+" : ""}{fmtC(lot.unrealized_gain ?? 0)}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              </UpgradeGate>
            )}

            {/* Edit position */}
            <div style={{ fontSize: "0.72rem", fontWeight: 700, color: "var(--muted)", letterSpacing: "0.06em", textTransform: "uppercase" as const, marginBottom: 10 }}>Edit Position</div>
            {!editing ? (
              <div style={{ display: "flex", gap: 10 }}>
                <button onClick={() => { setEditing(true); setEditQty(String(qty || "")); setEditCost(String(avgCost || "")); }} style={{ padding: "8px 16px", borderRadius: 8, background: "rgba(255,255,255,0.06)", border: "1px solid var(--border)", color: "var(--text)", fontSize: "0.78rem", cursor: "pointer" }}>
                  Edit
                </button>
                {!confirmDelete ? (
                  <button onClick={() => setConfirmDelete(true)} style={{ padding: "8px 16px", borderRadius: 8, background: "rgba(248,113,113,0.06)", border: "1px solid rgba(248,113,113,0.2)", color: "var(--tone-bad)", fontSize: "0.78rem", cursor: "pointer" }}>
                    Delete
                  </button>
                ) : (
                  <div style={{ display: "flex", gap: 6 }}>
                    <button onClick={handleDelete} disabled={saving} style={{ padding: "8px 16px", borderRadius: 8, background: "rgba(248,113,113,0.15)", border: "1px solid rgba(248,113,113,0.3)", color: "#fff", fontSize: "0.78rem", cursor: "pointer" }}>
                      {saving ? "Deleting..." : "Confirm Delete"}
                    </button>
                    <button onClick={() => setConfirmDelete(false)} style={{ padding: "8px 16px", borderRadius: 8, background: "transparent", border: "1px solid var(--border)", color: "var(--muted)", fontSize: "0.78rem", cursor: "pointer" }}>
                      Cancel
                    </button>
                  </div>
                )}
              </div>
            ) : (
              <div>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10, marginBottom: 10 }}>
                  <div>
                    <label style={{ fontSize: "0.68rem", color: "var(--muted)", display: "block", marginBottom: 4 }}>Quantity</label>
                    <input value={editQty} onChange={(e) => setEditQty(e.target.value)} type="number" style={{ width: "100%", padding: "8px 10px", borderRadius: 6, border: "1px solid var(--border)", background: "var(--card)", color: "var(--text)", fontSize: "0.82rem" }} />
                  </div>
                  <div>
                    <label style={{ fontSize: "0.68rem", color: "var(--muted)", display: "block", marginBottom: 4 }}>Avg Cost</label>
                    <input value={editCost} onChange={(e) => setEditCost(e.target.value)} type="number" style={{ width: "100%", padding: "8px 10px", borderRadius: 6, border: "1px solid var(--border)", background: "var(--card)", color: "var(--text)", fontSize: "0.82rem" }} />
                  </div>
                </div>
                <div style={{ display: "flex", gap: 8 }}>
                  <button onClick={handleSave} disabled={saving} style={{ padding: "8px 16px", borderRadius: 8, background: "var(--accent, #1A8FD4)", border: "none", color: "#fff", fontSize: "0.78rem", cursor: "pointer" }}>
                    {saving ? "Saving..." : "Save"}
                  </button>
                  <button onClick={() => setEditing(false)} style={{ padding: "8px 16px", borderRadius: 8, background: "transparent", border: "1px solid var(--border)", color: "var(--muted)", fontSize: "0.78rem", cursor: "pointer" }}>
                    Cancel
                  </button>
                </div>
              </div>
            )}
          </div>
        )}

        {/* ── Research Tab ── */}
        {tab === "research" && (
          <ErrorBoundary label={`holding-research-${symbol}`}>
            <StockResearchCardV2
              symbol={symbol}
              context={holdingContext}
              onAskDawo={onAskDawo}
            />
          </ErrorBoundary>
        )}
      </div>
    </div>
  );
}
