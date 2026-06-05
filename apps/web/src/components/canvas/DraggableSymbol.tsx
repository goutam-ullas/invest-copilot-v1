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
        cursor: "grab",
        touchAction: "none",
      }}
    >
      {children}
    </div>
  );
}
