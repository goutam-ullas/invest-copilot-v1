"use client";

import { useState } from "react";
import { updatePosition, deletePosition } from "@/lib/client";
import { useAuth } from "@/providers/AuthProvider";
import { useFormat } from "@/lib/useFormat";
import UpgradeGate from "@/app/components/UpgradeGate";
import type { HoldingSnapshot } from "@/lib/signals";
import type { UnrealizedGainEntry } from "@/lib/types";

type Props = {
  symbol: string;
  holding: HoldingSnapshot;
  /** Lazy-loaded tax lots, already filtered to this symbol. */
  taxLots: UnrealizedGainEntry[];
  /** Whether tax-lot data has finished fetching — to distinguish loading vs empty. */
  taxLotsLoaded: boolean;
  /** Called after a successful edit or delete so callers can refresh the portfolio. */
  onRefresh?: () => void;
  /** Called after a successful delete so the slide-over can dismiss. */
  onClose?: () => void;
};

/**
 * Held-only block: tax lots (Pro), inline edit form (qty/avg_cost), delete.
 * Ported from the Tax & Position tab of the old HoldingDetailV2.
 */
export function PositionBlock({
  symbol, holding, taxLots, taxLotsLoaded, onRefresh, onClose,
}: Props) {
  const { planTier } = useAuth();
  const { fmtC } = useFormat();

  const [editing, setEditing] = useState(false);
  const [editQty, setEditQty] = useState("");
  const [editCost, setEditCost] = useState("");
  const [saving, setSaving] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);

  const handleStartEdit = () => {
    setEditQty(holding.qty != null ? String(holding.qty) : "");
    setEditCost(holding.avg_cost != null ? String(holding.avg_cost) : "");
    setEditing(true);
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      const updates: { qty?: number; avg_cost?: number } = {};
      if (editQty) {
        const q = parseFloat(editQty);
        if (Number.isFinite(q)) updates.qty = q;
      }
      if (editCost) {
        const c = parseFloat(editCost);
        if (Number.isFinite(c)) updates.avg_cost = c;
      }
      await updatePosition(symbol, updates);
      setEditing(false);
      onRefresh?.();
    } catch {
      alert("Failed to update position");
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async () => {
    setSaving(true);
    try {
      await deletePosition(symbol);
      onClose?.();
      onRefresh?.();
    } catch {
      alert("Failed to delete position");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div>
      {/* Position summary tiles — held always */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(120px, 1fr))", gap: 10, marginBottom: 16 }}>
        {[
          { label: "Shares", value: holding.qty != null ? holding.qty.toString() : "\u2014" },
          { label: "Avg Cost", value: holding.avg_cost != null ? fmtC(holding.avg_cost, undefined, { maximumFractionDigits: 2 }) : "\u2014" },
          { label: "Market Value", value: holding.mkt_value != null ? fmtC(holding.mkt_value, undefined, { maximumFractionDigits: 0 }) : "\u2014" },
          {
            label: "Unrealized P&L",
            value: holding.unrealized_pnl != null ? `${holding.unrealized_pnl >= 0 ? "+" : ""}${fmtC(holding.unrealized_pnl, undefined, { maximumFractionDigits: 0 })}` : "\u2014",
            color: holding.unrealized_pnl != null ? (holding.unrealized_pnl >= 0 ? "var(--tone-good)" : "var(--tone-bad)") : undefined,
          },
          { label: "Weight", value: holding.weight_pct != null ? `${holding.weight_pct.toFixed(1)}%` : "\u2014" },
        ].map(({ label, value, color }) => (
          <div key={label} style={{
            background: "rgba(255,255,255,0.04)",
            borderRadius: 8, padding: "12px 14px", textAlign: "center",
          }}>
            <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginBottom: 4 }}>{label}</div>
            <div style={{ fontSize: "0.92rem", fontWeight: 600, color: color || "var(--text)" }}>{value}</div>
          </div>
        ))}
      </div>

      {/* Edit / Delete row */}
      <div style={{ marginBottom: 16 }}>
        {!editing ? (
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
            <button
              onClick={handleStartEdit}
              style={{
                padding: "8px 16px", borderRadius: 8,
                background: "rgba(255,255,255,0.06)",
                border: "1px solid var(--border)",
                color: "var(--text)", fontSize: "0.78rem", cursor: "pointer",
              }}
            >
              Edit position
            </button>
            {!confirmDelete ? (
              <button
                onClick={() => setConfirmDelete(true)}
                style={{
                  padding: "8px 16px", borderRadius: 8,
                  background: "rgba(248,113,113,0.06)",
                  border: "1px solid rgba(248,113,113,0.2)",
                  color: "var(--tone-bad)", fontSize: "0.78rem", cursor: "pointer",
                }}
              >
                Delete
              </button>
            ) : (
              <div style={{ display: "flex", gap: 6 }}>
                <button
                  onClick={handleDelete}
                  disabled={saving}
                  style={{
                    padding: "8px 16px", borderRadius: 8,
                    background: "rgba(248,113,113,0.15)",
                    border: "1px solid rgba(248,113,113,0.3)",
                    color: "#fff", fontSize: "0.78rem", cursor: "pointer",
                  }}
                >
                  {saving ? "Deleting..." : "Confirm delete"}
                </button>
                <button
                  onClick={() => setConfirmDelete(false)}
                  style={{
                    padding: "8px 16px", borderRadius: 8,
                    background: "transparent",
                    border: "1px solid var(--border)",
                    color: "var(--muted)", fontSize: "0.78rem", cursor: "pointer",
                  }}
                >
                  Cancel
                </button>
              </div>
            )}
          </div>
        ) : (
          <div>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10, marginBottom: 10 }}>
              <div>
                <label style={{ fontSize: "0.68rem", color: "var(--muted)", display: "block", marginBottom: 4 }}>
                  Quantity
                </label>
                <input
                  value={editQty}
                  onChange={(e) => setEditQty(e.target.value)}
                  type="number"
                  step="any"
                  style={{
                    width: "100%", padding: "8px 10px", borderRadius: 6,
                    border: "1px solid var(--border)",
                    background: "var(--card)", color: "var(--text)", fontSize: "0.82rem",
                  }}
                />
              </div>
              <div>
                <label style={{ fontSize: "0.68rem", color: "var(--muted)", display: "block", marginBottom: 4 }}>
                  Avg Cost
                </label>
                <input
                  value={editCost}
                  onChange={(e) => setEditCost(e.target.value)}
                  type="number"
                  step="any"
                  style={{
                    width: "100%", padding: "8px 10px", borderRadius: 6,
                    border: "1px solid var(--border)",
                    background: "var(--card)", color: "var(--text)", fontSize: "0.82rem",
                  }}
                />
              </div>
            </div>
            <div style={{ display: "flex", gap: 8 }}>
              <button
                onClick={handleSave}
                disabled={saving}
                style={{
                  padding: "8px 16px", borderRadius: 8,
                  background: "var(--accent, #1A8FD4)",
                  border: "none", color: "#fff", fontSize: "0.78rem", cursor: "pointer",
                }}
              >
                {saving ? "Saving..." : "Save"}
              </button>
              <button
                onClick={() => setEditing(false)}
                style={{
                  padding: "8px 16px", borderRadius: 8,
                  background: "transparent",
                  border: "1px solid var(--border)",
                  color: "var(--muted)", fontSize: "0.78rem", cursor: "pointer",
                }}
              >
                Cancel
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

/**
 * Separate component for Tax Lots section — rendered as its own
 * collapsible section by SymbolCard so it can lazy-load.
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
