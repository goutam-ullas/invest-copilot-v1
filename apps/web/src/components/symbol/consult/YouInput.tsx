"use client";

/** The You column's input: a rate typed as a percentage, stored as a fraction. */
import React, { useEffect, useState } from "react";
import { fmtLevel } from "./format";

const muted: React.CSSProperties = { fontSize: "0.85rem", color: "var(--text-2, var(--muted))", lineHeight: 1.5 };

export function YouInput({ id, label, unit, t0, value, onValue, onEnter }: {
  id: string; label: string; unit?: string | null; t0: number | null | undefined; value: number | undefined;
  onValue: (id: string, v: number | null) => void; onEnter?: () => void;
}) {
  const u = unit || "pct";
  const shown = value != null ? fmtLevel(value, u) : "";                 // "+12.0%" / "75.0%", like the placeholder
  const bare = value != null ? (value * 100).toFixed(1) : "";            // what you edit
  const [draft, setDraft] = useState<string>(shown);
  const [editing, setEditing] = useState(false);
  useEffect(() => { if (!editing) setDraft(shown); }, [shown, editing]);
  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: 3 }}>
      <input
        aria-label={`your ${label}`}
        inputMode="decimal"
        placeholder={t0 != null ? fmtLevel(t0, u) : "—"}
        value={draft}
        onFocus={(e) => { setEditing(true); setDraft(bare); requestAnimationFrame(() => { try { e.target.select(); } catch { /* jsdom */ } }); }}
        onChange={(e) => {
          const text = e.target.value;
          setDraft(text);
          const raw = text.replace("%", "").replace(/^\+/, "").trim();
          const n = raw === "" || raw === "-" || raw === "." || raw === "-." ? NaN : Number(raw);
          onValue(id, Number.isNaN(n) ? null : n / 100);
        }}
        onBlur={() => { setEditing(false); setDraft(value != null ? fmtLevel(value, u) : ""); }}
        onKeyDown={(e) => { if (e.key === "Enter") { e.currentTarget.blur(); onEnter?.(); } }}
        style={{ width: 76, padding: "3px 6px", borderRadius: 6, fontSize: "0.82rem",
                 background: value != null ? "var(--accent-bg, var(--card2))" : "var(--input-bg, var(--card2))", color: "var(--text)",
                 border: `1px solid ${value != null ? "var(--accent-border, var(--accent))" : "var(--border, rgba(255,255,255,0.12))"}` }}
      />
      {editing && <span style={{ ...muted, fontSize: "0.78rem" }}>%</span>}
    </span>
  );
}
