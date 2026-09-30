"use client";

/**
 * What the Price Needs, release 1 (2026-09-12): the expectations shape as the
 * front door of the read. Four blocks over `c.expectations`, which the API
 * computes deterministically from the same read the driver table shows:
 *
 *   ExpectationsSentence  the one sentence, with the stat row under it
 *   Ruler                 one scale per driver, every yardstick a marker; the
 *                         You marker appears the moment a rate is typed
 *   PathChart             the bar year by year beside the trend (the honest
 *                         form of "22% a year")
 *   AgainstTheBar         each yardstick in the six-word vocabulary
 *
 * Every number is the read's; the components never compute a price. The
 * public read page renders the same blocks without inputs.
 */
import React from "react";
import type { DriverConsultation, Expectations, Frontier, FrontierAxis, DollarScale, BarHistory } from "@/lib/types";
import { YouInput } from "./YouInput";

const muted: React.CSSProperties = { fontSize: "0.85rem", color: "var(--text-2, var(--muted))", lineHeight: 1.5 };
const label: React.CSSProperties = { fontSize: "0.7rem", letterSpacing: "0.06em", textTransform: "uppercase", color: "var(--text-2, var(--muted))", fontWeight: 700 };

/** Whole percentage points by default: the blocks are read, the table keeps the decimals. */
function fmt(v: number | null | undefined, unit: string, d = 0): string {
  if (v == null || Number.isNaN(v)) return "—";
  if (unit === "ratio") return `${(v * 100).toFixed(Math.max(d, 1))}%`;
  return `${v > 0 ? "+" : ""}${(v * 100).toFixed(d)}%`;
}

function horizonLabel(unit: string): string {
  return unit === "ratio" ? "level" : "year one";
}

function blockedNeedsLabel(status?: string | null, unpriceable?: boolean): string {
  if (status === "base_line_unobserved") return "needs mapping";
  if (status === "driver_missing_dated_print" || status === "driver_missing_issuer_source" || status === "issuer_driver_invalid") return "needs source";
  if (status === "no_company_print" || status === "unobserved") return "unobserved";
  if (unpriceable) return "unobserved";
  return "—";
}

// ── The sentence ────────────────────────────────────────────────────────────
export function ExpectationsSentence({ x, userValue, modelRangeNote }: { x: Expectations | null | undefined; userValue?: number | null; modelRangeNote?: string | null }) {
  const s = x?.sentence;
  if (!s?.text) return null;
  const p = s.parts || {};
  const unit = p.unit || "pct";
  return (
    <div data-testid="expectations-sentence" style={{ display: "grid", gap: 10 }}>
      <p style={{ margin: 0, fontSize: "1.08rem", lineHeight: 1.5, color: "var(--text)" }}>
        {modelRangeNote
          ? "A single-driver requirement is not defensible at today's price. Use the levels below only as stress tests of the model."
          : s.text}
      </p>
      {modelRangeNote && <p style={{ ...muted, margin: 0 }}>Why Dawo abstains: {modelRangeNote}.</p>}
      {s.sub && <p style={{ ...muted, margin: 0 }}>{s.sub}</p>}
      {p.driver_id && (
        <div style={{ display: "flex", gap: 22, flexWrap: "wrap" }}>
          <Stat k="Last printed" v={fmt(p.last_print, unit)} />
          <Stat k={`Trend, ${horizonLabel(unit)}`} v={fmt(p.trend, unit)} />
          <Stat k={`${modelRangeNote ? "Stress level" : "Price needs"}, ${horizonLabel(unit)}`} v={fmt(p.bar, unit)} tone="var(--accent-text, var(--accent))" />
          <Stat k="You" v={userValue != null ? fmt(userValue, unit) : "—"} tone="var(--tone-info, #a78bfa)" />
        </div>
      )}
    </div>
  );
}

function Stat({ k, v, tone }: { k: string; v: string; tone?: string }) {
  return (
    <div style={{ display: "grid", gap: 1 }}>
      <span style={label}>{k}</span>
      <span className="rd-num" style={{ fontSize: "1.05rem", fontWeight: 700, color: tone || "var(--text)", fontVariantNumeric: "tabular-nums" }}>{v}</span>
    </div>
  );
}

