"use client";

/**
 * The consultation surface (driver-model plan, Phase 4): the seven questions a
 * person asks an analyst about a name they own, in order, each answered from
 * the driver model. Every number here comes from the consultation read
 * (driver_values / driver_sensitivities) or from the user's own capture.
 * Nothing on this surface is a verdict.
 *
 * Six states are designed, not handled: no structure yet (fallback, labelled),
 * unreviewed structure (labelled), no observations for a driver (trend from
 * the archetype, labelled), inversion with no solution (a sentence), no
 * position (the consequence collapses), no occasion (block 1 says so).
 */
import React, { useEffect, useMemo, useState } from "react";
import { EvidenceBar } from "@/components/charts/Bars";
import type { BarHistory, DriverConsultation, DriverRow, DriverSensitivity, DriverReprice, ExaminedConvictionRow } from "@/lib/types";
import { getDriverClaims, overrideDriverTag, reviewDriverStructure, getWatchSeries, recordWatchPrint, recordVendorClaim } from "@/lib/client";
import type { HoldingSnapshot } from "@/lib/signals";
import { compareThresholdFreshness, extractPercentThreshold, formatInsightPercent } from "@/lib/insightPolicy";

// ── formatting ──────────────────────────────────────────────────────────────
// The formatters and the You input live in their own modules so the public
// read page (a server component) can render the expectations blocks without
// pulling the API client in.
import { fmtPct, fmtLevel, fmtUsd, humanize } from "./format";
import { YouInput } from "./YouInput";
export { fmtPct, fmtLevel, fmtUsd, YouInput };

const card: React.CSSProperties = {
  padding: "14px 16px", borderRadius: 10,
  background: "var(--card, rgba(255,255,255,0.03))",
  border: "1px solid var(--border, rgba(255,255,255,0.08))",
};
const eyebrow: React.CSSProperties = {
  fontSize: "0.7rem", letterSpacing: "0.06em", textTransform: "uppercase",
  color: "var(--text-2, var(--muted))", fontWeight: 600, marginBottom: 6,
};
const question: React.CSSProperties = { fontSize: "var(--fs-app-body, 0.95rem)", fontWeight: 700, color: "var(--text)", margin: "0 0 8px" };
const muted: React.CSSProperties = { fontSize: "0.85rem", color: "var(--text-2, var(--muted))", lineHeight: 1.5 };
const body: React.CSSProperties = { fontSize: "0.95rem", color: "var(--text)", lineHeight: 1.55 };

/** Three tiers (legibility pass 1): the front door is not a card but a lead
 *  block with an accent rule; evidence is a plain section under a hairline;
 *  utilities fold under a disclosure row. Cards are for separate objects. */
const TIERS: Record<string, "door" | "evidence" | "action" | "utility"> = {
  overview: "action", needs: "door", filings: "evidence", breaks: "evidence", view: "action", watch: "evidence", record: "utility", work: "utility",
};
export function Block({ id, eyebrowText, title, children, tier }: { id: string; eyebrowText: string; title: string; children: React.ReactNode; tier?: "door" | "evidence" | "action" | "utility" }) {
  const t = tier || TIERS[id] || "action";
  if (t === "door") {
    return (
      <section data-rail-section={id} data-section-label={title} data-tier="door"
               style={{ scrollMarginTop: 96, padding: "4px 0 6px 18px", borderLeft: "3px solid var(--accent)" }}>
        <h3 style={{ ...question, fontSize: "var(--fs-app-lead, 1.15rem)", margin: "0 0 10px" }}>{title}</h3>
        {children}
      </section>
    );
  }
  if (t === "evidence") {
    return (
      <section data-rail-section={id} data-section-label={title} data-tier="evidence"
               style={{ scrollMarginTop: 96, padding: "14px 0 4px", borderTop: "1px solid var(--border-soft)" }}>
        <div style={eyebrow}>{eyebrowText}</div>
        <h3 style={question}>{title}</h3>
        {children}
      </section>
    );
  }
  if (t === "utility") {
    return (
      <details data-rail-section={id} data-section-label={title} data-tier="utility" style={{ ...card, scrollMarginTop: 96, padding: 0 }}>
        <summary style={{ cursor: "pointer", listStyle: "none", padding: "12px 16px", display: "flex", alignItems: "baseline", gap: 10 }}>
          <span aria-hidden style={{ color: "var(--text-2)", fontSize: "0.8rem" }}>▸</span>
          <span style={{ ...question, margin: 0, fontSize: "var(--fs-app-body, 0.95rem)" }}>{title}</span>
          <span style={{ ...eyebrow, marginBottom: 0, marginLeft: "auto" }}>{eyebrowText}</span>
        </summary>
        <div style={{ padding: "0 16px 14px" }}>{children}</div>
      </details>
    );
  }
  return (
    <section data-rail-section={id} data-section-label={title} data-tier="action" style={{ ...card, scrollMarginTop: 96 }}>
      <div style={eyebrow}>{eyebrowText}</div>
      <h3 style={question}>{title}</h3>
      {children}
    </section>
  );
}

// ── 1 · Why now ─────────────────────────────────────────────────────────────
export function OccasionLede({ occasion, holding, capture }: {
  occasion: DriverConsultation["occasion"]; holding?: HoldingSnapshot | null; capture?: ExaminedConvictionRow | null;
}) {
  const parts: string[] = [];
  if (occasion?.headline) parts.push(occasion.headline);
  else parts.push("Nothing pressing on this name. You are browsing, and that is a fine reason to look.");
  if (capture?.revisit_driver_id) {
    parts.push(`Your revisit from ${new Date(capture.created_at).toLocaleDateString()} watches ${humanize(capture.revisit_driver_id)}` +
      (capture.revisit_comparator && capture.revisit_threshold != null ? ` ${capture.revisit_comparator} ${fmtPct(capture.revisit_threshold)}` : "") + ".");
  }
  if (holding && holding.qty != null) {
    const w = holding.weight_pct != null ? `${holding.weight_pct.toFixed(1)}% of portfolio` : null;
    const pnl = holding.unrealized_pnl_pct != null ? `${fmtPct(holding.unrealized_pnl_pct / 100, 0)} on cost` : null;
    parts.push(["Position:", [w, pnl].filter(Boolean).join(", ")].join(" ") + ".");
  }
  // 2026-09-12: the occasion is context, not the read. It used to open the
  // page as its own card titled "Why now?", above the sentence the design
  // made the front door; now it is one quiet line above that block.
  return (
    <p data-testid="occasion-strip" data-rail-section="overview" data-section-label="Overview"
       style={{ margin: 0, fontSize: "var(--fs-app-small, 0.85rem)", color: "var(--text-2)", lineHeight: 1.5 }}>
      <span style={{ ...muted, textTransform: "uppercase", letterSpacing: "0.05em", fontSize: "var(--fs-app-eyebrow, 0.7rem)", fontWeight: 700, marginRight: 8 }}>Occasion</span>
      {" "}{parts.join(" ")}
    </p>
  );
}

function dateShort(raw?: string | null): string | null {
  if (!raw) return null;
  try {
    return new Date(raw).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
  } catch {
    return raw;
  }
}

