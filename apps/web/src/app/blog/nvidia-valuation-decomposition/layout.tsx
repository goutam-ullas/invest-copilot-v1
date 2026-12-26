import type { Metadata } from "next";

export const metadata: Metadata = {
  title: { absolute: "Nvidia at $5 Trillion: A Valuation Decomposition — Dawo Blog" },
  description:
    "A reverse-DCF and scenario-weighted look at Nvidia at $208, where consensus is right, where it's understating the tails, and what would change the view.",
  alternates: { canonical: "/blog/nvidia-valuation-decomposition" },
  openGraph: {
    title: "Nvidia at $5 Trillion: A Valuation Decomposition",
    description:
      "A reverse-DCF and scenario-weighted look at Nvidia at $208, where consensus is right, where it's understating the tails, and what would change the view.",
    type: "article",
    url: "https://www.dawo.ai/blog/nvidia-valuation-decomposition",
    publishedTime: "2026-06-15T00:00:00Z",
    authors: ["Project Owner Mahapatra"],
    images: [{ url: "https://www.dawo.ai/blog/nvda/scenario-distribution.png", width: 1440, height: 800, alt: "Scenario-weighted price distribution: Bear $176, Base $290, Bull $429" }],
  },
  twitter: {
    card: "summary_large_image",
    title: "Nvidia at $5 Trillion: A Valuation Decomposition",
    description:
      "A reverse-DCF and scenario-weighted look at Nvidia at $208 - where consensus is right and where it's understating the tails.",
    images: ["https://www.dawo.ai/blog/nvda/scenario-distribution.png"],
  },
};

export default function NvdaPostLayout({ children }: { children: React.ReactNode }) {
  return children;
}
