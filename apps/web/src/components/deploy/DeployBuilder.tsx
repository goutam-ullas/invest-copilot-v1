"use client";

/**
 * DeployBuilder — the ask. Amount-led: the user's question ("I have $___ to put
 * to work") leads; everything else is a short guided row.
 *
 *   amount ($)        how much capital to put to work — the PROMINENT lead
 *   mode              new money vs rebalance (a light framing choice)
 *   objective         growth / value / quality / balanced
 *   phased entry      toggle (average-in over tranches)
 *   sectors           OPTIONAL — multi-select, prefilled from the macro view's
 *                     `favored_exposures.lean_into`. Not a gate — when the user
 *                     picks none, the parent defaults to the macro lean_into so
 *                     Dawo proposes the direction.
 *
 * CTA: "Build my deployment plan" → the parent runs `run_research_plan`.
 * Build is enabled by an amount + objective alone (sectors are a refinement,
 * not a requirement).
 *
 * Controlled prefill (`seed`) drives goal-seeding, the chat-trigger initial
 * amount, AND the refine loop (re-open pre-filled with the last-used params).
 *
 * Research-not-advice: the prefilled sectors are Dawo's macro read of where the
 * wind blows; the user steers and authors the actual plan request. No "buy"
 * language.
 */

import React, { useMemo, useState } from "react";
import type { MacroView } from "@/lib/types";
import { exposureSectorName } from "./MacroViewRead";

export type DeployObjective = "growth" | "value" | "quality" | "balanced";
export type DeployMode = "new_money" | "rebalance";

export type DeployBuilderState = {
  amountUsd: number | null;
  sectors: string[];
  objective: DeployObjective;
  phased: boolean;
  mode: DeployMode;
};

/** Optional prefill for the builder — drives goal-seeding, the chat-trigger
 *  initial amount, and the refine re-open. A bump to `seedKey` re-applies the
 *  seed even if the values are identical (so "Refine" always re-opens fresh). */
export type DeployBuilderSeed = {
  amountUsd?: number | null;
  sectors?: string[];
  objective?: DeployObjective;
  phased?: boolean;
  mode?: DeployMode;
  seedKey?: number;
};

const OBJECTIVES: { id: DeployObjective; label: string; hint: string }[] = [
  { id: "balanced", label: "Balanced", hint: "a spread across the factors" },
  { id: "quality", label: "Quality", hint: "durable margins, strong balance sheets" },
  { id: "growth", label: "Growth", hint: "faster top-line compounders" },
  { id: "value", label: "Value", hint: "cheaper multiples, mean-reversion" },
];

