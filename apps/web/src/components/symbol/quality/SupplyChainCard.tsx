"use client";

import React, { useState } from "react";
import type { SupplyChain, SupplyChainParty } from "@/lib/symbolTypes";

const RISK_CONFIG: Record<string, { tone: string; chip: string }> = {
  HIGH: { tone: "var(--tone-bad, #f87171)", chip: "Concentrated" },
  MEDIUM: { tone: "var(--tone-warn, #f59e0b)", chip: "Some concentration" },
  LOW: { tone: "var(--tone-good, #22c55e)", chip: "Diversified" },
};

function verdict(sc: SupplyChain, symbol: string): string {
  const risk = sc.concentration_risk;
  const top3 = sc.top3_customer_pct;
  const top = sc.top_customer_name;
  if (risk === "HIGH") {
    return top3
      ? `${symbol}'s revenue is concentrated — its top customers are roughly ${Math.round(top3)}% of sales${top ? `, led by ${top}` : ""}. A loss there would hurt.`
      : `${symbol}'s revenue leans on a few large customers — concentration risk to watch.`;
  }
  if (risk === "MEDIUM") {
    return top3
      ? `Moderate customer concentration — the top customers are about ${Math.round(top3)}% of ${symbol}'s sales.`
      : `${symbol} has some customer concentration worth noting.`;
  }
  return `${symbol}'s customer base looks well diversified — no single buyer dominates revenue.`;
}

function PartyList({ title, parties }: { title: string; parties: SupplyChainParty[] }) {
  if (!parties.length) return null;
  return (
    <div style={{ marginTop: 8 }}>
      <div style={{ fontSize: "0.64rem", color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.05em", marginBottom: 4 }}>
        {title}
      </div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
        {parties.map((p, i) => (
          <span
            key={`${p.name}-${i}`}
            style={{
              fontSize: "0.72rem",
              color: "var(--text)",
              background: "var(--card2, var(--surface))",
              border: "1px solid var(--border-soft, var(--border))",
              borderRadius: 6,
              padding: "3px 8px",
            }}
          >
            {p.name}
            {p.concentration_pct != null && Number.isFinite(p.concentration_pct) && (
              <span className="rd-num" style={{ color: "var(--text-2)", marginLeft: 5 }}>{Math.round(p.concentration_pct)}%</span>
            )}
          </span>
        ))}
      </div>
    </div>
  );
}

export function SupplyChainCard({
  supplyChain,
  symbol,
  gated,
}: {
  supplyChain?: SupplyChain | null;
  symbol: string;
  gated?: boolean;
}) {
  const [open, setOpen] = useState(true);
  if (!supplyChain || !supplyChain.concentration_risk) return null;

  const cfg = RISK_CONFIG[supplyChain.concentration_risk] || RISK_CONFIG.MEDIUM;
  const customers = supplyChain.customers || [];
  const suppliers = supplyChain.suppliers || [];
  const single = supplyChain.single_source_count || 0;
  const hasNamed = customers.length > 0 || suppliers.length > 0;

  return (
    <div
      style={{
        padding: "14px 16px",
        background: "var(--card, #16181c)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderRadius: 10,
      }}
    >
      {/* Header */}
      <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8 }}>
        <span
          style={{
            fontSize: "0.7rem", fontWeight: 700, textTransform: "uppercase",
            letterSpacing: "0.06em", color: "var(--muted)",
          }}
        >
          Customer Concentration
        </span>
        <span
          style={{
            fontSize: "0.62rem", fontWeight: 700, color: cfg.tone,
            padding: "2px 7px", borderRadius: 4,
            background: `color-mix(in srgb, ${cfg.tone} 12%, transparent)`,
            border: `1px solid color-mix(in srgb, ${cfg.tone} 25%, transparent)`,
          }}
        >
          {cfg.chip}
        </span>
        {(supplyChain.customer_count != null || supplyChain.supplier_count != null) && (
          <span style={{ fontSize: "0.6rem", color: "var(--muted)", marginLeft: "auto" }}>
            <span className="rd-num">{supplyChain.customer_count ?? 0}</span> customers · <span className="rd-num">{supplyChain.supplier_count ?? 0}</span> suppliers
          </span>
        )}
      </div>

      {/* Verdict */}
      <div style={{ fontSize: "0.82rem", color: "var(--text)", lineHeight: 1.4 }}>
        {verdict(supplyChain, symbol)}
      </div>
      {single > 0 && (
        <div style={{ fontSize: "0.72rem", color: "var(--tone-warn, #f59e0b)", marginTop: 4 }}>
          <span className="rd-num">{single}</span> single-source supplier {single === 1 ? "dependency" : "dependencies"} flagged.
        </div>
      )}

      {/* Named counterparties — Pro only */}
      {(hasNamed || gated) && (
        <>
          <button
            type="button"
            onClick={() => setOpen((o) => !o)}
            style={{
              background: "transparent", border: "none", padding: 0, cursor: "pointer",
              fontFamily: "inherit", fontSize: "0.66rem", color: "var(--muted)", marginTop: 6,
            }}
          >
            {open ? "Hide counterparties" : "Show named customers & suppliers"}
          </button>
          {open && (
            <div style={{ marginTop: 4 }}>
              {gated || !hasNamed ? (
                <div
                  style={{
                    padding: "8px 12px", background: "var(--surface, var(--card2))",
                    border: "1px solid var(--border-soft, var(--border))", borderRadius: 6,
                    color: "var(--muted)", fontSize: "0.68rem",
                  }}
                >
                  {gated
                    ? "Named customers & suppliers available on Pro"
                    : "No specific counterparties named in the latest filing"}
                </div>
              ) : (
                <>
                  <PartyList title="Customers" parties={customers} />
                  <PartyList title="Suppliers" parties={suppliers} />
                  {supplyChain.as_of && (
                    <div style={{ fontSize: "0.6rem", color: "var(--muted)", marginTop: 8 }}>
                      From the latest 10-K / 20-F filing.
                    </div>
                  )}
                </>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
