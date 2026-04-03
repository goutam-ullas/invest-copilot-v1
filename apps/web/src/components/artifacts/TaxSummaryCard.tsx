"use client";

import { useCallback, useEffect, useState } from "react";
import {
  getTaxUnrealized,
  getTaxRealized,
  getTaxLiability,
  getTaxHarvestCandidates,
  getTaxWashSales,
  getUkCgt,
  getTaxConfig,
} from "@/lib/client";
import type {
  UnrealizedGainsResponse,
  RealizedGainsResponse,
  TaxLiabilityResponse,
  HarvestCandidatesResponse,
  WashSalesResponse,
  UkCgtResponse,
} from "@/lib/types";
import { useFormat } from "@/lib/useFormat";

// ── Helpers ──

function termBadge(term: string) {
  const bg = term === "long" ? "rgba(106,198,142,0.15)" : "rgba(232,169,77,0.15)";
  const color = term === "long" ? "#6ac68e" : "#e8a94d";
  return (
    <span style={{ fontSize: "0.7rem", padding: "1px 6px", borderRadius: 8, background: bg, color, fontWeight: 600 }}>
      {term === "long" ? "LTCG" : "STCG"}
    </span>
  );
}

function SectionHeader({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10, marginTop: 18 }}>
      <h3 style={{ fontSize: "0.9rem", fontWeight: 700, color: "var(--text)", margin: 0 }}>{title}</h3>
      {children}
    </div>
  );
}

// ── Main Component ──

