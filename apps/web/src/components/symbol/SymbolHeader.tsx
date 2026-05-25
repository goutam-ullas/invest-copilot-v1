"use client";

import {
  viewLabel, viewColor, convictionColor, convictionLabel,
  type HoldingSnapshot,
} from "@/lib/signals";
import { PositionActions } from "./PositionActions";
import { useWatchlist } from "@/providers/WatchlistProvider";

type Props = {
  symbol: string;
  name?: string | null;
  sector?: string | null;
  industry?: string | null;
  price?: number | null;
  dayChangePct?: number | null;
  view?: string | null;
  conviction?: number | null;
  /** Upside percent to the analyst base price target (e.g. 12.3 for +12.3%). */
  upsidePct?: number | null;
  /** Analyst base price target (dollars), shown alongside upsidePct. */
  targetPrice?: number | null;
  isEtf?: boolean;
  /** Sanitized position snapshot; when present, shows the held-mode second row. */
  holding?: HoldingSnapshot | null;
  /** Currency formatter from useFormat. */
  fmtC?: (n: number, cc?: any, opts?: any) => string;
  /** Called after a successful position edit/delete. */
  onRefresh?: () => void;
  /** Called after a successful delete (to dismiss the slide-over). */
  onClose?: () => void;
};

/**
 * Thin vertical separator rendered between logical field groups in Row 2
 * (price/day · view · upside · confidence). Kept as a local helper — it's
 * only used inside this header and has no reusable styling.
 */
function HeaderDivider() {
  return (
    <span
      aria-hidden="true"
      style={{
        display: "inline-block",
        width: 1,
        height: 24,
        background: "var(--border)",
        flexShrink: 0,
      }}
    />
  );
}

/**
 * The only sticky element in a SymbolCard. Shows identity, price, verdict,
 * and (when held) a second row with position snapshot.
 */
