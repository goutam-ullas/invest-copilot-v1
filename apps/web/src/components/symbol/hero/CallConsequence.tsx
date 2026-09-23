"use client";

/**
 * What a holding call does to the portfolio, shown before it is recorded.
 *
 * This is the seam. Plan has known for a while what trimming a position costs
 * lot by lot after tax, and the symbol page has known what the company is
 * worth. Neither knew the other existed, so the question an advisor is actually
 * paid to answer — given what I think about this company AND what changing it
 * would cost me, what should I do — was the one question the product could not
 * answer while holding all three pieces.
 *
 * Both numbers come from engines that already exist: `cost_to_reduce` for a
 * trim or an exit, `symbol_fit` for an add. Nothing new is computed here.
 *
 * A HOLD prices nothing. It has no portfolio consequence, and inventing one to
 * fill the space would be noise dressed as diligence.
 *
 * It renders BEFORE the call is confirmed, so the cost is seen while the
 * decision is still open rather than reported after it is fixed.
 */

import { useEffect, useState } from "react";
import {
  getCostToReduce, getSymbolFit,
  type ReduceCost, type SymbolFit,
} from "@/lib/client";

const usd = (v: number | null | undefined, ccy = "$") =>
  v == null ? "—" : `${ccy}${Math.abs(v).toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
const pct = (v: number | null | undefined) =>
  v == null ? "—" : `${(v * 100).toFixed(1)}%`;
const hasWashSaleRisk = (cost: ReduceCost) => {
  const wash = cost.wash_sale_risks;
  if (!wash?.applies) return false;
  return (wash.already_disallowed?.length ?? 0) > 0 || (wash.losses_to_protect?.length ?? 0) > 0;
};

export type CallConsequenceProps = {
  symbol: string;
  /** hold | add | trim | exit */
  action: string | null;
  /** For a trim, the weight to trim TO. Exit is zero. */
  toWeight?: number | null;
  addAmount?: number | null;
};

export function CallConsequence({
  symbol, action, toWeight, addAmount,
}: CallConsequenceProps) {
  const [cost, setCost] = useState<ReduceCost | null>(null);
  const [fit, setFit] = useState<SymbolFit | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let live = true;
    setCost(null); setFit(null);
    if (!action || action === "hold") return;      // a hold prices nothing
    setBusy(true);
    const done = (fn: () => void) => { if (live) { fn(); setBusy(false); } };
    if (action === "trim" || action === "exit") {
      const target = action === "exit" ? 0 : (toWeight ?? 0);
      getCostToReduce({ symbol, to_weight: target })
        .then((r) => done(() => setCost(r)))
        .catch(() => done(() => setCost(null)));
    } else {
      getSymbolFit(symbol, addAmount ?? undefined)
        .then((r) => done(() => setFit(r)))
        .catch(() => done(() => setFit(null)));
    }
    return () => { live = false; };
  }, [symbol, action, toWeight, addAmount]);

  if (!action || action === "hold") return null;
  if (busy) {
    return (
      <p style={{ fontSize: 13, color: "var(--muted)", margin: "8px 0 0" }}>
        Working out what that costs…
      </p>
    );
  }
  if (!cost && !fit) return null;

  const shell = (children: React.ReactNode) => (
    <div
      style={{
        marginTop: 10, padding: "11px 13px", borderRadius: 8,
        background: "var(--card2)", border: "1px solid var(--border-soft)",
        fontSize: 13.5, lineHeight: 1.55, color: "var(--text-2)",
      }}
      aria-label="What this call costs"
    >
      {children}
    </div>
  );

  if (cost) {
    if (cost.nothing_to_do) {
      return shell(<>{cost.detail || "That is at or above what you already hold."}</>);
    }
    const ccy = cost.currency === "GBP" ? "£" : "$";
    return shell(
      <>
        Selling to {pct(cost.to_weight)} realises{" "}
        <strong className="tnum" style={{ color: "var(--text)" }}>
          {usd(cost.realised_gain, ccy)}
        </strong>{" "}
        of gain across {cost.lots_used ?? "—"} lots — about{" "}
        <strong className="tnum" style={{ color: "var(--text)" }}>
          {usd(cost.estimated_tax, ccy)}
        </strong>{" "}
        in tax
        {cost.trading_cost != null ? <> plus {usd(cost.trading_cost, ccy)} in costs</> : null}.
        {/* A wash-sale risk is the kind of thing a person finds out about in
            April. It belongs next to the decision, not in a footnote. */}
        {hasWashSaleRisk(cost) ? (
          <> <span style={{ color: "var(--tone-warn)" }}>
            Some lots carry a wash-sale risk.
          </span></>
        ) : null}
      </>,
    );
  }

  return shell(
    <>
      You already hold{" "}
      <strong className="tnum" style={{ color: "var(--text)" }}>
        {pct(fit!.already_owned?.total)}
      </strong>
      {fit!.already_owned?.through_funds ? (
        <> (including {pct(fit!.already_owned.through_funds)} through funds)</>
      ) : null}
      {fit!.if_you_added ? (
        <>; adding takes it to{" "}
          <strong className="tnum" style={{ color: "var(--text)" }}>
            {pct(fit!.if_you_added.owned_weight)}
          </strong>
        </>
      ) : null}
      {fit!.band_breach?.outside_band ? (
        <> — <span style={{ color: "var(--tone-warn)" }}>
          outside your policy band for {fit!.band_breach.asset_class}
        </span></>
      ) : null}
      .
    </>,
  );
}

export default CallConsequence;
