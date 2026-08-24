"use client";

import { useEffect, useRef } from "react";
import { AuthProvider, useAuth } from "@/providers/AuthProvider";
import { useRouter } from "next/navigation";

/**
 * /demo route — starts a demo session and redirects to the app.
 * This exists so "Try demo" can be a real <a href="/demo"> link
 * that works with right-click → open in new tab and no-JS fallback.
 */
function DemoLoader() {
  const { startDemoSession } = useAuth();
  const router = useRouter();
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;

    startDemoSession().then((ok) => {
      if (ok) {
        // Land on the transition flow. The demo exists to show the product,
        // and the product is that flow — arriving anywhere else means the
        // first thing a new person sees is the surface this fork was created
        // to stop being the front door. It is a view inside the shell now, so
        // this is a hash rather than a route of its own.
        router.replace("/#strategy");
      } else {
        router.replace("/login");
      }
    });
  }, [startDemoSession, router]);

  return (
    <div style={{
      background: "var(--bg, #0e1117)",
      minHeight: "100vh",
      display: "flex",
      alignItems: "center",
      justifyContent: "center",
      color: "var(--fg, #e2e8f0)",
      fontFamily: "system-ui, -apple-system, sans-serif",
    }}>
      <div style={{ textAlign: "center" }}>
        <div style={{ fontWeight: 700, fontSize: "1.2rem", color: "#1A8FD4", marginBottom: 12 }}>Dawo</div>
        <div style={{ color: "var(--muted, #8899a6)", fontSize: "0.95rem" }}>Loading demo portfolio…</div>
      </div>
    </div>
  );
}

export default function DemoPage() {
  return (
    <AuthProvider skipRedirect>
      <DemoLoader />
    </AuthProvider>
  );
}
