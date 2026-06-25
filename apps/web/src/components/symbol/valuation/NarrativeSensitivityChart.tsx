"use client";

/**
 * NarrativeSensitivityChart — Phase L1 (+ catalyst-odds editing).
 *
 * Tornado-style chart of BUSINESS-SPECIFIC narrative drivers with signed
 * dollar price impacts. Distinct from the generic-input TornadoChart
 * (which shocks DCF inputs ±10%). Each driver name reads like a sell-
 * side analyst note ("Datacenter rev growth FY27", "Blackwell ASP
 * discount", "AI capex deceleration risk").
 *
 * Read-only by default. In `editable` mode, each driver gets a likelihood
 * control; re-setting an odds value reprices via the EV "your view" overlay
 * (driverCompare → your_view = published + Σ (your − Dawo) × magnitude). This is
 * the "lower the likelihood of X to 20%" flow, in-app.
 *
 * Source: `scenario_detail.narrative_sensitivity[]` (Lead Analyst). Renders
 * nothing when absent (pre-Phase-L1 rows + ETFs).
 */

import React, { useEffect, useMemo, useRef, useState } from "react";
import type { NarrativeSensitivityDriver } from "@/lib/symbolTypes";
import { driverCompare, type CompareResult } from "@/lib/client";
import { SectionHeader } from "./ScenarioBars";
import { useIsMobile } from "@/lib/useIsMobile";

export type NarrativeSensitivityChartProps = {
  drivers?: NarrativeSensitivityDriver[] | null;
  /** Enable per-driver likelihood editing + "your view" reprice. */
  editable?: boolean;
  symbol?: string | null;
  /** Dawo's published expected price — the anchor the overlay reprices from. */
  publishedExpected?: number | null;
  /** Idea Lab unification — bubble the only-changed catalyst odds (name → prob)
   *  up so the Lab's ONE pinned reprice composes them with the other layers.
   *  Always called (even with {} when reset) so the parent can clear them. */
  onDriverOverridesChange?: (overrides: Record<string, number>) => void;
  /** Idea Lab `silent` — suppress this chart's OWN local driverCompare call +
   *  the inline "your view" readout. The Lab's pin is the single readout; the
   *  Brief's standalone chart keeps its inline overlay (silent unset). */
  silent?: boolean;
};

const SOURCE_LABEL: Record<NarrativeSensitivityDriver["source"], string> = {
  optionality: "optionality",
  risk_factor: "filing risk",
  opportunity: "filing opp",
  scenario_delta: "scenario",
  macro: "macro",
};

const _BAND_PROB: Record<string, number> = { low: 0.2, medium: 0.5, high: 0.8 };
function baselineProb(d: NarrativeSensitivityDriver): number {
  if (typeof d.probability === "number" && d.probability >= 0 && d.probability <= 1) return d.probability;
  return _BAND_PROB[(d.probability_band || "").toLowerCase()] ?? 0.5;
}

