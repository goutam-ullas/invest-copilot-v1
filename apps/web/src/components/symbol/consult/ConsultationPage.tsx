"use client";

/**
 * The consultation (driver-model plan, Phase 4): one read, seven questions in
 * order. Data comes from GET /engines/drivers/{symbol}; the You column
 * reprices through POST .../reprice and is kept through the existing
 * examined-conviction capture, now carrying driver values.
 */
import React, { useCallback, useEffect, useState } from "react";
import { getDriverConsultation, getDriverFrontier, getDriverHistory, repriceDrivers, recordExaminedConviction } from "@/lib/client";
import type { DriverConsultation, DriverReprice, FrontierResponse, BarHistory } from "@/lib/types";
import type { HoldingSnapshot } from "@/lib/signals";
import { LoadingState } from "@/components/shared/LoadingState";
import { useAuth } from "@/providers/AuthProvider";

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
import { OccasionLede, FilingsBlock, DriverTable, FragileAssumptions, YourViewEditor, WatchPanel, RecordOnThisName, ModelCard, Block } from "./blocks";
import { ExpectationsBlocks } from "./expectations";

export function ConsultationPage({ symbol, holding, region = "us", initial, children }: {
  symbol: string; holding?: HoldingSnapshot | null; region?: string;
  /** Test seam: skip the fetch and render this. */
  initial?: DriverConsultation | null;
  /** Rendered inside "Show your work", below the model card. */
  children?: React.ReactNode;
}) {
  const [c, setC] = useState<DriverConsultation | null>(initial ?? null);
  const [loading, setLoading] = useState(!initial);
  const [error, setError] = useState<string | null>(null);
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
    if (initial) return;
    let alive = true;
    setLoading(true); setError(null);
    getDriverConsultation(symbol, region)
      .then((r) => { if (alive) setC(r); })
      .catch((e) => { if (alive) setError(e?.message || "could not load the consultation"); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [symbol, region, initial]);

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
  if (loading) return <LoadingState message={`Building the consultation for ${symbol}…`} variant="card" />;
  if (error || !c) return <p style={{ color: "var(--muted)", fontSize: "0.85rem" }}>The consultation could not be loaded: {error || "no data"}.</p>;
  if (!c.ok) {
    return (
      <div style={{ display: "grid", gap: 12, gridTemplateColumns: "minmax(0, 1fr)" }}>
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
        {isDemoSession && (
          <p data-testid="demo-strip" style={{ margin: 0, fontSize: "0.82rem", color: "var(--muted)", display: "flex", gap: 8, flexWrap: "wrap", alignItems: "baseline" }}>
            <span>
              The demo portfolio&apos;s largest position{held?.weight_pct != null ? `, ${Number(held.weight_pct).toFixed(0)}% of it` : ""}. Yours runs on your own holdings.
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
                  <span>
                    {b.text}
                    {b.root_cause ? <span style={{ color: "var(--text-2)" }}> Root cause: {String(b.root_cause).replace(/_/g, " ")}.</span> : null}
                    {b.repair ? <span style={{ color: "var(--text-2)" }}> Repair: {b.repair}.</span> : null}
                  </span>
                </li>
              ))}
            </ul>
          )}
          {c.audit?.repair ? (
            <p style={{ margin: "8px 0 0", color: "var(--muted)", fontSize: "0.8rem", lineHeight: 1.45 }}>
              Repair attempted{c.audit.repair.actions?.length ? `: ${c.audit.repair.actions.map((a) => String(a.kind || "repair").replace(/_/g, " ")).join("; ")}` : ""}.
              {c.audit.repair.error ? ` ${c.audit.repair.error}` : ""}
            </p>
          ) : null}
        </Block>
        <FilingsBlock c={c} />
        <ModelCard c={c}>{children}</ModelCard>
      </div>
    );
  }
  return (
    <div style={{ display: "grid", gap: 12, gridTemplateColumns: "minmax(0, 1fr)" }}>
      {isDemoSession && (
        <p data-testid="demo-strip" style={{ margin: 0, fontSize: "0.82rem", color: "var(--muted)", display: "flex", gap: 8, flexWrap: "wrap", alignItems: "baseline" }}>
          <span>
            The demo portfolio&apos;s largest position{held?.weight_pct != null ? `, ${Number(held.weight_pct).toFixed(0)}% of it` : ""}. Yours runs on your own holdings.
          </span>
          <a href="/#portfolio" style={{ color: "var(--accent-text)", fontWeight: 600 }}>The demo portfolio →</a>
        </p>
      )}
      <OccasionLede occasion={c.occasion ?? null} holding={held} capture={c.capture ?? null} />
      {/* What the Price Needs (release 1): the sentence, the ruler, the path and
          the yardsticks are the front door; the driver table folds beneath as
          "the numbers". Both read the same values. */}
      {c.expectations?.sentence?.text ? (
        <>
          <Block id="needs" eyebrowText="What the price needs" title="What does today's price need to be true?">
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
