"use client";

/**
 * The tax-cost map for one concentrated holding.
 *
 * The previous surface priced a single clicked target. Useful, but not a map:
 * it hid where the tax bill starts to bend, whether lots cover the position,
 * and which cut is only expensive because a near-term lot has not crossed into
 * long-term treatment yet. This component loads the full frontier from the
 * same backend arithmetic as the one-point calculator, then lets the reader
 * inspect the row that matters to them.
 */

import React from "react";
import {
  getTaxCostMap,
  type ReduceCost,
  type ReduceLot,
  type TaxCostMap,
  type TaxCostMapFrontierPoint,
  type TrueConcentration,
} from "@/lib/client";
import { SPACE, TYPE } from "@/components/ds/tokens";
import { Card, Caveat, Stat, errorMessage, money, pct } from "./shared";
import { CompareBars } from "@/components/charts/Bars";

function lotDate(iso: string | null): string {
  if (!iso) return "undated";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString("en-GB", { month: "short", year: "numeric" });
}

function shares(q: number): string {
  return `${q % 1 === 0 ? q.toFixed(0) : q.toFixed(2)} sh`;
}

function treatment(l: ReduceLot): string {
  if (l.term === null) return "pooled";
  if (l.term === "long") return "long-term";
  return l.days_to_long_term != null && l.days_to_long_term > 0
    ? `short-term · long-term in ${l.days_to_long_term} days`
    : "short-term";
}

function rowKey(weight: number | null | undefined): string {
  return String(Math.round((weight ?? 0) * 1_000_000));
}

function pointFor(map: TaxCostMap | null, key: string | null): ReduceCost | null {
  if (!map || !key) return null;
  return map.points.find((p) => rowKey(p.to_weight) === key) ?? null;
}

function frontierFor(map: TaxCostMap | null, key: string | null): TaxCostMapFrontierPoint | null {
  if (!map || !key) return null;
  return map.frontier.find((p) => rowKey(p.to_weight) === key) ?? null;
}

function defaultRow(map: TaxCostMap): string | null {
  const actionable = map.frontier.filter((p) => !p.nothing_to_do);
  if (actionable.length === 0) return null;
  const ten = actionable.find((p) => Math.abs(p.to_weight - 0.1) < 0.0005);
  return rowKey(ten?.to_weight ?? actionable[Math.min(1, actionable.length - 1)].to_weight);
}

function coverageTone(status?: string): "good" | "warn" | "bad" | undefined {
  if (status === "pass") return "good";
  if (status === "missing_lots") return "bad";
  if (status === "partial" || status === "stale_lots") return "warn";
  return undefined;
}

