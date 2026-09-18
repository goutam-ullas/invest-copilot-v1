"use client";

/**
 * How a read is made — the opening of the methodology page since the symbol
 * page serves the driver-model consultation (2026-09). The landing trust
 * section links here with the distinction that sourced inputs and model
 * outputs are visibly separated. The Lead Analyst process and the verdict
 * track record follow under their own heading as the engine's internal
 * forward track, which a visitor no longer sees on a symbol page.
 */
import React from "react";

const h2: React.CSSProperties = { fontSize: "1.1rem", fontWeight: 700, margin: "0 0 6px", color: "var(--text)" };
const p: React.CSSProperties = { fontSize: "0.9rem", color: "var(--muted)", lineHeight: 1.6, margin: "0 0 10px" };

export function HowAReadIsMade() {
  return (
    <section style={{ display: "flex", flexDirection: "column", gap: 18, marginBottom: 32 }}>
      <div>
        <h2 style={{ fontSize: "1.5rem", fontWeight: 800, margin: 0 }}>How a read is made</h2>
        <p style={{ ...p, marginTop: 8 }}>
          Open a name and Dawo shows what today&apos;s price needs from the drivers the company itself
          reports, against their own trend, and where the evidence leans. There is no verdict on that
          page, no target and no conviction score. The read is built in four steps, and the split
          between what a model does and what arithmetic does is the point.
        </p>
      </div>
      <div>
        <h2 style={h2}>1. The drivers are the ones the company states</h2>
        <p style={p}>
          A model reads the last eight earnings releases and lists every operating metric the company
          gives with a number: data-center revenue, paid seats, price per ad, gross margin. It then
          names a structure for the company — which reported segments there are, which stated lines
          sit inside each, how they combine — using only that list. It may not name a unit, a customer
          count or a price the company does not disclose. The structure must reproduce reported revenue
          from the segment table within 2% in at least two fiscal years, or it is rejected.
        </p>
      </div>
      <div>
        <h2 style={h2}>2. Inputs are sourced; model outputs are labeled</h2>
        <p style={p}>
          Reported figures in the table come from three places, in order of trust: the XBRL statements
          the company files, the segment tables in its annual report, and the sentences in its releases
          and filings. A smaller model copies the sentence that states a figure; the figure is admitted
          only if the sentence is verbatim in the document, contains that exact number, is not guidance,
          and describes the driver it is filed under. A quarter-over-quarter figure is refused for a
          growth driver. Shares of a segment come from the annual report&apos;s product table or a stated
          dollar level, never from the model. Price-needs, scenario prices and trend paths are Dawo
          calculations, so the page labels them as model outputs rather than reported prints.
        </p>
      </div>
      <div>
        <h2 style={h2}>3. The arithmetic is the engine&apos;s, and you can open it</h2>
        <p style={p}>
          Each driver&apos;s trend is its own history, bounded by the same growth range the valuation
          model applies. &quot;Price needs&quot; solves one driver at a time for the value that makes the
          model equal today&apos;s price with the others at trend, and says so when a line cannot reach it
          alone. The headline figure is the single growth delta every priced driver would have to run
          against trend for the price to be right. Claims from the filings and calls are sorted to the
          driver they bear on and shown as a lean with counts for and against, never as a score.
        </p>
      </div>
      <div>
        <h2 style={h2}>4. A person reviews the structure, and your own calls are kept</h2>
        <p style={p}>
          A structure serves as a draft until a reviewer checks the segments, the lines, the shares and a
          sample of the claim tags; the reviewer&apos;s name is on the page. When you type your own rates
          and record what you believe, Dawo keeps that with the values you set and the price they
          reprice to, watches the next print against the condition you wrote, and shows you how your
          calls have done. That record is yours, and it is the only view on the page.
        </p>
      </div>
    </section>
  );
}
