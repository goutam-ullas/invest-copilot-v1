// apps/web/src/app/layout.tsx
import "./globals.css";

export const metadata = {
  title: "Dawo",
  description: "AI-powered portfolio intelligence. Deep research on every holding, concentration alerts, and clear next steps — from Dawo, your AI analyst.",
  icons: {
    icon: "/favicon.svg",
  },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
