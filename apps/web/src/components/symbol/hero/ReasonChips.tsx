"use client";

/**
 * Reasons as chips, built from what we just showed them.
 *
 * The blank "because →" box is the thing this deletes. Composition is the
 * rarest behaviour in consumer software and it is what turned an
 * authored-conviction metric into a journaling metric: everybody intends to,
 * almost nobody does, and the payoff is deferred and unnamed.
 *
 * Selection is not a weaker version of writing. The chips are the drivers the
 * case layer named and the mechanisms behind the three cases, so tapping two of
 * them produces a MORE specific record than most people would type — and one
 * that is machine-readable, which is what lets a revisit condition fire on it
 * later and lets calibration group like reasons together.
 *
 * Free text stays for the people who want it. It is never required, and it is
 * never the only way through.
 */

import { useMemo } from "react";

export type ReasonSource = {
  /** Drivers the case layer named, with their direction. */
  drivers?: Array<{ name?: string | null; direction?: string | null;
                    maps_to?: string | null } | null> | null;
  /** The street disagreement, if we have one. */
  streetAssumption?: string | null;
};

export type ReasonChip = {
  id: string;
  label: string;
  /** The model input this reason acts through, when it has one. A chip that
   *  maps to an input can become a monitorable revisit condition; one that
   *  does not is still a fine reason, it just cannot fire on its own. */
  maps_to?: string | null;
};

/** Chips for a call, from what the page already told them.
 *
 *  Direction matters: holding *because* datacenter growth holds is a different
 *  claim from trimming *because* it does not, and offering the same chip for
 *  both would record two opposite convictions identically.
 */
export function buildChips(src: ReasonSource, action: string): ReasonChip[] {
  const out: ReasonChip[] = [];
  const bullish = action === "hold" || action === "add";
  for (const d of src.drivers ?? []) {
    if (!d?.name) continue;
    const favourable = String(d.direction || "").toLowerCase() === "up";
    // For a hold or an add, the favourable drivers are the reasons FOR and the
    // adverse ones are the things you are betting against.
    const label = favourable === bullish
      ? `${d.name} holds`
      : `I disagree — ${d.name} won't bite`;
    out.push({ id: `drv:${d.name}`, label, maps_to: d.maps_to ?? null });
  }
  if (src.streetAssumption) {
    out.push({
      id: "street",
      label: `the street is wrong on ${src.streetAssumption}`,
      maps_to: null,
    });
  }
  return out.slice(0, 6);
}

/** The record we store. Machine-readable ids, plus a sentence for the human. */
export function chipsToReason(chips: ReasonChip[], selected: string[],
                              freeText?: string): string {
  const picked = chips.filter((c) => selected.includes(c.id)).map((c) => c.label);
  const parts = [...picked];
  if (freeText && freeText.trim()) parts.push(freeText.trim());
  return parts.join("; ");
}

export function ReasonChips({
  chips, selected, onToggle,
}: {
  chips: ReasonChip[];
  selected: string[];
  onToggle: (id: string) => void;
}) {
  const has = useMemo(() => new Set(selected), [selected]);
  if (!chips.length) return null;
  return (
    <div role="group" aria-label="Reasons"
         style={{ display: "flex", gap: 7, flexWrap: "wrap" }}>
      {chips.map((c) => {
        const on = has.has(c.id);
        return (
          <button
            key={c.id}
            type="button"
            aria-pressed={on}
            onClick={() => onToggle(c.id)}
            style={{
              fontSize: 13, padding: "6px 11px", borderRadius: 999,
              cursor: "pointer", textAlign: "left",
              border: `1px solid ${on ? "var(--accent-border)" : "var(--border)"}`,
              background: on ? "var(--accent-bg)" : "var(--card2)",
              color: on ? "var(--accent)" : "var(--text-2)",
              fontWeight: on ? 600 : 400,
            }}
          >
            {c.label}
          </button>
        );
      })}
    </div>
  );
}

export default ReasonChips;
