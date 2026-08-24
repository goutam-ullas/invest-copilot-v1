"use client";

import React, { useState, useRef, useEffect } from "react";
import { VIEW_TITLES, viewTitle } from "./viewTitles";

export type ViewId = "plan" | "updates" | "portfolio" | "ideas" | "themes" | "trackAlong" | "board" | "positions" | "sectors" | "markets" | "saved" | "ipo" | "deploy";

type Props = {
  activeView: ViewId;
  onChangeView: (v: ViewId) => void;
  boardSymbol?: string | null;
};

// Labels from the canonical VIEW_TITLES map (single source of truth).
const VIEWS: { id: ViewId; label: string }[] =
  (["portfolio", "positions", "ideas", "ipo", "saved"] as const)
    .map((id) => ({ id, label: VIEW_TITLES[id] }));

function viewLabel(id: ViewId, boardSymbol?: string | null): string {
  if (id === "board") return boardSymbol ? `Board: ${boardSymbol}` : "Board";
  return viewTitle(id, boardSymbol);
}

/**
 * ViewSelector — dropdown selector at top-right of the view panel.
 * Compact: shows current view name + chevron. Click to open dropdown.
 */
export function ViewSelector({ activeView, onChangeView, boardSymbol }: Props) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [open]);

  const allViews = [...VIEWS];
  if (boardSymbol) allViews.push({ id: "board", label: `Board: ${boardSymbol}` });

  return (
    <div style={{
      display: "flex",
      alignItems: "center",
      justifyContent: "flex-end",
      borderBottom: "1px solid var(--border-soft, var(--border))",
      background: "var(--bg)",
      height: 24,
      flexShrink: 0,
      padding: "0 6px",
    }}>
      <div ref={ref} style={{ position: "relative" }}>
        <button
          type="button"
          onClick={() => setOpen(p => !p)}
          style={{
            display: "flex",
            alignItems: "center",
            gap: 3,
            padding: "2px 8px",
            background: "transparent",
            border: "1px solid var(--border-soft, var(--border))",
            borderRadius: 4,
            fontSize: "0.64rem",
            fontWeight: 600,
            color: "var(--text-2, var(--text))",
            cursor: "pointer",
            fontFamily: "inherit",
          }}
        >
          {viewLabel(activeView, boardSymbol)}
          <span style={{ fontSize: "0.6rem", color: "var(--muted)" }}>▾</span>
        </button>

        {open && (
          <div style={{
            position: "absolute",
            top: "100%",
            right: 0,
            marginTop: 4,
            background: "var(--card)",
            border: "1px solid var(--border)",
            borderRadius: 8,
            boxShadow: "var(--elev-3, 0 8px 24px rgba(0,0,0,0.3))",
            zIndex: 99999,
            minWidth: 160,
            padding: "4px 0",
          }}>
            {allViews.map(v => (
              <button
                key={v.id}
                type="button"
                onClick={() => { onChangeView(v.id); setOpen(false); }}
                style={{
                  display: "block",
                  width: "100%",
                  padding: "6px 14px",
                  background: activeView === v.id ? "var(--accent-bg, rgba(26,143,212,0.1))" : "transparent",
                  border: "none",
                  fontSize: "0.74rem",
                  fontWeight: activeView === v.id ? 600 : 400,
                  color: activeView === v.id ? "var(--accent, var(--text))" : "var(--text)",
                  cursor: "pointer",
                  fontFamily: "inherit",
                  textAlign: "left",
                  transition: "background 0.1s",
                }}
                onMouseEnter={(e) => { if (activeView !== v.id) e.currentTarget.style.background = "var(--accent-bg, rgba(26,143,212,0.05))"; }}
                onMouseLeave={(e) => { if (activeView !== v.id) e.currentTarget.style.background = "transparent"; }}
              >
                {v.label}
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
