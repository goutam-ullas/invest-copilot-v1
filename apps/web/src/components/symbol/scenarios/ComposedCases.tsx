"use client";

/**
 * The three cases, priced by the engine from named drivers.
 *
 * The cases beside this one come from the Lead Analyst's authored scenario
 * assumptions — the numbers gate 2.9 found unstable across replicates of
 * identical evidence. These come from a different place: the model names a
 * business driver and its direction, the tornado measures what a shock to that
 * input does to the DCF, and the engine composes the moves. Bull is every
 * favourable driver landing, bear every adverse one, base the
 * probability-weighted expectation between them.
 *
 * So each price is explicable — "$339, plus 12% if datacenter growth holds" —
 * rather than a rate someone chose. Every figure here is measured; every name
 * and direction is authored.
 *
 * Renders NOTHING but its reason when the cases could not be priced. The three
 * live refusals are different facts and are shown as different sentences: a run
 * that zeroed the DCF, a symbol with no history to build one from, and a run
 * that named no drivers.
 */

import { useEffect, useState } from "react";
import {
  getSymbolCase, getSymbolValuation,
  type SymbolCase, type SymbolValuation,
} from "@/lib/client";

const usd = (v: number | null | undefined) =>
  v == null ? "—" : `$${v.toFixed(2)}`;

const signed = (v: number | null | undefined) =>
  v == null ? "" : `${v > 0 ? "+" : ""}${v.toFixed(1)}%`;

const KIND_LABEL: Record<string, string> = {
  bear: "Bear", base: "Base", bull: "Bull",
};

/** Why there are no cases, in the reader's terms rather than the engine's. */
export function refusalSentence(reason: string | null | undefined,
                                symbol: string): string | null {
  switch (reason) {
    case "dcf_not_trusted_for_this_symbol":
      return `The analysis set this company's DCF aside, so there is no model to price cases through. The methods above stand on their own.`;
    case "no_dcf_inputs":
      return `We do not hold enough reported history for ${symbol} to build the cash-flow model these cases are priced from.`;
    case "no_priced_drivers":
      return `No business driver on this run maps to a measurable model input, so there is nothing to size a case from.`;
    default:
      return reason ? `Cases are not available for ${symbol}.` : null;
  }
}

