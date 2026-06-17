import type { MetadataRoute } from "next";

// Web app manifest — PWA installability + Lighthouse best-practices.
// Next auto-wires <link rel="manifest"> into the document head.
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "Dawo — Equity Research & Portfolio Analysis",
    short_name: "Dawo",
    description:
      "Institutional-grade equity research with an evidence trail — on any stock and across your portfolio.",
    start_url: "/",
    display: "standalone",
    background_color: "#0a0b0d",
    theme_color: "#1A8FD4",
    icons: [
      { src: "/icon", sizes: "32x32", type: "image/png" },
      { src: "/apple-icon", sizes: "180x180", type: "image/png" },
      { src: "/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icon-512.png", sizes: "512x512", type: "image/png" },
    ],
  };
}