// ── The ruler ───────────────────────────────────────────────────────────────
export function Ruler({ x, userValues, onUserValue, onEnter }: {
  x: Expectations | null | undefined;
  userValues?: Record<string, number>;
  onUserValue?: (id: string, v: number | null) => void;
  onEnter?: () => void;
}) {
  // Redesigned 2026-09-12 (after the user's read of the rulers): the rulers drew
  // every line on its own scale, so the only comparable thing across rows was
  // the tick labels, and six of seven rows said the same sentence. A table says
  // the same in numbers a reader can scan down: last print, trend, the bar, you.
  // The one spatial element kept is the sensitivity bar, which is the one thing
  // the rows differ on that a number does not show at a glance.
  const rows = x?.ruler || [];
  if (!rows.length) return null;
  const maxSpan = Math.max(0.0001, ...rows.map((r) => r.span_pct ?? 0));
  const hasStreet = rows.some((r) => r.street != null);
  const reachable = rows.filter((r) => r.price_needs != null && !r.unpriceable);
  const th: React.CSSProperties = { padding: "6px 8px", fontWeight: 600, fontSize: "var(--fs-app-tick, 0.75rem)", letterSpacing: "0.04em", textTransform: "uppercase", color: "var(--muted)", textAlign: "right", whiteSpace: "nowrap" };
  const td: React.CSSProperties = { padding: "9px 8px", textAlign: "right", fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap", verticalAlign: "middle" };
  return (
    <div data-testid="ruler" style={{ display: "grid", gap: 8 }}>
      <div style={{ overflowX: "auto" }}>
        <table className="barTable" style={{ width: "100%", borderCollapse: "collapse", fontSize: "var(--fs-app-body, 0.95rem)" }}>
          <thead>
            <tr>
              <th className="barSens" style={{ ...th, width: 56, textAlign: "left" }} title="how much the price moves for a one-standard-deviation shock on this line">Moves price</th>
              <th style={{ ...th, textAlign: "left" }}>Line</th>
              <th style={th}>Last print</th>
              <th style={th}>Trend</th>
              {hasStreet && <th style={{ ...th, color: "var(--tone-warn)" }}>Street</th>}
              <th style={{ ...th, color: "var(--accent-text, var(--accent))" }}>Price needs</th>
              <th className="barYou" style={{ ...th, color: "var(--tone-info, #a78bfa)", textAlign: "left" }}>You</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const you = userValues?.[r.driver_id];
              const editable = !!onUserValue && !r.unpriceable;
              const lp = r.last_print?.value;
              const carries = r.price_needs != null && !r.unpriceable;
              const blockedLabel = blockedNeedsLabel(r.analysis_admission, r.unpriceable);
              return (
                <tr key={r.driver_id} className="rulerRow" data-carries={carries ? "1" : "0"} style={{ borderTop: "1px solid var(--border-soft)" }}>
                  <td className="barSens" style={{ ...td, textAlign: "left" }} title={r.span_pct != null ? `price moves ${fmt(r.span_pct, "pct")} for a one-standard-deviation shock` : undefined}>
                    <span aria-hidden style={{ display: "inline-block", height: 6, borderRadius: 2, width: Math.max(3, Math.round(48 * (r.span_pct ?? 0) / maxSpan)),
                                               background: carries ? "var(--accent)" : "var(--border-strong, var(--muted))", verticalAlign: "middle" }} />
                  </td>
                  <td style={{ ...td, textAlign: "left", whiteSpace: "normal", color: "var(--text)", fontWeight: carries ? 600 : 400, minWidth: 160 }}>
                    {r.label}
                    <span style={{ ...muted, display: "block", fontSize: "var(--fs-app-tick, 0.75rem)", fontWeight: 400 }}>
                      {horizonLabel(r.unit)}{r.last_print?.n ? ` · ${r.last_print.n} prints` : ""}
                    </span>
                  </td>
                  <td style={{ ...td, color: "var(--text-2)" }} data-tick="print">
                    {lp != null ? fmt(lp, r.unit) : "—"}
                    {lp != null && r.last_print?.period_end && <span style={{ ...muted, display: "block", fontSize: "var(--fs-app-tick, 0.75rem)" }}>{monthYear(r.last_print.period_end)}</span>}
                  </td>
                  <td style={{ ...td, color: "var(--text-2)" }} data-tick="trend">{r.trend != null ? fmt(r.trend, r.unit) : "—"}</td>
                  {hasStreet && <td style={{ ...td, color: "var(--tone-warn)" }} data-tick="street" title={r.street_basis || undefined}>{r.street != null ? fmt(r.street, r.unit) : "—"}</td>}
                  <td style={{ ...td, color: carries ? "var(--accent-text, var(--accent))" : "var(--muted)", fontWeight: carries ? 700 : 400 }} data-tick={carries ? "needs" : "needs-none"}
                      title={r.unpriceable ? (r.analysis_admission === "base_line_unobserved" ? "blocked until the underlying reported line is mapped" : "unpriceable until observed") : carries ? undefined : "alone, this line cannot reach today's price"}>
                    {carries ? fmt(r.price_needs as number, r.unit) : r.unpriceable ? <span style={{ fontStyle: "italic" }}>{blockedLabel}</span> : "—"}
                  </td>
                  <td className="barYou" style={{ ...td, textAlign: "left", padding: "4px 8px" }}>
                    {editable
                      ? <YouInput id={r.driver_id} label={r.label} unit={r.unit} t0={r.trend} value={you} onValue={onUserValue!} onEnter={onEnter} />
                      : <span style={{ ...muted, fontSize: "var(--fs-app-tick, 0.75rem)" }}>—</span>}
                    {you != null && !editable && <span data-tick="you" style={{ marginLeft: 6, color: "var(--tone-info, #a78bfa)" }}>you {fmt(you, r.unit)}</span>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p data-testid="ruler-note" style={{ ...muted, fontSize: "var(--fs-app-small, 0.85rem)", margin: 0 }}>
        {reachable.length === 0
          ? "No single line can reach today's price on its own; every line is held at its trend."
          : reachable.length === 1
            ? <>Only <b style={{ color: "var(--text-2)" }}>{reachable[0].label}</b> can reach today&apos;s price on its own; the other {rows.length - 1 === 1 ? "line is" : `${rows.length - 1} lines are`} held at trend. Growth bars are first-year rates on fading paths; ratio bars are levels held across the horizon.</>
            : <>{reachable.length} of {rows.length} lines can reach today&apos;s price on their own ({reachable.map((r) => r.label).join(", ")}); each bar is read with every other line at trend. Growth bars are first-year rates; ratio bars are horizon levels.</>}
      </p>
    </div>
  );
}

function monthYear(iso: string): string {
  const d = new Date(iso + (iso.length === 10 ? "T00:00:00" : ""));
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString("en-US", { month: "short", year: "numeric" });
}

// ── The path ────────────────────────────────────────────────────────────────
/** The width of a block element, live, so an SVG can be drawn at the size it has rather than a fixed one. */
function useMeasuredWidth<T extends HTMLElement>(fallback = 640): [React.RefObject<T | null>, number] {
  const ref = React.useRef<T | null>(null);
  const [w, setW] = React.useState(fallback);
  React.useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver((entries) => { const cw = entries[0]?.contentRect.width; if (cw && Math.abs(cw - w) > 1) setW(cw); });
    ro.observe(el);
    setW(el.getBoundingClientRect().width || fallback);
    return () => ro.disconnect();
  }, [w, fallback]);
  return [ref, w];
}

/** Round tick positions between lo and hi, about `count` of them. */
function niceTicks(lo: number, hi: number, count = 5): number[] {
  const span = hi - lo;
  if (!(span > 0)) return [lo];
  const raw = span / count;
  const mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((st) => span / st <= count + 1) || mag * 10;
  const out: number[] = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(Number(v.toFixed(10)));
  return out;
}

export function PathChart({ x }: { x: Expectations | null | undefined }) {
  const p = x?.path;
  const [boxRef, boxW] = useMeasuredWidth<HTMLDivElement>(640);
  const [hover, setHover] = React.useState<number | null>(null);
  if (!p || !p.price_needs?.length) return null;
  // Redrawn 2026-09-12: the chart fills the width it is given (a ResizeObserver,
  // not a 560 px viewBox), the axis has round ticks with gridlines, both paths
  // carry their start and end values, and an off-scale print sits in its own
  // band above the plot rather than on top of the first tick label.
  const W = Math.max(320, boxW), H = Math.round(Math.min(320, Math.max(220, W * 0.4)));
  const L = 56, R = Math.min(150, Math.max(96, Math.round(W * 0.18))), T = 30, B = 36;
  const n = p.price_needs.length;
  const unit = p.unit || "pct";
  const series: Array<{ key: string; vals: Array<number | null>; color: string; width: number; dash?: string; name: string }> = [
    { key: "trend", vals: p.trend || [], color: "var(--text-2)", width: 2, name: "trend" },
    ...(p.street ? [{ key: "street", vals: p.street, color: "var(--tone-warn)", width: 2, dash: "6 4", name: "street" }] : []),
    // The street's total-revenue growth, where the driver is a segment line: not the
    // same quantity as the driver, so it is named as the total (2026-09-13).
    ...(!p.street && p.street_total && p.street_total.some((v) => v != null)
      ? [{ key: "street_total", vals: p.street_total, color: "var(--tone-warn)", width: 2, dash: "6 4", name: "street · total revenue" }] : []),
    { key: "needs", vals: p.price_needs, color: "var(--accent)", width: 3, name: "price needs" },
  ];
  // The scale is the paths' own: a hyper-growth print (NVDA's +117%) would
  // otherwise squash the lines into the bottom of the chart. Such a print is
  // named in the band above the plot.
  const all = [...series.flatMap((s) => s.vals.filter((v): v is number => v != null)), 0];
  let lo = Math.min(...all), hi = Math.max(...all);
  if (hi === lo) hi = lo + 0.1;
  const pad = (hi - lo) * 0.1; lo -= pad; hi += pad;
  const ticks = niceTicks(lo, hi, 5);
  const xAt = (i: number) => L + ((i + 1) / n) * (W - L - R);
  const yAt = (v: number) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const pts = (vals: Array<number | null>) => vals.map((v, i) => (v == null ? null : `${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`)).filter(Boolean).join(" ");
  const lp = p.last_print?.value;
  const lpOff = lp != null && (lp > hi || lp < lo);
  // End labels: name and last value, pushed apart when two would touch.
  const ends = series.map((s) => { const last = [...s.vals].reverse().find((v) => v != null); return { s, last, y: last == null ? null : yAt(last) }; })
    .filter((e): e is { s: typeof series[number]; last: number; y: number } => e.y != null).sort((a, b) => a.y - b.y);
  for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 16) ends[i].y = ends[i - 1].y + 16;
  const starts = series.map((s) => ({ s, v: s.vals[0] })).filter((e): e is { s: typeof series[number]; v: number } => e.v != null).map((e) => ({ ...e, y: yAt(e.v) })).sort((a, b) => a.y - b.y);
  for (let i = 1; i < starts.length; i++) if (starts[i].y - starts[i - 1].y < 16) starts[i].y = starts[i - 1].y + 16;
  const onMove = (e: React.MouseEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const px = ((e.clientX - r.left) / r.width) * W;
    let best = 0, bd = Infinity;
    for (let i = 0; i < n; i++) { const d = Math.abs(xAt(i) - px); if (d < bd) { bd = d; best = i; } }
    setHover(bd < (W - L - R) / n ? best : null);
  };
  const fs = 12;
  // Narrow (a phone): bare year numbers on the axis, and the start values sit
  // up and to the right of their points, clear of the tick labels.
  const narrow = W < 560;
  return (
    <div data-testid="path-chart" style={{ display: "grid", gap: 6 }}>
      <div ref={boxRef} style={{ width: "100%", minWidth: 0 }}>
        <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} style={{ display: "block", width: "100%", height: "auto", overflow: "visible" }} role="img"
             onMouseMove={onMove} onMouseLeave={() => setHover(null)}
             aria-label={`${p.label}: what the price needs year by year (${p.price_needs.map((v) => fmt(v, unit)).join(", ")}) beside the trend (${(p.trend || []).map((v) => fmt(v, unit)).join(", ")})`}>
          {/* grid and axes */}
          <g stroke="var(--border-soft)" strokeWidth="1">
            {ticks.map((t) => <line key={t} x1={L} y1={yAt(t)} x2={W - R} y2={yAt(t)} strokeDasharray={t === 0 ? undefined : "2 4"} stroke={t === 0 ? "var(--border-strong, var(--border))" : undefined} />)}
            <line x1={L} y1={T} x2={L} y2={H - B} />
          </g>
          {ticks.map((t) => <text key={`t${t}`} x={L - 8} y={yAt(t) + 4} textAnchor="end" fontSize={fs} fill="var(--muted)" className="rd-num">{fmt(t, unit)}</text>)}
          {p.years.map((y, i) => <text key={y} x={xAt(i)} y={H - B + 18} textAnchor="middle" fontSize={fs} fill={hover === i ? "var(--text)" : "var(--muted)"} fontWeight={hover === i ? 600 : 400}>{narrow ? y : `year ${y}`}</text>)}
          {narrow && <text x={L} y={H - B + 18} textAnchor="end" fontSize={fs} fill="var(--muted)">year</text>}
          {/* the last print: on the scale as a dot at the axis; off it, named in the band above the plot */}
          {lp != null && !lpOff && (
            <>
              <circle cx={L} cy={yAt(lp)} r="4.5" fill="var(--muted)" />
              <text x={L + 9} y={yAt(lp) - 8} fontSize={fs} fill="var(--muted)" className="rd-num">last print {fmt(lp, unit)}</text>
            </>
          )}
          {lp != null && lpOff && (
            <g data-testid="print-band">
              <line x1={L} y1={T - 6} x2={L} y2={T + 6} stroke="var(--muted)" strokeWidth="2" />
              <text x={L + 8} y={T - 10} fontSize={fs} fill="var(--muted)" className="rd-num">
                last print {fmt(lp, unit)}{lp > hi ? ", above the chart" : ", below the chart"}
              </text>
            </g>
          )}
          {/* the hover column */}
          {hover != null && (
            <g data-testid="path-hover">
              <line x1={xAt(hover)} y1={T} x2={xAt(hover)} y2={H - B} stroke="var(--border-strong, var(--border))" strokeWidth="1" />
              {series.map((s) => { const v = s.vals[hover]; return v == null ? null : (
                <g key={`h${s.key}`}>
                  <circle cx={xAt(hover)} cy={yAt(v)} r="5" fill="var(--card)" stroke={s.color} strokeWidth="2" />
                  <text x={xAt(hover) + (hover >= n - 2 ? -10 : 10)} y={yAt(v) - 9} textAnchor={hover >= n - 2 ? "end" : "start"} fontSize={fs} fontWeight={600} fill={s.color} className="rd-num">{fmt(v, unit)}</text>
                </g>
              ); })}
            </g>
          )}
          {/* the paths */}
          {series.map((s) => <polyline key={s.key} fill="none" stroke={s.color} strokeWidth={s.width} strokeDasharray={s.dash} strokeLinejoin="round" strokeLinecap="round" points={pts(s.vals)} />)}
          {/* start and end points with their values */}
          {starts.map((e) => (
            <g key={`s${e.s.key}`}>
              <circle cx={xAt(0)} cy={yAt(e.v)} r={e.s.key === "needs" ? 4.5 : 3.5} fill={e.s.color} />
              {hover !== 0 && (narrow
                ? <text x={xAt(0) + 8} y={yAt(e.v) - 7} textAnchor="start" fontSize={fs} fontWeight={e.s.key === "needs" ? 700 : 500} fill={e.s.color} className="rd-num">{fmt(e.v, unit)}</text>
                : <text x={xAt(0) - 9} y={e.y + 4} textAnchor="end" fontSize={fs} fontWeight={e.s.key === "needs" ? 700 : 500} fill={e.s.color} className="rd-num">{fmt(e.v, unit)}</text>)}
            </g>
          ))}
          {ends.map((e) => (
            <g key={`e${e.s.key}`}>
              <circle cx={xAt(n - 1)} cy={yAt(e.last)} r={e.s.key === "needs" ? 4.5 : 3.5} fill={e.s.color} />
              <text x={xAt(n - 1) + 10} y={e.y + 4} fontSize={fs} fontWeight={e.s.key === "needs" ? 700 : 500} fill={e.s.color} className="rd-num">
                {e.s.name} {fmt(e.last, unit)}
              </text>
            </g>
          ))}
        </svg>
      </div>
      <p style={{ ...muted, margin: 0, fontSize: "var(--fs-app-small, 0.85rem)" }}>{p.basis}</p>
    </div>
  );
}

