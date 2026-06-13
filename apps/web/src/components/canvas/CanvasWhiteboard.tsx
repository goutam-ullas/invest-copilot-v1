"use client";

import React, { useState, useCallback, useEffect, useRef, type ReactNode } from "react";
import { useDroppable } from "@dnd-kit/core";
import { usePanelCommand } from "@/providers/PanelCommandProvider";
import { CanvasPanel } from "./CanvasPanel";
import { CanvasCard } from "./CanvasCard";

// Panel width hints for 2-column grid
const PANEL_WIDTH: Record<string, "full" | "half"> = {
  stress_test: "full",
  monte_carlo_simulation: "full",
  natural_language_screen: "full",
  compare_symbols: "full",
  get_la_verdict: "full",
  portfolio_summary: "full",
  portfolio_what_if: "full",
  quick_dcf: "full",
  valuation_deep_dive: "full",
  historical_scenario_replay: "full",
  options_deep_dive: "full",
  concentration_analysis: "half",
  factor_attribution: "half",
  forensic_check: "half",
  position_sizing: "half",
  estimate_momentum: "half",
  peer_comparison: "half",
  get_opportunities: "full",
};

export type CanvasItem = {
  id: string;
  symbol: string;
  source: string;
  data: any | null;
  expanded: boolean;
};

type Props = {
  onAskDawo?: (text: string) => void;
  onOpenResearch?: (symbol: string) => void;
};

/**
 * CanvasWhiteboard — the persistent analytical workspace.
 * Combines tool result panels (from chat) with user-added CanvasCards.
 * Minimal black/white Bloomberg aesthetic.
 */
export function CanvasWhiteboard({ onAskDawo, onOpenResearch }: Props) {
  const { canvasPanels, dispatch } = usePanelCommand();
  const [canvasItems, setCanvasItems] = useState<CanvasItem[]>(() => {
    if (typeof window === "undefined") return [];
    try {
      const saved = localStorage.getItem("dawo_canvas_items");
      return saved ? JSON.parse(saved) : [];
    } catch { return []; }
  });

  const activePanels = canvasPanels.filter(p => !p.minimized);
  const { setNodeRef: setDropRef, isOver } = useDroppable({ id: "canvas-drop-zone" });

  // Persist canvas items
  useEffect(() => {
    localStorage.setItem("dawo_canvas_items", JSON.stringify(canvasItems));
  }, [canvasItems]);

  const addItem = useCallback((symbol: string, source: string) => {
    setCanvasItems(prev => {
      if (prev.some(i => i.symbol === symbol)) return prev; // no duplicates
      return [...prev, { id: `card_${symbol}_${Date.now()}`, symbol, source, data: null, expanded: false }];
    });
  }, []);

  const removeItem = useCallback((id: string) => {
    setCanvasItems(prev => prev.filter(i => i.id !== id));
  }, []);

  const expandItem = useCallback((id: string) => {
    setCanvasItems(prev => prev.map(i => i.id === id ? { ...i, expanded: !i.expanded } : i));
  }, []);

  // Expose addItem globally so drag-drop and other surfaces can use it
  useEffect(() => {
    (window as any).__dawoCanvasAddItem = addItem;
    return () => { delete (window as any).__dawoCanvasAddItem; };
  }, [addItem]);

  const isEmpty = activePanels.length === 0 && canvasItems.length === 0;

  return (
    <div style={{
      height: "100%",
      display: "flex",
      flexDirection: "column",
      background: "var(--bg)",
      color: "var(--text)",
      overflow: "hidden",
    }}>
      {/* Header strip */}
      <div style={{
        display: "flex",
        alignItems: "center",
        gap: 8,
        padding: "4px 12px",
        borderBottom: "1px solid var(--border)",
        height: 28,
        flexShrink: 0,
      }}>
        <span style={{
          fontSize: "0.6rem",
          fontWeight: 700,
          letterSpacing: "0.08em",
          textTransform: "uppercase",
          color: "var(--muted)",
        }}>
          Canvas
        </span>
        {(activePanels.length > 0 || canvasItems.length > 0) && (
          <span style={{ fontSize: "0.6rem", color: "var(--muted)" }}>
            {activePanels.length + canvasItems.length} items
          </span>
        )}
        {activePanels.length > 0 && (
          <button
            type="button"
            onClick={() => dispatch({ action: "dismiss_active" })}
            style={{
              marginLeft: "auto",
              background: "transparent",
              border: "1px solid var(--border-strong)",
              borderRadius: 4,
              padding: "1px 6px",
              fontSize: "0.58rem",
              fontWeight: 600,
              color: "var(--text-2)",
              cursor: "pointer",
              fontFamily: "inherit",
            }}
          >
            Clear panels
          </button>
        )}
        {canvasItems.length > 0 && (
          <button
            type="button"
            onClick={() => setCanvasItems([])}
            style={{
              marginLeft: activePanels.length > 0 ? 0 : "auto",
              background: "transparent",
              border: "1px solid var(--border-strong)",
              borderRadius: 4,
              padding: "1px 6px",
              fontSize: "0.58rem",
              fontWeight: 600,
              color: "var(--text-2)",
              cursor: "pointer",
              fontFamily: "inherit",
            }}
          >
            Clear cards
          </button>
        )}
      </div>

      {/* Scrollable content — drop zone */}
      <div ref={setDropRef} style={{
        flex: 1,
        overflow: "auto",
        padding: 8,
        outline: isOver ? "2px dashed var(--accent)" : undefined,
        outlineOffset: -2,
        transition: "outline 0.15s",
      }}>
        {isEmpty ? (
          <div style={{
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
            height: "100%",
            minHeight: 120,
            gap: 8,
          }}>
            <div style={{ color: "var(--muted)", fontSize: "0.84rem" }}>
              Drag stocks from Portfolio or Ideas to analyze
            </div>
            <div style={{ color: "var(--text-2)", fontSize: "0.72rem" }}>
              or ask the Analyst below
            </div>
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {/* User-added canvas cards (mini widgets) */}
            {canvasItems.length > 0 && (
              <div style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fill, minmax(180px, 1fr))",
                gap: 8,
              }}>
                {canvasItems.map(item => (
                  <CanvasCard
                    key={item.id}
                    item={item}
                    onRemove={removeItem}
                    onExpand={expandItem}
                    onAskDawo={onAskDawo}
                  />
                ))}
              </div>
            )}

            {/* Tool result panels from chat */}
            {activePanels.length > 0 && (
              <div style={{
                display: "grid",
                gridTemplateColumns: typeof window !== "undefined" && window.innerWidth > 1400 && activePanels.length > 1 ? "1fr 1fr" : "1fr",
                gap: 8,
              }}>
                {activePanels.map(panel => (
                  <div key={panel.id} style={{
                    gridColumn: PANEL_WIDTH[panel.tool] === "full" ? "1 / -1" : undefined,
                  }}>
                    <CanvasPanel
                      panel={panel}
                      onAskDawo={onAskDawo}
                      onOpenResearch={onOpenResearch}
                    />
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
