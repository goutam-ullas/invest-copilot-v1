"use client";

/**
 * Stage one: what you actually hold.
 *
 * The design job here is to make concentration legible without editorialising
 * about it. A number and a band, no warning triangle, no "consider trimming".
 * The user almost certainly already knows the position is concentrated; what
 * they have never seen is the number written down next to everything else.
 */

import React from "react";
import type { PositionSnapshot } from "@/lib/client";
import { Card, Caveat, SectionHeading, Stat, money, pct } from "./shared";

const BAND_COPY: Record<string, string> = {
  over_half: "More than half in one holding",
  quarter_to_half: "A quarter to a half in one holding",
  tenth_to_quarter: "A tenth to a quarter in one holding",
  under_tenth: "No holding above a tenth",
};

export function PositionStage({
  position,
  currency,
  onOpenSymbol,
  onNext,
}: {
  position: PositionSnapshot;
  currency: string;
  onOpenSymbol?: (symbol: string) => void;
  onNext: () => void;
}) {
  const { concentration, holdings } = position;
  const currencies = Object.entries(position.by_currency);

  return (
    <div style={{ display: "grid", gap: 24 }}>
      <SectionHeading
        eyebrow="Stage one"
        title="What you actually hold"
        lede="Frozen into this plan as of now. If your portfolio changes later, this snapshot does not — the position you decided against stays part of the record."
      />

      <div
        style={{
          display: "grid",
          gap: 16,
          gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
        }}
      >
        <Card>
          <div style={{ padding: 18 }}>
            <Stat label="Total value" value={money(position.total_value, currency)} />
          </div>
        </Card>
        <Card>
          <div style={{ padding: 18 }}>
            <Stat label="Holdings" value={position.holding_count} />
          </div>
        </Card>
        <Card>
          <div style={{ padding: 18 }}>
            <Stat
              label="Largest holding"
              value={pct(concentration.largest_weight)}
              hint={concentration.largest_symbol ?? undefined}
            />
          </div>
        </Card>
        <Card>
          <div style={{ padding: 18 }}>
            <Stat label="Top three" value={pct(concentration.top_three_weight)} />
          </div>
        </Card>
      </div>

      <Card>
        <div style={{ padding: "16px 18px", display: "grid", gap: 10 }}>
          <div style={{ fontSize: 13, fontWeight: 600, color: "var(--text)" }}>
            {BAND_COPY[concentration.band] ?? concentration.note}
          </div>
          <Caveat>
            This is a description, not a verdict. Whether it is too much depends on what
            the rest of your income depends on — which is why the next stages show what
            different mixes have actually lived through rather than telling you what to own.
          </Caveat>
        </div>
      </Card>

      <Card>
        <div style={{ overflowX: "auto" }}>
          <table
            style={{
              width: "100%",
              borderCollapse: "collapse",
              fontSize: 13.5,
              minWidth: 640,
            }}
          >
            <thead>
              <tr style={{ borderBottom: "1px solid var(--border)" }}>
                {["Holding", "Weight", "Value", "Cost", "Unrealised", "Ccy"].map((head, i) => (
                  <th
                    key={head}
                    scope="col"
                    style={{
                      textAlign: i === 0 || i === 5 ? "left" : "right",
                      padding: "12px 16px",
                      fontSize: 11,
                      letterSpacing: "0.08em",
                      textTransform: "uppercase",
                      color: "var(--muted)",
                      fontWeight: 600,
                    }}
                  >
                    {head}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {holdings.map((holding) => (
                <tr key={`${holding.symbol}-${holding.account_id}`} style={{ borderBottom: "1px solid var(--border-soft)" }}>
                  <td style={{ padding: "12px 16px" }}>
                    <button
                      type="button"
                      onClick={() => onOpenSymbol?.(holding.symbol)}
                      style={{
                        appearance: "none",
                        background: "none",
                        border: "none",
                        padding: 0,
                        cursor: onOpenSymbol ? "pointer" : "default",
                        color: "var(--text)",
                        fontWeight: 600,
                        fontSize: 13.5,
                        textDecoration: onOpenSymbol ? "underline" : "none",
                        textDecorationColor: "var(--border-strong)",
                        textUnderlineOffset: 3,
                      }}
                      title={onOpenSymbol ? `Open the full research read on ${holding.symbol}` : undefined}
                    >
                      {holding.symbol}
                    </button>
                  </td>
                  <td style={cell}>{pct(holding.weight)}</td>
                  <td style={cell}>{money(holding.market_value, holding.currency)}</td>
                  <td style={cell}>{money(holding.cost_basis, holding.currency)}</td>
                  <td
                    style={{
                      ...cell,
                      color:
                        (holding.unrealised_gain ?? 0) >= 0 ? "var(--tone-good)" : "var(--tone-bad)",
                    }}
                  >
                    {money(holding.unrealised_gain, holding.currency)}
                  </td>
                  <td style={{ padding: "12px 16px", color: "var(--muted)" }}>{holding.currency}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      {currencies.length > 1 && (
        <Card>
          <div style={{ padding: 18, display: "grid", gap: 12 }}>
            <div style={{ fontSize: 13, fontWeight: 600 }}>Currency exposure</div>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 20 }}>
              {currencies.map(([code, detail]) => (
                <Stat key={code} label={code} value={pct(detail.weight)} hint={money(detail.value, code)} />
              ))}
            </div>
            <Caveat>
              Gains are computed in your tax currency. A holding can be flat in its own
              currency and still carry a taxable gain — this is handled in the path stage.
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

const cell: React.CSSProperties = {
  padding: "12px 16px",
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
  padding: "11px 18px",
  fontSize: 14,
  fontWeight: 600,
  cursor: "pointer",
};
