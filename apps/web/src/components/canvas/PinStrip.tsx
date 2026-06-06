"use client";

import React from "react";
import { usePanelCommand } from "@/providers/PanelCommandProvider";

/**
 * PinStrip — a thin row of pinned artifacts at the top of the working surface.
 * Click a pin to refocus it; ✕ to unpin. Lets the user keep a few analyses a
 * click away without the accumulating-grid clutter that sank the old canvas.
 * Renders nothing when there are no pins.
 */
export function PinStrip() {
  const { pinnedArtifacts, focusArtifact, dispatch } = usePanelCommand();
  if (!pinnedArtifacts.length) return null;

  return (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        gap: 6,
        padding: "5px 12px",
        borderBottom: "1px solid var(--border-soft, var(--border))",
        background: "var(--card)",
        flexShrink: 0,
        overflowX: "auto",
      }}
    >
      <span style={{
        fontSize: "0.58rem", fontWeight: 700, letterSpacing: "0.06em",
        textTransform: "uppercase", color: "var(--muted)", flexShrink: 0, marginRight: 2,
      }}>
        📌 Pinned
      </span>
      {pinnedArtifacts.map((p) => {
        const active = focusArtifact?.id === p.id;
        return (
          <span key={p.id} style={{ display: "inline-flex", alignItems: "center", flexShrink: 0 }}>
            <button
              type="button"
              onClick={() => dispatch({ action: "focus_artifact", panel: p })}
              title={`Open ${p.title}${p.symbol ? ` · ${p.symbol}` : ""}`}
              style={{
                display: "inline-flex", alignItems: "center", gap: 4,
                padding: "3px 8px",
                borderRadius: "6px 0 0 6px",
                fontSize: "0.68rem", fontWeight: 500,
                border: "1px solid var(--border)", borderRight: "none",
                background: active ? "var(--accent-bg)" : "var(--card2, var(--card))",
                color: active ? "var(--accent)" : "var(--text-2)",
                cursor: "pointer", fontFamily: "inherit", whiteSpace: "nowrap",
              }}
            >
              <span>{p.title}</span>
              {p.symbol && <span style={{ color: "var(--muted)" }}>· {p.symbol}</span>}
            </button>
            <button
              type="button"
              onClick={() => dispatch({ action: "unpin_artifact", id: p.id })}
              title="Unpin"
              style={{
                display: "inline-flex", alignItems: "center", justifyContent: "center",
                width: 20, padding: "3px 0",
                borderRadius: "0 6px 6px 0",
                fontSize: "0.58rem",
                border: "1px solid var(--border)", borderLeft: "none",
                background: "var(--card2, var(--card))", color: "var(--muted)",
                cursor: "pointer", fontFamily: "inherit",
              }}
            >
              ✕
            </button>
          </span>
        );
      })}
    </div>
  );
}
