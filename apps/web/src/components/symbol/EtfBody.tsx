"use client";

/**
 * EtfBody — ETF-specific deep dive content for SymbolPage.
 *
 * The 5 equity tabs (Thesis / Valuation / Risks / Catalysts / Financials)
 * render mostly empty for ETFs because their backing data — DCF scenarios,
 * forensic Beneish, Item 1A risks, earnings transcripts, segments — does
 * not apply. Replace the entire tab body with a single-column ETF view
 * tailored to what etf_analysis actually surfaces: composition, returns,
 * risk, factor exposure, and (for bond ETFs) duration / credit / maturity.
 */
import type { EtfAnalysisResponse } from "@/lib/types";
import { fmtMktCap, scoreColor } from "@/lib/signals";
import { ResearchSection } from "@/components/research/ResearchSection";

type Props = {
  symbol: string;
  etfData: EtfAnalysisResponse | null;
};

const muted = "var(--muted)";
const text = "var(--text)";
const border = "var(--border)";

function pct(v: number | null | undefined, decimals = 1): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return `${(v * 100).toFixed(decimals)}%`;
}

function num(v: number | null | undefined, decimals = 2): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return v.toFixed(decimals);
}

function ratingTone(rating: string | null | undefined): string {
  switch (rating) {
    case "Strong":
      return "var(--tone-good)";
    case "Good":
      return "var(--accent)";
    case "Weak":
      return "var(--tone-bad)";
    default:
      return "var(--tone-warn)";
  }
}

function flagTone(level: string): { bg: string; border: string; text: string } {
  if (level === "red") {
    return { bg: "rgba(239,68,68,0.08)", border: "rgba(239,68,68,0.2)", text: "#ef4444" };
  }
  if (level === "yellow") {
    return { bg: "rgba(234,179,8,0.08)", border: "rgba(234,179,8,0.2)", text: "#eab308" };
  }
  return { bg: "rgba(34,197,94,0.08)", border: "rgba(34,197,94,0.2)", text: "#22c55e" };
}

function MetricTile({
  label,
  value,
  sub,
  valueColor,
}: {
  label: string;
  value: string;
  sub?: string;
  valueColor?: string;
}) {
  return (
    <div
      style={{
        background: "rgba(255,255,255,0.04)",
        borderRadius: 8,
        padding: "12px 14px",
        textAlign: "center",
      }}
    >
      <div style={{ fontSize: "0.68rem", color: muted, marginBottom: 4 }}>{label}</div>
      <div style={{ fontSize: "0.92rem", fontWeight: 600, color: valueColor ?? text }}>{value}</div>
      {sub && (
        <div style={{ fontSize: "0.62rem", color: muted, marginTop: 2 }}>{sub}</div>
      )}
    </div>
  );
}

