"use client";

/**
 * FairValueCurve — the Monte-Carlo fair-value PROBABILITY DENSITY, reconstructed
 * from the engine's persisted quantile grid (p10·p25·p50·p75·p90). The density is
 * the finite-difference derivative of the empirical CDF through those anchors, so
 * it faithfully shows the skew the MC produced (e.g. a long right tail), not just
 * a flat band. The current price ("Now"), the base fair value (p50), the p10–p90
 * interval, and the bear/base/bull scenario points are overlaid.
 *
 * Degrades: p25/p75 optional (falls back to midpoint interpolation). Renders
 * nothing without a valid p10<p50<p90. Tokens only (SVG uses var() fills).
 */
import React from "react";

function usd(x?: number | null): string {
  if (typeof x !== "number" || !Number.isFinite(x)) return "—";
  return `$${x.toLocaleString(undefined, { maximumFractionDigits: x < 10 ? 2 : 0 })}`;
}

type Scen = { kind?: string | null; fair_value?: number | null };

export function FairValueCurve({
  p10,
  p25,
  p50,
  p75,
  p90,
  spot,
  scenarios,
}: {
  p10?: number | null;
  p25?: number | null;
  p50?: number | null;
  p75?: number | null;
  p90?: number | null;
  spot?: number | null;
  scenarios?: Scen[] | null;
}) {
  if (
    typeof p10 !== "number" ||
    typeof p50 !== "number" ||
    typeof p90 !== "number" ||
    p90 <= p10
  ) {
    return null;
  }
  const q25 = typeof p25 === "number" ? p25 : (p10 + p50) / 2;
  const q75 = typeof p75 === "number" ? p75 : (p50 + p90) / 2;

  // visual tail bounds (~2nd/98th pct so the density closes to zero at the edges)
  const lo = Math.max(0.01, p10 - (q25 - p10) * 1.2);
  const hi = p90 + (p90 - q75) * 1.2;

  // empirical CDF anchors → piecewise density at interval midpoints
  const cdf: [number, number][] = [
    [lo, 0.02], [p10, 0.1], [q25, 0.25], [p50, 0.5], [q75, 0.75], [p90, 0.9], [hi, 0.98],
  ];
  const dens: [number, number][] = [];
  for (let i = 0; i < cdf.length - 1; i++) {
    const [x0, c0] = cdf[i];
    const [x1, c1] = cdf[i + 1];
    const dx = x1 - x0;
    dens.push([(x0 + x1) / 2, dx > 0 ? (c1 - c0) / dx : 0]);
  }
  const pts: [number, number][] = [[lo, 0], ...dens, [hi, 0]];
  const maxD = Math.max(...pts.map((p) => p[1])) || 1;

  const W = 320, H = 110, PAD = 4, BASE = H - 14;
  const xdom = hi - lo || 1;
  const X = (v: number) =>
    PAD + Math.max(0, Math.min(1, (v - lo) / xdom)) * (W - 2 * PAD);
  const Y = (d: number) => BASE - (d / maxD) * (BASE - 8);

  // Catmull-Rom → cubic bezier for a smooth density outline
  const sp = pts.map(([x, d]) => [X(x), Y(d)] as [number, number]);
  let path = `M ${sp[0][0].toFixed(1)} ${sp[0][1].toFixed(1)}`;
  for (let i = 0; i < sp.length - 1; i++) {
    const p0 = sp[Math.max(0, i - 1)];
    const p1 = sp[i];
    const p2 = sp[i + 1];
    const p3 = sp[Math.min(sp.length - 1, i + 2)];
    const c1x = p1[0] + (p2[0] - p0[0]) / 6;
    const c1y = p1[1] + (p2[1] - p0[1]) / 6;
    const c2x = p2[0] - (p3[0] - p1[0]) / 6;
    const c2y = p2[1] - (p3[1] - p1[1]) / 6;
    path += ` C ${c1x.toFixed(1)} ${c1y.toFixed(1)}, ${c2x.toFixed(1)} ${c2y.toFixed(1)}, ${p2[0].toFixed(1)} ${p2[1].toFixed(1)}`;
  }
  const area = `${path} L ${X(hi).toFixed(1)} ${BASE} L ${X(lo).toFixed(1)} ${BASE} Z`;

  const hasSpot = typeof spot === "number" && Number.isFinite(spot);
  const scen = (scenarios || []).filter((s) => typeof s?.fair_value === "number");

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      <div
        style={{
          fontSize: "0.62rem",
          fontWeight: 700,
          letterSpacing: "0.06em",
          textTransform: "uppercase",
          color: "var(--muted)",
        }}
      >
        Fair-value distribution
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" style={{ display: "block", overflow: "visible" }}>
        <defs>
          <linearGradient id="xeFvFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="var(--accent)" stopOpacity="0.28" />
            <stop offset="100%" stopColor="var(--accent)" stopOpacity="0.03" />
          </linearGradient>
        </defs>
        {/* p10–p90 interval shade */}
        <rect
          x={X(p10)}
          y={4}
          width={Math.max(0, X(p90) - X(p10))}
          height={BASE - 4}
          fill="var(--accent-bg)"
          opacity={0.4}
        />
        {/* density */}
        <path d={area} fill="url(#xeFvFill)" />
        <path d={path} fill="none" stroke="var(--accent)" strokeWidth={1.6} />
        {/* p50 (base) */}
        <line x1={X(p50)} y1={4} x2={X(p50)} y2={BASE} stroke="var(--accent)" strokeWidth={1.4} strokeDasharray="2 2" />
        {/* spot (Now) */}
        {hasSpot && (
          <>
            <line x1={X(spot!)} y1={2} x2={X(spot!)} y2={BASE} stroke="var(--text)" strokeWidth={1.5} />
            <text x={X(spot!)} y={-1} fontSize="7" fontWeight={700} fill="var(--text-2)" textAnchor="middle">
              Now
            </text>
          </>
        )}
        {/* baseline */}
        <line x1={PAD} y1={BASE} x2={W - PAD} y2={BASE} stroke="var(--border)" strokeWidth={1} />
        {/* scenario markers */}
        {scen.map((s, i) => (
          <circle
            key={i}
            cx={X(s.fair_value!)}
            cy={BASE}
            r={2.6}
            fill={
              s.kind === "bull"
                ? "var(--tone-good)"
                : s.kind === "bear"
                ? "var(--tone-bad)"
                : "var(--text-2)"
            }
          />
        ))}
      </svg>
      {/* tick labels */}
      <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.7rem" }}>
        <span style={{ color: "var(--tone-bad)" }}>{usd(p10)}</span>
        <span style={{ color: "var(--text)", fontWeight: 600 }}>
          {usd(p50)} <span style={{ color: "var(--muted)", fontWeight: 400 }}>base</span>
        </span>
        <span style={{ color: "var(--tone-good)" }}>{usd(p90)}</span>
      </div>
    </div>
  );
}