export function ReadProofStrip({ c, history }: { c: DriverConsultation; history?: BarHistory | null }) {
  const gate = c.audit?.gate;
  const gateStatus = gate?.status || "not run";
  const gateTone =
    gateStatus === "pass" ? "var(--tone-good)"
      : gateStatus === "blocked" ? "var(--tone-bad)"
        : gateStatus === "degraded" ? "var(--tone-warn)"
          : "var(--muted)";
  const checked = dateShort(gate?.checked_at || c.audit?.audited_at);
  const coverage = c.coverage;
  const coverageText = coverage?.n_drivers
    ? `${coverage.n_meeting ?? 0}/${coverage.n_drivers} drivers sourced`
    : "coverage pending";
  const sourceText = coverage?.share_with_4_quarterly != null
    ? `${Math.round(Number(coverage.share_with_4_quarterly) * 100)}% with 4 quarterly prints`
    : coverage?.n_drivers ? "print depth shown in model card" : "source map not loaded";
  const st = c.structure;
  const identity = st?.identity?.ok != null
    ? st.identity.ok
      ? `identity checked${st.identity.years_checked ? ` over ${st.identity.years_checked} FY` : ""}`
      : `identity warning${st.identity.reason ? `: ${st.identity.reason}` : ""}`
    : "identity check pending";
  const ledgerText = history?.ok
    ? history.n_days
      ? `${history.n_days} day read ledger`
      : history.first_read
        ? `ledger since ${dateShort(history.first_read)}`
        : "read ledger active"
    : history?.error ? "ledger unavailable" : "ledger loading";
  const repair = c.audit?.repair?.status || (c.audit?.repair?.changed ? "repaired" : null);
  const tiles = [
    { label: "Integrity gate", value: gateStatus, detail: checked ? `checked ${checked}` : "checked on build", tone: gateTone },
    { label: "Source coverage", value: coverageText, detail: sourceText },
    { label: "Structure", value: st ? `v${st.version} ${st.status}` : "not authored", detail: identity },
    { label: "Ledger", value: ledgerText, detail: repair ? `repair status: ${repair}` : "sealed when the read is built" },
  ];
  return (
    <section data-testid="read-proof-strip" aria-label="Read proof"
             style={{ display: "grid", gap: 8, padding: "2px 0 4px" }}>
      <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
        <div style={{ fontSize: "0.7rem", letterSpacing: "0.06em", textTransform: "uppercase", color: "var(--text-2, var(--muted))", fontWeight: 700 }}>
          Why this read is showable
        </div>
        <a href="/methodology" target="_blank" rel="noopener noreferrer" style={{ fontSize: "0.78rem", color: "var(--accent-text)", fontWeight: 600 }}>
          Methodology →
        </a>
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(165px, 1fr))", gap: 8 }}>
        {tiles.map((tile) => (
          <div key={tile.label}
               style={{ borderTop: `2px solid ${tile.tone || "var(--border-strong, var(--border))"}`, padding: "8px 0 0" }}>
            <div style={{ fontSize: "0.68rem", color: "var(--text-2, var(--muted))", textTransform: "uppercase", letterSpacing: "0.05em", fontWeight: 700, marginBottom: 3 }}>
              {tile.label}
            </div>
            <div style={{ fontSize: "var(--fs-app-small, 0.86rem)", color: tile.tone || "var(--text)", fontWeight: 700, lineHeight: 1.35 }}>{tile.value}</div>
            <div style={{ fontSize: "var(--fs-app-tick, 0.74rem)", color: "var(--text-2, var(--muted))", lineHeight: 1.35 }}>{tile.detail}</div>
          </div>
        ))}
      </div>
    </section>
  );
}

// ── 1b · What changed in the filings ────────────────────────────────────────
/** The material 8-Ks (agreements, commitments, officer changes) the read has
 *  seen. They change no print, so the arithmetic is unchanged; the claims
 *  they make sit in the evidence, tagged to a driver or to none. */
export function FilingsBlock({ c }: { c: DriverConsultation }) {
  const events = (c.events || []).filter((e) => e.headline).slice(0, 3);
  if (events.length === 0) return null;
  const when = (d?: string | null) => { try { return d ? new Date(d + "T00:00:00").toLocaleDateString(undefined, { month: "long", day: "numeric" }) : ""; } catch { return d || ""; } };
  return (
    <Block id="filings" eyebrowText="Filings · what the company filed" title="What changed in the filings?">
      <ul style={{ margin: 0, paddingLeft: 0, listStyle: "none", display: "grid", gap: 10 }}>
        {events.map((e) => {
          const tied = (e.claims || []).filter((k) => k.driver_id);
          const untied = (e.claims || []).filter((k) => !k.driver_id);
          return (
            <li key={e.accession || e.filed} style={{ ...body }}>
              <div>
                <b>{when(e.filed)}</b>{e.items ? <span style={muted}> · 8-K item{e.items.includes(",") ? "s" : ""} {e.items}</span> : null}
                {" — "}{e.headline}
                {e.url ? <> <a href={e.url} target="_blank" rel="noopener noreferrer" style={{ color: "var(--accent)", fontSize: "0.8rem" }}>filing ↗</a></> : null}
              </div>
              {(tied.length > 0 || untied.length > 0) && (
                <ul style={{ margin: "4px 0 0 0", paddingLeft: 16, ...muted }}>
                  {tied.map((k, i) => (
                    <li key={i}>
                      <span style={{ color: k.polarity === "higher" ? "var(--tone-good, #4ade80)" : k.polarity === "lower" ? "var(--tone-bad, #f87171)" : "var(--muted)" }}>
                        {k.polarity === "higher" ? "↑" : k.polarity === "lower" ? "↓" : "·"}
                      </span>{" "}{k.driver_label || humanize(k.driver_id || "")}: {k.title}
                    </li>
                  ))}
                  {untied.length > 0 && (
                    <li>· Not tied to a driver: {untied.map((k) => k.title).join("; ")}.</li>
                  )}
                </ul>
              )}
            </li>
          );
        })}
      </ul>
      <p style={{ ...muted, marginTop: 8 }}>A filing changes no print, so the numbers above are unchanged; what it says is in the evidence, tagged to the driver it bears on or to none.</p>
    </Block>
  );
}

// ── 2 · What the price needs to be true ─────────────────────────────────────
type Row = { id: string; row: DriverRow; span: number };

function orderedRows(drivers: Record<string, DriverRow>, sens: DriverSensitivity[]): Row[] {
  const span = new Map(sens.map((s) => [s.driver_id, s.span_pct ?? 0]));
  return Object.entries(drivers)
    .map(([id, row]) => ({ id, row, span: span.get(id) ?? 0 }))
    .sort((a, b) => b.span - a.span || a.id.localeCompare(b.id));
}

/** The "You" box. A controlled input that re-formats the stored number on
 *  every keystroke cannot be typed into: "1" then "2" rendered "1.0" then
 *  "1.02", which rounded back to "1.0", and a leading minus parsed to nothing
 *  and emptied the box. The text you type is kept as a draft; the number is
 *  parsed from it as you go and the draft is normalised only when you leave
 *  the box. */
