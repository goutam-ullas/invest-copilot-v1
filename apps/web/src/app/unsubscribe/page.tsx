"use client";

/**
 * Pre-beta legal review B2 — public unsubscribe landing page.
 *
 * Reads the ?u=<token> param from the email link, calls the backend
 * /unsubscribe endpoint, and renders the result. Branded version of
 * what the backend would otherwise serve as raw HTML.
 */

import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";

function UnsubscribeInner() {
  const params = useSearchParams();
  const token = params.get("u");
  const [status, setStatus] = useState<"loading" | "success" | "already" | "error">("loading");
  const [message, setMessage] = useState("");

  useEffect(() => {
    if (!token) {
      setStatus("error");
      setMessage("This unsubscribe link is missing its token. Reply to any Dawo email with the word 'unsubscribe' and we'll handle it manually.");
      return;
    }

    const apiBase = process.env.NEXT_PUBLIC_API_URL || "https://api-morning-silence-6501.fly.dev";
    fetch(`${apiBase}/unsubscribe`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token }),
    })
      .then((res) => {
        if (res.ok) {
          setStatus("success");
          setMessage("You're unsubscribed. You'll still receive critical security and billing notifications, but no further marketing or onboarding emails.");
        } else if (res.status === 400) {
          setStatus("error");
          setMessage("This link can't be verified. It may have been corrupted in transit. Reply to any Dawo email with 'unsubscribe' and we'll handle it manually.");
        } else {
          setStatus("error");
          setMessage("Something went wrong. Reply to any Dawo email with 'unsubscribe' and we'll handle it manually.");
        }
      })
      .catch(() => {
        setStatus("error");
        setMessage("Couldn't reach the server. Try again in a minute, or reply to any Dawo email with 'unsubscribe'.");
      });
  }, [token]);

  return (
    <div style={{
      minHeight: "100vh",
      display: "flex",
      alignItems: "center",
      justifyContent: "center",
      padding: 24,
    }}>
      <div style={{
        maxWidth: 460,
        padding: 32,
        background: "var(--surface)",
        border: "1px solid var(--border)",
        borderRadius: 10,
        textAlign: "center",
      }}>
        <h1 style={{ fontSize: "1.2rem", margin: "0 0 14px" }}>
          {status === "loading" && "Processing…"}
          {status === "success" && "You're unsubscribed"}
          {status === "already" && "Already unsubscribed"}
          {status === "error" && "Couldn't unsubscribe"}
        </h1>
        <p style={{ color: "var(--muted)", margin: "0 0 16px", lineHeight: 1.5 }}>
          {message || "Hold on…"}
        </p>
        {status !== "loading" && (
          <p style={{ color: "var(--muted)", fontSize: "0.85rem", margin: 0 }}>
            Changed your mind? Sign in and toggle email back on from{" "}
            <a href="/settings" style={{ color: "var(--accent)" }}>Settings</a>.
          </p>
        )}
      </div>
    </div>
  );
}

export default function UnsubscribePage() {
  return (
    <Suspense fallback={<div style={{ minHeight: "100vh" }} />}>
      <UnsubscribeInner />
    </Suspense>
  );
}
