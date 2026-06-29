import Link from "next/link";
import { MobileMenuToggle } from "@/components/landing/LandingInteractive";

const POSTS = [
  {
    slug: "hims-hers-regulatory-bet",
    title: "Hims & Hers at $34: A Regulatory Bet Disguised as a Growth Story",
    date: "2026-06-29",
    author: "project_owner Mahapatra",
    description:
      "Wall Street price targets on Hims & Hers run from $12.50 to $60 — a five-fold spread that makes the consensus mean meaningless. Why the regulatory risk and the growth story are the same story.",
  },
  {
    slug: "nvidia-valuation-decomposition",
    title: "Nvidia at $5 Trillion: A Valuation Decomposition",
    date: "2026-06-15",
    author: "project_owner Mahapatra",
    description:
      "A reverse-DCF and scenario-weighted look at Nvidia at $208, where consensus is right, where it's understating the tails, and what would change the view.",
  },
];

export default function BlogIndex() {
  return (
    <div className="landing">
      <nav className="landingNav">
        <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
          <a href="/" className="landingBrand">Dawo</a>
          <span
            style={{
              fontSize: "0.6rem", fontWeight: 700, letterSpacing: "0.08em",
              textTransform: "uppercase", color: "var(--accent-text, #1A8FD4)",
              border: "1px solid var(--accent-border, rgba(26,143,212,0.4))", borderRadius: 4,
              padding: "1px 5px", lineHeight: 1.4,
            }}
          >
            Beta
          </span>
        </span>
        <div className="landingNavLinks">
          <a href="/#how" className="landingNavLink">How it works</a>
          <a href="/#depth" className="landingNavLink">What&apos;s behind a verdict</a>
          <a href="/methodology" className="landingNavLink">Methodology</a>
          <a href="/blog" className="landingNavLink" style={{ color: "var(--text)" }}>Blog</a>
          <a href="/login" className="landingNavLink">Sign in</a>
          <a href="/demo" className="landingNavCta">See it live</a>
        </div>
        <MobileMenuToggle />
      </nav>

      <main style={{ maxWidth: 720, margin: "0 auto", padding: "120px 24px 80px" }}>
        <h1 style={{ fontSize: "2rem", fontWeight: 700, marginBottom: 8, color: "var(--text)" }}>
          Blog
        </h1>
        <p style={{ color: "var(--muted)", marginBottom: 48, fontSize: "1.05rem" }}>
          Valuation decompositions, research methodology, and market analysis.
        </p>

        <div style={{ display: "flex", flexDirection: "column", gap: 32 }}>
          {POSTS.map((post) => (
            <Link
              key={post.slug}
              href={`/blog/${post.slug}`}
              style={{
                display: "block",
                background: "var(--card)",
                border: "1px solid var(--border-soft)",
                borderRadius: 12,
                padding: "24px 28px",
                textDecoration: "none",
                transition: "border-color 0.15s",
              }}
            >
              <time
                dateTime={post.date}
                style={{ fontSize: "0.8rem", color: "var(--muted)", fontWeight: 500 }}
              >
                {new Date(post.date + "T00:00:00").toLocaleDateString("en-US", {
                  year: "numeric", month: "long", day: "numeric",
                })}
              </time>
              <h2 style={{ fontSize: "1.25rem", fontWeight: 650, marginTop: 6, marginBottom: 8, color: "var(--text)" }}>
                {post.title}
              </h2>
              <p style={{ color: "var(--text-2)", fontSize: "0.95rem", margin: 0, lineHeight: 1.5 }}>
                {post.description}
              </p>
              <span style={{ display: "inline-block", marginTop: 12, fontSize: "0.85rem", color: "var(--accent-text, #1A8FD4)", fontWeight: 600 }}>
                Read →
              </span>
            </Link>
          ))}
        </div>
      </main>

      <footer className="landingFooter" style={{ marginTop: 80 }}>
        <div className="landingFooterLinks">
          <a href="/demo">Demo</a>
          <a href="/methodology">Methodology</a>
          <a href="/blog">Blog</a>
          <a href="/glossary">Glossary</a>
          <a href="/contact">Contact</a>
          <a href="/terms">Terms</a>
          <a href="/privacy">Privacy</a>
        </div>
        <div className="landingFooterCopy">&copy; 2026 Dawo</div>
      </footer>
    </div>
  );
}
