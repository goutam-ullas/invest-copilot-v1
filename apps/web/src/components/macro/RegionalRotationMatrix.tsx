"use client";

/**
 * RegionalRotationMatrix — heatmap of regions × time-windows (30d / 90d /
 * YTD) showing each region's relative strength vs SPY (in percentage
 * points). Free-tier proxy for cross-region flow; the heatmap surfaces
 * coincident rotation (capital has already moved) — not a leading
 * signal.
 *
 * Empty state: hides entirely when /engines/macro/regional-flow has no
 * rows yet (daily refresh hasn't run).
 */

import React, { useEffect, useState } from "react";
import { fetchRegionalFlow } from "@/lib/client";
import type { RegionalFlowRow } from "@/lib/types";
import { CardHeader } from "./_internal/CardHeader";
import { formatAsof } from "./_internal/formatAsof";
import { FONT, SPACE, RADIUS, BORDER } from "./_tokens";
import { useIsMobile } from "@/lib/useIsMobile";

const REGION_ORDER: Array<RegionalFlowRow["region"]> = ["US", "EU", "GB", "JP", "CN"];
const REGION_FLAG: Record<RegionalFlowRow["region"], string> = {
  US: "🇺🇸",
  EU: "🇪🇺",
  GB: "🇬🇧",
  JP: "🇯🇵",
  CN: "🇨🇳",
};
const REGION_LABEL: Record<RegionalFlowRow["region"], string> = {
  US: "United States",
  EU: "Eurozone",
  GB: "United Kingdom",
  JP: "Japan",
  CN: "China",
};

type CellKey = "rs_vs_spx_30d" | "rs_vs_spx_90d" | "rs_vs_spx_ytd";

const COLUMNS: { key: CellKey; label: string }[] = [
  { key: "rs_vs_spx_30d", label: "30d" },
  { key: "rs_vs_spx_90d", label: "90d" },
  { key: "rs_vs_spx_ytd", label: "YTD" },
];

function cellTone(rs: number | null): { bg: string; fg: string } {
  if (rs == null) return { bg: "var(--bg-inset)", fg: "var(--muted)" };
  // ±10pp is the practical hot/cold band for regional RS over 3-12mo.
  const clamped = Math.max(-15, Math.min(15, rs));
  const intensity = Math.abs(clamped) / 15; // 0..1
  if (clamped > 0) {
    // green
    return {
      bg: `rgba(74, 222, 128, ${0.10 + intensity * 0.40})`,
      fg: "#4ade80",
    };
  }
  return {
    bg: `rgba(248, 113, 113, ${0.10 + intensity * 0.40})`,
    fg: "#f87171",
  };
}

function fmtPp(v: number | null): string {
  if (v == null) return "—";
  const sign = v >= 0 ? "+" : "";
  return `${sign}${v.toFixed(1)}pp`;
}

export function RegionalRotationMatrix() {
  const [rows, setRows] = useState<RegionalFlowRow[]>([]);
  const [asof, setAsof] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const isMobile = useIsMobile();
  // Drop YTD column on mobile to keep cells readable on a 375px screen.
  const visibleColumns = isMobile ? COLUMNS.filter((c) => c.key !== "rs_vs_spx_ytd") : COLUMNS;

  useEffect(() => {
    let cancelled = false;
    fetchRegionalFlow()
      .then((s) => {
        if (cancelled) return;
        setRows(s.rows || []);
        setAsof(s.asof || null);
      })
      .catch(() => {
        if (cancelled) return;
        setRows([]);
      })
      .finally(() => {
        if (cancelled) return;
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (loading || rows.length === 0) {
    // Hide quietly while warming up.
    return null;
  }

  // Map region → row for fast lookup.
  const byRegion: Partial<Record<RegionalFlowRow["region"], RegionalFlowRow>> = {};
  for (const r of rows) byRegion[r.region] = r;

  return (
    <div
      style={{
        background: "var(--card, #16181c)",
        border: BORDER.card,
        borderRadius: RADIUS.card,
        padding: SPACE.cardPad,
        display: "flex",
        flexDirection: "column",
        gap: 12,
        // Allow this card to shrink below its content min-width when it
        // sits in a parent grid/flex track (e.g. MacroResearchPanel's
        // "1fr 1fr" → "1fr" mobile grid). Without this, the data matrix
        // inflates the shared track and clips past a 375px viewport.
        minWidth: 0,
      }}
    >
      <CardHeader
        title="Cross-region rotation · vs S&P 500"
        jargonTerm="regional_rotation"
        right={formatAsof(asof) || undefined}
      />
      {/* Horizontal-scroll wrapper: on a narrow viewport the matrix can
          exceed the card width; let it scroll inside the card instead of
          overflowing the page. min-width:0 keeps it from inflating the
          card's own track. */}
      <div
        style={{
          overflowX: "auto",
          WebkitOverflowScrolling: "touch",
          scrollbarWidth: "none",
          minWidth: 0,
        }}
      >
      <div
        style={{
          display: "grid",
          gridTemplateColumns: isMobile
            ? `100px repeat(${visibleColumns.length}, minmax(56px, 1fr))`
            : "160px repeat(3, 1fr)",
          gap: 6,
          fontVariantNumeric: "tabular-nums",
          minWidth: isMobile ? "min-content" : undefined,
        }}
      >
        <div />
        {visibleColumns.map((c) => (
          <div
            key={c.key}
            className="rd-sechead"
            style={{
              fontSize: FONT.xs,
              color: "var(--muted)",
              textTransform: "uppercase",
              letterSpacing: "0.06em",
              fontWeight: 600,
              textAlign: "center",
              padding: "4px 0",
            }}
          >
            {c.label}
          </div>
        ))}
        {REGION_ORDER.map((reg) => {
          const row = byRegion[reg];
          return (
            <React.Fragment key={reg}>
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 8,
                  fontSize: FONT.base,
                  color: "var(--text)",
                  fontWeight: 500,
                  padding: "6px 0",
                }}
                title={REGION_LABEL[reg] + (row ? ` (${row.primary_etf})` : "")}
              >
                <span style={{ fontSize: "1rem" }}>{REGION_FLAG[reg]}</span>
                <span>{reg}</span>
                {row?.primary_etf && (
                  <span style={{ fontSize: FONT.xs, color: "var(--muted)" }}>
                    {row.primary_etf}
                  </span>
                )}
              </div>
              {visibleColumns.map((c) => {
                const rs = row?.[c.key] ?? null;
                const tone = cellTone(rs);
                const isBase = reg === "US";
                return (
                  <div
                    key={c.key}
                    className="rd-num"
                    style={{
                      background: isBase ? "var(--bg-inset)" : tone.bg,
                      border: BORDER.faint,
                      borderRadius: RADIUS.cell,
                      padding: "6px 8px",
                      fontSize: FONT.base,
                      fontWeight: 600,
                      color: isBase ? "var(--muted)" : tone.fg,
                      textAlign: "center",
                    }}
                  >
                    {isBase ? "baseline" : fmtPp(rs)}
                  </div>
                );
              })}
            </React.Fragment>
          );
        })}
      </div>
      </div>
      <div
        style={{
          fontSize: FONT.xs,
          color: "var(--muted)",
          lineHeight: 1.5,
        }}
      >
        Coincident signal — capital has already moved. Useful for sanity-checking cross-region
        exposure, not for predicting rotation. Green = outperforming US; red = underperforming.
      </div>
    </div>
  );
}