export function EtfBody({ symbol, etfData }: Props) {
  if (!etfData) {
    return (
      <div style={{ padding: "24px 16px", fontSize: "0.88rem", color: muted, textAlign: "center" }}>
        Loading ETF data for {symbol}...
      </div>
    );
  }

  const isBond = etfData.asset_class === "fixed_income";

  // ── Overview metrics ──────────────────────────────────────────────
  const overviewMetrics = [
    {
      label: "Expense Ratio",
      value: pct(etfData.expense_ratio, 2),
      sub:
        etfData.expense_ratio_category_avg != null
          ? `Cat avg: ${pct(etfData.expense_ratio_category_avg, 2)}`
          : undefined,
    },
    { label: "AUM", value: etfData.aum != null ? fmtMktCap(etfData.aum) : "—" },
    {
      label: "Holdings",
      value: etfData.holdings_count != null ? String(etfData.holdings_count) : "—",
    },
    { label: "Div Yield", value: pct(etfData.dividend_yield, 2) },
    {
      label: "Top 10 Weight",
      value: etfData.top10_weight != null ? `${etfData.top10_weight.toFixed(1)}%` : "—",
    },
    { label: "Sharpe", value: num(etfData.sharpe_ratio, 2) },
  ];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 0 }}>
      {/* ── Overview ─────────────────────────────────────────────── */}
      <ResearchSection id="etf_overview" title={`${etfData.category || "ETF"} Overview`}>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fill, minmax(120px, 1fr))",
            gap: 10,
            marginBottom: 16,
          }}
        >
          {overviewMetrics.map((m) => (
            <MetricTile key={m.label} label={m.label} value={m.value} sub={m.sub} />
          ))}
        </div>

        {etfData.etf_score != null && (
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 12,
              padding: "12px 16px",
              background: "rgba(255,255,255,0.03)",
              border: `1px solid ${border}`,
              borderRadius: 8,
              marginBottom: 16,
            }}
          >
            <div
              style={{
                fontSize: "1.8rem",
                fontWeight: 700,
                color: scoreColor(etfData.etf_score),
                letterSpacing: "-0.02em",
              }}
            >
              {Math.round(etfData.etf_score)}
            </div>
            <div>
              <div
                style={{
                  fontSize: "0.82rem",
                  fontWeight: 600,
                  color: ratingTone(etfData.etf_rating),
                }}
              >
                {etfData.etf_rating || "—"}
              </div>
              <div style={{ fontSize: "0.68rem", color: muted }}>ETF Score</div>
            </div>
          </div>
        )}

        {/* Returns + Risk grid */}
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fill, minmax(90px, 1fr))",
            gap: 8,
          }}
        >
          {[
            { label: "1M", v: etfData.return_1m, signed: true },
            { label: "3M", v: etfData.return_3m, signed: true },
            { label: "1Y", v: etfData.return_1y, signed: true },
            { label: "3Y ann", v: etfData.return_3y_ann, signed: true },
            { label: "Volatility", v: etfData.volatility_1y, signed: false },
            { label: "Max DD", v: etfData.max_drawdown_1y, signed: true },
            {
              label: "Tracking Err",
              v: etfData.tracking_error,
              signed: false,
            },
          ]
            .filter((d) => d.v != null)
            .map(({ label, v, signed }) => {
              const color = !signed
                ? text
                : (v ?? 0) >= 0
                ? "var(--tone-good)"
                : "var(--tone-bad)";
              return (
                <div
                  key={label}
                  style={{
                    background: "rgba(255,255,255,0.04)",
                    borderRadius: 8,
                    padding: "10px 8px",
                    textAlign: "center",
                  }}
                >
                  <div style={{ fontSize: "0.62rem", color: muted, marginBottom: 3 }}>
                    {label}
                  </div>
                  <div style={{ fontSize: "0.85rem", fontWeight: 600, color }}>
                    {pct(v as number)}
                  </div>
                </div>
              );
            })}
        </div>

        {/* Flags */}
        {(etfData.flags_json?.length ?? 0) > 0 && (
          <div style={{ marginTop: 16, display: "flex", flexDirection: "column", gap: 6 }}>
            {etfData.flags_json!.map((f, i) => {
              const c = flagTone(f.level);
              return (
                <div
                  key={i}
                  style={{
                    padding: "8px 12px",
                    borderRadius: 8,
                    background: c.bg,
                    border: `1px solid ${c.border}`,
                    fontSize: "0.82rem",
                    color: c.text,
                    lineHeight: 1.5,
                  }}
                >
                  {f.message}
                </div>
              );
            })}
          </div>
        )}
      </ResearchSection>

      {/* ── Sector Allocation (equity ETFs) ─────────────────────── */}
      {!isBond && (etfData.sector_weights_json?.length ?? 0) > 0 && (
        <ResearchSection id="etf_sectors" title="Sector Allocation">
          {(() => {
            const weights = etfData.sector_weights_json || [];
            const maxW = weights.reduce(
              (m, x) => ((x.weight_pct ?? 0) > m ? x.weight_pct ?? 0 : m),
              0,
            ) || 1;
            return (
              <div>
                {weights.slice(0, 11).map((s) => (
                  <div
                    key={s.sector}
                    style={{ display: "flex", alignItems: "center", gap: 10, padding: "5px 0" }}
                  >
                    <div
                      style={{
                        width: 130,
                        fontSize: "0.78rem",
                        color: text,
                        flexShrink: 0,
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                        whiteSpace: "nowrap",
                      }}
                    >
                      {s.sector}
                    </div>
                    <div
                      style={{
                        flex: 1,
                        height: 8,
                        background: "rgba(255,255,255,0.06)",
                        borderRadius: 4,
                        overflow: "hidden",
                      }}
                    >
                      <div
                        style={{
                          width: `${((s.weight_pct ?? 0) / maxW) * 100}%`,
                          height: "100%",
                          background: "var(--accent)",
                          borderRadius: 4,
                        }}
                      />
                    </div>
                    <div
                      style={{
                        width: 50,
                        fontSize: "0.75rem",
                        color: muted,
                        textAlign: "right",
                      }}
                    >
                      {(s.weight_pct ?? 0).toFixed(1)}%
                    </div>
                  </div>
                ))}
              </div>
            );
          })()}
        </ResearchSection>
      )}

      {/* ── Country Allocation (when present) ───────────────────── */}
      {(etfData.country_weights_json?.length ?? 0) > 1 && (
        <ResearchSection id="etf_countries" title="Country / Region Exposure">
          {(() => {
            const weights = etfData.country_weights_json || [];
            const maxW = weights.reduce(
              (m, x) => ((x.weight_pct ?? 0) > m ? x.weight_pct ?? 0 : m),
              0,
            ) || 1;
            return (
              <div>
                {weights.slice(0, 12).map((c) => (
                  <div
                    key={c.country}
                    style={{ display: "flex", alignItems: "center", gap: 10, padding: "5px 0" }}
                  >
                    <div
                      style={{
                        width: 130,
                        fontSize: "0.78rem",
                        color: text,
                        flexShrink: 0,
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                        whiteSpace: "nowrap",
                      }}
                    >
                      {c.country}
                    </div>
                    <div
                      style={{
                        flex: 1,
                        height: 8,
                        background: "rgba(255,255,255,0.06)",
                        borderRadius: 4,
                        overflow: "hidden",
                      }}
                    >
                      <div
                        style={{
                          width: `${((c.weight_pct ?? 0) / maxW) * 100}%`,
                          height: "100%",
                          background: "var(--accent)",
                          borderRadius: 4,
                        }}
                      />
                    </div>
                    <div
                      style={{
                        width: 50,
                        fontSize: "0.75rem",
                        color: muted,
                        textAlign: "right",
                      }}
                    >
                      {(c.weight_pct ?? 0).toFixed(1)}%
                    </div>
                  </div>
                ))}
              </div>
            );
          })()}
        </ResearchSection>
      )}

      {/* ── Top Holdings ─────────────────────────────────────── */}
      {(etfData.top_holdings_json?.length ?? 0) > 0 && (
        <ResearchSection
          id="etf_holdings"
          title={`Top Holdings (${etfData.holdings_count ?? "—"} total)`}
        >
          <div style={{ display: "grid", gridTemplateColumns: "1fr 60px", gap: 0 }}>
            {etfData.top_holdings_json!.slice(0, 10).map((h, i) => (
              <div key={i} style={{ display: "contents" }}>
                <div
                  style={{
                    padding: "8px 0",
                    borderBottom: `1px solid ${border}`,
                    fontSize: "0.84rem",
                    color: text,
                  }}
                >
                  <span style={{ fontWeight: 600 }}>{h.symbol || `#${i + 1}`}</span>
                  {h.name && (
                    <span style={{ color: muted, marginLeft: 8, fontSize: "0.78rem" }}>
                      {h.name}
                    </span>
                  )}
                </div>
                <div
                  style={{
                    padding: "8px 0",
                    borderBottom: `1px solid ${border}`,
                    fontSize: "0.84rem",
                    color: muted,
                    textAlign: "right",
                    fontWeight: 500,
                  }}
                >
                  {(h.weight_pct ?? 0).toFixed(1)}%
                </div>
              </div>
            ))}
          </div>

          {/* Factor scores from underlying holdings (when available). */}
          {(etfData.avg_quality_score != null ||
            etfData.avg_growth_score != null ||
            etfData.avg_value_score != null ||
            etfData.avg_momentum_score != null) && (
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fill, minmax(100px, 1fr))",
                gap: 8,
                marginTop: 16,
              }}
            >
              {[
                { label: "Quality", v: etfData.avg_quality_score },
                { label: "Growth", v: etfData.avg_growth_score },
                { label: "Value", v: etfData.avg_value_score },
                { label: "Momentum", v: etfData.avg_momentum_score },
              ]
                .filter((d) => d.v != null)
                .map(({ label, v }) => (
                  <div
                    key={label}
                    style={{
                      background: "rgba(255,255,255,0.04)",
                      borderRadius: 8,
                      padding: "10px 8px",
                      textAlign: "center",
                    }}
                  >
                    <div style={{ fontSize: "0.62rem", color: muted, marginBottom: 3 }}>
                      {label}
                    </div>
                    <div
                      style={{
                        fontSize: "0.92rem",
                        fontWeight: 700,
                        color: scoreColor((v! * 100)),
                      }}
                    >
                      {(v! * 100).toFixed(0)}
                    </div>
                  </div>
                ))}
              {etfData.pct_holdings_scored != null && (
                <div
                  style={{
                    background: "rgba(255,255,255,0.04)",
                    borderRadius: 8,
                    padding: "10px 8px",
                    textAlign: "center",
                  }}
                >
                  <div style={{ fontSize: "0.62rem", color: muted, marginBottom: 3 }}>
                    Coverage
                  </div>
                  <div style={{ fontSize: "0.92rem", fontWeight: 600, color: text }}>
                    {etfData.pct_holdings_scored.toFixed(0)}%
                  </div>
                </div>
              )}
            </div>
          )}
        </ResearchSection>
      )}

      {/* ── Bond profile (fixed-income ETFs only) ─────────────────── */}
      {isBond && (
        <ResearchSection id="etf_bond_profile" title="Bond Profile">
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fill, minmax(120px, 1fr))",
              gap: 10,
              marginBottom: 16,
            }}
          >
            {[
              {
                label: "Duration",
                value:
                  etfData.effective_duration != null
                    ? `${etfData.effective_duration.toFixed(2)} yr`
                    : "—",
              },
              {
                label: "Avg Maturity",
                value:
                  etfData.avg_maturity_years != null
                    ? `${etfData.avg_maturity_years.toFixed(1)} yr`
                    : "—",
              },
              { label: "YTM", value: pct(etfData.yield_to_maturity, 2) },
              { label: "Avg Coupon", value: pct(etfData.avg_coupon, 2) },
              {
                label: "Credit",
                value: etfData.credit_quality || "—",
              },
              {
                label: "Sub-type",
                value: etfData.bond_sub_type || "—",
              },
            ].map((m) => (
              <MetricTile key={m.label} label={m.label} value={m.value} />
            ))}
          </div>

          {etfData.bond_risk_narrative && (
            <div
              style={{
                padding: "10px 12px",
                background: "rgba(255,255,255,0.03)",
                border: `1px solid ${border}`,
                borderRadius: 8,
                fontSize: "0.82rem",
                color: text,
                lineHeight: 1.6,
                marginBottom: 14,
              }}
            >
              {etfData.bond_risk_narrative}
            </div>
          )}

          {(etfData.maturity_profile_json?.length ?? 0) > 0 && (
            <div style={{ marginTop: 8 }}>
              <div
                style={{
                  fontSize: "0.72rem",
                  color: muted,
                  fontWeight: 600,
                  marginBottom: 8,
                }}
              >
                Maturity Profile
              </div>
              {etfData.maturity_profile_json!.map((b) => (
                <div
                  key={b.bucket}
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 10,
                    padding: "5px 0",
                  }}
                >
                  <div style={{ width: 130, fontSize: "0.78rem", color: text }}>{b.bucket}</div>
                  <div
                    style={{
                      flex: 1,
                      height: 8,
                      background: "rgba(255,255,255,0.06)",
                      borderRadius: 4,
                      overflow: "hidden",
                    }}
                  >
                    <div
                      style={{
                        width: `${b.weight_pct ?? 0}%`,
                        height: "100%",
                        background: "var(--accent)",
                        borderRadius: 4,
                      }}
                    />
                  </div>
                  <div
                    style={{
                      width: 50,
                      fontSize: "0.75rem",
                      color: muted,
                      textAlign: "right",
                    }}
                  >
                    {(b.weight_pct ?? 0).toFixed(1)}%
                  </div>
                </div>
              ))}
            </div>
          )}

          {(etfData.rate_sensitivity_json?.length ?? 0) > 0 && (
            <div style={{ marginTop: 16 }}>
              <div
                style={{
                  fontSize: "0.72rem",
                  color: muted,
                  fontWeight: 600,
                  marginBottom: 8,
                }}
              >
                Rate Sensitivity (Δ price for parallel shock)
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 8 }}>
                {etfData.rate_sensitivity_json!.map((r) => (
                  <div
                    key={r.rate_change_bps}
                    style={{
                      background: "rgba(255,255,255,0.04)",
                      borderRadius: 8,
                      padding: "10px 8px",
                      textAlign: "center",
                    }}
                  >
                    <div style={{ fontSize: "0.62rem", color: muted }}>
                      {r.rate_change_bps > 0 ? "+" : ""}
                      {r.rate_change_bps} bps
                    </div>
                    <div
                      style={{
                        fontSize: "0.85rem",
                        fontWeight: 600,
                        color:
                          r.price_impact_pct >= 0 ? "var(--tone-good)" : "var(--tone-bad)",
                        marginTop: 3,
                      }}
                    >
                      {pct(r.price_impact_pct / 100)}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </ResearchSection>
      )}
    </div>
  );
}