export function DriverTable({ c, userValues, onUserValue, editable, reprice, repricing, onReprice, onReset, bare }: {
  c: DriverConsultation; userValues: Record<string, number>; onUserValue: (id: string, v: number | null) => void; editable: boolean;
  /** Optional: the reprice action lives under the table too, where the values are typed. */
  reprice?: DriverReprice | null; repricing?: boolean; onReprice?: () => void; onReset?: () => void;
  /** 2026-09-12: the table also sits inside the What-the-price-needs block, as its
   *  line-by-line numbers, in place of the old ruler table. `bare` drops the
   *  block wrapper, its title and the common-delta sentence (the block above
   *  already says it) and keeps the table, the reprice row and the footnote. */
  bare?: boolean;
}) {
  const nSet = Object.keys(userValues).length;
  const rows = useMemo(() => orderedRows(c.drivers || {}, c.sensitivities || []), [c.drivers, c.sensitivities]);
  const maxSpan = Math.max(0.0001, ...rows.map((r) => r.span));
  const cg = c.price?.needs_common_growth_delta;
  const st = c.structure;
  const status = st?.status === "fallback"
    ? "No authored structure yet: this is revenue growth × operating margin, today's model, per segment where the filings split it."
    : st?.status === "draft" ? "Unreviewed structure: authored by the model, admitted by the identity check, not yet reviewed by a person."
    : null;
  // Not a wrapper component: a component type made inside render remounts the
  // table (and the You field being typed in) on every keystroke.
  const inner = (
    <>
      {!bare && cg && (
        <p style={{ ...body, marginBottom: 10 }}>
          {cg.value != null
            ? c.price?.extreme
              ? <>A common-growth solve reaches <b>{fmtPct(cg.value)}</b> a year, but it sits outside the model&apos;s defensible range and is shown only as a stress test.</>
              : <>For today&apos;s price to be right, every priced growth driver has to run <b>{fmtPct(cg.value)}</b> a year against its own trend, all years.</>
            : <>{cg.basis || "The price could not be reached by growth alone."}</>}
          {" "}<span style={muted}>Spot {fmtUsd(c.price?.spot)} · at trend {c.price?.extreme ? "outside the model's range" : fmtUsd(c.price?.at_trend)}.</span>
        </p>
      )}
      {c.price?.extreme && (
        <p style={{ ...muted, marginBottom: 10 }}>{c.price.extreme.note}.</p>
      )}
      {status && <p style={{ ...muted, marginBottom: 10 }}>{status}</p>}
      <div style={{ overflowX: "auto" }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: bare ? "var(--fs-app-small, 0.85rem)" : "0.82rem", fontVariantNumeric: "tabular-nums" }}>
          <thead>
            <tr style={{ color: "var(--muted)", textAlign: "left" }}>
              <th style={{ padding: "6px 6px" }} aria-label="sensitivity" />
              <th style={{ padding: "6px 6px" }}>Driver</th>
              <th style={{ padding: "6px 6px", textAlign: "right" }}>Last printed</th>
              <th style={{ padding: "6px 6px", textAlign: "right" }}>Trend</th>
              <th style={{ padding: "6px 6px", textAlign: "right", color: "var(--accent, #1A8FD4)" }}>{c.price?.extreme ? "Stress level" : "Price needs"}</th>
              <th style={{ padding: "6px 6px" }}>Evidence</th>
              <th style={{ padding: "6px 6px", color: "var(--tone-info, #a78bfa)" }}>You</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ id, row, span }) => {
              const t0 = row.trend?.path?.[0] ?? null;
              const pi = row.price_implied;
              const admission = row.analysis_admission;
              const blocked = !!admission?.status && admission.status !== "admitted";
              const unpriceable = !!row.trend?.unpriceable || blocked;
              const piValue = blocked ? null : pi?.value;
              const reportedTitle = row.reported?.basis || "";
              return (
                <tr key={id} style={{ borderTop: "1px solid var(--border-soft, rgba(255,255,255,0.06))", opacity: unpriceable ? 0.6 : 1 }}>
                  <td style={{ padding: "7px 6px", width: 64 }} title={`price moves ${fmtPct(span, 0)} for a 1σ shock`}>
                    <span style={{ display: "inline-block", height: 7, borderRadius: 2, width: Math.max(2, Math.round(56 * span / maxSpan)),
                                   background: "var(--border-strong, rgba(255,255,255,0.28))" }} />
                  </td>
                  <td style={{ padding: "7px 6px", color: "var(--text)" }} title={row.trend?.basis || ""}>
                    {row.label || humanize(id)}
                    {row.carrier && <span style={{ ...muted, marginLeft: 6 }}> segment</span>}
                  </td>
                  <td style={{ padding: "7px 6px", textAlign: "right" }} title={reportedTitle}>
                    {fmtLevel(row.reported?.value, row.unit)}
                    {row.reported?.n_observations ? <span style={{ ...muted, marginLeft: 4 }}>({row.reported.n_observations})</span> : null}
                    {(() => { const pe = (row.reported as { period_end?: string } | undefined)?.period_end; return pe ? <span style={{ ...muted, display: "block", fontSize: "0.72rem" }}>{monthYear(pe)}</span> : null; })()}
                  </td>
                  <td style={{ padding: "7px 6px", textAlign: "right" }} title={row.trend?.basis || ""}>
                    {unpriceable ? <span style={muted}>unpriceable until observed</span> : fmtLevel(t0, row.unit)}
                  </td>
                  <td style={{ padding: "7px 6px", textAlign: "right", color: "var(--accent, #1A8FD4)", fontWeight: 600 }}
                      title={blocked ? admissionStatusTitle(admission?.status) : pi?.basis || ""}>
                    {piValue != null
                      ? fmtLevel(piValue, row.unit)
                      : <span style={{ ...muted, fontWeight: 400 }}>{blocked ? admissionStatusLabel(admission?.status) : shortBasis(pi?.basis)}</span>}
                  </td>
                  <td style={{ padding: "7px 6px" }} title={row.evidence_implied?.basis || ""}>
                    <EvidenceLean ev={row.evidence_implied} />
                  </td>
                  <td style={{ padding: "4px 6px" }}>
                    {editable && !unpriceable ? (
                      <YouInput id={id} label={row.label || id} unit={row.unit} t0={t0} value={userValues[id]} onValue={onUserValue}
                                onEnter={onReprice && nSet > 0 ? onReprice : undefined} />
                    ) : <span style={muted}>—</span>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {editable && onReprice && (
        <div role="group" aria-label="reprice with your values"
             style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", marginTop: 10, padding: "8px 10px", borderRadius: 8,
                      border: `1px solid ${nSet ? "var(--accent-border, var(--accent))" : "var(--border)"}`, background: nSet ? "var(--accent-bg, transparent)" : "transparent" }}>
          {nSet === 0 ? (
            <span style={muted}>Type your own rate in the <b>You</b> column (the trend is the placeholder), then reprice. The rest stay at trend.</span>
          ) : (
            <>
              <button type="button" onClick={onReprice} disabled={!!repricing}
                      style={{ padding: "6px 12px", borderRadius: 7, border: "1px solid var(--accent-border, var(--accent))",
                               background: "var(--accent)", color: "#fff", fontSize: "0.82rem", fontWeight: 600 }}>
                {repricing ? "Repricing…" : `Reprice with your ${nSet === 1 ? "value" : `${nSet} values`} →`}
              </button>
              {onReset && (
                <button type="button" onClick={onReset} disabled={!!repricing}
                        style={{ padding: "6px 10px", borderRadius: 7, border: "1px solid var(--border)", background: "transparent", color: "var(--text-2, var(--text))", fontSize: "0.82rem" }}>
                  Clear
                </button>
              )}
              {reprice?.ok && reprice.price != null ? (
                <span style={body}>
                  Your values reprice to <b>{fmtUsd(reprice.price)}</b>, {fmtPct(reprice.vs_spot, 0)} vs today
                  {reprice.stance ? <> · derived stance <b>{reprice.stance}</b></> : null}.
                  {" "}<a href="#" onClick={(e) => { e.preventDefault(); document.querySelector('[data-rail-section="view"]')?.scrollIntoView({ behavior: "smooth", block: "start" }); }}
                          style={{ color: "var(--accent)" }}>Record what you believe ↓</a>
                </span>
              ) : reprice && !reprice.ok ? (
                <span style={muted}>{reprice.reason || "Could not reprice."}</span>
              ) : (
                <span style={muted}>{nSet === 1 ? "One driver" : `${nSet} drivers`} set; the others stay at trend. Enter also reprices.</span>
              )}
            </>
          )}
        </div>
      )}
      <p style={{ ...muted, marginTop: 8 }}>
        {c.price?.extreme ? "Stress levels" : "Price needs"}: each driver solved alone with the others at trend; {c.price?.extreme ? "these are model diagnostics, not requirements or forecasts" : "a small line that cannot move the model to today's price on its own says so"}. Bars: how far the price moves for a shock of the driver&apos;s own history.
        {c.price?.terminal?.effective ? ` Terminal ${c.price.terminal.effective.toFixed(1)}× EBITDA (sector multiple × the committed scale).` : ""}
      </p>
    </>
  );
  return bare
    ? <div data-testid="driver-table-inline">{inner}</div>
    : <Block id="needs" eyebrowText="Driver table · sorted by sensitivity" title="What does the price need to be true?">{inner}</Block>;
}

function monthYear(iso: string): string {
  const d = new Date(iso + (iso.length === 10 ? "T00:00:00" : ""));
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString("en-US", { month: "short", year: "numeric" });
}

function shortBasis(b?: string | null): string {
  if (!b) return "—";
  if (b.startsWith("no value")) return "can't reach it alone";
  if (b.startsWith("the price does not respond")) return "no response";
  if (b.startsWith("unpriceable")) return "unpriceable";
  return b.slice(0, 24);
}

function admissionStatusLabel(status?: string | null): string {
  if (status === "base_line_unobserved") return "needs mapping";
  if (status === "no_company_print" || status === "unobserved") return "unobserved";
  return "—";
}

function admissionStatusTitle(status?: string | null): string {
  if (status === "base_line_unobserved") return "blocked until the underlying reported line is mapped";
  if (status === "no_company_print") return "blocked until a company print is on file";
  if (status === "unobserved") return "blocked until observed";
  return "this line is not admitted as a standalone price solve";
}

function supportedEvidenceLean(ev?: { lean?: string | null; for?: number; against?: number; claims?: Array<{ broadcast?: boolean }> } | null): string | null {
  if (!ev?.lean || ev.lean === "mixed") return null;
  const taggedClaims = ev.claims?.filter((claim) => !claim.broadcast).length;
  const total = taggedClaims ?? ((ev.for || 0) + (ev.against || 0));
  if (total < 2 || (ev.for || 0) === (ev.against || 0)) return null;
  return ev.lean;
}

