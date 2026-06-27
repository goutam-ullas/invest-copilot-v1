"use client";

/**
 * MacroViewRead — Track B, section 1: the Dawo house Macro View rendered as a
 * *decision-read*, not a chart wall.
 *
 * "The regime, and where to lean." The signature field is `variant_view` —
 * where Dawo differs from the Fed/SPF/CBO consensus — so it gets visual weight
 * (a tinted call-out). Everything else (thesis, favored exposures, catalysts,
 * risks) is concise and opinionated, ending by pointing down to the builder.
 *
 * Research-not-advice: this is an *assessment* of the regime. It never says
 * "buy" — the lean-into / avoid chips are Dawo's read of where the macro wind
 * blows, and the USER authors the actual allocation call below.
 *
 * Tokens only; color reserved for the confidence pill + the two exposure tones.
 */

import React from "react";
import type { MacroView } from "@/lib/types";

const SUB = "0.66rem";

/** Format a decimal return (−0.168) as a signed percent string ("−16.8%").
 *  Returns null for nullish/NaN so the caller can omit it gracefully. */
function pctReturn(v: number | null | undefined): string | null {
  if (v === null || v === undefined || !Number.isFinite(v)) return null;
  const sign = v < 0 ? "−" : v > 0 ? "+" : "";
  return `${sign}${Math.abs(v * 100).toFixed(1)}%`;
}

/** Band → tone mapping for the froth gauge (tokens only). calm = muted,
 *  elevated = warn, extreme = bad. */
function frothTone(band: "calm" | "elevated" | "extreme" | null | undefined): {
  fg: string;
  bg: string;
  bd: string;
  fill: string;
  label: string;
} {
  if (band === "extreme") {
    return { fg: "var(--tone-bad)", bg: "var(--tone-bad-bg, var(--card2))", bd: "var(--tone-bad-border, var(--border))", fill: "var(--tone-bad)", label: "Extreme" };
  }
  if (band === "elevated") {
    return { fg: "var(--tone-warn)", bg: "var(--tone-warn-bg, var(--card2))", bd: "var(--tone-warn-border, var(--border))", fill: "var(--tone-warn)", label: "Elevated" };
  }
  return { fg: "var(--text-2)", bg: "var(--card2)", bd: "var(--border)", fill: "var(--muted)", label: "Calm" };
}

/** A compact human label for a froth driver chip. Prefers an explicit
 *  label/name; otherwise uses the dimension + (when present) its detail read. */
function frothDriverChip(d: NonNullable<NonNullable<MacroView["froth"]>["drivers"]>[number]): string {
  const explicit = (d.label || d.name || "").trim();
  if (explicit) {
    if (d.percentile !== undefined && Number.isFinite(d.percentile)) {
      return `${explicit} ${Math.round(d.percentile)}th`;
    }
    return explicit;
  }
  const dim = (d.dimension || "").replace(/_/g, " ").trim();
  const detail = (d.detail || "").trim();
  if (dim && detail) return `${dim}: ${detail}`;
  return detail || dim || "";
}

/** Froth / overvaluation gauge — the 0–100 composite as a labeled bar + a band
 *  chip + the top drivers. Framed as a *condition read*, never a call. Renders
 *  nothing when there's no score. */
