import type { Metadata } from "next";
import PficCalculator from "../PficCalculator";

/**
 * Per-scheme landing pages — the programmatic SEO surface.
 *
 * The acquisition channel for this product is someone searching the name of a
 * fund they already hold alongside a tax worry they cannot size. One page per
 * AMFI scheme answers that query directly.
 *
 * The displayed name is looked up, never reconstructed from the slug. A slug
 * cannot tell you that "hdfc" is an acronym and "top" is not, and these titles
 * are the first thing a prospective user sees — a mangled fund name reads as
 * carelessness about exactly the thing we are asking to be trusted on. When the
 * lookup fails the page falls back to generic copy rather than guessing.
 *
 * Rendered dynamically for now. Static generation across the ~38,000-scheme
 * universe waits until AMFI ingestion has run against production; generating
 * from an empty table would ship a sitemap of nothing.
 */

type Params = { scheme: string };

const API_ORIGIN = process.env.BACKEND_URL || "https://api-morning-silence-6501.fly.dev";

async function lookupScheme(slug: string): Promise<{ name: string; code: string } | null> {
  try {
    const response = await fetch(`${API_ORIGIN}/public/pfic/scheme/${encodeURIComponent(slug)}`, {
      next: { revalidate: 86400 },
    });
    if (!response.ok) return null;
    const body = await response.json();
    const name = body?.scheme?.scheme_name;
    const code = body?.scheme?.scheme_code;
    return name ? { name, code } : null;
  } catch {
    return null;
  }
}

export async function generateMetadata({
  params,
}: {
  params: Promise<Params>;
}): Promise<Metadata> {
  const { scheme } = await params;
  const found = await lookupScheme(scheme);

  if (!found) {
    return {
      title: "PFIC tax cost for Indian mutual funds",
      description:
        "Estimate what the US PFIC excess-distribution rules cost you on Indian mutual funds, with the full year-by-year derivation.",
      alternates: { canonical: `/tools/pfic/${scheme}` },
    };
  }

  return {
    title: `${found.name} — PFIC tax cost for US residents`,
    description: `${found.name} is a PFIC for US tax purposes. Estimate what the excess-distribution rules cost you on a sale, with the full year-by-year derivation.`,
    alternates: { canonical: `/tools/pfic/${scheme}` },
    openGraph: {
      title: `${found.name} — PFIC tax cost for US residents`,
      description:
        "US residents holding this fund are taxed under the excess-distribution regime. See what it costs, year by year.",
      type: "article",
    },
  };
}

export default async function SchemePficPage({ params }: { params: Promise<Params> }) {
  const { scheme } = await params;
  const found = await lookupScheme(scheme);
  return <PficCalculator schemeName={found?.name} schemeCode={found?.code} />;
}
