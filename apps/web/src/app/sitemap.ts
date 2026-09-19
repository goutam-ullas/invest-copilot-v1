import type { MetadataRoute } from "next";
import { TOP_SYMBOLS } from "@/lib/topSymbols";

const API_ORIGIN = process.env.BACKEND_URL || "https://api-morning-silence-6501.fly.dev";

// .trim() defends against a trailing newline in the Vercel env var, which was
// corrupting every <loc> (and the robots Sitemap directive) with an embedded \n.
const SITE_URL = (process.env.NEXT_PUBLIC_SITE_URL || "https://www.dawo.ai").trim();

/**
 * Every indexable PFIC scheme page.
 *
 * These are the acquisition surface: someone searching a fund they hold plus a
 * tax worry lands here. Failing softly to an empty list is deliberate — a
 * transient API problem should cost us the scheme pages for one build, not the
 * whole sitemap including the static routes.
 */
async function pficSchemePages(now: string): Promise<MetadataRoute.Sitemap> {
  try {
    const response = await fetch(`${API_ORIGIN}/public/pfic/scheme-slugs`, {
      next: { revalidate: 86400 },
    });
    if (!response.ok) return [];
    const body = await response.json();
    const slugs: string[] = Array.isArray(body?.slugs) ? body.slugs : [];
    if (body?.capped) {
      console.warn(
        `[sitemap] PFIC scheme slugs hit the cap at ${body.count}; the sitemap needs splitting.`,
      );
    }
    return slugs.map((slug) => ({
      url: `${SITE_URL}/tools/pfic/${slug}`,
      lastModified: now,
      changeFrequency: "weekly" as const,
      priority: 0.6,
    }));
  } catch {
    return [];
  }
}

async function publicReadPages(now: string): Promise<MetadataRoute.Sitemap> {
  try {
    const response = await fetch(`${API_ORIGIN}/engines/public/reads`, { next: { revalidate: 3600 } });
    if (!response.ok) return [];
    const names: { symbol: string; as_of?: string | null }[] = (await response.json())?.names ?? [];
    return [
      { url: `${SITE_URL}/read`, lastModified: now, changeFrequency: "daily" as const, priority: 0.8 },
      ...names.map((n) => ({ url: `${SITE_URL}/read/${n.symbol}`, lastModified: n.as_of ? `${n.as_of}T00:00:00.000Z` : now, changeFrequency: "daily" as const, priority: 0.8 })),
    ];
  } catch {
    return [];
  }
}

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const now = new Date().toISOString();

  const staticPages: MetadataRoute.Sitemap = [
    { url: SITE_URL, lastModified: now, changeFrequency: "daily", priority: 1.0 },
    { url: `${SITE_URL}/demo`, lastModified: now, changeFrequency: "monthly", priority: 0.6 },
    { url: `${SITE_URL}/methodology`, lastModified: now, changeFrequency: "weekly", priority: 0.7 },
    { url: `${SITE_URL}/trust`, lastModified: now, changeFrequency: "monthly", priority: 0.7 },
    { url: `${SITE_URL}/glossary`, lastModified: now, changeFrequency: "monthly", priority: 0.6 },
    { url: `${SITE_URL}/privacy`, lastModified: now, changeFrequency: "yearly", priority: 0.3 },
    { url: `${SITE_URL}/terms`, lastModified: now, changeFrequency: "yearly", priority: 0.3 },
    { url: `${SITE_URL}/contact`, lastModified: now, changeFrequency: "monthly", priority: 0.4 },
    { url: `${SITE_URL}/blog`, lastModified: now, changeFrequency: "weekly", priority: 0.7 },
    { url: `${SITE_URL}/tools`, lastModified: now, changeFrequency: "weekly", priority: 0.9 },
    { url: `${SITE_URL}/tools/pfic`, lastModified: now, changeFrequency: "weekly", priority: 0.9 },
    { url: `${SITE_URL}/tools/diagnostic`, lastModified: now, changeFrequency: "weekly", priority: 0.8 },
    { url: `${SITE_URL}/tools/workbench`, lastModified: now, changeFrequency: "monthly", priority: 0.7 },
    { url: `${SITE_URL}/library`, lastModified: now, changeFrequency: "monthly", priority: 0.8 },
    { url: `${SITE_URL}/library/what-failed`, lastModified: now, changeFrequency: "monthly", priority: 0.8 },
    { url: `${SITE_URL}/library/how-we-test`, lastModified: now, changeFrequency: "monthly", priority: 0.7 },
    { url: `${SITE_URL}/library/the-risk-ladder`, lastModified: now, changeFrequency: "monthly", priority: 0.7 },
    { url: `${SITE_URL}/blog/nvidia-valuation-decomposition`, lastModified: "2026-06-15T00:00:00.000Z", changeFrequency: "monthly", priority: 0.8 },
    { url: `${SITE_URL}/blog/hims-hers-regulatory-bet`, lastModified: "2026-06-29T00:00:00.000Z", changeFrequency: "monthly", priority: 0.8 },
  ];

  // Shared list with research/[symbol] generateStaticParams so the sitemap and
  // the prebuilt set never drift.
  const researchPages: MetadataRoute.Sitemap = TOP_SYMBOLS.map((sym) => ({
    url: `${SITE_URL}/research/${sym.toLowerCase()}`,
    lastModified: now,
    changeFrequency: "daily" as const,
    priority: 0.8,
  }));

  const readPages = await publicReadPages(now);
  return [...readPages, ...staticPages, ...researchPages, ...(await pficSchemePages(now))];
}
