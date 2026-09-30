"use client";

/**
 * The consultation (driver-model plan, Phase 4): one read, seven questions in
 * order. Data comes from GET /engines/drivers/{symbol}; the You column
 * reprices through POST .../reprice and is kept through the existing
 * examined-conviction capture, now carrying driver values.
 */
import React, { useCallback, useEffect, useState } from "react";
import { getDriverConsultation, getDriverFrontier, getDriverHistory, getPublicRead, repriceDrivers, recordExaminedConviction } from "@/lib/client";
import type { DriverConsultation, DriverReprice, FrontierResponse, BarHistory, DriverRow } from "@/lib/types";
import type { HoldingSnapshot } from "@/lib/signals";
import { LoadingState } from "@/components/shared/LoadingState";
import { useAuth } from "@/providers/AuthProvider";
import type { DecisionPathAction, DecisionPathIntent } from "@/lib/planDecisionIntent";
import { fmtLevel, fmtPct, humanize } from "./format";
import { makeRankedInsight, type RankedInsight } from "@/lib/insightPolicy";
import { InsightFeedback } from "@/components/insights/InsightFeedback";
import { RefreshCw } from "lucide-react";
import { cacheResearchRead, readCachedResearchRead } from "@/lib/researchReadCache";
import type { ResearchContext } from "@/lib/researchContext";

/** Rates typed into the landing page's hero table, carried into the You
 *  column when the visitor follows "record it in the demo". */
export const HERO_VALUES_KEY = "dawo_demo_you";

function takeHeroValues(symbol: string): Record<string, number> | null {
  try {
    const raw = sessionStorage.getItem(HERO_VALUES_KEY);
    if (!raw) return null;
    sessionStorage.removeItem(HERO_VALUES_KEY);
    const parsed = JSON.parse(raw);
    if (String(parsed?.symbol || "").toUpperCase() !== symbol.toUpperCase()) return null;
    const vals = parsed?.values && typeof parsed.values === "object" ? parsed.values : {};
    const out: Record<string, number> = {};
    for (const [k, v] of Object.entries(vals)) if (typeof v === "number" && Number.isFinite(v)) out[k] = v;
    return Object.keys(out).length ? out : null;
  } catch {
    return null;
  }
}
import { OccasionLede, FilingsBlock, DriverTable, FragileAssumptions, YourViewEditor, WatchPanel, RecordOnThisName, ModelCard, Block, ReadProofStrip } from "./blocks";
import { ExpectationsBlocks } from "./expectations";

