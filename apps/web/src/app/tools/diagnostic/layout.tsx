import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Cross-border diagnostic",
  description:
    "See your Indian and local holdings together — currency exposure, concentration, annual cost, and the reporting obligations a position of this shape triggers.",
  alternates: { canonical: "/tools/diagnostic" },
};

export default function DiagnosticLayout({ children }: { children: React.ReactNode }) {
  return children;
}
