"use client";

/**
 * RiskHeatmap — Phase 7 PR3 probability × magnitude scatter.
 *
 * X = probability_band (LOW/MEDIUM/HIGH → 0/1/2)
 * Y = magnitude_band (SMALL/MEDIUM/LARGE → 0/1/2)
 * Dot size = severity (HIGH/MEDIUM/LOW mapped to radii)
 * Dot color = category
 * Click → drawer with full filing context
 */

import React, { useState } from "react";
import {
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { FilingRiskItem, FilingOpportunityItem } from "@/lib/symbolTypes";
import { SectionHeader, EmptyState } from "../valuation/ScenarioBars";

type Side = "risk" | "opportunity";

export type RiskHeatmapProps = {
  items: (FilingRiskItem | FilingOpportunityItem)[];
  side: Side;
  disruptionFlag?: boolean; // true for risk, or `disruption_winner` for opportunity
};

// Category colors — greens for opportunities, reds/oranges for risks (tinted by category)
const RISK_COLORS: Record<string, string> = {
  technology_risk: "#f87171",
  regulatory_risk: "#fb923c",
  competitive_risk: "#fbbf24",
  supply_chain_risk: "#a78bfa",
  macro_risk: "#22d3ee",
  operational_risk: "#f472b6",
};
const OPPORTUNITY_COLORS: Record<string, string> = {
  technology_opportunity: "#4ade80",
  regulatory_tailwind: "#22d3ee",
  market_expansion: "#a78bfa",
  demand_tailwind: "#fbbf24",
  competitive_advantage: "#f472b6",
};

const BAND_MAP = { low: 0, medium: 1, high: 2 } as const;
const MAG_MAP = { small: 0, medium: 1, large: 2 } as const;

export function RiskHeatmap({ items, side, disruptionFlag }: RiskHeatmapProps) {
  const [selected, setSelected] = useState<FilingRiskItem | null>(null);

  if (!items || items.length === 0) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <SectionHeader title={side === "risk" ? "Risk landscape" : "Opportunity landscape"} />
        <EmptyState
          label={
            side === "risk"
              ? "No structured risks extracted from the latest 10-K."
              : "No structured opportunities extracted from the latest 10-K."
          }
        />
      </div>
    );
  }

  const palette = side === "risk" ? RISK_COLORS : OPPORTUNITY_COLORS;

  // Precompute unique categories present in this dataset
  const categoryCounts = items.reduce<Record<string, number>>((acc, it) => {
    const c = it.category || "uncategorized";
    acc[c] = (acc[c] || 0) + 1;
    return acc;
  }, {});
  const categories = Object.keys(categoryCounts).sort();

  // Map items to scatter points with jitter (prevents overlap within a cell)
  const points = items.map((it, i) => {
    const probKey = (it.probability_band || "").toLowerCase() as keyof typeof BAND_MAP;
    const magKey = (it.magnitude_band || "").toLowerCase() as keyof typeof MAG_MAP;
    const pb = BAND_MAP[probKey];
    const mb = MAG_MAP[magKey];
    // Jitter within ±0.25 of cell center for legibility
    const jx = ((i * 31) % 100) / 200 - 0.25;
    const jy = ((i * 47) % 100) / 200 - 0.25;
    const severity = (it.severity || "").toUpperCase();
    const size = severity === "HIGH" ? 180 : severity === "MEDIUM" ? 110 : 60;
    return {
      x: typeof pb === "number" ? pb + jx : null,
      y: typeof mb === "number" ? mb + jy : null,
      z: size,
      color: palette[it.category || ""] || "var(--muted, #9ca3af)",
      raw: it,
    };
  }).filter((p) => p.x !== null && p.y !== null) as any[];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader
        title={side === "risk" ? "Risk landscape" : "Opportunity landscape"}
        hint="Probability × Magnitude; dot size = severity"
      />

      {/* Category legend + counts */}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8, fontSize: "0.66rem" }}>
        {disruptionFlag && (
          <span
            style={{
              padding: "2px 8px",
              borderRadius: 999,
              background:
                side === "risk"
                  ? "rgba(248, 113, 113, 0.15)"
                  : "rgba(74, 222, 128, 0.15)",
              color: side === "risk" ? "var(--tone-bad)" : "var(--tone-good)",
              fontWeight: 700,
              textTransform: "uppercase",
              letterSpacing: "0.06em",
            }}
          >
            {side === "risk" ? "Disruption flag" : "Disruption winner"}
          </span>
        )}
        {categories.map((c) => (
          <span
            key={c}
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 4,
              padding: "2px 8px",
              borderRadius: 999,
              background: "var(--card2, #1a1c20)",
              color: "var(--text)",
              border: "1px solid var(--border, rgba(255,255,255,0.08))",
            }}
          >
            <span
              style={{
                width: 8,
                height: 8,
                borderRadius: "50%",
                background: palette[c] || "var(--muted)",
              }}
            />
            <span style={{ textTransform: "capitalize" }}>{c.replace(/_/g, " ")}</span>
            <span style={{ color: "var(--muted)" }}>{categoryCounts[c]}</span>
          </span>
        ))}
      </div>

      <div
        style={{
          width: "100%",
          height: 320,
          padding: "14px 16px",
          background: "var(--card, #16181c)",
          border: "1px solid var(--border, rgba(255,255,255,0.08))",
          borderRadius: 10,
        }}
      >
        <ResponsiveContainer>
          <ScatterChart margin={{ top: 10, right: 20, bottom: 30, left: 30 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.08)" />
            <XAxis
              type="number"
              dataKey="x"
              domain={[-0.5, 2.5]}
              ticks={[0, 1, 2]}
              tickFormatter={(v: number) => ["Low", "Medium", "High"][v] || ""}
              tick={{ fontSize: 11, fill: "#9ca3af" }}
              label={{
                value: "Probability →",
                position: "insideBottom",
                offset: -8,
                fill: "#9ca3af",
                fontSize: 10,
              }}
              axisLine={false}
              tickLine={false}
            />
            <YAxis
              type="number"
              dataKey="y"
              domain={[-0.5, 2.5]}
              ticks={[0, 1, 2]}
              tickFormatter={(v: number) => ["Small", "Medium", "Large"][v] || ""}
              tick={{ fontSize: 11, fill: "#9ca3af" }}
              label={{
                value: "Magnitude →",
                angle: -90,
                position: "insideLeft",
                fill: "#9ca3af",
                fontSize: 10,
              }}
              axisLine={false}
              tickLine={false}
            />
            <Tooltip
              cursor={false}
              contentStyle={{
                background: "var(--card2, #1a1c20)",
                border: "1px solid var(--border, rgba(255,255,255,0.1))",
                borderRadius: 8,
                fontSize: "0.75rem",
                maxWidth: 320,
              }}
              formatter={(value: any, name: any, data: any) => {
                const it = data?.payload?.raw;
                if (!it) return [value, name];
                return [
                  <div key="tt" style={{ color: "var(--text)" }}>
                    <div style={{ fontWeight: 700, marginBottom: 4 }}>
                      {it.title}
                    </div>
                    <div style={{ color: "var(--muted)", lineHeight: 1.45 }}>
                      {it.description?.slice(0, 200)}
                      {it.description && it.description.length > 200 ? "…" : ""}
                    </div>
                  </div>,
                  "",
                ];
              }}
            />
            <Scatter data={points} onClick={(p: any) => setSelected(p?.raw)}>
              {points.map((p, i) => (
                <Cell key={i} fill={p.color} opacity={0.82} />
              ))}
            </Scatter>
          </ScatterChart>
        </ResponsiveContainer>
      </div>

      {/* Ranked list below the chart */}
      <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
        {items
          .slice()
          .sort((a, b) => severityScore(b.severity) - severityScore(a.severity))
          .slice(0, 12)
          .map((it, i) => (
            <RiskListItem
              key={`${it.category}-${it.title}-${i}`}
              item={it}
              color={palette[it.category || ""] || "var(--muted)"}
              onClick={() => setSelected(it)}
            />
          ))}
      </div>

      {selected && <EvidenceDrawer item={selected} onClose={() => setSelected(null)} />}
    </div>
  );
}

