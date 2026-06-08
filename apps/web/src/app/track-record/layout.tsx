import type { Metadata } from "next";

// The page itself is a Client Component (live calibration data), so it can't
// export metadata. This server-side segment layout gives /track-record its own
// title + self-referential canonical (was inheriting the homepage's).
export const metadata: Metadata = {
  title: { absolute: "Dawo Track Record — Research Accuracy, Hit Rate & Calibration" },
  description:
    "How accurate is Dawo's stock research? Directional hit rate, Information Coefficient, profit factor, and conviction calibration — measured against real market returns with pre-committed, published thresholds. We publish misses as loudly as wins.",
  alternates: { canonical: "/track-record" },
  openGraph: {
    title: "Dawo Track Record — Research Accuracy & Calibration",
    description:
      "Directional hit rate, IC, profit factor, and conviction calibration measured against real outcomes with published thresholds.",
    type: "website",
    url: "/track-record",
  },
  twitter: {
    card: "summary_large_image",
    title: "Dawo Track Record — Research Accuracy & Calibration",
    description:
      "Directional hit rate, IC, profit factor, and conviction calibration measured against real outcomes.",
  },
};

export default function TrackRecordLayout({ children }: { children: React.ReactNode }) {
  return children;
}
