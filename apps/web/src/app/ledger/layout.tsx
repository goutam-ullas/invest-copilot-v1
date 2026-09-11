import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "The Ledger",
  description: "Every view Dawo's engine has published, sealed and timestamped before its outcome, scored at 3, 6 and 12 months with the misses beside the hits.",
  alternates: { canonical: "/ledger" },
};

export default function LedgerLayout({ children }: { children: React.ReactNode }) {
  return children;
}
