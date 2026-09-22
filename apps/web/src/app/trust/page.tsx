import type { Metadata } from "next";
import { LandingNav } from "@/components/landing/LandingNav";
import { PRODUCT_CONTRACT } from "@/lib/productContract";
import { BROKER_CONNECTOR, INPUT_LADDER, TRUST_FACTS } from "@/lib/trust";

export const metadata: Metadata = {
  title: "Data & Access",
  description:
    "How Dawo handles broker access, portfolio data, AI processing, deletion, and point-in-time proof.",
  alternates: { canonical: "/trust" },
};

const rows = [
  {
    title: "What Dawo can see",
    items: TRUST_FACTS.sees,
  },
  {
    title: "What Dawo can never do",
    items: TRUST_FACTS.never,
  },
  {
    title: "Where data goes",
    items: TRUST_FACTS.where,
  },
  {
    title: "How you leave",
    items: TRUST_FACTS.leave,
  },
];

export default function TrustPage() {
  return (
    <div className="landing">
      <LandingNav current="trust" />
      <main style={{ maxWidth: 1060, margin: "0 auto", padding: "44px 24px 88px", display: "grid", gap: 28 }}>
        <header style={{ maxWidth: "72ch", display: "grid", gap: 10 }}>
          <div style={{ fontSize: "0.66rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--accent-text)", fontWeight: 800 }}>
            Data & access
          </div>
          <h1 style={{ margin: 0, fontSize: "2.1rem", lineHeight: 1.12, letterSpacing: "-0.02em" }}>
            Dawo reads your portfolio. It cannot touch it.
          </h1>
          <p style={{ margin: 0, color: "var(--text-2)", lineHeight: 1.6, fontSize: "1rem" }}>
            {PRODUCT_CONTRACT.researchOnly} Brokerage connections use {BROKER_CONNECTOR} in read-only mode, and the data flow is intentionally narrow.
          </p>
        </header>

        <section style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(230px, 1fr))", gap: 14 }}>
          {rows.map((row) => (
            <article key={row.title} className="landingProofCard" style={{ margin: 0 }}>
              <div className="landingProofLabel">{row.title}</div>
              <ul style={{ margin: "10px 0 0", paddingLeft: 18, color: "var(--text-2)", lineHeight: 1.55, fontSize: "0.88rem", display: "grid", gap: 8 }}>
                {row.items.map((item) => <li key={item}>{item}</li>)}
              </ul>
            </article>
          ))}
        </section>

        <section className="landingProofCard" style={{ margin: 0 }}>
          <div className="landingProofLabel">Proof boundary</div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 14 }}>
            {PRODUCT_CONTRACT.proofPrinciples.map((p) => (
              <div key={p.title}>
                <h2 style={{ margin: "4px 0 5px", fontSize: "1rem", lineHeight: 1.25 }}>{p.title}</h2>
                <p style={{ margin: 0, color: "var(--text-2)", lineHeight: 1.55, fontSize: "0.88rem" }}>{p.body}</p>
              </div>
            ))}
          </div>
          <p style={{ margin: "16px 0 0", color: "var(--muted)", lineHeight: 1.55, fontSize: "0.84rem" }}>
            {PRODUCT_CONTRACT.backtestBoundary}
          </p>
        </section>

        <section className="landingProofCard" style={{ margin: 0 }}>
          <div className="landingProofLabel">Before connecting a broker</div>
          <p style={{ margin: "8px 0 0", color: "var(--text-2)", lineHeight: 1.6 }}>
            You can try the demo without an account. If you later connect a broker, Dawo receives position, balance and transaction data through {BROKER_CONNECTOR};
            it does not receive your broker password and has no trading or money-movement tools.
          </p>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))", gap: 10, marginTop: 16 }}>
            {INPUT_LADDER.map((step) => (
              <div key={step.title} style={{ border: "1px solid var(--border-soft)", borderRadius: 8, padding: "12px 14px", background: "var(--card2)" }}>
                <h2 style={{ margin: "0 0 5px", fontSize: "0.9rem" }}>{step.title}</h2>
                <p style={{ margin: 0, color: "var(--text-2)", lineHeight: 1.5, fontSize: "0.82rem" }}>{step.body}</p>
              </div>
            ))}
          </div>
          <div style={{ marginTop: 18, display: "flex", gap: 12, flexWrap: "wrap" }}>
            <a href="/demo" className="landingCtaPrimary">See it live</a>
            <a href="/privacy" className="landingHeroSecondary">Read the privacy policy -&gt;</a>
          </div>
        </section>
      </main>
    </div>
  );
}
