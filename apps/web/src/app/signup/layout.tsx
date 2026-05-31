import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Create account",
  description: "Create your free Dawo account — evidence-trailed equity research and portfolio analysis.",
  alternates: { canonical: "/signup" },
};

export default function SignupLayout({ children }: { children: React.ReactNode }) {
  return children;
}
