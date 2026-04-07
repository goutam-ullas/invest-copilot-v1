import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Benchmarks",
  description: "73 published benchmarks validating Dawo's analysis against Wall Street consensus. Transparent accuracy metrics for forensic, valuation, and technical signals.",
  alternates: { canonical: "/benchmarks" },
};

export default function BenchmarksLayout({ children }: { children: React.ReactNode }) {
  return children;
}
