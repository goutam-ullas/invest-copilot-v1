"use client";

import React, { useState, useEffect, useCallback } from "react";
import { portfolioEnrichedHoldings, watchlistGet, watchlistAdd, watchlistRemove } from "@/lib/client";
import { DraggableSymbolHandle } from "@/components/canvas/DraggableSymbol";

type BookTab = "positions" | "ideas" | "watchlist" | "saved";

type Props = {
  collapsed: boolean;
  onToggle: () => void;
  onOpenBoard: (symbol: string) => void;
  onAskDawo: (text: string) => void;
};

export function Book({ collapsed, onToggle, onOpenBoard, onAskDawo }: Props) {
  const [tab, setTab] = useState<BookTab>("positions");
  const [holdings, setHoldings] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    portfolioEnrichedHoldings()
      .then((r: any) => {
        if (!cancelled) {
          const h = Array.isArray(r) ? r : r?.holdings || [];
          setHoldings(h);
        }
      })
      .catch(() => {})
      .finally(() => { if (!cancelled) setLoading(false); });

    const onImport = () => {
      portfolioEnrichedHoldings()
        .then((r: any) => {
          const h = Array.isArray(r) ? r : r?.holdings || [];
          setHoldings(h);
        })
        .catch(() => {});
    };
    window.addEventListener("portfolio-imported", onImport);
    return () => { cancelled = true; window.removeEventListener("portfolio-imported", onImport); };
  }, []);

  if (collapsed) {
    return (
      <div style={{
        width: 48,
        flexShrink: 0,
        background: "var(--card)",
        borderLeft: "1px solid var(--border)",
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        paddingTop: 8,
        gap: 4,
      }}>
        <IconBtn icon={<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/></svg>} label="Positions" active={tab === "positions"} onClick={() => { setTab("positions"); onToggle(); }} />
        <IconBtn icon={<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M9.663 17h4.673M12 3v1m6.364 1.636l-.707.707M21 12h-1M4 12H3m3.343-5.657l-.707-.707m2.828 9.9a5 5 0 117.072 0l-.548.547A3.374 3.374 0 0014 18.469V19a2 2 0 11-4 0v-.531c0-.895-.356-1.754-.988-2.386l-.548-.547z"/></svg>} label="Ideas" active={tab === "ideas"} onClick={() => { setTab("ideas"); onToggle(); }} />
        <IconBtn icon={<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>} label="Watch" active={tab === "watchlist"} onClick={() => { setTab("watchlist"); onToggle(); }} />
        <IconBtn icon={<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><polyline points="17 21 17 13 7 13 7 21"/></svg>} label="Saved" active={tab === "saved"} onClick={() => { setTab("saved"); onToggle(); }} />
      </div>
    );
  }

  return (
    <div style={{
      width: 320,
      flexShrink: 0,
      background: "var(--card)",
      borderLeft: "1px solid var(--border)",
      display: "flex",
      flexDirection: "column",
      overflow: "hidden",
    }}>
      {/* Tab bar */}
      <div style={{
        display: "flex",
        alignItems: "center",
        borderBottom: "1px solid var(--border)",
        padding: "0 4px",
        height: 36,
        flexShrink: 0,
      }}>
        {(["positions", "ideas", "watchlist", "saved"] as BookTab[]).map((t) => (
          <button
            key={t}
            type="button"
            onClick={() => setTab(t)}
            style={{
              flex: 1,
              padding: "6px 0",
              background: "transparent",
              border: "none",
              borderBottom: tab === t ? "2px solid var(--accent)" : "2px solid transparent",
              fontSize: "0.68rem",
              fontWeight: 600,
              color: tab === t ? "var(--text)" : "var(--muted)",
              cursor: "pointer",
              fontFamily: "inherit",
              textTransform: "uppercase",
              letterSpacing: "0.04em",
            }}
          >
            {t === "positions" ? "Positions" : t === "ideas" ? "Ideas" : t === "watchlist" ? "Watchlist" : "Saved"}
          </button>
        ))}
        <button
          type="button"
          onClick={onToggle}
          style={{
            background: "transparent",
            border: "none",
            color: "var(--muted)",
            cursor: "pointer",
            padding: "4px",
            fontSize: "0.72rem",
            fontFamily: "inherit",
          }}
          title="Collapse"
        >
          ▸
        </button>
      </div>

      {/* Tab content */}
      <div style={{ flex: 1, overflow: "auto" }}>
        {tab === "positions" && (
          <PositionsContent
            holdings={holdings}
            loading={loading}
            onOpenBoard={onOpenBoard}
            onAskDawo={onAskDawo}
          />
        )}
        {tab === "ideas" && (
          <IdeasContent onOpenBoard={onOpenBoard} onAskDawo={onAskDawo} />
        )}
        {tab === "watchlist" && (
          <WatchlistContent onOpenBoard={onOpenBoard} onAskDawo={onAskDawo} />
        )}
        {tab === "saved" && (
          <div style={{ padding: 16, color: "var(--muted)", fontSize: "0.78rem", textAlign: "center" }}>
            Saved analyses will appear here. Pin results from the Terminal with Cmd+S.
          </div>
        )}
      </div>
    </div>
  );
}

