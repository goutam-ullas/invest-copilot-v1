"use client";

import { useAuth } from "@/providers/AuthProvider";
import { useFormat } from "@/lib/useFormat";
import UpgradeGate from "@/app/components/UpgradeGate";
import type { UnrealizedGainEntry } from "@/lib/types";

/**
 * Tax Lots section — Pro-gated, lazy-loaded by SymbolCard via ResearchSection.
 *
 * (The former `PositionBlock` summary-tiles component was removed: its tiles
 * duplicated SymbolHeader's row-3 snapshot, and its Edit/Delete moved to the
 * header top-right via `PositionActions`.)
 */
export function TaxLotsList({
  taxLots, taxLotsLoaded,
}: { taxLots: UnrealizedGainEntry[]; taxLotsLoaded: boolean }) {
  const { planTier } = useAuth();
  const { fmtC } = useFormat();

  return (
    <UpgradeGate feature="deep_research" currentTier={planTier ?? "starter"}>
      {!taxLotsLoaded ? (
        <div style={{ fontSize: "0.82rem", color: "var(--muted)", padding: "12px 0" }}>
          Loading tax lots...
        </div>
      ) : taxLots.length === 0 ? (
        <div style={{ fontSize: "0.82rem", color: "var(--muted)", padding: "12px 0" }}>
          No tax lot data available for this position.
        </div>
      ) : (
        <div style={{ display: "grid", gap: 8 }}>
          {taxLots.slice(0, 10).map((lot: any, i: number) => (
            <div
              key={i}
              style={{
                display: "flex", justifyContent: "space-between",
                padding: "8px 12px",
                background: "rgba(255,255,255,0.03)",
                borderRadius: 8, border: "1px solid var(--border)", fontSize: "0.78rem",
              }}
            >
              <span>
                {lot.qty} shares @ {fmtC(lot.cost_basis || lot.avg_cost || 0)}
              </span>
              <span style={{ color: lot.term === "long" ? "var(--tone-good)" : "var(--tone-warn)" }}>
                {lot.term === "long" ? "Long-term" : "Short-term"}
                {lot.days_to_lt != null && lot.term !== "long" && ` (${lot.days_to_lt}d to LT)`}
              </span>
              <span style={{
                color: (lot.unrealized_gain ?? 0) >= 0 ? "var(--tone-good)" : "var(--tone-bad)",
                fontWeight: 600,
              }}>
                {(lot.unrealized_gain ?? 0) >= 0 ? "+" : ""}{fmtC(lot.unrealized_gain ?? 0)}
              </span>
            </div>
          ))}
        </div>
      )}
    </UpgradeGate>
  );
}
