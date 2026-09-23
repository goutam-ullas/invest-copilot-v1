import type { MetadataRoute } from "next";
import { PRODUCT_CONTRACT, SITE_TITLE } from "@/lib/productContract";

const ICON_VERSION = "20260923-transparent";

// Web app manifest — PWA installability + Lighthouse best-practices.
// Next auto-wires <link rel="manifest"> into the document head.
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: SITE_TITLE,
    short_name: "Dawo",
    description: PRODUCT_CONTRACT.manifestDescription,
    start_url: "/",
    display: "standalone",
    background_color: "#0a0b0d",
    theme_color: "#1A8FD4",
    icons: [
      { src: `/favicon-32.png?v=${ICON_VERSION}`, sizes: "32x32", type: "image/png" },
      { src: `/apple-touch-icon.png?v=${ICON_VERSION}`, sizes: "180x180", type: "image/png" },
      { src: `/icon-192.png?v=${ICON_VERSION}`, sizes: "192x192", type: "image/png" },
      { src: `/icon-512.png?v=${ICON_VERSION}`, sizes: "512x512", type: "image/png" },
    ],
  };
}