function fmtSignedDollar(v: number): string {
  if (!Number.isFinite(v)) return "—";
  const abs = Math.abs(v);
  const sign = v >= 0 ? "+" : "−";
  if (abs >= 1000) return `${sign}$${(abs / 1000).toFixed(1)}k`;
  return `${sign}$${abs.toFixed(0)}`;
}
function fmtMoney(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return `$${v.toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
}

export function NarrativeSensitivityChart({
  drivers,
  editable = false,
  symbol,
  publishedExpected,
  onDriverOverridesChange,
  silent = false,
}: NarrativeSensitivityChartProps) {
  // Sort defensively (server already does this, but just in case).
  const sorted = useMemo(
    () =>
      (Array.isArray(drivers) ? drivers : [])
        .filter(
          (d) =>
            typeof d?.magnitude_dollar === "number" &&
            Number.isFinite(d.magnitude_dollar) &&
            typeof d?.name === "string" &&
            d.name.trim().length > 0,
        )
        .sort((a, b) => Math.abs(b.magnitude_dollar) - Math.abs(a.magnitude_dollar)),
    [drivers],
  );

  // Editable: per-driver user odds (name → prob) + the repriced "your view".
  const [odds, setOdds] = useState<Record<string, number>>({});
  const [view, setView] = useState<CompareResult | null>(null);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Only-changed odds (differ from the analyst baseline) → the reprice payload.
  const changedOdds = useMemo(() => {
    const out: Record<string, number> = {};
    for (const d of sorted) {
      const u = odds[d.name];
      if (u != null && Math.abs(u - baselineProb(d)) > 1e-6) out[d.name] = u;
    }
    return out;
  }, [odds, sorted]);
  const changedKey = useMemo(() => JSON.stringify(changedOdds), [changedOdds]);

  // Idea Lab unification — bubble the only-changed odds up so the Lab composes
  // them into its ONE pinned reprice. Emits on every change (incl. {} on reset).
  useEffect(() => {
    if (!editable) return;
    onDriverOverridesChange?.(changedOdds);
  }, [changedKey, editable]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    // In `silent` mode (the Idea Lab) the pin is the single readout, so this
    // chart does NOT run its own driverCompare — the parent composes the EV
    // delta into the unified blend. Brief's standalone chart (silent=false)
    // keeps its inline overlay.
    if (silent) { setView(null); return; }
    if (!editable || !symbol || symbol === "???") return;
    if (Object.keys(changedOdds).length === 0) { setView(null); return; }
    if (debounceRef.current) clearTimeout(debounceRef.current);
    debounceRef.current = setTimeout(async () => {
      try {
        setView(await driverCompare(symbol, changedOdds));
      } catch {
        setView(null);
      }
    }, 300);
    return () => { if (debounceRef.current) clearTimeout(debounceRef.current); };
  }, [changedKey, editable, symbol, silent]); // eslint-disable-line react-hooks/exhaustive-deps

  if (sorted.length === 0) return null;

  const maxAbs = Math.max(...sorted.map((d) => Math.abs(d.magnitude_dollar)));
  const top = sorted[0];

  // Per-driver $ contribution from the latest reprice (match by name).
  const contribByName: Record<string, number> = {};
  for (const df of view?.diffs || []) {
    if (typeof df.contribution === "number") contribByName[df.key] = df.contribution;
  }

  const yourView = view?.new_expected;
  const published = view?.analyst_expected ?? publishedExpected ?? null;
  const movePct =
    typeof yourView === "number" && typeof published === "number" && published
      ? (yourView / published - 1) * 100
      : null;
  const moved = !view?.matches && typeof yourView === "number" && Object.keys(changedOdds).length > 0;
  const moveColor = movePct == null ? "var(--text)" : movePct > 0.1 ? "var(--tone-good)" : movePct < -0.1 ? "var(--tone-bad)" : "var(--text)";

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      {/* Idea Lab (`silent`) — suppress this chart's OWN header so the wrapping
          "Scenarios & catalysts" LabSection title is the single header (its own
          internal "What moves the target most…" lede below carries the
          description). The Brief's standalone chart (silent=false) keeps it. */}
      {!silent && (
        <SectionHeader
          title="Scenario sensitivity drivers"
          hint={editable ? "Adjust a driver's likelihood — your fair value reprices" : "Business-specific levers — what moves the target most"}
        />
      )}
      <div
        style={{
          padding: "14px 16px",
          background: "var(--card, #16181c)",
          border: "1px solid var(--border, rgba(255,255,255,0.08))",
          borderRadius: 10,
          display: "flex",
          flexDirection: "column",
          gap: 8,
        }}
      >
        {top && (
          <div style={{ fontSize: "0.78rem", color: "var(--muted)", lineHeight: 1.5, marginBottom: 4 }}>
            What moves the target most, ranked by magnitude.{" "}
            <span style={{ color: "var(--text)", fontWeight: 700 }}>{top.name}</span>{" "}
            is the dominant lever.
          </div>
        )}

        {/* "Your view" headline — editable mode, once an odds value is changed. */}
        {editable && moved && (
          <div style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap", paddingBottom: 2 }}>
            <span style={{ fontSize: "0.7rem", color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.04em", fontWeight: 700 }}>
              Your view
            </span>
            {typeof published === "number" && (
              <>
                <span className="rd-num" style={{ fontSize: "0.84rem", color: "var(--text-2)", fontVariantNumeric: "tabular-nums" }}>{fmtMoney(published)}</span>
                <span style={{ color: "var(--muted)" }}>→</span>
              </>
            )}
            <span className="rd-num" style={{ fontSize: "1.05rem", fontWeight: 700, color: moveColor, fontVariantNumeric: "tabular-nums" }}>{fmtMoney(yourView)}</span>
            {movePct != null && Math.abs(movePct) >= 0.1 && (
              <span className="rd-num" style={{ fontSize: "0.78rem", fontWeight: 600, color: moveColor }}>({movePct > 0 ? "+" : ""}{movePct.toFixed(0)}%)</span>
            )}
            <button
              type="button"
              onClick={() => { setOdds({}); setView(null); }}
              style={{
                marginLeft: "auto", fontSize: "0.66rem", fontWeight: 600, color: "var(--text-2, var(--muted))",
                background: "transparent", border: "1px solid var(--border)", borderRadius: 5,
                padding: "2px 8px", cursor: "pointer", fontFamily: "inherit",
              }}
            >
              ↺ Reset to Dawo
            </button>
          </div>
        )}

        {sorted.map((d, i) => (
          <SensitivityRow
            key={`${d.name}-${i}`}
            driver={d}
            maxAbs={maxAbs}
            editable={editable}
            prob={odds[d.name] ?? baselineProb(d)}
            baseProb={baselineProb(d)}
            contribution={contribByName[d.name]}
            onProb={(v) => setOdds((p) => ({ ...p, [d.name]: v }))}
          />
        ))}
      </div>
    </div>
  );
}

function SensitivityRow({
  driver: d,
  maxAbs,
  editable = false,
  prob,
  baseProb,
  contribution,
  onProb,
}: {
  driver: NarrativeSensitivityDriver;
  maxAbs: number;
  editable?: boolean;
  prob?: number;
  baseProb?: number;
  contribution?: number;
  onProb?: (v: number) => void;
}) {
  const isMobile = useIsMobile();
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement>(null);
  const closeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => () => { if (closeTimer.current) clearTimeout(closeTimer.current); }, []);

  const cancelClose = () => { if (closeTimer.current) { clearTimeout(closeTimer.current); closeTimer.current = null; } };
  const handleEnter = () => { cancelClose(); setOpen(true); };
  const handleLeave = () => { cancelClose(); closeTimer.current = setTimeout(() => setOpen(false), 180); };

  const isUp = d.magnitude_dollar >= 0;
  const color = isUp ? "var(--tone-good, #4ade80)" : "var(--tone-bad, #f87171)";
  const widthPct = (Math.abs(d.magnitude_dollar) / maxAbs) * 50; // half-axis
  const movedProb = editable && prob != null && baseProb != null && Math.abs(prob - baseProb) > 1e-6;

  return (
    <div
      ref={wrapRef}
      onMouseEnter={handleEnter}
      onMouseLeave={handleLeave}
      style={{
        position: "relative",
        display: "flex",
        flexDirection: "column",
        gap: 4,
        padding: isMobile ? "5px 0" : "6px 0",
        cursor: editable ? "default" : "help",
      }}
    >
      <div
        style={{
          display: "grid",
          gridTemplateColumns: isMobile ? "minmax(100px, 1fr) 70px 56px" : "minmax(220px, 260px) 1fr 80px",
          gap: isMobile ? 8 : 12,
          alignItems: "center",
        }}
      >
        <div
          style={{
            fontSize: "0.78rem", color: "var(--text)", fontWeight: 500, lineHeight: 1.3,
            display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical",
            overflow: "hidden", wordBreak: "break-word",
          }}
        >
          {d.name}
        </div>
        {/* Bar (centered baseline; positive grows right, negative left) */}
        <div style={{ position: "relative", height: 18, display: "flex", justifyContent: "center" }}>
          <div style={{ position: "absolute", top: 0, bottom: 0, left: "50%", width: 1, background: "var(--border, rgba(255,255,255,0.18))" }} />
          <div style={{ position: "absolute", left: "0%", top: 7, width: "50%", height: 4, background: "var(--bg-inset)", borderRadius: 2 }} />
          <div style={{ position: "absolute", left: "50%", top: 7, width: "50%", height: 4, background: "var(--bg-inset)", borderRadius: 2 }} />
          {isUp ? (
            <div style={{ position: "absolute", left: "50%", top: 5, width: `${widthPct}%`, height: 8, background: color, opacity: 0.85, borderRadius: 3 }} />
          ) : (
            <div style={{ position: "absolute", right: "50%", top: 5, width: `${widthPct}%`, height: 8, background: color, opacity: 0.85, borderRadius: 3 }} />
          )}
        </div>
        {/* Signed dollar magnitude */}
        <div className="rd-num" style={{ fontSize: "0.74rem", fontFamily: "var(--mono, ui-monospace, monospace)", fontVariantNumeric: "tabular-nums", fontWeight: 700, color, textAlign: "right" }}>
          {fmtSignedDollar(d.magnitude_dollar)}
        </div>
      </div>

      {/* Editable likelihood row */}
      {editable && (
        <div style={{ display: "flex", alignItems: "center", gap: 8, paddingLeft: isMobile ? 0 : 4 }}>
          <span style={{ fontSize: "0.64rem", color: "var(--muted)", width: 64, flexShrink: 0 }}>Likelihood</span>
          <input
            type="range"
            min={0}
            max={1}
            step={0.05}
            value={prob ?? baseProb ?? 0.5}
            onChange={(e) => onProb?.(parseFloat(e.target.value))}
            style={{ flex: 1, accentColor: "var(--accent, #1578B5)" }}
          />
          <span className="rd-num" style={{ width: 40, textAlign: "right", fontSize: "0.7rem", fontWeight: 600, fontVariantNumeric: "tabular-nums", color: movedProb ? "var(--accent)" : "var(--text)" }}>
            {Math.round((prob ?? baseProb ?? 0.5) * 100)}%
          </span>
          <span className="rd-num" style={{ width: 72, textAlign: "right", fontSize: "0.68rem", fontVariantNumeric: "tabular-nums", color: typeof contribution === "number" ? (contribution > 0 ? "var(--tone-good)" : contribution < 0 ? "var(--tone-bad)" : "var(--muted)") : "var(--muted)" }}>
            {typeof contribution === "number" && Math.abs(contribution) >= 0.5 ? fmtSignedDollar(contribution) : ""}
          </span>
        </div>
      )}
      {editable && movedProb && baseProb != null && (
        <div style={{ fontSize: "0.6rem", color: "var(--muted)", paddingLeft: isMobile ? 0 : 4 }}>
          Dawo: <span className="rd-num">{Math.round(baseProb * 100)}%</span> likely
        </div>
      )}

      {open && (
        <>
          <span aria-hidden="true" style={{ position: "absolute", top: "100%", left: 0, width: "100%", height: 8, pointerEvents: "auto" }} />
          <div
            role="tooltip"
            style={{
              position: "absolute", top: "calc(100% + 6px)", left: 0, maxWidth: 360, minWidth: 260, zIndex: 100,
              padding: "10px 12px", background: "var(--card2, #1a1c20)", border: "1px solid var(--border)", borderRadius: 6,
              boxShadow: "0 8px 24px rgba(0,0,0,0.5)", fontSize: "0.78rem", lineHeight: 1.5, color: "var(--text)",
              textAlign: "left", fontWeight: 400, cursor: "default",
            }}
          >
            <div style={{ fontWeight: 600, marginBottom: 4, color: "var(--text)" }}>{d.name}</div>
            <div style={{ color: "var(--muted)" }}>{d.mechanism}</div>
            {d.evidence && (
              <div style={{ marginTop: 6, paddingTop: 6, borderTop: "1px solid var(--border)", fontSize: "0.74rem", color: "var(--muted)" }}>
                <span style={{ color: "var(--muted)", fontWeight: 600 }}>Evidence: </span>
                {d.evidence}
              </div>
            )}
            {(d.probability_band || d.source) && (
              <div style={{ marginTop: 8, paddingTop: 6, borderTop: "1px solid var(--border)", display: "flex", gap: 12, fontSize: "0.7rem", color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.04em" }}>
                {d.probability_band && (
                  <span>Probability: <span style={{ color: "var(--text)", fontWeight: 600 }}>{d.probability_band}</span></span>
                )}
                {d.source && (
                  <span>Source: <span style={{ color: "var(--text)", fontWeight: 600 }}>{SOURCE_LABEL[d.source] || d.source}</span></span>
                )}
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
