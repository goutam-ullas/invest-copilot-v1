"use client";

/**
 * TriggerChips — the bear/base/bull scenario falsifiers as compact chips. Each
 * chip names the watch metric + threshold + deadline; these are the SAME
 * structured triggers that (a) drive the engine's re-analysis watcher and (b)
 * can be adopted as a user's ACC revisit condition. Clicking a chip jumps to the
 * "What's next" section (via onTriggerClick).
 *
 * Tokens only. Renders nothing without scenarios.
 */
import React from "react";
import type { XeScenario } from "./xeTypes";

const KIND_TONE: Record<string, { fg: string; bg: string; bd: string }> = {
  bear: { fg: "var(--tone-bad)", bg: "var(--tone-bad-bg)", bd: "var(--tone-bad-border)" },
  base: { fg: "var(--text-2)", bg: "var(--card2)", bd: "var(--border)" },
  bull: { fg: "var(--tone-good)", bg: "var(--tone-good-bg)", bd: "var(--tone-good-border)" },
};

function fmtThreshold(t?: { threshold?: number | null; unit?: string | null } | null): string {
  if (!t || typeof t.threshold !== "number") return "";
  const unit = (t.unit || "").toLowerCase();
  if (unit === "usd") return `$${t.threshold.toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
  return `${t.threshold.toFixed(1)}%`;
}

const METRIC_LABEL: Record<string, string> = {
  revenue_growth_yoy: "revenue growth",
  operating_margin: "operating margin",
  price_return: "price",
};

function chipLabel(sc: XeScenario): string {
  const t = sc.trigger || {};
  const metric = METRIC_LABEL[String(t.metric || "")] || t.metric || "metric";
  const dir = t.comparator === "above" ? "above" : "below";
  const thr = fmtThreshold(t);
  return `${metric} ${dir} ${thr}`.trim();
}

export function TriggerChips({
  scenarios,
  onTriggerClick,
}: {
  scenarios?: XeScenario[] | null;
  onTriggerClick?: () => void;
}) {
  const list = (scenarios || []).filter((s) => s && s.trigger && s.trigger.metric);
  if (list.length === 0) return null;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      <div
        style={{
          fontSize: "0.62rem",
          fontWeight: 700,
          letterSpacing: "0.06em",
          textTransform: "uppercase",
          color: "var(--muted)",
        }}
      >
        What would change the call
      </div>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        {list.map((sc, i) => {
          const kind = String(sc.kind || "base").toLowerCase();
          const tone = KIND_TONE[kind] || KIND_TONE.base;
          const deadline = sc.trigger?.deadline;
          return (
            <button
              key={`${kind}-${i}`}
              type="button"
              onClick={onTriggerClick}
              title={sc.trigger?.rationale || undefined}
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 8,
                padding: "6px 11px",
                background: tone.bg,
                border: `1px solid ${tone.bd}`,
                borderRadius: 999,
                cursor: onTriggerClick ? "pointer" : "default",
                fontFamily: "inherit",
                textAlign: "left",
              }}
            >
              <span
                style={{
                  fontSize: "0.56rem",
                  fontWeight: 800,
                  letterSpacing: "0.05em",
                  textTransform: "uppercase",
                  color: tone.fg,
                }}
              >
                {kind}
              </span>
              <span style={{ fontSize: "0.76rem", color: "var(--text)" }}>
                {chipLabel(sc)}
              </span>
              {deadline && (
                <span style={{ fontSize: "0.68rem", color: "var(--muted)" }}>
                  by {String(deadline).slice(0, 10)}
                </span>
              )}
            </button>
          );
        })}
      </div>
    </div>
  );
}
