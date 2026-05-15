"use client";

import { useCallback, useEffect, useState } from "react";
import { useChat } from "@/providers/ChatProvider";
import { useFormat } from "@/lib/useFormat";
import { concentrationLabel } from "@/lib/format";
import { InfoTooltip } from "@/components/shared/InfoTooltip";
import { Jargon } from "@/components/shared/Jargon";
import {
  portfolioMetrics,
  portfolioEnrichedHoldings,
  portfolioHealthCheck,
  portfolioRebalancePlan,
  portfolioFactorExposure,
  portfolioPerformance,
  portfolioXray,
  portfolioAccounts,
  coverageSummary,
  addCoverage,
  removeCoverage,
  portfolioRiskAnalytics,
} from "@/lib/client";
import type {
  PortfolioMetricsResponse,
  PortfolioXrayResponse,
  EnrichedHolding,
  PortfolioHealth,
  RebalancePlan,
  FactorExposureResponse,
  PortfolioPerfResponse,
  CoverageSummaryResponse,
  PortfolioRiskAnalyticsResponse,
} from "@/lib/types";
import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
} from "recharts";

/* ── Helpers ── */

function fmtDollars(v: number | null | undefined): string {
  if (v == null) return "—";
  const abs = Math.abs(v);
  const sign = v < 0 ? "-" : "";
  if (abs >= 1e9) return `${sign}$${(abs / 1e9).toFixed(2)}B`;
  if (abs >= 1e6) return `${sign}$${(abs / 1e6).toFixed(2)}M`;
  if (abs >= 1e3) return `${sign}$${(abs / 1e3).toFixed(1)}K`;
  return `${sign}$${abs.toFixed(0)}`;
}

function fmtPct(v: number | null | undefined): string {
  if (v == null) return "—";
  const pct = v * 100;
  // Phase 7.48 (C2) — bump to 2 decimals when value would round to 0.0
  // but is non-zero. Prevents the misleading "-0.0%" we saw on a $276B
  // portfolio with a meaningful −$98M day loss (true value: -0.04%).
  const decimals = pct !== 0 && Math.abs(pct) < 0.1 ? 2 : 1;
  const sign = pct >= 0 ? "+" : "";
  return `${sign}${pct.toFixed(decimals)}%`;
}

function pnlColor(v: number | null | undefined): string {
  if (v == null) return "var(--muted)";
  return v >= 0 ? "var(--tone-good)" : "var(--tone-bad)";
}

