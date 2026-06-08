"use client";

import React, { useState, useRef, useEffect } from "react";

type Props = {
  label: string;
  value: string | number;
  format?: (v: string | number) => string;
  context?: string;
  onAskDawo?: (prompt: string) => void;
  symbol?: string;
  children?: React.ReactNode;
};

/**
 * ClickableMetric — wraps any metric value to make it drillable.
 * Click → popover with context + "Ask the Analyst about this" actions.
 */
export function ClickableMetric({ label, value, format, context, onAskDawo, symbol, children }: Props) {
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

  const displayValue = format ? format(value) : String(value);
  const sym = symbol || "";

  return (
    <span ref={ref} style={{ position: "relative", display: "inline-block" }}>
      <span
        onClick={() => setOpen(p => !p)}
        style={{
          cursor: "pointer",
          borderBottom: "1px dashed var(--border-strong, rgba(255,255,255,0.15))",
          transition: "background 0.1s",
          padding: "0 1px",
          borderRadius: 2,
        }}
        onMouseEnter={(e) => { (e.currentTarget).style.background = "var(--accent-bg, rgba(26,143,212,0.08))"; }}
        onMouseLeave={(e) => { (e.currentTarget).style.background = "transparent"; }}
        title={`Click to explore ${label}`}
      >
        {children || displayValue}
      </span>

      {open && (
        <div style={{
          position: "fixed",
          zIndex: 99999,
          background: "var(--card)",
          border: "1px solid var(--border)",
          borderRadius: 8,
          padding: "8px 12px",
          boxShadow: "0 8px 32px rgba(0,0,0,0.5)",
          minWidth: 200,
          maxWidth: 280,
          ...(() => {
            // Position above the clicked element, clamped to viewport
            const rect = ref.current?.getBoundingClientRect();
            if (!rect) return { top: 0, left: 0 };
            const top = Math.max(8, rect.top - 8);
            const left = Math.min(Math.max(8, rect.left), window.innerWidth - 288);
            return { top, left, transform: "translateY(-100%)" };
          })(),
        }}>
          <div style={{ fontSize: "0.68rem", fontWeight: 700, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.04em", marginBottom: 4 }}>
            {label}
          </div>
          <div style={{ fontSize: "0.88rem", fontWeight: 700, fontVariantNumeric: "tabular-nums", color: "var(--text)", marginBottom: 6 }}>
            {displayValue}
          </div>
          {context && (
            <div style={{ fontSize: "0.7rem", color: "var(--text-2)", lineHeight: 1.4, marginBottom: 8 }}>
              {context}
            </div>
          )}
          {onAskDawo && (
            <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
              <button type="button" onClick={() => { onAskDawo(`How does ${sym}'s ${label} compare to peers?`); setOpen(false); }}
                style={chipStyle}>vs Peers</button>
              <button type="button" onClick={() => { onAskDawo(`Show me the 5-year history of ${sym}'s ${label}`); setOpen(false); }}
                style={chipStyle}>History</button>
              <button type="button" onClick={() => { onAskDawo(`What does ${sym}'s ${label} of ${displayValue} imply for the valuation?`); setOpen(false); }}
                style={chipStyle}>Implications</button>
            </div>
          )}
        </div>
      )}
    </span>
  );
}

const chipStyle: React.CSSProperties = {
  padding: "2px 8px",
  borderRadius: 4,
  fontSize: "0.64rem",
  fontWeight: 500,
  border: "1px solid var(--border)",
  background: "transparent",
  color: "var(--text-2)",
  cursor: "pointer",
  fontFamily: "inherit",
};