// ── Against the bar ─────────────────────────────────────────────────────────
export function AgainstTheBar({ x }: { x: Expectations | null | undefined }) {
  const a = x?.against;
  if (!a?.lines?.length) return null;
  const tone = (st: string) => st === "cleared" || st === "above" || st === "lean higher" ? "var(--tone-good)" : st === "below" || st === "lean lower" ? "var(--tone-bad)" : "var(--muted)";
  return (
    <div data-testid="against-the-bar" style={{ display: "grid", gap: 8 }}>
      <p style={{ ...muted, margin: 0 }}>Each yardstick against the bar on <b style={{ color: "var(--text)" }}>{a.label}</b> ({fmt(a.bar, a.unit)} {a.unit === "ratio" ? "level" : "next year"}). Six words, no magnitudes.</p>
      {a.lines.map((l) => (
        <div key={l.yardstick} style={{ display: "grid", gridTemplateColumns: "minmax(120px, 170px) minmax(0, 1fr)", gap: 12, fontSize: "0.84rem", alignItems: "baseline" }}>
          <span style={{ color: "var(--muted)" }}>{l.yardstick}</span>
          <span><b style={{ color: tone(l.state) }}>{l.state}</b> · {l.detail}{l.source ? <span style={{ ...muted, marginLeft: 6, fontSize: "0.7rem" }}>{l.source}</span> : null}</span>
        </div>
      ))}
    </div>
  );
}

