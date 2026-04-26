"use client";

import { useState, useMemo } from "react";

type SplitRef = { ex_date: string; numerator: number; denominator: number };

type Holding = {
  symbol: string;
  sector?: string;
  mkt_price?: number;
  current_weight?: number;
  qty?: number;
  avg_cost?: number;
  mkt_value?: number;
  unrealized_pnl?: number;
  conviction?: number | null;
  // Phase 7.52 — backend tags this when no real LA verdict exists for
  // the symbol so the UI can hide the conviction badge instead of
  // rendering a misleading default. Values: "analyst" | "missing".
  conviction_basis?: string;
  analyst_action?: string;
  analyst_view_raw?: string;
  forensic_flag?: boolean;
  // Phase 7.33 — split-aware cost basis.
  avg_cost_adj?: number | null;
  splits_applied?: SplitRef[] | null;
  avg_cost_looks_presplit?: boolean | null;
  candidate_splits?: SplitRef[] | null;
  unrealized_pnl_pct_raw?: number | null;
};

type SortKey = "symbol" | "weight" | "pnl" | "conviction" | "value";
type SortDir = "asc" | "desc";

type Props = {
  holdings: Holding[];
  /** Called with the full holding object so the SymbolCard can render
   *  in held mode (position row, tax lots, edit/delete inline). */
  onOpenSymbol: (symbol: string, holding: Holding) => void;
  onAddLot?: (symbol: string) => void;
};

const fmtDollar = (v: number) =>
  `$${Math.abs(v).toLocaleString(undefined, { maximumFractionDigits: 0 })}`;

const fmtPct = (v: number) => `${(v).toFixed(1)}%`;

