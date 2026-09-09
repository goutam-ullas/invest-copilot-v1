// apps/web/src/app/layout.tsx
import "./globals.css";
import { Schibsted_Grotesk, Source_Sans_3 } from "next/font/google";
import type { Metadata, Viewport } from "next";
import { ConsentProvider } from "@/providers/ConsentProvider";
import { PostHogProvider } from "@/providers/PostHogProvider";

// Type (2026-09-09): Schibsted Grotesk for display and the wordmark, a
// newsroom grotesk with an editorial voice that is rare in product UI;
// Source Sans 3 for everything read at small size — tables, the read, Today —
// with true tabular figures, so numerals stay in the text face rather than a
// mono cut. The variable names below are what globals.css binds to.
const sourceSans = Source_Sans_3({
  subsets: ["latin"],
  display: "swap",
  variable: "--font-text",
});

const schibsted = Schibsted_Grotesk({
  subsets: ["latin"],
  display: "swap",
  variable: "--font-display",
});

// Build-time redesign flag. The Editorial-Terminal / area-nav redesign is now
// LIVE by default (2026-06-25) — set NEXT_PUBLIC_REDESIGN=0 to ship the legacy
// surface. The bootstrap script also honours a per-browser localStorage
// override: dawo_redesign="1" forces it on, "0" forces it off (lets us compare
// the legacy view without a redeploy).
const REDESIGN_ON = process.env.NEXT_PUBLIC_REDESIGN !== "0";

const SITE_URL = "https://www.dawo.ai";
const DESCRIPTION = "Know what you actually own \u2014 unvested shares and fund overlap included \u2014 decide what your portfolio should be, and see what the move would cost in tax. Plus a two-sided read on any stock you hold or are considering, with every number traced to a dated source. Research, not advice.";

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: { default: "Dawo - Investment Research & Portfolio Strategy", template: "%s - Dawo" },
  description: DESCRIPTION,
  robots: { index: true, follow: true },
  // NOTE: no global canonical here — a root default leaks to every child route
  // (it was making /research/*, /track-record, /pricing all canonical to "/").
  // Each page sets its own self-referential canonical; the homepage sets "/" in page.tsx.
  openGraph: {
    title: "Dawo - Investment Research & Portfolio Strategy",
    description: DESCRIPTION,
    type: "website",
    siteName: "Dawo",
    url: SITE_URL,
    // No `images` here on purpose: opengraph-image.tsx is a Next file
    // convention and overrides anything set in metadata, so a second entry
    // here is dead config that only drifts out of sync.
  },
  twitter: {
    card: "summary_large_image",
    title: "Dawo - Investment Research & Portfolio Strategy",
    description: DESCRIPTION,
    // See the openGraph note above — twitter-image.tsx supplies this.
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
    <html lang="en" className={`${sourceSans.variable} ${schibsted.variable}`} data-rd={REDESIGN_ON ? "1" : undefined} suppressHydrationWarning>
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
                "Investment research and portfolio strategy with a verifiable evidence trail",
            }),
          }}
        />
      </body>
    </html>
  );
}
