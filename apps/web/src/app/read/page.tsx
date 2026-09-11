/** /read — the names Dawo reads publicly, each linking to its read page. */
import type { Metadata } from "next";
import { LandingNav } from "@/components/landing/LandingNav";

const API_ORIGIN = process.env.BACKEND_URL || "https://api-morning-silence-6501.fly.dev";
export const revalidate = 3600;
export const metadata: Metadata = {
  title: "Reads",
  description: "What each covered stock's price assumes, driver by driver, from the company's own filings. Research, not advice.",
  alternates: { canonical: "/read" },
};

export default async function ReadIndexPage() {
  let names: { symbol: string; archetype?: string; as_of?: string | null }[] = [];
  try {
    const r = await fetch(`${API_ORIGIN}/engines/public/reads`, { next: { revalidate: 3600 } });
    if (r.ok) names = (await r.json()).names ?? [];
  } catch { names = []; }
  return (
    <div className="landing">
      <LandingNav current="home" />
      <main style={{ maxWidth: 980, margin: "0 auto", padding: "40px 24px 64px" }}>
        <div style={{ fontSize: "0.66rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--accent-text)", fontWeight: 700 }}>Reads</div>
        <h1 style={{ fontSize: "1.9rem", lineHeight: 1.15, margin: "6px 0 10px", letterSpacing: "-0.02em" }}>What each price assumes</h1>
        <p style={{ margin: "0 0 20px", color: "var(--text-2)", lineHeight: 1.6, maxWidth: "70ch" }}>
          For every name Dawo covers: the drivers the company reports, each with its last print, its trend and the rate today&apos;s price needs it to run at, with the evidence from the filings. No verdicts. Your own holdings get their read on first open in the app.
        </p>
        <ul style={{ listStyle: "none", padding: 0, margin: 0, display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(180px, 1fr))", gap: 10 }}>
          {names.map((n) => (
            <li key={n.symbol}>
              <a href={`/read/${n.symbol}`} style={{ display: "block", background: "var(--card)", border: "1px solid var(--border)", borderRadius: 10, padding: "12px 14px", color: "var(--text)", textDecoration: "none" }}>
                <b style={{ fontSize: "1.05rem" }}>{n.symbol}</b>
                <div style={{ fontSize: "0.74rem", color: "var(--muted)" }}>{n.as_of ? `read ${n.as_of}` : "read on file"}{n.archetype ? ` · ${n.archetype.replace(/_/g, " ")}` : ""}</div>
              </a>
            </li>
          ))}
          {names.length === 0 && <li style={{ color: "var(--muted)" }}>The reads could not be listed right now.</li>}
        </ul>
      </main>
    </div>
  );
}
