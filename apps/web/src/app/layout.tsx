// apps/web/src/app/layout.tsx
import "./globals.css";
import { Inter, Space_Grotesk } from "next/font/google";
import type { Metadata, Viewport } from "next";
import { ConsentProvider } from "@/providers/ConsentProvider";
import { PostHogProvider } from "@/providers/PostHogProvider";

const inter = Inter({
  subsets: ["latin"],
  display: "swap",
  variable: "--font-inter",
});

// Redesign display/UI face ("Editorial Terminal", 2026-06-23). Loaded always
// (cheap); only APPLIED by redesign components via --font-grotesk + .rd-* under
// [data-rd="1"]. Legacy screens keep Inter.
const spaceGrotesk = Space_Grotesk({
  subsets: ["latin"],
  display: "swap",
  weight: ["400", "500", "600", "700"],
  variable: "--font-grotesk",
});

// Build-time redesign flag. The Editorial-Terminal / area-nav redesign is now
// LIVE by default (2026-06-25) — set NEXT_PUBLIC_REDESIGN=0 to ship the legacy
// surface. The bootstrap script also honours a per-browser localStorage
// override: dawo_redesign="1" forces it on, "0" forces it off (lets us compare
// the legacy view without a redeploy).
const REDESIGN_ON = process.env.NEXT_PUBLIC_REDESIGN !== "0";

const SITE_URL = "https://www.dawo.ai";
const DESCRIPTION = "Institutional-grade equity research with an evidence trail \u2014 valuation, forensic, and scenario analysis on any stock and across your portfolio. SEC filings, sell-side consensus, earnings-call signals, and forensic checks on every research view. Scenario-anchored, not predictions. Take charge of your investments with institutional-grade research.";

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: { default: "Dawo - Equity Research & Portfolio Analysis", template: "%s - Dawo" },
  description: DESCRIPTION,
  robots: { index: true, follow: true },
  // NOTE: no global canonical here — a root default leaks to every child route
  // (it was making /research/*, /track-record, /pricing all canonical to "/").
  // Each page sets its own self-referential canonical; the homepage sets "/" in page.tsx.
  openGraph: {
    title: "Dawo - Equity Research & Portfolio Analysis",
    description: DESCRIPTION,
    type: "website",
    siteName: "Dawo",
    url: SITE_URL,
    images: [{ url: `${SITE_URL}/og-image.png`, width: 2400, height: 1260, alt: "Dawo — institutional-grade investment research, through conversation" }],
  },
  twitter: {
    card: "summary_large_image",
    title: "Dawo - Equity Research & Portfolio Analysis",
    description: DESCRIPTION,
    images: [`${SITE_URL}/og-image.png`],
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
    <html lang="en" className={`${inter.variable} ${spaceGrotesk.variable}`} data-rd={REDESIGN_ON ? "1" : undefined} suppressHydrationWarning>
      <head>
        {/* Theme bootstrap (runs before paint, no flash):
            - explicit pref (dark/light/system) is honored everywhere
            - no pref + logged in  → follow the OS (app meets you where your OS is)
            - no pref + logged out → light (the marketing landing stays light) */}
        <script dangerouslySetInnerHTML={{ __html: `(function(){try{var t=localStorage.getItem("dawo_theme");var od=window.matchMedia&&window.matchMedia("(prefers-color-scheme: dark)").matches;var r;if(t==="dark"){r="dark";}else if(t==="light"){r="light";}else if(t==="system"){r=od?"dark":"light";}else{var li=false;try{if(localStorage.getItem("dawo_demo_token")){li=true;}else{for(var i=0;i<localStorage.length;i++){var k=localStorage.key(i);if(k&&k.indexOf("-auth-token")!==-1){li=true;break;}}}}catch(e){}if(!li&&document.cookie.indexOf("-auth-token")!==-1){li=true;}r=(li&&od)?"dark":"light";}document.documentElement.dataset.theme=r;var rdo=localStorage.getItem("dawo_redesign");if(rdo==="1"){document.documentElement.dataset.rd="1";}else if(rdo==="0"){delete document.documentElement.dataset.rd;}}catch(e){document.documentElement.dataset.theme="light";}})();` }} />
      </head>
      <body>
        {/* PostHog mounts at the ROOT (inside consent) so EVERY visitor is
            tracked — incl. anonymous landing-page traffic. It used to live only
            inside AuthenticatedApp, which mounts only when a session/demo token
            exists, so fresh anonymous visitors were never initialized (no
            metrics) and the anonymous→demo→signup funnel couldn't be stitched. */}
        <ConsentProvider><PostHogProvider>{children}</PostHogProvider></ConsentProvider>
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{
            __html: JSON.stringify({
              "@context": "https://schema.org",
              "@type": "SoftwareApplication",
              name: "Dawo",
              url: SITE_URL,
              applicationCategory: "FinanceApplication",
              operatingSystem: "Web",
              offers: [
                { "@type": "Offer", name: "Starter", price: "0", priceCurrency: "USD" },
                { "@type": "Offer", name: "Pro", price: "19", priceCurrency: "USD" },
              ],
              description:
                "Institutional-grade equity research and portfolio analysis with a verifiable evidence trail",
            }),
          }}
        />
      </body>
    </html>
  );
}
