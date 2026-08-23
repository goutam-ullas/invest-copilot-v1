import type { Metadata } from "next";
import Link from "next/link";
import { METHOD } from "../content";
import { L, LIBRARY_DISCLOSURE } from "../styles";

export const metadata: Metadata = {
  title: "How we test things",
  description:
    "Pre-registration, power before thresholds, one attempt with no rescues, and adversarial review — the method behind the research library.",
  alternates: { canonical: "/library/how-we-test" },
};

export default function HowWeTest() {
  return (
    <main style={L.page}>
      <div style={L.wrap}>
        <Link href="/library" style={L.back}>← Research library</Link>
        <p style={L.eyebrow}>Method</p>
        <h1 style={L.h1}>How we test things</h1>
        <p style={L.stand}>
          Backtesting is easy to do and very easy to fool yourself with. These six rules exist
          because each of them is a way people routinely arrive at a confident wrong answer.
        </p>

        {METHOD.map((principle, index) => (
          <article key={principle.title} style={L.card}>
            <div style={L.rowHead}>
              <h2 style={L.cardTitle}>
                {index + 1}. {principle.title}
              </h2>
            </div>
            <p style={L.cardBody}>{principle.body}</p>
          </article>
        ))}

        <h2 style={L.h2}>The cost of doing this</h2>
        <p style={L.p}>
          Testing this way rejects almost everything. That is the intended behaviour — the base
          rate for active investment strategies genuinely is close to zero, and a method that
          approved things at a comfortable rate would be measuring its own leniency rather than
          the strategies.
        </p>
        <p style={L.p}>
          It also means the honest conclusion is often unexciting: hold a broadly diversified
          portfolio, rebalance on a rule, and be sceptical of anything promising more. We would
          rather publish that than a more interesting claim we cannot support.
        </p>

        <footer style={L.footer}>{LIBRARY_DISCLOSURE}</footer>
      </div>
    </main>
  );
}
