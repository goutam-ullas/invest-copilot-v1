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
import { trackEvent } from "@/providers/PostHogProvider";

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

function confidenceFor(map: TaxCostMap | null): {
  label: string;
  tone: "good" | "warn" | "bad";
  detail: string;
  checklist: string[];
} | null {
  if (!map?.data_quality) return null;
  const q = map.data_quality;
  const coverage = q.lot_coverage ?? 0;
  const unmapped = money(q.unmapped_value ?? 0, map.currency);
  const baseChecklist = [
    "purchase dates and prices",
    "grant vesting schedule",
    "current residence and tax currency",
  ];

  if (q.status === "pass" && coverage >= 0.98) {
    return {
      label: "Lot-level estimate",
      tone: "good",
      detail: `${q.lot_count} lot${q.lot_count === 1 ? "" : "s"} cover the holding. The selected row is priced from the mapped lots and the stated cost assumptions.`,
      checklist: ["export assumptions for your records"],
    };
  }

  if (q.status === "missing_lots" || coverage < 0.25) {
    return {
      label: "Quick estimate only",
      tone: "bad",
      detail: `${unmapped} has no mapped purchase history, so Dawo can show exposure and known lots but cannot price the full sale with confidence.`,
      checklist: baseChecklist,
    };
  }

  return {
    label: "Partial lot-level estimate",
    tone: "warn",
    detail: `${pct(coverage, 0)} of the holding has mapped lot history. ${unmapped} is outside the priced rows until you add the missing history.`,
    checklist: [
      ...(q.unmapped_value > 1 ? ["missing lots or transferred cost basis"] : []),
      ...(q.unconvertible_lots > 0 ? ["native-currency lots that need conversion"] : []),
      ...baseChecklist.slice(1),
    ],
  };
}

function hasWashSaleNotice(wash: ReduceCost["wash_sale_risks"] | null | undefined): boolean {
  if (!wash?.applies) return false;
  return (wash.already_disallowed?.length ?? 0) > 0 || (wash.losses_to_protect?.length ?? 0) > 0;
}

function WashSaleNotice({
  wash,
  currency,
}: {
  wash: NonNullable<ReduceCost["wash_sale_risks"]>;
  currency: string;
}) {
  const disallowed = wash.already_disallowed ?? [];
  const atRisk = wash.losses_to_protect ?? [];
  return (
    <div
      data-wash-sale-notice
      style={{
        display: "grid",
        gap: SPACE.sm,
        border: "1px solid color-mix(in srgb, var(--tone-warn) 35%, var(--border))",
        borderLeft: "3px solid var(--tone-warn)",
        borderRadius: 8,
        padding: "10px 12px",
        background: "color-mix(in srgb, var(--tone-warn) 8%, transparent)",
      }}
    >
      <div style={{ display: "grid", gap: 2 }}>
        <div style={TYPE.microLabel}>Loss-sale guard</div>
        <div style={{ ...TYPE.bodyStrong, lineHeight: 1.35 }}>
          {wash.rule ?? "30-day repurchase rule"} affects this row.
        </div>
      </div>
      {disallowed.length > 0 && (
        <div style={{ display: "grid", gap: 4 }}>
          {disallowed.map((item) => (
            <div key={`${item.symbol}-${item.loss_at_stake}`} style={{ ...TYPE.caption, color: "var(--text)" }}>
              {item.symbol}: {money(Math.abs(item.loss_at_stake), currency)} loss may be deferred because of a recent purchase.
            </div>
          ))}
        </div>
      )}
      {atRisk.length > 0 && (
        <div style={{ ...TYPE.caption, lineHeight: 1.5 }}>
          This row uses {atRisk.map((item) => `${item.symbol} ${money(Math.abs(item.loss_at_stake), currency)}`).join(", ")}
          {" "}of losses that need a clean {wash.window_days ?? 30}-day window after sale.
        </div>
      )}
      {wash.constraint && <div style={{ ...TYPE.caption, lineHeight: 1.5 }}>{wash.constraint}</div>}
      {wash.not_checked && <Caveat>{wash.not_checked}</Caveat>}
    </div>
  );
}