const MODES: { id: DeployMode; label: string; hint: string }[] = [
  { id: "new_money", label: "New money", hint: "fresh capital to put to work" },
  { id: "rebalance", label: "Rebalance", hint: "reshape what you already hold" },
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

/** A small token-only chip toggle row (used for objective + mode). */
function ChipRow<T extends string>({
  options,
  value,
  onPick,
}: {
  options: { id: T; label: string; hint: string }[];
  value: T;
  onPick: (id: T) => void;
}) {
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
      {options.map((o) => {
        const active = value === o.id;
        return (
          <button
            key={o.id}
            type="button"
            className="dawoChip"
            aria-pressed={active}
            title={o.hint}
            onClick={() => onPick(o.id)}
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
  );
}

export function DeployBuilder({
  view,
  busy = false,
  onBuild,
  seed,
  ctaLabel,
}: {
  view: MacroView | null;
  busy?: boolean;
  onBuild: (state: DeployBuilderState) => void;
  /** Controlled prefill — goal-seed, chat-trigger amount, or refine re-open. */
  seed?: DeployBuilderSeed;
  /** Override the CTA label (e.g. "Re-run plan" in the refine loop). */
  ctaLabel?: string;
}) {
  // The macro lean-into list (parsed sector names) — the default direction.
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

  const [amountStr, setAmountStr] = useState(() =>
    seed?.amountUsd != null && seed.amountUsd > 0 ? formatAmount(seed.amountUsd) : "",
  );
  const [sectors, setSectors] = useState<string[]>(() => seed?.sectors ?? []);
  const [objective, setObjective] = useState<DeployObjective>(() => seed?.objective ?? "balanced");
  const [phased, setPhased] = useState(() => seed?.phased ?? true);
  const [mode, setMode] = useState<DeployMode>(() => seed?.mode ?? "new_money");

  // Re-apply the controlled seed whenever it changes (goal pick / initial amount
  // / refine re-open). `seedKey` lets the parent force a re-apply even if the
  // payload is unchanged. Only fields present on the seed are overwritten.
  const appliedSeedKeyRef = React.useRef<number | undefined>(undefined);
  React.useEffect(() => {
    if (!seed) return;
    if (seed.seedKey !== undefined && seed.seedKey === appliedSeedKeyRef.current) return;
    appliedSeedKeyRef.current = seed.seedKey;
    if (seed.amountUsd !== undefined) {
      setAmountStr(seed.amountUsd != null && seed.amountUsd > 0 ? formatAmount(seed.amountUsd) : "");
    }
    if (seed.sectors !== undefined) setSectors(seed.sectors);
    if (seed.objective !== undefined) setObjective(seed.objective);
    if (seed.phased !== undefined) setPhased(seed.phased);
    if (seed.mode !== undefined) setMode(seed.mode);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [seed?.seedKey, seed?.amountUsd, seed?.objective, seed?.phased, seed?.mode]);

  const amountUsd = (() => {
    const n = Number(amountStr.replace(/[, $]/g, ""));
    return Number.isFinite(n) && n > 0 ? n : null;
  })();

  const toggleSector = (s: string) => {
    setSectors((prev) => (prev.includes(s) ? prev.filter((x) => x !== s) : [...prev, s]));
  };

  // The gate is now amount + objective; sectors are optional (default to the
  // macro lean_into in the parent). Objective always has a value, so amount
  // alone is enough — but we keep a soft prompt to encourage an amount.
  const canBuild = !busy;

  return (
    <section
      aria-label="Deploy builder"
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 20,
        padding: "22px 24px",
        background: "var(--card)",
        border: "1px solid var(--border-strong, var(--border))",
        borderRadius: 14,
      }}
    >
      {/* The ask — amount leads, prominent. */}
      <div>
        <h2
          className="rd-display"
          style={{ margin: 0, fontSize: "1.32rem", fontWeight: 700, color: "var(--text)", letterSpacing: "-0.01em" }}
        >
          I have <span style={{ color: "var(--accent-text, var(--accent))" }}>${amountStr || "___"}</span> to put to work
        </h2>
        <p style={{ margin: "6px 0 0", fontSize: "0.84rem", color: "var(--muted)", lineHeight: 1.55 }}>
          Name the amount — Dawo proposes the direction from the regime, screens and deep-dives the
          names, and shows its work. You stay the author of the call.
        </p>
      </div>

      {/* Amount — the prominent lead input. */}
      <div>
        <SecHead>How much are you deploying?</SecHead>
        <div
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 6,
            background: "var(--input-bg, var(--card2))",
            border: "1px solid var(--border)",
            borderRadius: 12,
            padding: "0 16px",
            maxWidth: 320,
            width: "100%",
          }}
        >
          <span style={{ fontSize: "1.45rem", color: "var(--muted)", fontWeight: 700 }}>$</span>
          <input
            type="text"
            inputMode="decimal"
            value={amountStr}
            onChange={(e) => setAmountStr(e.target.value)}
            placeholder="25,000"
            aria-label="Amount to deploy in dollars"
            style={{
              flex: 1,
              minWidth: 0,
              background: "transparent",
              border: "none",
              outline: "none",
              color: "var(--text)",
              fontFamily: "inherit",
              fontSize: "1.45rem",
              fontWeight: 700,
              padding: "13px 4px",
            }}
          />
        </div>
        <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 6 }}>
          Optional — leave blank for percentage weights only.
        </div>
      </div>

      {/* New money vs rebalance — a light framing choice. */}
      <div>
        <SecHead>New money, or rebalancing?</SecHead>
        <ChipRow options={MODES} value={mode} onPick={setMode} />
        <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 6 }}>
          {MODES.find((m) => m.id === mode)?.hint}
        </div>
      </div>

      {/* Objective. */}
      <div>
        <SecHead>What kind of names?</SecHead>
        <ChipRow options={OBJECTIVES} value={objective} onPick={setObjective} />
        <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 6 }}>
          {OBJECTIVES.find((o) => o.id === objective)?.hint}
        </div>
      </div>

      {/* Phased toggle. */}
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

      {/* Sectors — OPTIONAL refinement, not a gate. */}
      <div>
        <SecHead>
          Refine the sectors {leanSectors.length > 0 ? "(optional — defaults to where the regime leans)" : "(optional)"}
        </SecHead>
        {leanSectors.length === 0 ? (
          <div style={{ fontSize: "0.8rem", color: "var(--muted)", lineHeight: 1.5 }}>
            No favored sectors in the current house view — Dawo will screen broadly across the
            objective you chose.
          </div>
        ) : (
          <>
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
            <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 8 }}>
              {sectors.length === 0
                ? "None picked — Dawo proposes from the regime's favored sectors."
                : `Leaning into ${sectors.length} ${sectors.length === 1 ? "sector" : "sectors"} you chose.`}
            </div>
          </>
        )}
      </div>

      {/* CTA. */}
      <button
        type="button"
        disabled={!canBuild}
        onClick={() => onBuild({ amountUsd, sectors, objective, phased, mode })}
        style={{
          alignSelf: "flex-start",
          display: "inline-flex",
          alignItems: "center",
          gap: 8,
          background: canBuild ? "var(--accent)" : "var(--card2)",
          color: canBuild ? "#fff" : "var(--muted)",
          border: `1px solid ${canBuild ? "var(--accent)" : "var(--border)"}`,
          borderRadius: 10,
          padding: "13px 24px",
          fontSize: "0.92rem",
          fontWeight: 600,
          cursor: canBuild ? "pointer" : "default",
          fontFamily: "inherit",
        }}
      >
        {busy ? "Building your plan…" : ctaLabel || "Build my deployment plan"}
      </button>
    </section>
  );
}

/** Render a dollar amount with thousands separators (no decimals) for the
 *  amount input's controlled value when seeded. */
function formatAmount(n: number): string {
  if (!Number.isFinite(n) || n <= 0) return "";
  return Math.round(n).toLocaleString("en-US");
}
