import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "The Ledger",
  description: "Every Dawo read, sealed on the day: what the price needed, what the company printed next, and whether the stock moved as if that driver mattered.",
  alternates: { canonical: "/ledger" },
};

export default function LedgerLayout({ children }: { children: React.ReactNode }) {
  return children;
}
