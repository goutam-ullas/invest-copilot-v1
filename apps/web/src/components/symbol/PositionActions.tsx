"use client";

import { useState } from "react";
import { updatePosition, deletePosition } from "@/lib/client";
import type { HoldingSnapshot } from "@/lib/signals";

type Props = {
  symbol: string;
  holding: HoldingSnapshot;
  /** Called after a successful edit or delete so callers can refresh portfolio state. */
  onRefresh?: () => void;
  /** Called after a successful delete so the slide-over can dismiss. */
  onClose?: () => void;
};

/**
 * Compact top-right actions for held symbols: Edit / Delete, with inline
 * edit form for qty + avg_cost.
 *
 * Uses the app's shared `.btn` / `.btnPrimary` / `.input` CSS classes so
 * button chrome and input fields match the rest of the app (border-radius,
 * focus rings, hover states, light/dark mode) rather than diverging with
 * raw inline rgba values.
 */
export function PositionActions({ symbol, holding, onRefresh, onClose }: Props) {
  const [mode, setMode] = useState<"idle" | "editing" | "confirm-delete">("idle");
  const [saving, setSaving] = useState(false);
  const [editQty, setEditQty] = useState("");
  const [editCost, setEditCost] = useState("");
  // Phase 7.33 — ISO YYYY-MM-DD. Null/empty lets the backend leave
  // the column alone during PATCH; the explicit date lets a user
  // confirm "I bought before the 10:1 split" without touching cost.
  const [editPurchaseDate, setEditPurchaseDate] = useState("");

  const handleStartEdit = () => {
    setEditQty(holding.qty != null ? String(holding.qty) : "");
    setEditCost(holding.avg_cost != null ? String(holding.avg_cost) : "");
    setEditPurchaseDate(holding.purchase_date ? String(holding.purchase_date).slice(0, 10) : "");
    setMode("editing");
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      const updates: { qty?: number; avg_cost?: number; purchase_date?: string | null } = {};
      if (editQty) {
        const q = parseFloat(editQty);
        if (Number.isFinite(q)) updates.qty = q;
      }
      if (editCost) {
        const c = parseFloat(editCost);
        if (Number.isFinite(c)) updates.avg_cost = c;
      }
      // Only include purchase_date if the input changed from its
      // initial value — avoids clearing the column by accident when
      // the user edits qty/cost alone.
      const initialDate = holding.purchase_date ? String(holding.purchase_date).slice(0, 10) : "";
      if (editPurchaseDate !== initialDate) {
        updates.purchase_date = editPurchaseDate || null;
      }
      await updatePosition(symbol, updates);
      setMode("idle");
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

  // Compact overrides for the in-header form — shared `.btn` / `.input` default
  // to 14px padding which is too bulky next to the sticky symbol header.
  const compactBtn = { padding: "6px 12px", fontSize: "0.75rem" } as const;
  const compactInput = { width: 90, padding: "6px 10px", fontSize: "0.78rem" } as const;

  if (mode === "idle") {
    return (
      <div style={{ display: "flex", gap: 6 }}>
        <button className="btn" onClick={handleStartEdit} style={compactBtn}>
          Edit
        </button>
        <button
          className="btn"
          onClick={() => setMode("confirm-delete")}
          style={{ ...compactBtn, color: "var(--tone-bad)" }}
        >
          Delete
        </button>
      </div>
    );
  }

  if (mode === "confirm-delete") {
    return (
      <div style={{ display: "flex", gap: 6 }}>
        <button
          className="btnPrimary"
          onClick={handleDelete}
          disabled={saving}
          style={{
            ...compactBtn,
            background: "var(--tone-bad)",
            borderColor: "var(--tone-bad)",
          }}
        >
          {saving ? "Deleting..." : "Confirm delete"}
        </button>
        <button className="btn" onClick={() => setMode("idle")} style={compactBtn}>
          Cancel
        </button>
      </div>
    );
  }

  // editing
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8, alignItems: "flex-end" }}>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <label style={{ fontSize: "0.68rem", color: "var(--muted)" }}>Qty</label>
        <input
          className="input"
          value={editQty}
          onChange={(e) => setEditQty(e.target.value)}
          type="number"
          step="any"
          style={compactInput}
        />
        <label style={{ fontSize: "0.68rem", color: "var(--muted)" }}>Cost</label>
        <input
          className="input"
          value={editCost}
          onChange={(e) => setEditCost(e.target.value)}
          type="number"
          step="any"
          style={compactInput}
        />
        <label
          style={{ fontSize: "0.68rem", color: "var(--muted)" }}
          title="When did you open this position? Used to split-adjust cost basis."
        >
          Purchased
        </label>
        <input
          className="input"
          value={editPurchaseDate}
          onChange={(e) => setEditPurchaseDate(e.target.value)}
          type="date"
          style={{ ...compactInput, width: 140 }}
        />
      </div>
      {holding.avg_cost_looks_presplit && holding.candidate_splits && (
        <div
          style={{
            fontSize: "0.7rem",
            color: "var(--tone-warn, #fbbf24)",
            marginTop: 4,
            maxWidth: 380,
            textAlign: "right",
          }}
        >
          Looks like pre-split cost. {symbol} had a{" "}
          {holding.candidate_splits
            .map((s) => `${s.numerator}:${s.denominator} split on ${s.ex_date}`)
            .join(", ")}
          . Set a purchase date before the split to auto-adjust.
        </div>
      )}
      <div style={{ display: "flex", gap: 6 }}>
        <button className="btnPrimary" onClick={handleSave} disabled={saving} style={compactBtn}>
          {saving ? "Saving..." : "Save"}
        </button>
        <button className="btn" onClick={() => setMode("idle")} style={compactBtn}>
          Cancel
        </button>
      </div>
    </div>
  );
}
