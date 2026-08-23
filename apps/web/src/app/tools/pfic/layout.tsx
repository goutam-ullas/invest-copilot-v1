import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "PFIC Cost Calculator for Indian Mutual Funds",
  description:
    "Estimate what the US PFIC excess-distribution rules cost you on Indian mutual funds. Enter your purchase dates and see the year-by-year derivation — deferred tax, interest charge, and the share of your gain consumed.",
  alternates: { canonical: "/tools/pfic" },
  openGraph: {
    title: "PFIC Cost Calculator for Indian Mutual Funds",
    description:
      "US residents holding Indian mutual funds are taxed under the PFIC excess-distribution regime. See what it costs, year by year.",
    type: "website",
  },
};

export default function PficToolLayout({ children }: { children: React.ReactNode }) {
  return children;
}