function severityScore(s?: string | null): number {
  const u = (s || "").toUpperCase();
  if (u === "HIGH") return 3;
  if (u === "MEDIUM") return 2;
  if (u === "LOW") return 1;
  return 0;
}

function RiskListItem({
  item,
  color,
  onClick,
}: {
  item: FilingRiskItem | FilingOpportunityItem;
  color: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      style={{
        display: "grid",
        gridTemplateColumns: "14px 1fr auto",
        gap: 10,
        alignItems: "center",
        padding: "8px 12px",
        background: "var(--card, #16181c)",
        border: "1px solid var(--border, rgba(255,255,255,0.06))",
        borderRadius: 8,
        cursor: "pointer",
        textAlign: "left",
        fontFamily: "inherit",
        color: "inherit",
      }}
    >
      <div style={{ width: 8, height: 8, borderRadius: "50%", background: color }} />
      <div style={{ overflow: "hidden" }}>
        <div
          style={{
            fontSize: "0.78rem",
            fontWeight: 600,
            color: "var(--text)",
            whiteSpace: "nowrap",
            overflow: "hidden",
            textOverflow: "ellipsis",
          }}
        >
          {item.title}
        </div>
        <div
          style={{
            fontSize: "0.68rem",
            color: "var(--muted)",
            textTransform: "capitalize",
          }}
        >
          {item.category?.replace(/_/g, " ")}
          {item.segment_affected ? ` · ${item.segment_affected}` : ""}
        </div>
      </div>
      <div style={{ display: "flex", gap: 4, flexShrink: 0 }}>
        <SeverityPill label={item.severity} />
        {item.consensus_priced_in ? <MutedPill label="priced in" /> : null}
      </div>
    </button>
  );
}

