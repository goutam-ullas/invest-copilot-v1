"use client";

import { useCallback, useEffect, useState } from "react";
import { newMoneyAllocation } from "@/lib/client";
import type { NewMoneyResponse, NewMoneyAllocation } from "@/lib/types";
import { useAuth } from "@/providers/AuthProvider";
import UpgradeGate from "@/app/components/UpgradeGate";

/* ── Helpers ── */

function fmtDollars(v: number | null | undefined): string {
  if (v == null) return "\u2014";
  const abs = Math.abs(v);
  const sign = v < 0 ? "-" : "";
  if (abs >= 1e9) return `${sign}$${(abs / 1e9).toFixed(2)}B`;
  if (abs >= 1e6) return `${sign}$${(abs / 1e6).toFixed(2)}M`;
  if (abs >= 1e3) return `${sign}$${(abs / 1e3).toFixed(1)}K`;
  return `${sign}$${abs.toFixed(0)}`;
}

/* ── Sub-components ── */

function SectionHeader({ children }: { children: React.ReactNode }) {
  return (
    <div style={{
      fontSize: "0.7rem",
      fontWeight: 700,
      textTransform: "uppercase",
      letterSpacing: "0.08em",
      color: "var(--muted)",
      marginBottom: 12,
      paddingBottom: 6,
      borderBottom: "1px solid rgba(255,255,255,0.06)",
    }}>
      {children}
    </div>
  );
}

function AllocationCard({ alloc }: { alloc: NewMoneyAllocation }) {
  const [expanded, setExpanded] = useState(false);

  return (
    <div style={{
      padding: "14px 16px",
      borderRadius: 8,
      border: "1px solid rgba(34,197,94,0.25)",
      background: "rgba(34,197,94,0.04)",
      marginBottom: 8,
    }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: 6 }}>
        <div style={{ flex: 1 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 4 }}>
            <span style={{
              fontSize: "0.65rem",
              fontWeight: 700,
              padding: "2px 6px",
              borderRadius: 4,
              color: "rgba(34,197,94,0.8)",
              border: "1px solid rgba(34,197,94,0.3)",
              textTransform: "uppercase",
              letterSpacing: "0.05em",
            }}>
              {alloc.category}
            </span>
          </div>
          <div style={{ fontSize: "0.85rem", color: "var(--muted)", lineHeight: 1.55, marginBottom: 4 }}>
            {alloc.suggested_vehicle}
          </div>
        </div>
        <div style={{ textAlign: "right", minWidth: 80 }}>
          <div style={{ fontSize: "1.05rem", fontWeight: 700, color: "var(--text)" }}>
            {fmtDollars(alloc.amount)}
          </div>
          <div style={{ fontSize: "0.75rem", color: "var(--muted)" }}>
            {alloc.pct_of_new_money.toFixed(0)}%
          </div>
        </div>
      </div>

      <div style={{ fontSize: "0.85rem", color: "var(--text)", lineHeight: 1.55 }}>
        {alloc.rationale}
      </div>

      {/* ETF metadata pills */}
      {(alloc as any).etf_metadata && (
        <div style={{ display: "flex", gap: 8, marginTop: 8, flexWrap: "wrap" }}>
          <span style={{
            fontSize: "0.72rem", fontWeight: 600, padding: "3px 8px", borderRadius: 5,
            background: "rgba(255,255,255,0.06)", color: "var(--text)",
          }}>
            {(alloc as any).etf_metadata.ticker}
          </span>
          <span style={{
            fontSize: "0.72rem", padding: "3px 8px", borderRadius: 5,
            background: "rgba(255,255,255,0.04)", color: "var(--muted)",
          }}>
            {(alloc as any).etf_metadata.expense_ratio.toFixed(2)}% expense
          </span>
          <span style={{
            fontSize: "0.72rem", padding: "3px 8px", borderRadius: 5,
            background: "rgba(255,255,255,0.04)", color: "var(--muted)",
          }}>
            {(alloc as any).etf_metadata.dividend_yield.toFixed(1)}% yield
          </span>
          <span style={{
            fontSize: "0.72rem", padding: "3px 8px", borderRadius: 5,
            background: "rgba(255,255,255,0.04)", color: "var(--muted)",
          }}>
            {(alloc as any).etf_metadata.risk_level} risk
          </span>
        </div>
      )}

      <button
        onClick={() => setExpanded(!expanded)}
        style={{
          marginTop: 6,
          padding: 0,
          border: "none",
          background: "none",
          color: "var(--accent)",
          fontSize: "0.8rem",
          cursor: "pointer",
          fontWeight: 500,
        }}
      >
        {expanded ? "Hide details \u25B4" : "Details \u25BE"}
      </button>

      {expanded && (
        <div style={{ marginTop: 8, fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.6 }}>
          <div style={{ marginBottom: 4 }}>
            <span style={{ fontWeight: 600, color: "var(--text)" }}>Impact:</span> {alloc.impact}
          </div>
          <div style={{ marginBottom: 4 }}>
            <span style={{ fontWeight: 600, color: "var(--text)" }}>Tradeoff:</span> {alloc.tradeoff}
          </div>
          <div style={{ fontStyle: "italic", opacity: 0.7 }}>
            Assumes: {alloc.assumption}
          </div>
        </div>
      )}
    </div>
  );
}

