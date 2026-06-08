import type { MetadataRoute } from "next";

// .trim() defends against a trailing newline in the Vercel env var that was
// splitting the robots.txt Sitemap directive across two lines.
const SITE_URL = (process.env.NEXT_PUBLIC_SITE_URL || "https://www.dawo.ai").trim();

export default function robots(): MetadataRoute.Robots {
  return {
    rules: [
      {
        userAgent: "*",
        allow: "/",
        // Phase 7.23n: /accuracy and /accuracy/internal are internal-only.
        // noindex meta on the layout handles already-rendered SEO signals;
        // the robots disallow adds belt-and-suspenders protection.
        disallow: ["/api/", "/_next/", "/accuracy", "/accuracy/internal"],
      },
    ],
    sitemap: `${SITE_URL}/sitemap.xml`,
  };
}
