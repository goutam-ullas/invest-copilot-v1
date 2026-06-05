"use client";

import React from "react";
import { usePanelCommand } from "@/providers/PanelCommandProvider";
import { MinimizedPanel } from "./CanvasPanel";

/**
 * CanvasDock — persistent strip at the bottom of the center column,
 * OUTSIDE the scroll container. Shows minimized canvas panels as
 * clickable chips. Always visible when any minimized panels exist.
 */
export function CanvasDock() {
  const { canvasPanels } = usePanelCommand();
  const minimizedPanels = canvasPanels.filter(p => p.minimized);

  if (minimizedPanels.length === 0) return null;

  return (
    <div style={{
      display: "flex",
      alignItems: "center",
      gap: 6,
      padding: "5px 16px",
      borderTop: "1px solid var(--border-soft, var(--border))",
      background: "var(--card)",
      flexShrink: 0,
      minHeight: 32,
      overflowX: "auto",
    }}>
      <span style={{
        fontSize: "0.58rem",
        fontWeight: 700,
        letterSpacing: "0.06em",
        textTransform: "uppercase",
        color: "var(--muted)",
        flexShrink: 0,
        marginRight: 2,
      }}>
        Dock
      </span>
      {minimizedPanels.map(p => (
        <MinimizedPanel key={p.id} panel={p} />
      ))}
    </div>
  );
}
