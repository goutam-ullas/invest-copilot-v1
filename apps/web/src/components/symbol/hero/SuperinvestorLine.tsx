"use client";

import React, { useState } from "react";
import type { SuperinvestorSignal } from "@/lib/symbolTypes";

const CHANGE_TONE: Record<string, string> = {
  added: "var(--tone-good, #22c55e)",
  sold: "var(--tone-warn, #f59e0b)",
  mixed: "var(--muted, #9ca3af)",
  held: "var(--muted, #9ca3af)",
};

const CHANGE_LABEL: Record<string, string> = {
  added: "recently added",
  sold: "recently sold",
  mixed: "mixed activity",
  held: "holding steady",
};

export function SuperinvestorLine({
  superinvestor,
  gated,
}: {
  superinvestor?: SuperinvestorSignal | null;
  gated?: boolean;
}) {
  const [open, setOpen] = useState(false);

  if (!superinvestor || !superinvestor.has_known_holders) return null;

  const count = superinvestor.investor_count ?? 0;
  if (count === 0) return null;

  const change = superinvestor.recent_change;
  const changeTone = change ? CHANGE_TONE[change] || "var(--muted)" : null;
  const changeLabel = change ? CHANGE_LABEL[change] : null;
  const names = superinvestor.names || [];
  const addedCount = superinvestor.added_count ?? 0;
  const exitedCount = superinvestor.exited_count ?? 0;

  return (
    <div style={{ marginTop: 6 }}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        style={{
          display: "inline-flex",
          alignItems: "center",
          gap: 6,
          background: "transparent",
          border: "none",
          padding: 0,
          cursor: "pointer",
          fontFamily: "inherit",
          fontSize: "0.72rem",
          color: "var(--text-2)",
        }}
        title="Famous institutional investors holding this stock (from quarterly 13F filings)"
      >
        <span>
          <strong className="rd-num" style={{ color: "var(--text)" }}>{count}</strong>{" "}
          tracked investor{count !== 1 ? "s" : ""} hold this stock
        </span>
        {changeTone && changeLabel && (
          <span
            style={{
              fontSize: "0.64rem",
              fontWeight: 600,
              color: changeTone,
              padding: "1px 6px",
              borderRadius: 4,
              background: `color-mix(in srgb, ${changeTone} 12%, transparent)`,
            }}
          >
            {addedCount > 0 && change === "added"
              ? `${addedCount} ${changeLabel}`
              : exitedCount > 0 && change === "sold"
                ? `${exitedCount} ${changeLabel}`
                : changeLabel}
          </span>
        )}
        <span style={{ color: "var(--muted)" }}>
          ({open ? "hide" : "details"})
        </span>
      </button>
      {open && (
        <div
          style={{
            marginTop: 4,
            padding: "6px 10px",
            background: "var(--card2, var(--surface))",
            border: "1px solid var(--border-soft, var(--border))",
            borderRadius: 6,
            fontSize: "0.68rem",
            color: "var(--text-2)",
            lineHeight: 1.5,
          }}
        >
          {!gated && names.length > 0 ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
              <span style={{ fontWeight: 600, color: "var(--text)" }}>
                {names.join(", ")}
              </span>
              {superinvestor.as_of && (
                <span style={{ color: "var(--muted)", fontSize: "0.62rem" }}>
                  Based on latest quarterly 13F filings
                  {superinvestor.as_of ? ` (${superinvestor.as_of.slice(0, 10)})` : ""}
                </span>
              )}
            </div>
          ) : gated ? (
            <span style={{ color: "var(--muted)" }}>
              Investor names available on Pro
            </span>
          ) : (
            <span style={{ color: "var(--muted)" }}>
              Based on latest quarterly 13F filings
            </span>
          )}
        </div>
      )}
    </div>
  );
}
