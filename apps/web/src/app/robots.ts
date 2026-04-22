import type { MetadataRoute } from "next";

const SITE_URL = process.env.NEXT_PUBLIC_SITE_URL || "https://www.dawo.ai";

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
