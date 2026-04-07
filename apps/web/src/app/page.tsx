import { LandingPage } from "@/components/landing/LandingPage";
import AuthenticatedAppLoader from "@/components/AuthenticatedAppLoader";

export default function Home() {
  return (
    <>
      {/* SSR: Landing page renders immediately in the HTML — instant FCP */}
      <LandingPage />
      {/* Client: Auth check runs after hydration; overlays app if logged in */}
      <AuthenticatedAppLoader />
    </>
  );
}
