import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Connect Dawo to Claude or ChatGPT",
  description: "Use Dawo from Claude or ChatGPT: the read on any name you hold, what a change would cost, the watches, the public ledger, and the view you record. Research, not advice.",
  alternates: { canonical: "/connect" },
};

export default function ConnectLayout({ children }: { children: React.ReactNode }) {
  return children;
}
