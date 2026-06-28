"use client";

import type { ForwardDemand, DemandComponent, MarginBridgeLeg } from "@/lib/types";

// "What's driving demand" — the real-economy depth program's reader-facing
// element. Renders the industry's headline forward demand DECOMPOSED into named
// end-markets (share · growth · trend · where the Street mis-weights it), so the
// reader always SEES "+x% driven by [named drivers]" regardless of whether the
// Lead Analyst chose to lead its variant with it. Pure render — the parent
// fetches and only mounts this when a real decomposition exists.

function pct(v?: number | null, digits = 0): string | null {
  if (v === null || v === undefined || !isFinite(v)) return null;
  return `${v >= 0 ? "+" : ""}${(v * 100).toFixed(digits)}%`;
}

function bps(v?: number | null): string | null {
  if (v === null || v === undefined || !isFinite(v)) return null;
  return `${v >= 0 ? "+" : ""}${Math.round(v)}bps`;
}

function MarginLeg({ leg }: { leg: MarginBridgeLeg }) {
  const b = bps(leg.contribution_bps);
  const bv = leg.contribution_bps;
  const bColor =
    bv === null || bv === undefined || !isFinite(bv)
      ? "var(--muted)"
      : bv > 0
      ? "var(--tone-good)"
      : bv < 0
      ? "var(--tone-bad)"
      : "var(--muted)";
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
      <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: 10 }}>
        <span style={{ fontSize: 13, color: "var(--text)", fontWeight: 500 }}>{leg.driver}</span>
        {b ? (
          <span style={{ fontSize: 12.5, color: bColor, fontWeight: 600, fontVariantNumeric: "tabular-nums", flexShrink: 0 }}>{b}</span>
        ) : null}
      </div>
      {leg.mechanism ? (
        <div style={{ fontSize: 11.5, color: "var(--muted)", lineHeight: 1.45 }}>{leg.mechanism}</div>
      ) : null}
      {leg.competitive_basis ? (
        <div style={{ fontSize: 11.5, color: "var(--text-2)", lineHeight: 1.45 }}>
          <span style={{ fontWeight: 600 }}>Competitive basis: </span>{leg.competitive_basis}
        </div>
      ) : null}
    </div>
  );
}

function ComponentRow({ c, maxShare }: { c: DemandComponent; maxShare: number }) {
  const share = Number(c.share_pct);
  const hasShare = isFinite(share) && share > 0;
  const g = pct(c.growth, 0);
  const gv = c.growth;
  const gColor =
    gv === null || gv === undefined || !isFinite(gv)
      ? "var(--muted)"
      : gv > 0.005
      ? "var(--tone-good)"
      : gv < -0.005
      ? "var(--tone-bad)"
      : "var(--muted)";
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
      <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: 10 }}>
        <span style={{ fontSize: 13, color: "var(--text)", fontWeight: 500 }}>{c.name}</span>
        <span style={{ display: "flex", alignItems: "baseline", gap: 8, flexShrink: 0 }}>
          {hasShare ? <span style={{ fontSize: 12, color: "var(--muted)", fontVariantNumeric: "tabular-nums" }}>~{Math.round(share)}%</span> : null}
          {g ? (
            <span style={{ fontSize: 12.5, color: gColor, fontWeight: 600, fontVariantNumeric: "tabular-nums" }}>{g}</span>
          ) : null}
          {c.trend ? <span style={{ fontSize: 11, color: "var(--muted)" }}>{c.trend}</span> : null}
        </span>
      </div>
      {hasShare ? (
        <div style={{ height: 4, background: "var(--border-soft, var(--border))", borderRadius: 3, overflow: "hidden" }}>
          <div style={{ width: `${Math.max(4, Math.min(100, (share / maxShare) * 100))}%`, height: "100%", background: "var(--text-2)", opacity: 0.45, borderRadius: 3 }} />
        </div>
      ) : null}
      {c.consensus_gap ? (
        <div style={{ fontSize: 11.5, color: "var(--muted)", lineHeight: 1.45 }}>{c.consensus_gap}</div>
      ) : null}
    </div>
  );
}

export function DemandComposition({ data }: { data: ForwardDemand }) {
  const ids = data.industry_demand_supply;
  const comp = ids?.demand_composition;
  const comps = (comp?.components ?? []).filter((c) => c && c.name);
  const margin = ids?.margin_composition;
  const legs = (margin?.bridge ?? []).filter((l) => l && l.driver);
  // Render when EITHER the demand decomposition OR the margin bridge is present.
  if (!comps.length && !legs.length) return null;

  const headline = pct(comp?.headline_growth, 0);
  const variant = ids?.variant_vs_consensus;
  const maxShare = Math.max(...comps.map((c) => Number(c.share_pct) || 0), 1);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      {comps.length > 0 ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 9 }}>
          <div style={{ fontSize: 13, color: "var(--text-2)", lineHeight: 1.5 }}>
            {data.industry ? <span style={{ color: "var(--text)", fontWeight: 600 }}>{data.industry}</span> : "Industry"}
            {headline ? (
              <>
                {" "}forward demand{" "}
                <span style={{ color: "var(--text)", fontWeight: 600, fontVariantNumeric: "tabular-nums" }}>{headline}</span>
                {" "}— broken down by the end-markets driving it, not a single number:
              </>
            ) : (
              <> forward demand by end-market:</>
            )}
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 9 }}>
            {comps.map((c, i) => (
              <ComponentRow key={i} c={c} maxShare={maxShare} />
            ))}
          </div>
          {comp?.swing_factor ? (
            <div style={{ fontSize: 12, color: "var(--muted)", lineHeight: 1.5 }}>
              <span style={{ color: "var(--text-2)", fontWeight: 600 }}>What tips the mix: </span>
              {comp.swing_factor}
            </div>
          ) : null}
        </div>
      ) : null}

      {legs.length > 0 ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 9 }}>
          <div style={{ fontSize: 13, color: "var(--text-2)", lineHeight: 1.5 }}>
            And the <span style={{ color: "var(--text)", fontWeight: 600 }}>margin path</span> — decomposed into its price, cost and mix drivers:
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 9 }}>
            {legs.map((l, i) => (
              <MarginLeg key={i} leg={l} />
            ))}
          </div>
          {margin?.pricing_power_basis ? (
            <div style={{ fontSize: 12, color: "var(--muted)", lineHeight: 1.5 }}>
              <span style={{ color: "var(--text-2)", fontWeight: 600 }}>Can they hold price? </span>
              {margin.pricing_power_basis}
            </div>
          ) : null}
        </div>
      ) : null}

      {variant?.has_variant && variant?.claim ? (
        <div
          style={{
            marginTop: 2,
            padding: "10px 12px",
            background: "var(--card2, var(--card))",
            border: "1px solid var(--border)",
            borderRadius: 8,
            fontSize: 12.5,
            color: "var(--text-2)",
            lineHeight: 1.55,
          }}
        >
          <span style={{ color: "var(--text)", fontWeight: 600 }}>Where Dawo differs from the Street: </span>
          {variant.claim}
        </div>
      ) : null}
    </div>
  );
}
