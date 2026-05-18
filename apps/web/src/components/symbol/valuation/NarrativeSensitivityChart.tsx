"use client";

/**
 * NarrativeSensitivityChart — Phase L1.
 *
 * Tornado-style chart of BUSINESS-SPECIFIC narrative drivers with signed
 * dollar price impacts. Distinct from the generic-input TornadoChart
 * (which shocks DCF inputs ±10%). Each driver name reads like a sell-
 * side analyst note ("Datacenter rev growth FY27", "Blackwell ASP
 * discount", "AI capex deceleration risk"), making the chart legible
 * as a thesis-anchored ranking of what actually moves the target.
 *
 * Source: `scenario_detail.narrative_sensitivity[]` populated by the
 * Lead Analyst's `submit_narrative_sensitivity` tool. Renders nothing
 * when absent (pre-Phase-L1 rows + ETFs).
 */

import React, { useEffect, useRef, useState } from "react";
import type { NarrativeSensitivityDriver } from "@/lib/symbolTypes";
import { SectionHeader } from "./ScenarioBars";
import { useIsMobile } from "@/lib/useIsMobile";

export type NarrativeSensitivityChartProps = {
  drivers?: NarrativeSensitivityDriver[] | null;
};

const SOURCE_LABEL: Record<NarrativeSensitivityDriver["source"], string> = {
  optionality: "optionality",
  risk_factor: "filing risk",
  opportunity: "filing opp",
  scenario_delta: "scenario",
  macro: "macro",
};

function fmtSignedDollar(v: number): string {
  if (!Number.isFinite(v)) return "—";
  const abs = Math.abs(v);
  const sign = v >= 0 ? "+" : "−";
  if (abs >= 1000) return `${sign}$${(abs / 1000).toFixed(1)}k`;
  if (abs >= 100) return `${sign}$${abs.toFixed(0)}`;
  return `${sign}$${abs.toFixed(0)}`;
}

export function NarrativeSensitivityChart({ drivers }: NarrativeSensitivityChartProps) {
  if (!Array.isArray(drivers) || drivers.length === 0) return null;

  // Sort defensively (server already does this, but just in case).
  const sorted = [...drivers]
    .filter(
      (d) =>
        typeof d?.magnitude_dollar === "number" &&
        Number.isFinite(d.magnitude_dollar) &&
        typeof d?.name === "string" &&
        d.name.trim().length > 0,
    )
    .sort((a, b) => Math.abs(b.magnitude_dollar) - Math.abs(a.magnitude_dollar));

  if (sorted.length === 0) return null;

  const maxAbs = Math.max(...sorted.map((d) => Math.abs(d.magnitude_dollar)));
  const top = sorted[0];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader
        title="Scenario sensitivity drivers"
        hint="Business-specific levers — what moves the target most"
      />
      <div
        style={{
          padding: "14px 16px",
          background: "var(--card, #16181c)",
          border: "1px solid var(--border, rgba(255,255,255,0.08))",
          borderRadius: 10,
          display: "flex",
          flexDirection: "column",
          gap: 8,
        }}
      >
        {top && (
          <div
            style={{
              fontSize: "0.78rem",
              color: "var(--muted)",
              lineHeight: 1.5,
              marginBottom: 4,
            }}
          >
            What moves the target most, ranked by magnitude.{" "}
            <span style={{ color: "var(--text)", fontWeight: 700 }}>{top.name}</span>{" "}
            is the dominant lever.
          </div>
        )}

        {sorted.map((d, i) => (
          <SensitivityRow key={`${d.name}-${i}`} driver={d} maxAbs={maxAbs} />
        ))}
      </div>
    </div>
  );
}

