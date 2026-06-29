import type { MetadataRoute } from "next";
import { TOP_SYMBOLS } from "@/lib/topSymbols";

// .trim() defends against a trailing newline in the Vercel env var, which was
// corrupting every <loc> (and the robots Sitemap directive) with an embedded \n.
const SITE_URL = (process.env.NEXT_PUBLIC_SITE_URL || "https://www.dawo.ai").trim();

export default function sitemap(): MetadataRoute.Sitemap {
  const now = new Date().toISOString();

  const staticPages: MetadataRoute.Sitemap = [
    { url: SITE_URL, lastModified: now, changeFrequency: "daily", priority: 1.0 },
    { url: `${SITE_URL}/demo`, lastModified: now, changeFrequency: "monthly", priority: 0.6 },
    { url: `${SITE_URL}/methodology`, lastModified: now, changeFrequency: "weekly", priority: 0.7 },
    { url: `${SITE_URL}/glossary`, lastModified: now, changeFrequency: "monthly", priority: 0.6 },
    { url: `${SITE_URL}/privacy`, lastModified: now, changeFrequency: "yearly", priority: 0.3 },
    { url: `${SITE_URL}/terms`, lastModified: now, changeFrequency: "yearly", priority: 0.3 },
    { url: `${SITE_URL}/contact`, lastModified: now, changeFrequency: "monthly", priority: 0.4 },
    { url: `${SITE_URL}/blog`, lastModified: now, changeFrequency: "weekly", priority: 0.7 },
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

  return [...staticPages, ...researchPages];
}