export function TaxSummaryCard() {
  const { fmtC, fmtP } = useFormat();
  const [unrealized, setUnrealized] = useState<UnrealizedGainsResponse | null>(null);
  const [realized, setRealized] = useState<RealizedGainsResponse | null>(null);
  const [liability, setLiability] = useState<TaxLiabilityResponse | null>(null);
  const [harvest, setHarvest] = useState<HarvestCandidatesResponse | null>(null);
  const [washSales, setWashSales] = useState<WashSalesResponse | null>(null);
  const [ukCgt, setUkCgt] = useState<UkCgtResponse | null>(null);
  const [jurisdiction, setJurisdiction] = useState<string>("US");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      // First check jurisdiction
      const cfg = await getTaxConfig().catch(() => null);
      const jur = (cfg as any)?.jurisdiction || "US";
      setJurisdiction(jur);

      const [u, r, l, h, w] = await Promise.allSettled([
        getTaxUnrealized(),
        getTaxRealized(),
        getTaxLiability(),
        getTaxHarvestCandidates(),
        getTaxWashSales(),
      ]);
      if (u.status === "fulfilled" && u.value.ok) setUnrealized(u.value);
      if (r.status === "fulfilled" && r.value.ok) setRealized(r.value);
      if (l.status === "fulfilled" && l.value.ok) setLiability(l.value);
      if (h.status === "fulfilled" && h.value.ok) setHarvest(h.value);
      if (w.status === "fulfilled" && w.value.ok) setWashSales(w.value);

      // UK-specific data
      if (jur === "UK") {
        const ukResult = await getUkCgt().catch(() => null);
        if (ukResult && ukResult.ok) setUkCgt(ukResult);
      }
    } catch (e: any) {
      setError(e?.message || "Failed to load tax data");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  if (loading) {
    return (
      <div style={{ padding: 20, color: "var(--muted)", fontSize: "0.85rem" }}>
        Loading tax intelligence...
      </div>
    );
  }
  if (error) {
    return <div style={{ padding: 20, color: "#e05c5c", fontSize: "0.85rem" }}>{error}</div>;
  }

  const us = unrealized?.summary;
  const rs = realized?.summary;
  const fc = (v: number) => fmtC(v, undefined, { maximumFractionDigits: 0, minimumFractionDigits: 0 });
  const gainColor = (v: number) => (v >= 0 ? "var(--tone-good)" : "var(--tone-bad)");

  return (
    <div style={{ padding: "16px 0" }}>
      <p style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 14, opacity: 0.7 }}>
        Estimates only — not tax advice. Consult a tax professional.
      </p>

      {/* ── Unrealized Gains ── */}
      {us && (
        <>
          <SectionHeader title="Unrealized Gains / Losses" />
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 8, marginBottom: 12 }}>
            <MetricBox label="Total" value={fc(us.total_unrealized)} color={gainColor(us.total_unrealized)} />
            <MetricBox label="Short-term" value={fc(us.short_term)} color={gainColor(us.short_term)} badge="STCG" />
            <MetricBox label="Long-term" value={fc(us.long_term)} color={gainColor(us.long_term)} badge="LTCG" />
          </div>

          {/* Top positions by unrealized gain */}
          {unrealized?.positions && unrealized.positions.length > 0 && (
            <div style={{ maxHeight: 200, overflow: "auto", marginBottom: 8 }}>
              <table style={{ width: "100%", fontSize: "0.78rem", borderCollapse: "collapse" }}>
                <thead>
                  <tr style={{ color: "var(--muted)", textAlign: "left" }}>
                    <th style={{ padding: "4px 6px" }}>Symbol</th>
                    <th style={{ padding: "4px 6px" }}>Qty</th>
                    <th style={{ padding: "4px 6px" }}>Gain/Loss</th>
                    <th style={{ padding: "4px 6px" }}>Term</th>
                    <th style={{ padding: "4px 6px" }}>Days to LT</th>
                  </tr>
                </thead>
                <tbody>
                  {unrealized.positions
                    .sort((a, b) => Math.abs(b.total_gain) - Math.abs(a.total_gain))
                    .slice(0, 20)
                    .map((p) => (
                      <tr key={p.lot_id} style={{ borderTop: "1px solid var(--border-soft)" }}>
                        <td style={{ padding: "4px 6px", fontWeight: 600 }}>{p.symbol}</td>
                        <td style={{ padding: "4px 6px" }}>{p.qty}</td>
                        <td style={{ padding: "4px 6px", color: gainColor(p.total_gain) }}>{fc(p.total_gain)}</td>
                        <td style={{ padding: "4px 6px" }}>{termBadge(p.term)}</td>
                        <td style={{ padding: "4px 6px", color: "var(--muted)" }}>
                          {p.term === "short" ? `${p.days_to_long_term}d` : "\u2014"}
                        </td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}

      {/* ── Realized Gains (YTD) ── */}
      {rs && (
        <>
          <SectionHeader title={`${realized?.year || new Date().getFullYear()} Realized Gains`} />
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 8, marginBottom: 12 }}>
            <MetricBox label="Total" value={fc(rs.total)} color={gainColor(rs.total)} />
            <MetricBox label="Short-term" value={fc(rs.short_term)} color={gainColor(rs.short_term)} badge="STCG" />
            <MetricBox label="Long-term" value={fc(rs.long_term)} color={gainColor(rs.long_term)} badge="LTCG" />
          </div>
          {rs.wash_sale_adjustment !== 0 && (
            <div style={{ fontSize: "0.78rem", color: "#e8a94d", marginBottom: 8 }}>
              Wash sale adjustment: {fc(rs.wash_sale_adjustment)}
            </div>
          )}
        </>
      )}

      {/* ── Estimated Tax Liability ── */}
      {liability && (
        <>
          <SectionHeader title="Estimated Tax Liability" />
          {liability.jurisdiction === "US" ? (
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 8, marginBottom: 12 }}>
              <MetricBox label="STCG Tax" value={fc(liability.estimated_st_tax || 0)} color="#e8a94d" />
              <MetricBox label="LTCG Tax" value={fc(liability.estimated_lt_tax || 0)} color="#e8a94d" />
              <MetricBox label="Total Tax" value={fc(liability.estimated_total_tax || 0)} color="#e05c5c" />
            </div>
          ) : (
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 8, marginBottom: 12 }}>
              <MetricBox label="Total Gains" value={fc(liability.total_gains || 0)} color={gainColor(liability.total_gains || 0)} />
              <MetricBox label="Exempt" value={fc(liability.annual_exempt_amount || 0)} color="var(--muted)" />
              <MetricBox label="Tax Due" value={fc(liability.estimated_tax || 0)} color="#e05c5c" />
            </div>
          )}
          {liability.net_loss_deduction_benefit != null && liability.net_loss_deduction_benefit > 0 && (
            <div style={{ fontSize: "0.78rem", color: "#6ac68e", marginBottom: 8 }}>
              Net loss deduction benefit: {fc(liability.net_loss_deduction_benefit)} (up to $3,000 deductible)
            </div>
          )}
          {liability.rates_used && (
            <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 8 }}>
              Rates: STCG {fmtP(liability.rates_used.stcg)} · LTCG {fmtP(liability.rates_used.ltcg)}
            </div>
          )}
        </>
      )}

      {/* ── Tax-Loss Harvesting Candidates ── */}
      {harvest && harvest.candidates.length > 0 && (
        <>
          <SectionHeader title="Tax-Loss Harvesting Candidates" />
          <div style={{ maxHeight: 160, overflow: "auto" }}>
            <table style={{ width: "100%", fontSize: "0.78rem", borderCollapse: "collapse" }}>
              <thead>
                <tr style={{ color: "var(--muted)", textAlign: "left" }}>
                  <th style={{ padding: "4px 6px" }}>Symbol</th>
                  <th style={{ padding: "4px 6px" }}>Loss</th>
                  <th style={{ padding: "4px 6px" }}>Tax Savings</th>
                  <th style={{ padding: "4px 6px" }}>Lots</th>
                </tr>
              </thead>
              <tbody>
                {harvest.candidates.map((c) => (
                  <tr key={c.symbol} style={{ borderTop: "1px solid var(--border-soft)" }}>
                    <td style={{ padding: "4px 6px", fontWeight: 600 }}>{c.symbol}</td>
                    <td style={{ padding: "4px 6px", color: "var(--tone-bad)" }}>{fc(c.unrealized_loss)}</td>
                    <td style={{ padding: "4px 6px", color: "#6ac68e" }}>{fc(c.estimated_tax_savings)}</td>
                    <td style={{ padding: "4px 6px", color: "var(--muted)" }}>{c.lot_count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      {/* ── Wash Sales ── */}
      {washSales && washSales.count > 0 && (
        <>
          <SectionHeader title={`Wash Sales (${washSales.count})`} />
          <div style={{ fontSize: "0.78rem", color: "#e8a94d", marginBottom: 8 }}>
            {washSales.wash_sales.map((ws) => (
              <div key={ws.realized_gain_id} style={{ marginBottom: 4, padding: "4px 6px", background: "rgba(232,169,77,0.08)", borderRadius: 6 }}>
                <strong>{ws.symbol}</strong> sold {ws.sell_date} — disallowed loss {fc(ws.disallowed_loss)} (repurchased {ws.replacement_buy_date})
              </div>
            ))}
          </div>
        </>
      )}

      {/* ── UK CGT Summary ── */}
      {ukCgt && jurisdiction === "UK" && (
        <>
          <SectionHeader title={`UK Capital Gains Tax ${ukCgt.tax_year}`} />
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 8, marginBottom: 12 }}>
            <MetricBox label="Total Gains" value={fc(ukCgt.total_gains)} color={gainColor(ukCgt.total_gains)} />
            <MetricBox label={`Exempt (${"\u00A3"}${ukCgt.annual_exempt_amount.toLocaleString()})`} value={fc(Math.min(ukCgt.net_gains, ukCgt.annual_exempt_amount))} color="var(--muted)" />
            <MetricBox label="Tax Due" value={fc(ukCgt.estimated_tax)} color="#e05c5c" />
          </div>
          {ukCgt.total_losses < 0 && (
            <div style={{ fontSize: "0.78rem", color: "#6ac68e", marginBottom: 8 }}>
              Allowable losses: {fc(Math.abs(ukCgt.total_losses))}
            </div>
          )}
          {ukCgt.bed_and_breakfast_warnings.length > 0 && (
            <div style={{ marginBottom: 8 }}>
              {ukCgt.bed_and_breakfast_warnings.map((w, i) => (
                <div key={i} style={{ fontSize: "0.78rem", color: "#e8a94d", marginBottom: 4, padding: "4px 6px", background: "rgba(232,169,77,0.08)", borderRadius: 6 }}>
                  <strong>30-day rule:</strong> {w.symbol} sold {w.sell_date}, repurchased {w.repurchase_date}
                </div>
              ))}
            </div>
          )}
          {Object.keys(ukCgt.section_104_pools).length > 0 && (
            <>
              <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 12, marginBottom: 6, fontWeight: 600 }}>Section 104 Pools</div>
              <div style={{ maxHeight: 160, overflow: "auto" }}>
                <table style={{ width: "100%", fontSize: "0.78rem", borderCollapse: "collapse" }}>
                  <thead>
                    <tr style={{ color: "var(--muted)", textAlign: "left" }}>
                      <th style={{ padding: "4px 6px" }}>Symbol</th>
                      <th style={{ padding: "4px 6px" }}>Qty</th>
                      <th style={{ padding: "4px 6px" }}>Pool Cost</th>
                      <th style={{ padding: "4px 6px" }}>Avg Cost</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(ukCgt.section_104_pools).map(([sym, pool]) => (
                      <tr key={sym} style={{ borderTop: "1px solid var(--border-soft)" }}>
                        <td style={{ padding: "4px 6px", fontWeight: 600 }}>{sym}</td>
                        <td style={{ padding: "4px 6px" }}>{pool.qty}</td>
                        <td style={{ padding: "4px 6px" }}>{fc(pool.pool_cost)}</td>
                        <td style={{ padding: "4px 6px", color: "var(--muted)" }}>{fc(pool.avg_cost)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </>
      )}

      {/* ── Empty state ── */}
      {!us && !rs && !ukCgt && (
        <div style={{ color: "var(--muted)", fontSize: "0.85rem", textAlign: "center", padding: 20 }}>
          No tax lot data available. Import transaction history via CSV or connect a broker to enable tax intelligence.
        </div>
      )}
    </div>
  );
}

// ── MetricBox ──

function MetricBox({ label, value, color, badge }: { label: string; value: string; color: string; badge?: string }) {
  return (
    <div style={{ background: "rgba(255,255,255,0.04)", borderRadius: 8, padding: "10px 12px", textAlign: "center" }}>
      <div style={{ fontSize: "0.7rem", color: "var(--muted)", marginBottom: 4 }}>
        {label} {badge && <span style={{ marginLeft: 4, fontSize: "0.6rem", opacity: 0.7 }}>{badge}</span>}
      </div>
      <div style={{ fontSize: "1rem", fontWeight: 700, color }}>{value}</div>
    </div>
  );
}