export function SymbolHeader({
  symbol, name, sector, industry,
  price, dayChangePct, view, conviction,
  upsidePct, targetPrice,
  isEtf, holding,
  fmtC, onRefresh, onClose,
}: Props) {
  const vLabel = view ? viewLabel(view) : null;
  const vColor = view ? viewColor(view) : "var(--muted)";
  const convLbl = conviction != null ? convictionLabel(conviction) : null;
  const convColor = conviction != null ? convictionColor(conviction) : "var(--muted)";

  const fmtMoney = (n: number | null, maxFrac = 0) => {
    if (n == null) return "\u2014";
    if (fmtC) return fmtC(n, undefined, { maximumFractionDigits: maxFrac });
    return `$${n.toLocaleString(undefined, { maximumFractionDigits: maxFrac })}`;
  };

  const held = holding != null && holding.qty != null;

  const { isWatched, toggle } = useWatchlist();
  const watched = isWatched(symbol);

  return (
    <div
      style={{
        position: "sticky",
        // Sits below the SymbolDetailScreen back-bar (top: 0, z 6). The back
        // bar owns the top strip; this header follows it when scrolled.
        top: 44,
        zIndex: 5,
        // Rendered inside .symbolDetailOverlay (24px horizontal padding on
        // desktop, 16px on mobile). No negative horizontal margin — the back
        // bar provides the visual full-width strip above us.
        margin: "4px 0 4px",
        padding: "14px 0 12px",
        // Translucent glass bar — reads as an "app bar" and keeps the panel
        // surface visible underneath when scrolling.
        background: "rgba(10, 10, 20, 0.88)",
        backdropFilter: "blur(12px)",
        WebkitBackdropFilter: "blur(12px)",
        borderBottom: "1px solid var(--border)",
      }}
    >
      {/* Row 1: Name + Symbol + ETF badge + sector (left) | Edit/Delete actions (right, held only) */}
      <div style={{
        display: "flex",
        alignItems: "flex-start",
        justifyContent: "space-between",
        gap: 12,
        marginBottom: 6,
      }}>
        <div style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap", minWidth: 0 }}>
          <span style={{ fontSize: "1.2rem", fontWeight: 800, color: "var(--text)", letterSpacing: "-0.02em" }}>
            {name || symbol}
          </span>
          {name && (
            <span style={{ fontSize: "0.82rem", fontWeight: 600, color: "var(--muted)" }}>({symbol})</span>
          )}
          {isEtf && (
            <span style={{
              fontSize: "0.6rem", fontWeight: 700,
              color: "var(--accent, #1A8FD4)",
              background: "rgba(26,143,212,0.12)",
              borderRadius: 4, padding: "2px 6px", letterSpacing: "0.04em",
            }}>ETF</span>
          )}
          <span style={{ fontSize: "0.72rem", color: "var(--muted)" }}>
            {[sector, industry].filter(Boolean).join(" \u00B7 ")}
          </span>
        </div>
        <div style={{ flexShrink: 0, display: "flex", alignItems: "center", gap: 8 }}>
          <button
            onClick={() => toggle(symbol)}
            title={watched ? "Remove from watchlist" : "Add to watchlist"}
            aria-label={watched ? "Remove from watchlist" : "Add to watchlist"}
            aria-pressed={watched}
            style={{
              background: "none",
              border: "none",
              cursor: "pointer",
              padding: 0,
              fontSize: "1.15rem",
              lineHeight: 1,
              color: watched ? "var(--accent, #1A8FD4)" : "var(--muted)",
              opacity: watched ? 1 : 0.7,
              transition: "opacity 0.15s, color 0.15s",
            }}
            onMouseEnter={(e) => { e.currentTarget.style.opacity = "1"; }}
            onMouseLeave={(e) => { e.currentTarget.style.opacity = watched ? "1" : "0.7"; }}
          >
            {watched ? "★" : "☆"}
          </button>
          {held && holding && (
            <PositionActions
              symbol={symbol}
              holding={holding}
              onRefresh={onRefresh}
              onClose={onClose}
            />
          )}
        </div>
      </div>

      {/* Row 2: Price + day change │ View │ Upside │ Confidence.
          Each logical group is separated by a thin vertical divider
          (`headerDivider` span) so the demarcation between fields is
          obvious — previously they were just 12px apart which made
          "UPSIDE +12% ($170) CONFIDENCE 85%" read as one run-on phrase.
          Labels ("VIEW", "UPSIDE", "CONFIDENCE") render as small muted
          uppercase tags so users can tell what "Neutral" / "85%"
          actually represent. */}
      <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
        {/* Market data group: price + day change */}
        {(price != null || dayChangePct != null) && (
          <span style={{ display: "inline-flex", alignItems: "baseline", gap: 8 }}>
            {price != null && (
              <span style={{ fontSize: "1.35rem", fontWeight: 700, color: "var(--text)" }}>
                ${price.toFixed(2)}
              </span>
            )}
            {dayChangePct != null && (
              <span
                style={{ display: "inline-flex", alignItems: "baseline", gap: 4 }}
                title={`Change in stock price since yesterday's close. ${
                  dayChangePct >= 0 ? "+" : ""
                }${dayChangePct.toFixed(2)}% today.`}
              >
                <span style={{
                  fontSize: "0.82rem", fontWeight: 600,
                  color: dayChangePct >= 0 ? "var(--tone-good)" : "var(--tone-bad)",
                }}>
                  {dayChangePct >= 0 ? "+" : ""}{dayChangePct.toFixed(2)}%
                </span>
                <span style={{
                  fontSize: "0.58rem", fontWeight: 700, color: "var(--muted)",
                  textTransform: "uppercase" as const, letterSpacing: "0.06em",
                }}>
                  today
                </span>
              </span>
            )}
          </span>
        )}
        {vLabel && (price != null || dayChangePct != null) && <HeaderDivider />}
        {vLabel && (
          <span
            title="Analyst valuation view for this symbol"
            style={{ display: "inline-flex", alignItems: "center", gap: 6 }}
          >
            <span style={{
              fontSize: "0.62rem", fontWeight: 700, color: "var(--muted)",
              textTransform: "uppercase" as const, letterSpacing: "0.06em",
            }}>
              View
            </span>
            <span style={{
              display: "inline-flex",
              padding: "4px 14px",
              borderRadius: 16,
              background: `${vColor}20`,
              border: `1px solid ${vColor}50`,
              color: vColor,
              fontSize: "0.74rem",
              fontWeight: 800,
              letterSpacing: "0.04em",
              textTransform: "uppercase" as const,
            }}>
              {vLabel}
            </span>
          </span>
        )}
        {upsidePct != null && vLabel && <HeaderDivider />}
        {upsidePct != null && (
          <span
            title="Percent move from current price to the 12-month price target. Horizon convention: sell-side standard."
            style={{ display: "inline-flex", alignItems: "center", gap: 6 }}
          >
            <span style={{
              fontSize: "0.62rem", fontWeight: 700, color: "var(--muted)",
              textTransform: "uppercase" as const, letterSpacing: "0.06em",
            }}>
              Base scenario vs current
            </span>
            <span style={{
              fontSize: "0.88rem", fontWeight: 700,
              color: upsidePct >= 0 ? "var(--tone-good)" : "var(--tone-bad)",
            }}>
              {upsidePct >= 0 ? "+" : ""}{upsidePct.toFixed(1)}%
              {targetPrice != null && (
                <span style={{ fontWeight: 500, color: "var(--muted)", marginLeft: 4 }}>
                  (${targetPrice.toFixed(0)})
                </span>
              )}
            </span>
          </span>
        )}
        {conviction != null && (upsidePct != null || vLabel) && <HeaderDivider />}
        {conviction != null && (
          <span
            title="Analyst confidence in the view above"
            style={{ display: "inline-flex", alignItems: "center", gap: 6 }}
          >
            <span style={{
              fontSize: "0.62rem", fontWeight: 700, color: "var(--muted)",
              textTransform: "uppercase" as const, letterSpacing: "0.06em",
            }}>
              Confidence
            </span>
            <span style={{ fontSize: "0.82rem", color: convColor, fontWeight: 700 }}>
              {conviction}%
              {convLbl && (
                <span style={{ fontWeight: 500, color: "var(--muted)", marginLeft: 4 }}>
                  ({convLbl})
                </span>
              )}
            </span>
          </span>
        )}
      </div>

      {/* Row 3: Position snapshot — held only */}
      {held && holding && (
        <div
          style={{
            display: "flex",
            gap: 14,
            fontSize: "0.78rem",
            color: "var(--muted)",
            flexWrap: "wrap",
            marginTop: 10,
            paddingTop: 10,
            borderTop: "1px solid var(--border)",
          }}
        >
          <span>
            <strong style={{ color: "var(--text)" }}>{holding.qty} shares</strong>
            {holding.avg_cost != null && (
              <span> @ {fmtMoney(holding.avg_cost, 2)}</span>
            )}
          </span>
          {holding.mkt_value != null && <span>{fmtMoney(holding.mkt_value, 0)} mkt</span>}
          {holding.unrealized_pnl != null && (
            <span style={{
              color: holding.unrealized_pnl >= 0 ? "var(--tone-good)" : "var(--tone-bad)",
              fontWeight: 600,
            }}>
              {holding.unrealized_pnl >= 0 ? "+" : ""}{fmtMoney(holding.unrealized_pnl, 0)}
              {holding.unrealized_pnl_pct != null && (
                <> ({holding.unrealized_pnl_pct >= 0 ? "+" : ""}{holding.unrealized_pnl_pct.toFixed(1)}%)</>
              )}
            </span>
          )}
          {holding.weight_pct != null && <span>{holding.weight_pct.toFixed(1)}% of portfolio</span>}
        </div>
      )}
    </div>
  );
}
