"use client";

/**
 * AreaNav — the per-symbol top-level area nav (redesign / area-nav IA, M1).
 *
 * A light sticky segmented control: [ Dawo's Brief | Street | Company | Sources ].
 * Default = Brief (the flowing L1–L3 brief); the others are focused sibling
 * areas cut by content TYPE/source (Dawo / Street / Company / Sources). This is
 * a NEW nav — NOT the retired per-aspect TabBar (`tabs/TabBar.tsx` stays dead).
 *
 * Reuses the `mode`-toggle styling that lived in SymbolPage (the `--accent-bg`/
 * `--accent-border` tablist). Sticks inside the BOARD scroll container (top:0),
 * mirroring how SectionRail sticks to the scroll parent — NOT the window.
 *
 * Flag-gated by the caller: SymbolPage only mounts this under useRedesign().
 * Tokens only.
 */

import React from "react";
import { ScrollHint } from "@/components/shared/ScrollHint";

export type SymbolArea = "brief" | "street" | "company" | "sources" | "lab";

export type AreaNavItem = {
  id: SymbolArea;
  label: string;
  title: string;
  /** When false the segment is hidden (e.g. Sources with no evidence ledger). */
  enabled: boolean;
};

export function AreaNav({
  active,
  onChange,
  items,
}: {
  active: SymbolArea;
  onChange: (area: SymbolArea) => void;
  items: AreaNavItem[];
}) {
  const visible = items.filter((it) => it.enabled);
  return (
    <div
      style={{
        position: "sticky",
        top: 0,
        zIndex: 5,
        background: "var(--bg)",
        padding: "8px 0 8px",
        borderBottom: "1px solid var(--border-soft, var(--border))",
      }}
    >
      {/* ScrollHint owns the horizontal scroll + fades the right edge when
          Company / Sources sit offscreen on narrow widths (mobile review).
          The tablist is a non-scrolling inline-flex child. fadeColor = the
          page bg the strip sits on. */}
      <ScrollHint fadeColor="var(--bg)">
        <div
          role="tablist"
          aria-label="Symbol area"
          style={{
            display: "inline-flex",
            gap: 2,
            padding: 3,
            background: "var(--card2, var(--card))",
            border: "1px solid var(--border)",
            borderRadius: 10,
          }}
        >
          {visible.map((it) => {
          const isActive = active === it.id;
          return (
            <button
              key={it.id}
              type="button"
              role="tab"
              aria-selected={isActive}
              title={it.title}
              onClick={() => onChange(it.id)}
              style={{
                fontSize: "0.8rem",
                fontWeight: 600,
                fontFamily: "inherit",
                padding: "6px 16px",
                borderRadius: 7,
                cursor: "pointer",
                whiteSpace: "nowrap",
                border: "1px solid transparent",
                background: isActive ? "var(--accent-bg)" : "transparent",
                color: isActive ? "var(--accent)" : "var(--muted)",
                borderColor: isActive ? "var(--accent-border, transparent)" : "transparent",
                transition: "background 0.12s, color 0.12s",
              }}
            >
              {it.label}
            </button>
          );
          })}
        </div>
      </ScrollHint>
    </div>
  );
}
