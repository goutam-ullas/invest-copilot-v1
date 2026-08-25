"use client";

/**
 * "You already own this."
 *
 * The half of a stock verdict that only this product can answer. A screener
 * says whether a company is good; an adviser says whether it is good *for
 * you*, and for someone holding index funds plus a few names the honest reply
 * to "should I buy into AI" is very often *you have, three ways* — which is
 * worth more than any verdict.
 *
 * Renders nothing when there is nothing true to say: no portfolio, or an
 * exposure too small to be worth a sentence. A card that appears saying "you
 * own 0.0% of this" is noise on a screen whose whole job is to reduce it.
 *
 * Two things are refused rather than approximated. A lookthrough that could
 * not be computed shows as unknown, never as zero — telling someone their
 * funds hold none of a company when the constituent data was unavailable is a
 * claim that may be false. And a drift band is only mentioned when the user
 * actually wrote one; a threshold nobody chose is not discipline.
 */

import React from "react";
import { getSymbolFit, type SymbolFit } from "@/lib/client";

export function YourExposure({ symbol }: { symbol: string }) {
  const [fit, setFit] = React.useState<SymbolFit | null>(null);

  React.useEffect(() => {
    let cancelled = false;
    setFit(null);
    getSymbolFit(symbol)
      .then((res) => !cancelled && res?.ok && setFit(res))
      .catch(() => undefined);
    return () => { cancelled = true; };
  }, [symbol]);

  const owned = fit?.already_owned;
  if (!fit?.ok || !fit.has_portfolio || !owned?.material) return null;

  const direct = owned.directly;
  const funds = owned.through_funds;
  const band = fit.policy?.drift_band_pct;

  return (
    <div
      style={{
        border: "1px solid var(--border)", borderRadius: 10,
        background: "var(--card2)", padding: "12px 14px",
        display: "grid", gap: 6, margin: "12px 0",
      }}
    >
      <div
        style={{
          fontSize: "0.62rem", letterSpacing: "0.1em", textTransform: "uppercase",
          color: "var(--accent)", fontWeight: 600,
        }}
      >
        You already own this
      </div>

      <div style={{ fontSize: "0.92rem", lineHeight: 1.55, color: "var(--text)" }}>
        <strong style={{ fontVariantNumeric: "tabular-nums" }}>
          {(owned.total * 100).toFixed(1)}%
        </strong>{" "}
        of your portfolio is {symbol}
        {direct > 0 && funds != null && funds > 0 && (
          <> — {(direct * 100).toFixed(1)}% directly, {(funds * 100).toFixed(1)}% through funds you hold</>
        )}
        {direct === 0 && funds != null && funds > 0 && (
          <>, all of it through funds you hold rather than the share itself</>
        )}
        .
      </div>

      {!owned.lookthrough_available && (
        <div style={{ fontSize: "0.74rem", color: "var(--muted)", lineHeight: 1.5 }}>
          Your funds could not be read for this one, so anything they hold of{" "}
          {symbol} is not counted above — unknown, not zero.
        </div>
      )}

      {fit.asset_class && band != null && (
        <div style={{ fontSize: "0.74rem", color: "var(--muted)", lineHeight: 1.5 }}>
          You set a {band} point band around your target. Adding here moves the{" "}
          {fit.asset_class.replace(/_/g, " ")} sleeve against it.
        </div>
      )}
    </div>
  );
}
