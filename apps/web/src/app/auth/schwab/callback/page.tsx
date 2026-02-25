"use client";

import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { schwabCallback } from "@/lib/client";

function SchwabCallbackInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [status, setStatus] = useState<"loading" | "success" | "error">("loading");
  const [message, setMessage] = useState("");

  useEffect(() => {
    const code = searchParams.get("code");
    const state = searchParams.get("state");
    const error = searchParams.get("error");

    if (error) {
      setStatus("error");
      setMessage(`Schwab authorization failed: ${error}`);
      return;
    }

    if (!code || !state) {
      setStatus("error");
      setMessage("Missing code or state parameter from Schwab.");
      return;
    }

    schwabCallback(code, state)
      .then((res) => {
        setStatus("success");
        setMessage(`Successfully connected ${res.connections_created} Schwab account${res.connections_created !== 1 ? "s" : ""}.`);
        setTimeout(() => router.push("/"), 2000);
      })
      .catch((err) => {
        setStatus("error");
        setMessage(err?.message || "Failed to connect Schwab account.");
      });
  }, [searchParams, router]);

  return (
    <div className="schwabCallbackPage">
      {status === "loading" && (
        <>
          <div className="schwabCallbackSpinner" />
          <p>Connecting your Schwab account…</p>
        </>
      )}
      {status === "success" && (
        <>
          <div className="schwabCallbackIcon schwabCallbackIcon--success">✓</div>
          <p>{message}</p>
          <p className="schwabCallbackSub">Redirecting you back…</p>
        </>
      )}
      {status === "error" && (
        <>
          <div className="schwabCallbackIcon schwabCallbackIcon--error">✕</div>
          <p>{message}</p>
          <button onClick={() => router.push("/")} className="schwabCallbackBtn">
            Return to app
          </button>
        </>
      )}
    </div>
  );
}

export default function SchwabCallbackPage() {
  return (
    <Suspense fallback={<div className="schwabCallbackPage"><div className="schwabCallbackSpinner" /><p>Loading…</p></div>}>
      <SchwabCallbackInner />
    </Suspense>
  );
}