function FrothReadout({ froth }: { froth: NonNullable<MacroView["froth"]> }) {
  const score = froth.froth_score;
  if (score === null || score === undefined || !Number.isFinite(score)) return null;
  const tone = frothTone(froth.band);
  const pct = Math.max(0, Math.min(100, score));
  const drivers = (froth.drivers || [])
    .slice(0, 3)
    .map(frothDriverChip)
    .filter(Boolean);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      <div style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
        <span style={{ fontSize: "0.82rem", fontWeight: 700, color: "var(--text)" }}>
          Froth / overvaluation
        </span>
        <span style={{ fontSize: "0.72rem", color: "var(--muted)" }}>
          a read of conditions, not a call
        </span>
        <span style={{ marginLeft: "auto", display: "inline-flex", alignItems: "baseline", gap: 6 }}>
          <span className="rd-num" style={{ fontSize: "0.95rem", fontWeight: 700, color: "var(--text)" }}>
            {Math.round(pct)}
            <span style={{ fontSize: "0.7rem", fontWeight: 600, color: "var(--muted)" }}>/100</span>
          </span>
          <span
            style={{
              fontSize: "0.68rem",
              fontWeight: 700,
              letterSpacing: "0.04em",
              textTransform: "uppercase",
              color: tone.fg,
              padding: "2px 8px",
              background: tone.bg,
              border: `1px solid ${tone.bd}`,
              borderRadius: 999,
            }}
          >
            {tone.label}
          </span>
        </span>
      </div>
      {/* The labeled bar */}
      <div
        aria-hidden
        style={{
          position: "relative",
          height: 8,
          borderRadius: 999,
          background: "var(--card2)",
          border: "1px solid var(--border-soft, var(--border))",
          overflow: "hidden",
        }}
      >
        <div
          style={{
            position: "absolute",
            inset: "0 auto 0 0",
            width: `${pct}%`,
            background: tone.fill,
            borderRadius: 999,
          }}
        />
      </div>
      {drivers.length > 0 && (
        <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
          {drivers.map((label, i) => (
            <span
              key={i}
              style={{
                fontSize: "0.72rem",
                fontWeight: 600,
                color: "var(--text-2)",
                padding: "3px 8px",
                background: "var(--card2)",
                border: "1px solid var(--border)",
                borderRadius: 999,
                maxWidth: "100%",
                overflow: "hidden",
                textOverflow: "ellipsis",
                whiteSpace: "nowrap",
              }}
            >
              {label}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

/** Downside / tail read — the regime-conditional left tail + the all-history
 *  worst case. Historical, conditioned on the regime, NOT a forecast. Renders
 *  nothing when there's no usable number. */
function TailReadout({ tail }: { tail: NonNullable<MacroView["tail_risk"]> }) {
  const cur = tail.current || null;
  const all = tail.all_history || null;

  const p05 = pctReturn(cur?.p05_return);
  const es = pctReturn(cur?.expected_shortfall);
  const allDd = pctReturn(all?.max_drawdown);

  const hasCurrent = !!(p05 || es);
  const hasAll = !!allDd;
  if (!hasCurrent && !hasAll) return null;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      <div style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
        <span style={{ fontSize: "0.82rem", fontWeight: 700, color: "var(--text)" }}>
          Downside / tail read
        </span>
        <span style={{ fontSize: "0.72rem", color: "var(--muted)" }}>
          historical, conditioned on the regime — not a forecast
        </span>
      </div>
      {hasCurrent && (
        <p style={{ margin: 0, fontSize: "0.82rem", lineHeight: 1.55, color: "var(--text-2)" }}>
          If this regime breaks: 12-month{" "}
          {p05 && (
            <>
              5th-pctile{" "}
              <span className="rd-num" style={{ fontWeight: 600, color: "var(--text)" }}>{p05}</span>
            </>
          )}
          {p05 && es ? ", expected shortfall " : es ? "expected shortfall " : ""}
          {es && (
            <span className="rd-num" style={{ fontWeight: 600, color: "var(--text)" }}>{es}</span>
          )}
          .
        </p>
      )}
      {hasAll && (
        <p style={{ margin: 0, fontSize: "0.78rem", lineHeight: 1.5, color: "var(--muted)" }}>
          Historical worst case{" "}
          <span className="rd-num" style={{ fontWeight: 600, color: "var(--text-2)" }}>{allDd}</span>{" "}
          (1929–32 depression).
        </p>
      )}
    </div>
  );
}

/** "Market conditions" block — the froth gauge + the tail read, side by side
 *  on wide and stacked on narrow. Renders nothing when BOTH readouts are
 *  absent so the surface degrades cleanly. */
function MarketConditions({ view }: { view: MacroView }) {
  const frothNode =
    view.froth && view.froth.froth_score !== null && view.froth.froth_score !== undefined ? (
      <FrothReadout froth={view.froth} />
    ) : null;
  const tailNode = view.tail_risk ? <TailReadout tail={view.tail_risk} /> : null;
  if (!frothNode && !tailNode) return null;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <SecHead>Market conditions</SecHead>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 20 }}>
        {frothNode && <div style={{ flex: "1 1 280px", minWidth: 0 }}>{frothNode}</div>}
        {tailNode && <div style={{ flex: "1 1 280px", minWidth: 0 }}>{tailNode}</div>}
      </div>
    </div>
  );
}

function confTone(c: MacroView["confidence"]): { fg: string; bg: string; bd: string; label: string } {
  if (c === "high") return { fg: "var(--tone-good)", bg: "var(--tone-good-bg, var(--card2))", bd: "var(--tone-good-border, var(--border))", label: "High confidence" };
  if (c === "low") return { fg: "var(--tone-warn)", bg: "var(--tone-warn-bg, var(--card2))", bd: "var(--tone-warn-border, var(--border))", label: "Low confidence" };
  return { fg: "var(--tone-info, var(--text-2))", bg: "var(--tone-info-bg, var(--card2))", bd: "var(--tone-info-border, var(--border))", label: "Moderate confidence" };
}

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

/** Parse the sector name out of a favored-exposure string ("Information
 *  Technology — historically…") → the bare label before the em/en-dash. */
export function exposureSectorName(raw: string): string {
  if (!raw) return "";
  // split on em-dash, en-dash, hyphen-with-spaces, or colon — keep the head
  const head = raw.split(/\s+[—–-]\s+|:\s+/)[0] || raw;
  return head.trim();
}

function ExposureChips({ items, tone }: { items: string[]; tone: "good" | "bad" }) {
  if (!items || items.length === 0) return null;
  const fg = tone === "good" ? "var(--tone-good)" : "var(--tone-bad)";
  const bg = tone === "good" ? "var(--tone-good-bg, var(--card2))" : "var(--tone-bad-bg, var(--card2))";
  const bd = tone === "good" ? "var(--tone-good-border, var(--border))" : "var(--tone-bad-border, var(--border))";
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: 7 }}>
      {items.map((it, i) => {
        const name = exposureSectorName(it);
        const detail = it.length > name.length ? it.slice(name.length).replace(/^\s*[—–:-]\s*/, "").trim() : "";
        return (
          <span
            key={i}
            title={detail || undefined}
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 5,
              padding: "5px 10px",
              fontSize: "0.78rem",
              fontWeight: 600,
              color: fg,
              background: bg,
              border: `1px solid ${bd}`,
              borderRadius: 999,
              maxWidth: "100%",
            }}
          >
            <span aria-hidden style={{ fontSize: "0.7rem" }}>{tone === "good" ? "↑" : "↓"}</span>
            <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{name}</span>
          </span>
        );
      })}
    </div>
  );
}

