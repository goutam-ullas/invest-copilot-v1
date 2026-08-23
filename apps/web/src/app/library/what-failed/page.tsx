import type { Metadata } from "next";
import Link from "next/link";
import { REJECTIONS } from "../content";
import { L, LIBRARY_DISCLOSURE } from "../styles";

export const metadata: Metadata = {
  title: "What we tested and rejected",
  description:
    "Twelve investment strategies that failed their own pre-registered tests, with the statistics that killed them. The negative-results ledger from a decade of research.",
  alternates: { canonical: "/library/what-failed" },
};

export default function WhatFailed() {
  return (
    <main style={L.page}>
      <div style={L.wrap}>
        <Link href="/library" style={L.back}>← Research library</Link>
        <p style={L.eyebrow}>Negative results</p>
        <h1 style={L.h1}>What we tested and rejected</h1>
        <p style={L.stand}>
          Each of these was a serious candidate with a plausible mechanism behind it. Each was
          given one pre-registered attempt against a bar fixed in advance. Each failed, and was
          retired rather than tuned until it passed.
        </p>

        {REJECTIONS.map((item) => (
          <article key={item.candidate} style={L.card}>
            <div style={L.rowHead}>
              <h2 style={L.cardTitle}>{item.candidate}</h2>
              <span style={L.verdict}>{item.verdict}</span>
            </div>
            <p style={L.cardBody}>{item.detail}</p>
          </article>
        ))}

        <h2 style={L.h2}>What this list does not say</h2>
        <p style={L.p}>
          These are dispositions for the exact candidates and tests described, not proof that no
          version of the underlying idea could ever work. A strategy rejected at one allocation
          size, in one market, through one instrument, has been rejected in that form. Saying more
          than that would be the same overreach the tests exist to prevent.
        </p>
        <p style={L.p}>
          One candidate did survive its screen: a managed-futures allocation improved drawdown and
          risk-adjusted return, while reducing total return. It is treated as a defensive
          diversifier rather than a way to earn more, and it holds no allocation today.
        </p>

        <footer style={L.footer}>{LIBRARY_DISCLOSURE}</footer>
      </div>
    </main>
  );
}
