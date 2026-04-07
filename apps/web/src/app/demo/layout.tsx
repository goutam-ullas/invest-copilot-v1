import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Demo",
  description: "Try Dawo with a sample portfolio — no signup required. See AI-powered stock research and portfolio analysis in action.",
  alternates: { canonical: "/demo" },
};

export default function DemoLayout({ children }: { children: React.ReactNode }) {
  return children;
}
