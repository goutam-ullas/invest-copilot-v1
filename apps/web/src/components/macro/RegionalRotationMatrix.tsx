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
import { Jargon } from "@/components/shared/Jargon";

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
  if (rs == null) return { bg: "rgba(255,255,255,0.04)", fg: "var(--muted)" };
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
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    fetchRegionalFlow()
      .then((s) => {
        if (cancelled) return;
        setRows(s.rows || []);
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
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderRadius: 12,
        padding: "14px 18px",
        display: "flex",
        flexDirection: "column",
        gap: 12,
      }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 8,
          fontSize: "0.78rem",
          textTransform: "uppercase",
          letterSpacing: "0.08em",
          fontWeight: 700,
          color: "var(--text)",
        }}
      >
        Cross-region rotation · relative strength vs S&amp;P 500
        <Jargon term="regional_rotation" iconOnly />
      </div>
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "160px repeat(3, 1fr)",
          gap: 6,
          fontVariantNumeric: "tabular-nums",
        }}
      >
        <div />
        {COLUMNS.map((c) => (
          <div
            key={c.key}
            style={{
              fontSize: "0.66rem",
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
                  fontSize: "0.82rem",
                  color: "var(--text)",
                  fontWeight: 500,
                  padding: "6px 0",
                }}
                title={REGION_LABEL[reg] + (row ? ` (${row.primary_etf})` : "")}
              >
                <span style={{ fontSize: "1rem" }}>{REGION_FLAG[reg]}</span>
                <span>{reg}</span>
                {row?.primary_etf && (
                  <span style={{ fontSize: "0.66rem", color: "var(--muted)" }}>
                    {row.primary_etf}
                  </span>
                )}
              </div>
              {COLUMNS.map((c) => {
                const rs = row?.[c.key] ?? null;
                const tone = cellTone(rs);
                const isBase = reg === "US";
                return (
                  <div
                    key={c.key}
                    style={{
                      background: isBase ? "rgba(255,255,255,0.03)" : tone.bg,
                      border: "1px solid rgba(255,255,255,0.06)",
                      borderRadius: 6,
                      padding: "6px 8px",
                      fontSize: "0.84rem",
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
      <div
        style={{
          fontSize: "0.7rem",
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