function BulletList({ items, dot }: { items: string[]; dot: string }) {
  if (!items || items.length === 0) return null;
  return (
    <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "flex", flexDirection: "column", gap: 5 }}>
      {items.map((it, i) => (
        <li key={i} style={{ display: "flex", gap: 8, fontSize: "0.82rem", color: "var(--text-2)", lineHeight: 1.5 }}>
          <span aria-hidden style={{ color: dot, flexShrink: 0 }}>•</span>
          <span>{it}</span>
        </li>
      ))}
    </ul>
  );
}

export function MacroViewRead({ view, onJumpToBuilder }: { view: MacroView; onJumpToBuilder?: () => void }) {
  const conf = confTone(view.confidence);
  const lean = view.favored_exposures?.lean_into || [];
  const avoid = view.favored_exposures?.avoid || [];

  return (
    <section
      aria-label="Dawo macro view"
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
      {/* Eyebrow + confidence */}
      <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
        <span className="rd-sechead" style={{ fontSize: SUB, fontWeight: 700, letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--muted)" }}>
          The regime, and where to lean
        </span>
        {view.regime && (
          <span style={{ fontSize: SUB, fontWeight: 600, color: "var(--text-2)", padding: "3px 9px", background: "var(--card2)", border: "1px solid var(--border)", borderRadius: 999 }}>
            {view.regime}
          </span>
        )}
        <span
          style={{
            marginLeft: "auto",
            fontSize: "0.72rem",
            fontWeight: 600,
            color: conf.fg,
            padding: "3px 10px",
            background: conf.bg,
            border: `1px solid ${conf.bd}`,
            borderRadius: 999,
          }}
        >
          {conf.label}
        </span>
      </div>

      {/* Headline — the read, in one bold line */}
      <h2
        className="rd-display"
        style={{ margin: 0, fontSize: "1.46rem", lineHeight: 1.25, fontWeight: 700, color: "var(--text)", letterSpacing: "-0.01em" }}
      >
        {view.headline}
      </h2>

      {/* Thesis */}
      {view.thesis && (
        <p style={{ margin: 0, fontSize: "0.95rem", lineHeight: 1.6, color: "var(--text-2)" }}>
          {view.thesis}
        </p>
      )}

      {/* The signature: variant_view — where Dawo differs from consensus.
          Given deliberate visual weight (accent-tinted left edge + call-out). */}
      {view.variant_view && (
        <div
          style={{
            display: "flex",
            flexDirection: "column",
            gap: 6,
            padding: "14px 16px",
            background: "var(--accent-bg, var(--card2))",
            border: "1px solid var(--accent-border, var(--border-strong, var(--border)))",
            borderLeft: "3px solid var(--accent)",
            borderRadius: 10,
          }}
        >
          <SecHead>Where Dawo differs from consensus</SecHead>
          <p style={{ margin: 0, fontSize: "0.92rem", lineHeight: 1.6, color: "var(--text)", fontWeight: 500 }}>
            {view.variant_view}
          </p>
        </div>
      )}

      {/* Market conditions — froth/overvaluation gauge + downside/tail read.
          Dedicated legible elements, framed as condition reads not calls.
          Renders nothing when neither block has data (graceful). */}
      <MarketConditions view={view} />

      {/* Favored exposures — the lean-into / avoid chips */}
      {(lean.length > 0 || avoid.length > 0) && (
        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          {lean.length > 0 && (
            <div>
              <SecHead>Lean into</SecHead>
              <ExposureChips items={lean} tone="good" />
            </div>
          )}
          {avoid.length > 0 && (
            <div>
              <SecHead>Lean away from</SecHead>
              <ExposureChips items={avoid} tone="bad" />
            </div>
          )}
        </div>
      )}

      {/* Catalysts + risks — two compact columns */}
      {((view.key_catalysts?.length || 0) > 0 || (view.key_risks?.length || 0) > 0) && (
        <div style={{ display: "flex", flexWrap: "wrap", gap: 20 }}>
          {(view.key_catalysts?.length || 0) > 0 && (
            <div style={{ flex: "1 1 240px", minWidth: 0 }}>
              <SecHead>What could confirm it</SecHead>
              <BulletList items={view.key_catalysts} dot="var(--tone-good)" />
            </div>
          )}
          {(view.key_risks?.length || 0) > 0 && (
            <div style={{ flex: "1 1 240px", minWidth: 0 }}>
              <SecHead>What could break it</SecHead>
              <BulletList items={view.key_risks} dot="var(--tone-bad)" />
            </div>
          )}
        </div>
      )}

      {/* Positioning summary — the bridge to the builder */}
      {view.positioning_summary && (
        <div
          style={{
            padding: "12px 14px",
            background: "var(--card2)",
            border: "1px solid var(--border-soft, var(--border))",
            borderRadius: 10,
            fontSize: "0.86rem",
            lineHeight: 1.6,
            color: "var(--text-2)",
          }}
        >
          {view.positioning_summary}
        </div>
      )}

      {/* Hand-off to the builder */}
      <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
        <span style={{ fontSize: "0.84rem", color: "var(--text)", fontWeight: 600 }}>
          Got capital to put to work?
        </span>
        {onJumpToBuilder && (
          <button
            type="button"
            onClick={onJumpToBuilder}
            style={{
              fontSize: "0.82rem",
              fontWeight: 600,
              color: "var(--accent-text, var(--accent))",
              background: "transparent",
              border: "none",
              padding: "2px 0",
              cursor: "pointer",
              fontFamily: "inherit",
            }}
          >
            Build a deployment plan ↓
          </button>
        )}
      </div>

      {view.asof_date && (
        <div style={{ fontSize: "0.68rem", color: "var(--muted)" }}>
          House view as of {view.asof_date}
          {view.model_version ? ` · ${view.model_version}` : ""}
        </div>
      )}
    </section>
  );
}