export function ComposedCases({ symbol }: { symbol: string }) {
  const [data, setData] = useState<SymbolValuation | null>(null);
  // The words and the numbers come from different layers ON PURPOSE, and they
  // are fetched separately so a missing case never blanks the prices and a
  // missing price never blanks the story.
  const [story, setStory] = useState<SymbolCase | null>(null);

  useEffect(() => {
    let live = true;
    getSymbolValuation(symbol).then((d) => live && setData(d));
    getSymbolCase(symbol).then((d) => live && setStory(d));
    return () => {
      live = false;
    };
  }, [symbol]);

  if (!data || !data.ok) return null;

  const cases = data.cases;
  const spot = data.spot ?? null;
  const anchor = data.anchor ?? null;

  const shell = (children: React.ReactNode) => (
    <section
      style={{
        border: "1px solid var(--border)",
        background: "var(--card)",
        borderRadius: 12,
        padding: "18px 20px",
        marginBottom: 14,
      }}
      aria-label="The three cases"
    >
      <div style={{
        fontSize: 10.5, letterSpacing: "0.09em", textTransform: "uppercase",
        color: "var(--muted)", fontWeight: 700, marginBottom: 10,
      }}>
        The three cases
      </div>
      {children}
    </section>
  );

  if (!cases) {
    const why = refusalSentence(data.cases_unavailable_reason, symbol);
    if (!why) return null;
    return shell(
      <div style={{ fontSize: 13.5, lineHeight: 1.55, color: "var(--text-2)" }}>
        {why}
      </div>,
    );
  }

  const mechanism = (kind: string) =>
    (story?.ok
      ? (story as unknown as Record<string, string | null>)[`${kind}_mechanism`]
      : null) || null;

  const order = ["bear", "base", "bull"];
  const rows = [...cases.scenarios].sort(
    (a, b) => order.indexOf(a.kind) - order.indexOf(b.kind),
  );

  return shell(
    <>
      <div
        style={{
          display: "flex", flexWrap: "wrap", gap: 1,
          background: "var(--border-soft)", border: "1px solid var(--border-soft)",
          borderRadius: 8, overflow: "hidden",
        }}
      >
        {rows.map((s) => (
          <div key={s.kind} style={{
            background: "var(--card2)", padding: "12px 14px",
            flex: "1 1 200px", minWidth: 0,
          }}>
            <div style={{
              fontSize: 10, letterSpacing: "0.08em", textTransform: "uppercase",
              color: "var(--muted)", fontWeight: 700, marginBottom: 4,
            }}>
              {KIND_LABEL[s.kind] ?? s.kind}
            </div>
            <div style={{ fontSize: 21, fontWeight: 700, color: "var(--text)" }}
                 className="tnum">
              {usd(s.price)}
            </div>
            {/* Against the PRICE, because that is the comparison the reader is
                making anyway — and computing it on each surface separately is
                how two of them come to disagree. */}
            {s.vs_spot_pct != null ? (
              <div style={{
                fontSize: 12, marginTop: 2,
                color: s.vs_spot_pct >= 0 ? "var(--tone-good)" : "var(--tone-bad)",
              }} className="tnum">
                {signed(s.vs_spot_pct)} vs {usd(spot)}
              </div>
            ) : null}
            {/* The mechanism, in words, under the price. A case price with no
                account of what would have to happen is a number to argue with
                and nothing to argue about. */}
            {mechanism(s.kind) ? (
              <div style={{
                fontSize: 12, lineHeight: 1.5, color: "var(--text-2)",
                marginTop: 7,
              }}>
                {mechanism(s.kind)}
              </div>
            ) : null}
            {/* LEVERS carry the number; the drivers are what the model says
                acts through them. Attaching the figure to each driver made
                every driver sharing an input look separately sized — export
                controls and an inference wave both at 1.8%, because both map
                to terminal growth. */}
            {s.levers && s.levers.length ? (
              <ul style={{
                margin: "8px 0 0", padding: 0, listStyle: "none",
                fontSize: 11.5, lineHeight: 1.5, color: "var(--text-2)",
              }}>
                {s.levers.slice(0, 5).map((L, i) => (
                  <li key={i} style={{ marginBottom: 5 }}>
                    <span style={{ display: "flex", gap: 6 }}>
                      <span className="tnum" style={{
                        color: (L.move_pct ?? 0) >= 0 ? "var(--tone-good)" : "var(--tone-bad)",
                        fontWeight: 600, flex: "0 0 auto",
                      }}>
                        {signed(L.move_pct)}
                      </span>
                      <span style={{ minWidth: 0, color: "var(--text)" }}>{L.label ?? L.lever}</span>
                    </span>
                    {L.drivers && L.drivers.length ? (
                      <span style={{ display: "block", paddingLeft: 44, color: "var(--muted)" }}>
                        via {L.drivers.filter(Boolean).join(" · ")}
                      </span>
                    ) : null}
                  </li>
                ))}
              </ul>
            ) : s.drivers && s.drivers.length ? (
              <ul style={{
                margin: "8px 0 0", padding: 0, listStyle: "none",
                fontSize: 11.5, lineHeight: 1.5, color: "var(--text-2)",
              }}>
                {s.drivers.slice(0, 4).map((d, i) => (
                  <li key={i} style={{ display: "flex", gap: 6 }}>
                    <span className="tnum" style={{
                      color: (d.move_pct ?? 0) >= 0 ? "var(--tone-good)" : "var(--tone-bad)",
                      fontWeight: 600, flex: "0 0 auto",
                    }}>
                      {signed(d.move_pct)}
                    </span>
                    <span style={{ minWidth: 0 }}>{d.name}</span>
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
        ))}
      </div>

      {/* Where our reading departs from consensus, and the one assumption
          behind it. Prose only — the street's own number sits in the methods
          table above. */}
      {story?.ok && story.street_where_we_differ ? (
        <div style={{
          marginTop: 12, padding: "11px 13px", borderRadius: 8,
          background: "var(--card2)", border: "1px solid var(--border-soft)",
        }}>
          <div style={{
            fontSize: 10, letterSpacing: "0.08em", textTransform: "uppercase",
            color: "var(--muted)", fontWeight: 700, marginBottom: 4,
          }}>
            Where we differ from the street
          </div>
          <div style={{ fontSize: 13, lineHeight: 1.55, color: "var(--text-2)" }}>
            {story.street_where_we_differ}
          </div>
          {story.street_driving_assumption ? (
            <div style={{ fontSize: 12, marginTop: 6, color: "var(--muted)" }}>
              It comes down to one assumption:{" "}
              <strong style={{ color: "var(--text-2)" }}>
                {story.street_driving_assumption}
              </strong>
              .
            </div>
          ) : null}
        </div>
      ) : null}

      <div style={{ marginTop: 10, fontSize: 12, lineHeight: 1.55, color: "var(--muted)" }}>
        Each move is what this model does when one of its inputs is shocked by a
        stated amount — recomputed, not observed, and not chosen by anyone. A
        lever moves at most once per side, however many drivers act through it.
        {anchor?.cases_anchored_on != null ? (
          <>
            {" "}All three start from{" "}
            <strong className="tnum" style={{ color: "var(--text-2)" }}>
              {usd(anchor.cases_anchored_on)}
            </strong>{" "}
            — the model run on reported history and a computed cost of capital.
          </>
        ) : null}
        {/* The two DCFs on this page differ, sometimes by a lot. Saying so is
            the alternative to a reader deciding one of them is a typo. */}
        {anchor?.published_dcf_base != null
          && anchor.anchor_vs_published_dcf_pct != null
          && Math.abs(anchor.anchor_vs_published_dcf_pct) >= 5 ? (
          <>
            {" "}That differs from the{" "}
            <strong className="tnum" style={{ color: "var(--text-2)" }}>
              {usd(anchor.published_dcf_base)}
            </strong>{" "}
            in the methods table above, which runs the analyst&apos;s own
            assumptions rather than the history.
          </>
        ) : null}
      </div>

      {/* A lever the model cannot respond to. Reporting 0% here is what made
          NVDA's growth read as irrelevant when the truth is that the model
          caps growth below where NVDA actually sits. */}
      {cases.at_bound && cases.at_bound.length ? (
        <div style={{ marginTop: 6, fontSize: 11.5, color: "var(--tone-warn)", lineHeight: 1.5 }}>
          {cases.at_bound.map((b) => b.detail || b.lever).filter(Boolean).join(" · ")}
        </div>
      ) : null}

      {cases.drivers_unpriced && cases.drivers_unpriced.length ? (
        <div style={{ marginTop: 6, fontSize: 11.5, color: "var(--muted)" }}>
          Named but not priced, because they do not map to a model input:{" "}
          {cases.drivers_unpriced.filter(Boolean).join(", ")}.
        </div>
      ) : null}
    </>,
  );
}

export default ComposedCases;
