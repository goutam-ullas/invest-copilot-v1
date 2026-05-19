"use client";

/**
 * IdentityRow — top row of the Phase 7.1 hero.
 *
 * Ticker + company name + ETF badge + sector on the left;
 * PositionActions (Edit / Delete) on the right when the user
 * holds the symbol. Single row, flex-wraps at narrow widths.
 */

import React from "react";
import { PositionActions } from "../PositionActions";
import { prettifyEnum, businessModelGloss } from "../shared/labelFormat";
import type { HoldingSnapshot } from "@/lib/signals";

export type IdentityRowProps = {
  symbol: string;
  name?: string | null;
  sector?: string | null;
  industry?: string | null;
  isEtf?: boolean;
  /**
   * Phase 7.7d — modeling_frame.business_model (e.g. "hypergrowth_consumer",
   * "moated_cashflow_compounder"). When present, rendered as a subtle pill
   * so the user sees how the LA framed the symbol before reading any target.
   * Graceful: null/undefined hides the pill entirely (ETFs, pre-7.5 rows).
   */
  businessModel?: string | null;
  holding?: HoldingSnapshot | null;
  onRefresh?: () => void;
  onClose?: () => void;
};

export function IdentityRow({
  symbol,
  name,
  sector,
  industry,
  isEtf,
  businessModel,
  holding,
  onRefresh,
  onClose,
}: IdentityRowProps) {
  const held = holding != null && holding.qty != null;
  const sectorLine = [sector, industry].filter(Boolean).join(" · ");

  return (
    <div
      style={{
        display: "flex",
        alignItems: "flex-start",
        justifyContent: "space-between",
        gap: 12,
      }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "baseline",
          flexWrap: "wrap",
          gap: 8,
          minWidth: 0,
        }}
      >
        {onClose && (
          <button
            type="button"
            onClick={onClose}
            aria-label="Back"
            title="Back (Esc)"
            style={{
              display: "inline-flex",
              alignItems: "center",
              justifyContent: "center",
              width: 28,
              height: 28,
              padding: 0,
              borderRadius: 6,
              background: "none",
              border: "none",
              color: "var(--muted)",
              cursor: "pointer",
              transition: "background 0.15s, color 0.15s",
              alignSelf: "center",
              flexShrink: 0,
              marginRight: 2,
            }}
            onMouseEnter={(e) => {
              e.currentTarget.style.background = "rgba(255,255,255,0.06)";
              e.currentTarget.style.color = "var(--accent, #1A8FD4)";
            }}
            onMouseLeave={(e) => {
              e.currentTarget.style.background = "none";
              e.currentTarget.style.color = "var(--muted)";
            }}
          >
            <svg
              width="18"
              height="18"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden
            >
              <line x1="19" y1="12" x2="5" y2="12" />
              <polyline points="12 19 5 12 12 5" />
            </svg>
          </button>
        )}
        <span
          style={{
            fontSize: "1.55rem",
            fontWeight: 800,
            color: "var(--text, #e8eaed)",
            letterSpacing: "-0.02em",
            lineHeight: 1.1,
          }}
        >
          {symbol}
        </span>
        {name && (
          <span
            style={{
              fontSize: "0.9rem",
              color: "var(--muted, #9ca3af)",
              fontWeight: 500,
              maxWidth: 380,
              overflow: "hidden",
              textOverflow: "ellipsis",
              whiteSpace: "nowrap",
            }}
            title={name}
          >
            {name}
          </span>
        )}
        {isEtf && (
          <span
            style={{
              fontSize: "0.58rem",
              fontWeight: 700,
              color: "var(--accent-text, #1A8FD4)",
              background: "rgba(26,143,212,0.12)",
              borderRadius: 4,
              padding: "2px 6px",
              letterSpacing: "0.04em",
            }}
          >
            ETF
          </span>
        )}
        {sectorLine && (
          <span
            style={{
              fontSize: "0.7rem",
              color: "var(--muted)",
              textTransform: "uppercase",
              letterSpacing: "0.06em",
            }}
          >
            {sectorLine}
          </span>
        )}
        {businessModel && (
          <span
            title={
              (businessModelGloss(businessModel) || "") +
              (businessModelGloss(businessModel) ? "\n\n" : "") +
              "Modeling frame — how the Lead Analyst classified this business before building scenarios. Shapes the per-method weights shown in the Valuation tab."
            }
            style={{
              fontSize: "0.62rem",
              fontWeight: 600,
              color: "var(--muted)",
              background: "rgba(255,255,255,0.04)",
              border: "1px solid var(--border, rgba(255,255,255,0.08))",
              borderRadius: 4,
              padding: "2px 7px",
              letterSpacing: "0.02em",
              cursor: "help",
            }}
          >
            {prettifyEnum(businessModel)}
          </span>
        )}
      </div>

      {held && holding && (
        <div style={{ flexShrink: 0 }}>
          <PositionActions
            symbol={symbol}
            holding={holding}
            onRefresh={onRefresh}
            onClose={onClose}
          />
        </div>
      )}
    </div>
  );
}

