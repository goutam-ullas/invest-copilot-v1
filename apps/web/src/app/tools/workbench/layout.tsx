import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Backtest workbench",
  description:
    "Test a portfolio allocation with the out-of-sample half held back and the significance bar tightening every time you try another variant of the same idea.",
  alternates: { canonical: "/tools/workbench" },
};

export default function WorkbenchLayout({ children }: { children: React.ReactNode }) {
  return children;
}
