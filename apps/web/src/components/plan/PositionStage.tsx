"use client";

/**
 * Stage one: what you actually hold.
 *
 * An earlier version of this screen showed four stat cards and a flat table.
 * That was a straight regression against the portfolio surface it replaced,
 * which carried the analyst's read on every holding, performance against a
 * benchmark, and the sector and asset-class breakdown. None of that is
 * decoration here — the whole product is about moving from this position to
 * a chosen one, and you cannot weigh that move against a list of tickers.
 *
 * So the holdings table carries the verdict, conviction and forensic flag
 * that the Lead Analyst already produces, and any row opens the full read.
 * Depth on something you already own, which is both the coherent shape and
 * the safer perimeter position: a verdict on a holding someone arrived with
 * is a categorically different act from surfacing a security to buy.
 *
 * The concentration band stays a description rather than a verdict. Whether
 * it is too much depends on what the rest of the person's income depends on,
 * and the next stages answer that by showing evidence rather than asserting.
 */

import React from "react";
import {
  portfolioEnrichedHoldings,
  portfolioPerformance,
  type PositionSnapshot,
} from "@/lib/client";
import type { EnrichedHolding } from "@/lib/types";
import { Card, Caveat, SectionHeading, Stat, money, pct, signedPct } from "./shared";

const BAND_COPY: Record<string, string> = {
  over_half: "More than half in one holding",
  quarter_to_half: "A quarter to a half in one holding",
  tenth_to_quarter: "A tenth to a quarter in one holding",
  under_tenth: "No holding above a tenth",
};

const VERDICT_TONE: Record<string, string> = {
  POSITIVE: "var(--tone-good)",
  NEGATIVE: "var(--tone-bad)",
  NEUTRAL: "var(--text-2)",
};

type SortKey = "weight" | "value" | "pnl" | "conviction" | "symbol";

