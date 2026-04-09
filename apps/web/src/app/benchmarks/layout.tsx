import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Validation & Accuracy — Dawo",
  description: "Predictive accuracy, valuation quality, and 67+ computational benchmarks validating Dawo's analysis. Real forward returns, IC, hit rates, and academic-grade verification.",
  alternates: { canonical: "/benchmarks" },
};

export default function BenchmarksLayout({ children }: { children: React.ReactNode }) {
  return children;
}
