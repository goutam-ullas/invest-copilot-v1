import { LandingPage } from "@/components/landing/LandingPage";
import { AuthenticatedApp } from "@/components/AuthenticatedApp";

export default function Home() {
  return (
    <>
      {/* SSR: Landing page renders immediately in the HTML — instant FCP */}
      <LandingPage />
      {/* Client: Auth check runs after hydration; overlays app if logged in */}
      <AuthenticatedApp />
    </>
  );
}