export function PositionStage({
  position,
  currency,
  accountId,
  onOpenSymbol,
  onNext,
}: {
  position: PositionSnapshot;
  currency: string;
  accountId?: string | null;
  onOpenSymbol?: (symbol: string) => void;
  onNext: () => void;
}) {
  const [enriched, setEnriched] = React.useState<Record<string, EnrichedHolding>>({});
  const [perf, setPerf] = React.useState<any>(null);
  const [sort, setSort] = React.useState<SortKey>("weight");

  React.useEffect(() => {
    let cancelled = false;
    portfolioEnrichedHoldings(accountId ?? undefined)
      .then((res) => {
        if (cancelled) return;
        const map: Record<string, EnrichedHolding> = {};
        for (const holding of res?.holdings ?? []) map[holding.symbol] = holding;
        setEnriched(map);
      })
      .catch(() => undefined);
    portfolioPerformance("year", accountId ?? undefined)
      .then((res) => !cancelled && setPerf(res))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [accountId]);

  const { concentration, holdings } = position;

  const rows = React.useMemo(() => {
    const merged = holdings.map((h) => ({ ...h, enriched: enriched[h.symbol] }));
    const by: Record<SortKey, (a: typeof merged[number], b: typeof merged[number]) => number> = {
      weight: (a, b) => b.weight - a.weight,
      value: (a, b) => b.market_value - a.market_value,
      pnl: (a, b) => (b.unrealised_gain ?? 0) - (a.unrealised_gain ?? 0),
      conviction: (a, b) => (b.enriched?.conviction ?? -1) - (a.enriched?.conviction ?? -1),
      symbol: (a, b) => a.symbol.localeCompare(b.symbol),
    };
    return [...merged].sort(by[sort]);
  }, [holdings, enriched, sort]);

  // Both breakdowns come from the analyst enrichment rather than being
  // inferred here. An unclassified holding stays unclassified: the same
  // refusal the transition path makes, for the same reason.
  const byBucket = React.useMemo(() => {
    const build = (pick: (h: EnrichedHolding | undefined) => string | null | undefined) => {
      const totals: Record<string, number> = {};
      let unknown = 0;
      for (const holding of holdings) {
        const key = pick(enriched[holding.symbol]);
        if (key) totals[key] = (totals[key] ?? 0) + holding.market_value;
        else unknown += holding.market_value;
      }
      const entries = Object.entries(totals).sort((a, b) => b[1] - a[1]);
      return { entries, unknown };
    };
    return {
      assetClass: build((h) => h?.asset_class),
      sector: build((h) => h?.sector),
    };
  }, [holdings, enriched]);

  const totalGain = holdings.reduce((sum, h) => sum + (h.unrealised_gain ?? 0), 0);
  const totalCost = holdings.reduce((sum, h) => sum + h.cost_basis, 0);

  return (
    <div style={{ display: "grid", gap: 24 }}>
      <SectionHeading
        eyebrow="Stage one"
        title="What you actually hold"
        lede="Frozen into this plan as of now. If your portfolio changes later, this snapshot does not — the position you decided against stays part of the record."
      />

      <div style={{ display: "grid", gap: 16, gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))" }}>
        <Card><div style={{ padding: 18 }}><Stat label="Total value" value={money(position.total_value, currency)} /></div></Card>
        <Card>
          <div style={{ padding: 18 }}>
            <Stat
              label="Unrealised"
              value={money(totalGain, currency)}
              tone={totalGain >= 0 ? "good" : "bad"}
              hint={totalCost > 0 ? signedPct(totalGain / totalCost, 1) : undefined}
            />
          </div>
        </Card>
        <Card>
          <div style={{ padding: 18 }}>
            <Stat label="Largest holding" value={pct(concentration.largest_weight)} hint={concentration.largest_symbol ?? undefined} />
          </div>
        </Card>
        <Card><div style={{ padding: 18 }}><Stat label="Top three" value={pct(concentration.top_three_weight)} /></div></Card>
      </div>

      <Card>
        <div style={{ padding: "16px 18px", display: "grid", gap: 10 }}>
          <div style={{ fontSize: "0.78rem", fontWeight: 600 }}>
            {BAND_COPY[concentration.band] ?? concentration.note}
          </div>
          <Caveat>
            A description, not a verdict. Whether it is too much depends on what the rest of
            your income depends on — which is why the next stages show what different mixes
            have lived through rather than telling you what to own.
          </Caveat>
        </div>
      </Card>

      {perf?.ok && <PerformanceStrip perf={perf} />}

      <Card>
        <div style={{ padding: "14px 18px 0", display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 12, flexWrap: "wrap" }}>
          <div style={{ fontSize: "0.8rem", fontWeight: 600 }}>Holdings</div>
          <label style={{ fontSize: "0.7rem", color: "var(--muted)", display: "flex", gap: 7, alignItems: "center" }}>
            Sort
            <select
              value={sort}
              onChange={(e) => setSort(e.target.value as SortKey)}
              style={{
                background: "var(--input-bg, var(--card2))", color: "var(--text)",
                border: "1px solid var(--border)", borderRadius: 7, padding: "4px 8px", fontSize: "0.7rem",
              }}
            >
              <option value="weight">Weight</option>
              <option value="value">Value</option>
              <option value="pnl">Unrealised</option>
              <option value="conviction">Conviction</option>
              <option value="symbol">Name</option>
            </select>
          </label>
        </div>
        <div style={{ overflowX: "auto", marginTop: 12 }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.8rem", minWidth: 820 }}>
            <thead>
              <tr style={{ borderBottom: "1px solid var(--border)" }}>
                <th scope="col" style={{ ...head, textAlign: "left" }}>Holding</th>
                <th scope="col" style={{ ...head, textAlign: "left" }}>Verdict</th>
                <th scope="col" style={head}>Conviction</th>
                <th scope="col" style={head}>Upside</th>
                <th scope="col" style={head}>Weight</th>
                <th scope="col" style={head}>Value</th>
                <th scope="col" style={head}>Unrealised</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => {
                const e = row.enriched;
                const verdict = e?.analyst_view_raw || e?.analyst_action || null;
                return (
                  <tr key={`${row.symbol}-${row.account_id}`} style={{ borderBottom: "1px solid var(--border-soft)" }}>
                    <td style={{ padding: "9px 12px" }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                        <button
                          type="button"
                          onClick={() => onOpenSymbol?.(row.symbol)}
                          title={onOpenSymbol ? `Open the full research read on ${row.symbol}` : undefined}
                          style={{
                            appearance: "none", background: "none", border: "none", padding: 0,
                            cursor: onOpenSymbol ? "pointer" : "default", color: "var(--text)",
                            fontWeight: 600, fontSize: "0.8rem",
                            textDecoration: onOpenSymbol ? "underline" : "none",
                            textDecorationColor: "var(--border-strong)", textUnderlineOffset: 3,
                          }}
                        >
                          {row.symbol}
                        </button>
                        {e?.forensic_flag && (
                          <span
                            title={e.forensic_detail ?? "Accounting quality flag"}
                            style={{
                              fontSize: 10, padding: "1px 6px", borderRadius: 4,
                              background: "var(--tone-bad-bg)", border: "1px solid var(--tone-bad-border)",
                              color: "var(--tone-bad)", fontWeight: 600,
                            }}
                          >
                            flag
                          </span>
                        )}
                      </div>
                      {e?.sector && (
                        <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 2 }}>{e.sector}</div>
                      )}
                    </td>
                    <td style={{ padding: "9px 12px", color: verdict ? (VERDICT_TONE[verdict] ?? "var(--text-2)") : "var(--muted)", fontSize: "0.74rem", fontWeight: 600 }}>
                      {verdict ?? "—"}
                    </td>
                    <td style={cell}>{e?.conviction != null ? Math.round(e.conviction) : "—"}</td>
                    <td style={cell}>{e?.upside_pct != null ? signedPct(e.upside_pct, 0) : "—"}</td>
                    <td style={cell}>{pct(row.weight)}</td>
                    <td style={cell}>{money(row.market_value, row.currency)}</td>
                    <td style={{ ...cell, color: (row.unrealised_gain ?? 0) >= 0 ? "var(--tone-good)" : "var(--tone-bad)" }}>
                      {money(row.unrealised_gain, row.currency)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <div style={{ padding: "12px 18px 16px" }}>
          <Caveat>
            Verdicts are valuation assessments on companies you already hold — identical for
            anyone asking about that ticker, and not a view on whether you should own it.
            Any row opens the full read.
          </Caveat>
        </div>
      </Card>

      <div style={{ display: "grid", gap: 16, gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))" }}>
        <Breakdown title="By asset class" data={byBucket.assetClass} total={position.total_value} currency={currency} />
        <Breakdown title="By sector" data={byBucket.sector} total={position.total_value} currency={currency} limit={6} />
      </div>

      {Object.keys(position.by_currency).length > 1 && (
        <Card>
          <div style={{ padding: 14, display: "grid", gap: 12 }}>
            <div style={{ fontSize: "0.78rem", fontWeight: 600 }}>Currency exposure</div>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 20 }}>
              {Object.entries(position.by_currency).map(([code, detail]) => (
                <Stat key={code} label={code} value={pct(detail.weight)} hint={money(detail.value, code)} />
              ))}
            </div>
            <Caveat>
              Gains are computed in your tax currency. A holding can be flat in its own
              currency and still carry a taxable gain — handled in the path stage.
            </Caveat>
          </div>
        </Card>
      )}

      <div>
        <button type="button" onClick={onNext} style={primaryButton}>
          See what different mixes have lived through →
        </button>
      </div>
    </div>
  );
}

function PerformanceStrip({ perf }: { perf: any }) {
  const s = perf?.summary ?? perf;
  const tiles: { label: string; value: React.ReactNode; tone?: "good" | "bad" }[] = [];
  const push = (label: string, raw: any, asPct = true) => {
    const value = typeof raw === "number" ? raw : null;
    if (value === null) return;
    tiles.push({
      label,
      value: asPct ? signedPct(value > 1.5 || value < -1.5 ? value / 100 : value, 1) : value.toFixed(2),
      tone: value >= 0 ? "good" : "bad",
    });
  };
  push("Return, 1 year", s?.total_return ?? s?.twr ?? s?.portfolio_return);
  push("Against SPY", s?.excess_return ?? s?.alpha);
  if (typeof s?.sharpe === "number") tiles.push({ label: "Sharpe", value: s.sharpe.toFixed(2) });
  if (typeof s?.max_drawdown === "number") {
    tiles.push({ label: "Deepest fall", value: signedPct(s.max_drawdown, 1), tone: "bad" });
  }
  if (!tiles.length) return null;

  return (
    <Card>
      <div style={{ padding: 14, display: "grid", gap: 12 }}>
        <div style={{ fontSize: "0.78rem", fontWeight: 600 }}>How this position has done</div>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 28 }}>
          {tiles.map((tile) => (
            <Stat key={tile.label} label={tile.label} value={tile.value} tone={tile.tone} />
          ))}
        </div>
      </div>
    </Card>
  );
}

