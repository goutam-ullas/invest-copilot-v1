"use client";

/**
 * Phase E4 (2026-05-15) — public glossary reference page.
 *
 * Renders every entry from `lib/glossary.ts` grouped by domain, with
 * client-side search and stable anchor links (e.g. `/glossary#beneish_m`)
 * so the Jargon tooltip's "Learn more" CTA can deep-link directly to
 * a term.
 *
 * Public route (no auth) — the content is purely educational and worth
 * crawling for SEO. Matches the Dark-theme app shell.
 */

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { GLOSSARY, type GlossaryEntry, type GlossaryDomain } from "@/lib/glossary";

const DOMAIN_LABELS: Record<GlossaryDomain, string> = {
  valuation: "Valuation",
  quality: "Quality",
  forensic: "Forensic / accounting quality",
  portfolio_risk: "Portfolio risk",
  capital: "Capital allocation",
  performance: "Performance",
  structural: "Concepts & jargon",
  macro: "Macroeconomics",
};

// Stable display order. Matches roughly the order users encounter
// these in the app (valuation → quality → forensic → risk → perf).
const DOMAIN_ORDER: GlossaryDomain[] = [
  "valuation",
  "quality",
  "forensic",
  "portfolio_risk",
  "performance",
  "capital",
  "macro",
  "structural",
];

type EntryWithKey = GlossaryEntry & { key: string };

