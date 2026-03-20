"use client";

import { Suspense } from "react";
import { AuthProvider, useAuth } from "@/providers/AuthProvider";
import { ChatProvider } from "@/providers/ChatProvider";
import { AppShell } from "@/components/layout/AppShell";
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
  const { ready, email } = useAuth();

  if (!ready) return <LoadingScreen />;
  if (!email) return <LandingPage />;

  return (
    <ChatProvider>
      <AppShell />
    </ChatProvider>
  );
}

export default function Home() {
  return (
    <Suspense fallback={<LoadingScreen />}>
      <AuthProvider skipRedirect>
        <AuthGate />
      </AuthProvider>
    </Suspense>
  );
}
