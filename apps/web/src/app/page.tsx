import type { Metadata } from "next";
import { LandingPage } from "@/components/landing/LandingPage";
import AuthenticatedAppLoader from "@/components/AuthenticatedAppLoader";

// Self-canonical for the homepage (the global default was removed from layout.tsx).
export const metadata: Metadata = { alternates: { canonical: "/" } };

export default function Home() {
  return (
    <>
      {/* SSR: Landing page renders immediately in the HTML — instant FCP */}
      <div id="dawo-public-landing-root">
        <LandingPage />
      </div>
      {/* Client: Auth check runs after hydration; overlays app if logged in */}
      <AuthenticatedAppLoader />
    </>
  );
}
