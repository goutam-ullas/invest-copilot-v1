// apps/web/src/app/layout.tsx
import "./globals.css";

export const metadata = {
  title: "Dawo",
  description: "See what your portfolio actually needs. Dawo analyzes every holding, finds hidden risks, and shows you what to consider — with clear reasoning and tradeoffs.",
  openGraph: {
    title: "Dawo — See what your portfolio actually needs",
    description: "Portfolio intelligence for self-directed investors. Import your holdings, get a diagnosis, see what to consider.",
    type: "website",
  },
  twitter: {
    card: "summary_large_image",
    title: "Dawo — See what your portfolio actually needs",
    description: "Portfolio intelligence for self-directed investors. Import your holdings, get a diagnosis, see what to consider.",
  },
};

export const viewport = {
  width: "device-width",
  initialScale: 1,
  maximumScale: 1,
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