/** The evidence column: a lean word with its count, never a number the reader could mistake for a magnitude. */
function EvidenceLean({ ev }: { ev?: DriverRow["evidence_implied"] | null }) {
  const lean = supportedEvidenceLean(ev);
  if (!lean) {
    const count = (ev?.for || 0) + (ev?.against || 0);
    return <span style={muted}>{ev?.pending ? "claims not yet tagged" : count ? "not enough evidence to lean" : "no claims"}</span>;
  }
  const arrow = lean === "higher" ? "↑" : lean === "lower" ? "↓" : "·";
  const f = ev?.for || 0, a = ev?.against || 0;
  // The counts are drawn as a for/against bar (the same form as the landing's
  // driver table) and kept in words beside it; still never a magnitude.
  return (
    <EvidenceBar lean={lean} claimsFor={f} claimsAgainst={a}>
      {arrow} {lean}{f + a ? <span style={{ ...muted, marginLeft: 4 }}>{f} for{a ? `, ${a} against` : ""}</span> : null}
    </EvidenceBar>
  );
}

/** The claims behind one driver, for the fragile block. */
function ClaimsBehind({ c, driverId }: { c: DriverConsultation; driverId: string }) {
  const e = c.evidence?.[driverId];
  const claims = (e?.claims || [])
    .filter((k) => !k.broadcast)
    .sort((a, b) => Number(claimIsEcosystem(a)) - Number(claimIsEcosystem(b)))
    .slice(0, 3);
  if (!e || claims.length === 0) return null;
  return (
    <ul style={{ margin: "4px 0 0 0", paddingLeft: 16, ...muted }}>
      {claims.map((k) => (
        <li key={k.claim_id} style={{ marginBottom: 2 }}>
          <span style={{ color: k.polarity === "higher" ? "var(--tone-good, #4ade80)" : k.polarity === "lower" ? "var(--tone-bad, #f87171)" : "var(--muted)" }}>
            {k.polarity === "higher" ? "↑" : k.polarity === "lower" ? "↓" : "·"}
          </span>{" "}
          {claimIsEcosystem(k) ? "Ecosystem signal: " : ""}{k.text}
          {k.source ? <span style={{ opacity: 0.7 }}> · {claimSourceLabel(k.source)}{k.tier ? ` · tier ${k.tier}` : ""}</span> : null}
        </li>
      ))}
    </ul>
  );
}

function claimIsEcosystem(k: { source?: string | null }): boolean {
  return (k.source || "") === "cross_entity";
}

function claimSourceLabel(source?: string | null): string {
  if (!source) return "";
  if (source === "cross_entity") return "counterparty/ecosystem";
  return source.replace(/_/g, " ");
}

// ── 3 · Where it breaks ─────────────────────────────────────────────────────
/** The case refers to drivers by id; the reader sees the label. */
function labelIds(text: string | null | undefined, c: DriverConsultation): string {
  if (!text) return "";
  const ids = Object.keys(c.drivers || {}).sort((a, b) => b.length - a.length);
  let out = text;
  for (const id of ids) {
    const label = c.drivers?.[id]?.label || humanize(id);
    const proseLabel = /[A-Z]{2,}|\d/.test(label) ? label : label.toLowerCase();
    out = out.replace(new RegExp(`\\b${id}\\b`, "g"), proseLabel);
  }
  return out;
}

function DriverChips({ ids, c }: { ids?: string[]; c: DriverConsultation }) {
  if (!ids || ids.length === 0) return null;
  return (
    <span style={{ display: "inline-flex", gap: 4, flexWrap: "wrap", verticalAlign: "middle" }}>
      {ids.map((id) => (
        <span key={id} style={{ ...muted, fontSize: "0.7rem", padding: "1px 6px", borderRadius: 999, border: "1px solid var(--border-soft, rgba(255,255,255,0.1))" }}>
          {c.drivers?.[id]?.label || humanize(id)}
        </span>
      ))}
    </span>
  );
}

function caseDriverId(c: DriverConsultation, ids?: string[]): string | null {
  const explicit = (ids || []).find((id) => id && c.drivers?.[id]);
  if (explicit) return explicit;
  const sentence = c.expectations?.sentence?.parts?.driver_id;
  if (sentence && c.drivers?.[sentence]) return sentence;
  const ranked = Object.entries(c.drivers || {})
    .filter(([id]) => !id.startsWith("__"))
    .sort(([a], [b]) => {
      const sa = (c.sensitivities || []).find((s) => s.driver_id === a)?.span_pct ?? 0;
      const sb = (c.sensitivities || []).find((s) => s.driver_id === b)?.span_pct ?? 0;
      return sb - sa;
    });
  return ranked[0]?.[0] ?? null;
}

function CaseMathAnchor({ c, ids, side }: { c: DriverConsultation; ids?: string[]; side: "bear" | "bull" }) {
  const id = caseDriverId(c, ids);
  const row = id ? c.drivers?.[id] : null;
  if (!id || !row) return null;
  const blocked = !!row.analysis_admission?.status && row.analysis_admission.status !== "admitted";
  const need = blocked ? null : row.price_implied?.value;
  const trend = row.trend?.path?.[0];
  const last = row.reported?.value;
  const ev = row.evidence_implied;
  const lean = supportedEvidenceLean(ev);
  const evidence = lean
    ? `Evidence leans ${lean} (${ev?.for || 0} for${ev?.against ? `, ${ev.against} against` : ""}).`
    : ev?.pending ? "Evidence tagging is still pending." : "Evidence is not yet strong enough to lean either way.";
  const label = row.label || humanize(id);
  const premise = side === "bear" ? "Bear has to explain" : "Bull has to prove";
  const bar = need != null
    ? `${c.price?.extreme ? "single-driver stress reaches" : "price needs"} ${fmtLevel(need, row.unit)}`
    : blocked ? "this line is not admitted until the reported line is mapped" : "this line cannot reach today's price alone";
  return (
    <p style={{ ...muted, margin: "8px 0 0", lineHeight: 1.45 }}>
      <b style={{ color: "var(--text)" }}>{premise} {label}.</b>{" "}
      {bar}; trend {fmtLevel(trend, row.unit)}; last print {fmtLevel(last, row.unit)}. {evidence}
    </p>
  );
}

export function FragileAssumptions({ c }: { c: DriverConsultation }) {
  const fr = c.fragile || [];
  const cs = c.case;
  const v2 = cs?.version === 2;
  return (
    <Block id="breaks" eyebrowText="The case · the engine prints every number" title="Where does it break?">
      {fr.length === 0 && <p style={muted}>No priced driver sits far from its trend, or nothing could be priced yet.</p>}
      {v2 && cs?.story && <p style={{ ...body, marginBottom: 10 }}>{labelIds(cs.story, c)}</p>}
      {fr.map((f) => {
        const mech = v2 ? (cs?.fragile || []).find((x) => x.driver_id === f.driver_id) : null;
        return (
          <div key={f.driver_id} style={{ marginBottom: 10 }}>
            <div style={{ ...body, fontWeight: 600 }}>{f.label || humanize(f.driver_id)}</div>
            <div style={body}>
              {c.price?.extreme ? "The single-driver stress level is" : "The price needs"} <b>{fmtPct(f.price_implied)}</b> where the trend runs {fmtPct(f.trend)}
              {f.reported != null ? ` and the last print was ${fmtPct(f.reported)}` : ""}.
              {" "}<span style={muted}>Price moves {fmtPct(f.span_pct, 0)} for a shock of its own history{f.n_observations ? ` · ${f.n_observations} observations` : ""}.</span>
              {supportedEvidenceLean(c.evidence?.[f.driver_id]) && (
                <span style={muted}> The filings and calls lean <b>{supportedEvidenceLean(c.evidence?.[f.driver_id])}</b> on it ({c.evidence?.[f.driver_id]?.basis}).</span>
              )}
            </div>
            {mech?.mechanism && <p style={{ ...body, marginTop: 4 }}>{labelIds(mech.mechanism, c)}{mech.what_the_claims_say ? ` ${labelIds(mech.what_the_claims_say, c)}` : ""}</p>}
            <ClaimsBehind c={c} driverId={f.driver_id} />
          </div>
        );
      })}
      {!v2 && cs?.story && <p style={{ ...body, marginTop: 8 }}>{cs.story}</p>}
      {v2 ? (
        (cs?.bear_weighting || cs?.bull_weighting) && (
          <div className="caseColumns" data-testid="case-weighting-columns" style={{ display: "grid", gap: 16, marginTop: 10 }}>
            {cs.bear_weighting && (
              <CaseColumn head="Bear case" text={labelIds(cs.bear_weighting, c)} tone="var(--tone-bad)">
                <CaseMathAnchor c={c} ids={cs.bear_drivers} side="bear" />
                <DriverChips ids={cs.bear_drivers} c={c} />
              </CaseColumn>
            )}
            {cs.bull_weighting && (
              <CaseColumn head="Bull case" text={labelIds(cs.bull_weighting, c)} tone="var(--tone-good)">
                <CaseMathAnchor c={c} ids={cs.bull_drivers} side="bull" />
                <DriverChips ids={cs.bull_drivers} c={c} />
              </CaseColumn>
            )}
          </div>
        )
      ) : (
        (cs?.bear_mechanism || cs?.bull_mechanism) && (
          <div className="caseColumns" style={{ display: "grid", gap: 16, marginTop: 10 }}>
            {cs.bear_mechanism && <CaseColumn head="Bear case" text={cs.bear_mechanism} tone="var(--tone-bad)" />}
            {cs.bull_mechanism && <CaseColumn head="Bull case" text={cs.bull_mechanism} tone="var(--tone-good)" />}
          </div>
        )
      )}
      {v2 && (!cs?.bear_weighting || !cs?.bull_weighting) && (
        <p style={{ ...muted, marginTop: 10 }}>There is not enough distinct evidence to support separate bear and bull cases yet.</p>
      )}
      {v2 && cs?.variant_perception && <p style={{ ...body, marginTop: 8 }}><b>What the price believes.</b> {labelIds(cs.variant_perception, c)}</p>}
      {!v2 && cs?.street_where_we_differ && <p style={{ ...muted, marginTop: 6 }}>Where we differ from the street: {cs.street_where_we_differ}</p>}
      {cs && (
        <p style={{ ...muted, marginTop: 8, fontSize: "0.72rem" }}>
          {v2 ? "The case reads the driver table; every number above is the engine's." : "Case v1: written from the price-implied path, not yet from the driver table."}
        </p>
      )}
    </Block>
  );
}

