"use client";

/**
 * FairValueBand — the base-rate-anchored fair-value interval (p10 · p50 · p90)
 * with the current price ("Now") marked inside it. The engine's headline is a
 * DISTRIBUTION, not a point — this band is the signature visual of that.
 *
 * Tokens only. Renders nothing without a valid p10<p50<p90 triple.
 */
import React from "react";

function usd(x?: number | null): string {
  if (typeof x !== "number" || !Number.isFinite(x)) return "—";
  return `$${x.toLocaleString(undefined, { maximumFractionDigits: x < 10 ? 2 : 0 })}`;
}

export function FairValueBand({
  p10,
  p50,
  p90,
  spot,
}: {
  p10?: number | null;
  p50?: number | null;
  p90?: number | null;
  spot?: number | null;
}) {
  if (
    typeof p10 !== "number" ||
    typeof p50 !== "number" ||
    typeof p90 !== "number" ||
    p90 <= p10
  ) {
    return null;
  }
  const span = p90 - p10;
  const pos = (v: number) => Math.max(0, Math.min(100, ((v - p10) / span) * 100));
  const p50Pct = pos(p50);
  const hasSpot = typeof spot === "number" && Number.isFinite(spot);
  const spotPct = hasSpot ? pos(spot!) : null;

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
        Fair-value range
      </div>

      {/* the track */}
      <div style={{ position: "relative", padding: "18px 0 2px" }}>
        <div
          style={{
            position: "relative",
            height: 8,
            borderRadius: 999,
            background:
              "linear-gradient(90deg, var(--tone-bad-bg), var(--tone-warn-bg), var(--tone-good-bg))",
            border: "1px solid var(--border)",
          }}
        >
          {/* p50 marker */}
          <div
            title={`Base fair value ${usd(p50)}`}
            style={{
              position: "absolute",
              left: `${p50Pct}%`,
              top: -4,
              width: 3,
              height: 16,
              borderRadius: 2,
              background: "var(--accent)",
              transform: "translateX(-50%)",
            }}
          />
          {/* spot marker (Now) */}
          {spotPct !== null && (
            <div
              title={`Now ${usd(spot)}`}
              style={{
                position: "absolute",
                left: `${spotPct}%`,
                top: -12,
                transform: "translateX(-50%)",
                display: "flex",
                flexDirection: "column",
                alignItems: "center",
                gap: 2,
              }}
            >
              <span
                style={{
                  fontSize: "0.55rem",
                  fontWeight: 700,
                  color: "var(--text-2)",
                  whiteSpace: "nowrap",
                }}
              >
                Now
              </span>
              <div
                style={{
                  width: 2,
                  height: 20,
                  background: "var(--text)",
                }}
              />
            </div>
          )}
        </div>
      </div>

      {/* tick labels */}
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          fontSize: "0.72rem",
        }}
      >
        <span style={{ color: "var(--tone-bad)" }}>{usd(p10)}</span>
        <span style={{ color: "var(--text)", fontWeight: 600 }}>
          {usd(p50)} <span style={{ color: "var(--muted)", fontWeight: 400 }}>base</span>
        </span>
        <span style={{ color: "var(--tone-good)" }}>{usd(p90)}</span>
      </div>
    </div>
  );
}
