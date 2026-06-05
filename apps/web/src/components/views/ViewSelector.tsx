"use client";

import React from "react";

export type ViewId = "portfolio" | "ideas" | "board" | "positions" | "saved";

type Props = {
  activeView: ViewId;
  onChangeView: (v: ViewId) => void;
  boardSymbol?: string | null;
};

const VIEWS: { id: ViewId; label: string }[] = [
  { id: "portfolio", label: "Portfolio" },
  { id: "ideas", label: "Ideas" },
  { id: "positions", label: "Positions" },
  { id: "saved", label: "Saved" },
];

/**
 * ViewSelector — tab bar at the top of the right panel.
 * Like Claude Code's Preview / Diff / Files / Plan selector.
 */
export function ViewSelector({ activeView, onChangeView, boardSymbol }: Props) {
  return (
    <div style={{
      display: "flex",
      alignItems: "center",
      gap: 0,
      borderBottom: "1px solid var(--border)",
      background: "var(--card)",
      height: 32,
      flexShrink: 0,
      paddingLeft: 4,
      overflowX: "auto",
    }}>
      {VIEWS.map((v) => (
        <button
          key={v.id}
          type="button"
          onClick={() => onChangeView(v.id)}
          style={{
            padding: "6px 12px",
            background: "transparent",
            border: "none",
            borderBottom: activeView === v.id ? "2px solid var(--accent)" : "2px solid transparent",
            fontSize: "0.7rem",
            fontWeight: activeView === v.id ? 600 : 400,
            color: activeView === v.id ? "var(--text)" : "var(--muted)",
            cursor: "pointer",
            fontFamily: "inherit",
            whiteSpace: "nowrap",
            transition: "color 0.1s",
          }}
        >
          {v.label}
        </button>
      ))}

      {/* Board tab — only shows when a symbol is open */}
      {boardSymbol && (
        <button
          type="button"
          onClick={() => onChangeView("board")}
          style={{
            padding: "6px 12px",
            background: "transparent",
            border: "none",
            borderBottom: activeView === "board" ? "2px solid var(--accent)" : "2px solid transparent",
            fontSize: "0.7rem",
            fontWeight: activeView === "board" ? 600 : 400,
            color: activeView === "board" ? "var(--text)" : "var(--muted)",
            cursor: "pointer",
            fontFamily: "inherit",
            whiteSpace: "nowrap",
            display: "flex",
            alignItems: "center",
            gap: 4,
          }}
        >
          <span style={{ fontWeight: 700 }}>{boardSymbol}</span>
          <span style={{ fontSize: "0.6rem", color: "var(--muted)" }}>Board</span>
        </button>
      )}
    </div>
  );
}
