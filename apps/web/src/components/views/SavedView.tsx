"use client";

import React, { useState, useEffect, useCallback } from "react";
import { watchlistGet, watchlistRemove } from "@/lib/client";
import { useWatchlist } from "@/providers/WatchlistProvider";

type Props = {
  onOpenSymbol: (symbol: string) => void;
};

/**
 * SavedView — shows starred/watched symbols.
 * Star a symbol anywhere (Ideas card, Board) → it appears here.
 */
export function SavedView({ onOpenSymbol }: Props) {
  const [items, setItems] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const { toggle: toggleWatch } = useWatchlist();

  const refresh = useCallback(() => {
    watchlistGet()
      .then((r: any) => {
        const list = r?.items || (Array.isArray(r) ? r : []);
        setItems(list);
      })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => { refresh(); }, [refresh]);

  // Re-fetch when watchlist changes (star toggled elsewhere)
  useEffect(() => {
    const handler = () => refresh();
    window.addEventListener("watchlist-changed", handler);
    return () => window.removeEventListener("watchlist-changed", handler);
  }, [refresh]);

  if (loading) return <div style={{ padding: 20, color: "var(--muted)" }}>Loading saved...</div>;

  if (items.length === 0) {
    return (
      <div style={{ padding: "32px 20px", color: "var(--muted)", fontSize: "0.82rem", textAlign: "center" }}>
        <div style={{ fontSize: "1.2rem", marginBottom: 8 }}>⭐</div>
        <div>No saved symbols yet.</div>
        <div style={{ fontSize: "0.74rem", marginTop: 4 }}>
          Star any symbol from Ideas or the Board to save it here.
        </div>
      </div>
    );
  }

  return (
    <div style={{ padding: "0 16px" }}>
      <div style={{ fontSize: "0.68rem", fontWeight: 700, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.06em", padding: "12px 0 8px" }}>
        Saved · {items.length} symbols
      </div>
      {items.map((item: any) => {
        const sym = typeof item === "string" ? item : item.symbol;
        const price = item.price || item.current_price;
        const dayPct = item.day_change_pct;
        const verdict = item.analyst_view || item.verdict;
        const notes = item.notes;
        const viewColor = verdict === "POSITIVE" ? "var(--tone-good)" : verdict === "NEGATIVE" ? "var(--tone-bad)" : "var(--muted)";

        return (
          <div
            key={sym}
            onClick={() => onOpenSymbol(sym)}
            style={{
              display: "flex", alignItems: "center", gap: 10, padding: "10px 0",
              borderBottom: "1px solid var(--border-soft, var(--border))",
              cursor: "pointer", transition: "background 0.1s",
            }}
            onMouseEnter={(e) => { e.currentTarget.style.background = "var(--accent-bg, rgba(26,143,212,0.05))"; }}
            onMouseLeave={(e) => { e.currentTarget.style.background = "transparent"; }}
          >
            {/* Star icon */}
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                toggleWatch(sym);
                // Remove from local list immediately
                setItems(prev => prev.filter(i => (typeof i === "string" ? i : i.symbol) !== sym));
              }}
              style={{
                background: "transparent", border: "none", cursor: "pointer",
                fontSize: "0.82rem", color: "var(--accent, #1A8FD4)", padding: 0, flexShrink: 0,
              }}
              title="Remove from saved"
            >
              ★
            </button>

            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ display: "flex", alignItems: "baseline", gap: 6 }}>
                <span style={{ fontWeight: 700, fontSize: "0.84rem", color: "var(--text)" }}>{sym}</span>
                {verdict && (
                  <span style={{ fontSize: "0.62rem", fontWeight: 600, color: viewColor, textTransform: "uppercase" }}>
                    {verdict}
                  </span>
                )}
              </div>
              {notes && <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 2 }}>{notes}</div>}
            </div>

            <div style={{ textAlign: "right", flexShrink: 0 }}>
              {price != null && (
                <div style={{ fontSize: "0.78rem", fontWeight: 600, fontVariantNumeric: "tabular-nums", color: "var(--text)" }}>
                  ${typeof price === "number" ? price.toFixed(2) : price}
                </div>
              )}
              {dayPct != null && (
                <div style={{ fontSize: "0.64rem", fontVariantNumeric: "tabular-nums", color: dayPct >= 0 ? "var(--tone-good)" : "var(--tone-bad)" }}>
                  {dayPct >= 0 ? "+" : ""}{dayPct.toFixed(1)}%
                </div>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}