function PositionsContent({ holdings, loading, onOpenBoard, onAskDawo }: {
  holdings: any[];
  loading: boolean;
  onOpenBoard: (s: string) => void;
  onAskDawo: (s: string) => void;
}) {
  if (loading) {
    return <div style={{ padding: 16, color: "var(--muted)", fontSize: "0.74rem" }}>Loading positions...</div>;
  }
  if (holdings.length === 0) {
    return (
      <div style={{ padding: 16, color: "var(--muted)", fontSize: "0.78rem", textAlign: "center" }}>
        No positions yet. Import your portfolio to get started.
      </div>
    );
  }

  const sorted = [...holdings].sort((a, b) => (b.mkt_value || 0) - (a.mkt_value || 0));
  const total = sorted.reduce((s, h) => s + (h.mkt_value || 0), 0);

  return (
    <div style={{ display: "flex", flexDirection: "column" }}>
      {sorted.map((h) => {
        const weight = total > 0 ? ((h.mkt_value || 0) / total * 100) : 0;
        const dayPct = h.day_change_pct || 0;
        const pnlPct = h.unrealized_pnl_pct || 0;
        return (
            <div
              key={h.symbol}
              style={{
                display: "flex",
                alignItems: "center",
                gap: 6,
                padding: "6px 12px",
                borderBottom: "1px solid var(--border-soft, var(--border))",
                cursor: "pointer",
                transition: "background 0.1s",
              }}
              onClick={() => onOpenBoard(h.symbol)}
              onMouseEnter={(e) => { e.currentTarget.style.background = "var(--accent-bg, rgba(26,143,212,0.06))"; }}
              onMouseLeave={(e) => { e.currentTarget.style.background = "transparent"; }}
            >
              <DraggableSymbolHandle symbol={h.symbol} source="book" />
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ display: "flex", alignItems: "baseline", gap: 4 }}>
                  <span style={{ fontWeight: 700, fontSize: "0.78rem", color: "var(--text)" }}>{h.symbol}</span>
                  <span style={{ fontSize: "0.62rem", color: "var(--muted)" }}>{weight.toFixed(1)}%</span>
                </div>
                <div style={{ fontSize: "0.64rem", color: "var(--muted)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {h.sector || ""}
                </div>
              </div>
              <div style={{ textAlign: "right", flexShrink: 0 }}>
                <div style={{ fontSize: "0.76rem", fontWeight: 600, fontVariantNumeric: "tabular-nums", color: "var(--text)" }}>
                  ${(h.mkt_value || 0).toLocaleString(undefined, { maximumFractionDigits: 0 })}
                </div>
                <div style={{
                  fontSize: "0.62rem",
                  fontVariantNumeric: "tabular-nums",
                  color: dayPct >= 0 ? "var(--tone-good)" : "var(--tone-bad)",
                }}>
                  {dayPct >= 0 ? "+" : ""}{dayPct.toFixed(1)}%
                </div>
              </div>
            </div>
        );
      })}
    </div>
  );
}