// ── Where the gap sits ──────────────────────────────────────────────────────
const leverFmt = (v: number | null, unit: string) =>
  v == null ? "—" : unit === "years" ? `${v.toFixed(1)} y` : unit === "x" ? `${v.toFixed(1)}×` : unit === "rate" ? `${(v * 100).toFixed(1)}%` : fmt(v, unit);

export function WhereTheGapSits({ x }: { x: Expectations | null | undefined }) {
  const g = x?.gap;
  if (!g?.levers?.length) return null;
  const tone = (st: string) => st === "above" || st === "cleared" ? "var(--tone-good)" : st === "below" ? "var(--tone-bad)" : "var(--muted)";
  return (
    <div data-testid="where-the-gap-sits" style={{ display: "grid", gap: 8 }}>
      <p style={{ ...muted, margin: 0 }}>{g.text}</p>
      <div style={{ overflowX: "auto" }}>
        <table style={{ borderCollapse: "collapse", width: "100%", fontSize: "0.84rem", fontVariantNumeric: "tabular-nums" }}>
          <thead>
            <tr style={{ color: "var(--muted)", textAlign: "left" }}>
              <th style={{ fontWeight: 500, padding: "4px 8px 4px 0" }}>Lever</th>
              <th style={{ fontWeight: 500, padding: "4px 8px" }}>Needs</th>
              <th style={{ fontWeight: 500, padding: "4px 8px" }}>Reference</th>
              <th style={{ fontWeight: 500, padding: "4px 8px" }}>Sits</th>
              <th style={{ fontWeight: 500, padding: "4px 0 4px 8px" }}>In words</th>
            </tr>
          </thead>
          <tbody>
            {g.levers.map((l) => (
              <tr key={l.lever} data-lever={l.lever} style={{ borderTop: "1px solid var(--border-soft)" }}>
                <td style={{ padding: "6px 8px 6px 0", whiteSpace: "nowrap" }}>{l.label}</td>
                <td style={{ padding: "6px 8px", whiteSpace: "nowrap" }}><b>{leverFmt(l.needs, l.unit)}</b></td>
                <td style={{ padding: "6px 8px", whiteSpace: "nowrap", color: "var(--muted)" }}>{leverFmt(l.reference, l.unit)}</td>
                <td style={{ padding: "6px 8px", whiteSpace: "nowrap", color: tone(l.state) }}>{l.state}</td>
                <td style={{ padding: "6px 0 6px 8px", color: "var(--text-2)" }}>{l.detail}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {g.context?.length ? (
        <div data-testid="gap-context" style={{ display: "grid", gap: 6, marginTop: 4 }}>
          <div style={{ ...muted, fontSize: "0.78rem", letterSpacing: "0.02em", textTransform: "uppercase" }}>The multiple, for context</div>
          {g.context.map((l) => (
            <div key={l.label} style={{ display: "grid", gridTemplateColumns: "minmax(120px, 190px) minmax(0, 1fr)", gap: 12, fontSize: "0.84rem", alignItems: "baseline" }}>
              <span style={{ color: "var(--muted)" }}>{l.label}</span>
              <span><b style={{ color: tone(l.state) }}>{l.state}</b> · {l.detail}</span>
            </div>
          ))}
          {g.context_text && <p style={{ margin: "2px 0 0", fontSize: "0.84rem", color: "var(--text-2)" }}>{g.context_text}</p>}
        </div>
      ) : null}
      {g.basis && <p style={{ ...muted, margin: 0, fontSize: "var(--fs-app-small, 0.85rem)" }}>{g.basis}</p>}
    </div>
  );
}

// ── The frontier ────────────────────────────────────────────────────────────
const usd = (v: number | null | undefined) => (v == null ? "—" : `$${Math.round(v).toLocaleString()}`);
const big = (v: number | null | undefined) => {
  if (v == null) return "—";
  const a = Math.abs(v);
  return a >= 1e12 ? `$${(v / 1e12).toFixed(2)} tn` : a >= 1e9 ? `$${(v / 1e9).toFixed(1)} bn` : a >= 1e6 ? `$${(v / 1e6).toFixed(0)} m` : `$${Math.round(v).toLocaleString()}`;
};
const nearest = (levels: number[], v: number | null | undefined) => {
  if (v == null || !levels.length) return -1;
  let best = 0;
  for (let i = 1; i < levels.length; i++) if (Math.abs(levels[i] - v) < Math.abs(levels[best] - v)) best = i;
  const left = best > 0 ? Math.abs(levels[best] - levels[best - 1]) : Infinity;
  const right = best < levels.length - 1 ? Math.abs(levels[best + 1] - levels[best]) : Infinity;
  const local = Math.min(left, right, Number.isFinite(left) ? left : right, Number.isFinite(right) ? right : left);
  return Math.abs(levels[best] - v) <= (Number.isFinite(local) ? local / 2 : 0) + 1e-9 ? best : -1;
};
const offGridText = (axis: FrontierAxis, direction: "across" | "down") => {
  const lo = Math.min(...axis.levels), hi = Math.max(...axis.levels);
  const parts: string[] = [];
  const add = (name: string, v: number | null | undefined) => {
    if (v == null) return;
    const side = v < lo ? "below" : v > hi ? "above" : null;
    if (side) parts.push(`${name} ${fmt(v, axis.unit)} ${side}`);
  };
  add("trend", axis.trend);
  add("last print", axis.last_print);
  return parts.length ? `${axis.label} (${direction}): ${parts.join(", ")}` : null;
};

export function FrontierGrid({ f, userValues }: { f: Frontier | null | undefined; userValues?: Record<string, number> }) {
  if (!f?.ok || !f.axes || !f.cells || !f.states) return null;
  const a = f.axes.a;
  const b = f.axes.b ?? null;
  const ia = nearest(a.levels, a.last_print), ib = b ? nearest(b.levels, b.last_print) : -1;
  const ta = nearest(a.levels, a.trend), tb = b ? nearest(b.levels, b.trend) : -1;
  const ya = nearest(a.levels, userValues?.[a.driver_id]), yb = b ? nearest(b.levels, userValues?.[b.driver_id]) : -1;
  const offGrid = [offGridText(a, "across"), ...(b ? [offGridText(b, "down")] : [])].filter((x): x is string => !!x);
  const colMin = 64;
  const rowHead = b ? 54 : 24;
  const gridMinWidth = Math.max(460, rowHead + a.levels.length * (colMin + 4));
  const axisTitle: React.CSSProperties = { ...muted, margin: "0 0 -2px", display: "flex", flexWrap: "wrap", gap: "4px 12px", alignItems: "baseline", minWidth: 0 };
  // The line is filled, not outlined: a reader finds it in one look. Cells away
  // from the line are price positions, so below-today is neutral rather than red.
  const tone = (st: string | null) => st === "on" ? { background: "color-mix(in srgb, var(--accent) 22%, transparent)", color: "var(--accent-text, var(--accent))", border: "1px solid var(--accent)", fontWeight: 700 }
    : st === "above" ? { background: "var(--tone-good-bg-1, var(--tone-good-bg))", color: "var(--text)", border: "1px solid var(--tone-good-border, transparent)" }
    : st === "below" ? { background: "var(--card2, rgba(127, 127, 127, 0.08))", color: "var(--text-2, var(--muted))", border: "1px solid var(--border-soft, transparent)" }
    : { background: "transparent", color: "var(--muted)", border: "1px solid transparent" };
  const cell: React.CSSProperties = { padding: "6px 2px", textAlign: "center", borderRadius: 3, fontSize: "var(--fs-app-small, 0.85rem)", fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" };
  const head: React.CSSProperties = { ...cell, color: "var(--text-2)", fontSize: "var(--fs-app-tick, 0.75rem)" };
  const rowsB = b ? b.levels : [null];
  return (
    <div data-testid="frontier" data-one-row={b ? "0" : "1"} style={{ display: "grid", gap: 8 }}>
      <p style={{ ...muted, margin: 0 }}>
        {b
          ? <>Every cell is the model&apos;s price with <b style={{ color: "var(--text)" }}>{a.label}</b> (across) and <b style={{ color: "var(--text)" }}>{b.label}</b> (down) at those levels, the rest at trend.</>
          : <>Every cell is the model&apos;s price with <b style={{ color: "var(--text)" }}>{a.label}</b> at that level, the rest at trend.{f.why_one_row ? <> One row, because {f.why_one_row}.</> : null}</>}
        {" "}The blue cells are where today&apos;s price ({usd(f.spot)}) sits; the other filled cells are model-price positions, not good/bad calls.
      </p>
      <div data-testid="frontier-axis-title" style={axisTitle}>
        {b ? <><span>Down: <b style={{ color: "var(--text)" }}>{b.label}</b></span><span>Across: <b style={{ color: "var(--text)" }}>{a.label}</b></span></>
          : <span>Across: <b style={{ color: "var(--text)" }}>{a.label}</b></span>}
      </div>
      <div style={{ overflowX: "auto" }}>
        <div data-testid="frontier-grid-table" style={{ display: "grid", gridTemplateColumns: `${rowHead}px repeat(${a.levels.length}, minmax(${colMin}px, 1fr))`, gap: 3, minWidth: gridMinWidth }} role="table" aria-label={b ? `${a.label} across, ${b.label} down; model prices` : `${a.label} across; model prices`}>
          <div style={{ ...head, textAlign: "right" }} aria-hidden>{b ? "↓ / →" : ""}</div>
          {a.levels.map((l, j) => (
            <div key={`h${j}`} style={{ ...head, fontWeight: j === ia || j === ta ? 700 : 400 }} role="columnheader">
              {fmt(l, a.unit)}{j === ia ? <span title="last print"> ●</span> : j === ta ? <span title="trend"> ○</span> : null}{j === ya ? <span style={{ color: "var(--tone-info, #a78bfa)" }} title="you"> ◆</span> : null}
            </div>
          ))}
          {rowsB.map((lb, i) => (
            <React.Fragment key={`r${i}`}>
              <div style={{ ...head, textAlign: "right", fontWeight: i === ib || i === tb ? 700 : 400 }} role="rowheader">
                {b && lb != null ? <>{fmt(lb, b.unit)}{i === ib ? <span title="last print"> ●</span> : i === tb ? <span title="trend"> ○</span> : null}{i === yb ? <span style={{ color: "var(--tone-info, #a78bfa)" }} title="you"> ◆</span> : null}</> : ""}
              </div>
              {a.levels.map((la, j) => {
                const st = f.states![i][j]; const v = f.cells![i][j];
                const anchor = b ? ((i === ib && j === ia) || (i === tb && j === ta)) : (j === ia || j === ta);
                return (
                  <div key={`c${i}-${j}`} role="cell" data-state={st ?? "none"} title={b && lb != null ? `${a.label} ${fmt(la, a.unit)}, ${b.label} ${fmt(lb, b.unit)} → ${usd(v)}` : `${a.label} ${fmt(la, a.unit)} → ${usd(v)}`}
                       style={{ ...cell, ...tone(st), outline: anchor ? "2px solid var(--text-2)" : undefined, outlineOffset: -2 }}>
                    {usd(v)}
                  </div>
                );
              })}
            </React.Fragment>
          ))}
        </div>
      </div>
      {offGrid.length > 0 && <p data-testid="frontier-offgrid-note" style={{ ...muted, margin: 0, fontSize: "var(--fs-app-tick, 0.75rem)" }}>Markers outside this local grid: {offGrid.join("; ")}.</p>}
      <p style={{ ...muted, margin: 0, fontSize: "var(--fs-app-tick, 0.75rem)" }}>● the last print · ○ the trend · ◆ you. {f.basis}</p>
    </div>
  );
}

// ── The bar in dollars ──────────────────────────────────────────────────────
const fyLabel = (fy?: string | null) => {
  if (!fy) return "";
  const m = /^(\d{4})-(\d{2})-\d{2}$/.exec(fy);
  if (!m) return `FY${fy}`;
  const mon = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][Number(m[2]) - 1];
  return `FY to ${mon} ${m[1]}`;
};
const sourceWords = (src?: string | null) =>
  src === "company_segments" ? "the company's segment table" : src === "xbrl" ? "the income statement" : src ? src.replace(/_/g, " ") : "—";

export function DollarsBlock({ s, userPath }: { s: DollarScale | null | undefined; userPath?: number[] | null }) {
  if (!s) return null;
  const figs = s.stated_figures || [];
  if (!s.ok) {
    return (
      <div data-testid="dollars" style={{ display: "grid", gap: 8 }}>
        <p style={{ ...muted, margin: 0 }}>{s.reason}.</p>
        {figs.length > 0 && <StatedFigures figs={figs} />}
      </div>
    );
  }
  const yrs = s.years || 5;
  const last = (arr?: number[] | null) => (arr && arr.length ? arr[arr.length - 1] : null);
  return (
    <div data-testid="dollars" style={{ display: "grid", gap: 10 }}>
      <div style={{ display: "flex", gap: 22, flexWrap: "wrap" }}>
        <Stat k={`${s.line}, ${fyLabel(s.fy)}`} v={big(s.level)} />
        {s.at_bar && <Stat k={`At the bar, year ${yrs}`} v={big(last(s.at_bar))} tone="var(--accent-text, var(--accent))" />}
        {s.at_trend && <Stat k={`At trend, year ${yrs}`} v={big(last(s.at_trend))} />}
        {userPath && <Stat k={`At your rate, year ${yrs}`} v={big(last(userPath))} tone="var(--tone-info, #a78bfa)" />}
      </div>
      <p style={{ ...muted, margin: 0 }}>
        {s.at_bar && s.level ? <>At the bar, {s.line} is {(last(s.at_bar)! / s.level).toFixed(1)}× today&apos;s in {yrs} years</> : null}
        {s.at_bar && s.at_trend && s.level ? <>; at trend, {(last(s.at_trend)! / s.level).toFixed(1)}×.</> : s.at_trend && s.level ? <>At trend, {s.line} is {(last(s.at_trend)! / s.level).toFixed(1)}× today&apos;s in {yrs} years.</> : null}
        {" "}The level is from {sourceWords(s.level_source)}.
      </p>
      {figs.length > 0 ? <StatedFigures figs={figs} /> : <p style={{ ...muted, margin: 0 }}>No stated figure from a counterparty is on file for this name yet.</p>}
      <p style={{ ...muted, margin: 0, fontSize: "0.7rem" }}>{s.basis}</p>
    </div>
  );
}

function StatedFigures({ figs, shown = 4 }: { figs: NonNullable<DollarScale["stated_figures"]>; shown?: number }) {
  const row = (f: NonNullable<DollarScale["stated_figures"]>[number], i: number) => (
    <div key={`${f.counterparty}-${i}`} style={{ display: "grid", gridTemplateColumns: "minmax(80px, 110px) minmax(0, 1fr)", gap: 12, alignItems: "baseline" }}>
      <span style={{ color: "var(--text)", fontWeight: 600, fontSize: "var(--fs-app-body, 0.95rem)" }}>{f.counterparty}{f.relation ? <span style={{ ...muted, display: "block", fontSize: "var(--fs-app-tick, 0.75rem)" }}>{f.relation}</span> : null}</span>
      <span>
        <span style={{ color: "var(--text)", fontSize: "var(--fs-app-body, 0.95rem)", lineHeight: 1.5 }}>{f.description || f.title}</span>
        <span style={{ ...muted, display: "block", fontSize: "var(--fs-app-tick, 0.75rem)", marginTop: 2 }}>{f.is_guidance ? "guidance · " : ""}{f.source}{f.filed ? ` · ${String(f.filed).slice(0, 10)}` : ""}{f.url ? <> · <a href={f.url} target="_blank" rel="noopener noreferrer" style={{ color: "var(--accent-text, var(--accent))" }}>source ↗</a></> : null}</span>
      </span>
    </div>
  );
  const head = figs.slice(0, shown), rest = figs.slice(shown);
  return (
    <div style={{ display: "grid", gap: 10 }}>
      <div style={{ ...label }}>What its counterparties have stated, with a figure</div>
      {head.map(row)}
      {rest.length > 0 && (
        <details data-testid="figures-more">
          <summary style={{ cursor: "pointer", listStyle: "none", fontSize: "var(--fs-app-small, 0.85rem)", color: "var(--accent-text, var(--accent))", fontWeight: 600 }}>▸ {rest.length} more</summary>
          <div style={{ display: "grid", gap: 10, marginTop: 10 }}>{rest.map((f, i) => row(f, i + shown))}</div>
        </details>
      )}
    </div>
  );
}

// ── The bar over time ───────────────────────────────────────────────────────
export function BarOverTime({ h }: { h: BarHistory | null | undefined }) {
  if (!h?.ok) return null;
  const bars = h.bars || [];
  const unit = h.unit || "pct";
  const MIN_DAYS = 5;
  const nDays = h.n_days ?? new Set(bars.map((b) => b.read_at)).size;
  if (bars.length < 2 || nDays < MIN_DAYS) {
    return (
      <p data-testid="bar-over-time" style={{ ...muted, margin: 0 }}>
        {bars.length >= 1
          ? <>The bar on {h.label} has been recorded since {h.first_read} ({nDays} trading {nDays === 1 ? "day" : "days"}); it is drawn as a line from {MIN_DAYS} days. The read ledger gains a row every trading day.</>
          : <>No bar has been recorded for {h.label || h.driver_id} yet; the read ledger gains a row every trading day from the first read.</>}
      </p>
    );
  }
  const W = 560, H = 190, L = 48, R = 16, T = 16, B = 30;
  const days = bars.map((b) => b.read_at);
  const t = (d: string) => Date.parse(d);
  // The scale is the bars' own; a print inside the window is drawn on it, and
  // one above or below it sits at the edge with an arrow, as on the path chart.
  const prints = (h.prints || []).filter((p) => t(p.period_end) >= t(days[0]) - 1000 * 3600 * 24 * 120);
  const ys = bars.map((b) => b.price_needs);
  let lo = Math.min(...ys), hi = Math.max(...ys);
  if (hi - lo < 0.02) { const mid = (hi + lo) / 2; lo = mid - 0.01; hi = mid + 0.01; }
  const pad = (hi - lo) * 0.15; lo -= pad; hi += pad;
  const x0 = Math.min(t(days[0]), ...prints.map((p) => t(p.period_end))), x1 = Math.max(t(days[days.length - 1]), ...prints.map((p) => t(p.period_end)));
  const xAt = (d: string) => L + ((t(d) - x0) / Math.max(1, x1 - x0)) * (W - L - R);
  const yAt = (v: number) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const clampY = (v: number) => Math.max(lo + pad / 2, Math.min(hi - pad / 2, v));
  const pts = bars.map((b) => `${xAt(b.read_at).toFixed(1)},${yAt(b.price_needs).toFixed(1)}`).join(" ");
  const ticks = [lo + pad, (lo + hi) / 2, hi - pad];
  const mon = (d: string) => new Date(d).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  const m = h.moved;
  return (
    <div data-testid="bar-over-time" style={{ display: "grid", gap: 6 }}>
      <div style={{ overflowX: "auto" }}>
        <svg viewBox={`0 0 ${W} ${H}`} width="100%" style={{ maxWidth: W, display: "block", minWidth: 320 }} role="img"
             aria-label={`What the price needed from ${h.label}, ${days[0]} to ${days[days.length - 1]}: ${bars.map((b) => fmt(b.price_needs, unit)).join(", ")}; prints ${prints.map((p) => `${p.period_end} ${fmt(p.value, unit)}`).join(", ")}`}>
          <g stroke="var(--border-soft)" strokeWidth="1">
            <line x1={L} y1={T} x2={L} y2={H - B} /><line x1={L} y1={H - B} x2={W - R} y2={H - B} />
            {ticks.map((v) => <line key={v} x1={L} y1={yAt(v)} x2={W - R} y2={yAt(v)} strokeDasharray="2 4" />)}
          </g>
          {ticks.map((v) => <text key={`t${v}`} x={L - 6} y={yAt(v) + 3} textAnchor="end" fontSize="9" fill="var(--muted)">{fmt(v, unit)}</text>)}
          <text x={L} y={H - B + 14} fontSize="10" fill="var(--text-2)">{mon(new Date(x0).toISOString())}</text>
          <text x={W - R} y={H - B + 14} textAnchor="end" fontSize="10" fill="var(--text-2)">{mon(new Date(x1).toISOString())}</text>
          <polyline fill="none" stroke="var(--accent)" strokeWidth="2.5" points={pts} />
          {bars.map((b) => <circle key={b.read_at} cx={xAt(b.read_at)} cy={yAt(b.price_needs)} r="2.5" fill="var(--accent)" />)}
          {prints.map((p) => {
            const off = p.value > hi || p.value < lo;
            const cy = yAt(clampY(p.value));
            return (
              <g key={p.period_end}>
                <circle cx={xAt(p.period_end)} cy={cy} r="4.5" fill="var(--text-2)" />
                <text x={xAt(p.period_end) + 7} y={cy + 3} fontSize="10" fill="var(--text-2)">print {fmt(p.value, unit)}{off ? (p.value > hi ? " ↑" : " ↓") : ""}</text>
              </g>
            );
          })}
        </svg>
      </div>
      <p style={{ ...muted, margin: 0 }}>
        {h.n_days} trading {h.n_days === 1 ? "day" : "days"} on record since {h.first_read}.
        {m ? <> Since {m.since} the bar moved from {fmt(m.from, unit)} to {fmt(m.to, unit)}{m.material ? ", more than half the prints' own spread" : ", within the prints' own spread"}.</> : null}
        {m?.rederived ? <> The model was refreshed on {m.rederived.on}; earlier bars may not compare one-for-one after the driver set changed.</> : null}
      </p>
      <p style={{ ...muted, margin: 0, fontSize: "0.7rem" }}>{h.basis}</p>
    </div>
  );
}

/** The blocks together, in reading order, for any surface. */
export function ExpectationsBlocks({ c, userValues, onUserValue, onEnter, editable, frontier, scale, history, numbers }: {
  c: DriverConsultation; userValues?: Record<string, number>; onUserValue?: (id: string, v: number | null) => void; onEnter?: () => void; editable?: boolean;
  frontier?: Frontier | null; scale?: DollarScale | null; history?: BarHistory | null;
  /** The line-by-line numbers. The app passes the driver table (evidence lean,
   *  reprice); without it the read's own ruler rows render as a table (the public page). */
  numbers?: React.ReactNode;
}) {
  const x = c.expectations;
  if (!x?.sentence?.text) return null;
  const topId = x.sentence.parts?.driver_id;
  // The user's rate compounded the way the bar is: the same fade shape as the read's path, anchored on their number.
  const userPath = (() => {
    const you = topId ? userValues?.[topId] : undefined;
    const p = x.path;
    if (you == null || !p?.price_needs?.length || !scale?.ok || !scale.level || p.driver_id !== scale.driver_id) return null;
    const t0 = p.price_needs[0];
    if (!t0) return null;
    const yrs = scale.years || 5;
    let v = scale.level; const out: number[] = [];
    for (let t = 0; t < yrs; t++) { const g = you * (p.price_needs[Math.min(t, p.price_needs.length - 1)] / t0); v *= 1 + g; out.push(v); }
    return out;
  })();
  return (
    <>
      <ExpectationsSentence x={x} userValue={topId ? userValues?.[topId] : null} modelRangeNote={c.price?.extreme?.note} />
      <div style={{ marginTop: 14 }}>
        <div style={{ ...label, marginBottom: 8 }}>{c.price?.extreme ? "Line by line · single-driver stress levels" : "Line by line · what the price needs from each driver"}</div>
        {numbers ?? <Ruler x={x} userValues={userValues} onUserValue={editable ? onUserValue : undefined} onEnter={onEnter} />}
      </div>
      <div style={{ marginTop: 14 }}>
        <div style={{ ...label, marginBottom: 8 }}>The path · year by year</div>
        <PathChart x={x} />
      </div>
      {history?.ok && (
        <div style={{ marginTop: 14 }}>
          <div style={{ ...label, marginBottom: 8 }}>The bar over time</div>
          <BarOverTime h={history} />
        </div>
      )}
      {frontier?.ok && (
        <div style={{ marginTop: 14 }}>
          <div style={{ ...label, marginBottom: 8 }}>The frontier · the two lines that move the price most</div>
          <FrontierGrid f={frontier} userValues={userValues} />
        </div>
      )}
      {scale && (
        <div style={{ marginTop: 14 }}>
          <div style={{ ...label, marginBottom: 8 }}>In dollars, in the world</div>
          <DollarsBlock s={scale} userPath={userPath} />
        </div>
      )}
      <div style={{ marginTop: 14 }}>
        <div style={{ ...label, marginBottom: 8 }}>Against the bar</div>
        <AgainstTheBar x={x} />
      </div>
      {x?.gap && (
        <div style={{ marginTop: 14 }}>
          <div style={{ ...label, marginBottom: 8 }}>Where the gap could sit</div>
          <WhereTheGapSits x={x} />
        </div>
      )}
    </>
  );
}
