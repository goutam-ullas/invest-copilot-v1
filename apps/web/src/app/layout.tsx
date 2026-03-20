// apps/web/src/app/layout.tsx
import "./globals.css";

export const metadata = {
  title: "Onyx",
  description: "Sharper investment decisions, powered by AI and grounded in data. Deep equity research on 2,000+ stocks.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
