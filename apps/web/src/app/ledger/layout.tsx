import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "The Ledger",
  description: "Every read Dawo has given, per driver: what the price needed, sealed on the day, and what the company printed next.",
  alternates: { canonical: "/ledger" },
};

export default function LedgerLayout({ children }: { children: React.ReactNode }) {
  return children;
}
