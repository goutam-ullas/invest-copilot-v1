"use client";

/**
 * CompanyDescription — the per-symbol "what it does" section (redesign /
 * area-nav IA, M2).
 *
 * The plain-English business description + key facts that, until now, only
 * appeared on Opportunity-card hovers (CompanyHoverCard) and never on the
 * symbol page itself. Rendered at the TOP of the Company area, above the
 * relocated financials & quality content (QualityTab).
 *
 * Data: GET /engines/company-profile/{symbol} via `getCompanyProfile`. We
 * REUSE CompanyHoverCard's module-level fetch cache (`loadProfile`/`_cache`)
 * and `fmtMarketCap`, so the hover card and this section share ONE fetch per
 * symbol — no duplicate network call.
 *
 * Lazy by construction: this only fetches when it mounts, and the Company
 * area only mounts when the user navigates to it. Graceful when the profile
 * (or its `description`) is missing — the description paragraph is omitted and,
 * if there are no key facts either, the whole section renders nothing.
 *
 * Flag-gated by the caller (CompanyArea is mounted only under useRedesign()).
 */

import React, { useEffect, useState } from "react";
import type { CompanyProfile } from "@/lib/types";
import { _cache, loadProfile, fmtMarketCap } from "@/components/shared/CompanyHoverCard";

export type CompanyDescriptionProps = {
  symbol: string;
};

function fmtEmployees(v?: number | null): string | null {
  if (typeof v !== "number" || !Number.isFinite(v) || v <= 0) return null;
  return Math.round(v).toLocaleString();
}

function hostFromUrl(url?: string | null): string | null {
  if (!url || typeof url !== "string") return null;
  try {
    return new URL(url).host.replace(/^www\./, "");
  } catch {
    return url.replace(/^https?:\/\//, "").replace(/^www\./, "").replace(/\/.*$/, "") || null;
  }
}

type Fact = { label: string; value: React.ReactNode };

export function CompanyDescription({ symbol }: CompanyDescriptionProps) {
  const key = symbol.toUpperCase();
  // Seed synchronously from the shared cache so a profile already loaded by the
  // hover card paints immediately (no flash / no refetch).
  const [profile, setProfile] = useState<CompanyProfile | null>(
    _cache.get(key) ?? null,
  );
  const [loaded, setLoaded] = useState<boolean>(_cache.has(key));

  useEffect(() => {
    let cancelled = false;
    if (_cache.has(key)) {
      setProfile(_cache.get(key) ?? null);
      setLoaded(true);
      return () => {
        cancelled = true;
      };
    }
    setLoaded(false);
    loadProfile(key).then((res) => {
      if (cancelled) return;
      setProfile(res);
      setLoaded(true);
    });
    return () => {
      cancelled = true;
    };
  }, [key]);

  const description = profile?.description?.trim() || null;
  const sector = profile?.sector || null;
  const industry = profile?.industry || null;
  const ceo = profile?.ceo || null;
  const employees = fmtEmployees(profile?.employees);
  const country = profile?.country || null;
  const marketCap = fmtMarketCap(profile?.market_cap);
  const websiteHost = hostFromUrl(profile?.website);

  const facts: Fact[] = [];
  if (sector) facts.push({ label: "Sector", value: sector });
  if (industry) facts.push({ label: "Industry", value: industry });
  if (ceo) facts.push({ label: "CEO", value: ceo });
  if (employees) facts.push({ label: "Employees", value: <span className="rd-num">{employees}</span> });
  if (marketCap) facts.push({ label: "Market cap", value: <span className="rd-num">{marketCap}</span> });
  if (country) facts.push({ label: "Country", value: country });
  if (websiteHost && profile?.website) {
    facts.push({
      label: "Website",
      value: (
        <a
          href={profile.website}
          target="_blank"
          rel="noopener noreferrer"
          style={{ color: "var(--accent)", textDecoration: "none", fontWeight: 600 }}
        >
          {websiteHost}
        </a>
      ),
    });
  }

  // Nothing to show — don't render an empty shell. While still loading and the
  // cache was cold, render nothing (the Company area's QualityTab below carries
  // the content); once loaded with no profile data, also render nothing.
  if (!description && facts.length === 0) {
    if (!loaded) {
      return (
        <div
          style={{
            fontSize: "0.78rem",
            color: "var(--muted)",
            padding: "10px 2px 4px",
          }}
        >
          Loading company overview…
        </div>
      );
    }
    return null;
  }

  return (
    <section
      aria-label="What the company does"
      style={{ display: "flex", flexDirection: "column", gap: 14, paddingBottom: 8 }}
    >
      <div
        className="rd-sechead"
        style={{
          color: "var(--muted)",
          fontSize: "0.6rem",
          fontWeight: 700,
          letterSpacing: "0.1em",
          textTransform: "uppercase",
        }}
      >
        What it does
      </div>

      {description && (
        <p
          style={{
            fontSize: "0.92rem",
            lineHeight: 1.65,
            color: "var(--text)",
            margin: 0,
          }}
        >
          {description}
        </p>
      )}

      {facts.length > 0 && (
        <dl
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fill, minmax(150px, 1fr))",
            gap: 10,
            margin: 0,
            padding: "12px 14px",
            background: "var(--card)",
            border: "1px solid var(--border)",
            borderRadius: 10,
          }}
        >
          {facts.map((f) => (
            <div key={f.label} style={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0 }}>
              <dt
                style={{
                  fontSize: "0.62rem",
                  fontWeight: 700,
                  letterSpacing: "0.05em",
                  textTransform: "uppercase",
                  color: "var(--muted)",
                }}
              >
                {f.label}
              </dt>
              <dd
                style={{
                  margin: 0,
                  fontSize: "0.84rem",
                  fontWeight: 500,
                  color: "var(--text)",
                  lineHeight: 1.4,
                  overflowWrap: "anywhere",
                }}
              >
                {f.value}
              </dd>
            </div>
          ))}
        </dl>
      )}
    </section>
  );
}

export default CompanyDescription;
