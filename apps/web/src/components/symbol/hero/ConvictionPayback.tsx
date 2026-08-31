"use client";

/**
 * What you said about this name, and what has changed since.
 *
 * The objection that sank the previous north star was the right one: a journal
 * nobody reads back is worth not collecting. This is the answer — the record
 * returned on the next visit, on the same page, saying what has changed about
 * the reasons THEY gave rather than restating their own sentence at them.
 *
 * It never says whether they were right. That needs an outcome, calibration is
 * where it belongs, and a record that starts grading you early is a record you
 * stop trusting.
 *
 * Two affordances, both one tap, both resolving: Still holds / Changed my mind.
 */

import { useCallback, useEffect, useState } from "react";
import { getConvictionPayback, type ConvictionPayback as Payback } from "@/lib/client";
import { trackEvent } from "@/providers/PostHogProvider";

const monthYear = (iso?: string | null) => {
  if (!iso) return "";
  const d = new Date(iso.replace(" ", "T"));
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleDateString(undefined, { month: "long", year: "numeric" });
};

const pct = (v: number | null | undefined) =>
  v == null ? "—" : `${(v * 100).toFixed(1)}%`;

export function ConvictionPayback({
  symbol, onRevisit,
}: { symbol: string; onRevisit?: (symbol: string) => void }) {
  const [data, setData] = useState<Payback | null>(null);
  const [done, setDone] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    getConvictionPayback(symbol).then((d) => live && setData(d));
    return () => { live = false; };
  }, [symbol]);

  const act = useCallback((how: "still_holds" | "changed_mind") => {
    trackEvent("conviction_revisited", {
      symbol, how,
      reasons_under_pressure: (data?.reasons_under_pressure || []).length,
      bar_moved_pp: data?.bar_moved_pp ?? null,
    });
    setDone(how);
    if (how === "changed_mind") onRevisit?.(symbol);
  }, [symbol, data, onRevisit]);

  if (!data?.ok || !data.prior) return null;

  const when = monthYear(data.prior.recorded_at);
  const pressure = data.reasons_under_pressure || [];
  const moved = data.bar_moved_pp;

  return (
    <section
      style={{
        border: "1px solid var(--border)", background: "var(--card)",
        borderRadius: 12, padding: "16px 18px", marginBottom: 14,
      }}
      aria-label="You, before"
    >
      <div style={{
        fontSize: 10.5, letterSpacing: "0.09em", textTransform: "uppercase",
        color: "var(--muted)", fontWeight: 700, marginBottom: 8,
      }}>
        You, before
      </div>

      <p style={{ fontSize: 15, lineHeight: 1.55, color: "var(--text)", margin: "0 0 10px" }}>
        {when ? <>In {when} you </> : <>You </>}
        <strong>{data.prior.action}</strong>
        {data.prior.reason ? <>, because {data.prior.reason}.</> : "."}
      </p>

      {/* What has changed — the half that makes the record worth keeping. */}
      {(moved != null || pressure.length > 0) ? (
        <p style={{
          fontSize: 14, lineHeight: 1.55, color: "var(--text-2)",
          background: "var(--card2)", borderLeft: "2px solid var(--accent)",
          padding: "10px 13px", borderRadius: "0 6px 6px 0", margin: "0 0 12px",
        }}>
          {moved != null && data.then_required_cagr != null && data.now_required_cagr != null ? (
            <>
              Since then the price has gone from requiring{" "}
              <strong className="tnum">{pct(data.then_required_cagr)}</strong> a year to{" "}
              <strong className="tnum">{pct(data.now_required_cagr)}</strong> — the same view
              is {moved < 0 ? "a lower" : "a higher"} bar than it was.
            </>
          ) : null}
          {pressure.length > 0 ? (
            <>
              {moved != null ? " " : null}
              {pressure.length === 1
                ? <>The reason under pressure is <strong>{pressure[0]}</strong>, which now sits on the adverse side of the case.</>
                : <>Two of your reasons are under pressure: <strong>{pressure.join(", ")}</strong>.</>}
            </>
          ) : null}
        </p>
      ) : (
        <p style={{ fontSize: 13.5, color: "var(--muted)", margin: "0 0 12px", lineHeight: 1.5 }}>
          Nothing material has changed about the reasons you gave.
        </p>
      )}

      {done ? (
        <p style={{ fontSize: 13, color: "var(--muted)", margin: 0 }}>
          {done === "still_holds" ? "Kept." : "Noted — record a new call below."}
        </p>
      ) : (
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button
            type="button"
            onClick={() => act("still_holds")}
            style={{
              fontSize: 13.5, fontWeight: 600, padding: "7px 13px", borderRadius: 7,
              border: "1px solid var(--accent-border)", background: "var(--accent-bg)",
              color: "var(--accent)", cursor: "pointer",
            }}
          >
            Still holds
          </button>
          <button
            type="button"
            onClick={() => act("changed_mind")}
            style={{
              fontSize: 13.5, padding: "7px 13px", borderRadius: 7,
              border: "1px solid var(--border)", background: "var(--card2)",
              color: "var(--text-2)", cursor: "pointer",
            }}
          >
            Changed my mind
          </button>
        </div>
      )}
    </section>
  );
}

export default ConvictionPayback;
