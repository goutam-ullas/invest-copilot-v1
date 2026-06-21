import type { Metadata } from "next";

export const metadata: Metadata = {
  title: { default: "Blog — Dawo", template: "%s — Dawo Blog" },
  description:
    "Valuation decompositions, research methodology, and market analysis from Dawo.",
  alternates: {
    canonical: "/blog",
    types: { "application/rss+xml": "/blog/rss.xml" },
  },
  openGraph: {
    title: "Blog — Dawo",
    description: "Valuation decompositions, research methodology, and market analysis.",
    type: "website",
    url: "/blog",
  },
};

export default function BlogLayout({ children }: { children: React.ReactNode }) {
  return children;
}
