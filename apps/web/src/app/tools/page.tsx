import Link from "next/link";
import { L, LIBRARY_DISCLOSURE } from "../library/styles";

/**
 * The hub. Until now the four surfaces were unconnected islands — someone
 * landing on the PFIC calculator from a search had no way to discover the rest.
 * Ordered by how a person actually arrives: the free number first, then the
 * fuller picture, then the evidence behind it.
 */

const TOOLS = [
  {
    href: "/tools/pfic",
    eyebrow: "Free · US taxpayers",
    title: "PFIC cost calculator",
    body:
      "What the US excess-distribution rules cost you on Indian mutual funds, with the full year-by-year derivation. The number is available nowhere else, and we give it away.",
  },
  {
    href: "/tools/diagnostic",
    eyebrow: "US · UK · Netherlands",
    title: "Cross-border diagnostic",
    body:
      "Your Indian holdings and your local ones, measured together: currency exposure, concentration, annual cost, and which reporting obligations a position of this shape triggers.",
  },
  {
    href: "/tools/workbench",
    eyebrow: "Free",
    title: "Backtest workbench",
    body:
      "Test an allocation with the out-of-sample half held back and the significance bar tightening every time you try another variant. Built to make fooling yourself harder, not easier.",
  },
  {
    href: "/library",
    eyebrow: "Research",
    title: "The research library",
    body:
      "A decade of investment research published in full — including the twelve strategies that failed their own pre-registered tests. Almost nobody prints that part.",
  },
];

export default function ToolsHub() {
  return (
    <main style={L.page}>
      <div style={L.wrap}>
        <p style={L.eyebrow}>Tools</p>
        <h1 style={L.h1}>For people whose money is in two countries</h1>
        <p style={L.stand}>
          Your adviser where you live does not understand your Indian assets. Your adviser in
          India does not understand your tax where you live. These are the tools for the gap
          between them.
        </p>

        <div style={L.navGrid}>
          {TOOLS.map((tool) => (
            <Link key={tool.href} href={tool.href} style={L.navCard}>
              <p style={{ ...L.eyebrow, margin: "0 0 8px", fontSize: 11 }}>{tool.eyebrow}</p>
              <h2 style={L.navTitle}>{tool.title}</h2>
              <p style={L.navBody}>{tool.body}</p>
            </Link>
          ))}
        </div>

        <h2 style={L.h2}>What these will not do</h2>
        <p style={L.p}>
          None of them recommends an investment, proposes an allocation, or tells you what to buy
          or sell. They compute, measure and show evidence; the decisions stay yours. That is a
          deliberate limit rather than a missing feature — it is what lets us be useful about
          money in two tax systems without pretending to be your adviser in either.
        </p>

        <footer style={L.footer}>{LIBRARY_DISCLOSURE}</footer>
      </div>
    </main>
  );
}
