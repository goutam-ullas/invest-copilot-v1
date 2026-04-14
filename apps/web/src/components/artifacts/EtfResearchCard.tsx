"use client";

import { useEffect, useState } from "react";
import { etfAnalysis, fetchEtfReference } from "@/lib/client";
import type { EtfAnalysisResponse } from "@/lib/types";
import type { EtfReference } from "@/lib/client";
import { LoadingState } from "@/components/shared/LoadingState";

// ── Helpers ──────────────────────────────────────────────────────────────────

function fmtPct(v: number | null | undefined, decimals = 2): string {
  if (v == null) return "\u2014";
  return `${(v * 100).toFixed(decimals)}%`;
}

function fmtMktCap(v: number | null | undefined): string {
  if (v == null) return "\u2014";
  if (v >= 1e12) return `$${(v / 1e12).toFixed(1)}T`;
  if (v >= 1e9) return `$${(v / 1e9).toFixed(1)}B`;
  if (v >= 1e6) return `$${(v / 1e6).toFixed(0)}M`;
  return `$${v.toLocaleString("en-US")}`;
}

function scoreColor(score: number | null | undefined): string {
  if (score == null) return "var(--muted)";
  if (score >= 70) return "var(--tone-good)";
  if (score >= 50) return "var(--tone-warn)";
  return "var(--tone-bad)";
}

function ratingColor(rating: string): string {
  switch (rating) {
    case "Strong": return "var(--tone-good)";
    case "Good": return "var(--accent)";
    case "Average": return "var(--tone-warn)";
    case "Weak": return "var(--tone-bad)";
    default: return "var(--muted)";
  }
}

function flagColor(level: string): { bg: string; border: string; text: string } {
  switch (level) {
    case "red": return { bg: "rgba(239,68,68,0.10)", border: "rgba(239,68,68,0.25)", text: "#ef4444" };
    case "yellow": return { bg: "rgba(234,179,8,0.10)", border: "rgba(234,179,8,0.25)", text: "#eab308" };
    case "green": return { bg: "rgba(34,197,94,0.10)", border: "rgba(34,197,94,0.25)", text: "#22c55e" };
    default: return { bg: "rgba(255,255,255,0.04)", border: "rgba(255,255,255,0.10)", text: "var(--muted)" };
  }
}

// ── Sub-components ───────────────────────────────────────────────────────────

function Section({ title, children }: { title: React.ReactNode; children: React.ReactNode }) {
  return (
    <div style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 14, padding: "22px 24px", marginBottom: 14 }}>
      {title && <div style={{ fontSize: "0.7rem", letterSpacing: "0.12em", textTransform: "uppercase" as const, color: "var(--muted)", fontWeight: 600, marginBottom: 14 }}>{title}</div>}
      {children}
    </div>
  );
}

function MetricCell({ label, value, sublabel }: { label: string; value: string; sublabel?: string }) {
  return (
    <div style={{ background: "rgba(255,255,255,0.04)", borderRadius: 10, padding: "12px 14px", textAlign: "center" as const }}>
      <div style={{ fontSize: "0.7rem", color: "var(--muted)", marginBottom: 4 }}>{label}</div>
      <div style={{ fontSize: "1rem", fontWeight: 600, color: "var(--text)" }}>{value}</div>
      {sublabel && <div style={{ fontSize: "0.65rem", color: "var(--muted)", marginTop: 2 }}>{sublabel}</div>}
    </div>
  );
}

function HBar({ label, value, maxValue }: { label: string; value: number; maxValue: number }) {
  const pct = maxValue > 0 ? Math.min(100, (value / maxValue) * 100) : 0;
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 10, padding: "4px 0" }}>
      <div style={{ width: 110, fontSize: "0.78rem", color: "var(--text)", flexShrink: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" as const }}>{label}</div>
      <div style={{ flex: 1, height: 8, background: "rgba(255,255,255,0.06)", borderRadius: 4, overflow: "hidden" }}>
        <div style={{ width: `${pct}%`, height: "100%", background: "var(--accent)", borderRadius: 4, transition: "width 0.4s ease" }} />
      </div>
      <div style={{ width: 45, fontSize: "0.75rem", color: "var(--muted)", textAlign: "right" as const }}>{value.toFixed(1)}%</div>
    </div>
  );
}

