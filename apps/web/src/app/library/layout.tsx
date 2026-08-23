import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Research library",
  description:
    "What a decade of pre-registered investment research actually established — including the record of everything tested and rejected.",
  alternates: { canonical: "/library" },
};

export default function LibraryLayout({ children }: { children: React.ReactNode }) {
  return children;
}