export function HoldingsTable({ holdings, onOpenSymbol, onAddLot }: Props) {
  const [sortKey, setSortKey] = useState<SortKey>("weight");
  const [sortDir, setSortDir] = useState<SortDir>("desc");

  const toggleSort = (key: SortKey) => {
    if (sortKey === key) {
      setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(key);
      setSortDir("desc");
    }
  };

  const sorted = useMemo(() => {
    const arr = [...holdings];
    const dir = sortDir === "asc" ? 1 : -1;
    arr.sort((a, b) => {
      switch (sortKey) {
        case "symbol":
          return dir * (a.symbol || "").localeCompare(b.symbol || "");
        case "weight":
          return dir * ((a.current_weight || 0) - (b.current_weight || 0));
        case "pnl":
          return dir * ((a.unrealized_pnl || 0) - (b.unrealized_pnl || 0));
        case "conviction":
          return dir * ((a.conviction || 0) - (b.conviction || 0));
        case "value":
          return dir * ((a.mkt_value || 0) - (b.mkt_value || 0));
        default:
          return 0;
      }
    });
    return arr;
  }, [holdings, sortKey, sortDir]);

  const arrow = (key: SortKey) =>
    sortKey === key ? (sortDir === "asc" ? " ▲" : " ▼") : "";

  const actionLabel = (action: string | undefined) => {
    if (!action) return null;
    if (action === "BUY") return { text: "BUY MORE", cls: "actionBuy" };
    if (action === "SELL") return { text: "TRIM", cls: "actionTrim" };
    if (action === "HOLD") return { text: "HOLD", cls: "actionHold" };
    return null;
  };

  return (
    <div className="holdingsTableWrap">
      <div className="holdingsTableScroll">
        <table className="holdingsTableFull">
          <thead>
            <tr>
              <th className="htTh htThLeft" onClick={() => toggleSort("symbol")}>
                Symbol{arrow("symbol")}
              </th>
              <th className="htTh htThRight">Price</th>
              <th className="htTh htThRight" onClick={() => toggleSort("weight")}>
                Weight{arrow("weight")}
              </th>
              <th className="htTh htThRight">Shares</th>
              <th className="htTh htThRight">Avg Cost</th>
              <th className="htTh htThRight" onClick={() => toggleSort("value")}>
                Value{arrow("value")}
              </th>
              <th className="htTh htThRight" onClick={() => toggleSort("pnl")}>
                G/L{arrow("pnl")}
              </th>
              <th className="htTh htThCenter" onClick={() => toggleSort("conviction")}>
                Conviction{arrow("conviction")}
              </th>
              <th className="htTh htThCenter">Action</th>
              {onAddLot && <th className="htTh htThCenter" style={{ width: 36 }} />}
            </tr>
          </thead>
          <tbody>
            {sorted.map((h) => {
              const weight = (h.current_weight || 0) / 100;
              const pnl = h.unrealized_pnl || 0;
              // Phase 7.33 — prefer split-adjusted cost for display.
              // Raw avg_cost shown as a strike-through fine-print when
              // an adjustment applies so audit is visible.
              const displayCost = h.avg_cost_adj ?? h.avg_cost;
              const costIsAdjusted =
                typeof h.avg_cost_adj === "number" && h.avg_cost_adj !== h.avg_cost;
              const pnlPct = displayCost && h.qty
                ? ((h.mkt_value || 0) / (displayCost * h.qty) - 1) * 100
                : null;
              // Phase 7.52 — only render the conviction badge when the
              // backend confirms it came from a real Lead Analyst run.
              // Symbols where conviction is null OR conviction_basis is
              // "missing" (under-covered) get a blank cell instead of a
              // misleading 50-ish default value.
              const hasRealConviction =
                h.conviction != null &&
                h.conviction > 0 &&
                h.conviction_basis !== "missing";
              const conv = hasRealConviction ? (h.conviction as number) : 0;
              const action = actionLabel(h.analyst_action);
              const presplitBadge = !costIsAdjusted && h.avg_cost_looks_presplit;

              return (
                <tr
                  key={h.symbol}
                  className="htRow"
                  onClick={() => onOpenSymbol(h.symbol, h)}
                >
                  <td className="htTd htTdSymbol">
                    <span className="htSymbol">{h.symbol}</span>
                    <span className="htSector">{h.sector || ""}</span>
                  </td>
                  <td className="htTd htTdRight">
                    {h.mkt_price ? `$${h.mkt_price.toFixed(2)}` : "—"}
                  </td>
                  <td className="htTd htTdRight">
                    <span className={weight > 0.15 ? "htWeightHigh" : ""}>
                      {fmtPct(weight * 100)}
                    </span>
                  </td>
                  <td className="htTd htTdRight">
                    {h.qty != null ? h.qty.toLocaleString() : "—"}
                  </td>
                  <td className="htTd htTdRight">
                    {displayCost ? (
                      <>
                        <span
                          title={
                            costIsAdjusted && h.splits_applied
                              ? `Split-adjusted from $${h.avg_cost?.toFixed(2)} after ${h.splits_applied
                                  .map((s) => `${s.numerator}:${s.denominator} on ${s.ex_date}`)
                                  .join(", ")}`
                              : undefined
                          }
                        >
                          ${displayCost.toFixed(2)}
                        </span>
                        {costIsAdjusted && (
                          <span
                            style={{
                              marginLeft: 6,
                              fontSize: "0.7em",
                              color: "var(--muted)",
                              textDecoration: "line-through",
                            }}
                          >
                            ${h.avg_cost?.toFixed(2)}
                          </span>
                        )}
                        {presplitBadge && (
                          <span
                            title={
                              h.candidate_splits && h.candidate_splits.length > 0
                                ? `Looks like pre-split cost. ${h.symbol} had a ${h.candidate_splits
                                    .map((s) => `${s.numerator}:${s.denominator} split on ${s.ex_date}`)
                                    .join(" and ")}. Open the position to confirm a purchase date.`
                                : "Looks like pre-split cost — open position to adjust."
                            }
                            onClick={(e) => e.stopPropagation()}
                            style={{
                              marginLeft: 6,
                              fontSize: "0.65em",
                              padding: "1px 5px",
                              borderRadius: 4,
                              background: "rgba(251, 191, 36, 0.14)",
                              color: "var(--tone-warn, #fbbf24)",
                              border: "1px solid rgba(251, 191, 36, 0.35)",
                              cursor: "help",
                              verticalAlign: "middle",
                            }}
                          >
                            Split?
                          </span>
                        )}
                      </>
                    ) : "—"}
                  </td>
                  <td className="htTd htTdRight">
                    {h.mkt_value ? fmtDollar(h.mkt_value) : "—"}
                  </td>
                  <td className={`htTd htTdRight ${pnl >= 0 ? "positive" : "negative"}`}>
                    {pnl >= 0 ? "+" : "-"}{fmtDollar(pnl)}
                    {pnlPct != null && (
                      <span className="htPnlPct">
                        {" "}({pnlPct >= 0 ? "+" : ""}{pnlPct.toFixed(1)}%)
                      </span>
                    )}
                  </td>
                  <td className="htTd htTdCenter">
                    {conv > 0 && (
                      <div className="htConvBar">
                        <div
                          className="htConvFill"
                          style={{ width: `${conv}%` }}
                        />
                        <span className="htConvLabel">{conv}</span>
                      </div>
                    )}
                  </td>
                  <td className="htTd htTdCenter">
                    {action && (
                      <span className={`htAction ${action.cls}`}>
                        {action.text}
                      </span>
                    )}
                  </td>
                  {onAddLot && (
                    <td className="htTd htTdCenter">
                      <button
                        className="htAddLot"
                        title="Add trade"
                        onClick={(e) => {
                          e.stopPropagation();
                          onAddLot(h.symbol);
                        }}
                      >
                        +
                      </button>
                    </td>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="htSummary">
        {holdings.length} positions
        {" · "}
        Total: {fmtDollar(holdings.reduce((s, h) => s + (h.mkt_value || 0), 0))}
      </div>
    </div>
  );
}
