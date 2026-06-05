"use client";

import React, { type ReactNode } from "react";
import { useDraggable } from "@dnd-kit/core";

type Props = {
  symbol: string;
  source: string;
  children: ReactNode;
};

/**
 * DraggableSymbol — wraps any element to make it draggable to the canvas.
 * When dragged over the canvas drop zone and released, the symbol is
 * added as a CanvasCard.
 */
export function DraggableSymbol({ symbol, source, children }: Props) {
  const { attributes, listeners, setNodeRef, isDragging } = useDraggable({
    id: `drag_${source}_${symbol}`,
    data: { symbol, source },
  });

  return (
    <div
      ref={setNodeRef}
      {...listeners}
      {...attributes}
      style={{
        opacity: isDragging ? 0.5 : 1,
        touchAction: "none",
      }}
    >
      {children}
    </div>
  );
}

/**
 * DraggableSymbolHandle — a small drag handle icon that activates drag.
 * Use this INSTEAD of wrapping the entire row, so clicks still work.
 */
export function DraggableSymbolHandle({ symbol, source }: { symbol: string; source: string }) {
  const { attributes, listeners, setNodeRef, isDragging } = useDraggable({
    id: `drag_${source}_${symbol}`,
    data: { symbol, source },
  });

  return (
    <span
      ref={setNodeRef}
      {...listeners}
      {...attributes}
      title="Drag to Terminal"
      style={{
        cursor: "grab",
        opacity: isDragging ? 0.5 : 0.3,
        fontSize: "0.68rem",
        padding: "2px",
        touchAction: "none",
        userSelect: "none",
        flexShrink: 0,
      }}
    >
      ⋮⋮
    </span>
  );
}
