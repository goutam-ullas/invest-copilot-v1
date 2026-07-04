"use client";

/**
 * ExpectedReturnBar — the expected total return decomposed into three additive
 * legs: carry (shareholder yield) + fundamental (earnings-power compounding) +
 * rerating (multiple convergence). A proportional stacked bar sized by each
 * leg's ABSOLUTE magnitude, plus a signed-% readout per leg and the total.
 *
 * Tokens only. Renders nothing when no leg is present.
 */
import React from "react";

const LEGS = [
  { key: "carry", label: "Carry", color: "var(--tone-info)" },
  { key: "fundamental", label: "Fundamental", color: "var(--accent)" },
  { key: "rerating", label: "Rerating", color: "var(--tone-good)" },
] as const;

function pct(x?: number | null): string {
  if (typeof x !== "number" || !Number.isFinite(x)) return "—";
  return `${x >= 0 ? "+" : ""}${(x * 100).toFixed(1)}%`;
}

export function ExpectedReturnBar({
  carry,
  fundamental,
  rerating,
  total,
}: {
  carry?: number | null;
  fundamental?: number | null;
  rerating?: number | null;
  total?: number | null;
}) {
  const vals: Record<string, number> = {
    carry: typeof carry === "number" ? carry : 0,
    fundamental: typeof fundamental === "number" ? fundamental : 0,
    rerating: typeof rerating === "number" ? rerating : 0,
  };
  const present = LEGS.some((l) => typeof (l.key === "carry" ? carry : l.key === "fundamental" ? fundamental : rerating) === "number");
  if (!present) return null;

  const absSum =
    Math.abs(vals.carry) + Math.abs(vals.fundamental) + Math.abs(vals.rerating);
  const total_ =
    typeof total === "number" ? total : vals.carry + vals.fundamental + vals.rerating;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "baseline",
        }}
      >
        <span
          style={{
            fontSize: "0.62rem",
            fontWeight: 700,
            letterSpacing: "0.06em",
            textTransform: "uppercase",
            color: "var(--muted)",
          }}
        >
          Expected return (annual)
        </span>
        <span
          style={{
            fontSize: "0.9rem",
            fontWeight: 700,
            color: total_ >= 0 ? "var(--tone-good)" : "var(--tone-bad)",
          }}
        >
          {pct(total_)}
        </span>
      </div>

      {/* proportional stacked bar (absolute magnitudes) */}
      {absSum > 0 && (
        <div
          style={{
            display: "flex",
            height: 10,
            borderRadius: 999,
            overflow: "hidden",
            border: "1px solid var(--border)",
          }}
        >
          {LEGS.map((l) => {
            const v = vals[l.key];
            const w = (Math.abs(v) / absSum) * 100;
            if (w <= 0) return null;
            return (
              <div
                key={l.key}
                title={`${l.label} ${pct(v)}`}
                style={{
                  width: `${w}%`,
                  background: l.color,
                  opacity: v < 0 ? 0.4 : 1,
                }}
              />
            );
          })}
        </div>
      )}

      {/* per-leg signed readout */}
      <div style={{ display: "flex", gap: 14, flexWrap: "wrap" }}>
        {LEGS.map((l) => {
          const raw = l.key === "carry" ? carry : l.key === "fundamental" ? fundamental : rerating;
          if (typeof raw !== "number") return null;
          return (
            <span
              key={l.key}
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 6,
                fontSize: "0.74rem",
                color: "var(--text-2)",
              }}
            >
              <span
                aria-hidden
                style={{
                  width: 8,
                  height: 8,
                  borderRadius: 2,
                  background: l.color,
                  opacity: raw < 0 ? 0.4 : 1,
                }}
              />
              {l.label}{" "}
              <span style={{ color: "var(--text)", fontWeight: 600 }}>{pct(raw)}</span>
            </span>
          );
        })}
      </div>
    </div>
  );
}
