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
 * edit form for qty + avg_cost. Replaces the old "Your Position" section
 * (the summary tiles were redundant with SymbolHeader's row 3 snapshot).
 */
export function PositionActions({ symbol, holding, onRefresh, onClose }: Props) {
  const [mode, setMode] = useState<"idle" | "editing" | "confirm-delete">("idle");
  const [saving, setSaving] = useState(false);
  const [editQty, setEditQty] = useState("");
  const [editCost, setEditCost] = useState("");

  const handleStartEdit = () => {
    setEditQty(holding.qty != null ? String(holding.qty) : "");
    setEditCost(holding.avg_cost != null ? String(holding.avg_cost) : "");
    setMode("editing");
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

  const btnBase = {
    padding: "5px 12px",
    borderRadius: 6,
    fontSize: "0.72rem",
    fontWeight: 500,
    cursor: "pointer",
    whiteSpace: "nowrap" as const,
  };

  if (mode === "idle") {
    return (
      <div style={{ display: "flex", gap: 6 }}>
        <button
          onClick={handleStartEdit}
          style={{
            ...btnBase,
            background: "rgba(255,255,255,0.06)",
            border: "1px solid var(--border)",
            color: "var(--text)",
          }}
        >
          Edit
        </button>
        <button
          onClick={() => setMode("confirm-delete")}
          style={{
            ...btnBase,
            background: "rgba(248,113,113,0.06)",
            border: "1px solid rgba(248,113,113,0.2)",
            color: "var(--tone-bad)",
          }}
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
          onClick={handleDelete}
          disabled={saving}
          style={{
            ...btnBase,
            background: "rgba(248,113,113,0.15)",
            border: "1px solid rgba(248,113,113,0.3)",
            color: "#fff",
          }}
        >
          {saving ? "Deleting..." : "Confirm delete"}
        </button>
        <button
          onClick={() => setMode("idle")}
          style={{
            ...btnBase,
            background: "transparent",
            border: "1px solid var(--border)",
            color: "var(--muted)",
          }}
        >
          Cancel
        </button>
      </div>
    );
  }

  // editing
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8, alignItems: "flex-end" }}>
      <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
        <label style={{ fontSize: "0.68rem", color: "var(--muted)" }}>Qty</label>
        <input
          value={editQty}
          onChange={(e) => setEditQty(e.target.value)}
          type="number"
          step="any"
          style={{
            width: 80,
            padding: "5px 8px",
            borderRadius: 6,
            border: "1px solid var(--border)",
            background: "var(--card)",
            color: "var(--text)",
            fontSize: "0.76rem",
          }}
        />
        <label style={{ fontSize: "0.68rem", color: "var(--muted)" }}>Cost</label>
        <input
          value={editCost}
          onChange={(e) => setEditCost(e.target.value)}
          type="number"
          step="any"
          style={{
            width: 90,
            padding: "5px 8px",
            borderRadius: 6,
            border: "1px solid var(--border)",
            background: "var(--card)",
            color: "var(--text)",
            fontSize: "0.76rem",
          }}
        />
      </div>
      <div style={{ display: "flex", gap: 6 }}>
        <button
          onClick={handleSave}
          disabled={saving}
          style={{
            ...btnBase,
            background: "var(--accent, #1A8FD4)",
            border: "none",
            color: "#fff",
          }}
        >
          {saving ? "Saving..." : "Save"}
        </button>
        <button
          onClick={() => setMode("idle")}
          style={{
            ...btnBase,
            background: "transparent",
            border: "1px solid var(--border)",
            color: "var(--muted)",
          }}
        >
          Cancel
        </button>
      </div>
    </div>
  );
}
