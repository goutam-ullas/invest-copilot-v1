"use client";

import { scoreColor } from "@/lib/signals";

type Dimension = {
  key: string;
  label: string;
  shortLabel: string;
  value: number | null | undefined;
};

const DIMENSIONS: Dimension[] = [
  { key: "valuation", label: "Valuation", shortLabel: "VAL", value: null },
  { key: "quality", label: "Quality", shortLabel: "QUA", value: null },
  { key: "momentum", label: "Momentum", shortLabel: "MOM", value: null },
  { key: "consensus", label: "Consensus", shortLabel: "CON", value: null },
  { key: "risk", label: "Risk", shortLabel: "RSK", value: null },
];

type Props = {
  scorecard: Record<string, any> | null | undefined;
  /** Compact mode for use in HoldingDetail header */
  compact?: boolean;
};

export function ScorecardDisplay({ scorecard, compact = false }: Props) {
  if (!scorecard) return null;

  const dims = DIMENSIONS.map((d) => ({
    ...d,
    value: typeof scorecard[d.key] === "number" ? Math.round(scorecard[d.key]) : null,
  }));

  // Check if we have any actual values
  const hasValues = dims.some((d) => d.value != null);
  if (!hasValues) return null;

  if (compact) {
    return (
      <div style={{ display: "flex", gap: 8 }}>
        {dims.map((d) => (
          <div
            key={d.key}
            style={{
              display: "flex",
              alignItems: "center",
              gap: 4,
            }}
            title={d.label}
          >
            <span style={{ fontSize: "0.6rem", color: "var(--muted)", fontWeight: 600, letterSpacing: "0.04em" }}>
              {d.shortLabel}
            </span>
            <span style={{ fontSize: "0.78rem", fontWeight: 700, color: d.value != null ? scoreColor(d.value) : "var(--muted)" }}>
              {d.value ?? "\u2014"}
            </span>
          </div>
        ))}
      </div>
    );
  }

  return (
    <div style={{ display: "flex", gap: 10, justifyContent: "center" }}>
      {dims.map((d) => {
        const color = d.value != null ? scoreColor(d.value) : "var(--muted)";
        const display = d.value ?? "\u2014";
        return (
          <div
            key={d.key}
            style={{
              flex: "0 0 auto",
              textAlign: "center",
              minWidth: 64,
            }}
            title={d.label}
          >
            {/* Score circle */}
            <div
              style={{
                width: 56,
                height: 56,
                borderRadius: "50%",
                border: `2.5px solid ${color}`,
                background: `${color}10`,
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                margin: "0 auto 6px",
              }}
            >
              <span style={{ fontSize: "1.15rem", fontWeight: 800, color, letterSpacing: "-0.02em" }}>
                {display}
              </span>
            </div>
            {/* Label */}
            <div style={{ fontSize: "0.62rem", fontWeight: 700, color: "var(--muted)", letterSpacing: "0.06em", textTransform: "uppercase" as const }}>
              {d.shortLabel}
            </div>
            <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 1 }}>
              {d.label}
            </div>
          </div>
        );
      })}
    </div>
  );
}
