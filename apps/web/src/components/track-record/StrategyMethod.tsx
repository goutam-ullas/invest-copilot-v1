"use client";

/**
 * StrategyMethod — how the numbers in the Strategy tab are produced.
 *
 * The other two sections cover company research and the strategy tests we run
 * on our own book. Neither describes the surface a user actually operates:
 * the lab, where they build a mix of asset classes and see what it did. That
 * surface makes quantitative claims about a century of history and had no
 * published method behind it.
 *
 * Everything here is checkable against the engines: 10,055 annual
 * observations across 21 countries from three named academic and
 * institutional sources, eleven modern instruments, and two thresholds that
 * decide when a number is allowed to be shown at all.
 */

const card: React.CSSProperties = {
  background: "var(--card)",
  border: "1px solid var(--border)",
  borderRadius: 12,
  padding: "18px 20px",
};
const h2: React.CSSProperties = {
  fontSize: "1.1rem", fontWeight: 700, margin: "0 0 6px", color: "var(--text)",
};
const sub: React.CSSProperties = {
  fontSize: "0.86rem", color: "var(--text-2)", lineHeight: 1.6, margin: 0,
};
const li: React.CSSProperties = {
  fontSize: "0.86rem", color: "var(--text-2)", lineHeight: 1.6, marginBottom: 8,
};

const SOURCES: [string, string, string][] = [
  ["Shares, bonds, cash and inflation",
   "Jordà · Schularick · Taylor macrohistory",
   "1870–2020, 21 countries. The standard academic dataset for long-run asset returns."],
  ["Commodities",
   "AQR, Commodities for the Long Run",
   "Monthly excess returns from 1877, rebased onto the cash rate of the same year."],
  ["Gold",
   "World Bank commodity prices",
   "Priced from 1960, but only used from 1971 — before that it was pegged, and for much of it Americans could not legally hold it."],
];

const REFUSALS: [string, string][] = [
  ["It does not optimise",
   "Nothing here searches for a best mix. There is no objective function, because the thing being optimised — how much of a fall you can live with — is not in the data."],
  ["It does not rank",
   "Mixes are shown side by side and left unranked. Which trade-off is right depends on facts about your life that a database does not hold."],
  ["It does not forecast",
   "The forward view shows the spread of outcomes a mix has historically produced, with the average return removed. It is a picture of dispersion, not a prediction."],
];

export function StrategyMethod() {
  return (
    <section style={{ display: "flex", flexDirection: "column", gap: 20, marginBottom: 32 }}>
      <div>
        <h2 style={{ fontSize: "1.5rem", fontWeight: 800, margin: 0 }}>How the strategy lab works</h2>
        <p style={{ ...sub, fontSize: "0.9rem", marginTop: 6 }}>
          The lab lets you build a mix of asset classes and see what holding it would
          have been like — the return, the volatility, and above all the worst fall and
          how long it lasted. Two separate bodies of data sit behind it, and which one
          answers depends on the question you asked.
        </p>
      </div>

      <div style={card}>
        <h2 style={h2}>Two clocks</h2>
        <p style={sub}>
          <strong style={{ color: "var(--text)" }}>The last decade</strong> is measured on
          the actual funds — eleven instruments, monthly, from 2016. This is what you could
          really have bought, including its costs, so it is the honest answer to “what would
          this have done recently”.
        </p>
        <p style={{ ...sub, marginTop: 10 }}>
          <strong style={{ color: "var(--text)" }}>The century</strong> is measured on
          academic country-level series going back to 1870 — 10,055 annual observations
          across 21 countries. No fund existed for most of it. It cannot tell you what a
          product returned; it can tell you what happened to shares, bonds, cash and gold
          through two world wars, several inflations and every crash since.
        </p>
      </div>

      <div style={card}>
        <h2 style={h2}>Where the long history comes from</h2>
        <p style={sub}>Three sources, none of them ours, all of them citable.</p>
        <div style={{ marginTop: 14, overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.82rem", minWidth: 520 }}>
            <thead>
              <tr>
                {["What", "Source", "Span and caveat"].map((th) => (
                  <th key={th} style={{
                    textAlign: "left", padding: "8px 10px", borderBottom: "1px solid var(--border)",
                    color: "var(--muted)", fontWeight: 600, fontSize: "0.74rem",
                    letterSpacing: "0.06em", textTransform: "uppercase",
                  }}>{th}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {SOURCES.map(([what, source, span]) => (
                <tr key={what}>
                  <td style={{ padding: "10px", borderBottom: "1px solid var(--border-soft)", color: "var(--text)", fontWeight: 600, verticalAlign: "top" }}>{what}</td>
                  <td style={{ padding: "10px", borderBottom: "1px solid var(--border-soft)", color: "var(--text-2)", verticalAlign: "top" }}>{source}</td>
                  <td style={{ padding: "10px", borderBottom: "1px solid var(--border-soft)", color: "var(--text-2)", lineHeight: 1.5, verticalAlign: "top" }}>{span}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div style={card}>
        <h2 style={h2}>Why a window can be shorter than you expect</h2>
        <p style={sub}>
          A mix can only be measured over a period where <em>every</em> holding in it has
          data. Add one young instrument to ten old ones and the whole mix is measured over
          the young one’s life. The lab says which holding is doing the limiting rather than
          quietly shortening the window, because a ten-year number and a one-year number
          look identical once they are annualised.
        </p>
        <p style={{ ...sub, marginTop: 10 }}>
          Two thresholds follow from that. Under <strong style={{ color: "var(--text)" }}>12
          months</strong> no annualised figure is shown at all — annualising a few months
          produces a confident number from almost no evidence. Under{" "}
          <strong style={{ color: "var(--text)" }}>36 months</strong> the figures are shown
          but flagged as thin.
        </p>
      </div>

      <div style={card}>
        <h2 style={h2}>The seven starting points</h2>
        <p style={sub}>
          Preservation, Defensive, Cautious, Balanced, Growth, Aggressive, Maximum growth —
          seven researched mixes across six building blocks: global shares, high-quality
          bonds, inflation-linked bonds, gold, broad commodities, and cash. They are
          starting points, not recommendations: you can move any weight, and the numbers
          recompute on what you built rather than on what we suggested.
        </p>
      </div>

      <div style={card}>
        <h2 style={h2}>What it will not do</h2>
        <div style={{ marginTop: 12 }}>
          {REFUSALS.map(([title, body]) => (
            <div key={title} style={li}>
              <strong style={{ color: "var(--text)" }}>{title}.</strong> {body}
            </div>
          ))}
        </div>
      </div>

      <p style={{ ...sub, fontSize: "0.8rem", color: "var(--muted)" }}>
        Past performance is not a guide to future returns, and a century of data does not
        change that. The long history is here because it contains events no recent window
        does — not because it predicts the next one.
      </p>
    </section>
  );
}