function finite(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

function executiveDriverId(c: DriverConsultation): string | null {
  const explicit = c.expectations?.sentence?.parts?.driver_id;
  if (explicit && c.drivers?.[explicit]) return explicit;
  const ranked = [...(c.sensitivities || [])]
    .filter((s) => s.driver_id && c.drivers?.[s.driver_id] && !s.driver_id.startsWith("__"))
    .sort((a, b) => (b.span_pct ?? 0) - (a.span_pct ?? 0));
  return ranked[0]?.driver_id ?? Object.keys(c.drivers || {}).find((id) => !id.startsWith("__")) ?? null;
}

function marketBarCopy(c: DriverConsultation, driverId: string | null): string {
  const sentence = c.expectations?.sentence?.text;
  if (sentence) return sentence;
  const row = driverId ? c.drivers?.[driverId] : null;
  if (!row) return "Dawo can price the model, but no single driver clearly carries the read.";
  const blocked = !!row.analysis_admission?.status && row.analysis_admission.status !== "admitted";
  const need = blocked ? null : finite(row.price_implied?.value);
  const trend = finite(row.trend?.path?.[0]);
  return need != null
    ? `${row.label || humanize(driverId || "")}: today's price needs ${fmtLevel(need, row.unit)} versus trend ${fmtLevel(trend, row.unit)}.`
    : blocked
      ? `${row.label || humanize(driverId || "")}: this line is not admitted as a standalone price solve until its reported line is mapped.`
      : `${row.label || humanize(driverId || "")}: this line cannot reproduce today's price on its own.`;
}

function driverLabels(c: DriverConsultation): Array<[string, string]> {
  const m = new Map<string, string>();
  for (const [id, row] of Object.entries(c.drivers || {})) {
    if (!id.startsWith("__")) m.set(id, row?.label || humanize(id));
  }
  for (const r of c.expectations?.ruler || []) if (r.driver_id) m.set(r.driver_id, r.label || humanize(r.driver_id));
  for (const f of c.fragile || []) if (f.driver_id) m.set(f.driver_id, f.label || humanize(f.driver_id));
  return [...m.entries()].sort((a, b) => b[0].length - a[0].length);
}

function escapeRe(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function labelDriverIds(text: string | null | undefined, c: DriverConsultation): string {
  let out = text || "";
  for (const [id, label] of driverLabels(c)) {
    out = out.replace(new RegExp(`\\b${escapeRe(id)}\\b`, "gi"), label);
  }
  return out;
}

function evidenceCopy(row: DriverRow | null | undefined): string {
  const ev = row?.evidence_implied;
  if (!ev) return "No tagged claim balance yet.";
  const f = Number(ev.for || 0);
  const a = Number(ev.against || 0);
  if (ev.lean) {
    const counts = f || a ? ` (${f} for${a ? `, ${a} against` : ""})` : "";
    return `Tagged evidence leans ${ev.lean}${counts}${ev.pending ? "; more claims are still being tagged" : ""}.`;
  }
  if (ev.pending) return "Claims are still being tagged, so the evidence balance is not ready to lean on.";
  if (!ev.lean) return "No tagged claims yet; the arithmetic is visible but the evidence balance is not.";
  const counts = f || a ? ` (${f} for${a ? `, ${a} against` : ""})` : "";
  return `Tagged evidence leans ${ev.lean}${counts}.`;
}

function watchCopy(c: DriverConsultation, driverId: string | null, row: DriverRow | null | undefined): string {
  if (driverId) {
    const authored = (c.case?.watch || []).find((w) => w.driver_id === driverId);
    if (authored?.observable) {
      const observable = labelDriverIds(authored.observable, c);
      const why = labelDriverIds(authored.why, c);
      return `Next check: ${observable}${why ? ` — ${why}` : ""}.`;
    }
    const watch = (c.watches || []).find((w) => w.driver_id === driverId);
    if (watch?.summary) return `Next check: ${labelDriverIds(watch.summary, c)}.`;
  }
  const label = row?.label || (driverId ? humanize(driverId) : "the lead driver");
  return `Next check: the next ${label} print against the bar above.`;
}

function qualityCopy(c: DriverConsultation): string | null {
  const gate = c.audit?.gate;
  if (gate?.status === "blocked") {
    const first = gate.blockers?.[0]?.text;
    return `Held for repair${first ? `: ${first}` : " by the integrity gate"}.`;
  }
  if (gate?.status === "degraded") {
    const first = gate.warnings?.[0]?.text || c.audit?.flags?.find((f) => f.severity === "high" || f.severity === "medium")?.text;
    return `Needs repair${first ? `: ${first}` : " before this read is investor-ready"}.`;
  }
  const st = c.structure?.status;
  if (st === "fallback") return "Needs authored structure: the read is using the fallback revenue-growth and margin model.";
  if (st === "draft") return "Needs structure review: the model-authored driver map passes the identity check but has not been human-reviewed.";
  if ((c.audit?.n_high || 0) > 0) {
    const first = c.audit?.flags?.find((f) => f.severity === "high")?.text;
    return `Needs repair${first ? `: ${first}` : " on a serious audit flag"}.`;
  }
  if (c.price?.extreme?.note) return `Model range: ${c.price.extreme.note}.`;
  return null;
}

function positionCopy(symbol: string, holding?: HoldingSnapshot | null, isDemo = false): string {
  if (!holding?.qty) {
    return isDemo
      ? `${symbol} position context is still loading for the demo portfolio; open the portfolio view to see the live weight.`
      : `${symbol} is not currently held here; read it as a watchlist name.`;
  }
  const weight = holding.weight_pct != null ? `${Number(holding.weight_pct).toFixed(1)}% of portfolio` : "a held position";
  const pnl = holding.unrealized_pnl_pct != null ? `, ${fmtPct(Number(holding.unrealized_pnl_pct) / 100, 0)} on cost` : "";
  return `${symbol} is ${weight}${pnl}; use your own driver values below to decide whether the position still matches the plan.`;
}

type ActiveDecision = NonNullable<ResearchContext["decision"]>;

function readableDate(value: unknown, includeTime = false): string {
  if (typeof value !== "string" || !value) return "Not available";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("en", {
    month: "short",
    day: "numeric",
    year: "numeric",
    ...(includeTime ? { hour: "2-digit", minute: "2-digit", hour12: false } : {}),
    timeZone: "UTC",
    timeZoneName: includeTime ? "short" : undefined,
  }).format(date);
}

function sourceName(value: unknown): string {
  const source = typeof value === "string" ? value.toLowerCase() : "";
  if (source === "press_release") return "Company press release";
  if (source === "xbrl") return "SEC filing (XBRL)";
  if (source === "transcript") return "Company earnings call";
  if (source === "company_facts_canonical") return "SEC company facts";
  return source ? humanize(source) : "Sourced company reporting";
}

function decisionWeight(value: number | null | undefined): string | null {
  return value == null || !Number.isFinite(value) ? null : `${(value * 100).toFixed(1)}%`;
}

function DecisionEvidenceBrief({
  c,
  decision,
  symbol,
}: {
  c: DriverConsultation;
  decision: ActiveDecision;
  symbol: string;
}) {
  const driverId = executiveDriverId(c);
  const row = driverId ? c.drivers?.[driverId] : null;
  const label = row?.label || (driverId ? humanize(driverId) : "lead operating driver");
  const blocked = Boolean(row?.analysis_admission?.status && row.analysis_admission.status !== "admitted");
  const need = blocked ? null : finite(row?.price_implied?.value ?? c.expectations?.sentence?.parts?.bar);
  const trend = finite(row?.trend?.path?.[0] ?? c.expectations?.sentence?.parts?.trend);
  const latest = finite(row?.reported?.value ?? c.expectations?.sentence?.parts?.last_print);
  const period = row?.reported?.period_end ?? c.expectations?.sentence?.parts?.last_print_period ?? null;
  const source = sourceName(row?.reported?.source ?? row?.history_source);
  const checkedAt = c.audit?.gate?.checked_at ?? c.audit?.audited_at ?? c.case?.created_at ?? null;
  const checked = readableDate(checkedAt, true);
  const quality = qualityCopy(c);
  const gap = need != null && latest != null ? need - latest : null;
  const cleared = gap != null ? gap <= 0.005 : null;
  const current = decisionWeight(decision.current_weight);
  const target = decisionWeight(decision.target_weight);
  const decisionSymbols = decision.symbols.filter(Boolean);
  const isMultiNameDecision = decisionSymbols.length > 1;
  const isTrim = decision.current_weight != null && decision.target_weight != null && decision.target_weight < decision.current_weight;
  const isIncrease = decision.current_weight != null && decision.target_weight != null && decision.target_weight > decision.current_weight;
  const metricMeta = `Source: ${source} · Period: ${readableDate(period)} · Checked: ${checked}`;
  const modelMeta = `Source: Dawo price-needs model using ${source.toLowerCase()} · Period: ${readableDate(period)} · Checked: ${checked}`;

  const verdict = cleared == null
    ? "The evidence cannot be compared with the market's bar yet."
    : cleared
      ? `The latest ${label} print cleared the price's bar${gap != null ? ` by ${Math.abs(gap * 100).toFixed(1)} points` : ""}.`
      : `The latest ${label} print missed the price's bar by ${(gap! * 100).toFixed(1)} points.`;

  const position = (() => {
    const weights = current && target ? ` from ${current} to the investor-authored ${target} target` : target ? ` toward the investor-authored ${target} target` : "";
    if (cleared === false && isIncrease) {
      return `${symbol}'s operating evidence does not currently support increasing the position${weights}.`;
    }
    if (cleared === false && isTrim) {
      return `${symbol}'s operating evidence does not currently support adding to an already ${current} position. The investor-authored ${target} target reduces concentration while the latest print remains below the price's bar.`;
    }
    if (cleared === true && isIncrease) {
      return `The latest print supports the operating case, but increasing${weights} still raises portfolio dependence on one name.`;
    }
    if (cleared === true && isTrim) {
      return `The latest print supports the operating case; reducing${weights} is therefore a concentration choice, not an evidence-gap conclusion.`;
    }
    if (current && isMultiNameDecision) {
      return `${decision.title} covers ${current} of the portfolio across ${decisionSymbols.length} names. This ${symbol} read tests whether ${symbol} is earning its place inside that exposure.`;
    }
    if (current) {
      return `${symbol} is currently ${current} of the portfolio. The evidence read above shows whether that concentration is earning its place.`;
    }
    return `Use this evidence to set ${symbol}'s size in the context of the whole portfolio, not as a standalone stock verdict.`;
  })();

  const invalidation = cleared === false
    ? `This evidence-gap conclusion weakens if the next sourced ${label} print reaches ${fmtLevel(need, row?.unit ?? "pct")} and the supporting evidence remains durable.`
    : cleared === true
      ? `This support weakens if the next sourced ${label} print falls back below ${fmtLevel(need, row?.unit ?? "pct")} or the tagged evidence reverses.`
      : `A clean sourced ${label} print and an admitted price-needs solve are required before this conclusion can change.`;
  const authoredWatch = driverId ? (c.case?.watch || []).find((item) => item.driver_id === driverId) : null;
  const nextObservable = authoredWatch?.observable
    ? labelDriverIds(authoredWatch.observable, c)
    : `the next sourced ${label} print`;
  const items = [
    {
      label: "What current price requires",
      value: need == null ? "No defensible standalone bar" : `${label} at ${fmtLevel(need, row?.unit ?? "pct")}`,
      detail: `Trend ${fmtLevel(trend, row?.unit ?? "pct")} · Last print ${fmtLevel(latest, row?.unit ?? "pct")}`,
      meta: modelMeta,
    },
    {
      label: "What the latest reported result delivered",
      value: `${label} ${fmtLevel(latest, row?.unit ?? "pct")}`,
      detail: period ? `Reported for the period ended ${readableDate(period)}.` : "The reporting period is not available in this feed.",
      meta: metricMeta,
    },
    {
      label: "Did the evidence clear the bar?",
      value: cleared == null ? "Not testable" : cleared ? "Cleared" : "Missed",
      detail: verdict,
      meta: modelMeta,
    },
    {
      label: "What could invalidate this conclusion",
      value: invalidation,
      detail: evidenceCopy(row),
      meta: `Source: Sourced driver evidence · Period: Current read · Checked: ${checked}`,
    },
    {
      label: "How the evidence affects proposed size",
      value: position,
      detail: current && isMultiNameDecision
        ? `Decision exposure ${current} · ${decisionSymbols.length} names`
        : current && target
          ? `Current position ${current} · Proposed target ${target}`
          : current
            ? `Current position ${current}`
            : target
              ? `Proposed target ${target}`
              : "No position weights are attached to this decision.",
      meta: "Source: Active portfolio decision · Period: Current decision · Checked: this session",
    },
    {
      label: "When new evidence is expected",
      value: nextObservable.charAt(0).toUpperCase() + nextObservable.slice(1),
      detail: "The next report date is not published in this feed; the monitor updates when a sourced print lands.",
      meta: `Source: Research monitor · Period: Next reported period · Checked: ${checked}`,
    },
  ];

  return (
    <section
      data-decision-evidence-brief
      aria-label="Decision evidence brief"
      style={{ border: "1px solid var(--accent-border, var(--border))", borderRadius: 8, background: "var(--card)", overflow: "hidden" }}
    >
      <div style={{ padding: "14px 16px", background: "var(--accent-bg, var(--card2))", display: "grid", gap: 5 }}>
        <div style={{ fontSize: "0.68rem", color: "var(--accent-text)", textTransform: "uppercase", fontWeight: 760 }}>
          Decision evidence
        </div>
        <h2 style={{ margin: 0, color: "var(--text)", fontSize: "1.05rem", lineHeight: 1.35 }}>
          Does the evidence justify owning this much?
        </h2>
        <p style={{ margin: 0, color: "var(--text-2)", fontSize: "0.8rem", lineHeight: 1.5 }}>{decision.question}</p>
        {quality && (
          <p style={{ margin: "3px 0 0", color: "var(--tone-warn, var(--text-2))", fontSize: "0.74rem", lineHeight: 1.45 }}>
            Read quality: {quality}
          </p>
        )}
      </div>
      <dl style={{ margin: 0, display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(250px, 1fr))" }}>
        {items.map((item) => (
          <div key={item.label} style={{ padding: "13px 16px", borderTop: "1px solid var(--border-soft, var(--border))", minWidth: 0 }}>
            <dt style={{ fontSize: "0.66rem", color: "var(--text-2, var(--muted))", textTransform: "uppercase", fontWeight: 750, marginBottom: 5 }}>
              {item.label}
            </dt>
            <dd style={{ margin: 0, color: "var(--text)", fontSize: "0.88rem", fontWeight: 670, lineHeight: 1.45 }}>{item.value}</dd>
            <dd style={{ margin: "4px 0 0", color: "var(--text-2)", fontSize: "0.77rem", lineHeight: 1.45 }}>{item.detail}</dd>
            <dd style={{ margin: "7px 0 0", color: "var(--muted)", fontSize: "0.66rem", lineHeight: 1.4 }}>{item.meta}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function researchLeadInsight(c: DriverConsultation, symbol: string): RankedInsight {
  const driverId = executiveDriverId(c);
  const row = driverId ? c.drivers?.[driverId] : null;
  const label = row?.label || (driverId ? humanize(driverId) : "The lead driver");
  const blocked = Boolean(row?.analysis_admission?.status && row.analysis_admission.status !== "admitted");
  const need = blocked ? null : finite(row?.price_implied?.value);
  const trend = finite(row?.trend?.path?.[0]);
  const last = finite(row?.reported?.value);
  const reference = [trend, last].filter((value): value is number => value != null);
  const strongestReference = reference.length ? Math.max(...reference) : null;
  const gap = need != null && strongestReference != null ? need - strongestReference : null;
  const evidence = row?.evidence_implied;
  const evidenceReady = Boolean(evidence && !evidence.pending && ((evidence.for ?? 0) + (evidence.against ?? 0) > 0));
  const integrityPass = c.audit?.gate?.status !== "blocked" && c.audit?.gate?.status !== "degraded";

  if (c.price?.extreme?.note) {
    return makeRankedInsight({
      id: `research:${symbol}:${driverId ?? "lead"}:range`,
      headline: `${symbol}'s model cannot isolate a defensible single-driver requirement at today's price.`,
      whyItMatters: "Treat the displayed levels as stress tests, not as forecasts or requirements. The decision should rest on multiple assumptions and sourced company evidence.",
      context: `Model boundary: ${c.price.extreme.note}.`,
      dimensions: {
        novelty: 0.9,
        materiality: 0.92,
        decisionLeverage: 0.94,
        confidence: 0.98,
        obviousness: 0.01,
      },
    });
  }

  if (need != null) {
    return makeRankedInsight({
      id: `research:${symbol}:${driverId ?? "lead"}`,
      headline: gap != null && gap > 0.005
        ? `${symbol}'s price needs ${label} at ${fmtLevel(need, row?.unit ?? "growth")}, ${Math.abs(gap * 100).toFixed(0)} points above the stronger of trend and the last print.`
        : `${symbol}'s price is carried most by ${label} at ${fmtLevel(need, row?.unit ?? "growth")}.`,
      whyItMatters: gap != null && gap > 0.005
        ? "That gap is the assumption the position must earn; the rest of the read should test it rather than retell the company story."
        : "This is the operating line most capable of changing whether today's price and the portfolio position still make sense together.",
      context: `${label}: trend ${fmtLevel(trend, row?.unit ?? "growth")} · last print ${fmtLevel(last, row?.unit ?? "growth")}.`,
      dimensions: {
        novelty: 0.96,
        materiality: 0.9,
        decisionLeverage: 0.95,
        confidence: integrityPass ? (evidenceReady ? 0.9 : 0.7) : 0.42,
        obviousness: 0.01,
      },
    });
  }

  return makeRankedInsight({
    id: `research:${symbol}:${driverId ?? "lead"}`,
    headline: blocked
      ? `${symbol}'s lead driver is not mapped cleanly enough for a standalone price test.`
      : `No single operating driver in this read can justify ${symbol}'s current price on its own.`,
    whyItMatters: blocked
      ? "A precise conclusion would create false confidence; the driver mapping should be repaired first."
      : "The decision depends on a combination of assumptions, so a one-line bull or bear claim is not sufficient.",
    context: marketBarCopy(c, driverId),
    dimensions: {
      novelty: 0.85,
      materiality: 0.82,
      decisionLeverage: 0.88,
      confidence: blocked ? 0.45 : 0.76,
      obviousness: 0.02,
    },
  });
}

function ExecutiveReadSummary({ c, holding, symbol, isDemo = false }: { c: DriverConsultation; holding?: HoldingSnapshot | null; symbol: string; isDemo?: boolean }) {
  const driverId = executiveDriverId(c);
  const row = driverId ? c.drivers?.[driverId] : null;
  const quality = qualityCopy(c);
  const insight = researchLeadInsight(c, symbol);
  const items = [
    ...(quality ? [{ label: "Read quality", text: quality }] : []),
    { label: "Evidence", text: evidenceCopy(row) },
    { label: "Next check", text: watchCopy(c, driverId, row) },
    { label: "Position", text: positionCopy(symbol, holding, isDemo) },
  ];
  return (
    <section data-testid="executive-read" aria-label="What matters first"
             style={{ padding: "4px 0 2px", display: "grid", gap: 8 }}>
      <div style={{ fontSize: "0.7rem", letterSpacing: "0.06em", textTransform: "uppercase", color: "var(--text-2, var(--muted))", fontWeight: 700 }}>
        What matters first
      </div>
      <div style={{ border: "1px solid var(--accent-border, var(--border))", borderRadius: 8, padding: "12px", background: "var(--accent-bg, var(--card2))", display: "grid", gap: 6 }}>
        <strong style={{ color: "var(--text)", fontSize: "0.96rem", lineHeight: 1.4 }}>{insight.headline}</strong>
        <span style={{ color: "var(--text-2)", fontSize: "0.8rem", lineHeight: 1.5 }}>{insight.whyItMatters}</span>
        {insight.context && <span style={{ color: "var(--muted)", fontSize: "0.72rem", lineHeight: 1.4 }}>{insight.context}</span>}
        <InsightFeedback insightId={insight.id} surface="research" score={insight.score} />
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))", gap: 8 }}>
        {items.map((item) => (
          <div key={item.label}
               style={{ border: "1px solid var(--border-soft, rgba(255,255,255,0.08))", borderRadius: 8, padding: "9px 10px", background: "var(--card2, transparent)" }}>
            <div style={{ fontSize: "0.68rem", color: "var(--text-2, var(--muted))", textTransform: "uppercase", letterSpacing: "0.05em", fontWeight: 700, marginBottom: 4 }}>
              {item.label}
            </div>
            <div style={{ fontSize: "var(--fs-app-small, 0.85rem)", color: "var(--text)", lineHeight: 1.45 }}>{item.text}</div>
          </div>
        ))}
      </div>
    </section>
  );
}

function DecisionPaths({
  c,
  holding,
  symbol,
  userValues,
  onDecisionAction,
}: {
  c: DriverConsultation;
  holding?: HoldingSnapshot | null;
  symbol: string;
  userValues: Record<string, number>;
  onDecisionAction?: (intent: DecisionPathIntent) => void;
}) {
  const driverId = executiveDriverId(c);
  const row = driverId ? c.drivers?.[driverId] : null;
  const label = row?.label || (driverId ? humanize(driverId) : "the lead driver");
  const held = !!holding?.qty;
  const weight = holding?.weight_pct != null ? `${Number(holding.weight_pct).toFixed(1)}%` : null;
  const currentWeightPct = typeof holding?.weight_pct === "number" && Number.isFinite(holding.weight_pct) ? holding.weight_pct : null;
  const currentWeight = currentWeightPct != null ? currentWeightPct / 100 : null;
  const makeIntent = (action: DecisionPathAction): DecisionPathIntent => ({
    symbol: symbol.trim().toUpperCase(),
    action,
    source: "symbol_decision_path",
    held,
    currentWeight,
    currentWeightPct,
    driverId,
    driverLabel: label,
    unit: row?.unit ?? null,
    priceNeeds: finite(row?.price_implied?.value),
    priceNeedsStatus: c.price?.extreme ? "outside_model_range" : finite(row?.price_implied?.value) == null ? "unavailable" : "usable",
    trend: finite(row?.trend?.path?.[0]),
    lastPrint: finite(row?.reported?.value),
    userValues,
    createdAt: new Date().toISOString(),
  });
  const paths = [
    {
      key: "hold" as const,
      title: held ? "Hold it" : "Watch it",
      body: held
        ? `Keep the current ${weight ? `${weight} ` : ""}exposure if your own driver values still reprice near or above today.`
        : "Keep it on the watchlist until you have a driver view worth recording.",
    },
    {
      key: "trim" as const,
      title: "Trim it",
      body: held
        ? "Before changing size, check the portfolio path so tax lots, concentration and replacement exposure are visible."
        : "If this is a prospective buy, trimming means choosing not to add capital until the bar is easier to underwrite.",
    },
    {
      key: "add" as const,
      title: "Add to it",
      body: "Only makes sense if your assumptions reprice above today and the extra exposure still fits the portfolio plan.",
    },
    {
      key: "watch" as const,
      title: "Set the trigger",
      body: `Make the next ${label} print the condition that brings this read back to Today.`,
    },
  ];
  return (
    <section data-testid="decision-paths" aria-label="Decision paths"
             style={{ display: "grid", gap: 8, padding: "4px 0 2px" }}>
      <div style={{ fontSize: "0.7rem", letterSpacing: "0.06em", textTransform: "uppercase", color: "var(--text-2, var(--muted))", fontWeight: 700 }}>
        Decision paths
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: 8 }}>
        {paths.map((p) => (
          <button key={p.key}
               type="button"
               onClick={() => onDecisionAction?.(makeIntent(p.key))}
               style={{
                 textAlign: "left",
                 font: "inherit",
                 cursor: onDecisionAction ? "pointer" : "default",
                 border: "1px solid var(--border-soft, rgba(255,255,255,0.08))",
                 borderRadius: 8,
                 padding: "9px 10px",
                 background: "var(--card2, transparent)",
                 color: "inherit",
               }}>
            <div style={{ fontSize: "0.85rem", fontWeight: 700, color: "var(--text)", marginBottom: 4 }}>{p.title}</div>
            <div style={{ fontSize: "var(--fs-app-small, 0.82rem)", color: "var(--text-2, var(--muted))", lineHeight: 1.45 }}>{p.body}</div>
            {onDecisionAction && (
              <div aria-hidden style={{ marginTop: 7, fontSize: "0.76rem", color: "var(--accent-text, var(--accent))", fontWeight: 650 }}>
                Open path →
              </div>
            )}
          </button>
        ))}
      </div>
      <p style={{ margin: 0, fontSize: "0.78rem", color: "var(--muted)", lineHeight: 1.45 }}>
        {held
          ? `These are research paths for your ${symbol} position, not orders. Dawo shows the math; you decide whether any path matches your plan.`
          : `These are research paths for ${symbol}, not orders. Record a view only if you want Dawo to watch the next print.`}
      </p>
    </section>
  );
}

export function ConsultationPage({ symbol, holding, region = "us", initial, children, decision, onDecisionAction }: {
  symbol: string; holding?: HoldingSnapshot | null; region?: string;
  /** Test seam: skip the fetch and render this. */
  initial?: DriverConsultation | null;
  /** Rendered inside "Show your work", below the model card. */
  children?: React.ReactNode;
  decision?: ActiveDecision | null;
  onDecisionAction?: (intent: DecisionPathIntent) => void;
}) {
  const [c, setC] = useState<DriverConsultation | null>(initial ?? null);
  const [loading, setLoading] = useState(!initial);
  const [error, setError] = useState<string | null>(null);
  const [readSource, setReadSource] = useState<"live" | "cached">("live");
  const [cachedAt, setCachedAt] = useState<string | null>(null);
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [userValues, setUserValues] = useState<Record<string, number>>({});
  const [reprice, setReprice] = useState<DriverReprice | null>(null);
  const [repricing, setRepricing] = useState(false);
  const [capturing, setCapturing] = useState(false);
  const [captured, setCaptured] = useState(false);
  const { isDemoSession } = useAuth();
  const [seeded, setSeeded] = useState(false);
  // Release 2: the frontier and the bar in dollars load beside the read (cached an hour server-side).
  const [frontier, setFrontier] = useState<FrontierResponse | null>(null);
  // Release 3: the bar over time for the driver the price rests on.
  const [history, setHistory] = useState<BarHistory | null>(null);
  const topDriver = c?.expectations?.sentence?.parts?.driver_id || null;
  useEffect(() => {
    let alive = true;
    setHistory(null);
    if (!topDriver) return;
    try {
      Promise.resolve(getDriverHistory(symbol, topDriver, region)).then((r) => { if (alive && r?.ok) setHistory(r); }).catch(() => undefined);
    } catch { /* the read stands without it */ }
    return () => { alive = false; };
  }, [symbol, region, topDriver]);
  useEffect(() => {
    let alive = true;
    setFrontier(null);
    try {
      Promise.resolve(getDriverFrontier(symbol, region)).then((r) => { if (alive && r?.ok) setFrontier(r); }).catch(() => undefined);
    } catch { /* the read stands without it */ }
    return () => { alive = false; };
  }, [symbol, region]);

  // The rates typed on the landing page arrive in the You column, and the
  // read reprices on them once it has loaded, so the number the visitor just
  // typed is the first thing they see move.
  useEffect(() => {
    const vals = takeHeroValues(symbol);
    if (vals) { setUserValues(vals); setSeeded(true); }
  }, [symbol]);

  useEffect(() => {
    if (initial) {
      setC(initial);
      setReadSource("live");
      setCachedAt(null);
      setLoading(false);
      setError(null);
      return;
    }
    let alive = true;
    const cached = readCachedResearchRead(symbol, region);
    let shown = Boolean(cached?.data);
    let remaining = 2;
    setError(null);
    if (cached?.data) {
      setC(cached.data);
      setReadSource("cached");
      setCachedAt(cached.savedAt);
      setLoading(false);
    } else {
      setC(null);
      setLoading(true);
      setCachedAt(null);
    }

    const accept = (read: DriverConsultation | null | undefined) => {
      if (!alive || !read) return;
      shown = true;
      setC(read);
      setReadSource("live");
      setCachedAt(null);
      setLoading(false);
      cacheResearchRead(symbol, region, read);
    };
    const finish = () => {
      remaining -= 1;
      if (!alive || remaining > 0) return;
      setLoading(false);
      if (!shown) {
        setError("We could not refresh this sourced read right now.");
      }
    };

    getPublicRead(symbol, region)
      .then((r) => {
        if (r?.ok) accept(r as DriverConsultation);
      })
      .catch(() => undefined)
      .finally(finish);
    getDriverConsultation(symbol, region)
      .then(accept)
      .catch(() => undefined)
      .finally(finish);
    return () => { alive = false; };
  }, [symbol, region, initial, loadAttempt]);

  const onUserValue = useCallback((id: string, v: number | null) => {
    setUserValues((prev) => {
      const next = { ...prev };
      if (v == null) delete next[id]; else next[id] = v;
      return next;
    });
    setCaptured(false);
  }, []);

  const onReset = useCallback(() => { setUserValues({}); setReprice(null); setCaptured(false); }, []);

  const onReprice = useCallback(async () => {
    setRepricing(true);
    try { setReprice(await repriceDrivers(symbol, userValues, region)); }
    catch (e: any) { setReprice({ ok: false, reason: e?.message || "reprice failed" }); }
    finally { setRepricing(false); }
  }, [symbol, userValues, region]);

  useEffect(() => {
    if (!seeded || !c?.ok) return;
    setSeeded(false);
    onReprice();
  }, [seeded, c, onReprice]);

  const onCapture = useCallback(async (p: { stance: string; reason: string; revisit_driver_id: string | null; comparator: string; threshold: number | null; relative_to_bar?: boolean }) => {
    setCapturing(true);
    try {
      const res = await recordExaminedConviction({
        symbol, stance_action: p.stance as any, reason: p.reason, region,
        trigger_provenance: c?.occasion?.kind === "price" ? "price" : "pull",
        user_driver_values: userValues, repriced_value: reprice?.price ?? null,
        revisit_driver_id: p.revisit_driver_id, revisit_comparator: (p.revisit_driver_id ? p.comparator : null) as any,
        revisit_threshold: p.revisit_driver_id ? p.threshold : null,
        revisit_relative_to_bar: !!(p.revisit_driver_id && p.relative_to_bar),
        revisit_condition: p.revisit_driver_id && p.relative_to_bar
          ? `${p.revisit_driver_id.replace(/_/g, " ")}: the next print, against what the price needs that day`
          : p.revisit_driver_id && p.threshold != null
            ? `${p.revisit_driver_id.replace(/_/g, " ")} ${p.comparator} ${(p.threshold * 100).toFixed(1)}% at next print` : undefined,
      });
      if (res?.ok) {
        setCaptured(true);
        try { setC(await getDriverConsultation(symbol, region)); } catch { /* keep the page */ }
        try { window.dispatchEvent(new CustomEvent("dawo:conviction-recorded", { detail: { symbol } })); } catch { /* no window */ }
      }
    } finally { setCapturing(false); }
  }, [symbol, region, userValues, reprice, c]);

  const held: HoldingSnapshot | null = holding && holding.qty != null ? holding
    : c?.position?.qty ? ({ qty: c.position.qty, avg_cost: c.position.avg_cost ?? null, mkt_value: c.position.mkt_value ?? null,
                            weight_pct: c.position.weight_pct ?? null, unrealized_pnl_pct: c.position.unrealized_pnl_pct ?? null } as unknown as HoldingSnapshot)
    : null;
  if (loading && !c) return <LoadingState message={`Opening the sourced read for ${symbol}…`} variant="card" showProgress />;
  if (error || !c) {
    return (
      <section role="status" style={{ display: "grid", gap: 10, padding: 16, border: "1px solid var(--tone-warn-border, var(--border))", borderRadius: 8, background: "var(--card)" }}>
        <strong style={{ color: "var(--text)", fontSize: "0.92rem" }}>This read is temporarily unavailable</strong>
        <p style={{ color: "var(--text-2, var(--muted))", fontSize: "0.84rem", lineHeight: 1.55, margin: 0 }}>
          Your portfolio decision is still intact. Retry the sourced read, or return to Decisions and continue with the evidence marked incomplete.
        </p>
        <button
          type="button"
          onClick={() => setLoadAttempt((attempt) => attempt + 1)}
          style={{ display: "inline-flex", alignItems: "center", gap: 6, justifySelf: "start", border: "1px solid var(--border)", borderRadius: 8, background: "var(--card2)", color: "var(--text)", padding: "7px 10px", font: "inherit", fontSize: "0.78rem", fontWeight: 700, cursor: "pointer" }}
        >
          <RefreshCw size={14} aria-hidden />
          Retry read
        </button>
      </section>
    );
  }
  const cachedNotice = readSource === "cached" ? (
    <div role="status" style={{ padding: "9px 11px", border: "1px solid var(--tone-warn-border, var(--border))", borderRadius: 8, background: "var(--tone-warn-bg, var(--card2))", color: "var(--text-2)", fontSize: "0.78rem", lineHeight: 1.5 }}>
      Showing the last saved read{cachedAt ? ` from ${new Date(cachedAt).toLocaleString()}` : ""}. Live refresh is unavailable, so verify new facts before recording the final decision.
    </div>
  ) : null;
  if (!c.ok) {
    return (
      <div style={{ display: "grid", gap: 12, gridTemplateColumns: "minmax(0, 1fr)" }}>
        {cachedNotice}
        <OccasionLede occasion={c.occasion ?? null} holding={held} capture={c.capture ?? null} />
        <section data-rail-section="needs" data-section-label="What the price needs" style={{ padding: "14px 16px", borderRadius: 10, border: "1px solid var(--border)", background: "var(--card)" }}>
          <p style={{ fontSize: "0.9rem", color: "var(--text-2, var(--text))", lineHeight: 1.55 }}>
            This name cannot be priced yet: {c.reason || c.error || "no model inputs"}. {c.structure ? `Its structure is ${c.structure.archetype} (${c.structure.status}).` : ""}
          </p>
        </section>
        <ModelCard c={c}>{children}</ModelCard>
      </div>
    );
  }
  const gate = c.audit?.gate;
  if (gate?.status === "blocked") {
    const blockers = gate.blockers || [];
    return (
      <div style={{ display: "grid", gap: 12, gridTemplateColumns: "minmax(0, 1fr)" }}>
        {cachedNotice}
        {isDemoSession && (
          <p data-testid="demo-strip" style={{ margin: 0, fontSize: "0.82rem", color: "var(--muted)", display: "flex", gap: 8, flexWrap: "wrap", alignItems: "baseline" }}>
            <span>
              {held?.qty ? "The demo portfolio position" : "The demo portfolio read"}{held?.weight_pct != null ? `, ${Number(held.weight_pct).toFixed(0)}% of it` : ""}. Yours runs on your own holdings.
            </span>
            <a href="/#portfolio" style={{ color: "var(--accent-text)", fontWeight: 600 }}>The demo portfolio →</a>
          </p>
        )}
        <OccasionLede occasion={c.occasion ?? null} holding={held} capture={c.capture ?? null} />
        <Block id="needs" eyebrowText="Analysis integrity" title="This read is held for repair">
          <p style={{ margin: "0 0 8px", color: "var(--text-2, var(--text))", fontSize: "0.92rem", lineHeight: 1.55 }}>
            Dawo found a contradiction in the arithmetic or accounting for this read, so it is not publishing the price-needs story yet.
          </p>
          {blockers.length > 0 && (
            <ul style={{ margin: 0, paddingLeft: 0, listStyle: "none", display: "grid", gap: 7 }}>
              {blockers.map((b, i) => (
                <li key={`${b.code}-${i}`} data-code={b.code} style={{ display: "flex", gap: 8, alignItems: "baseline", color: "var(--text)", fontSize: "0.86rem", lineHeight: 1.45 }}>
                  <span aria-hidden style={{ display: "inline-block", width: 7, height: 7, borderRadius: 999, background: "var(--tone-bad)", flex: "0 0 auto", position: "relative", top: -1 }} />
                  <span>{b.text}</span>
                </li>
              ))}
            </ul>
          )}
        </Block>
        <FilingsBlock c={c} />
        <ModelCard c={c}>{children}</ModelCard>
      </div>
    );
  }
  return (
    <div style={{ display: "grid", gap: 12, gridTemplateColumns: "minmax(0, 1fr)" }}>
      {cachedNotice}
      {isDemoSession && (
        <p data-testid="demo-strip" style={{ margin: 0, fontSize: "0.82rem", color: "var(--muted)", display: "flex", gap: 8, flexWrap: "wrap", alignItems: "baseline" }}>
          <span>
            {held?.qty ? "The demo portfolio position" : "The demo portfolio read"}{held?.weight_pct != null ? `, ${Number(held.weight_pct).toFixed(0)}% of it` : ""}. Yours runs on your own holdings.
          </span>
          <a href="/#portfolio" style={{ color: "var(--accent-text)", fontWeight: 600 }}>The demo portfolio →</a>
        </p>
      )}
      <OccasionLede occasion={c.occasion ?? null} holding={held} capture={c.capture ?? null} />
      {decision ? (
        <DecisionEvidenceBrief c={c} decision={decision} symbol={symbol} />
      ) : (
        <ExecutiveReadSummary c={c} holding={held} symbol={symbol} isDemo={isDemoSession} />
      )}
      <ReadProofStrip c={c} history={history} />
      <DecisionPaths c={c} holding={held} symbol={symbol} userValues={userValues} onDecisionAction={onDecisionAction} />
      {/* What the Price Needs (release 1): the sentence, the ruler, the path and
          the yardsticks are the front door; the driver table folds beneath as
          "the numbers". Both read the same values. */}
      {c.expectations?.sentence?.text ? (
        <>
          <Block
            id="needs"
            eyebrowText={c.price?.extreme ? "Model boundary" : "What the price needs"}
            title={c.price?.extreme ? "What can this model defend?" : "What does today's price need to be true?"}
          >
            {/* 2026-09-12: one table, not two. The driver table (evidence lean, the
                reprice row) is the block's line-by-line numbers; the folded copy
                under "The numbers" is gone. */}
            <ExpectationsBlocks c={c} userValues={userValues} onUserValue={onUserValue} onEnter={onReprice} editable
                                frontier={frontier?.frontier ?? null} scale={frontier?.scale ?? null} history={history}
                                numbers={c.drivers && Object.keys(c.drivers).some((k) => !k.startsWith("__"))
                                  ? <DriverTable bare c={c} userValues={userValues} onUserValue={onUserValue} editable
                                                 reprice={reprice} repricing={repricing} onReprice={onReprice} onReset={onReset} />
                                  : undefined} />
          </Block>
          <FilingsBlock c={c} />
        </>
      ) : (
        <>
          <FilingsBlock c={c} />
          <DriverTable c={c} userValues={userValues} onUserValue={onUserValue} editable
                       reprice={reprice} repricing={repricing} onReprice={onReprice} onReset={onReset} />
        </>
      )}
      <FragileAssumptions c={c} />
      <YourViewEditor c={c} holding={held} userValues={userValues} reprice={reprice} repricing={repricing}
                      onReprice={onReprice} onCapture={onCapture} capturing={capturing} captured={captured} />
      <WatchPanel c={c} capture={c.capture ?? null} />
      <RecordOnThisName c={c} symbol={symbol} />
      <ModelCard c={c}>{children}</ModelCard>
      {/* The exit from a read: the same read, the same record, from the
          assistant a person already uses. Shown to everyone; in the demo it
          is the strongest moment to say it. */}
      <p data-testid="connector-exit" style={{ margin: 0, fontSize: "0.82rem", color: "var(--muted)" }}>
        Use this read, the watches and your record from Claude or ChatGPT:{" "}
        <a href="/connect" target="_blank" rel="noopener noreferrer" style={{ color: "var(--accent-text)", fontWeight: 600 }}>connect Dawo to your assistant →</a>
      </p>
    </div>
  );
}
