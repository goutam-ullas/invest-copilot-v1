"use client";

import React, { useEffect, useCallback } from "react";
import { SymbolPage } from "@/components/symbol/SymbolPage";

type Props = {
  symbol: string;
  holdingData?: any;
  onDismiss: () => void;
  onAskDawo: (text: string) => void;
};

/**
 * Board — full-width deep-dive overlay for a single stock.
 * Opens over Terminal + Book. Dismiss with Esc or back button.
 * Wraps existing SymbolPage with board-specific chrome.
 */
export function Board({ symbol, holdingData, onDismiss, onAskDawo }: Props) {
  // Esc to dismiss
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key === "Escape") onDismiss();
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [onDismiss]);

  return (
    <div className="boardOverlay">
      {/* Board header */}
      <div style={{
        display: "flex",
        alignItems: "center",
        gap: 12,
        padding: "6px 16px",
        borderBottom: "1px solid var(--border)",
        background: "var(--card)",
        height: 40,
        flexShrink: 0,
      }}>
        <button
          type="button"
          onClick={onDismiss}
          style={{
            background: "transparent",
            border: "1px solid var(--border)",
            borderRadius: 5,
            padding: "3px 10px",
            fontSize: "0.72rem",
            fontWeight: 600,
            color: "var(--text-2)",
            cursor: "pointer",
            fontFamily: "inherit",
          }}
        >
          ← Terminal
        </button>
        <span style={{
          fontSize: "0.92rem",
          fontWeight: 700,
          color: "var(--text)",
        }}>
          {symbol}
        </span>
        <span style={{
          fontSize: "0.64rem",
          fontWeight: 600,
          color: "var(--muted)",
          textTransform: "uppercase",
          letterSpacing: "0.06em",
        }}>
          Board
        </span>
        <div style={{ flex: 1 }} />
        <button
          type="button"
          onClick={() => onAskDawo(`Deep dive on ${symbol}`)}
          style={{
            background: "transparent",
            border: "1px solid var(--border)",
            borderRadius: 5,
            padding: "3px 10px",
            fontSize: "0.68rem",
            fontWeight: 500,
            color: "var(--muted)",
            cursor: "pointer",
            fontFamily: "inherit",
          }}
        >
          Ask the Analyst about {symbol}
        </button>
        <span style={{ fontSize: "0.62rem", color: "var(--muted)" }}>Esc to close</span>
      </div>

      {/* Board body — reuses SymbolPage */}
      <div style={{ flex: 1, overflow: "auto" }}>
        <SymbolPage
          symbol={symbol}
          holdingData={holdingData}
          onAskDawo={onAskDawo}
          onClose={onDismiss}
        />
      </div>
    </div>
  );
}
