import type { Metadata } from "next";

// Phase 7.23n — page hidden from public. Not linked from landing / legal /
// sitemap. noindex so the route isn't crawled if someone types the URL
// directly. Page content is still reachable internally for ops; remove
// the page files entirely if/when the benchmark surface is retired.
export const metadata: Metadata = {
  title: "Validation & Accuracy",
  description: "Internal validation dashboard.",
  robots: { index: false, follow: false },
};

export default function BenchmarksLayout({ children }: { children: React.ReactNode }) {
  return children;
}
