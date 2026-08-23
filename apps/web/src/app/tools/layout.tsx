import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Tools",
  description:
    "Free tools for Indian-origin investors abroad: a PFIC cost calculator, a cross-border diagnostic, and a backtesting workbench built to make overfitting harder.",
  alternates: { canonical: "/tools" },
};

export default function ToolsLayout({ children }: { children: React.ReactNode }) {
  return children;
}
