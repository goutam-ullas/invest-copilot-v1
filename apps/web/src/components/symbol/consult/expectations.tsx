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
import type { DriverConsultation, Expectations, Frontier, DollarScale, BarHistory } from "@/lib/types";
import { YouInput } from "./YouInput";

const muted: React.CSSProperties = { fontSize: "0.85rem", color: "var(--text-2, var(--muted))", lineHeight: 1.5 };
const label: React.CSSProperties = { fontSize: "0.7rem", letterSpacing: "0.06em", textTransform: "uppercase", color: "var(--text-2, var(--muted))", fontWeight: 700 };

/** Whole percentage points by default: the blocks are read, the table keeps the decimals. */
function fmt(v: number | null | undefined, unit: string, d = 0): string {
  if (v == null || Number.isNaN(v)) return "—";
  if (unit === "ratio") return `${(v * 100).toFixed(Math.max(d, 1))}%`;
  return `${v > 0 ? "+" : ""}${(v * 100).toFixed(d)}%`;
}

// ── The sentence ────────────────────────────────────────────────────────────
export function ExpectationsSentence({ x, userValue }: { x: Expectations | null | undefined; userValue?: number | null }) {
  const s = x?.sentence;
  if (!s?.text) return null;
  const p = s.parts || {};
  const unit = p.unit || "pct";
  return (
    <div data-testid="expectations-sentence" style={{ display: "grid", gap: 10 }}>
      <p style={{ margin: 0, fontSize: "1.08rem", lineHeight: 1.5, color: "var(--text)" }}>{s.text}</p>
      {s.sub && <p style={{ ...muted, margin: 0 }}>{s.sub}</p>}
      {p.driver_id && (
        <div style={{ display: "flex", gap: 22, flexWrap: "wrap" }}>
          <Stat k="Last printed" v={fmt(p.last_print, unit)} />
          <Stat k="Trend, year one" v={fmt(p.trend, unit)} />
          <Stat k="Price needs, year one" v={fmt(p.bar, unit)} tone="var(--accent-text, var(--accent))" />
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
export function Ruler({ x, userValues, onUserValue, onEnter, limit = 3 }: {
  x: Expectations | null | undefined;
  userValues?: Record<string, number>;
  onUserValue?: (id: string, v: number | null) => void;
  onEnter?: () => void;
  /** Rows shown before the fold; the rest sit under "N more lines". */
  limit?: number;
}) {
  const all = x?.ruler || [];
  if (!all.length) return null;
  const rows = all.slice(0, limit);
  const rest = all.slice(limit);
  const renderRow = (r: NonNullable<Expectations["ruler"]>[number]) => {
        const you = userValues?.[r.driver_id];
        const lo = r.scale.min, hi = r.scale.max;
        const marks = [you].filter((v): v is number => v != null);
        const span = Math.max(hi, ...marks) - Math.min(lo, ...marks);
        const min = Math.min(lo, ...marks);
        const pos = (v: number) => `${Math.max(0, Math.min(100, ((v - min) / span) * 100))}%`;
        const editable = !!onUserValue && !r.unpriceable && r.unit !== "ratio";
        const lp = r.last_print?.value;
        const printOff = lp != null && (lp > min + span || lp < min);
        return (
          <div key={r.driver_id} className="rulerRow" style={{ display: "grid", gridTemplateColumns: "minmax(120px, 170px) minmax(0, 1fr) auto", gap: 12, alignItems: "center" }}>
            <div style={{ fontSize: "var(--fs-app-body, 0.95rem)", color: "var(--text)", lineHeight: 1.3 }}>
              {r.label}
              <span style={{ ...muted, display: "block", fontSize: "var(--fs-app-tick, 0.75rem)" }}>
                {r.unit === "ratio" ? "ratio" : "year one"}{r.last_print?.n ? ` · ${r.last_print.n} prints` : ""}
              </span>
            </div>
            <div style={{ minWidth: 0 }}>
              <div style={{ position: "relative", height: 34, borderRadius: 4, background: "var(--card2, var(--border-soft))", border: "1px solid var(--border-soft)" }}>
                {lp != null && !printOff && <Tick at={pos(lp)} kind="print" text={`print ${fmt(lp, r.unit)}`} />}
                {r.trend != null && <Tick at={pos(r.trend)} kind="trend" text={`trend ${fmt(r.trend, r.unit)}`} />}
                {r.street != null && <Tick at={pos(r.street)} kind="street" text={`street ${fmt(r.street, r.unit)}`} title={r.street_basis || undefined} />}
                {r.price_needs != null && <Tick at={pos(r.price_needs)} kind="needs" text={`price needs ${fmt(r.price_needs, r.unit)}`} top />}
                {you != null && <Tick at={pos(you)} kind="you" text={`you ${fmt(you, r.unit)}`} top />}
                {lp != null && printOff && (
                  <span data-tick="print-off" className="rd-num" style={{ position: "absolute", top: "50%", transform: "translateY(-50%)", [lp > min + span ? "right" : "left"]: 6, fontSize: "var(--fs-app-tick, 0.75rem)", color: "var(--text-2)", fontWeight: 600, whiteSpace: "nowrap" } as React.CSSProperties}>
                    {lp > min + span ? `print ${fmt(lp, r.unit)} →` : `← print ${fmt(lp, r.unit)}`}
                  </span>
                )}
              </div>
              {/* The axis row carries the "cannot reach it alone" note between the
                  bounds, so it never sits on top of a marker's label. */}
              <div style={{ display: "flex", justifyContent: "space-between", gap: 8, ...muted, fontSize: "0.66rem", marginTop: 2 }}>
                <span aria-hidden>{fmt(min, r.unit)}</span>
                {r.price_needs == null && <span style={{ color: "var(--muted)", fontStyle: "italic" }}>{r.unpriceable ? "unpriceable until observed" : "alone, cannot reach the price"}</span>}
                <span aria-hidden>{fmt(min + span, r.unit)}</span>
              </div>
            </div>
            <div style={{ width: 84 }}>
              {editable
                ? <YouInput id={r.driver_id} label={r.label} unit={r.unit} t0={r.trend} value={you} onValue={onUserValue!} onEnter={onEnter} />
                : <span style={{ ...muted, fontSize: "var(--fs-app-tick, 0.75rem)" }}>{r.unit === "ratio" ? "holds" : ""}</span>}
            </div>
          </div>
        );
  };
  const unreachable = rest.filter((r) => r.price_needs == null).length;
  return (
    <div data-testid="ruler" style={{ display: "grid", gap: 12 }}>
      {rows.map(renderRow)}
      {rest.length > 0 && (
        <details data-testid="ruler-more" style={{ borderTop: "1px solid var(--border-soft)", paddingTop: 6 }}>
          <summary style={{ cursor: "pointer", listStyle: "none", fontSize: "var(--fs-app-small, 0.85rem)", color: "var(--accent-text, var(--accent))", fontWeight: 600 }}>
            ▸ {rest.length} more {rest.length === 1 ? "line" : "lines"}{unreachable === rest.length ? ", none can reach the price alone" : unreachable ? `, ${unreachable} cannot reach the price alone` : ""}
          </summary>
          <div style={{ display: "grid", gap: 12, marginTop: 10 }}>{rest.map(renderRow)}</div>
        </details>
      )}
      <div style={{ ...muted, fontSize: "var(--fs-app-tick, 0.75rem)", display: "flex", gap: 12, flexWrap: "wrap" }} aria-label="legend">
        <span><i style={{ display: "inline-block", width: 10, height: 3, background: "var(--muted)", marginRight: 5, verticalAlign: "middle" }} />last print</span>
        <span><i style={{ display: "inline-block", width: 10, height: 3, background: "var(--text-2)", marginRight: 5, verticalAlign: "middle" }} />trend</span>
        <span><i style={{ display: "inline-block", width: 10, height: 3, background: "var(--tone-warn)", marginRight: 5, verticalAlign: "middle" }} />street (a forecast)</span>
        <span><i style={{ display: "inline-block", width: 10, height: 3, background: "var(--accent)", marginRight: 5, verticalAlign: "middle" }} />price needs</span>
        <span><i style={{ display: "inline-block", width: 10, height: 3, background: "var(--tone-info, #a78bfa)", marginRight: 5, verticalAlign: "middle" }} />you</span>
      </div>
    </div>
  );
}

function Tick({ at, kind, text, top, title }: { at: string; kind: "print" | "trend" | "street" | "needs" | "you"; text: string; top?: boolean; title?: string }) {
  const color = kind === "print" ? "var(--muted)" : kind === "trend" ? "var(--text-2)" : kind === "street" ? "var(--tone-warn)" : kind === "needs" ? "var(--accent)" : "var(--tone-info, #a78bfa)";
  const strong = kind === "needs" || kind === "you";
  return (
    <span data-tick={kind} title={title} style={{ position: "absolute", left: at, top: 0, bottom: 0, width: strong ? 3 : 2, background: color, transform: "translateX(-1px)" }}>
      <i className="rd-num" style={{ position: "absolute", left: "50%", transform: "translateX(-50%)", [top ? "top" : "bottom"]: -1, fontStyle: "normal", fontSize: "var(--fs-app-tick, 0.75rem)", whiteSpace: "nowrap",
                                     padding: "0 4px", borderRadius: 3, color, fontWeight: strong ? 600 : 400,
                                     background: strong ? (kind === "needs" ? "var(--accent-bg, var(--card))" : "var(--tone-info-bg, var(--card))") : "var(--card)",
                                     border: "1px solid var(--border-soft)" } as React.CSSProperties}>{text}</i>
    </span>
  );
}

// ── The path ────────────────────────────────────────────────────────────────
export function PathChart({ x }: { x: Expectations | null | undefined }) {
  const p = x?.path;
  if (!p || !p.price_needs?.length) return null;
  const W = 560, H = 190, L = 48, R = 72, T = 16, B = 30;
  const n = p.price_needs.length;
  const series: Array<{ key: string; vals: Array<number | null>; color: string; width: number; dash?: string; name: string }> = [
    { key: "trend", vals: p.trend || [], color: "var(--text-2)", width: 2, name: "trend" },
    ...(p.street ? [{ key: "street", vals: p.street, color: "var(--tone-warn)", width: 2, dash: "5 4", name: "street" }] : []),
    { key: "needs", vals: p.price_needs, color: "var(--accent)", width: 3, name: "price needs" },
  ];
  // The scale is the paths' own: a hyper-growth print (NVDA's +117%) would
  // otherwise squash the lines into the bottom of the chart. The print is
  // drawn at the edge with an arrow when it sits outside the scale.
  const all = [...series.flatMap((s) => s.vals.filter((v): v is number => v != null)), 0];
  let lo = Math.min(...all), hi = Math.max(...all);
  if (hi === lo) hi = lo + 0.1;
  const pad = (hi - lo) * 0.08; lo -= pad; hi += pad;
  const xAt = (i: number) => L + ((i + 1) / n) * (W - L - R);
  const yAt = (v: number) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const pts = (vals: Array<number | null>) => vals.map((v, i) => (v == null ? null : `${xAt(i).toFixed(1)},${yAt(v).toFixed(1)}`)).filter(Boolean).join(" ");
  const ticks = [lo + pad, (lo + hi) / 2, hi - pad];
  const unit = p.unit || "pct";
  return (
    <div data-testid="path-chart" style={{ display: "grid", gap: 6 }}>
      <div style={{ overflowX: "auto" }}>
        <svg viewBox={`0 0 ${W} ${H}`} width="100%" style={{ maxWidth: W, display: "block", minWidth: 320 }} role="img"
             aria-label={`${p.label}: what the price needs year by year (${p.price_needs.map((v) => fmt(v, unit)).join(", ")}) beside the trend (${(p.trend || []).map((v) => fmt(v, unit)).join(", ")})`}>
          <g stroke="var(--border-soft)" strokeWidth="1">
            <line x1={L} y1={T} x2={L} y2={H - B} /><line x1={L} y1={H - B} x2={W - R} y2={H - B} />
            {ticks.map((t) => <line key={t} x1={L} y1={yAt(t)} x2={W - R} y2={yAt(t)} strokeDasharray="2 4" />)}
          </g>
          {ticks.map((t) => <text key={`t${t}`} x={L - 6} y={yAt(t) + 3} textAnchor="end" fontSize="9" fill="var(--muted)">{fmt(t, unit)}</text>)}
          {p.years.map((y, i) => <text key={y} x={xAt(i)} y={H - B + 14} textAnchor="middle" fontSize="9" fill="var(--muted)">year {y}</text>)}
          {p.last_print?.value != null && <text x={L} y={H - B + 14} textAnchor="middle" fontSize="9" fill="var(--muted)">last print</text>}
          {series.map((s) => <polyline key={s.key} fill="none" stroke={s.color} strokeWidth={s.width} strokeDasharray={s.dash} points={pts(s.vals)} />)}
          {p.last_print?.value != null && (() => {
            const off = p.last_print!.value! > hi - pad || p.last_print!.value! < lo + pad;
            const cy = yAt(Math.max(lo + pad, Math.min(p.last_print!.value!, hi - pad)));
            return (
              <>
                <circle cx={L} cy={cy} r="4" fill="var(--muted)" />
                <text x={L + 8} y={cy + 3} fontSize="9" fill="var(--muted)">{fmt(p.last_print!.value, unit)}{off ? (p.last_print!.value! > hi ? " ↑ off the scale" : " ↓ off the scale") : ""}</text>
              </>
            );
          })()}
          {series.map((s) => {
            const last = [...s.vals].reverse().find((v) => v != null);
            return last == null ? null : <text key={`l${s.key}`} x={W - R + 6} y={yAt(last) + 3} fontSize="9" fill={s.color} fontWeight={s.key === "needs" ? 600 : 400}>{s.name}</text>;
          })}
        </svg>
      </div>
      <p style={{ ...muted, margin: 0, fontSize: "0.74rem" }}>{p.basis}</p>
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
      <p style={{ ...muted, margin: 0 }}>Each yardstick against the bar on <b style={{ color: "var(--text)" }}>{a.label}</b> ({fmt(a.bar, a.unit)} next year). Six words, no magnitudes.</p>
      {a.lines.map((l) => (
        <div key={l.yardstick} style={{ display: "grid", gridTemplateColumns: "minmax(120px, 170px) minmax(0, 1fr)", gap: 12, fontSize: "0.84rem", alignItems: "baseline" }}>
          <span style={{ color: "var(--muted)" }}>{l.yardstick}</span>
          <span><b style={{ color: tone(l.state) }}>{l.state}</b> · {l.detail}{l.source ? <span style={{ ...muted, marginLeft: 6, fontSize: "0.7rem" }}>{l.source}</span> : null}</span>
        </div>
      ))}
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
  return Math.abs(levels[best] - v) <= Math.abs(levels[1] - levels[0]) / 2 + 1e-9 ? best : -1;
};

export function FrontierGrid({ f, userValues }: { f: Frontier | null | undefined; userValues?: Record<string, number> }) {
  if (!f?.ok || !f.axes || !f.cells || !f.states) return null;
  const a = f.axes.a;
  const b = f.axes.b ?? null;
  const ia = nearest(a.levels, a.last_print), ib = b ? nearest(b.levels, b.last_print) : -1;
  const ta = nearest(a.levels, a.trend), tb = b ? nearest(b.levels, b.trend) : -1;
  const ya = nearest(a.levels, userValues?.[a.driver_id]), yb = b ? nearest(b.levels, userValues?.[b.driver_id]) : -1;
  // The line is filled, not outlined: a reader finds it in one look.
  const tone = (st: string | null) => st === "on" ? { background: "color-mix(in srgb, var(--accent) 22%, transparent)", color: "var(--accent-text, var(--accent))", border: "1px solid var(--accent)", fontWeight: 700 }
    : st === "above" ? { background: "var(--tone-good-bg)", color: "var(--tone-good)", border: "1px solid transparent" }
    : st === "below" ? { background: "var(--tone-bad-bg)", color: "var(--tone-bad)", border: "1px solid transparent" }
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
        {" "}The filled cells are where today&apos;s price ({usd(f.spot)}) sits: <span style={{ color: "var(--tone-good)" }}>above</span> and <span style={{ color: "var(--tone-bad)" }}>below</span> are positions on the grid, not judgements.
      </p>
      <div style={{ overflowX: "auto" }}>
        <div style={{ display: "grid", gridTemplateColumns: `minmax(${b ? 96 : 24}px, auto) repeat(${a.levels.length}, minmax(56px, 1fr))`, gap: 3, minWidth: 460 }} role="table" aria-label={b ? `${a.label} across, ${b.label} down; model prices` : `${a.label} across; model prices`}>
          <div style={{ ...head, textAlign: "right" }} aria-hidden>{b ? `${b.label} ↓ · ${a.label} →` : `${a.label} →`}</div>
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
        {m?.rederived ? <> The model was re-derived on {m.rederived.on} (v{m.rederived.from_version} → v{m.rederived.to_version}); earlier days measured a different line.</> : null}
      </p>
      <p style={{ ...muted, margin: 0, fontSize: "0.7rem" }}>{h.basis}</p>
    </div>
  );
}

/** The blocks together, in reading order, for any surface. */
export function ExpectationsBlocks({ c, userValues, onUserValue, onEnter, editable, frontier, scale, history }: {
  c: DriverConsultation; userValues?: Record<string, number>; onUserValue?: (id: string, v: number | null) => void; onEnter?: () => void; editable?: boolean;
  frontier?: Frontier | null; scale?: DollarScale | null; history?: BarHistory | null;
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
      <ExpectationsSentence x={x} userValue={topId ? userValues?.[topId] : null} />
      <div style={{ marginTop: 14 }}>
        <div style={{ ...label, marginBottom: 8 }}>Where the bar sits · each line on its own scale</div>
        <Ruler x={x} userValues={userValues} onUserValue={editable ? onUserValue : undefined} onEnter={onEnter} />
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
    </>
  );
}