function SeverityPill({ label }: { label?: string | null }) {
  if (!label) return null;
  const u = label.toUpperCase();
  const bg =
    u === "HIGH"
      ? "rgba(248,113,113,0.2)"
      : u === "MEDIUM"
      ? "rgba(251,191,36,0.2)"
      : "rgba(74,222,128,0.2)";
  const fg =
    u === "HIGH"
      ? "var(--tone-bad)"
      : u === "MEDIUM"
      ? "var(--tone-warn)"
      : "var(--tone-good)";
  return (
    <span
      style={{
        fontSize: "0.6rem",
        padding: "2px 7px",
        borderRadius: 999,
        background: bg,
        color: fg,
        fontWeight: 700,
        textTransform: "uppercase",
        letterSpacing: "0.04em",
      }}
    >
      {u}
    </span>
  );
}

function MutedPill({ label }: { label: string }) {
  return (
    <span
      style={{
        fontSize: "0.6rem",
        padding: "2px 7px",
        borderRadius: 999,
        background: "var(--border, rgba(255,255,255,0.08))",
        color: "var(--muted)",
      }}
    >
      {label}
    </span>
  );
}

// ---------------------------------------------------------------------------
// EvidenceDrawer (inline — shared between risks & opportunities)
// ---------------------------------------------------------------------------

function EvidenceDrawer({
  item,
  onClose,
}: {
  item: FilingRiskItem | FilingOpportunityItem;
  onClose: () => void;
}) {
  return (
    <div
      onClick={onClose}
      style={{
        position: "fixed",
        inset: 0,
        background: "rgba(0,0,0,0.6)",
        zIndex: 100,
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: 20,
      }}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        style={{
          background: "var(--card, #16181c)",
          border: "1px solid var(--border, rgba(255,255,255,0.1))",
          borderRadius: 12,
          padding: "24px",
          maxWidth: 600,
          width: "100%",
          maxHeight: "80vh",
          overflow: "auto",
        }}
      >
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "start", marginBottom: 12 }}>
          <h3 style={{ fontSize: "1.05rem", fontWeight: 700, margin: 0, color: "var(--text)" }}>
            {item.title}
          </h3>
          <button
            onClick={onClose}
            style={{
              background: "transparent",
              border: "none",
              color: "var(--muted)",
              fontSize: "1.5rem",
              cursor: "pointer",
              padding: 0,
              lineHeight: 1,
            }}
            aria-label="Close"
          >
            ×
          </button>
        </div>

        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 14 }}>
          <SeverityPill label={item.severity} />
          {item.probability_band ? <MutedPill label={`prob ${item.probability_band.toLowerCase()}`} /> : null}
          {item.magnitude_band ? <MutedPill label={`mag ${item.magnitude_band.toLowerCase()}`} /> : null}
          {item.time_horizon ? <MutedPill label={`${item.time_horizon}-term`} /> : null}
          {item.category ? <MutedPill label={item.category.replace(/_/g, " ")} /> : null}
        </div>

        {item.description && (
          <p style={{ fontSize: "0.88rem", color: "var(--text)", lineHeight: 1.6, margin: "0 0 14px" }}>
            {item.description}
          </p>
        )}

        {item.segment_affected && (
          <DrawerRow label="Segment affected" value={item.segment_affected} />
        )}
        {item.peer_analog && <DrawerRow label="Peer analog" value={item.peer_analog} />}
        {item.consensus_priced_in ? (
          <DrawerRow label="Consensus" value="Already priced in per Street revision momentum." />
        ) : null}

        {item.source_line && (
          <div style={{ marginTop: 14, padding: "10px 12px", background: "var(--card2, #1a1c20)", borderRadius: 8, fontSize: "0.78rem", color: "var(--muted)", lineHeight: 1.5 }}>
            <div
              style={{
                fontSize: "0.58rem",
                textTransform: "uppercase",
                letterSpacing: "0.06em",
                color: "var(--muted)",
                fontWeight: 700,
                marginBottom: 4,
              }}
            >
              Source
            </div>
            “{item.source_line}”
          </div>
        )}
      </div>
    </div>
  );
}

function DrawerRow({ label, value }: { label: string; value: string }) {
  return (
    <div style={{ marginBottom: 8 }}>
      <span
        style={{
          fontSize: "0.6rem",
          textTransform: "uppercase",
          letterSpacing: "0.06em",
          color: "var(--muted)",
          marginRight: 8,
          fontWeight: 700,
        }}
      >
        {label}
      </span>
      <span style={{ fontSize: "0.8rem", color: "var(--text)" }}>{value}</span>
    </div>
  );
}
