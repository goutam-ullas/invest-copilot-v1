/**
 * Small bar forms shared by the landing page and the product, so a figure that
 * is a relation is drawn the same way wherever it appears:
 *
 *  - BuildBar     parts that add up to a whole, on a 0–100% track
 *  - CompareBars  a few amounts on one scale, the largest sets it
 *  - EvidenceBar  claims for against claims against, the lean in colour
 *
 * Pure render, no client state, so server and client components both import it.
 * Styles live in globals.css under `.bars…`; colours come from tokens only.
 */
import React from "react";

export function BuildBar({ parts, total, label, axis = "of the whole portfolio" }: {
  parts: { label: string; pct: number; swatch: string }[];
  total: string;
  label: string;
  axis?: string | null;
}) {
  const sum = parts.reduce((a, p) => a + p.pct, 0);
  return (
    <div className="barsBuild" role="img" aria-label={label}>
      <div className="barsBuildTrack">
        {parts.map((p) => (
          <span key={p.label} className="barsBuildSeg" style={{ width: `${Math.max(0, p.pct)}%`, background: p.swatch }} title={`${p.label} ${p.pct.toFixed(1)}%`} />
        ))}
        <span className="barsBuildTotal rd-num" style={{ left: `${Math.min(100, sum)}%` }}>{total}</span>
      </div>
      {axis ? <div className="barsBuildAxis" aria-hidden><span>0%</span><span>{axis}</span><span>100%</span></div> : null}
    </div>
  );
}

export function CompareBars({ rows, label }: {
  rows: { label: string; value: string; amt: number; tone: string }[];
  label: string;
}) {
  const max = Math.max(1e-9, ...rows.map((r) => Math.abs(r.amt)));
  return (
    <div className="barsCmp" role="img" aria-label={label}>
      {rows.map((r) => (
        <div key={r.label} className="barsCmpRow">
          <span className="barsCmpLabel">{r.label}</span>
          <span className="barsCmpTrack"><span className="barsCmpFill" style={{ width: `${(Math.abs(r.amt) / max) * 100}%`, background: r.tone }} /></span>
          <span className="barsCmpVal rd-num">{r.value}</span>
        </div>
      ))}
    </div>
  );
}

/** Claims for and against one driver. `lean` colours the text; the bar is the counts. */
export function EvidenceBar({ lean, claimsFor, claimsAgainst, children }: {
  lean: "higher" | "lower" | "mixed" | "noted" | string | null | undefined;
  claimsFor: number;
  claimsAgainst: number;
  children?: React.ReactNode;
}) {
  const tone = lean === "higher" ? "var(--tone-good)" : lean === "lower" ? "var(--tone-bad)" : "var(--muted)";
  const total = claimsFor + claimsAgainst;
  return (
    <span className="barsEv" style={{ color: tone }}>
      {total > 0 ? (
        <span className="barsEvBar" aria-hidden>
          <i className="barsEvFor" style={{ flex: claimsFor }} />
          <i className="barsEvAgainst" style={{ flex: claimsAgainst }} />
        </span>
      ) : null}
      <span className="barsEvText">{children}</span>
    </span>
  );
}

/** A small colour swatch for a legend entry. */
export function Swatch({ color }: { color: string }) {
  return <i className="barsSwatch" style={{ background: color }} aria-hidden />;
}
