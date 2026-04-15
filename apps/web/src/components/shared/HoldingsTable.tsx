"use client";

import { useState, useMemo } from "react";

type Holding = {
  symbol: string;
  sector?: string;
  mkt_price?: number;
  current_weight?: number;
  qty?: number;
  avg_cost?: number;
  mkt_value?: number;
  unrealized_pnl?: number;
  conviction?: number;
  analyst_action?: string;
  analyst_view_raw?: string;
  forensic_flag?: boolean;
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
              const pnlPct = h.avg_cost && h.qty
                ? ((h.mkt_value || 0) / (h.avg_cost * h.qty) - 1) * 100
                : null;
              const conv = h.conviction || 0;
              const action = actionLabel(h.analyst_action);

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
                    {h.avg_cost ? `$${h.avg_cost.toFixed(2)}` : "—"}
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