export function CostToReduce({ concentration, onSetLimit }: { concentration: TrueConcentration; onSetLimit?: (weight: number) => void }) {
  const symbol = concentration.symbol;
  const current = concentration.broker_weight ?? 0;
  const [map, setMap] = React.useState<TaxCostMap | null>(null);
  const [selectedKey, setSelectedKey] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    if (!symbol || current <= 0.005) return undefined;
    let cancelled = false;
    setBusy(true);
    setError(null);
    setMap(null);
    setSelectedKey(null);
    getTaxCostMap({ symbol })
      .then((loaded) => {
        if (cancelled) return;
        setMap(loaded);
        setSelectedKey(defaultRow(loaded));
      })
      .catch((err) => {
        if (!cancelled) setError(errorMessage(err?.detail ?? err));
      })
      .finally(() => {
        if (!cancelled) setBusy(false);
      });
    return () => { cancelled = true; };
  }, [symbol, current]);

  if (!symbol || current <= 0.005) return null;

  const selected = pointFor(map, selectedKey);
  const selectedFrontier = frontierFor(map, selectedKey);
  const dataQuality = map?.data_quality;
  const maxCost = Math.max(1, ...(map?.frontier ?? []).map((p) => Math.abs(p.total_cost ?? 0)));
  const frontierRows = map?.frontier ?? [];

  return (
    <div
      data-tax-cost-map
      data-tax-cost-map-ready={map?.ok && frontierRows.length > 0 ? "true" : "false"}
      tabIndex={-1}
      style={{ scrollMarginTop: 24, outline: "none" }}
    >
      <Card>
        <div style={{ display: "grid", gap: SPACE.md }}>
          <div style={{ display: "grid", gap: 3 }}>
            <div style={TYPE.cardTitle}>Tax-cost map</div>
            <div style={{ ...TYPE.caption, lineHeight: 1.55, maxWidth: "68ch" }}>
              Lot by lot, across possible exposure levels. Each row uses the same
              cheapest-gain-first sale math; the selected row shows the actual
              lots, timing cliffs, and any missing purchase history.
            </div>
          </div>

          {busy && (
            <div className="taxCostMapSkeleton" style={{ display: "grid", gap: SPACE.sm }} aria-label="tax cost map loading">
              <div style={TYPE.caption}>Mapping the lot waterfall...</div>
              <div style={{ display: "grid", gap: 8 }}>
                {[0, 1, 2, 3].map((i) => (
                  <div
                    key={i}
                    aria-hidden
                    style={{
                      height: 34,
                      borderRadius: 8,
                      border: "1px solid var(--border-soft)",
                      background: "linear-gradient(90deg, color-mix(in srgb, var(--surface) 80%, transparent), color-mix(in srgb, var(--accent) 8%, var(--surface)), color-mix(in srgb, var(--surface) 80%, transparent))",
                      backgroundSize: "220% 100%",
                      animation: "dawoSkeletonSweep 1.1s ease-in-out infinite",
                      opacity: 0.75 - i * 0.08,
                    }}
                  />
                ))}
              </div>
            </div>
          )}
          {error && <Caveat>{error}</Caveat>}

          {map?.ok && (
            <>
              <div style={{ display: "grid", gap: SPACE.xl, gridTemplateColumns: "repeat(auto-fit, minmax(135px, 1fr))" }}>
                <Stat label="Current exposure" value={pct(map.current_weight, 1)} />
                <Stat label="Holding value" value={money(map.current_value, map.currency)} />
                <Stat
                  label="Lot coverage"
                  value={pct(dataQuality?.lot_coverage, 0)}
                  tone={coverageTone(dataQuality?.status)}
                  hint={
                    dataQuality?.status === "pass"
                      ? `${dataQuality.lot_count} lots mapped`
                      : dataQuality
                        ? `${money(dataQuality.unmapped_value, map.currency)} unmapped`
                        : undefined
                  }
                />
                <Stat
                  label="Cost method"
                  value={`${map.cost_assumption?.basis_points ?? 0} bps`}
                  hint="tax plus assumed trading cost"
                />
              </div>

              <div className="taxCostFrontierWrap">
                <table
                  className="landingStressTable taxCostFrontierTable"
                  aria-label="tax cost map"
                  style={{ margin: 0, maxWidth: "none", width: "100%", fontSize: "0.78rem" }}
                >
                  <thead>
                    <tr>
                      <th>Exposure</th>
                      <th className="num">Sell</th>
                      <th className="num">Gain</th>
                      <th className="num">Tax</th>
                      <th className="num">All in</th>
                      <th className="num">Drag</th>
                    </tr>
                  </thead>
                  <tbody>
                    {frontierRows.map((row) => {
                      const key = rowKey(row.to_weight);
                      const selectedRow = selectedKey === key;
                      const bar = Math.min(100, Math.max(0, Math.abs(row.total_cost ?? 0) / maxCost * 100));
                      return (
                        <tr
                          key={key}
                          aria-selected={selectedRow}
                          onClick={() => !row.nothing_to_do && setSelectedKey(key)}
                          style={{
                            cursor: row.nothing_to_do ? "default" : "pointer",
                            background: selectedRow ? "color-mix(in srgb, var(--accent) 9%, transparent)" : undefined,
                          }}
                        >
                          <td>
                            <button
                              type="button"
                              disabled={row.nothing_to_do}
                              onClick={(event) => {
                                event.stopPropagation();
                                if (!row.nothing_to_do) setSelectedKey(key);
                              }}
                              style={{
                                appearance: "none",
                                border: "1px solid var(--border)",
                                borderRadius: 999,
                                background: selectedRow ? "var(--accent)" : "var(--surface)",
                                color: selectedRow ? "#fff" : "var(--text)",
                                padding: "3px 9px",
                                fontSize: "0.74rem",
                                fontWeight: 650,
                                cursor: row.nothing_to_do ? "default" : "pointer",
                                fontVariantNumeric: "tabular-nums",
                              }}
                            >
                              {row.nothing_to_do ? "today" : pct(row.to_weight, 0)}
                            </button>
                            <div style={{ ...TYPE.caption, marginTop: 5 }}>
                              {row.exposure_points_moved > 0 ? `${row.exposure_points_moved.toFixed(1)} pts moved` : "starting point"}
                            </div>
                          </td>
                          <td className="rd-num">{money(row.sell_value, map.currency)}</td>
                          <td className="rd-num" style={{ color: row.realised_gain < 0 ? "var(--tone-good)" : undefined }}>
                            {money(row.realised_gain, map.currency)}
                          </td>
                          <td className="rd-num">{money(row.estimated_tax, map.currency)}</td>
                          <td className="rd-num" style={{ minWidth: 130 }}>
                            <div style={{ display: "grid", gap: 5 }}>
                              <span>{money(row.total_cost, map.currency)}</span>
                              <span
                                aria-hidden
                                style={{
                                  display: "block",
                                  height: 4,
                                  width: `${bar}%`,
                                  minWidth: row.total_cost ? 6 : 0,
                                  borderRadius: 999,
                                  background: row.realised_gain < 0 ? "var(--tone-good)" : "var(--tone-warn)",
                                }}
                              />
                            </div>
                          </td>
                          <td className="rd-num">
                            {row.cost_per_pound_moved != null ? pct(row.cost_per_pound_moved, 1) : "—"}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
                <div className="taxCostFrontierCards" role="table" aria-label="tax cost map">
                  {frontierRows.map((row) => {
                    const key = rowKey(row.to_weight);
                    const selectedRow = selectedKey === key;
                    const bar = Math.min(100, Math.max(0, Math.abs(row.total_cost ?? 0) / maxCost * 100));
                    return (
                      <button
                        key={key}
                        type="button"
                        className="taxCostFrontierCard"
                        data-selected={selectedRow ? "true" : "false"}
                        disabled={row.nothing_to_do}
                        onClick={() => !row.nothing_to_do && setSelectedKey(key)}
                      >
                        <span className="taxCostFrontierCardHead">
                          <span className="taxCostFrontierPill">{row.nothing_to_do ? "today" : pct(row.to_weight, 0)}</span>
                          <span>{row.exposure_points_moved > 0 ? `${row.exposure_points_moved.toFixed(1)} pts moved` : "starting point"}</span>
                        </span>
                        <span className="taxCostFrontierMetric">
                          <span>Sell</span>
                          <b className="rd-num">{money(row.sell_value, map.currency)}</b>
                        </span>
                        <span className="taxCostFrontierMetric">
                          <span>Gain</span>
                          <b className="rd-num" style={{ color: row.realised_gain < 0 ? "var(--tone-good)" : undefined }}>
                            {money(row.realised_gain, map.currency)}
                          </b>
                        </span>
                        <span className="taxCostFrontierMetric">
                          <span>Tax</span>
                          <b className="rd-num">{money(row.estimated_tax, map.currency)}</b>
                        </span>
                        <span className="taxCostFrontierMetric taxCostFrontierAllIn">
                          <span>All in</span>
                          <b className="rd-num">{money(row.total_cost, map.currency)}</b>
                          <i
                            aria-hidden
                            style={{
                              width: `${bar}%`,
                              minWidth: row.total_cost ? 6 : 0,
                              background: row.realised_gain < 0 ? "var(--tone-good)" : "var(--tone-warn)",
                            }}
                          />
                        </span>
                        <span className="taxCostFrontierMetric">
                          <span>Drag</span>
                          <b className="rd-num">{row.cost_per_pound_moved != null ? pct(row.cost_per_pound_moved, 1) : "—"}</b>
                        </span>
                      </button>
                    );
                  })}
                </div>
              </div>

              {dataQuality && dataQuality.status !== "pass" && (
                <Caveat>
                  Purchase history covers {pct(dataQuality.lot_coverage, 0)} of this holding.
                  {dataQuality.unmapped_value > 1
                    ? <> {money(dataQuality.unmapped_value, map.currency)} has no mapped lot and is not priced in the covered rows.</>
                    : null}
                  {dataQuality.unconvertible_lots > 0
                    ? <> {dataQuality.unconvertible_lots} lot{dataQuality.unconvertible_lots === 1 ? "" : "s"} could not be converted into {map.currency}.</>
                    : null}
                </Caveat>
              )}

              {selected?.ok && !selected.nothing_to_do && selectedFrontier && (
                <div style={{ display: "grid", gap: SPACE.md, borderTop: "1px solid var(--border-soft)", paddingTop: SPACE.md }}>
                  <div style={{ display: "flex", gap: SPACE.md, alignItems: "baseline", flexWrap: "wrap" }}>
                    <div style={{ ...TYPE.bodyStrong, flex: "1 1 220px" }}>
                      To {pct(selected.to_weight, 0)}: {money(selected.total_cost, map.currency)} all in
                    </div>
                    {onSetLimit && (
                      <button
                        type="button"
                        onClick={() => onSetLimit(selected.to_weight)}
                        style={{
                          appearance: "none",
                          background: "none",
                          border: "none",
                          padding: 0,
                          color: "var(--accent-text)",
                          fontWeight: 650,
                          cursor: "pointer",
                          font: "inherit",
                        }}
                      >
                        Write {pct(selected.to_weight, 0)} as my single-company limit →
                      </button>
                    )}
                  </div>

                  <div style={{ display: "grid", gap: SPACE.xl, gridTemplateColumns: "repeat(auto-fit, minmax(120px, 1fr))" }}>
                    <Stat label="You would sell" value={money(selected.sell_value, map.currency)} />
                    <Stat
                      label="Realised gain"
                      value={money(selected.realised_gain, map.currency)}
                      tone={(selected.realised_gain ?? 0) < 0 ? "good" : undefined}
                      hint={(selected.realised_gain ?? 0) < 0 ? "loss available against other gains" : undefined}
                    />
                    <Stat label="Estimated tax" value={money(selected.estimated_tax, map.currency)} tone="warn" />
                    <Stat
                      label="Drag on amount moved"
                      value={selected.cost_per_pound_moved != null ? pct(selected.cost_per_pound_moved, 1) : "—"}
                      hint={`${money(selectedFrontier.cost_per_weight_point, map.currency)} per portfolio point`}
                    />
                  </div>

                  {(selected.lots?.length ?? 0) > 0 && (
                    <div style={{ overflowX: "auto" }}>
                      <table className="landingStressTable" style={{ margin: 0, maxWidth: "none", fontSize: "0.78rem" }} aria-label="lots sold, cheapest gain first">
                        <thead>
                          <tr>
                            <th>Lot</th>
                            <th className="num">Sold</th>
                            <th className="num">Proceeds</th>
                            <th className="num">Gain</th>
                            <th>Treatment</th>
                          </tr>
                        </thead>
                        <tbody>
                          {selected.lots!.map((l, i) => (
                            <tr key={`${l.acquired ?? "lot"}-${i}`}>
                              <td style={{ fontWeight: 500 }}>
                                {lotDate(l.acquired)}
                                {l.fraction_of_lot < 0.999 ? <span style={{ color: "var(--muted)" }}> · part</span> : null}
                              </td>
                              <td className="rd-num">{shares(l.quantity)}</td>
                              <td className="rd-num">{money(l.proceeds, map.currency)}</td>
                              <td className="rd-num" style={{ color: l.realised_gain < 0 ? "var(--tone-good)" : undefined }}>{money(l.realised_gain, map.currency)}</td>
                              <td style={{ color: "var(--muted)" }}>{treatment(l)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}

                  {selected.if_waited && selected.total_cost != null && Math.abs(selected.if_waited.total_cost - selected.total_cost) < Math.max(1, 0.005 * selected.total_cost) && (
                    <div style={{ ...TYPE.caption, lineHeight: 1.5 }}>
                      {selected.if_waited.lots_crossing === 1 ? "One lot crosses" : `${selected.if_waited.lots_crossing} lots cross`} into long-term
                      treatment within {selected.if_waited.days} days; at today&apos;s prices that would not change this figure.
                    </div>
                  )}
                  {selected.if_waited && selected.total_cost != null && Math.abs(selected.if_waited.total_cost - selected.total_cost) >= Math.max(1, 0.005 * selected.total_cost) && (
                    <div style={{ display: "grid", gap: SPACE.sm }}>
                      <div style={TYPE.microLabel}>All-in cost, by when you sell</div>
                      <CompareBars
                        label={`All-in cost: ${money(selected.total_cost, map.currency)} selling today, ${money(selected.if_waited.total_cost, map.currency)} in ${selected.if_waited.days} days`}
                        rows={[
                          { label: "Sell today", value: money(selected.total_cost, map.currency), amt: selected.total_cost, tone: "var(--tone-warn)" },
                          { label: `In ${selected.if_waited.days} days`, value: money(selected.if_waited.total_cost, map.currency), amt: selected.if_waited.total_cost, tone: "var(--accent)" },
                        ]}
                      />
                      <div style={{ ...TYPE.caption, lineHeight: 1.5 }}>{selected.if_waited.basis}</div>
                    </div>
                  )}

                  {(selected.shortfall ?? 0) > 0.01 && (
                    <Caveat>
                      The mapped lots only cover {money(selected.sell_value, map.currency)} of
                      this sale. {money(selected.shortfall, map.currency)} has no lot on file,
                      and is not included in the figures above.
                    </Caveat>
                  )}

                  {map.basis && <Caveat>{map.basis}</Caveat>}
                </div>
              )}
            </>
          )}
        </div>
      </Card>
    </div>
  );
}
