"use client";

import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { snaptradeCallback } from "@/lib/client";

function SnapTradeCallbackInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [status, setStatus] = useState<"loading" | "success" | "error">("loading");
  const [message, setMessage] = useState("");

  useEffect(() => {
    const authorizationId = searchParams.get("authorizationId");
    const error = searchParams.get("error");
    const statusParam = searchParams.get("status");

    // Did the user start the flow from /onboarding step 2? We persisted that
    // intent in sessionStorage right before calling snaptradeConnectUrl so we
    // can route back to the right place even though SnapTrade only honors a
    // single fixed redirect URI.
    let returnTarget = "/";
    let returnLabel = "back to the app";
    try {
      const stored = sessionStorage.getItem("dawo_snap_return");
      if (stored === "onboarding-step-2") {
        returnTarget = "/onboarding?step=2";
        returnLabel = "back to onboarding";
      }
      sessionStorage.removeItem("dawo_snap_return");
    } catch {}

    // User cancelled or closed the portal — friendly message + bounce back
    if (!authorizationId && !error) {
      if (returnTarget !== "/") {
        setStatus("error");
        setMessage("Looks like the broker connect didn't finish — try CSV instead?");
        setTimeout(() => router.replace(returnTarget), 1800);
        return;
      }
      router.replace(returnTarget);
      return;
    }

    if (error || statusParam === "error") {
      setStatus("error");
      setMessage(`Brokerage authorization failed: ${error || "Unknown error"}`);
      return;
    }

    snaptradeCallback(authorizationId!)
      .then((res) => {
        setStatus("success");
        setMessage(`Successfully connected ${res.connections_created} account${res.connections_created !== 1 ? "s" : ""}. Heading ${returnLabel}…`);
        setTimeout(() => router.push(returnTarget), 1500);
      })
      .catch((err) => {
        setStatus("error");
        setMessage(err?.message || "Failed to connect brokerage account.");
      });
  }, [searchParams, router]);

  return (
    <div className="schwabCallbackPage">
      {status === "loading" && (
        <>
          <div className="schwabCallbackSpinner" />
          <p>Connecting your brokerage account…</p>
        </>
      )}
      {status === "success" && (
        <>
          <div className="schwabCallbackIcon schwabCallbackIcon--success">&#10003;</div>
          <p>{message}</p>
          <p className="schwabCallbackSub">Redirecting you back…</p>
        </>
      )}
      {status === "error" && (
        <>
          <div className="schwabCallbackIcon schwabCallbackIcon--error">&#10005;</div>
          <p>{message}</p>
          <button onClick={() => router.push("/")} className="schwabCallbackBtn">
            Return to app
          </button>
        </>
      )}
    </div>
  );
}

export default function SnapTradeCallbackPage() {
  return (
    <Suspense fallback={<div className="schwabCallbackPage"><div className="schwabCallbackSpinner" /><p>Loading…</p></div>}>
      <SnapTradeCallbackInner />
    </Suspense>
  );
}
