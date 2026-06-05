"use client";

import React, { useState, useEffect, useCallback } from "react";
import { watchlistGet, watchlistRemove, listSavedAnalyses, deleteSavedAnalysis } from "@/lib/client";
import { useWatchlist } from "@/providers/WatchlistProvider";

type Props = {
  onOpenSymbol: (symbol: string) => void;
};

/**
 * SavedView — starred symbols + saved analyses in one list.
 */
export function SavedView({ onOpenSymbol }: Props) {
  const [watchItems, setWatchItems] = useState<any[]>([]);
  const [savedAnalyses, setSavedAnalyses] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const { toggle: toggleWatch } = useWatchlist();

  const refresh = useCallback(() => {
    setLoading(true);
    Promise.all([
      watchlistGet().catch(() => null),
      listSavedAnalyses(50).catch(() => null),
    ]).then(([wl, sa]) => {
      const wItems = wl?.items || (Array.isArray(wl) ? wl : []);
      setWatchItems(wItems);
      setSavedAnalyses(Array.isArray(sa) ? sa : []);
    }).finally(() => setLoading(false));
  }, []);

  useEffect(() => { refresh(); }, [refresh]);

  useEffect(() => {
    const handler = () => refresh();
    window.addEventListener("watchlist-changed", handler);
    return () => window.removeEventListener("watchlist-changed", handler);
  }, [refresh]);

  if (loading) return <div style={{ padding: 20, color: "var(--muted)" }}>Loading saved...</div>;

  const hasAnything = watchItems.length > 0 || savedAnalyses.length > 0;

  if (!hasAnything) {
    return (
      <div style={{ padding: "32px 20px", color: "var(--muted)", fontSize: "0.82rem", textAlign: "center" }}>
        <div style={{ fontSize: "1.2rem", marginBottom: 8 }}>⭐</div>
        <div>No saved items yet.</div>
        <div style={{ fontSize: "0.74rem", marginTop: 4 }}>
          Star a symbol or press Cmd+S after an analysis to save it here.
        </div>
      </div>
    );
  }

  return (
    <div style={{ padding: "0 16px" }}>
      {/* Saved analyses */}
      {savedAnalyses.length > 0 && (
        <>
          <div style={{ fontSize: "0.64rem", fontWeight: 700, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.06em", padding: "12px 0 6px" }}>
            Saved analyses · {savedAnalyses.length}
          </div>
          {savedAnalyses.map((sa: any) => (
            <div
              key={sa.id}
              onClick={() => sa.symbol && onOpenSymbol(sa.symbol)}
              style={{
                display: "flex", alignItems: "center", gap: 8, padding: "8px 0",
                borderBottom: "1px solid var(--border-soft, var(--border))",
                cursor: sa.symbol ? "pointer" : "default",
                transition: "background 0.1s",
              }}
              onMouseEnter={(e) => { if (sa.symbol) e.currentTarget.style.background = "var(--accent-bg, rgba(26,143,212,0.05))"; }}
              onMouseLeave={(e) => { e.currentTarget.style.background = "transparent"; }}
            >
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ fontSize: "0.78rem", fontWeight: 600, color: "var(--text)" }}>{sa.title}</div>
                <div style={{ fontSize: "0.64rem", color: "var(--muted)", marginTop: 1 }}>
                  {sa.created_at ? new Date(sa.created_at).toLocaleDateString() : ""}
                  {sa.source && ` · ${sa.source}`}
                </div>
              </div>
              <button
                type="button"
                onClick={(e) => { e.stopPropagation(); deleteSavedAnalysis(sa.id).then(refresh).catch(() => {}); }}
                style={{ background: "transparent", border: "none", color: "var(--muted)", cursor: "pointer", fontSize: "0.68rem", padding: "2px" }}
                title="Remove"
              >
                ✕
              </button>
            </div>
          ))}
        </>
      )}

      {/* Starred symbols */}
      {watchItems.length > 0 && (
        <>
          <div style={{ fontSize: "0.64rem", fontWeight: 700, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.06em", padding: "12px 0 6px" }}>
            Starred symbols · {watchItems.length}
          </div>
          {watchItems.map((item: any) => {
            const sym = typeof item === "string" ? item : item.symbol;
            const price = item.price || item.current_price;
            const dayPct = item.day_change_pct;
            const verdict = item.analyst_view || item.verdict;
            const viewColor = verdict === "POSITIVE" ? "var(--tone-good)" : verdict === "NEGATIVE" ? "var(--tone-bad)" : "var(--muted)";

            return (
              <div
                key={sym}
                onClick={() => onOpenSymbol(sym)}
                style={{
                  display: "flex", alignItems: "center", gap: 8, padding: "8px 0",
                  borderBottom: "1px solid var(--border-soft, var(--border))",
                  cursor: "pointer", transition: "background 0.1s",
                }}
                onMouseEnter={(e) => { e.currentTarget.style.background = "var(--accent-bg, rgba(26,143,212,0.05))"; }}
                onMouseLeave={(e) => { e.currentTarget.style.background = "transparent"; }}
              >
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    toggleWatch(sym);
                    setWatchItems(prev => prev.filter(i => (typeof i === "string" ? i : i.symbol) !== sym));
                  }}
                  style={{ background: "transparent", border: "none", cursor: "pointer", fontSize: "0.82rem", color: "var(--accent, #1A8FD4)", padding: 0, flexShrink: 0 }}
                  title="Unstar"
                >★</button>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ display: "flex", alignItems: "baseline", gap: 6 }}>
                    <span style={{ fontWeight: 700, fontSize: "0.78rem", color: "var(--text)" }}>{sym}</span>
                    {verdict && <span style={{ fontSize: "0.62rem", fontWeight: 600, color: viewColor, textTransform: "uppercase" }}>{verdict}</span>}
                  </div>
                </div>
                <div style={{ textAlign: "right", flexShrink: 0 }}>
                  {price != null && <div style={{ fontSize: "0.74rem", fontWeight: 600, fontVariantNumeric: "tabular-nums", color: "var(--text)" }}>${typeof price === "number" ? price.toFixed(2) : price}</div>}
                  {dayPct != null && <div style={{ fontSize: "0.62rem", fontVariantNumeric: "tabular-nums", color: dayPct >= 0 ? "var(--tone-good)" : "var(--tone-bad)" }}>{dayPct >= 0 ? "+" : ""}{dayPct.toFixed(1)}%</div>}
                </div>
              </div>
            );
          })}
        </>
      )}
    </div>
  );
}
