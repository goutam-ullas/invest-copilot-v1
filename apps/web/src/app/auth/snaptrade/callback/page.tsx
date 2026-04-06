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

    // User cancelled or closed the portal — silently redirect home
    if (!authorizationId && !error) {
      router.replace("/");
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
        setMessage(`Successfully connected ${res.connections_created} account${res.connections_created !== 1 ? "s" : ""}.`);
        setTimeout(() => router.push("/"), 2000);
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