// ── Main Component ───────────────────────────────────────────────────────────

export function EtfResearchCard({ symbol }: { symbol: string }) {
  const [data, setData] = useState<EtfAnalysisResponse | null>(null);
  const [etfRef, setEtfRef] = useState<EtfReference | null>(null);
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    let retryCount = 0;
    const maxRetries = 2;

    const fetchData = () => {
      setLoading(true);
      setError(null);
      Promise.allSettled([
        etfAnalysis(symbol),
        fetchEtfReference(symbol),
      ]).then(([a, e]) => {
        if (cancelled) return;
        setEtfRef(e.status === "fulfilled" ? e.value : null);

        if (a.status === "fulfilled" && a.value) {
          setData(a.value);
          setLoading(false);
          setGenerating(false);
        } else if (retryCount < maxRetries) {
          // The backend auto-generates ETF analysis on first request (takes 10-20s).
          // Show generating state and retry.
          retryCount++;
          setGenerating(true);
          setLoading(false);
          setTimeout(() => {
            if (!cancelled) {
              setLoading(true);
              Promise.allSettled([etfAnalysis(symbol)]).then(([a2]) => {
                if (cancelled) return;
                if (a2.status === "fulfilled" && a2.value) {
                  setData(a2.value);
                  setGenerating(false);
                } else if (retryCount < maxRetries) {
                  retryCount++;
                  setTimeout(() => {
                    if (!cancelled) {
                      etfAnalysis(symbol).then(d => {
                        if (!cancelled) {
                          if (d) { setData(d); setGenerating(false); }
                          else { setError("Unable to generate ETF analysis. Please try again later."); setGenerating(false); }
                        }
                      }).catch(() => {
                        if (!cancelled) { setError("Unable to generate ETF analysis. Please try again later."); setGenerating(false); }
                      });
                    }
                  }, 5000);
                } else {
                  setError("Unable to generate ETF analysis. Please try again later.");
                  setGenerating(false);
                }
                setLoading(false);
              });
            }
          }, 5000);
        } else {
          setError("Unable to generate ETF analysis. Please try again later.");
          setLoading(false);
          setGenerating(false);
        }
      });
    };

    fetchData();
    return () => { cancelled = true; };
  }, [symbol]);

  if (loading || generating) {
    return <LoadingState message={generating ? `Generating analysis for ${symbol}...` : `Analyzing ${symbol}...`} variant="card" showProgress />;
  }

  if (error || !data) {
    return (
      <div style={{ padding: 40, textAlign: "center", color: "var(--muted)" }}>
        <div style={{ fontSize: "1.1rem", fontWeight: 600, marginBottom: 8 }}>No ETF analysis available</div>
        <div style={{ fontSize: "0.88rem" }}>{error || `Analysis for ${symbol} couldn't be generated.`}</div>
      </div>
    );
  }

  const name = etfRef?.name || data.category || symbol;
  const assetBadge = data.asset_class === "fixed_income" ? "Bond ETF"
    : data.asset_class === "alternatives" ? "Alternative ETF"
    : data.asset_class === "cash" ? "Money Market"
    : "Equity ETF";

  const sectorWeights = data.sector_weights_json || [];
  const countryWeights = data.country_weights_json || [];
  const topHoldings = data.top_holdings_json || [];
  const flags = data.flags_json || [];
  const maxSectorWeight = sectorWeights.length > 0 ? Math.max(...sectorWeights.map(s => s.weight_pct)) : 1;
  const maxCountryWeight = countryWeights.length > 0 ? Math.max(...countryWeights.map(c => c.weight_pct)) : 1;

  return (
    <div>
      {/* Header */}
      <Section title="">
        <div style={{ display: "flex", flexWrap: "wrap", gap: 20, alignItems: "flex-start", justifyContent: "space-between" }}>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 12, marginBottom: 6 }}>
              <div style={{ fontSize: "1.5rem", fontWeight: 700, letterSpacing: "-0.02em" }}>{name}</div>
              <div style={{ fontSize: "0.85rem", color: "var(--muted)", fontWeight: 500 }}>{symbol}</div>
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: 10, marginTop: 8 }}>
              <span style={{
                display: "inline-flex", padding: "5px 14px", borderRadius: 20, fontSize: "0.82rem", fontWeight: 600,
                background: "rgba(51,136,204,0.12)", color: "var(--accent)", border: "1px solid rgba(51,136,204,0.3)",
              }}>
                {assetBadge}
              </span>
              {data.category && data.category !== data.asset_class && (
                <span style={{ fontSize: "0.82rem", color: "var(--muted)" }}>{data.category}</span>
              )}
            </div>
          </div>
          {/* Score */}
          <div style={{ textAlign: "center" as const }}>
            <div style={{ fontSize: "2.5rem", fontWeight: 700, color: scoreColor(data.etf_score), letterSpacing: "-0.03em" }}>
              {Math.round(data.etf_score)}
            </div>
            <div style={{ fontSize: "0.75rem", fontWeight: 600, color: ratingColor(data.etf_rating), letterSpacing: "0.06em" }}>
              {data.etf_rating.toUpperCase()}
            </div>
            <div style={{ fontSize: "0.65rem", color: "var(--muted)", marginTop: 2 }}>ETF Score</div>
          </div>
        </div>
      </Section>

      {/* Key Metrics */}
      <Section title="Key metrics">
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(120px, 1fr))", gap: 10 }}>
          <MetricCell label="Expense Ratio" value={data.expense_ratio != null ? `${(data.expense_ratio * 100).toFixed(2)}%` : "\u2014"}
            sublabel={data.expense_ratio_category_avg != null ? `Cat avg: ${(data.expense_ratio_category_avg * 100).toFixed(2)}%` : undefined} />
          <MetricCell label="Dividend Yield" value={fmtPct(data.dividend_yield)} />
          <MetricCell label="AUM" value={fmtMktCap(data.aum)} />
          <MetricCell label="Holdings" value={data.holdings_count.toString()} />
          <MetricCell label="Top 10 Weight" value={`${data.top10_weight.toFixed(1)}%`} />
          <MetricCell label="Sharpe Ratio" value={data.sharpe_ratio != null ? data.sharpe_ratio.toFixed(2) : "\u2014"} />
        </div>
      </Section>

      {/* Performance */}
      <Section title="Performance">
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(100px, 1fr))", gap: 10 }}>
          <MetricCell label="1 Month" value={fmtPct(data.return_1m)} />
          <MetricCell label="3 Months" value={fmtPct(data.return_3m)} />
          <MetricCell label="1 Year" value={fmtPct(data.return_1y)} />
          {data.return_3y_ann != null && <MetricCell label="3Y Ann." value={fmtPct(data.return_3y_ann)} />}
          <MetricCell label="Volatility" value={fmtPct(data.volatility_1y)} />
          <MetricCell label="Max Drawdown" value={fmtPct(data.max_drawdown_1y)} />
          {data.tracking_error != null && <MetricCell label="Tracking Error" value={fmtPct(data.tracking_error)} />}
        </div>
      </Section>

      {/* Bond Analytics (only for fixed_income ETFs) */}
      {data.asset_class === "fixed_income" && data.effective_duration != null && (
        <Section title="Bond analytics">
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(120px, 1fr))", gap: 10, marginBottom: 16 }}>
            <MetricCell label="Duration" value={`${data.effective_duration.toFixed(1)}yr`}
              sublabel={data.effective_duration <= 3 ? "Short" : data.effective_duration <= 7 ? "Intermediate" : "Long"} />
            {data.avg_maturity_years != null && (
              <MetricCell label="Avg Maturity" value={`${data.avg_maturity_years.toFixed(1)}yr`} />
            )}
            {data.yield_to_maturity != null && (
              <MetricCell label="YTM" value={`${(data.yield_to_maturity * 100).toFixed(2)}%`} />
            )}
            {data.credit_quality && (
              <MetricCell label="Credit Quality" value={data.credit_quality}
                sublabel={data.bond_sub_type?.replace(/_/g, " ") || undefined} />
            )}
            {data.yield_spread_bps != null && (
              <MetricCell label="Spread" value={`${data.yield_spread_bps}bps`}
                sublabel="vs Treasury" />
            )}
          </div>

          {/* Credit Quality Distribution */}
          {data.credit_quality_json && Object.keys(data.credit_quality_json).length > 0 && (
            <div style={{ marginBottom: 16 }}>
              <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 8, fontWeight: 600 }}>Credit Distribution</div>
              <div style={{ display: "flex", gap: 2, height: 24, borderRadius: 6, overflow: "hidden" }}>
                {Object.entries(data.credit_quality_json).map(([rating, pct]) => {
                  const bg = rating.startsWith("AAA") ? "#22c55e" : rating.startsWith("AA") ? "#4ade80"
                    : rating.startsWith("A") ? "#86efac" : rating.startsWith("BBB") ? "#eab308"
                    : rating.startsWith("BB") ? "#f97316" : rating.startsWith("B") ? "#ef4444"
                    : rating === "CCC" ? "#dc2626" : "#9ca3af";
                  return pct > 0 ? (
                    <div key={rating} title={`${rating}: ${pct}%`}
                      style={{ width: `${pct}%`, background: bg, opacity: 0.7, display: "flex",
                        alignItems: "center", justifyContent: "center",
                        fontSize: "0.6rem", fontWeight: 700, color: "#000" }}>
                      {pct >= 10 ? rating : ""}
                    </div>
                  ) : null;
                })}
              </div>
              <div style={{ display: "flex", gap: 12, marginTop: 6, flexWrap: "wrap" }}>
                {Object.entries(data.credit_quality_json).filter(([, p]) => p > 0).map(([rating, pct]) => (
                  <span key={rating} style={{ fontSize: "0.68rem", color: "var(--muted)" }}>{rating}: {pct}%</span>
                ))}
              </div>
            </div>
          )}

          {/* Rate Sensitivity Table */}
          {data.rate_sensitivity_json && data.rate_sensitivity_json.length > 0 && (
            <div style={{ marginBottom: 16 }}>
              <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 8, fontWeight: 600 }}>Interest Rate Sensitivity</div>
              <div style={{ display: "grid", gridTemplateColumns: `repeat(${data.rate_sensitivity_json.length}, 1fr)`, gap: 6 }}>
                {data.rate_sensitivity_json.map((s) => (
                  <div key={s.rate_change_bps}
                    style={{ background: "rgba(255,255,255,0.04)", borderRadius: 8, padding: "8px 6px", textAlign: "center" }}>
                    <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginBottom: 2 }}>
                      {s.rate_change_bps > 0 ? `+${s.rate_change_bps}` : s.rate_change_bps}bp
                    </div>
                    <div style={{
                      fontSize: "0.88rem", fontWeight: 700,
                      color: s.price_impact_pct >= 0 ? "var(--tone-good)" : "var(--tone-bad)",
                    }}>
                      {s.price_impact_pct >= 0 ? "+" : ""}{s.price_impact_pct.toFixed(1)}%
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Maturity Profile */}
          {data.maturity_profile_json && data.maturity_profile_json.length > 0 && (
            <div style={{ marginBottom: 8 }}>
              <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 8, fontWeight: 600 }}>Maturity Profile</div>
              {data.maturity_profile_json.map((b) => (
                <HBar key={b.bucket} label={b.bucket} value={b.weight_pct} maxValue={Math.max(...data.maturity_profile_json!.map(x => x.weight_pct))} />
              ))}
            </div>
          )}

          {/* Risk Narrative */}
          {data.bond_risk_narrative && (
            <div style={{
              padding: "10px 14px", borderRadius: 10, marginTop: 8,
              background: "rgba(51,136,204,0.08)", border: "1px solid rgba(51,136,204,0.2)",
              fontSize: "0.82rem", color: "var(--text)", lineHeight: 1.6,
            }}>
              {data.bond_risk_narrative}
            </div>
          )}
        </Section>
      )}

      {/* Top Holdings */}
      {topHoldings.length > 0 && (
        <Section title={`Top holdings (${data.holdings_count} total)`}>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 60px", gap: 0 }}>
            {topHoldings.slice(0, 10).map((h, i) => (
              <div key={i} style={{ display: "contents" }}>
                <div style={{ padding: "8px 0", borderBottom: "1px solid var(--border)", fontSize: "0.84rem", color: "var(--text)" }}>
                  <span style={{ fontWeight: 600 }}>{h.symbol || `#${i + 1}`}</span>
                  {h.name && <span style={{ color: "var(--muted)", marginLeft: 8, fontSize: "0.78rem" }}>{h.name}</span>}
                </div>
                <div style={{ padding: "8px 0", borderBottom: "1px solid var(--border)", fontSize: "0.84rem", color: "var(--muted)", textAlign: "right" as const, fontWeight: 500 }}>
                  {h.weight_pct?.toFixed(1)}%
                </div>
              </div>
            ))}
          </div>
        </Section>
      )}

      {/* Sector Allocation */}
      {sectorWeights.length > 0 && (
        <Section title="Sector allocation">
          {sectorWeights.slice(0, 10).map((s, i) => (
            <HBar key={i} label={s.sector} value={s.weight_pct} maxValue={maxSectorWeight} />
          ))}
        </Section>
      )}

      {/* Country Allocation (only if international) */}
      {countryWeights.length > 1 && (
        <Section title="Country allocation">
          {countryWeights.slice(0, 10).map((c, i) => (
            <HBar key={i} label={c.country} value={c.weight_pct} maxValue={maxCountryWeight} />
          ))}
        </Section>
      )}

      {/* Constituent Quality */}
      {(data.avg_quality_score != null || data.avg_growth_score != null) && (
        <Section title="Constituent quality">
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(110px, 1fr))", gap: 10 }}>
            {data.avg_quality_score != null && (
              <MetricCell label="Quality" value={(data.avg_quality_score * 100).toFixed(0)}
                sublabel={data.avg_quality_score >= 0.7 ? "Strong" : data.avg_quality_score >= 0.4 ? "Average" : "Weak"} />
            )}
            {data.avg_growth_score != null && (
              <MetricCell label="Growth" value={(data.avg_growth_score * 100).toFixed(0)} />
            )}
            {data.avg_value_score != null && (
              <MetricCell label="Value" value={(data.avg_value_score * 100).toFixed(0)} />
            )}
            {data.avg_momentum_score != null && (
              <MetricCell label="Momentum" value={(data.avg_momentum_score * 100).toFixed(0)} />
            )}
            {data.pct_holdings_scored != null && (
              <MetricCell label="Coverage" value={`${data.pct_holdings_scored.toFixed(0)}%`}
                sublabel="holdings scored" />
            )}
          </div>
        </Section>
      )}

      {/* Flags */}
      {flags.length > 0 && (
        <Section title="Signals">
          <div style={{ display: "flex", flexDirection: "column" as const, gap: 8 }}>
            {flags.map((f, i) => {
              const c = flagColor(f.level);
              return (
                <div key={i} style={{
                  padding: "10px 14px", borderRadius: 10,
                  background: c.bg, border: `1px solid ${c.border}`,
                  fontSize: "0.84rem", color: c.text, lineHeight: 1.5,
                }}>
                  {f.message}
                </div>
              );
            })}
          </div>
        </Section>
      )}

      {/* Disclosure */}
      <div style={{ fontSize: "0.72rem", color: "rgba(107,114,128,0.5)", padding: "16px 0", lineHeight: 1.5 }}>
        AI-generated research for informational purposes only. Not financial advice.
        Past results do not guarantee future returns. All investments involve risk.
      </div>
    </div>
  );
}