function humanizeForensic(detail: string): string {
  const map: Record<string, string> = {
    manipulation_flag: "Earnings manipulation risk",
    beneish_flag: "Beneish M-Score flag",
    piotroski_low: "Low Piotroski F-Score",
    accruals_flag: "High accruals ratio",
  };
  return map[detail] || detail.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

function actionColor(action?: string | null) {
  if (!action) return { bg: "rgba(107,114,128,0.15)", color: "var(--muted)" };
  const a = action.toLowerCase();
  if (a.includes("buy") || a.includes("add") || a.includes("increase"))
    return { bg: "rgba(74,222,128,0.12)", color: "var(--tone-good)" };
  if (a.includes("sell") || a.includes("reduce") || a.includes("trim"))
    return { bg: "rgba(248,113,113,0.12)", color: "var(--tone-bad)" };
  return { bg: "rgba(251,191,36,0.12)", color: "var(--tone-warn)" };
}

function friendlyAccountName(id: string): string {
  if (id === "primary") return "CSV";
  if (id.startsWith("PLAID_")) return `Plaid · ${id.slice(-4)}`;
  if (id.startsWith("IBKR_")) return `IBKR · ${id.slice(-4)}`;
  if (id.startsWith("SCHWAB_")) return `Schwab · ${id.slice(-4)}`;
  return id.length > 12 ? `${id.slice(0, 8)}…` : id;
}

/* ── Section wrapper (matches StockResearchCard pattern) ── */

const sectionStyle: React.CSSProperties = {
  background: "var(--card)",
  border: "1px solid var(--border)",
  borderRadius: 14,
  padding: "22px 24px",
  marginBottom: 14,
};

const labelStyle: React.CSSProperties = {
  fontSize: "0.7rem",
  letterSpacing: "0.12em",
  textTransform: "uppercase",
  color: "var(--muted)",
  fontWeight: 600,
  marginBottom: 14,
};

const subLabelStyle: React.CSSProperties = {
  fontSize: "0.78rem",
  color: "rgba(107,114,128,0.7)",
  fontWeight: 400,
  marginTop: 2,
  letterSpacing: "0.02em",
  textTransform: "none",
};

/* ── Component ── */

export function PortfolioSummaryCard() {
  const { setArtifact } = useChat();
  const { fmtD, fmtDS, fmtDT } = useFormat();
  const [metrics, setMetrics] = useState<PortfolioMetricsResponse | null>(null);
  const [holdings, setHoldings] = useState<EnrichedHolding[]>([]);
  const [health, setHealth] = useState<PortfolioHealth | null>(null);
  const [rebalance, setRebalance] = useState<RebalancePlan | null>(null);
  const [factors, setFactors] = useState<FactorExposureResponse | null>(null);
  const [perf, setPerf] = useState<PortfolioPerfResponse | null>(null);
  const [xray, setXray] = useState<PortfolioXrayResponse | null>(null);
  const [riskAnalytics, setRiskAnalytics] = useState<PortfolioRiskAnalyticsResponse | null>(null);
  const [covSlots, setCovSlots] = useState<{ slots_used: number; slots_max: number; plan_tier: string } | null>(null);
  const [covToast, setCovToast] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);
  const [retryCount, setRetryCount] = useState(0);
  const [showAdvanced, setShowAdvanced] = useState(false);

  // Account selector
  const [accounts, setAccounts] = useState<string[]>([]);
  const [selectedAccount, setSelectedAccount] = useState<string | null>(null); // null = All
  const [accountLoading, setAccountLoading] = useState(false);

  // Chart controls
  const [perfWindow, setPerfWindow] = useState("year");
  const [selectedBenchmarks, setSelectedBenchmarks] = useState<string[]>(["SPY"]);
  const [returnType, setReturnType] = useState<"twr" | "mwr">("twr");
  const [perfLoading, setPerfLoading] = useState(false);

  // Fetch all portfolio data (optionally scoped to an account)
  const fetchPortfolioData = useCallback((accountId: string | null, opts?: { initial?: boolean }) => {
    if (!opts?.initial) setAccountLoading(true);
    const aid = accountId ?? undefined;
    const timeout = new Promise<never>((_, reject) => setTimeout(() => reject(new Error("timeout")), 15000));
    Promise.race([
      Promise.allSettled([
        portfolioMetrics(undefined, aid),
        portfolioEnrichedHoldings(aid),
        portfolioHealthCheck(aid),
        portfolioRebalancePlan(aid),
        portfolioFactorExposure(aid),
        portfolioPerformance("year", aid, null, ["SPY"]),
        portfolioXray(aid),
        portfolioRiskAnalytics(aid || undefined),
        coverageSummary(),
        ...(opts?.initial ? [portfolioAccounts()] : []),
      ]).then((results) => {
        const [m, h, hc, rb, fe, pf, xr, ra, cs, ...rest] = results;
        setMetrics(m.status === "fulfilled" ? m.value : null);
        setHoldings(
          h.status === "fulfilled"
            ? Array.isArray(h.value) ? h.value : (h.value as any)?.holdings || []
            : []
        );
        setHealth(hc.status === "fulfilled" ? hc.value : null);
        setRebalance(rb.status === "fulfilled" ? rb.value : null);
        setFactors(fe.status === "fulfilled" ? fe.value : null);
        setPerf(pf.status === "fulfilled" ? pf.value : null);
        setXray(xr.status === "fulfilled" ? xr.value : null);
        setRiskAnalytics(ra.status === "fulfilled" ? ra.value : null);
        if (cs.status === "fulfilled" && (cs.value as any)?.ok) {
          const v = cs.value as any;
          setCovSlots({ slots_used: v.slots_used, slots_max: v.slots_max, plan_tier: v.plan_tier });
        }
        if (opts?.initial && rest[0]?.status === "fulfilled") {
          const rawAccts = (rest[0].value as any)?.accounts || [];
          setAccounts(rawAccts.map((a: any) => typeof a === "string" ? a : a.account_id).filter(Boolean));
        }
        setLoadError(false);
        setLoading(false);
        setAccountLoading(false);
      }),
      timeout,
    ]).catch(() => {
      setRetryCount((prev) => {
        if (prev === 0) {
          setTimeout(() => fetchPortfolioData(accountId, opts), 3000);
          return 1;
        }
        setLoading(false);
        setAccountLoading(false);
        setLoadError(true);
        return prev;
      });
    });
  }, []);

  useEffect(() => {
    fetchPortfolioData(null, { initial: true });
  }, [fetchPortfolioData]);

  const handleAccountChange = useCallback((acct: string | null) => {
    setSelectedAccount(acct);
    setPerfWindow("year");
    fetchPortfolioData(acct);
  }, [fetchPortfolioData]);

  // Re-fetch performance when window or benchmarks change
  const refetchPerf = useCallback((w: string, bm: string[]) => {
    setPerfLoading(true);
    portfolioPerformance(w, selectedAccount ?? undefined, null, bm)
      .then((res) => setPerf(res))
      .catch(() => {})
      .finally(() => setPerfLoading(false));
  }, [selectedAccount]);

  const handleWindowChange = useCallback((w: string) => {
    setPerfWindow(w);
    refetchPerf(w, selectedBenchmarks);
  }, [selectedBenchmarks, refetchPerf]);

  // Coverage toggle handler
  const handleCoverageToggle = useCallback(async (symbol: string, currentTier?: string | null) => {
    setCovToast(null);
    try {
      if (currentTier === "active_coverage") {
        // Remove from active coverage → demote to watching
        await removeCoverage(symbol);
        setHoldings((prev) => prev.map((h) => h.symbol === symbol ? { ...h, coverage_tier: null } : h));
      } else {
        // Add to active coverage
        const res = await addCoverage(symbol, "active_coverage");
        if (!res.ok) {
          // Enhanced error for free users
          const err = res.error || "Could not add to deep coverage";
          if (err.toLowerCase().includes("starter") || (covSlots && covSlots.slots_max === 0)) {
            setCovToast("Deep coverage requires an Pro plan. Start a free trial to unlock.");
          } else {
            setCovToast(err);
          }
          setTimeout(() => setCovToast(null), 5000);
          return;
        }
        setHoldings((prev) => prev.map((h) => h.symbol === symbol ? { ...h, coverage_tier: "active_coverage" as const } : h));
        if (res.slots_used != null && res.slots_max != null) {
          setCovSlots((prev) => prev ? { ...prev, slots_used: res.slots_used!, slots_max: res.slots_max! } : prev);
        }
      }
      // Re-fetch coverage summary to sync slot count
      const cs = await coverageSummary();
      if (cs?.ok) {
        setCovSlots({ slots_used: cs.slots_used, slots_max: cs.slots_max, plan_tier: cs.plan_tier });
      }
    } catch (e: any) {
      setCovToast(e.message || "Coverage update failed");
      setTimeout(() => setCovToast(null), 4000);
    }
  }, [covSlots]);

  const handleBenchmarkToggle = useCallback((bm: string) => {
    setSelectedBenchmarks((prev) => {
      const next = prev.includes(bm) ? prev.filter((b) => b !== bm) : [...prev, bm];
      refetchPerf(perfWindow, next);
      return next;
    });
  }, [perfWindow, refetchPerf]);

  if (loading) {
    return (
      <div style={{ padding: 40, textAlign: "center", color: "var(--muted)" }}>
        <div style={{ fontSize: "1rem", marginBottom: 8 }}>Analyzing your portfolio...</div>
        <div style={{ fontSize: "0.82rem" }}>Fetching holdings, signals, and recommendations</div>
      </div>
    );
  }

  if (loadError) {
    return (
      <div style={{ padding: 40, textAlign: "center", color: "var(--muted)" }}>
        <div style={{ fontSize: "1.1rem", fontWeight: 600, marginBottom: 8, color: "var(--tone-warn)" }}>Unable to load portfolio data</div>
        <div style={{ fontSize: "0.85rem", marginBottom: 16 }}>The server took too long to respond. This usually resolves itself.</div>
        <button
          onClick={() => { setLoadError(false); setLoading(true); setRetryCount(0); fetchPortfolioData(selectedAccount, { initial: true }); }}
          style={{ padding: "8px 20px", borderRadius: 8, background: "var(--accent)", color: "#fff", border: "none", cursor: "pointer", fontSize: "0.85rem", fontWeight: 600 }}
        >
          Retry
        </button>
      </div>
    );
  }

  if (!metrics) {
    return (
      <div style={{ padding: 40, textAlign: "center", color: "var(--muted)" }}>
        <div style={{ fontSize: "1.1rem", fontWeight: 600, marginBottom: 8 }}>No portfolio found</div>
        <div style={{ fontSize: "0.88rem" }}>Upload a CSV or connect your brokerage to get started.</div>
      </div>
    );
  }

  const sortedHoldings = [...holdings].sort((a, b) => (b.mkt_value || 0) - (a.mkt_value || 0));
  const flaggedHoldings = holdings.filter((h) => h.forensic_flag);
  const topTrades = (rebalance?.trades || []).slice(0, 5);
  const perfMetrics = perf?.metrics;

  // Coverage: free user detection
  const isFreeUser = covSlots != null && covSlots.slots_max === 0;
  const showDcColumn = true; // Always show — Starter sees lock icons as upgrade nudge
  const gridCols = "64px 1fr 70px 64px 64px 30px";

  // Factor tilts
  const tilts = factors?.tilts_json || {};
  const factorNames: Record<string, string> = {
    beta: "Beta", size: "Size", value: "Value",
    momentum: "Momentum", quality: "Quality", risk: "Risk",
  };

  return (
    <div style={{ opacity: accountLoading ? 0.6 : 1, transition: "opacity 0.2s", pointerEvents: accountLoading ? "none" : "auto" }}>
      {/* ── 1. Portfolio Header ── */}
      <div style={sectionStyle}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
          <div style={labelStyle}>Portfolio Overview</div>
          {selectedAccount && (
            <div style={{ fontSize: "0.68rem", color: "var(--accent, #6b9bd2)", fontWeight: 600 }}>
              {friendlyAccountName(selectedAccount)}
            </div>
          )}
        </div>

        {/* Account selector — only show when multiple accounts exist */}
        {accounts.length > 1 && (
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 14 }}>
            <button
              onClick={() => handleAccountChange(null)}
              style={{
                padding: "4px 12px", borderRadius: 20, fontSize: "0.72rem", fontWeight: 600,
                border: selectedAccount === null ? "1.5px solid var(--accent, #6b9bd2)" : "1px solid var(--border)",
                background: selectedAccount === null ? "rgba(107,155,210,0.12)" : "transparent",
                color: selectedAccount === null ? "var(--accent, #6b9bd2)" : "var(--muted)",
                cursor: "pointer", transition: "all 0.15s",
              }}
            >All</button>
            {accounts.map((acct) => (
              <button
                key={acct}
                onClick={() => handleAccountChange(acct)}
                style={{
                  padding: "4px 12px", borderRadius: 20, fontSize: "0.72rem", fontWeight: 600,
                  border: selectedAccount === acct ? "1.5px solid var(--accent, #6b9bd2)" : "1px solid var(--border)",
                  background: selectedAccount === acct ? "rgba(107,155,210,0.12)" : "transparent",
                  color: selectedAccount === acct ? "var(--accent, #6b9bd2)" : "var(--muted)",
                  cursor: "pointer", transition: "all 0.15s",
                }}
              >{friendlyAccountName(acct)}</button>
            ))}
          </div>
        )}

        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 16 }}>
          <div>
            <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 4 }}>Total Value</div>
            <div style={{ fontSize: "1.5rem", fontWeight: 700, color: "var(--text)" }}>{fmtDollars(metrics.total_value)}</div>
          </div>
          <div>
            <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 4 }}>Total P&L</div>
            <div style={{ fontSize: "1.5rem", fontWeight: 700, color: pnlColor(metrics.total_pnl) }}>{fmtDollars(metrics.total_pnl)}</div>
          </div>
          <div>
            <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 4 }}>Return</div>
            <div style={{ fontSize: "1.5rem", fontWeight: 700, color: pnlColor(metrics.total_pnl_pct) }}>{fmtPct(metrics.total_pnl_pct)}</div>
          </div>
        </div>
        {metrics.cost_basis_complete === false && (
          <div style={{ marginTop: 12, fontSize: "0.78rem", color: "var(--tone-warn)", display: "flex", alignItems: "center", gap: 6 }}>
            <span>⚠</span>
            <span>Cost basis incomplete — {metrics.cost_basis_positions_known}/{metrics.cost_basis_positions_total} positions have cost data</span>
          </div>
        )}
      </div>

      {/* ── Key Facts (Summary View) ── */}
      <div style={sectionStyle}>
        <div style={labelStyle}>Key Facts</div>
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          {/* Position count + accounts */}
          <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.82rem" }}>
            <span style={{ color: "var(--muted)" }}>Positions</span>
            <span style={{ fontWeight: 600, color: "var(--text)" }}>
              {sortedHoldings.length}{accounts.length > 1 ? ` across ${accounts.length} accounts` : ""}
            </span>
          </div>
          {/* Top holding */}
          {sortedHoldings.length > 0 && sortedHoldings[0].current_weight != null && (
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.82rem" }}>
              <span style={{ color: "var(--muted)" }}>Top Holding</span>
              <span style={{ fontWeight: 600, color: "var(--text)" }}>
                {sortedHoldings[0].symbol} ({sortedHoldings[0].current_weight.toFixed(1)}%)
              </span>
            </div>
          )}
          {/* Biggest sector tilt */}
          {xray?.xray?.sector_weights && xray.xray.sector_weights.length > 0 && (() => {
            const topSector = [...xray.xray.sector_weights].sort((a, b) => b.weight - a.weight)[0];
            return (
              <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.82rem" }}>
                <span style={{ color: "var(--muted)" }}>Biggest Sector</span>
                <span style={{ fontWeight: 600, color: topSector.weight > 40 ? "var(--tone-warn)" : "var(--text)" }}>
                  {topSector.sector} ({topSector.weight.toFixed(0)}%)
                </span>
              </div>
            );
          })()}
          {/* Concentration (HHI) — Phase 7.35 single source of truth */}
          {xray?.xray?.concentration && (() => {
            const hhi = xray.xray.concentration.hhi;
            const band = concentrationLabel(hhi);
            const labelTitle = band.label === "—" ? "—"
              : band.label.charAt(0).toUpperCase() + band.label.slice(1);
            const color = band.tone === "red" ? "var(--tone-bad)"
              : band.tone === "amber" ? "var(--tone-warn)"
              : "var(--text)";
            return (
              <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.82rem" }}>
                <span style={{ color: "var(--muted)" }}>Concentration<Jargon term="hhi" iconOnly /></span>
                <span style={{ fontWeight: 600, color }}>
                  {labelTitle} (HHI {hhi})
                </span>
              </div>
            );
          })()}
          {/* Dividend yield */}
          {xray?.xray?.income?.div_yield != null && xray.xray.income.div_yield > 0 && (
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.82rem" }}>
              <span style={{ color: "var(--muted)" }}>Dividend Yield</span>
              <span style={{ fontWeight: 600, color: "var(--text)" }}>
                {xray.xray.income.div_yield.toFixed(1)}%
              </span>
            </div>
          )}
        </div>
      </div>

      {/* ── Risk Flags (Summary View — max 3) ── */}
      {xray?.xray?.risk_flags && xray.xray.risk_flags.length > 0 && (() => {
        const flags = xray.xray.risk_flags.slice(0, 3);
        const flagBgMap: Record<string, string> = {
          red: "rgba(248,113,113,0.10)", yellow: "rgba(251,191,36,0.10)", green: "rgba(74,222,128,0.10)",
        };
        const flagColorMap: Record<string, string> = {
          red: "var(--tone-bad)", yellow: "var(--tone-warn)", green: "var(--tone-good)",
        };
        return (
          <div style={sectionStyle}>
            <div style={labelStyle}>Key Insights</div>
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {flags.map((f, i) => (
                <div key={i} style={{
                  display: "flex", alignItems: "flex-start", gap: 8,
                  padding: "8px 12px", borderRadius: 8,
                  background: flagBgMap[f.level] || flagBgMap.yellow,
                  fontSize: "0.82rem", lineHeight: 1.4,
                }}>
                  <span style={{ color: flagColorMap[f.level], flexShrink: 0, fontSize: "0.7rem", marginTop: 2 }}>{"\u25cf"}</span>
                  <span style={{ color: "var(--text)" }}>{f.message}</span>
                </div>
              ))}
              {xray.xray.risk_flags.length > 3 && (
                <div style={{ fontSize: "0.75rem", color: "var(--muted)", paddingLeft: 4 }}>
                  +{xray.xray.risk_flags.length - 3} more — expand Advanced Details to see all
                </div>
              )}
            </div>
          </div>
        );
      })()}

      {/* ── CTA Buttons (Summary View) ── */}
      <div style={{ display: "flex", gap: 10, marginBottom: 14 }}>
        <button
          onClick={() => setArtifact({ type: "portfolio_review" })}
          style={{
            flex: 1, padding: "10px 16px", borderRadius: 10, fontSize: "0.82rem", fontWeight: 600,
            background: "rgba(91,143,185,0.12)", border: "1px solid rgba(91,143,185,0.25)",
            color: "var(--accent, #6b9bd2)", cursor: "pointer", transition: "all 0.15s",
          }}
          onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.background = "rgba(91,143,185,0.20)"; }}
          onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.background = "rgba(91,143,185,0.12)"; }}
        >
          Review Portfolio
        </button>
        <button
          onClick={() => setArtifact({ type: "contribution" })}
          style={{
            flex: 1, padding: "10px 16px", borderRadius: 10, fontSize: "0.82rem", fontWeight: 600,
            background: "rgba(91,143,185,0.12)", border: "1px solid rgba(91,143,185,0.25)",
            color: "var(--accent, #6b9bd2)", cursor: "pointer", transition: "all 0.15s",
          }}
          onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.background = "rgba(91,143,185,0.20)"; }}
          onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.background = "rgba(91,143,185,0.12)"; }}
        >
          Where to invest?
        </button>
      </div>

      {/* ── Advanced Details Toggle ── */}
      <button
        onClick={() => setShowAdvanced((v) => !v)}
        style={{
          width: "100%", padding: "10px 0", marginBottom: 14, borderRadius: 10,
          fontSize: "0.78rem", fontWeight: 600, letterSpacing: "0.04em",
          background: "transparent", border: "1px solid var(--border)",
          color: "var(--accent, #6b9bd2)", cursor: "pointer", transition: "all 0.15s",
          display: "flex", alignItems: "center", justifyContent: "center", gap: 6,
        }}
        onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.borderColor = "var(--accent, #6b9bd2)"; }}
        onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.borderColor = "var(--border)"; }}
      >
        <span>{showAdvanced ? "Hide" : "Show"} Advanced Details</span>
        <span style={{ fontSize: "0.68rem", transition: "transform 0.2s", transform: showAdvanced ? "rotate(180deg)" : "rotate(0deg)" }}>
          {"\u25bc"}
        </span>
      </button>

      {showAdvanced && (<>
      {/* ── Risk Analytics ── */}
      {riskAnalytics?.available && (
        <div style={sectionStyle}>
          <div style={labelStyle}>Risk Analytics</div>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 12, marginTop: 10 }}>
            {riskAnalytics.portfolio_var_95 != null && (
              <div style={{ padding: "12px 14px", background: "rgba(248,113,113,0.06)", border: "1px solid rgba(248,113,113,0.15)", borderRadius: 10 }}>
                <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginBottom: 4 }}>1-Day VaR (95%)</div>
                <div style={{ fontSize: "1.4rem", fontWeight: 700, color: "var(--tone-bad)" }}>
                  {(riskAnalytics.portfolio_var_95 * 100).toFixed(2)}%
                </div>
                <div style={{ fontSize: "0.7rem", color: "var(--muted)", marginTop: 2 }}>Max likely daily loss</div>
              </div>
            )}
            {riskAnalytics.portfolio_cvar_95 != null && (
              <div style={{ padding: "12px 14px", background: "rgba(248,113,113,0.06)", border: "1px solid rgba(248,113,113,0.15)", borderRadius: 10 }}>
                <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginBottom: 4 }}>CVaR (95%)</div>
                <div style={{ fontSize: "1.4rem", fontWeight: 700, color: "var(--tone-bad)" }}>
                  {(riskAnalytics.portfolio_cvar_95 * 100).toFixed(2)}%
                </div>
                <div style={{ fontSize: "0.7rem", color: "var(--muted)", marginTop: 2 }}>Avg loss on bad days</div>
              </div>
            )}
            {riskAnalytics.diversification_ratio != null && (
              <div style={{ padding: "12px 14px", background: riskAnalytics.diversification_ratio >= 1.2 ? "rgba(74,222,128,0.06)" : "rgba(248,113,113,0.06)", border: `1px solid ${riskAnalytics.diversification_ratio >= 1.2 ? "rgba(74,222,128,0.15)" : "rgba(248,113,113,0.15)"}`, borderRadius: 10 }}>
                <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginBottom: 4 }}>Diversification</div>
                <div style={{ fontSize: "1.4rem", fontWeight: 700, color: riskAnalytics.diversification_ratio >= 1.2 ? "var(--tone-good)" : "var(--tone-warn)" }}>
                  {riskAnalytics.diversification_ratio.toFixed(2)}x
                </div>
                <div style={{ fontSize: "0.7rem", color: "var(--muted)", marginTop: 2 }}>{riskAnalytics.diversification_ratio >= 1.2 ? "Well diversified" : "Could diversify more"}</div>
              </div>
            )}
          </div>
          {riskAnalytics.max_correlated_pair && (
            <div style={{ marginTop: 10, fontSize: "0.78rem", color: "var(--muted)", padding: "8px 12px", background: "rgba(255,255,255,0.03)", borderRadius: 8 }}>
              Most correlated: <strong style={{ color: "var(--text)" }}>{riskAnalytics.max_correlated_pair.pair[0]}</strong> and <strong style={{ color: "var(--text)" }}>{riskAnalytics.max_correlated_pair.pair[1]}</strong> ({(riskAnalytics.max_correlated_pair.correlation * 100).toFixed(0)}% correlation)
            </div>
          )}
        </div>
      )}

      {/* ── 2. Portfolio Health ── */}
      {health && (
        <div style={sectionStyle}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
            <div style={labelStyle}>Portfolio Health</div>
            {isFreeUser && (
              <a href="/pricing" style={{
                fontSize: "0.68rem", color: "var(--accent, #6b9bd2)", textDecoration: "none",
                fontWeight: 600, letterSpacing: "0.04em",
              }}>
                Upgrade for deep analysis →
              </a>
            )}
          </div>
          {/* Alignment bar */}
          {health.alignment_pct != null && (
            <div style={{ marginBottom: 16 }}>
              <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.82rem", marginBottom: 6 }}>
                <span style={{ color: "var(--muted)" }}>Analyst Alignment</span>
                <span style={{ color: "var(--text)", fontWeight: 700 }}>{health.alignment_pct.toFixed(0)}%</span>
              </div>
              <div style={{ background: "rgba(255,255,255,0.08)", borderRadius: 6, height: 8, overflow: "hidden" }}>
                <div style={{
                  width: `${Math.min(health.alignment_pct, 100)}%`,
                  background: health.alignment_pct >= 70 ? "var(--tone-good)" : health.alignment_pct >= 40 ? "var(--tone-warn)" : "var(--tone-bad)",
                  height: "100%", borderRadius: 6, transition: "width 0.6s ease",
                }} />
              </div>
            </div>
          )}
          {/* Stat row */}
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr 1fr", gap: 12 }}>
            <div style={{ textAlign: "center" }}>
              <div style={{ fontSize: "1.3rem", fontWeight: 700, color: "var(--tone-good)" }}>{health.aligned_count ?? 0}</div>
              <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 2 }}>Aligned</div>
            </div>
            <div style={{ textAlign: "center" }}>
              <div style={{ fontSize: "1.3rem", fontWeight: 700, color: "var(--tone-warn)" }}>{health.misaligned_count ?? 0}</div>
              <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 2 }}>Misaligned</div>
            </div>
            <div style={{ textAlign: "center" }}
              title={isFreeUser
                ? "Upgrade to Pro plan to unlock deep coverage slots — daily thesis updates, forward models, earnings analysis, and catalyst tracking"
                : "Holdings in deep coverage get daily thesis updates, forward models, earnings analysis, and catalyst tracking"
              }
            >
              <div style={{ fontSize: "1.3rem", fontWeight: 700, color: "var(--accent, #6b9bd2)" }}>
                {covSlots ? `${covSlots.slots_used}/${covSlots.slots_max}` : (health.uncovered_count ?? 0)}
              </div>
              <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 2 }}>
                {covSlots ? "Deep Coverage" : "Uncovered"}
              </div>
            </div>
            <div style={{ textAlign: "center" }}>
              <div style={{ fontSize: "1.3rem", fontWeight: 700, color: (health.forensic_flags ?? 0) > 0 ? "var(--tone-bad)" : "var(--muted)" }}>
                {health.forensic_flags ?? 0}
              </div>
              <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 2 }}>Flags</div>
            </div>
          </div>
        </div>
      )}

      {/* ── 2b. Portfolio X-Ray ── */}
      {xray?.xray && (() => {
        const x = xray.xray;
        const flagBg: Record<string, string> = {
          red: "rgba(248,113,113,0.10)",
          yellow: "rgba(251,191,36,0.10)",
          green: "rgba(74,222,128,0.10)",
        };
        const flagColor: Record<string, string> = {
          red: "var(--tone-bad)",
          yellow: "var(--tone-warn)",
          green: "var(--tone-good)",
        };
        const flagDot: Record<string, string> = {
          red: "\u25cf",
          yellow: "\u25cf",
          green: "\u25cf",
        };

        return (
          <>
            {/* Risk Flags */}
            {x.risk_flags.length > 0 && (
              <div style={sectionStyle}>
                <div style={labelStyle}>Key Insights</div>
                <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  {x.risk_flags.map((f, i) => (
                    <div key={i} style={{
                      display: "flex", alignItems: "flex-start", gap: 8,
                      padding: "8px 12px", borderRadius: 8,
                      background: flagBg[f.level] || flagBg.yellow,
                      fontSize: "0.82rem", lineHeight: 1.4,
                    }}>
                      <span style={{ color: flagColor[f.level], flexShrink: 0, fontSize: "0.7rem", marginTop: 2 }}>{flagDot[f.level]}</span>
                      <span style={{ color: "var(--text)" }}>{f.message}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Asset Class Breakdown — always first in X-ray */}
            {x.asset_class_weights && x.asset_class_weights.length > 0 && (() => {
              const acColors: Record<string, string> = {
                "Equities": "var(--accent, #1A8FD4)",
                "Fixed Income": "#6bcb77",
                "Cash": "#a0a0a0",
                "Alternatives": "#d4a853",
              };
              const equityPct = x.asset_class_weights?.find(a => a.asset_class === "Equities")?.weight_pct ?? 0;
              const bondPct = x.asset_class_weights?.find(a => a.asset_class === "Fixed Income")?.weight_pct ?? 0;
              return (
                <div style={sectionStyle}>
                  <div style={labelStyle}>Asset Allocation</div>
                  {/* Stacked bar */}
                  <div style={{ display: "flex", height: 24, borderRadius: 6, overflow: "hidden", marginBottom: 12 }}>
                    {x.asset_class_weights!.map((ac) => (
                      <div
                        key={ac.asset_class}
                        title={`${ac.asset_class}: ${ac.weight_pct.toFixed(1)}%`}
                        style={{
                          width: `${ac.weight_pct}%`,
                          background: acColors[ac.asset_class] || "var(--muted)",
                          minWidth: ac.weight_pct > 0 ? 2 : 0,
                          transition: "width 0.4s ease",
                        }}
                      />
                    ))}
                  </div>
                  {/* Legend */}
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 12 }}>
                    {x.asset_class_weights!.map((ac) => (
                      <div key={ac.asset_class} style={{ display: "flex", alignItems: "center", gap: 6 }}>
                        <div style={{ width: 10, height: 10, borderRadius: 3, background: acColors[ac.asset_class] || "var(--muted)" }} />
                        <span style={{ fontSize: "0.78rem", color: "var(--muted)" }}>{ac.asset_class}</span>
                        <span style={{ fontSize: "0.82rem", fontWeight: 600, color: "var(--text)" }}>{ac.weight_pct.toFixed(0)}%</span>
                      </div>
                    ))}
                  </div>
                  {/* Warning if 100% equities */}
                  {x.asset_class_weights!.length === 1 && x.asset_class_weights![0].asset_class === "Equities" && (
                    <div style={{ marginTop: 10, fontSize: "0.75rem", color: "var(--tone-warn)", background: "rgba(251,191,36,0.06)", padding: "6px 10px", borderRadius: 6 }}>
                      100% equities — no fixed income or cash buffer. Consider bonds for stability.
                    </div>
                  )}
                  {/* Tip if heavy bonds */}
                  {bondPct > 50 && equityPct < 30 && (
                    <div style={{ marginTop: 10, fontSize: "0.75rem", color: "var(--accent)", background: "rgba(91,143,185,0.06)", padding: "6px 10px", borderRadius: 6 }}>
                      {bondPct.toFixed(0)}% fixed income — conservative allocation. If your horizon is 10+ years, consider more equities for growth.
                    </div>
                  )}
                </div>
              );
            })()}

            {/* Sector Breakdown — only show if equities > 30% */}
            {(() => {
              const eqPct = x.asset_class_weights?.find(a => a.asset_class === "Equities")?.weight_pct ?? 100;
              return eqPct > 30 ? (
                <div style={sectionStyle}>
                  <div style={labelStyle}>Sector Breakdown</div>
                  <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                    {x.sector_weights.filter(s => s.weight > 0.5).map((s) => (
                      <div key={s.sector} style={{ display: "flex", alignItems: "center", gap: 10 }}>
                        <div style={{ width: 110, fontSize: "0.78rem", color: "var(--muted)", flexShrink: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                          {s.sector}
                        </div>
                        <div style={{ flex: 1, height: 8, background: "rgba(255,255,255,0.06)", borderRadius: 4, overflow: "hidden" }}>
                          <div style={{
                            width: `${Math.min(s.weight, 100)}%`,
                            height: "100%", borderRadius: 4,
                            background: s.weight > 40 ? "var(--tone-bad)" : s.weight > 25 ? "var(--tone-warn)" : "var(--accent)",
                            transition: "width 0.4s ease",
                          }} />
                        </div>
                        <div style={{ width: 42, textAlign: "right", fontSize: "0.78rem", fontWeight: 600, color: s.weight > 40 ? "var(--tone-bad)" : s.weight > 25 ? "var(--tone-warn)" : "var(--text)" }}>
                          {s.weight.toFixed(0)}%
                        </div>
                      </div>
                    ))}
                  </div>
                  {x.missing_sectors.length > 0 && (
                    <div style={{ marginTop: 10, fontSize: "0.75rem", color: "var(--muted)" }}>
                      Missing: {x.missing_sectors.join(", ")}
                    </div>
                  )}
                </div>
              ) : null;
            })()}

            {/* Geography Breakdown */}
            {x.geography_weights && x.geography_weights.length > 0 && (
              <div style={sectionStyle}>
                <div style={labelStyle}>Geography</div>
                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  {x.geography_weights.filter(g => g.weight_pct > 0.5).map((g) => (
                    <div key={g.country} style={{ display: "flex", alignItems: "center", gap: 10 }}>
                      <div style={{ width: 110, fontSize: "0.78rem", color: "var(--muted)", flexShrink: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                        {g.country === "Unknown" ? "Unclassified" : g.country}
                      </div>
                      <div style={{ flex: 1, height: 8, background: "rgba(255,255,255,0.06)", borderRadius: 4, overflow: "hidden" }}>
                        <div style={{
                          width: `${Math.min(g.weight_pct, 100)}%`,
                          height: "100%", borderRadius: 4,
                          background: g.weight_pct > 95 ? "var(--tone-warn)" : "var(--accent)",
                          transition: "width 0.4s ease",
                        }} />
                      </div>
                      <div style={{ width: 42, textAlign: "right", fontSize: "0.78rem", fontWeight: 600, color: g.weight_pct > 95 ? "var(--tone-warn)" : "var(--text)" }}>
                        {g.weight_pct.toFixed(0)}%
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Theme Exposure — only show if equities > 30% */}
            {x.theme_weights && x.theme_weights.length > 0 && (x.asset_class_weights?.find(a => a.asset_class === "Equities")?.weight_pct ?? 100) > 30 && (
              <div style={sectionStyle}>
                <div style={labelStyle}>Theme Exposure</div>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                  {x.theme_weights.map((t) => (
                    <div key={t.theme} style={{
                      padding: "6px 12px",
                      borderRadius: 8,
                      background: "rgba(255,255,255,0.04)",
                      border: "1px solid rgba(255,255,255,0.08)",
                      fontSize: "0.78rem",
                    }}>
                      <span style={{ color: "var(--text)", fontWeight: 600 }}>{t.theme}</span>
                      <span style={{ color: "var(--muted)", marginLeft: 6 }}>{t.weight_pct.toFixed(0)}%</span>
                      <div style={{ fontSize: "0.7rem", color: "var(--muted)", marginTop: 2 }}>
                        {t.top_holdings.slice(0, 3).join(", ")}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Concentration + Market Cap + Valuation grid */}
            <div style={sectionStyle}>
              <div style={labelStyle}>Portfolio Profile</div>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}>
                {/* Concentration */}
                <div>
                  <div style={{ fontSize: "0.7rem", color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 8 }}>Concentration<Jargon term="hhi" iconOnly /></div>
                  <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                    <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.8rem" }}>
                      <span style={{ color: "var(--muted)" }}>HHI</span>
                      {(() => {
                        // Phase 7.35 — single source of truth.
                        const _band = concentrationLabel(x.concentration.hhi);
                        const _labelTitle = _band.label === "—" ? "—"
                          : _band.label.charAt(0).toUpperCase() + _band.label.slice(1);
                        const _color = _band.tone === "red" ? "var(--tone-bad)"
                          : _band.tone === "amber" ? "var(--tone-warn)"
                          : "var(--text)";
                        return (
                          <span style={{ fontWeight: 600, color: _color }}>
                            {x.concentration.hhi} <span style={{ fontSize: "0.68rem", fontWeight: 400, color: "var(--muted)" }}>{_labelTitle}</span>
                          </span>
                        );
                      })()}
                    </div>
                    <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.8rem" }}>
                      <span style={{ color: "var(--muted)" }}>Top 5</span>
                      <span style={{ fontWeight: 600, color: x.concentration.top_5_weight > 70 ? "var(--tone-bad)" : "var(--text)" }}>{x.concentration.top_5_weight}%</span>
                    </div>
                    <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.8rem" }}>
                      <span style={{ color: "var(--muted)" }}>Largest</span>
                      <span style={{ fontWeight: 600, color: x.concentration.max_single.weight > 20 ? "var(--tone-bad)" : "var(--text)" }}>{x.concentration.max_single.symbol} {x.concentration.max_single.weight}%</span>
                    </div>
                  </div>
                </div>

                {/* Market Cap */}
                <div>
                  <div style={{ fontSize: "0.7rem", color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 8 }}>Market Cap</div>
                  <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                    {(["mega", "large", "mid", "small"] as const).map((bucket) => {
                      const v = x.market_cap_distribution[bucket];
                      const labels = { mega: "Mega (>200B)", large: "Large", mid: "Mid", small: "Small" };
                      if (v < 0.5) return null;
                      return (
                        <div key={bucket} style={{ display: "flex", justifyContent: "space-between", fontSize: "0.8rem" }}>
                          <span style={{ color: "var(--muted)" }}>{labels[bucket]}</span>
                          <span style={{ fontWeight: 600, color: "var(--text)" }}>{v.toFixed(0)}%</span>
                        </div>
                      );
                    })}
                  </div>
                </div>

                {/* Valuation vs Market */}
                <div>
                  <div style={{ fontSize: "0.7rem", color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 8 }}>Valuation</div>
                  <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                    {[
                      { label: "P/E", val: x.valuation.pe, bench: x.benchmarks.pe_fwd },
                      { label: "EV/EBITDA", val: x.valuation.ev_ebitda, bench: x.benchmarks.ev_ebitda },
                      { label: "P/S", val: x.valuation.ps, bench: x.benchmarks.ps_fwd },
                    ].map((m) => m.val != null ? (
                      <div key={m.label} style={{ display: "flex", justifyContent: "space-between", fontSize: "0.8rem" }}>
                        <span style={{ color: "var(--muted)" }}>{m.label}</span>
                        <span>
                          <span style={{ fontWeight: 600, color: m.val > m.bench * 1.5 ? "var(--tone-warn)" : "var(--text)" }}>{m.val.toFixed(1)}x</span>
                          <span style={{ fontSize: "0.68rem", color: "var(--muted)", marginLeft: 4 }}>vs {m.bench.toFixed(1)}x</span>
                        </span>
                      </div>
                    ) : null)}
                  </div>
                </div>

                {/* Quality & Income */}
                <div>
                  <div style={{ fontSize: "0.7rem", color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 8 }}>Quality & Income<InfoTooltip text="Composite score combining ROE, EBITDA margin, and cash conversion. Scale 0-100. Source: SEC EDGAR fundamentals." /></div>
                  <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                    {x.quality.roe != null && (
                      <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.8rem" }}>
                        <span style={{ color: "var(--muted)" }}>ROE</span>
                        <span>
                          <span style={{ fontWeight: 600, color: x.quality.roe > x.benchmarks.roe ? "var(--tone-good)" : "var(--text)" }}>{x.quality.roe.toFixed(0)}%</span>
                          <span style={{ fontSize: "0.68rem", color: "var(--muted)", marginLeft: 4 }}>vs {x.benchmarks.roe}%</span>
                        </span>
                      </div>
                    )}
                    {x.quality.ebitda_margin != null && (
                      <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.8rem" }}>
                        <span style={{ color: "var(--muted)" }}>Margin</span>
                        <span>
                          <span style={{ fontWeight: 600, color: "var(--text)" }}>{x.quality.ebitda_margin.toFixed(0)}%</span>
                          <span style={{ fontSize: "0.68rem", color: "var(--muted)", marginLeft: 4 }}>vs {x.benchmarks.ebitda_margin}%</span>
                        </span>
                      </div>
                    )}
                    {x.income.div_yield != null && (
                      <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.8rem" }}>
                        <span style={{ color: "var(--muted)" }}>Yield</span>
                        <span>
                          <span style={{ fontWeight: 600, color: x.income.div_yield < 0.5 ? "var(--tone-warn)" : "var(--text)" }}>{x.income.div_yield.toFixed(1)}%</span>
                          <span style={{ fontSize: "0.68rem", color: "var(--muted)", marginLeft: 4 }}>vs {x.benchmarks.div_yield}%</span>
                        </span>
                      </div>
                    )}
                  </div>
                </div>
              </div>
            </div>
          </>
        );
      })()}

      {/* ── 3. Performance Chart ── */}
      {perf && perf.dates && perf.dates.length > 0 && (
        <div style={sectionStyle}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: 8 }}>
            <div style={labelStyle}>
              Performance
              <div style={subLabelStyle}>
                {returnType === "twr" ? "Time-Weighted" : "Money-Weighted"} Return:{" "}
                <span style={{ color: pnlColor(perfMetrics?.[returnType] ?? null), fontWeight: 700 }}>
                  {perfMetrics?.[returnType] != null ? fmtPct(perfMetrics[returnType]!) : "Coming soon"}
                </span>
              </div>
            </div>
            {/* TWR / MWR toggle */}
            <div className="pfChartControls" style={{ marginBottom: 0 }}>
              <div className="pfGroup">
                <button
                  className={`pfReturnToggle ${returnType === "twr" ? "active" : ""}`}
                  onClick={() => setReturnType("twr")}
                >TWR</button>
                <button
                  className={`pfReturnToggle ${returnType === "mwr" ? "active" : ""}`}
                  onClick={() => setReturnType("mwr")}
                >MWR</button>
              </div>
            </div>
          </div>

          {/* Time window + benchmark selectors */}
          <div className="pfChartControls">
            <div className="pfGroup">
              {["1m", "1y", "3y", "5y", "all"].map((w) => (
                <button
                  key={w}
                  className={`pfWindowBtn ${perfWindow === w ? "active" : ""}`}
                  onClick={() => handleWindowChange(w)}
                >{w === "1m" ? "1M" : w === "1y" ? "1Y" : w === "3y" ? "3Y" : w === "5y" ? "5Y" : "All"}</button>
              ))}
            </div>
            <div style={{ width: 1, height: 20, background: "var(--border)", margin: "0 4px" }} />
            {["SPY", "QQQ", "IWM"].map((bm) => (
              <button
                key={bm}
                className={`pfBenchmarkChip ${selectedBenchmarks.includes(bm) ? "active" : ""}`}
                onClick={() => handleBenchmarkToggle(bm)}
              >{bm}</button>
            ))}
          </div>

          {/* Chart */}
          <div style={{ position: "relative", opacity: perfLoading ? 0.5 : 1, transition: "opacity 0.2s" }}>
            <ResponsiveContainer width="100%" height={280}>
              <LineChart
                data={perf.dates.map((d, i) => {
                  const point: Record<string, string | number> = {
                    date: d,
                    portfolio: +(perf.portfolio_return_series[i] * 100).toFixed(2),
                  };
                  for (const [bm, series] of Object.entries(perf.benchmarks || {})) {
                    if (series[i] != null) {
                      point[bm] = +(series[i] * 100).toFixed(2);
                    }
                  }
                  return point;
                })}
                margin={{ top: 8, right: 8, left: -10, bottom: 0 }}
              >
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.06)" />
                <XAxis
                  dataKey="date"
                  tick={{ fontSize: 10, fill: "var(--muted)" }}
                  tickLine={false}
                  axisLine={{ stroke: "rgba(255,255,255,0.1)" }}
                  tickFormatter={(v: string) => fmtDS(v)}
                  interval="preserveStartEnd"
                  minTickGap={40}
                />
                <YAxis
                  tick={{ fontSize: 10, fill: "var(--muted)" }}
                  tickLine={false}
                  axisLine={false}
                  tickFormatter={(v: number) => `${v > 0 ? "+" : ""}${v.toFixed(0)}%`}
                  width={48}
                />
                <Tooltip
                  contentStyle={{
                    background: "var(--card)",
                    border: "1px solid var(--border)",
                    borderRadius: 8,
                    fontSize: "0.78rem",
                    color: "var(--text)",
                  }}
                  labelStyle={{ color: "var(--muted)" }}
                  itemStyle={{ color: "var(--text)" }}
                  labelFormatter={(v: string) => fmtD(v)}
                  formatter={(value: number, name: string) => [
                    `${value > 0 ? "+" : ""}${value.toFixed(2)}%`,
                    name === "portfolio" ? "Portfolio" : name,
                  ]}
                />
                <Line
                  type="monotone"
                  dataKey="portfolio"
                  stroke="#1A8FD4"
                  strokeWidth={2}
                  dot={false}
                  activeDot={{ r: 4, strokeWidth: 0, fill: "#1A8FD4" }}
                />
                {selectedBenchmarks.map((bm) => {
                  const colors: Record<string, string> = { SPY: "#8884d8", QQQ: "#82ca9d", IWM: "#ffc658" };
                  return (
                    <Line
                      key={bm}
                      type="monotone"
                      dataKey={bm}
                      stroke={colors[bm] || "#888"}
                      strokeWidth={1.5}
                      strokeDasharray="4 3"
                      dot={false}
                      activeDot={{ r: 3, strokeWidth: 0, fill: colors[bm] || "#888" }}
                    />
                  );
                })}
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      {/* ── 4. Quick Wins (was 3) ── */}
      {topTrades.length > 0 && (
        <div style={sectionStyle}>
          <div style={labelStyle}>
            Quick Wins
            <div style={subLabelStyle}>Highest-priority adjustments to improve alignment</div>
          </div>
          {topTrades.map((t, i) => {
            const ac = actionColor(t.trade_action);
            return (
              <div
                key={t.symbol}
                onClick={() => setArtifact({ type: "stock_research", symbol: t.symbol })}
                style={{
                  display: "flex", alignItems: "center", gap: 12,
                  padding: "12px 8px", borderRadius: 10, cursor: "pointer",
                  borderBottom: i < topTrades.length - 1 ? "1px solid var(--border)" : "none",
                  transition: "background 0.15s",
                }}
                onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.background = "rgba(255,255,255,0.03)"; }}
                onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.background = "transparent"; }}
              >
                {/* Symbol */}
                <div style={{ fontWeight: 700, fontSize: "0.92rem", color: "var(--text)", width: 52 }}>{t.symbol}</div>
                {/* Action badge */}
                <span style={{
                  background: ac.bg, color: ac.color, fontSize: "0.68rem", fontWeight: 700,
                  padding: "3px 8px", borderRadius: 6, letterSpacing: "0.04em",
                  textTransform: "uppercase", flexShrink: 0,
                }}>
                  {t.trade_action}
                </span>
                {/* Rationale */}
                <div style={{ flex: 1, fontSize: "0.82rem", color: "var(--muted)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", minWidth: 0 }}>
                  {t.rationale || "—"}
                </div>
                {/* Delta + Est $ */}
                <div style={{ textAlign: "right", flexShrink: 0 }}>
                  {t.delta_weight != null && (
                    <div style={{ fontSize: "0.82rem", fontWeight: 600, color: pnlColor(t.delta_weight) }}>
                      {t.delta_weight > 0 ? "+" : ""}{t.delta_weight.toFixed(1)}%
                    </div>
                  )}
                  {t.est_dollars != null && (
                    <div style={{ fontSize: "0.72rem", color: "var(--muted)" }}>{fmtDollars(Math.abs(t.est_dollars))}</div>
                  )}
                </div>
                {/* Forensic warning */}
                {t.forensic_flag && (
                  <span title="Forensic flag" style={{ color: "var(--tone-bad)", fontSize: "0.82rem", flexShrink: 0 }}>⚠</span>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* ── 4. Holdings ── */}
      {sortedHoldings.length > 0 && (
        <div style={sectionStyle}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
            <div style={labelStyle}>Holdings ({sortedHoldings.length})</div>
            {isFreeUser ? (
              <a href="/pricing" style={{ fontSize: "0.68rem", color: "var(--accent, #6b9bd2)", textDecoration: "none", letterSpacing: "0.04em" }}>
                Deep analysis available on Pro plan →
              </a>
            ) : covSlots ? (
              <div style={{ fontSize: "0.68rem", color: "var(--muted)", letterSpacing: "0.04em" }}
                   title="Holdings in deep coverage get daily thesis updates, forward models, earnings analysis, and catalyst tracking">
                Deep Coverage: <span style={{ color: "var(--accent, #6b9bd2)", fontWeight: 700 }}>{covSlots.slots_used}/{covSlots.slots_max}</span>
              </div>
            ) : null}
          </div>
          {/* Coverage toast */}
          {covToast && (
            <div style={{ fontSize: "0.76rem", color: "var(--tone-warn)", background: "rgba(251,191,36,0.08)", borderRadius: 8, padding: "8px 12px", marginBottom: 10 }}>
              {covToast}
              {isFreeUser && (
                <a href="/pricing" style={{ marginLeft: 8, color: "var(--accent, #6b9bd2)", textDecoration: "underline", fontSize: "0.76rem" }}>
                  View plans
                </a>
              )}
            </div>
          )}
          {/* Header */}
          <div style={{ display: "grid", gridTemplateColumns: gridCols, gap: 8, padding: "0 8px 8px", fontSize: "0.68rem", color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.06em" }}>
            <span>Symbol</span>
            <span>Action</span>
            <span style={{ textAlign: "right" }}>Value</span>
            <span style={{ textAlign: "right" }}>Weight</span>
            <span style={{ textAlign: "right" }}>Delta</span>
            {showDcColumn && <span title="Deep coverage" style={{ textAlign: "center" }}>DC</span>}
          </div>
          <div style={{ maxHeight: 400, overflowY: "auto" }}>
            {sortedHoldings.map((h, i) => {
              const ac = actionColor(h.analyst_action);
              const isDeep = h.coverage_tier === "active_coverage";
              return (
                <div
                  key={h.symbol}
                  onClick={() => setArtifact({ type: "stock_research", symbol: h.symbol })}
                  style={{
                    display: "grid", gridTemplateColumns: gridCols, gap: 8,
                    alignItems: "center", padding: "10px 8px", borderRadius: 8, cursor: "pointer",
                    borderBottom: i < sortedHoldings.length - 1 ? "1px solid var(--border)" : "none",
                    transition: "background 0.15s",
                  }}
                  onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.background = "rgba(255,255,255,0.03)"; }}
                  onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.background = "transparent"; }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    <span style={{ fontWeight: 700, fontSize: "0.88rem", color: "var(--text)" }}>{h.symbol}</span>
                    {h.asset_class && h.asset_class !== "Equities" && (
                      <span style={{
                        fontSize: "0.58rem", fontWeight: 600, padding: "1px 5px", borderRadius: 4,
                        background: h.asset_class === "Fixed Income" ? "rgba(107,203,119,0.15)" : h.asset_class === "Cash" ? "rgba(160,160,160,0.15)" : "rgba(212,168,83,0.15)",
                        color: h.asset_class === "Fixed Income" ? "#6bcb77" : h.asset_class === "Cash" ? "#a0a0a0" : "#d4a853",
                        textTransform: "uppercase", letterSpacing: "0.04em",
                      }}>
                        {h.asset_class === "Fixed Income" ? "Bond" : h.asset_class === "Alternatives" ? "Alt" : h.asset_class}
                      </span>
                    )}
                    {h.forensic_flag && <span style={{ color: "var(--tone-bad)", fontSize: "0.72rem" }}>⚠</span>}
                  </div>
                  <div>
                    {h.analyst_action ? (
                      <span style={{ background: ac.bg, color: ac.color, fontSize: "0.68rem", fontWeight: 700, padding: "3px 8px", borderRadius: 6, textTransform: "uppercase" }}>
                        {h.analyst_action}
                      </span>
                    ) : (
                      <span style={{ fontSize: "0.72rem", color: "var(--muted)" }}>—</span>
                    )}
                  </div>
                  <div style={{ textAlign: "right", fontSize: "0.82rem", fontWeight: 600, color: "var(--text)" }}>{fmtDollars(h.mkt_value)}</div>
                  <div style={{ textAlign: "right", fontSize: "0.82rem", fontWeight: 600, color: "var(--muted)" }}>
                    {h.current_weight != null ? `${h.current_weight.toFixed(1)}%` : "—"}
                  </div>
                  <div style={{ textAlign: "right", fontSize: "0.82rem", fontWeight: 600, color: pnlColor(h.delta_weight) }}>
                    {h.delta_weight != null ? `${h.delta_weight > 0 ? "+" : ""}${h.delta_weight.toFixed(1)}%` : "—"}
                  </div>
                  {showDcColumn && (
                    isFreeUser ? (
                      <div style={{ textAlign: "center" }}
                        onClick={(e) => { e.stopPropagation(); window.location.href = "/pricing"; }}
                        title="Upgrade to Pro for deep coverage — daily thesis updates, forward models, and catalyst tracking"
                      >
                        <span style={{
                          display: "inline-block", width: 18, height: 18, borderRadius: "50%",
                          border: "1.5px dashed var(--muted)",
                          background: "transparent",
                          cursor: "pointer",
                          opacity: 0.4,
                          fontSize: "0.55rem", lineHeight: "18px", color: "var(--muted)",
                          textAlign: "center",
                        }}>
                          &#x1F512;
                        </span>
                      </div>
                    ) : (
                      <div style={{ textAlign: "center" }}
                        onClick={(e) => {
                          e.stopPropagation();
                          if (!h.asset_class || h.asset_class === "Equities") handleCoverageToggle(h.symbol, h.coverage_tier);
                        }}
                        title={h.asset_class && h.asset_class !== "Equities" ? "Deep coverage available for equities only" : isDeep ? "Remove from deep coverage" : "Add to deep coverage"}
                      >
                        <span style={{
                          display: "inline-block", width: 18, height: 18, borderRadius: "50%",
                          border: isDeep ? "none" : "1.5px solid var(--muted)",
                          background: isDeep ? "var(--accent, #6b9bd2)" : "transparent",
                          cursor: (!h.asset_class || h.asset_class === "Equities") ? "pointer" : "default",
                          opacity: (!h.asset_class || h.asset_class === "Equities") ? 1 : 0.3,
                          transition: "all 0.2s",
                          fontSize: "0.6rem", lineHeight: "18px", color: isDeep ? "#fff" : "var(--muted)",
                          textAlign: "center",
                        }}>
                          {isDeep ? "\u2713" : ""}
                        </span>
                      </div>
                    )
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* ── 5. Factor Profile ── */}
      {factors && Object.keys(tilts).length > 0 && (
        <div style={sectionStyle}>
          <div style={labelStyle}>
            Factor Profile
            <div style={subLabelStyle}>Portfolio factor tilts vs S&P 500</div>
          </div>
          {Object.entries(factorNames).map(([key, name]) => {
            const rawEntry = (tilts as Record<string, any>)[key];
            if (rawEntry == null) return null;
            // Backend returns { tilt: number, label: string, ... } or a flat number
            const raw = typeof rawEntry === "object" && rawEntry !== null ? rawEntry.tilt : rawEntry;
            if (raw == null) return null;
            const tilt = Number(raw);
            if (isNaN(tilt)) return null;
            const clamp = Math.min(Math.max(tilt, -0.5), 0.5);
            const pct = ((clamp + 0.5) / 1) * 100;
            const barColor = Math.abs(tilt) > 0.15 ? "var(--tone-warn)" : "var(--accent)";
            return (
              <div key={key} style={{ display: "flex", alignItems: "center", gap: 12, padding: "8px 0" }}>
                <div style={{ width: 80, fontSize: "0.82rem", color: "var(--muted)", flexShrink: 0 }}>{name}</div>
                <div style={{ flex: 1, height: 8, background: "rgba(255,255,255,0.06)", borderRadius: 4, position: "relative" }}>
                  {/* Center line */}
                  <div style={{ position: "absolute", left: "50%", top: 0, width: 1, height: "100%", background: "rgba(255,255,255,0.15)" }} />
                  {/* Tilt bar */}
                  <div style={{
                    position: "absolute",
                    top: 0, height: "100%", borderRadius: 4,
                    background: barColor,
                    left: tilt >= 0 ? "50%" : `${pct}%`,
                    width: `${Math.abs(tilt) / 1 * 100}%`,
                    maxWidth: "50%",
                    transition: "all 0.4s ease",
                  }} />
                </div>
                <div style={{ width: 55, textAlign: "right", fontSize: "0.78rem", fontWeight: 600, color: Math.abs(tilt) > 0.15 ? "var(--tone-warn)" : "var(--text)" }}>
                  {tilt > 0 ? "+" : ""}{tilt.toFixed(2)}
                </div>
              </div>
            );
          })}
          {factors.active_risk != null && (
            <div style={{ marginTop: 12, paddingTop: 12, borderTop: "1px solid var(--border)", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <span style={{ fontSize: "0.78rem", color: "var(--muted)" }}>Active Risk (Tracking Error)</span>
              <span style={{ fontSize: "0.92rem", fontWeight: 700, color: Number(factors.active_risk) > 5 ? "var(--tone-warn)" : "var(--text)" }}>
                {Number(factors.active_risk).toFixed(1)}%
              </span>
            </div>
          )}
        </div>
      )}

      {/* ── 6. Risk Snapshot ── */}
      {perfMetrics && (
        <div style={sectionStyle}>
          <div style={labelStyle}>Risk Snapshot</div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(5, 1fr)", gap: 12 }}>
            {([
              { label: "Sharpe", val: perfMetrics.sharpe_ratio, fmt: (v: number) => v.toFixed(2), good: (v: number) => v > 0.5, term: "sharpe" as const },
              { label: "Max DD", val: perfMetrics.max_drawdown, fmt: (v: number) => `${(v * 100).toFixed(1)}%`, good: (v: number) => v > -0.15, term: "max_drawdown_perf" as const },
              { label: "Beta", val: perfMetrics.beta, fmt: (v: number) => v.toFixed(2), good: () => true, term: "beta" as const },
              { label: "Alpha", val: perfMetrics.alpha, fmt: (v: number) => `${(v * 100).toFixed(1)}%`, good: (v: number) => v > 0, term: "alpha" as const },
              // Volatility doesn't map to a single glossary entry yet (mean
              // 1y standard deviation of daily returns); leave uninstrumented
              // until Phase C adds the term to the dictionary.
              { label: "Volatility", val: perfMetrics.volatility, fmt: (v: number) => `${(v * 100).toFixed(1)}%`, good: (v: number) => v < 0.2 },
            ] as const).map((m: any) => (
              <div key={m.label} style={{ textAlign: "center" }}>
                <div style={{
                  fontSize: "1.3rem", fontWeight: 700,
                  color: m.val == null ? "var(--muted)" : m.good(m.val) ? "var(--tone-good)" : "var(--tone-bad)",
                }}>
                  {m.val != null ? m.fmt(m.val) : "—"}
                </div>
                <div style={{
                  fontSize: "0.68rem",
                  color: "var(--muted)",
                  marginTop: 4,
                  textTransform: "uppercase",
                  letterSpacing: "0.06em",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  gap: 4,
                }}>
                  <span>{m.label}</span>
                  {m.term && <Jargon term={m.term} iconOnly />}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* ── 7. Forensic Alerts ── */}
      {flaggedHoldings.length > 0 && (
        <div style={{ ...sectionStyle, background: "rgba(248,113,113,0.04)", border: "1px solid rgba(248,113,113,0.15)" }}>
          <div style={{ ...labelStyle, color: "var(--tone-bad)" }}>
            Forensic Alerts ({flaggedHoldings.length})<InfoTooltip text="Automated screening for accounting anomalies. These are heuristic signals for further research, not legal determinations." />
          </div>
          {flaggedHoldings.map((h, i) => (
            <div
              key={h.symbol}
              onClick={() => setArtifact({ type: "stock_research", symbol: h.symbol })}
              style={{
                display: "flex", alignItems: "center", gap: 12,
                padding: "10px 8px", cursor: "pointer", borderRadius: 8,
                borderBottom: i < flaggedHoldings.length - 1 ? "1px solid rgba(248,113,113,0.1)" : "none",
                transition: "background 0.15s",
              }}
              onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.background = "rgba(248,113,113,0.06)"; }}
              onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.background = "transparent"; }}
            >
              <span style={{ color: "var(--tone-bad)", fontSize: "0.92rem" }}>⚠</span>
              <span style={{ fontWeight: 700, fontSize: "0.88rem", color: "var(--text)", width: 52 }}>{h.symbol}</span>
              <span style={{ flex: 1, fontSize: "0.82rem", color: "var(--muted)" }}>{h.forensic_detail ? humanizeForensic(h.forensic_detail) : "Flagged for review"}</span>
            </div>
          ))}
          <div className="forensicDisclaimer">Forensic signals are automated heuristics based on public filings. They flag areas for further research, not definitive findings.</div>
        </div>
      )}
      </>)}

      {/* ── Footer ── */}
      <div style={{ fontSize: "0.72rem", color: "rgba(107,114,128,0.5)", padding: "16px 0", lineHeight: 1.5 }}>
        Portfolio data refreshed as of {(() => {
          const raw = (metrics as any).as_of;
          if (!raw) return "today";
          try {
            const d = new Date(raw);
            return fmtDT(d);
          } catch { return "today"; }
        })()}. Click any holding for detailed research.
      </div>
    </div>
  );
}
