import type { Metadata } from "next";

// The page itself is a Client Component (live calibration data), so it can't
// export metadata. This server-side segment layout gives /methodology its own
// title + self-referential canonical (was inheriting the homepage's).
export const metadata: Metadata = {
  title: { absolute: "Dawo Methodology — How a Read Is Made" },
  description:
    "How Dawo builds a read: the drivers a company states, every figure a print from a filing or release, the engine's arithmetic you can open, a reviewed structure, and your own recorded calls kept and scored.",
  alternates: { canonical: "/methodology" },
  openGraph: {
    title: "Dawo Methodology — How a Read Is Made",
    description:
      "Every number a print, no model-written figures, reviewed structures, and your own calls kept and scored.",
    type: "website",
    url: "/methodology",
  },
  twitter: {
    card: "summary_large_image",
    title: "Dawo Methodology — How a Read Is Made",
    description:
      "Every number a print, no model-written figures, reviewed structures, and your own calls kept and scored.",
  },
};

export default function TrackRecordLayout({ children }: { children: React.ReactNode }) {
  return children;
}