/** One side of the case: a lead sentence in the primary ink, the rest in body. */
function CaseColumn({ head, text, tone, children }: { head: string; text: string; tone: string; children?: React.ReactNode }) {
  const m = /^(.+?[.!?])(\s+[\s\S]*)?$/.exec(text.trim());
  const lead = m ? m[1] : text, rest = m && m[2] ? m[2].trim() : "";
  const id = head.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
  return (
    <div className="caseColumn" data-testid={`case-column-${id}`} role="group" aria-label={head} style={{ borderTop: `2px solid ${tone}`, paddingTop: 8 }}>
      <div style={{ ...eyebrow, color: tone }}>{head}</div>
      <p style={{ ...body, fontWeight: 600, margin: "0 0 6px" }}>{lead}</p>
      {rest && <p style={{ ...body, margin: 0 }}>{rest}</p>}
      {children && <div style={{ marginTop: 8 }}>{children}</div>}
    </div>
  );
}

// ── 4 · What do you believe ─────────────────────────────────────────────────
export function YourViewEditor({ c, holding, userValues, reprice, repricing, onReprice, onCapture, capturing, captured }: {
  c: DriverConsultation; holding?: HoldingSnapshot | null; userValues: Record<string, number>;
  reprice: DriverReprice | null; repricing: boolean; onReprice: () => void;
  onCapture: (p: { stance: string; reason: string; revisit_driver_id: string | null; comparator: string; threshold: number | null; relative_to_bar: boolean }) => void;
  capturing: boolean; captured: boolean;
}) {
  const [reason, setReason] = useState("");
  const [override, setOverride] = useState<string | null>(null);
  // What the Price Needs: the default revisit is the next print on the driver
  // the price rests on, measured against the bar on the day it prints. A
  // fixed number is the other mode; it is the old behaviour, kept.
  const barDriver = c.expectations?.sentence?.parts?.driver_id || "";
  const [mode, setMode] = useState<"bar" | "fixed" | "none">(barDriver ? "bar" : "none");
  const [revisitDriver, setRevisitDriver] = useState<string>("");
  const [comparator, setComparator] = useState<string>("<");
  const [threshold, setThreshold] = useState<string>("");
  const derived = reprice?.stance ?? null;
  const stance = override ?? derived;
  const priceable = Object.entries(c.drivers || {}).filter(([, r]) => !r.trend?.unpriceable && (r.unit || "pct") === "pct");
  const n = Object.keys(userValues).length;
  const actionVerb = holding && holding.qty != null ? "hold" : "watch";
  return (
    <Block id="view" eyebrowText="Capture · you author it, the engine reprices" title="What do you believe?">
      <p style={muted}>Set the drivers you have a view on in the You column above. The rest stay at trend.</p>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", margin: "8px 0" }}>
        <button type="button" onClick={onReprice} disabled={n === 0 || repricing}
                style={{ padding: "6px 12px", borderRadius: 7, border: "1px solid var(--accent-border, var(--accent))",
                         background: "var(--accent-bg, transparent)", color: "var(--accent)", fontSize: "0.82rem", fontWeight: 600 }}>
          {repricing ? "Repricing…" : n === 0 ? "Set a driver to reprice" : `Reprice on ${n} ${n === 1 ? "driver" : "drivers"}`}
        </button>
        {reprice?.ok && reprice.price != null && (
          <span style={body}>
            Your values reprice to <b>{fmtUsd(reprice.price)}</b>, {fmtPct(reprice.vs_spot, 0)} vs today.
            {" "}<span style={muted}>Derived stance: <b style={{ color: "var(--text)" }}>{derived}</b> ({reprice.stance_basis}).</span>
          </span>
        )}
        {reprice && !reprice.ok && <span style={muted}>{reprice.reason || "Could not reprice."}</span>}
      </div>
      {reprice?.ignored && Object.keys(reprice.ignored).length > 0 && (
        <p style={muted}>Not applied: {Object.entries(reprice.ignored).map(([k, v]) => `${humanize(k)} (${v})`).join("; ")}.</p>
      )}
      <div style={{ display: "grid", gap: 8, marginTop: 6 }}>
        <label style={muted}>
          Stance{" "}
          <select value={stance ?? ""} onChange={(e) => setOverride(e.target.value || null)} aria-label="stance"
                  style={{ marginLeft: 6, padding: "3px 6px", borderRadius: 6, background: "var(--input-bg, var(--card2))", color: "var(--text)", border: "1px solid var(--border)" }}>
            <option value="">{derived ? `derived: ${derived}` : "reprice first"}</option>
            <option value="hold">hold</option><option value="add">add</option><option value="trim">trim</option><option value="exit">exit</option>
          </select>
          {override && override !== derived && <span style={{ marginLeft: 6 }}>overriding the derived stance — say why below</span>}
        </label>
        <label style={muted}>
          Because →
          <textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={2} aria-label="because"
                    placeholder={`why you ${actionVerb} it — the drivers you moved are recorded with this`}
                    style={{ display: "block", width: "100%", marginTop: 4, padding: "6px 8px", borderRadius: 7, fontSize: "0.85rem",
                             background: "var(--input-bg, var(--card2))", color: "var(--text)", border: "1px solid var(--border)" }} />
        </label>
        {barDriver && (
          <div style={{ ...muted, display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }} role="radiogroup" aria-label="revisit kind">
            Revisit
            <label style={{ display: "inline-flex", gap: 4, alignItems: "center" }}>
              <input type="radio" name="revisit-kind" checked={mode === "bar"} onChange={() => setMode("bar")} />
              the next {c.drivers?.[barDriver]?.label || humanize(barDriver)} print, against what the price needs that day
            </label>
            <label style={{ display: "inline-flex", gap: 4, alignItems: "center" }}>
              <input type="radio" name="revisit-kind" checked={mode === "fixed"} onChange={() => setMode("fixed")} />
              a fixed number
            </label>
            <label style={{ display: "inline-flex", gap: 4, alignItems: "center" }}>
              <input type="radio" name="revisit-kind" checked={mode === "none"} onChange={() => setMode("none")} />
              none
            </label>
          </div>
        )}
        <div style={{ ...muted, display: mode === "fixed" || !barDriver ? "flex" : "none", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
          Revisit when
          <select value={revisitDriver} onChange={(e) => setRevisitDriver(e.target.value)} aria-label="revisit driver"
                  style={{ padding: "3px 6px", borderRadius: 6, background: "var(--input-bg, var(--card2))", color: "var(--text)", border: "1px solid var(--border)" }}>
            <option value="">(no condition)</option>
            {priceable.map(([id, r]) => <option key={id} value={id}>{r.label || humanize(id)}</option>)}
          </select>
          <select value={comparator} onChange={(e) => setComparator(e.target.value)} aria-label="comparator"
                  style={{ padding: "3px 6px", borderRadius: 6, background: "var(--input-bg, var(--card2))", color: "var(--text)", border: "1px solid var(--border)" }}>
            <option value="<">&lt;</option><option value="<=">≤</option><option value=">">&gt;</option><option value=">=">≥</option>
          </select>
          <input value={threshold} onChange={(e) => setThreshold(e.target.value)} placeholder="e.g. 30" inputMode="decimal" aria-label="threshold percent"
                 style={{ width: 64, padding: "3px 6px", borderRadius: 6, background: "var(--input-bg, var(--card2))", color: "var(--text)", border: "1px solid var(--border)" }} />
          % at next print
        </div>
        {holding && holding.qty != null && stance === "trim" && (
          <p style={muted}>Trimming is a portfolio act: the cost to reduce and the tax lots appear in Portfolio → Holdings once you keep this view.</p>
        )}
        <div>
          <button type="button" disabled={capturing || !stance || reason.trim().length < 3}
                  onClick={() => onCapture(mode === "bar" && barDriver
                    ? { stance: stance!, reason: reason.trim(), revisit_driver_id: barDriver, comparator: "<", threshold: 0, relative_to_bar: true }
                    : mode === "none" && barDriver
                      ? { stance: stance!, reason: reason.trim(), revisit_driver_id: null, comparator, threshold: null, relative_to_bar: false }
                      : { stance: stance!, reason: reason.trim(), revisit_driver_id: revisitDriver || null,
                          comparator, threshold: threshold.trim() === "" ? null : Number(threshold) / 100, relative_to_bar: false })}
                  style={{ padding: "7px 14px", borderRadius: 7, border: "none", background: "var(--accent, #1A8FD4)", color: "#fff",
                           fontSize: "0.85rem", fontWeight: 700, opacity: (capturing || !stance || reason.trim().length < 3) ? 0.5 : 1 }}>
            {capturing ? "Keeping…" : captured ? "Kept ✓" : "Keep this view"}
          </button>
          {!stance && <span style={{ ...muted, marginLeft: 8 }}> reprice, or pick a stance, then say why</span>}
        </div>
      </div>
    </Block>
  );
}

// ── 5 · What will tell us ───────────────────────────────────────────────────
export function WatchPanel({ c, capture }: { c: DriverConsultation; capture?: ExaminedConvictionRow | null }) {
  const printed = Object.entries(c.drivers || {}).filter(([, r]) => (r.reported?.n_observations || 0) > 0).map(([id, r]) => r.label || humanize(id));
  return (
    <Block id="watch" eyebrowText="Watch" title="What will tell us?">
      <p style={{ ...body, marginBottom: 12 }}>
        {printed.length ? <>The next print updates {printed.slice(0, 4).join(", ")}{printed.length > 4 ? ` and ${printed.length - 4} more` : ""}.</> : <>No driver on this name has printed yet.</>}
      </p>
      <div style={{ borderLeft: "2px solid var(--accent)", paddingLeft: 12, marginBottom: 16 }}>
        <div style={eyebrow}>Your decision trigger</div>
        <p style={{ ...body, margin: 0 }}>
        {capture?.revisit_driver_id
          ? <>Your condition watches <b>{humanize(capture.revisit_driver_id)}</b>{capture.revisit_relative_to_bar ? " against what the price needs on the day it prints" : capture.revisit_comparator && capture.revisit_threshold != null ? ` ${capture.revisit_comparator} ${fmtPct(capture.revisit_threshold)}` : ""}. When it prints, this appears on Today. Nothing else happens.</>
          : <>You have no revisit condition on this name. Set one above and it appears on Today when it prints.</>}
        </p>
      </div>
      {(c.watches || []).length > 0 && (
        <div style={{ marginTop: 4 }}>
          <div style={eyebrow}>Research monitors</div>
          <p style={{ ...muted, margin: "0 0 8px" }}>These operating signals add context. They do not replace or restate your decision trigger.</p>
        </div>
      )}
      {(c.watches || []).map((w) => (
        <div key={w.id ?? w.label} style={{ marginTop: 12, padding: "10px 12px", borderRadius: 8, border: "1px solid var(--border)", background: "var(--card2, transparent)" }}>
          <div style={{ ...body, marginBottom: 6 }}>
            <b>{w.label}</b> <span style={muted}>on {c.drivers?.[w.driver_id]?.label || humanize(w.driver_id)} · {w.summary}</span>
          </div>
          <ul style={{ margin: 0, paddingLeft: 18, ...muted }}>
            {(w.conditions || []).map((k) => {
              const currentBar = c.drivers?.[w.driver_id]?.price_implied?.value;
              const savedThreshold = extractPercentThreshold(k.detail) ?? extractPercentThreshold(k.note);
              const freshness = compareThresholdFreshness({ saved: savedThreshold, current: currentBar });
              const stale = freshness.status === "stale";
              const tone = stale ? "var(--tone-warn)" : k.fired ? "var(--tone-bad, #f87171)" : k.fired === false ? "var(--tone-good, #4ade80)" : "var(--muted)";
              const mark = stale ? "!" : k.fired ? "●" : k.fired === false ? "○" : "·";
              const status = stale ? "refresh needed" : k.fired ? "fired" : k.fired === false ? "holding" : (k.status || "no print");
              return (
                <li key={k.id} style={{ marginBottom: 3 }}>
                  <span style={{ color: tone }}>{mark}</span> {k.note}
                  <span style={{ opacity: 0.85 }}> — {status}{k.detail ? `: ${k.detail}` : ""}</span>
                  {k.last_print?.period ? <span style={{ opacity: 0.7 }}> · last print {k.last_print.period}{k.last_print.value != null && k.kind === "series" ? ` (${k.last_print.value})` : ""}</span> : null}
                  {k.source_url ? <> <a href={k.source_url} target="_blank" rel="noopener noreferrer" style={{ color: "var(--accent)" }}>source ↗</a></> : null}
                  {stale && (
                    <div style={{ marginTop: 3, color: "var(--tone-warn)", fontWeight: 650 }}>
                      This monitor uses {formatInsightPercent(freshness.saved, 1)}; the current read uses {formatInsightPercent(freshness.current, 1)}. Refresh it before relying on the status.
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
          <p style={{ ...muted, marginTop: 6 }}>A watch changes no number. It is the condition under which the trend would break; the print that answers it is dated and has a source.</p>
        </div>
      ))}
      {c.case?.version === 2 && (c.case.watch || []).length > 0 && (
        <div style={{ marginTop: 16 }}>
          <div style={eyebrow}>Case observables</div>
          <ul style={{ ...body, margin: "8px 0 0 0", paddingLeft: 18 }}>
            {c.case.watch!.map((w) => (
              <li key={w.driver_id} style={{ marginBottom: 4 }}>
                <b>{c.drivers?.[w.driver_id]?.label || humanize(w.driver_id)}:</b> {labelIds(w.observable, c)}{w.why ? <span style={muted}> — {labelIds(w.why, c)}</span> : null}
              </li>
            ))}
          </ul>
        </div>
      )}
    </Block>
  );
}

// ── 6 · Your record on this name ────────────────────────────────────────────
export function RecordOnThisName({ c, symbol }: { c: DriverConsultation; symbol: string }) {
  const rec = c.record || [];
  return (
    <Block id="record" eyebrowText="Decision record" title={`Your record on ${symbol}`}>
      {rec.length === 0 && <p style={muted}>No captured view on this name yet. The first one starts the record.</p>}
      {rec.map((r) => (
        <div key={String(r.conviction_id)} style={{ marginBottom: 10 }}>
          <div style={body}>
            <b>{new Date(r.recorded_at).toLocaleDateString()}</b> · {r.stance_action}{r.repriced_value != null ? `, repriced ${fmtUsd(r.repriced_value)}` : ""}
            {r.resolved_outcome ? ` · ${r.resolved_outcome.replace(/_/g, " ")}` : ""} — “{r.reason}”
          </div>
          {r.drivers.length > 0 && (
            <ul style={{ ...muted, margin: "4px 0 0 16px", padding: 0 }}>
              {r.drivers.map((d) => (
                <li key={d.driver_id}>
                  {humanize(d.driver_id)}: you set {fmtPct(d.authored)}{d.printed != null ? `, printed ${fmtPct(d.printed)} (${d.printed_at})` : ", nothing printed since"}
                </li>
              ))}
            </ul>
          )}
        </div>
      ))}
    </Block>
  );
}

// ── 7 · Show your work ──────────────────────────────────────────────────────
/** The review seat (gap round after Phase 6): a person activates or rejects
 *  the structure and corrects tags. Shown only when the reader asks for it
 *  (`?review=1` or localStorage dawo_review=1); the routes are Pro-gated. */
/** A print for a manual watch series (a market price, the Census line) and a
 *  vendor claim, both recorded with a source. The reviewer's tools for tiers
 *  2 to 4 until a feed exists. */
export function RecordInputs({ symbol }: { symbol: string }) {
  const [series, setSeries] = useState<Array<{ series_id: string; label: string; fetch?: string; last_print?: { period: string; value: number } | null }>>([]);
  const [sid, setSid] = useState(""); const [period, setPeriod] = useState(""); const [value, setValue] = useState(""); const [src, setSrc] = useState("");
  const [vendor, setVendor] = useState(""); const [kind, setKind] = useState("risk"); const [title, setTitle] = useState(""); const [vbody, setVbody] = useState(""); const [vurl, setVurl] = useState("");
  const [note, setNote] = useState<string | null>(null);
  useEffect(() => { getWatchSeries().then((r) => setSeries((r.series || []).filter((x) => x.fetch === "manual"))).catch(() => setSeries([])); }, []);
  const inp: React.CSSProperties = { padding: "3px 6px", borderRadius: 6, background: "var(--input-bg, var(--card2))", color: "var(--text)", border: "1px solid var(--border)", fontSize: "0.8rem" };
  const savePrint = async () => {
    try { const r = await recordWatchPrint(sid, period, Number(value), src); setNote(r.ok ? `Print recorded for ${sid} (${period}).` : "refused"); }
    catch (e: any) { setNote(e?.message || "refused: a print needs a source"); }
  };
  const saveClaim = async () => {
    try { const r = await recordVendorClaim(symbol, { vendor, kind, title, body: vbody, source_url: vurl }); setNote(r.ok ? "Vendor claim recorded as an estimate; it is tagged on the next refresh." : "refused"); }
    catch (e: any) { setNote(e?.message || "refused: a claim needs a source URL"); }
  };
  return (
    <div style={{ marginTop: 10, display: "grid", gap: 8 }}>
      <div style={{ ...muted, fontSize: "0.68rem", letterSpacing: "0.08em", textTransform: "uppercase", fontWeight: 600 }}>Record an input (with its source)</div>
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
        <select aria-label="watch series" value={sid} onChange={(e) => setSid(e.target.value)} style={inp}>
          <option value="">series…</option>
          {series.map((x) => <option key={x.series_id} value={x.series_id}>{x.label}{x.last_print ? ` (last ${x.last_print.period})` : ""}</option>)}
        </select>
        <input aria-label="print period" placeholder="2026-09" value={period} onChange={(e) => setPeriod(e.target.value)} style={{ ...inp, width: 80 }} />
        <input aria-label="print value" placeholder="value" value={value} onChange={(e) => setValue(e.target.value)} style={{ ...inp, width: 80 }} />
        <input aria-label="print source" placeholder="source URL" value={src} onChange={(e) => setSrc(e.target.value)} style={{ ...inp, width: 220 }} />
        <button type="button" onClick={savePrint} disabled={!sid || !period || !value || !src} style={{ ...inp, cursor: "pointer" }}>Record print</button>
      </div>
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
        <input aria-label="vendor" placeholder="vendor" value={vendor} onChange={(e) => setVendor(e.target.value)} style={{ ...inp, width: 120 }} />
        <select aria-label="vendor claim kind" value={kind} onChange={(e) => setKind(e.target.value)} style={inp}>
          <option value="risk">risk</option><option value="opportunity">opportunity</option><option value="event">event</option>
        </select>
        <input aria-label="vendor claim title" placeholder="what they say" value={title} onChange={(e) => setTitle(e.target.value)} style={{ ...inp, width: 220 }} />
        <input aria-label="vendor claim body" placeholder="one sentence" value={vbody} onChange={(e) => setVbody(e.target.value)} style={{ ...inp, width: 220 }} />
        <input aria-label="vendor claim source" placeholder="source URL" value={vurl} onChange={(e) => setVurl(e.target.value)} style={{ ...inp, width: 200 }} />
        <button type="button" onClick={saveClaim} disabled={!vendor || !title || !vurl} style={{ ...inp, cursor: "pointer" }}>Record vendor claim</button>
      </div>
      {note && <div style={muted}>{note}</div>}
      <p style={muted}>A print without a source, and a claim without a URL, are refused. A vendor figure is an estimate and is labelled as one; it never becomes a print.</p>
    </div>
  );
}

function ReviewSeat({ c }: { c: DriverConsultation }) {
  const [claims, setClaims] = useState<Array<{ claim_id: string; source: string; tier: string; claim_text: string; driver_id?: string | null; driver_polarity?: string | null; tag_source?: string | null; tag_confidence?: number | null }> | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const ids = Object.keys(c.drivers || {});
  const st = c.structure;
  const load = async () => {
    setBusy(true);
    try { const r = await getDriverClaims(c.symbol); setClaims(r.claims || []); } catch (e: any) { setStatus(e?.message || "could not load claims"); }
    finally { setBusy(false); }
  };
  const review = async (action: "activate" | "reject") => {
    if (!st) return;
    setBusy(true);
    try { const r = await reviewDriverStructure(c.symbol, st.version, action); setStatus(r.ok ? `Structure v${st.version} ${action}d. Reload to see it serve.` : r.reason || "review failed"); }
    catch (e: any) { setStatus(e?.message || "review failed"); }
    finally { setBusy(false); }
  };
  const fix = async (claimId: string, driverId: string | null, polarity: string, text: string) => {
    setBusy(true);
    try {
      const r = await overrideDriverTag(c.symbol, claimId, driverId, polarity, text);
      setStatus(r.ok ? "Tag saved as yours." : r.reason || "override failed");
      setClaims((prev) => (prev || []).map((k) => (k.claim_id === claimId ? { ...k, driver_id: driverId, driver_polarity: polarity, tag_source: "human" } : k)));
    } catch (e: any) { setStatus(e?.message || "override failed"); }
    finally { setBusy(false); }
  };
  return (
    <div style={{ marginTop: 12, padding: "10px 12px", borderRadius: 8, border: "1px dashed var(--border-strong, rgba(255,255,255,0.28))" }}>
      <div style={{ ...muted, fontSize: "0.68rem", letterSpacing: "0.08em", textTransform: "uppercase", fontWeight: 600 }}>Review seat</div>
      {st && (
        <p style={{ ...body, marginTop: 6 }}>
          Structure v{st.version} is <b>{st.status}</b>{st.authored_by ? ` (authored by ${st.authored_by})` : ""}.{" "}
          {st.status !== "active" && <button type="button" disabled={busy} onClick={() => review("activate")} style={{ marginRight: 8 }}>Activate</button>}
          {st.status !== "rejected" && st.status !== "fallback" && <button type="button" disabled={busy} onClick={() => review("reject")}>Reject</button>}
        </p>
      )}
      <p style={{ ...muted, marginTop: 4 }}>
        {claims ? `${claims.length} claims, ${claims.filter((k) => k.tag_source === "model").length} tagged by the model, ${claims.filter((k) => k.tag_source === "human").length} by a person.` : "Tags are not loaded."}{" "}
        {!claims && <button type="button" disabled={busy} onClick={load}>Load the tags</button>}
      </p>
      {claims && (
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.78rem" }}>
            <thead><tr style={{ color: "var(--muted)", textAlign: "left" }}><th style={{ padding: 4 }}>Claim</th><th style={{ padding: 4 }}>Driver</th><th style={{ padding: 4 }}>Direction</th><th style={{ padding: 4 }}>By</th></tr></thead>
            <tbody>
              {claims.filter((k) => k.source !== "segment").map((k) => (
                <tr key={k.claim_id} style={{ borderTop: "1px solid var(--border-soft, rgba(255,255,255,0.06))" }}>
                  <td style={{ padding: 4, maxWidth: 420 }} title={k.claim_text}>{k.claim_text.slice(0, 140)}{k.claim_text.length > 140 ? "…" : ""} <span style={muted}>· {k.source.replace(/_/g, " ")} · {k.tier}</span></td>
                  <td style={{ padding: 4 }}>
                    <select aria-label={`driver for ${k.claim_id}`} value={k.driver_id || ""} disabled={busy} onChange={(e) => fix(k.claim_id, e.target.value || null, k.driver_polarity || "unclear", k.claim_text)}>
                      <option value="">none</option>
                      {ids.map((id) => <option key={id} value={id}>{c.drivers?.[id]?.label || humanize(id)}</option>)}
                    </select>
                  </td>
                  <td style={{ padding: 4 }}>
                    <select aria-label={`direction for ${k.claim_id}`} value={k.driver_polarity || "unclear"} disabled={busy} onChange={(e) => fix(k.claim_id, k.driver_id || null, e.target.value, k.claim_text)}>
                      <option value="higher">higher</option><option value="lower">lower</option><option value="unclear">unclear</option>
                    </select>
                  </td>
                  <td style={{ padding: 4, ...muted }}>{k.tag_source || "—"}{k.tag_confidence != null && k.tag_source === "model" ? ` ${(k.tag_confidence * 100).toFixed(0)}%` : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {status && <p style={{ ...muted, marginTop: 6 }}>{status}</p>}
      <RecordInputs symbol={c.symbol} />
    </div>
  );
}

function reviewRequested(): boolean {
  try {
    if (typeof window === "undefined") return false;
    if (new URLSearchParams(window.location.search).get("review") === "1") return true;
    return window.localStorage.getItem("dawo_review") === "1";
  } catch { return false; }
}

/** The read audit's flags, in the read's own words: what this read is weak on
 *  (2026-09-13). Deterministic checks, run on every consult; the reader sees
 *  them before the arithmetic, the seat sees them as work. */
export function ReadWeaknesses({ audit }: { audit?: DriverConsultation["audit"] }) {
  if (!audit) return null;
  const flags = audit.flags || [];
  const gate = audit.gate;
  const tone = (s: string) => s === "high" ? "var(--tone-bad)" : s === "medium" ? "var(--tone-warn)" : "var(--muted)";
  return (
    <div data-testid="read-weaknesses" style={{ marginTop: 10, padding: "10px 12px", borderRadius: 8, border: "1px solid var(--border-soft)", background: "var(--card2, transparent)" }}>
      <div style={{ ...eyebrow, marginBottom: 6 }}>
        What this read is weak on{flags.length ? <span style={{ color: "var(--text-2)", fontWeight: 400, textTransform: "none", letterSpacing: 0 }}> · {flags.length} {flags.length === 1 ? "finding" : "findings"}{audit.n_high ? `, ${audit.n_high} serious` : ""}</span> : null}
      </div>
      {gate?.status && gate.status !== "pass" ? (
        <p style={{ ...body, margin: "0 0 8px", fontSize: "var(--fs-app-small, 0.85rem)" }}>
          Integrity gate: <b style={{ color: gate.status === "blocked" ? "var(--tone-bad)" : "var(--tone-warn)" }}>{gate.status}</b>
          {gate.status === "blocked" ? " — Dawo is holding the read until the blockers are repaired." : " — the read can be shown, with the weaknesses below visible."}
        </p>
      ) : null}
      {flags.length === 0 ? (
        <p style={{ ...muted, margin: 0 }}>Nothing the checks can see: the prints are current, the path sits near the street, the shocks are drawn from a steady history.</p>
      ) : (
        <ul style={{ margin: 0, paddingLeft: 0, listStyle: "none", display: "grid", gap: 5 }}>
          {flags.map((f, i) => (
            <li key={`${f.code}-${i}`} data-code={f.code} style={{ ...body, fontSize: "var(--fs-app-small, 0.85rem)", display: "flex", gap: 8, alignItems: "baseline" }}>
              <span aria-label={f.severity} style={{ display: "inline-block", width: 7, height: 7, borderRadius: 999, background: tone(f.severity), flex: "0 0 auto", position: "relative", top: -1 }} />
              <span>{f.text}</span>
            </li>
          ))}
        </ul>
      )}
      <p style={{ ...muted, margin: "6px 0 0", fontSize: "var(--fs-app-tick, 0.75rem)" }}>Deterministic checks over this read, run each time it is built; a serious finding is a fix queued, not a judgement on the company.</p>
      {audit.critic?.findings && audit.critic.findings.length > 0 && (
        <div data-testid="critic-findings" style={{ marginTop: 10, paddingTop: 8, borderTop: "1px solid var(--border-soft)" }}>
          <div style={{ ...eyebrow, marginBottom: 6 }}>The critic&apos;s findings<span style={{ color: "var(--text-2)", fontWeight: 400, textTransform: "none", letterSpacing: 0 }}> · a model&apos;s read of this read{audit.critic.critiqued_at ? `, ${new Date(audit.critic.critiqued_at).toLocaleDateString()}` : ""}</span></div>
          <ul style={{ margin: 0, paddingLeft: 0, listStyle: "none", display: "grid", gap: 6 }}>
            {audit.critic.findings.map((f, i) => (
              <li key={`${f.code}-${i}`} data-code={f.code} style={{ ...body, fontSize: "var(--fs-app-small, 0.85rem)", display: "flex", gap: 8, alignItems: "baseline" }}>
                <span aria-label={f.severity} style={{ display: "inline-block", width: 7, height: 7, borderRadius: 999, background: tone(f.severity), flex: "0 0 auto", position: "relative", top: -1 }} />
                <span>{f.text}{f.fix ? <span style={{ ...muted, fontSize: "inherit" }}> Fix: {f.fix}</span> : null}</span>
              </li>
            ))}
          </ul>
          {audit.critic.read_summary ? <p style={{ ...muted, margin: "6px 0 0" }}>{audit.critic.read_summary}</p> : null}
        </div>
      )}
    </div>
  );
}

export function ModelCard({ c, children }: { c: DriverConsultation; children?: React.ReactNode }) {
  const st = c.structure;
  const [open, setOpen] = useState(false);
  const review = reviewRequested();
  return (
    <Block id="work" eyebrowText="Model card · sources · financials" title="Show your work">
      {st ? (
        <>
          <p style={body}>
            Structure <b>{st.archetype}</b> v{st.version}, {st.status}{st.reviewed_by ? ` (reviewed by ${st.reviewed_by})` : st.status === "draft" ? " (unreviewed)" : ""}
            {st.identity?.ok != null ? `; the segment layer reproduces reported revenue within ${st.identity.max_error != null ? (st.identity.max_error * 100).toFixed(1) : "?"}% over ${st.identity.years_checked ?? "?"} fiscal year${st.identity.years_checked === 1 ? "" : "s"}` : ""}.
            {st.collapsed?.length ? ` Collapsed to one growth driver by the budget: ${st.collapsed.join(", ")}.` : ""}
          </p>
          <button type="button" onClick={() => setOpen((o) => !o)} style={{ ...muted, background: "none", border: "none", padding: 0, cursor: "pointer", textDecoration: "underline" }}>
            {open ? "Hide the arithmetic" : "Show the arithmetic"}
          </button>
          {open && (
            <div style={{ ...muted, fontFamily: "ui-monospace, monospace", marginTop: 6 }}>
              {(st.segments || []).map((s) => <div key={s.id}>{s.id} (w={s.weight}): growth = {s.growth_expr}</div>)}
              <div>margin = {st.margin_expr}</div>
              {c.price?.margin_bridge?.text && (
                <div data-testid="margin-bridge">
                  {c.price.margin_bridge.text}
                  {c.price.margin_bridge.stated_y1 != null && c.price.margin_bridge.kernel_y1 != null
                    ? ` (year one at trend: ${(c.price.margin_bridge.stated_y1 * 100).toFixed(1)}% stated, ${(c.price.margin_bridge.kernel_y1 * 100).toFixed(1)}% priced).`
                    : "."}
                </div>
              )}
              {st.rationale && <div style={{ fontFamily: "inherit", marginTop: 6 }}>{st.rationale}</div>}
            </div>
          )}
          {c.coverage && c.coverage.n_drivers ? (
            <p style={{ ...muted, marginTop: 6 }}>
              Observations: {c.coverage.n_meeting}/{c.coverage.n_drivers} drivers have four or more quarterly prints with provenance.
            </p>
          ) : null}
          <ReadWeaknesses audit={c.audit} />
          {review && <ReviewSeat c={c} />}
        </>
      ) : <p style={muted}>No structure could be built for this name.</p>}
      {children}
    </Block>
  );
}