// Single row — owns its hover state so the rich tooltip renders only for
// the hovered driver. Replaces the native `title=` attribute (dated white
// browser tooltip) with a styled popover matching the rest of the app
// (see Jargon.tsx for the design language: dark card, soft shadow,
// 6px gap below trigger, invisible bridge so the cursor can travel
// from the row into the popover without dismissing it).
function SensitivityRow({
  driver: d,
  maxAbs,
}: {
  driver: NarrativeSensitivityDriver;
  maxAbs: number;
}) {
  const isMobile = useIsMobile();
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement>(null);
  const closeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (closeTimer.current) clearTimeout(closeTimer.current);
    };
  }, []);

  const cancelClose = () => {
    if (closeTimer.current) {
      clearTimeout(closeTimer.current);
      closeTimer.current = null;
    }
  };
  const handleEnter = () => {
    cancelClose();
    setOpen(true);
  };
  const handleLeave = () => {
    cancelClose();
    closeTimer.current = setTimeout(() => setOpen(false), 180);
  };

  const isUp = d.magnitude_dollar >= 0;
  const color = isUp
    ? "var(--tone-good, #4ade80)"
    : "var(--tone-bad, #f87171)";
  const widthPct = (Math.abs(d.magnitude_dollar) / maxAbs) * 50; // half-axis

  return (
    <div
      ref={wrapRef}
      onMouseEnter={handleEnter}
      onMouseLeave={handleLeave}
      style={{
        position: "relative",
        display: "grid",
        gridTemplateColumns: isMobile
          ? "minmax(100px, 1fr) 70px 56px"
          : "minmax(220px, 260px) 1fr 80px",
        gap: isMobile ? 8 : 12,
        alignItems: "center",
        padding: isMobile ? "5px 0" : "6px 0",
        cursor: "help",
      }}
    >
      {/* Driver name — allow wrap to 2 lines so long scenario labels
          stay readable instead of getting cut off. */}
      <div
        style={{
          fontSize: "0.78rem",
          color: "var(--text)",
          fontWeight: 500,
          lineHeight: 1.3,
          display: "-webkit-box",
          WebkitLineClamp: 2,
          WebkitBoxOrient: "vertical",
          overflow: "hidden",
          wordBreak: "break-word",
        }}
      >
        {d.name}
      </div>
              {/* Bar (centered baseline; positive grows right, negative left) */}
              <div
                style={{
                  position: "relative",
                  height: 18,
                  display: "flex",
                  justifyContent: "center",
                }}
              >
                {/* Baseline */}
                <div
                  style={{
                    position: "absolute",
                    top: 0,
                    bottom: 0,
                    left: "50%",
                    width: 1,
                    background: "var(--border, rgba(255,255,255,0.18))",
                  }}
                />
                {/* Track (background, both halves) */}
                <div
                  style={{
                    position: "absolute",
                    left: "0%",
                    top: 7,
                    width: "50%",
                    height: 4,
                    background: "rgba(255,255,255,0.04)",
                    borderRadius: 2,
                  }}
                />
                <div
                  style={{
                    position: "absolute",
                    left: "50%",
                    top: 7,
                    width: "50%",
                    height: 4,
                    background: "rgba(255,255,255,0.04)",
                    borderRadius: 2,
                  }}
                />
                {/* Filled bar */}
                {isUp ? (
                  <div
                    style={{
                      position: "absolute",
                      left: "50%",
                      top: 5,
                      width: `${widthPct}%`,
                      height: 8,
                      background: color,
                      opacity: 0.85,
                      borderRadius: 3,
                    }}
                  />
                ) : (
                  <div
                    style={{
                      position: "absolute",
                      right: "50%",
                      top: 5,
                      width: `${widthPct}%`,
                      height: 8,
                      background: color,
                      opacity: 0.85,
                      borderRadius: 3,
                    }}
                  />
                )}
              </div>
      {/* Signed dollar magnitude */}
      <div
        style={{
          fontSize: "0.74rem",
          fontFamily: "var(--mono, ui-monospace, monospace)",
          fontVariantNumeric: "tabular-nums",
          fontWeight: 700,
          color,
          textAlign: "right",
        }}
      >
        {fmtSignedDollar(d.magnitude_dollar)}
      </div>

      {open && (
        <>
          {/* Invisible bridge between row and popover so the cursor can
              travel into the tooltip without firing onMouseLeave on the
              row. Same pattern as Jargon.tsx. */}
          <span
            aria-hidden="true"
            style={{
              position: "absolute",
              top: "100%",
              left: 0,
              width: "100%",
              height: 8,
              pointerEvents: "auto",
            }}
          />
          <div
            role="tooltip"
            style={{
              position: "absolute",
              top: "calc(100% + 6px)",
              left: 0,
              maxWidth: 360,
              minWidth: 260,
              zIndex: 100,
              padding: "10px 12px",
              background: "var(--card2, #1a1c20)",
              border: "1px solid rgba(255,255,255,0.14)",
              borderRadius: 6,
              boxShadow: "0 8px 24px rgba(0,0,0,0.5)",
              fontSize: "0.78rem",
              lineHeight: 1.5,
              color: "var(--text)",
              textAlign: "left",
              fontWeight: 400,
              letterSpacing: "normal",
              textTransform: "none",
              cursor: "default",
            }}
          >
            <div style={{ fontWeight: 600, marginBottom: 4, color: "var(--text)" }}>
              {d.name}
            </div>
            <div style={{ color: "var(--muted)" }}>{d.mechanism}</div>
            {d.evidence && (
              <div
                style={{
                  marginTop: 6,
                  paddingTop: 6,
                  borderTop: "1px solid rgba(255,255,255,0.08)",
                  fontSize: "0.74rem",
                  color: "rgba(255,255,255,0.65)",
                }}
              >
                <span style={{ color: "rgba(255,255,255,0.5)", fontWeight: 600 }}>
                  Evidence:{" "}
                </span>
                {d.evidence}
              </div>
            )}
            {(d.probability_band || d.source) && (
              <div
                style={{
                  marginTop: 8,
                  paddingTop: 6,
                  borderTop: "1px solid rgba(255,255,255,0.08)",
                  display: "flex",
                  gap: 12,
                  fontSize: "0.7rem",
                  color: "rgba(255,255,255,0.55)",
                  textTransform: "uppercase",
                  letterSpacing: "0.04em",
                }}
              >
                {d.probability_band && (
                  <span>
                    Probability:{" "}
                    <span style={{ color: "var(--text)", fontWeight: 600 }}>
                      {d.probability_band}
                    </span>
                  </span>
                )}
                {d.source && (
                  <span>
                    Source:{" "}
                    <span style={{ color: "var(--text)", fontWeight: 600 }}>
                      {SOURCE_LABEL[d.source] || d.source}
                    </span>
                  </span>
                )}
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
