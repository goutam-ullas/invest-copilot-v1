"use client";

/**
 * DeployBuilder — Track B, section 2: the deploy builder.
 *
 *   amount ($)        how much freed-up capital to put to work
 *   sectors           multi-select, PREFILLED from the macro view's
 *                     `favored_exposures.lean_into` (sector name parsed out)
 *   objective         growth / value / quality / balanced
 *   phased entry      toggle (average-in over tranches)
 *
 * CTA: "Build my deployment plan" → the parent runs `run_research_plan`.
 *
 * Research-not-advice: the prefilled sectors are Dawo's macro read of where the
 * wind blows; the user steers (adds/removes sectors, sets amount + objective)
 * and authors the actual plan request. No "buy" language.
 */

import React, { useMemo, useState } from "react";
import type { MacroView } from "@/lib/types";
import { exposureSectorName } from "./MacroViewRead";

export type DeployObjective = "growth" | "value" | "quality" | "balanced";

export type DeployBuilderState = {
  amountUsd: number | null;
  sectors: string[];
  objective: DeployObjective;
  phased: boolean;
};

const OBJECTIVES: { id: DeployObjective; label: string; hint: string }[] = [
  { id: "balanced", label: "Balanced", hint: "a spread across the factors" },
  { id: "quality", label: "Quality", hint: "durable margins, strong balance sheets" },
  { id: "growth", label: "Growth", hint: "faster top-line compounders" },
  { id: "value", label: "Value", hint: "cheaper multiples, mean-reversion" },
];

const SUB = "0.66rem";

function SecHead({ children }: { children: React.ReactNode }) {
  return (
    <div
      className="rd-sechead"
      style={{ fontSize: SUB, fontWeight: 700, letterSpacing: "0.07em", textTransform: "uppercase", color: "var(--muted)", marginBottom: 8 }}
    >
      {children}
    </div>
  );
}

