// apps/web/src/app/layout.tsx
import "./globals.css";
import { Inter } from "next/font/google";

const inter = Inter({
  subsets: ["latin"],
  display: "swap",
  variable: "--font-inter",
});

export const metadata = {
  title: "Dawo — AI Portfolio Intelligence",
  description: "Free AI-powered stock research and portfolio analysis. Get institutional-grade signals, forensic checks, and actionable insights for your investments.",
  openGraph: {
    title: "Dawo — AI Portfolio Intelligence",
    description: "Free AI-powered stock research and portfolio analysis. Get institutional-grade signals, forensic checks, and actionable insights for your investments.",
    type: "website",
  },
  twitter: {
    card: "summary_large_image",
    title: "Dawo — AI Portfolio Intelligence",
    description: "Free AI-powered stock research and portfolio analysis. Get institutional-grade signals, forensic checks, and actionable insights for your investments.",
  },
};

export const viewport = {
  width: "device-width",
  initialScale: 1,
  maximumScale: 1,
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={inter.variable}>
      <body>
        {children}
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
                "AI-powered portfolio intelligence platform",
            }),
          }}
        />
      </body>
    </html>
  );
}