/* ── Main component ── */

export default function ContributionCard({
  accountId,
  initialAmount = 5000,
  onAskQuestion,
}: {
  accountId?: string;
  initialAmount?: number;
  onAskQuestion?: (question: string) => void;
}) {
  const { planTier } = useAuth();
  const [amount, setAmount] = useState(initialAmount);
  const [inputValue, setInputValue] = useState(String(initialAmount));
  const [data, setData] = useState<NewMoneyResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (amt: number) => {
    setLoading(true);
    setError(null);
    try {
      const res = await newMoneyAllocation(amt, accountId);
      setData(res);
      if (!res.ok) setError(res.error || "Failed to generate allocation");
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to load allocation");
    } finally {
      setLoading(false);
    }
  }, [accountId]);

  useEffect(() => { load(amount); }, [load, amount]);

  const handleAmountSubmit = () => {
    const parsed = parseFloat(inputValue.replace(/[^0-9.]/g, ""));
    if (parsed > 0) {
      setAmount(parsed);
    }
  };

  /* ── Loading state ── */
  if (loading) {
    return (
      <div style={{
        padding: 32,
        textAlign: "center",
        color: "var(--muted)",
        fontSize: "0.9rem",
      }}>
        Analyzing where new money should go...
      </div>
    );
  }

  /* ── Error state ── */
  if (error || !data?.allocations) {
    return (
      <div style={{
        padding: 24,
        borderRadius: 10,
        border: "1px solid rgba(239,68,68,0.2)",
        background: "rgba(239,68,68,0.04)",
        color: "var(--text)",
        fontSize: "0.9rem",
      }}>
        <div style={{ fontWeight: 600, marginBottom: 6 }}>Could not generate allocation</div>
        <div style={{ color: "var(--muted)" }}>{error || "No portfolio data available."}</div>
        <button
          onClick={() => load(amount)}
          style={{
            marginTop: 12,
            padding: "8px 16px",
            borderRadius: 6,
            border: "1px solid rgba(255,255,255,0.1)",
            background: "transparent",
            color: "var(--text)",
            cursor: "pointer",
            fontSize: "0.85rem",
          }}
        >
          Retry
        </button>
      </div>
    );
  }

  const { allocations, summary } = data;

  return (
    <div style={{
      padding: "20px 22px",
      borderRadius: 12,
      border: "1px solid rgba(255,255,255,0.06)",
      background: "var(--card-bg, rgba(255,255,255,0.02))",
    }}>
      {/* Header */}
      <div style={{ marginBottom: 20 }}>
        <div style={{ fontSize: "1.05rem", fontWeight: 700, color: "var(--text)" }}>
          Where Should New Money Go?
        </div>
        {summary && (
          <div style={{ fontSize: "0.8rem", color: "var(--muted)", marginTop: 4 }}>
            Current portfolio: {fmtDollars(summary.total_value)}
            {summary.top_sector_before && summary.top_sector_before !== "N/A" && (
              <> · Top sector: {summary.top_sector_before} ({summary.top_sector_weight_before}%)</>
            )}
          </div>
        )}
        {/* Impact preview — before/after */}
        {summary && (summary.concentration_change || (summary.hhi_after > 0 && summary.top_sector_weight_after > 0)) && (
          <div style={{
            display: "flex",
            flexWrap: "wrap",
            gap: 10,
            marginTop: 10,
            padding: "10px 14px",
            borderRadius: 8,
            background: "rgba(34,197,94,0.04)",
            border: "1px solid rgba(34,197,94,0.15)",
            fontSize: "0.78rem",
          }}>
            {summary.hhi_after > 0 && summary.hhi_before > 0 && (
              <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                <span style={{ color: "var(--muted)" }}>Concentration:</span>
                <span style={{ color: "var(--text)", fontWeight: 600 }}>{summary.hhi_before}</span>
                <span style={{ color: "var(--tone-good)" }}>&rarr;</span>
                <span style={{ color: "var(--tone-good)", fontWeight: 600 }}>{summary.hhi_after}</span>
              </span>
            )}
            {summary.top_sector_weight_after > 0 && summary.top_sector_weight_before > 0 && (
              <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                <span style={{ color: "var(--muted)" }}>{summary.top_sector_before}:</span>
                <span style={{ color: "var(--text)", fontWeight: 600 }}>{summary.top_sector_weight_before}%</span>
                <span style={{ color: "var(--tone-good)" }}>&rarr;</span>
                <span style={{ color: "var(--tone-good)", fontWeight: 600 }}>{summary.top_sector_weight_after}%</span>
              </span>
            )}
            {summary.concentration_change && (
              <div style={{ width: "100%", color: "var(--tone-good)", fontSize: "0.75rem" }}>
                {summary.concentration_change}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Amount input */}
      <div style={{ marginBottom: 20 }}>
        <SectionHeader>Amount to allocate</SectionHeader>
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <div style={{ position: "relative", flex: 1 }}>
            <span style={{
              position: "absolute",
              left: 12,
              top: "50%",
              transform: "translateY(-50%)",
              color: "var(--muted)",
              fontSize: "0.95rem",
              fontWeight: 600,
            }}>$</span>
            <input
              type="text"
              value={inputValue}
              onChange={(e) => setInputValue(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && handleAmountSubmit()}
              onBlur={handleAmountSubmit}
              style={{
                width: "100%",
                padding: "10px 12px 10px 24px",
                borderRadius: 8,
                border: "1px solid rgba(255,255,255,0.1)",
                background: "rgba(255,255,255,0.03)",
                color: "var(--text)",
                fontSize: "0.95rem",
                fontWeight: 600,
                outline: "none",
              }}
            />
          </div>
          <button
            onClick={handleAmountSubmit}
            style={{
              padding: "10px 16px",
              borderRadius: 8,
              border: "1px solid rgba(255,255,255,0.1)",
              background: "rgba(255,255,255,0.05)",
              color: "var(--text)",
              cursor: "pointer",
              fontSize: "0.85rem",
              fontWeight: 600,
              whiteSpace: "nowrap",
            }}
          >
            Update
          </button>
        </div>
        <div style={{ display: "flex", gap: 6, marginTop: 8 }}>
          {[1000, 5000, 10000, 25000].map(preset => (
            <button
              key={preset}
              onClick={() => {
                setInputValue(String(preset));
                setAmount(preset);
              }}
              style={{
                padding: "4px 10px",
                borderRadius: 6,
                border: `1px solid ${amount === preset ? "var(--accent)" : "rgba(255,255,255,0.08)"}`,
                background: amount === preset ? "rgba(10,132,255,0.1)" : "transparent",
                color: amount === preset ? "var(--accent)" : "var(--muted)",
                cursor: "pointer",
                fontSize: "0.75rem",
                fontWeight: 500,
              }}
            >
              {fmtDollars(preset)}
            </button>
          ))}
        </div>
      </div>

      <UpgradeGate feature="new_money" currentTier={planTier ?? "starter"}>
      {/* Asset class split summary */}
      {(() => {
        const acMap: Record<string, number> = {};
        for (const alloc of allocations) {
          const cat = (alloc.category || "").toLowerCase();
          const cls = cat.includes("bond") || cat.includes("fixed") || cat.includes("income")
            ? "Fixed Income"
            : cat.includes("cash") || cat.includes("money market")
            ? "Cash"
            : cat.includes("alternative") || cat.includes("commodity") || cat.includes("gold") || cat.includes("crypto")
            ? "Alternatives"
            : "Equities";
          acMap[cls] = (acMap[cls] || 0) + alloc.pct_of_new_money;
        }
        const entries = Object.entries(acMap).sort((a, b) => b[1] - a[1]);
        const acColors: Record<string, string> = {
          "Equities": "var(--accent, #1A8FD4)",
          "Fixed Income": "#6bcb77",
          "Cash": "#a0a0a0",
          "Alternatives": "#d4a853",
        };
        return entries.length > 1 ? (
          <div style={{ marginBottom: 16 }}>
            <div style={{ display: "flex", height: 14, borderRadius: 4, overflow: "hidden", marginBottom: 8 }}>
              {entries.map(([cls, pct]) => (
                <div key={cls} style={{ width: `${pct}%`, background: acColors[cls] || "var(--muted)", minWidth: pct > 0 ? 2 : 0 }} />
              ))}
            </div>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 12, fontSize: "0.78rem" }}>
              {entries.map(([cls, pct]) => (
                <span key={cls} style={{ display: "flex", alignItems: "center", gap: 4 }}>
                  <span style={{ width: 8, height: 8, borderRadius: 2, background: acColors[cls] || "var(--muted)", display: "inline-block" }} />
                  <span style={{ color: "var(--muted)" }}>{cls}</span>
                  <span style={{ fontWeight: 600, color: "var(--text)" }}>{pct.toFixed(0)}%</span>
                </span>
              ))}
            </div>
          </div>
        ) : null;
      })()}

      {/* Allocations grouped by asset class */}
      <div style={{ marginBottom: 16 }}>
        <SectionHeader>Recommended allocation</SectionHeader>
        {(() => {
          // Group allocations by asset class
          const groups: Record<string, NewMoneyAllocation[]> = {};
          for (const alloc of allocations) {
            const cat = (alloc.category || "").toLowerCase();
            const cls = cat.includes("bond") || cat.includes("fixed") || cat.includes("income")
              ? "Fixed Income"
              : cat.includes("cash") || cat.includes("money market")
              ? "Cash"
              : cat.includes("alternative") || cat.includes("commodity") || cat.includes("gold") || cat.includes("crypto")
              ? "Alternatives"
              : "Equities";
            (groups[cls] ||= []).push(alloc);
          }
          const classOrder = ["Equities", "Fixed Income", "Cash", "Alternatives"];
          const sortedGroups = classOrder.filter(c => groups[c]?.length);
          // If all same class, don't show group headers
          if (sortedGroups.length <= 1) {
            return allocations.map((alloc, i) => <AllocationCard key={i} alloc={alloc} />);
          }
          return sortedGroups.map(cls => (
            <div key={cls}>
              <div style={{
                fontSize: "0.68rem", fontWeight: 600, textTransform: "uppercase",
                letterSpacing: "0.06em", color: "var(--muted)", marginTop: 12, marginBottom: 6,
                paddingBottom: 4, borderBottom: "1px solid rgba(255,255,255,0.04)",
              }}>
                {cls}
              </div>
              {groups[cls].map((alloc, i) => <AllocationCard key={`${cls}-${i}`} alloc={alloc} />)}
            </div>
          ));
        })()}
      </div>

      {/* Follow-up CTA */}
      {onAskQuestion && (
        <button
          onClick={() => onAskQuestion(`Why do you recommend this allocation for my $${amount.toLocaleString()}?`)}
          style={{
            width: "100%",
            padding: "10px 16px",
            borderRadius: 8,
            border: "1px solid rgba(255,255,255,0.1)",
            background: "rgba(255,255,255,0.03)",
            color: "var(--muted)",
            cursor: "pointer",
            fontSize: "0.85rem",
            textAlign: "center",
            transition: "background 0.15s, color 0.15s",
          }}
          onMouseEnter={(e) => {
            e.currentTarget.style.background = "rgba(255,255,255,0.06)";
            e.currentTarget.style.color = "var(--text)";
          }}
          onMouseLeave={(e) => {
            e.currentTarget.style.background = "rgba(255,255,255,0.03)";
            e.currentTarget.style.color = "var(--muted)";
          }}
        >
          Ask about this allocation
        </button>
      )}

      {/* Disclaimer */}
      <div style={{
        fontSize: "0.7rem",
        color: "rgba(166,176,192,0.4)",
        marginTop: 16,
        lineHeight: 1.5,
        textAlign: "center",
      }}>
        This is portfolio analysis, not financial advice. Allocation suggestions are based on
        diversification principles and your current holdings. Consult a financial advisor before
        making changes.
      </div>
      </UpgradeGate>
    </div>
  );
}
