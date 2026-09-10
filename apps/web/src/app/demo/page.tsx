"use client";

import { useEffect, useRef } from "react";
import { AuthProvider, useAuth } from "@/providers/AuthProvider";
import { useRouter } from "next/navigation";

/**
 * /demo route — starts a demo session and redirects to the app.
 * This exists so "Try demo" can be a real <a href="/demo"> link
 * that works with right-click → open in new tab and no-JS fallback.
 */
/** The demo portfolio is seeded and fixed; its largest position is NVDA. */
const DEMO_LANDING_SYMBOL = "NVDA";

function DemoLoader() {
  const { startDemoSession } = useAuth();
  const router = useRouter();
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;

    startDemoSession().then((ok) => {
      if (ok) {
        // Land on the read for the demo portfolio's largest position
        // (2026-09-10). The landing page shows that name's driver table and
        // says "see it live"; arriving anywhere else breaks the sentence.
        // The Plan tab it used to land on carries open defects (register
        // 34-38) and is not what the page promised. The flag tells the
        // onboarding flow the visitor is already on the read, so it skips
        // its "biggest open question" modal and waits for the capture.
        try { sessionStorage.setItem("dawo_demo_landed_on_read", "1"); } catch { /* ignore */ }
        router.replace(`/#symbol/${DEMO_LANDING_SYMBOL}`);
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