export default function GlossaryPage() {
  const [query, setQuery] = useState("");

  // Group entries by domain once on mount.
  const grouped = useMemo(() => {
    const out: Record<GlossaryDomain, EntryWithKey[]> = {
      valuation: [],
      quality: [],
      forensic: [],
      portfolio_risk: [],
      capital: [],
      performance: [],
      structural: [],
      macro: [],
    };
    for (const [key, entry] of Object.entries(GLOSSARY)) {
      const e = entry as GlossaryEntry;
      out[e.domain].push({ ...e, key });
    }
    // Alphabetize within each domain.
    for (const d of DOMAIN_ORDER) {
      out[d].sort((a, b) => a.label.localeCompare(b.label));
    }
    return out;
  }, []);

  // Filter to entries matching the search query (label or definition).
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return grouped;
    const result: Record<GlossaryDomain, EntryWithKey[]> = {
      valuation: [],
      quality: [],
      forensic: [],
      portfolio_risk: [],
      capital: [],
      performance: [],
      structural: [],
      macro: [],
    };
    for (const d of DOMAIN_ORDER) {
      result[d] = grouped[d].filter((e) =>
        e.label.toLowerCase().includes(q) ||
        e.short.toLowerCase().includes(q) ||
        e.definition.toLowerCase().includes(q) ||
        e.key.toLowerCase().includes(q),
      );
    }
    return result;
  }, [grouped, query]);

  const totalCount = useMemo(
    () => Object.values(grouped).reduce((sum, list) => sum + list.length, 0),
    [grouped],
  );
  const filteredCount = useMemo(
    () => Object.values(filtered).reduce((sum, list) => sum + list.length, 0),
    [filtered],
  );

  // On mount, if URL has a hash, scroll to that term. Re-runs on
  // hashchange (back/forward navigation between terms).
  useEffect(() => {
    const scrollToHash = () => {
      const hash = window.location.hash.replace(/^#/, "");
      if (!hash) return;
      const el = document.getElementById(`term-${hash}`);
      if (el) {
        // Small delay so layout settles, then scroll into view with a
        // bit of offset so the term sits below any sticky header.
        setTimeout(() => {
          el.scrollIntoView({ behavior: "smooth", block: "start" });
        }, 80);
      }
    };
    scrollToHash();
    window.addEventListener("hashchange", scrollToHash);
    return () => window.removeEventListener("hashchange", scrollToHash);
  }, []);

  return (
    <div
      style={{
        minHeight: "100vh",
        background: "var(--bg, #0a0b0d)",
        color: "var(--text)",
        padding: "32px 16px 64px",
      }}
    >
      <div style={{ maxWidth: 880, margin: "0 auto" }}>
        {/* Header */}
        <header style={{ marginBottom: 24 }}>
          <div style={{ marginBottom: 8 }}>
            <Link
              href="/"
              style={{
                color: "var(--muted)",
                textDecoration: "none",
                fontSize: "0.84rem",
              }}
            >
              ← Back to Dawo
            </Link>
          </div>
          <h1
            style={{
              fontSize: "1.8rem",
              fontWeight: 700,
              margin: "0 0 8px",
              letterSpacing: "-0.02em",
            }}
          >
            Glossary
          </h1>
          <p
            style={{
              fontSize: "0.94rem",
              color: "var(--muted)",
              lineHeight: 1.5,
              margin: "0 0 20px",
              maxWidth: 640,
            }}
          >
            Every financial term used in Dawo, explained in plain
            English. {totalCount} entries across 7 domains.
          </p>

          {/* Search */}
          <div style={{ position: "relative", maxWidth: 480 }}>
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={`Search ${totalCount} terms…`}
              aria-label="Search glossary"
              style={{
                width: "100%",
                padding: "10px 14px",
                background: "var(--card, #16181c)",
                border: "1px solid var(--border, rgba(255,255,255,0.08))",
                borderRadius: 8,
                color: "var(--text)",
                fontSize: "0.92rem",
                outline: "none",
                fontFamily: "inherit",
              }}
            />
            {query && (
              <div
                style={{
                  fontSize: "0.78rem",
                  color: "var(--muted)",
                  marginTop: 6,
                }}
              >
                {filteredCount === 0
                  ? "No matches"
                  : `${filteredCount} match${filteredCount === 1 ? "" : "es"}`}
              </div>
            )}
          </div>
        </header>

        {/* Domain ToC — visible when not searching */}
        {!query && (
          <nav
            aria-label="Glossary sections"
            style={{
              display: "flex",
              flexWrap: "wrap",
              gap: 8,
              marginBottom: 28,
              padding: "12px 14px",
              background: "var(--card, #16181c)",
              border: "1px solid var(--border, rgba(255,255,255,0.08))",
              borderRadius: 8,
              fontSize: "0.82rem",
            }}
          >
            {DOMAIN_ORDER.filter((d) => grouped[d].length > 0).map((d) => (
              <a
                key={d}
                href={`#section-${d}`}
                style={{
                  color: "var(--accent, #1A8FD4)",
                  textDecoration: "none",
                  padding: "4px 10px",
                  borderRadius: 6,
                  background: "rgba(26, 143, 212, 0.08)",
                  border: "1px solid rgba(26, 143, 212, 0.18)",
                }}
              >
                {DOMAIN_LABELS[d]} ({grouped[d].length})
              </a>
            ))}
          </nav>
        )}

        {/* Sections */}
        {DOMAIN_ORDER.map((d) => {
          const entries = filtered[d];
          if (entries.length === 0) return null;
          return (
            <section
              key={d}
              id={`section-${d}`}
              style={{ marginBottom: 36, scrollMarginTop: 16 }}
            >
              <h2
                style={{
                  fontSize: "0.74rem",
                  fontWeight: 700,
                  textTransform: "uppercase",
                  letterSpacing: "0.08em",
                  color: "var(--muted)",
                  margin: "0 0 14px",
                  paddingBottom: 8,
                  borderBottom: "1px solid var(--border, rgba(255,255,255,0.06))",
                }}
              >
                {DOMAIN_LABELS[d]}
              </h2>
              <div
                style={{
                  display: "flex",
                  flexDirection: "column",
                  gap: 12,
                }}
              >
                {entries.map((e) => (
                  <article
                    key={e.key}
                    id={`term-${e.key}`}
                    style={{
                      padding: "14px 16px",
                      background: "var(--card, #16181c)",
                      border: "1px solid var(--border, rgba(255,255,255,0.06))",
                      borderRadius: 8,
                      scrollMarginTop: 16,
                    }}
                  >
                    <h3
                      style={{
                        fontSize: "1rem",
                        fontWeight: 600,
                        margin: "0 0 4px",
                        display: "flex",
                        alignItems: "baseline",
                        gap: 8,
                        flexWrap: "wrap",
                      }}
                    >
                      {e.label}
                      {e.short && e.short !== e.label && (
                        <span
                          style={{
                            fontSize: "0.78rem",
                            fontWeight: 400,
                            color: "var(--muted)",
                          }}
                        >
                          ({e.short})
                        </span>
                      )}
                      <a
                        href={`#term-${e.key}`}
                        aria-label={`Anchor link to ${e.label}`}
                        style={{
                          color: "var(--muted)",
                          textDecoration: "none",
                          fontSize: "0.74rem",
                          fontWeight: 400,
                          opacity: 0.5,
                          marginLeft: "auto",
                        }}
                        title={`Copy link to ${e.label}`}
                      >
                        #
                      </a>
                    </h3>
                    <p
                      style={{
                        fontSize: "0.88rem",
                        color: "var(--text)",
                        lineHeight: 1.55,
                        margin: "0 0 6px",
                      }}
                    >
                      {e.definition}
                    </p>
                    {e.why_it_matters && (
                      <p
                        style={{
                          fontSize: "0.82rem",
                          color: "var(--muted)",
                          lineHeight: 1.5,
                          margin: "8px 0 0",
                          paddingTop: 8,
                          borderTop: "1px solid var(--border, rgba(255,255,255,0.06))",
                        }}
                      >
                        {e.why_it_matters}
                      </p>
                    )}
                    {e.range && !e.why_it_matters && (
                      <p
                        style={{
                          fontSize: "0.78rem",
                          color: "var(--muted)",
                          fontStyle: "italic",
                          margin: "8px 0 0",
                        }}
                      >
                        {e.range}
                      </p>
                    )}
                  </article>
                ))}
              </div>
            </section>
          );
        })}

        {query && filteredCount === 0 && (
          <div
            style={{
              padding: "32px 16px",
              textAlign: "center",
              color: "var(--muted)",
              fontSize: "0.9rem",
            }}
          >
            No terms match &ldquo;{query}&rdquo;. Try a different keyword
            or clear the search.
          </div>
        )}

        {/* Footer */}
        <footer
          style={{
            marginTop: 48,
            paddingTop: 24,
            borderTop: "1px solid var(--border, rgba(255,255,255,0.06))",
            fontSize: "0.78rem",
            color: "var(--muted)",
            textAlign: "center",
            lineHeight: 1.6,
          }}
        >
          Definitions here are educational, not investment advice. See{" "}
          <Link href="/contact" style={{ color: "var(--accent)" }}>
            contact
          </Link>{" "}
          to suggest a term or correction.
        </footer>
      </div>
    </div>
  );
}
