// apps/web/src/app/layout.tsx
import "./globals.css";
import { Inter } from "next/font/google";
import type { Metadata, Viewport } from "next";
import { ConsentProvider } from "@/providers/ConsentProvider";

const inter = Inter({
  subsets: ["latin"],
  display: "swap",
  variable: "--font-inter",
});

const SITE_URL = "https://www.dawo.ai";
const DESCRIPTION = "Institutional-grade equity research with an evidence trail \u2014 valuation, forensic, and scenario analysis on any stock and across your portfolio. SEC filings, sell-side consensus, earnings-call signals, and forensic checks on every research view. Scenario-anchored, not predictions. Research that shows its work.";

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: { default: "Dawo - Equity Research & Portfolio Analysis", template: "%s - Dawo" },
  description: DESCRIPTION,
  robots: { index: true, follow: true },
  alternates: { canonical: "/" },
  openGraph: {
    title: "Dawo - Equity Research & Portfolio Analysis",
    description: DESCRIPTION,
    type: "website",
    siteName: "Dawo",
    url: SITE_URL,
  },
  twitter: {
    card: "summary_large_image",
    title: "Dawo - Equity Research & Portfolio Analysis",
    description: DESCRIPTION,
  },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  maximumScale: 1,
  viewportFit: "cover",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={inter.variable} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: `(function(){var t=localStorage.getItem("dawo_theme");if(t==="light"||t==="dark")document.documentElement.dataset.theme=t;})();` }} />
      </head>
      <body>
        <ConsentProvider>{children}</ConsentProvider>
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{
            __html: JSON.stringify({
              "@context": "https://schema.org",
              "@type": "SoftwareApplication",
              name: "Dawo",
              applicationCategory: "FinanceApplication",
              operatingSystem: "Web",
              offers: {
                "@type": "Offer",
                price: "0",
                priceCurrency: "USD",
              },
              description:
                "Institutional-grade equity research and portfolio analysis with a verifiable evidence trail",
            }),
          }}
        />
      </body>
    </html>
  );
}
