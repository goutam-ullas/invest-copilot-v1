"use client";

/**
 * ViewConditions — Phase 7.36
 *
 * The "falsifier" panel for every directional research view. Every
 * POSITIVE / NEUTRAL / NEGATIVE call carries:
 *   • What conditions support the current view (base-case catalysts)
 *   • What would push the view more positive (bull-case catalysts)
 *   • What would flip it negative (bear-case catalysts + primary_risk)
 *
 * This makes the call testable: not opinion, hypothesis. Sets the
 * user's monitoring agenda. Creates accountability without prediction —
 * if the conditions don't materialize, the view never claimed they would.
 *
 * Composes existing data (no backend change needed):
 *   - data.scenario_detail.per_scenario_assumptions.{bear,base,bull}.catalyst
 *     (Phase 7.5+ — present on most rows)
 *   - ck.caveats[] (Phase 7.2+ — explicit headwinds the DCF didn't price)
 *   - ck.primary_risk (Phase 7.5 — single most-likely break)
 *   - ck.variant_perception (Phase 5.5 — what consensus misses)
 *
 * Degrades gracefully when any field is absent.
 */

import React from "react";

type ScenarioCatalysts = {
  bull?: string | null;
  base?: string | null;
  bear?: string | null;
};

export type ViewConditionsProps = {
  view: string | null | undefined;
  scenarioCatalysts?: ScenarioCatalysts | null;
  /** Loose shape — could be string, the canonical Caveat type
   *  ({severity, category, description}), or a generic note object.
   *  caveatText() below pulls a sensible string out of any of them. */
  caveats?: any[] | null;
  primaryRisk?: string | null;
  variantPerception?: string | null;
};

function viewTone(view?: string | null): { tone: "good" | "amber" | "red" | "muted"; label: string } {
  const v = String(view || "").toUpperCase();
  if (v === "POSITIVE" || v === "BUY") return { tone: "good", label: "constructive view" };
  if (v === "NEGATIVE" || v === "SELL") return { tone: "red", label: "cautious view" };
  if (v === "NEUTRAL" || v === "HOLD") return { tone: "amber", label: "balanced view" };
  return { tone: "muted", label: "research view" };
}

function caveatText(c: any): string | null {
  if (!c) return null;
  if (typeof c === "string") return c.trim() || null;
  if (typeof c === "object") {
    // Canonical Caveat shape uses `description`; loose payloads sometimes
    // use `note` / `text` / `body`. Pick the first non-empty string.
    const note = c.description || c.note || c.text || c.body;
    return typeof note === "string" && note.trim() ? note.trim() : null;
  }
  return null;
}

export function ViewConditions(props: ViewConditionsProps) {
  const tone = viewTone(props.view);

  // Derive the three buckets:
  //   holds_while  ← base catalyst + variant_perception (what supports current view)
  //   bull_case    ← bull catalyst (what would push more positive)
  //   bear_case    ← bear catalyst + primary_risk + caveats (what would flip negative)
  const sc = props.scenarioCatalysts || {};

  const holdsWhile: string[] = [];
  if (sc.base) holdsWhile.push(sc.base);
  if (props.variantPerception) holdsWhile.push(props.variantPerception);

  const bullPath: string[] = [];
  if (sc.bull) bullPath.push(sc.bull);

  const bearPath: string[] = [];
  if (sc.bear) bearPath.push(sc.bear);
  if (props.primaryRisk) bearPath.push(props.primaryRisk);

  const caveatLines: string[] = [];
  if (Array.isArray(props.caveats)) {
    for (const c of props.caveats) {
      const t = caveatText(c);
      if (t && !bearPath.includes(t)) caveatLines.push(t);
    }
  }

  const anyContent = holdsWhile.length + bullPath.length + bearPath.length + caveatLines.length > 0;
  if (!anyContent) return null;

  // Tone color mapping for the leading badge.
  const toneColor =
    tone.tone === "good" ? "var(--tone-good, #4ade80)"
    : tone.tone === "red" ? "var(--tone-bad, #f87171)"
    : tone.tone === "amber" ? "var(--tone-warn, #fbbf24)"
    : "var(--muted)";

  return (
    <div
      style={{
        padding: "14px 16px",
        background: "var(--card2, #1a1c20)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderRadius: 10,
        display: "flex",
        flexDirection: "column",
        gap: 12,
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        <span
          style={{
            fontSize: "0.6rem",
            fontWeight: 800,
            letterSpacing: "0.08em",
            textTransform: "uppercase",
            color: toneColor,
            padding: "2px 8px",
            borderRadius: 4,
            background: `${toneColor}20`,
            border: `1px solid ${toneColor}50`,
          }}
        >
          {tone.label}
        </span>
        <span
          style={{
            fontSize: "0.62rem",
            textTransform: "uppercase",
            letterSpacing: "0.06em",
            color: "var(--muted)",
            fontWeight: 700,
          }}
        >
          What holds this view · What would change it
        </span>
      </div>

      {/* Phase H2 — 3-column grid layout (V3 import). Three falsifier
          paths read side-by-side on desktop ("View holds while / Bull
          path / Bear path"); collapses to single column on narrow
          screens via auto-fit minmax. */}
      {(holdsWhile.length > 0 || bullPath.length > 0 || bearPath.length > 0) && (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
            gap: 14,
            alignItems: "start",
          }}
        >
          {holdsWhile.length > 0 && (
            <Section
              label="View holds while"
              tone="good"
              items={holdsWhile}
            />
          )}
          {bullPath.length > 0 && (
            <Section
              label="Would shift more constructive if"
              tone="good"
              items={bullPath}
              subtle
            />
          )}
          {bearPath.length > 0 && (
            <Section
              label="Would shift cautious if"
              tone="red"
              items={bearPath}
            />
          )}
        </div>
      )}

      {caveatLines.length > 0 && (
        <Section
          label="Caveats the model didn't price in"
          tone="amber"
          items={caveatLines}
          subtle
        />
      )}
    </div>
  );
}

function Section({
  label,
  tone,
  items,
  subtle = false,
}: {
  label: string;
  tone: "good" | "amber" | "red";
  items: string[];
  subtle?: boolean;
}) {
  const accent =
    tone === "good" ? "var(--tone-good, #4ade80)"
    : tone === "red" ? "var(--tone-bad, #f87171)"
    : "var(--tone-warn, #fbbf24)";

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
      <div
        style={{
          fontSize: "0.58rem",
          fontWeight: 700,
          letterSpacing: "0.08em",
          textTransform: "uppercase",
          color: subtle ? "var(--muted)" : accent,
        }}
      >
        {label}
      </div>
      <ul
        style={{
          margin: 0,
          paddingLeft: 0,
          listStyle: "none",
          display: "flex",
          flexDirection: "column",
          gap: 8,
        }}
      >
        {items.map((it, i) => (
          <li
            key={i}
            style={{
              display: "flex",
              alignItems: "flex-start",
              gap: 10,
              fontSize: "0.78rem",
              lineHeight: 1.55,
              color: "var(--text)",
            }}
          >
            {/* Phase I2 — V3 import: mono numeral 01/02/03 in tone color
                replaces the plain bullet dot. Reads cleaner as a
                monitoring agenda. */}
            <span
              aria-hidden="true"
              style={{
                fontFamily: "var(--mono, ui-monospace, monospace)",
                fontSize: "0.7rem",
                fontWeight: 600,
                color: accent,
                flexShrink: 0,
                lineHeight: 1.55,
                minWidth: 18,
              }}
            >
              {String(i + 1).padStart(2, "0")}
            </span>
            <span>{it}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
