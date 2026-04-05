"use client";

import { Suspense } from "react";
import { AuthProvider, useAuth } from "@/providers/AuthProvider";
import { ChatProvider } from "@/providers/ChatProvider";
import { PostHogProvider } from "@/providers/PostHogProvider";
import { AppLayout } from "@/components/layout/AppLayout";
import { LandingPage } from "@/components/landing/LandingPage";

function LoadingScreen() {
  return (
    <div style={{
      display: "flex",
      alignItems: "center",
      justifyContent: "center",
      height: "100vh",
      background: "var(--bg)",
      color: "var(--muted)",
      fontSize: "0.95rem",
    }}>
      Loading...
    </div>
  );
}

function AuthGate() {
  const { ready, email, isDemoSession } = useAuth();

  if (!ready) return <LoadingScreen />;
  if (!email && !isDemoSession) return <LandingPage />;

  return (
    <ChatProvider>
      <AppLayout />
    </ChatProvider>
  );
}

export default function Home() {
  return (
    <PostHogProvider>
      <Suspense fallback={<LoadingScreen />}>
        <AuthProvider skipRedirect>
          <AuthGate />
        </AuthProvider>
      </Suspense>
    </PostHogProvider>
  );
}
