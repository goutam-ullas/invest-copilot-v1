"use client";

/**
 * The consultation (driver-model plan, Phase 4): one read, seven questions in
 * order. Data comes from GET /engines/drivers/{symbol}; the You column
 * reprices through POST .../reprice and is kept through the existing
 * examined-conviction capture, now carrying driver values.
 */
import React, { useCallback, useEffect, useState } from "react";
import { getDriverConsultation, repriceDrivers, recordExaminedConviction } from "@/lib/client";
import type { DriverConsultation, DriverReprice } from "@/lib/types";
import type { HoldingSnapshot } from "@/lib/signals";
import { LoadingState } from "@/components/shared/LoadingState";
import { OccasionLede, FilingsBlock, DriverTable, FragileAssumptions, YourViewEditor, WatchPanel, RecordOnThisName, ModelCard } from "./blocks";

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

  const onCapture = useCallback(async (p: { stance: string; reason: string; revisit_driver_id: string | null; comparator: string; threshold: number | null }) => {
    setCapturing(true);
    try {
      const res = await recordExaminedConviction({
        symbol, stance_action: p.stance as any, reason: p.reason, region,
        trigger_provenance: c?.occasion?.kind === "price" ? "price" : "pull",
        user_driver_values: userValues, repriced_value: reprice?.price ?? null,
        revisit_driver_id: p.revisit_driver_id, revisit_comparator: (p.revisit_driver_id ? p.comparator : null) as any,
        revisit_threshold: p.revisit_driver_id ? p.threshold : null,
        revisit_condition: p.revisit_driver_id && p.threshold != null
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
      <div style={{ display: "grid", gap: 12 }}>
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
  return (
    <div style={{ display: "grid", gap: 12 }}>
      <OccasionLede occasion={c.occasion ?? null} holding={held} capture={c.capture ?? null} />
      <FilingsBlock c={c} />
      <DriverTable c={c} userValues={userValues} onUserValue={onUserValue} editable
                   reprice={reprice} repricing={repricing} onReprice={onReprice} onReset={onReset} />
      <FragileAssumptions c={c} />
      <YourViewEditor c={c} holding={held} userValues={userValues} reprice={reprice} repricing={repricing}
                      onReprice={onReprice} onCapture={onCapture} capturing={capturing} captured={captured} />
      <WatchPanel c={c} capture={c.capture ?? null} />
      <RecordOnThisName c={c} symbol={symbol} />
      <ModelCard c={c}>{children}</ModelCard>
    </div>
  );
}