function Breakdown({
  title,
  data,
  total,
  currency,
  limit = 8,
}: {
  title: string;
  data: { entries: [string, number][]; unknown: number };
  total: number;
  currency: string;
  limit?: number;
}) {
  if (!data.entries.length && !data.unknown) return null;
  const shown = data.entries.slice(0, limit);
  const rest = data.entries.slice(limit).reduce((sum, [, v]) => sum + v, 0);

  return (
    <Card>
      <div style={{ padding: 14, display: "grid", gap: 12 }}>
        <div style={{ fontSize: "0.78rem", fontWeight: 600 }}>{title}</div>
        <div style={{ display: "grid", gap: 9 }}>
          {shown.map(([key, value]) => (
            <div key={key} style={{ display: "grid", gap: 4 }}>
              <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12.5 }}>
                <span style={{ color: "var(--text-2)" }}>{key}</span>
                <span style={{ fontVariantNumeric: "tabular-nums", color: "var(--text)" }}>
                  {pct(value / total, 0)}
                </span>
              </div>
              <div style={{ height: 5, background: "var(--card2)", borderRadius: 3 }}>
                <div style={{ height: "100%", width: `${(value / total) * 100}%`, background: "var(--accent)", borderRadius: 3 }} />
              </div>
            </div>
          ))}
          {rest > 0 && (
            <div style={{ fontSize: "0.7rem", color: "var(--muted)" }}>
              and {data.entries.length - limit} more, {pct(rest / total, 0)}
            </div>
          )}
          {data.unknown > 0 && (
            <div style={{ fontSize: "0.7rem", color: "var(--muted)" }}>
              {pct(data.unknown / total, 0)} unclassified — shown as unknown rather than guessed
            </div>
          )}
        </div>
      </div>
    </Card>
  );
}

const head: React.CSSProperties = {
  textAlign: "right",
  padding: "9px 12px",
  fontSize: "0.62rem",
  letterSpacing: "0.06em",
  textTransform: "uppercase",
  color: "var(--muted)",
  fontWeight: 600,
  whiteSpace: "nowrap",
};

const cell: React.CSSProperties = {
  padding: "9px 12px",
  textAlign: "right",
  fontVariantNumeric: "tabular-nums",
  color: "var(--text-2)",
};

export const primaryButton: React.CSSProperties = {
  appearance: "none",
  background: "var(--accent)",
  color: "#fff",
  border: "none",
  borderRadius: 8,
  padding: "8px 14px",
  fontSize: "0.8rem",
  fontWeight: 600,
  cursor: "pointer",
};
