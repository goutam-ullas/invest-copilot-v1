import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Glossary",
  description:
    "Plain-English definitions for every financial term used in Dawo — valuation multiples, quality scores, forensic checks, portfolio risk, performance metrics, and more.",
  alternates: { canonical: "/glossary" },
};

export default function GlossaryLayout({ children }: { children: React.ReactNode }) {
  return children;
}