export function CostToReduce({
  concentration,
  onSetLimit,
  onReady,
  onMapLoaded,
}: {
  concentration: TrueConcentration;
  onSetLimit?: (weight: number) => void;
  onReady?: () => void;
  onMapLoaded?: (map: TaxCostMap) => void;
}) {
  const symbol = concentration.symbol;
  const current = concentration.broker_weight ?? 0;
  const [map, setMap] = React.useState<TaxCostMap | null>(null);
  const [selectedKey, setSelectedKey] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const readyTrackedRef = React.useRef(false);

  React.useEffect(() => {
    if (!symbol || current <= 0.005) return undefined;
    let cancelled = false;
    readyTrackedRef.current = false;
    setBusy(true);
    setError(null);
    setMap(null);
    setSelectedKey(null);
    getTaxCostMap({ symbol })
      .then((loaded) => {
        if (cancelled) return;
        setMap(loaded);
        setSelectedKey(defaultRow(loaded));
        onMapLoaded?.(loaded);
      })
      .catch((err) => {
        if (!cancelled) setError(errorMessage(err?.detail ?? err));
      })
      .finally(() => {
        if (!cancelled) setBusy(false);
      });
    return () => { cancelled = true; };
  }, [current, onMapLoaded, symbol]);

  const frontierRows = map?.frontier ?? [];

  React.useEffect(() => {
    if (map?.ok && frontierRows.length > 0) {
      onReady?.();
      if (!readyTrackedRef.current) {
        readyTrackedRef.current = true;
        try {
          trackEvent("tax_cost_map_ready", {
            symbol,
            current_weight: map.current_weight,
            frontier_rows: frontierRows.length,
            data_quality_status: map.data_quality?.status ?? null,
            lot_coverage: map.data_quality?.lot_coverage ?? null,
          });
        } catch {
          /* ignore analytics failures */
        }
      }
    }
  }, [frontierRows.length, map, map?.ok, onReady, symbol]);

  const selectTarget = React.useCallback((key: string, row: TaxCostMapFrontierPoint, source: "table" | "card") => {
    setSelectedKey(key);
    try {
      trackEvent("tax_cost_map_target_selected", {
        symbol,
        source,
        to_weight: row.to_weight,
        sell_value: row.sell_value,
        total_cost: row.total_cost,
        data_quality_status: map?.data_quality?.status ?? null,
      });
    } catch {
      /* ignore analytics failures */
    }
  }, [map?.data_quality?.status, symbol]);

  if (!symbol || current <= 0.005) return null;

  const selected = pointFor(map, selectedKey);
  const selectedFrontier = frontierFor(map, selectedKey);
  const dataQuality = map?.data_quality;
  const confidence = confidenceFor(map);
  const maxCost = Math.max(1, ...frontierRows.map((p) => Math.abs(p.total_cost ?? 0)));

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

              {confidence && (
                <div className="taxCostConfidence" data-tone={confidence.tone}>
                  <div className="taxCostConfidenceMain">
                    <div style={TYPE.microLabel}>Estimate confidence</div>
                    <strong>{confidence.label}</strong>
                    <p>{confidence.detail}</p>
                  </div>
                  <div className="taxCostConfidenceList">
                    <div style={TYPE.microLabel}>To improve precision</div>
                    <div>
                      {confidence.checklist.map((item) => (
                        <span key={item}>{item}</span>
                      ))}
                    </div>
                  </div>
                </div>
              )}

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
                          onClick={() => !row.nothing_to_do && selectTarget(key, row, "table")}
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
                                if (!row.nothing_to_do) selectTarget(key, row, "table");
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
                        onClick={() => !row.nothing_to_do && selectTarget(key, row, "card")}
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
                        onClick={() => {
                          try {
                            trackEvent("tax_cost_map_limit_written", { symbol, to_weight: selected.to_weight });
                          } catch {
                            /* ignore analytics failures */
                          }
                          onSetLimit(selected.to_weight);
                        }}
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

                  {hasWashSaleNotice(selected.wash_sale_risks) && (
                    <WashSaleNotice wash={selected.wash_sale_risks!} currency={map.currency ?? selected.currency ?? "USD"} />
                  )}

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
