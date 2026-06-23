"use client";

/**
 * AdvancedInputs — the "full-numeric DCF editability" disclosure.
 *
 * Beyond the 5 primary drivers, this exposes the structural DCF inputs Dawo
 * normally reads from historicals (tax rate, capex %, ΔNWC %, net debt, diluted
 * shares). Collapsed by default so the primary sliders stay legible.
 *
 * Seeded from Dawo's current values (the `/valuation/dcf-recalc` `baseline`
 * block). Emits ONLY the inputs the user actually changed (canonical keys), so
 * the parent folds them into the same recalc / blend / "Compare to Dawo" flow as
 * the primary sliders. Company-level — applies to the base case.
 */

import React, { useEffect, useMemo, useRef, useState } from "react";
import { ADVANCED_FIELDS, type AdvancedField } from "./assumptionFields";

type Seed = Partial<Record<string, number>> | null | undefined;

export function AdvancedInputs({
  seed,
  onChange,
}: {
  /** Dawo's current values (from the recalc `baseline`), keyed by canonical key. */
  seed: Seed;
  /** Emits the only-changed overrides (vs seed) on every edit. */
  onChange: (overrides: Record<string, number>) => void;
}) {
  const [open, setOpen] = useState(false);
  // User edits, keyed by canonical key. Absent → use the seed (unchanged).
  const [edits, setEdits] = useState<Record<string, number>>({});
  // Free-text buffers for the numeric inputs (so partial typing doesn't fight state).
  const [text, setText] = useState<Record<string, string>>({});

  const seedKey = useMemo(() => JSON.stringify(seed ?? {}), [seed]);
  // Reset edits when the seed identity changes (symbol switch / fresh load).
  useEffect(() => { setEdits({}); setText({}); }, [seedKey]);

  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;
  useEffect(() => {
    onChangeRef.current?.(edits);
  }, [edits]);

  const valueFor = (f: AdvancedField): number | null => {
    if (edits[f.key] != null) return edits[f.key];
    const s = seed?.[f.key];
    return s != null && Number.isFinite(s) ? (s as number) : null;
  };

  const dirty = Object.keys(edits).length > 0;

  return (
    <div style={{ borderTop: "1px solid var(--border-soft, var(--border))", paddingTop: 8, marginTop: 2 }}>
      <button
        type="button"
        onClick={() => setOpen((p) => !p)}
        style={{
          display: "flex", alignItems: "center", gap: 6, width: "100%",
          background: "transparent", border: "none", cursor: "pointer",
          fontFamily: "inherit", padding: 0,
        }}
      >
        <span style={{ fontSize: "0.66rem", fontWeight: 700, letterSpacing: "0.04em", textTransform: "uppercase", color: "var(--muted)" }}>
          Advanced inputs
        </span>
        {dirty && (
          <span style={{ fontSize: "0.6rem", color: "var(--accent)", fontWeight: 600 }}>· edited</span>
        )}
        <span style={{ marginLeft: "auto", fontSize: "0.72rem", color: "var(--muted)" }}>{open ? "▴" : "▾"}</span>
      </button>

      {open && (
        <div style={{ display: "flex", flexDirection: "column", gap: 8, marginTop: 8 }}>
          {seed == null && (
            <div style={{ fontSize: "0.64rem", color: "var(--muted)" }}>Loading Dawo&rsquo;s current values…</div>
          )}
          {ADVANCED_FIELDS.map((f) => {
            const v = valueFor(f);
            const seeded = seed?.[f.key];
            const movedFromSeed = v != null && seeded != null && Math.abs(v - (seeded as number)) > 1e-12;
            return (
              <div key={f.key} style={{ display: "flex", flexDirection: "column", gap: 2 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <span style={{ width: 120, fontSize: "0.7rem", fontWeight: 500, color: "var(--text-2, var(--text))", flexShrink: 0 }}>
                    {f.label}
                  </span>
                  {f.kind === "slider" ? (
                    <input
                      type="range"
                      min={f.min} max={f.max} step={f.step}
                      value={v ?? f.min ?? 0}
                      disabled={v == null}
                      onChange={(e) => setEdits((p) => ({ ...p, [f.key]: parseFloat(e.target.value) }))}
                      style={{ flex: 1, accentColor: "var(--accent, #1578B5)" }}
                    />
                  ) : (
                    <input
                      type="text"
                      inputMode="decimal"
                      value={text[f.key] ?? (v != null ? f.format(v) : "")}
                      placeholder={seeded != null ? f.format(seeded as number) : "—"}
                      onChange={(e) => {
                        const raw = e.target.value;
                        setText((p) => ({ ...p, [f.key]: raw }));
                        const parsed = f.parse?.(raw);
                        if (parsed != null) setEdits((p) => ({ ...p, [f.key]: parsed }));
                      }}
                      onBlur={() => setText((p) => { const n = { ...p }; delete n[f.key]; return n; })}
                      style={{
                        flex: 1, fontSize: "0.7rem", fontFamily: "inherit", textAlign: "right",
                        padding: "2px 6px", borderRadius: 5, border: "1px solid var(--border)",
                        background: "var(--input-bg, var(--card2, var(--card)))", color: "var(--text)",
                      }}
                    />
                  )}
                  <span style={{ width: 64, fontSize: "0.7rem", fontWeight: 600, fontVariantNumeric: "tabular-nums", textAlign: "right", flexShrink: 0, color: movedFromSeed ? "var(--accent)" : "var(--text)" }}>
                    {v != null ? f.format(v) : "—"}
                  </span>
                </div>
                {movedFromSeed && seeded != null && (
                  <div style={{ fontSize: "0.62rem", color: "var(--muted)", paddingLeft: 128 }}>
                    Dawo: {f.format(seeded as number)}
                  </div>
                )}
              </div>
            );
          })}
          {dirty && (
            <button
              type="button"
              onClick={() => { setEdits({}); setText({}); }}
              style={{
                alignSelf: "flex-start", fontSize: "0.64rem", fontWeight: 600,
                color: "var(--text-2, var(--muted))", background: "transparent",
                border: "1px solid var(--border)", borderRadius: 5, padding: "2px 8px",
                cursor: "pointer", fontFamily: "inherit",
              }}
            >
              ↺ Reset advanced
            </button>
          )}
        </div>
      )}
    </div>
  );
}
