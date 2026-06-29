"use client";

import type { IpoResearch, IpoCalendarEntry } from "@/lib/types";
import { ChannelBadge } from "./ChannelBadge";
import { convictionColor, convictionLabel } from "@/lib/signals";
import { sanePrice } from "@/lib/format";

type Props = {
  research: IpoResearch;
  calendarEntry?: IpoCalendarEntry | null;
  onOpenResearch: (symbol: string) => void;
  onAskDawo?: (prompt: string) => void;
};

function pricingColor(v: string | null | undefined): string {
  if (!v) return "var(--muted)";
  const u = v.toUpperCase();
  if (u === "CHEAP") return "var(--tone-good)";
  if (u === "EXPENSIVE") return "var(--tone-bad)";
  return "var(--tone-warn, #fbbf24)";
}

function pricingBg(v: string | null | undefined): string {
  if (!v) return "var(--bg-inset)";
  const u = v.toUpperCase();
  if (u === "CHEAP") return "var(--tone-good-bg, rgba(34,197,94,0.10))";
  if (u === "EXPENSIVE") return "var(--tone-bad-bg, rgba(248,113,113,0.10))";
  return "var(--tone-warn-bg, rgba(251,191,36,0.10))";
}

function viewColor(v: string | null | undefined): string {
  if (!v) return "var(--muted)";
  const u = v.toUpperCase();
  if (u === "POSITIVE") return "var(--tone-good)";
  if (u === "NEGATIVE") return "var(--tone-bad)";
  return "var(--muted)";
}

function fmtDate(d: string | null | undefined): string {
  if (!d) return "TBD";
  try {
    return new Date(d + "T00:00:00").toLocaleDateString("en-US", { month: "short", day: "numeric" });
  } catch {
    return d;
  }
}

function fmtMoney(v: number | null | undefined): string {
  if (v == null) return "—";
  if (v >= 1e9) return `$${(v / 1e9).toFixed(1)}B`;
  if (v >= 1e6) return `$${(v / 1e6).toFixed(0)}M`;
  return `$${v.toFixed(0)}`;
}

function daysSince(dateStr: string | null | undefined): number | null {
  if (!dateStr) return null;
  try {
    const d = new Date(dateStr + "T00:00:00");
    const now = new Date();
    return Math.floor((now.getTime() - d.getTime()) / 86400000);
  } catch {
    return null;
  }
}

function daysUntil(dateStr: string | null | undefined): number | null {
  if (!dateStr) return null;
  try {
    const d = new Date(dateStr + "T00:00:00");
    const now = new Date();
    return Math.floor((d.getTime() - now.getTime()) / 86400000);
  } catch {
    return null;
  }
}

function ipoChannel(research: IpoResearch, cal?: IpoCalendarEntry | null): string {
  const days = daysSince(research.ipo_date);
  if (days == null || days < 0) return "ipo_upcoming";
  if (days <= 7) return "ipo_new";
  return "ipo_tracking";
}

function flagColor(s: string): string {
  return s === "good" ? "var(--tone-good)"
    : s === "bad" ? "var(--tone-bad)"
    : s === "warn" ? "var(--tone-warn)"
    : "var(--muted)";
}

function flagMark(s: string): string {
  return s === "good" ? "✓" : s === "bad" ? "✕" : s === "warn" ? "!" : "·";
}