export function DeployBuilder({
  view,
  busy = false,
  onBuild,
}: {
  view: MacroView | null;
  busy?: boolean;
  onBuild: (state: DeployBuilderState) => void;
}) {
  // Prefill the sector picker from the macro lean-into list (parsed names).
  const leanSectors = useMemo(() => {
    const raw = view?.favored_exposures?.lean_into || [];
    const out: string[] = [];
    const seen = new Set<string>();
    for (const r of raw) {
      const name = exposureSectorName(r);
      const key = name.toLowerCase();
      if (name && !seen.has(key)) {
        seen.add(key);
        out.push(name);
      }
    }
    return out;
  }, [view]);

  const [amountStr, setAmountStr] = useState("");
  const [sectors, setSectors] = useState<string[]>(() => leanSectors);
  const [objective, setObjective] = useState<DeployObjective>("balanced");
  const [phased, setPhased] = useState(true);

  // Keep selection in sync when the macro view (and its lean-into list) loads
  // after first paint — but only seed once, never clobber a user edit.
  const seededRef = React.useRef(false);
  React.useEffect(() => {
    if (seededRef.current) return;
    if (leanSectors.length > 0) {
      seededRef.current = true;
      setSectors(leanSectors);
    }
  }, [leanSectors]);

  const amountUsd = (() => {
    const n = Number(amountStr.replace(/[, $]/g, ""));
    return Number.isFinite(n) && n > 0 ? n : null;
  })();

  const toggleSector = (s: string) => {
    setSectors((prev) => (prev.includes(s) ? prev.filter((x) => x !== s) : [...prev, s]));
  };

  const canBuild = sectors.length > 0 && !busy;

  return (
    <section
      aria-label="Deploy builder"
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 20,
        padding: "20px 22px",
        background: "var(--card)",
        border: "1px solid var(--border)",
        borderRadius: 14,
      }}
    >
      <div>
        <h3 className="rd-display" style={{ margin: 0, fontSize: "1.05rem", fontWeight: 700, color: "var(--text)" }}>
          Build your deployment
        </h3>
        <p style={{ margin: "4px 0 0", fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.55 }}>
          Pre-filled with where the regime leans — steer it. Dawo will screen, deep-dive each name,
          and show its work. You stay the author.
        </p>
      </div>

      {/* Amount */}
      <div>
        <SecHead>How much are you deploying?</SecHead>
        <div
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 4,
            background: "var(--input-bg, var(--card2))",
            border: "1px solid var(--border)",
            borderRadius: 10,
            padding: "0 12px",
            maxWidth: 260,
            width: "100%",
          }}
        >
          <span style={{ fontSize: "1.05rem", color: "var(--muted)", fontWeight: 600 }}>$</span>
          <input
            type="text"
            inputMode="decimal"
            value={amountStr}
            onChange={(e) => setAmountStr(e.target.value)}
            placeholder="e.g. 25,000"
            aria-label="Amount to deploy in dollars"
            style={{
              flex: 1,
              minWidth: 0,
              background: "transparent",
              border: "none",
              outline: "none",
              color: "var(--text)",
              fontFamily: "inherit",
              fontSize: "1.05rem",
              fontWeight: 600,
              padding: "11px 4px",
            }}
          />
        </div>
        <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 6 }}>
          Optional — leave blank for percentage weights only.
        </div>
      </div>

      {/* Sectors */}
      <div>
        <SecHead>Where to lean {leanSectors.length > 0 ? "(pre-filled from the macro view)" : ""}</SecHead>
        {leanSectors.length === 0 ? (
          <div style={{ fontSize: "0.8rem", color: "var(--muted)", lineHeight: 1.5 }}>
            No favored sectors in the current house view — name what you want to screen below.
          </div>
        ) : (
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
            {leanSectors.map((s) => {
              const active = sectors.includes(s);
              return (
                <button
                  key={s}
                  type="button"
                  className="dawoChip"
                  aria-pressed={active}
                  onClick={() => toggleSector(s)}
                  style={
                    active
                      ? {
                          color: "var(--accent-text, var(--accent))",
                          borderColor: "var(--accent-border, var(--accent))",
                          background: "var(--accent-subtle, var(--accent-bg))",
                          fontWeight: 600,
                        }
                      : undefined
                  }
                >
                  {active ? "✓ " : ""}{s}
                </button>
              );
            })}
          </div>
        )}
        {sectors.length === 0 && (
          <div style={{ fontSize: "0.72rem", color: "var(--tone-warn)", marginTop: 8 }}>
            Pick at least one sector to lean into.
          </div>
        )}
      </div>

      {/* Objective */}
      <div>
        <SecHead>What kind of names?</SecHead>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
          {OBJECTIVES.map((o) => {
            const active = objective === o.id;
            return (
              <button
                key={o.id}
                type="button"
                className="dawoChip"
                aria-pressed={active}
                title={o.hint}
                onClick={() => setObjective(o.id)}
                style={
                  active
                    ? {
                        color: "var(--accent-text, var(--accent))",
                        borderColor: "var(--accent-border, var(--accent))",
                        background: "var(--accent-subtle, var(--accent-bg))",
                        fontWeight: 600,
                      }
                    : undefined
                }
              >
                {o.label}
              </button>
            );
          })}
        </div>
        <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 6 }}>
          {OBJECTIVES.find((o) => o.id === objective)?.hint}
        </div>
      </div>

      {/* Phased toggle */}
      <label style={{ display: "flex", alignItems: "center", gap: 10, cursor: "pointer", userSelect: "none" }}>
        <span
          role="switch"
          aria-checked={phased}
          onClick={(e) => { e.preventDefault(); setPhased((p) => !p); }}
          style={{
            position: "relative",
            width: 38,
            height: 22,
            borderRadius: 999,
            background: phased ? "var(--accent)" : "var(--card2)",
            border: `1px solid ${phased ? "var(--accent)" : "var(--border)"}`,
            transition: "background 0.15s, border-color 0.15s",
            flexShrink: 0,
          }}
        >
          <span
            style={{
              position: "absolute",
              top: 2,
              left: phased ? 18 : 2,
              width: 16,
              height: 16,
              borderRadius: "50%",
              background: phased ? "#fff" : "var(--muted)",
              transition: "left 0.15s",
            }}
          />
        </span>
        <input
          type="checkbox"
          checked={phased}
          onChange={(e) => setPhased(e.target.checked)}
          style={{ position: "absolute", opacity: 0, width: 0, height: 0 }}
          aria-hidden
          tabIndex={-1}
        />
        <span style={{ display: "flex", flexDirection: "column" }}>
          <span style={{ fontSize: "0.86rem", fontWeight: 600, color: "var(--text)" }}>Phase the entry</span>
          <span style={{ fontSize: "0.72rem", color: "var(--muted)" }}>Average in over a few tranches instead of all at once.</span>
        </span>
      </label>

      {/* CTA */}
      <button
        type="button"
        disabled={!canBuild}
        onClick={() => onBuild({ amountUsd, sectors, objective, phased })}
        style={{
          alignSelf: "flex-start",
          display: "inline-flex",
          alignItems: "center",
          gap: 8,
          background: canBuild ? "var(--accent)" : "var(--card2)",
          color: canBuild ? "#fff" : "var(--muted)",
          border: `1px solid ${canBuild ? "var(--accent)" : "var(--border)"}`,
          borderRadius: 10,
          padding: "12px 22px",
          fontSize: "0.9rem",
          fontWeight: 600,
          cursor: canBuild ? "pointer" : "default",
          fontFamily: "inherit",
        }}
      >
        {busy ? "Building your plan…" : "Build my deployment plan"}
      </button>
    </section>
  );
}
