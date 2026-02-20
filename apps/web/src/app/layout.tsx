// apps/web/src/app/layout.tsx
import "./globals.css";

export const metadata = {
  title: "Onyx",
  description: "AI investment analyst with explainable buy, hold, and sell ideas.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