function WatchlistContent({ onOpenBoard, onAskDawo }: { onOpenBoard: (s: string) => void; onAskDawo: (s: string) => void }) {
  const [items, setItems] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [addInput, setAddInput] = useState("");

  const refresh = useCallback(() => {
    watchlistGet()
      .then((r: any) => { if (Array.isArray(r?.items)) setItems(r.items); else if (Array.isArray(r)) setItems(r); })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => { refresh(); }, [refresh]);

  const handleAdd = useCallback(() => {
    const sym = addInput.trim().toUpperCase();
    if (!sym) return;
    setAddInput("");
    watchlistAdd(sym).then(() => refresh()).catch(() => {});
  }, [addInput, refresh]);

  const handleRemove = useCallback((sym: string) => {
    watchlistRemove(sym).then(() => refresh()).catch(() => {});
  }, [refresh]);

  return (
    <div style={{ display: "flex", flexDirection: "column" }}>
      {/* Add symbol input */}
      <div style={{ display: "flex", gap: 4, padding: "8px 12px", borderBottom: "1px solid var(--border-soft, var(--border))" }}>
        <input
          type="text"
          value={addInput}
          onChange={(e) => setAddInput(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") handleAdd(); }}
          placeholder="Add symbol..."
          style={{
            flex: 1,
            background: "var(--input-bg, var(--bg))",
            border: "1px solid var(--border)",
            borderRadius: 5,
            padding: "3px 8px",
            fontSize: "0.72rem",
            color: "var(--text)",
            fontFamily: "inherit",
            outline: "none",
          }}
        />
        <button type="button" onClick={handleAdd} disabled={!addInput.trim()} style={{
          padding: "3px 8px", borderRadius: 5, fontSize: "0.68rem", fontWeight: 600,
          border: "1px solid var(--border)", background: "transparent",
          color: addInput.trim() ? "var(--text)" : "var(--muted)", cursor: "pointer", fontFamily: "inherit",
        }}>
          + Add
        </button>
      </div>

      {loading && <div style={{ padding: 16, color: "var(--muted)", fontSize: "0.74rem" }}>Loading...</div>}
      {!loading && items.length === 0 && (
        <div style={{ padding: 16, color: "var(--muted)", fontSize: "0.78rem", textAlign: "center" }}>
          No symbols on watchlist. Add tickers above to track them.
        </div>
      )}

      {items.map((item: any) => {
        const sym = item.symbol || item;
        const price = item.price || item.current_price;
        const dayPct = item.day_change_pct;
        const verdict = item.analyst_view || item.verdict;
        return (
            <div
              key={sym}
              style={{
                display: "flex", alignItems: "center", gap: 6, padding: "6px 12px",
                borderBottom: "1px solid var(--border-soft, var(--border))",
                cursor: "pointer", transition: "background 0.1s",
              }}
              onClick={() => onOpenBoard(sym)}
              onMouseEnter={(e) => { e.currentTarget.style.background = "var(--accent-bg, rgba(26,143,212,0.06))"; }}
              onMouseLeave={(e) => { e.currentTarget.style.background = "transparent"; }}
            >
              <div style={{ flex: 1, minWidth: 0 }}>
                <span style={{ fontWeight: 700, fontSize: "0.78rem", color: "var(--text)" }}>{sym}</span>
                {verdict && (
                  <span style={{
                    marginLeft: 6, fontSize: "0.58rem", fontWeight: 600, textTransform: "uppercase",
                    color: verdict === "POSITIVE" ? "var(--tone-good)" : verdict === "NEGATIVE" ? "var(--tone-bad)" : "var(--muted)",
                  }}>
                    {verdict}
                  </span>
                )}
              </div>
              <div style={{ textAlign: "right", flexShrink: 0 }}>
                {price != null && (
                  <div style={{ fontSize: "0.74rem", fontWeight: 600, fontVariantNumeric: "tabular-nums", color: "var(--text)" }}>
                    ${typeof price === "number" ? price.toFixed(2) : price}
                  </div>
                )}
                {dayPct != null && (
                  <div style={{ fontSize: "0.62rem", fontVariantNumeric: "tabular-nums", color: dayPct >= 0 ? "var(--tone-good)" : "var(--tone-bad)" }}>
                    {dayPct >= 0 ? "+" : ""}{dayPct.toFixed(1)}%
                  </div>
                )}
              </div>
              <button
                type="button"
                onClick={(e) => { e.stopPropagation(); handleRemove(sym); }}
                style={{ background: "transparent", border: "none", color: "var(--muted)", cursor: "pointer", fontSize: "0.68rem", padding: "2px" }}
                title="Remove"
              >
                ✕
              </button>
            </div>
        );
      })}
    </div>
  );
}

function IdeasContent({ onOpenBoard, onAskDawo }: { onOpenBoard: (s: string) => void; onAskDawo: (s: string) => void }) {
  const [ideas, setIdeas] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    (async () => {
      try {
        const { analystLatestBundle, analystLatest } = await import("@/lib/client");
        // Try bundle first (has ideas + rankings)
        let merged: any[] = [];
        try {
          const r = await analystLatestBundle(50, 20);
          const ideasArr = r?.ideas?.ideas || [];
          const rankingsArr = r?.rankings?.results || [];
          const seen = new Set<string>();
          for (const item of [...ideasArr, ...rankingsArr]) {
            const sym = item?.symbol;
            if (sym && !seen.has(sym)) {
              seen.add(sym);
              merged.push(item);
            }
          }
        } catch {
          // Fallback: simpler rankings-only endpoint
          try {
            const r2 = await analystLatest(50);
            merged = Array.isArray(r2?.results) ? r2.results : [];
          } catch {}
        }
        if (!cancelled) setIdeas(merged);
      } catch {}
      if (!cancelled) setLoading(false);
    })();
    return () => { cancelled = true; };
  }, []);

  if (loading) return <div style={{ padding: 16, color: "var(--muted)", fontSize: "0.74rem" }}>Loading ideas...</div>;
  if (ideas.length === 0) return <div style={{ padding: 16, color: "var(--muted)", fontSize: "0.78rem", textAlign: "center" }}>No ideas yet. Ask Dawo to screen for opportunities.</div>;

  return (
    <div style={{ display: "flex", flexDirection: "column" }}>
      {ideas.slice(0, 15).map((idea: any) => {
        const sym = idea.symbol;
        const view = idea.analyst_view || idea.view;
        const conviction = idea.conviction_score ?? idea.conviction;
        const note = idea.summary || idea.explanation_short || idea.thesis_short || idea.note || idea.why_now || "";
        const upside = idea.upside_pct;
        const viewColor = view === "POSITIVE" ? "var(--tone-good)" : view === "NEGATIVE" ? "var(--tone-bad)" : "var(--muted)";
        return (
          <div
            key={sym}
            style={{
              display: "flex", alignItems: "center", gap: 6, padding: "8px 12px",
              borderBottom: "1px solid var(--border-soft, var(--border))",
              cursor: "pointer", transition: "background 0.1s",
            }}
            onClick={() => onOpenBoard(sym)}
            onMouseEnter={(e) => { e.currentTarget.style.background = "var(--accent-bg, rgba(26,143,212,0.06))"; }}
            onMouseLeave={(e) => { e.currentTarget.style.background = "transparent"; }}
          >
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ display: "flex", alignItems: "baseline", gap: 6 }}>
                <span style={{ fontWeight: 700, fontSize: "0.78rem", color: "var(--text)" }}>{sym}</span>
                <span style={{ fontSize: "0.6rem", fontWeight: 600, color: viewColor, textTransform: "uppercase" }}>{view}</span>
                {conviction != null && <span style={{ fontSize: "0.58rem", color: "var(--muted)" }}>{conviction}%</span>}
                {upside != null && <span style={{ fontSize: "0.58rem", fontWeight: 600, color: upside >= 0 ? "var(--tone-good)" : "var(--tone-bad)" }}>{upside >= 0 ? "+" : ""}{typeof upside === "number" ? upside.toFixed(0) : upside}%</span>}
              </div>
              {note && <div style={{ fontSize: "0.64rem", color: "var(--muted)", marginTop: 2, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{note}</div>}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function IconBtn({ icon, label, active, onClick }: { icon: React.ReactNode; label: string; active: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={label}
      style={{
        width: 36,
        height: 36,
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        justifyContent: "center",
        gap: 1,
        background: active ? "var(--accent-bg)" : "transparent",
        border: "none",
        borderRadius: 6,
        cursor: "pointer",
        transition: "background 0.15s",
        color: active ? "var(--accent)" : "var(--muted)",
      }}
    >
      <span style={{ display: "flex", alignItems: "center", justifyContent: "center" }}>{icon}</span>
      <span style={{ fontSize: "0.46rem", fontWeight: 600, letterSpacing: "0.02em" }}>{label}</span>
    </button>
  );
}
