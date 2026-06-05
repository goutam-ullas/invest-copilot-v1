"use client";

import React, { useState, useCallback, useEffect } from "react";
import { useDroppable } from "@dnd-kit/core";
import { CanvasCard } from "./CanvasCard";
import type { CanvasItem } from "./CanvasWhiteboard";

type Props = {
  onAskDawo?: (text: string) => void;
};

/**
 * PinnedCardsStrip — horizontal row of drag-dropped mini analysis cards.
 * Sits above the chat stream in the unified panel. Sticky, always visible.
 * Drop zone for stocks dragged from Portfolio/Ideas side panels.
 */
export function PinnedCardsStrip({ onAskDawo }: Props) {
  const [items, setItems] = useState<CanvasItem[]>(() => {
    if (typeof window === "undefined") return [];
    try {
      const saved = localStorage.getItem("dawo_canvas_items");
      return saved ? JSON.parse(saved) : [];
    } catch { return []; }
  });

  // Persist
  useEffect(() => {
    localStorage.setItem("dawo_canvas_items", JSON.stringify(items));
  }, [items]);

  const addItem = useCallback((symbol: string, source: string) => {
    setItems(prev => {
      if (prev.some(i => i.symbol === symbol)) return prev;
      return [...prev, { id: `pin_${symbol}_${Date.now()}`, symbol, source, data: null, expanded: false }];
    });
  }, []);

  const removeItem = useCallback((id: string) => {
    setItems(prev => prev.filter(i => i.id !== id));
  }, []);

  const expandItem = useCallback((id: string) => {
    setItems(prev => prev.map(i => i.id === id ? { ...i, expanded: !i.expanded } : i));
  }, []);

  // Expose addItem globally for drag-drop bridge
  useEffect(() => {
    (window as any).__dawoCanvasAddItem = addItem;
    return () => { delete (window as any).__dawoCanvasAddItem; };
  }, [addItem]);

  const { setNodeRef, isOver } = useDroppable({ id: "canvas-drop-zone" });

  const hasExpanded = items.some(i => i.expanded);

  if (items.length === 0) {
    return (
      <div
        ref={setNodeRef}
        style={{
          padding: "8px 12px",
          borderBottom: "1px solid #1a1a1a",
          background: "#0a0a0a",
          flexShrink: 0,
          fontSize: "0.74rem",
          color: "#333",
          textAlign: "center",
          outline: isOver ? "2px dashed rgba(26,143,212,0.5)" : undefined,
          outlineOffset: -2,
          transition: "outline 0.15s, color 0.15s",
          ...(isOver ? { color: "#666" } : {}),
        }}
      >
        {isOver ? "Drop here to analyze" : "Drag stocks here from Portfolio or Ideas"}
      </div>
    );
  }

  return (
    <div
      ref={setNodeRef}
      style={{
        padding: "6px 8px",
        borderBottom: "1px solid #1a1a1a",
        background: "#0a0a0a",
        flexShrink: 0,
        outline: isOver ? "2px dashed rgba(26,143,212,0.5)" : undefined,
        outlineOffset: -2,
        overflow: "hidden",
      }}
    >
      {/* Horizontal row of compact cards */}
      {!hasExpanded && (
        <div style={{
          display: "flex",
          gap: 6,
          overflowX: "auto",
          paddingBottom: 2,
        }}>
          {items.map(item => (
            <div key={item.id} style={{ flexShrink: 0, width: 180 }}>
              <CanvasCard
                item={item}
                onRemove={removeItem}
                onExpand={expandItem}
                onAskDawo={onAskDawo}
              />
            </div>
          ))}
        </div>
      )}

      {/* Expanded card takes full width */}
      {hasExpanded && (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          {/* Collapsed chips for non-expanded */}
          <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
            {items.filter(i => !i.expanded).map(item => (
              <button
                key={item.id}
                type="button"
                onClick={() => expandItem(item.id)}
                style={{
                  padding: "2px 8px",
                  borderRadius: 4,
                  fontSize: "0.68rem",
                  fontWeight: 600,
                  border: "1px solid #333",
                  background: "#111",
                  color: "#999",
                  cursor: "pointer",
                  fontFamily: "inherit",
                }}
              >
                {item.symbol}
              </button>
            ))}
          </div>
          {/* Expanded cards */}
          {items.filter(i => i.expanded).map(item => (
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
    </div>
  );
}
