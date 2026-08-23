import Link from "next/link";
import { L, LIBRARY_DISCLOSURE } from "./styles";

const SECTIONS = [
  {
    href: "/library/what-failed",
    title: "What we tested and rejected",
    body:
      "Twelve candidate strategies that did not survive their own pre-registered tests, with the numbers that killed them. Almost nobody publishes this, which is exactly why it is here first.",
  },
  {
    href: "/library/how-we-test",
    title: "How we test things",
    body:
      "Register the hypothesis before touching the data. Compute achievable power before setting the bar. One attempt, no rescues. Adversarial review by someone who did not do the work.",
  },
  {
    href: "/library/the-risk-ladder",
    title: "The risk ladder",
    body:
      "Why the benefit of taking more risk flattens well before the top of the range, and why low volatility is not the same thing as safety once inflation is counted.",
  },
];

export default function LibraryIndex() {
  return (
    <main style={L.page}>
      <div style={L.wrap}>
        <p style={L.eyebrow}>Research library</p>
        <h1 style={L.h1}>What the evidence actually supports</h1>
        <p style={L.stand}>
          A decade of investment research, published in full — including the parts that did not
          work. Everything here is general information, identical for every reader, and written
          before we know who is reading it.
        </p>

        <div style={L.navGrid}>
          {SECTIONS.map((section) => (
            <Link key={section.href} href={section.href} style={L.navCard}>
              <h2 style={L.navTitle}>{section.title}</h2>
              <p style={L.navBody}>{section.body}</p>
            </Link>
          ))}
        </div>

        <h2 style={L.h2}>Why publish the failures</h2>
        <p style={L.p}>
          Most investment research you can read is the survivor of an unreported search. A dozen
          variants were tried, one looked good, and only that one was written up. The result is a
          literature that appears far more successful than the underlying process was.
        </p>
        <p style={L.p}>
          The only real defence is to fix the test in advance and then publish the outcome
          whichever way it goes. That is what the record here is: not a highlight reel, but the
          whole ledger, kept because a research programme that reports only its successes is not
          reporting anything.
        </p>

        <footer style={L.footer}>{LIBRARY_DISCLOSURE}</footer>
      </div>
    </main>
  );
}