export function IpoResearchCard({ research: r, calendarEntry: cal, onOpenResearch, onAskDawo }: Props) {
  const conv = r.conviction ?? null;
  const channel = ipoChannel(r, cal);
  const lockup = r.lockup_analysis;
  const lockupDays = lockup?.expiry_date ? daysUntil(lockup.expiry_date) : null;
  // P1 — S-1-derived DCF (reverse-DCF insight) + quality flags, persisted in
  // checklist_json by the IPO analyst.
  const ck = (r.checklist_json || {}) as Record<string, any>;
  const dcf = ck.ipo_dcf as any | undefined;
  const quality = ck.ipo_quality as any | undefined;
  const prePricing = !!ck.pre_pricing;
  const ftr = r.first_trade_range;

  // Stress-price sanity guard — discard scale-broken DCF outputs vs the best
  // available reference (last-trade snapshot → offer price). Pre-pricing names
  // have no reference, so sanePrice passes the value through untouched.
  const ipoRef = r.price_snapshot?.price ?? cal?.offer_price ?? null;
  const ipoFairValue =
    dcf && dcf.expected_price != null ? sanePrice(Number(dcf.expected_price), ipoRef) : null;
  const ipoBear =
    dcf && dcf.scenarios?.bear?.price != null ? sanePrice(Number(dcf.scenarios.bear.price), ipoRef) : null;
  const ipoBull =
    dcf && dcf.scenarios?.bull?.price != null ? sanePrice(Number(dcf.scenarios.bull.price), ipoRef) : null;

  return (
    <div
      role="button"
      tabIndex={0}
      onClick={() => onOpenResearch(r.symbol)}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onOpenResearch(r.symbol); }
      }}
      style={{
        background: "var(--card, #12121e)",
        border: "1px solid var(--border)",
        borderRadius: 14,
        padding: "18px 20px",
        cursor: "pointer",
        transition: "border-color 0.15s",
      }}
      onMouseEnter={(e) => (e.currentTarget.style.borderColor = "rgba(167,139,250,0.4)")}
      onMouseLeave={(e) => (e.currentTarget.style.borderColor = "var(--border)")}
    >
      {/* Header */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12, marginBottom: 8 }}>
        <div style={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <span style={{ fontSize: "0.95rem", fontWeight: 700, color: "var(--text)" }}>{r.symbol}</span>
            {cal?.exchange && (
              <span style={{ fontSize: "0.66rem", color: "var(--muted)", fontWeight: 500 }}>{cal.exchange}</span>
            )}
            {cal?.sector && (
              <span style={{ fontSize: "0.66rem", color: "var(--muted)" }}>{cal.sector}</span>
            )}
          </div>
          {(cal?.company_name || r.price_snapshot) && (
            <span style={{ fontSize: "0.72rem", color: "var(--muted)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
              {cal?.company_name || r.symbol}
            </span>
          )}
        </div>
        <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-end", gap: 2, flexShrink: 0 }}>
          <span style={{ fontSize: "0.55rem", color: "var(--muted)", letterSpacing: "0.06em", textTransform: "uppercase", fontWeight: 700 }}>
            IPO Date
          </span>
          <span style={{ fontSize: "0.82rem", fontWeight: 700, color: "var(--text)" }}>
            {fmtDate(r.ipo_date || cal?.ipo_date)}
          </span>
        </div>
      </div>

      {/* Channel badge */}
      <div style={{ marginBottom: 10 }}>
        <ChannelBadge channel={channel} />
      </div>

      {/* Pre-pricing notice — no S-1 + not yet priced → no valuation, monitoring only */}
      {prePricing && (
        <div style={{
          padding: "8px 10px", marginBottom: 10, borderRadius: 6,
          background: "var(--tone-warn-bg, rgba(250,204,21,0.08))",
          border: "1px solid var(--border)",
          fontSize: "0.72rem", color: "var(--text-2, var(--text))", lineHeight: 1.5,
        }}>
          <b style={{ color: "var(--text)" }}>Pre-S-1 · not yet priced.</b>{" "}
          No prospectus or offer price has been filed, so there&apos;s no basis to value it yet —
          Dawo is monitoring. The notes below are a qualitative watch, not a valuation.
        </div>
      )}

      {/* Pricing view badge */}
      {r.pricing_view && (
        <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 10 }}>
          <span style={{
            display: "inline-flex", alignItems: "center", gap: 4,
            fontSize: "0.68rem", fontWeight: 800, letterSpacing: "0.06em",
            padding: "3px 10px", borderRadius: 6,
            background: pricingBg(r.pricing_view),
            color: pricingColor(r.pricing_view),
            textTransform: "uppercase",
          }}>
            {r.pricing_view}
          </span>
          <span style={{ fontSize: "0.66rem", color: "var(--muted)" }}>pricing assessment</span>
        </div>
      )}

      {/* Three views row */}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 8, marginBottom: 12 }}>
        <ViewPill label="Pricing" value={r.pricing_view} colorFn={pricingColor} />
        <ViewPill label="First Trade" value={r.first_trade_view} colorFn={viewColor} />
        <ViewPill label="Post-Lockup" value={r.post_lockup_view} colorFn={viewColor} />
      </div>

      {/* First-trade range bar */}
      {ftr && (ftr.low_pct != null || ftr.mid_pct != null || ftr.high_pct != null) && (
        <div style={{ marginBottom: 12 }}>
          <div style={{ fontSize: "0.6rem", fontWeight: 700, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 4 }}>
            Expected first-trade range (vs offer)
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 6, height: 22 }}>
            <div style={{ flex: 1, background: "var(--bg-inset)", borderRadius: 4, height: 8, position: "relative", overflow: "hidden" }}>
              <div style={{
                position: "absolute",
                left: `${Math.max(0, Math.min(100, (ftr.low_pct ?? 0) / 1.5))}%`,
                right: `${Math.max(0, 100 - Math.min(100, (ftr.high_pct ?? 50) / 1.5))}%`,
                top: 0, bottom: 0,
                background: "rgba(167,139,250,0.3)",
                borderRadius: 4,
              }} />
              {ftr.mid_pct != null && (
                <div style={{
                  position: "absolute",
                  left: `${Math.max(0, Math.min(100, ftr.mid_pct / 1.5))}%`,
                  top: -2, width: 3, height: 12,
                  background: "#a78bfa",
                  borderRadius: 2,
                }} />
              )}
            </div>
            <div style={{ display: "flex", gap: 8, fontSize: "0.66rem", fontVariantNumeric: "tabular-nums", flexShrink: 0 }}>
              <span style={{ color: "var(--muted)" }}>+{ftr.low_pct?.toFixed(0)}%</span>
              {ftr.mid_pct != null && <span style={{ color: "#a78bfa", fontWeight: 700 }}>+{ftr.mid_pct.toFixed(0)}%</span>}
              <span style={{ color: "var(--muted)" }}>+{ftr.high_pct?.toFixed(0)}%</span>
            </div>
          </div>
        </div>
      )}

      {/* Thesis */}
      {r.thesis && (
        <p style={{
          fontSize: "0.78rem", color: "var(--text-2, var(--text))", lineHeight: 1.5,
          margin: "0 0 12px", height: "3.5rem", overflow: "hidden",
          display: "-webkit-box", WebkitLineClamp: 3, WebkitBoxOrient: "vertical" as const,
        }}>
          {r.thesis}
        </p>
      )}

      {/* Offer details */}
      {cal && (cal.offer_price || cal.price_range_low) && (
        <div style={{ display: "flex", gap: 16, marginBottom: 10, flexWrap: "wrap" }}>
          {cal.offer_price ? (
            <MiniStat label="Offer Price" value={`$${cal.offer_price.toFixed(2)}`} />
          ) : cal.price_range_low && cal.price_range_high ? (
            <MiniStat label="Price Range" value={`$${cal.price_range_low}–$${cal.price_range_high}`} />
          ) : null}
          {cal.total_raised_usd && <MiniStat label="Raised" value={fmtMoney(cal.total_raised_usd)} />}
          {cal.market_cap_at_ipo && <MiniStat label="Mkt Cap" value={fmtMoney(cal.market_cap_at_ipo)} />}
        </div>
      )}

      {/* Valuation vs peers */}
      {r.valuation_vs_peers && r.valuation_vs_peers.implied_ps != null && (
        <div style={{
          display: "flex", gap: 12, padding: "8px 10px", marginBottom: 10,
          background: "var(--bg-inset)", borderRadius: 6, border: "1px solid var(--border)",
          fontSize: "0.72rem", color: "var(--text-2, var(--text))",
        }}>
          <span>P/S: <b style={{ color: "var(--text)" }}>{r.valuation_vs_peers.implied_ps.toFixed(1)}x</b></span>
          {r.valuation_vs_peers.peer_median_ps != null && (
            <span>Peers: <b style={{ color: "var(--text)" }}>{r.valuation_vs_peers.peer_median_ps.toFixed(1)}x</b></span>
          )}
          {r.valuation_vs_peers.premium_pct != null && (
            <span style={{ color: r.valuation_vs_peers.premium_pct > 20 ? "var(--tone-bad)" : r.valuation_vs_peers.premium_pct < -10 ? "var(--tone-good)" : "var(--muted)" }}>
              {r.valuation_vs_peers.premium_pct >= 0 ? "+" : ""}{r.valuation_vs_peers.premium_pct.toFixed(0)}% vs peers
            </span>
          )}
        </div>
      )}

      {/* S-1 DCF — reverse-DCF insight (the honest signal for optionality names) */}
      {dcf && dcf.reverse_dcf_implied_growth != null && (
        <div style={{
          padding: "8px 10px", marginBottom: 10, background: "var(--bg-inset)",
          borderRadius: 6, border: "1px solid var(--border)",
          fontSize: "0.72rem", color: "var(--text-2, var(--text))",
        }}>
          <div style={{ fontSize: "0.6rem", fontWeight: 700, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 4 }}>
            Reverse DCF — what&apos;s priced in
          </div>
          <div>
            Price implies <b style={{ color: "var(--text)" }}>~{Math.round(dcf.reverse_dcf_implied_growth * 100)}% sustained revenue growth</b>
            {dcf.assumptions?.start_revenue_growth != null && (
              <> vs ~{Math.round(dcf.assumptions.start_revenue_growth * 100)}% reported</>
            )}.
          </div>
          {dcf.dcf_reliability === "low" ? (
            <div style={{ marginTop: 3, color: "var(--muted)", fontSize: "0.66rem" }}>
              A conventional DCF can&apos;t value this name (pre-profitable / optionality) — you&apos;re paying for growth, not current cash flows.
            </div>
          ) : ipoFairValue != null ? (
            <div style={{ marginTop: 3, color: "var(--muted)", fontSize: "0.66rem" }}>
              Model fair value ~${ipoFairValue.toFixed(2)}
              {ipoBear != null && ipoBull != null && (
                <> (bear ${ipoBear.toFixed(2)} / bull ${ipoBull.toFixed(2)})</>
              )}.
            </div>
          ) : null}
        </div>
      )}

      {/* S-1 quality flags */}
      {quality && Array.isArray(quality.flags) && quality.flags.length > 0 && (
        <div style={{
          padding: "8px 10px", marginBottom: 10, background: "var(--bg-inset)",
          borderRadius: 6, border: "1px solid var(--border)",
        }}>
          <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 6 }}>
            <span style={{ fontSize: "0.6rem", fontWeight: 700, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.06em" }}>
              S-1 quality
            </span>
            {quality.band && (
              <span style={{
                fontSize: "0.58rem", fontWeight: 700, padding: "1px 6px", borderRadius: 4,
                textTransform: "uppercase", letterSpacing: "0.04em",
                background: quality.band === "WEAK" ? "var(--tone-bad-bg, rgba(248,113,113,0.1))" : quality.band === "SOLID" ? "var(--tone-good-bg, rgba(74,222,128,0.1))" : "var(--bg-inset)",
                color: quality.band === "WEAK" ? "var(--tone-bad)" : quality.band === "SOLID" ? "var(--tone-good)" : "var(--tone-warn)",
              }}>
                {quality.band}
              </span>
            )}
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
            {quality.flags.map((fl: any, i: number) => (
              <div key={i} style={{ display: "flex", gap: 6, fontSize: "0.68rem", color: "var(--text-2, var(--text))" }}>
                <span style={{ color: flagColor(fl.status), fontWeight: 700, flexShrink: 0 }}>{flagMark(fl.status)}</span>
                <span><b style={{ color: "var(--text)" }}>{fl.label}:</b> {fl.note}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Lockup countdown */}
      {lockup && (
        <div style={{
          display: "flex", alignItems: "center", gap: 8, padding: "8px 10px",
          background: "var(--bg-inset)", borderRadius: 6, border: "1px solid var(--border)",
          marginBottom: 10,
        }}>
          <span style={{ fontSize: "0.6rem", fontWeight: 700, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.06em" }}>
            Lockup
          </span>
          {lockupDays != null && lockupDays > 0 ? (
            <span style={{ fontSize: "0.78rem", fontWeight: 700, color: lockup.risk_level === "HIGH" ? "var(--tone-bad)" : "var(--text)" }}>
              {lockupDays}d remaining
            </span>
          ) : lockupDays != null && lockupDays <= 0 ? (
            <span style={{ fontSize: "0.78rem", fontWeight: 700, color: "var(--tone-warn)" }}>Expired</span>
          ) : null}
          {lockup.shares_pct != null && (
            <span style={{ fontSize: "0.66rem", color: "var(--muted)" }}>
              {lockup.shares_pct.toFixed(0)}% float expansion
            </span>
          )}
          {lockup.risk_level && (
            <span style={{
              fontSize: "0.58rem", fontWeight: 700, padding: "1px 6px", borderRadius: 4,
              background: lockup.risk_level === "HIGH" ? "var(--tone-bad-bg, rgba(248,113,113,0.1))" : "var(--bg-inset)",
              color: lockup.risk_level === "HIGH" ? "var(--tone-bad)" : lockup.risk_level === "MEDIUM" ? "var(--tone-warn)" : "var(--tone-good)",
              textTransform: "uppercase", letterSpacing: "0.04em",
            }}>
              {lockup.risk_level} risk
            </span>
          )}
        </div>
      )}

      {/* Conviction bar */}
      {conv != null && (
        <div style={{ display: "flex", alignItems: "center", gap: 8, margin: "8px 0" }}>
          <span style={{ fontSize: "0.6rem", color: "var(--muted)", letterSpacing: "0.06em", textTransform: "uppercase", fontWeight: 700, minWidth: 56 }}>
            Conviction
          </span>
          <div style={{ flex: 1, background: "var(--bg-inset)", borderRadius: 3, height: 6, overflow: "hidden" }}>
            <div style={{ width: `${Math.max(0, Math.min(100, conv))}%`, background: convictionColor(conv), height: "100%", borderRadius: 3 }} />
          </div>
          <span style={{ fontSize: "0.72rem", fontWeight: 700, color: convictionColor(conv), minWidth: 28 }}>{conv}%</span>
          <span style={{ fontSize: "0.6rem", color: convictionColor(conv), fontWeight: 600, textTransform: "uppercase" }}>{convictionLabel(conv)}</span>
        </div>
      )}

      {/* Actions */}
      <div style={{ display: "flex", gap: 6, marginTop: 12, flexWrap: "wrap" }}>
        <span
          onClick={(e) => { e.stopPropagation(); onOpenResearch(r.symbol); }}
          style={{ fontSize: "0.72rem", fontWeight: 700, color: "#a78bfa", cursor: "pointer" }}
        >
          Research &rarr;
        </span>
        {onAskDawo && (
          <span
            role="button"
            onClick={(e) => { e.stopPropagation(); onAskDawo(`Tell me about the ${r.symbol} IPO. Is it fairly priced? What are the lockup risks?`); }}
            style={{ fontSize: "0.68rem", fontWeight: 600, color: "var(--muted)", cursor: "pointer", opacity: 0.7 }}
            onMouseEnter={(e) => { (e.target as HTMLElement).style.opacity = "1"; }}
            onMouseLeave={(e) => { (e.target as HTMLElement).style.opacity = "0.7"; }}
          >
            Ask about IPO
          </span>
        )}
      </div>
    </div>
  );
}

function ViewPill({ label, value, colorFn }: { label: string; value: string | null | undefined; colorFn: (v: string | null | undefined) => string }) {
  return (
    <div style={{
      display: "flex", flexDirection: "column", alignItems: "center", gap: 2,
      padding: "6px 4px", borderRadius: 6,
      background: "var(--bg-inset)", border: "1px solid var(--border)",
    }}>
      <span style={{ fontSize: "0.55rem", fontWeight: 700, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.06em" }}>
        {label}
      </span>
      <span style={{ fontSize: "0.68rem", fontWeight: 800, color: value ? colorFn(value) : "var(--muted)" }}>
        {value || "—"}
      </span>
    </div>
  );
}

function MiniStat({ label, value }: { label: string; value: string }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 1 }}>
      <span style={{ fontSize: "0.55rem", fontWeight: 700, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.06em" }}>
        {label}
      </span>
      <span style={{ fontSize: "0.78rem", fontWeight: 700, color: "var(--text)", fontVariantNumeric: "tabular-nums" }}>
        {value}
      </span>
    </div>
  );
}
