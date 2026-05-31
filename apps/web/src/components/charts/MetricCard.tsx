"use client";

import { CHART_COLORS, SEVERITY_COLORS } from "./theme";

type Props = {
  label: string;
  value: string | number;
  sublabel?: string;
  delta?: string | number;
  deltaDirection?: "up" | "down" | "neutral";
  severity?: "critical" | "warning" | "info" | "positive";
  compact?: boolean;
};

export function MetricCard({ label, value, sublabel, delta, deltaDirection, severity, compact }: Props) {
  const severityColor = severity ? SEVERITY_COLORS[severity] : undefined;
  const bgTint = severity
    ? severity === "critical" ? CHART_COLORS.negativeFaint
    : severity === "warning" ? CHART_COLORS.warningFaint
    : severity === "positive" ? CHART_COLORS.positiveFaint
    : CHART_COLORS.infoFaint
    : CHART_COLORS.cardBg;

  const deltaColor = deltaDirection === "up" ? CHART_COLORS.positive
    : deltaDirection === "down" ? CHART_COLORS.negative
    : CHART_COLORS.muted;

  return (
    <div
      className="vizMetricCard"
      style={{
        background: bgTint,
        borderLeft: severityColor ? `3px solid ${severityColor}` : undefined,
        padding: compact ? "6px 10px" : "10px 14px",
      }}
    >
      <div className="vizMetricLabel">{label}</div>
      <div
        className="vizMetricValue"
        style={{
          color: severityColor || CHART_COLORS.labelFill,
          fontSize: compact ? "1rem" : "1.25rem",
        }}
      >
        {typeof value === "number" ? value.toLocaleString(undefined, { maximumFractionDigits: 1 }) : value}
        {delta !== undefined && (
          <span className="vizMetricDelta" style={{ color: deltaColor }}>
            {deltaDirection === "up" ? " \u2191" : deltaDirection === "down" ? " \u2193" : " "}{delta}
          </span>
        )}
      </div>
      {sublabel && <div className="vizMetricSublabel">{sublabel}</div>}
    </div>
  );
}
