"use client";

import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { snaptradeCallback, snaptradeResolvePending } from "@/lib/client";

function SnapTradeCallbackInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [status, setStatus] = useState<"loading" | "success" | "pending" | "error">("loading");
  const [message, setMessage] = useState("");

  useEffect(() => {
    const authorizationId = searchParams.get("authorizationId");
    const error = searchParams.get("error");
    const statusParam = searchParams.get("status");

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

    if (error || statusParam === "error") {
      setStatus("error");
      setMessage(`Brokerage authorization failed: ${error || "Unknown error"}`);
      return;
    }

    if (authorizationId) {
      snaptradeCallback(authorizationId)
        .then((res) => {
          if (res.status === "pending" || res.connections_created === 0) {
            setStatus("pending");
            setMessage(
              "Your brokerage is still processing the connection — this can take up to 48 hours for some brokers (e.g. Interactive Brokers). " +
              "We'll automatically sync your holdings once it's ready. You can close this page."
            );
          } else {
            setStatus("success");
            setMessage(`Successfully connected ${res.connections_created} account${res.connections_created !== 1 ? "s" : ""}. Heading ${returnLabel}…`);
            setTimeout(() => router.push(returnTarget), 1500);
          }
        })
        .catch((err) => {
          setStatus("error");
          setMessage(err?.message || "Failed to connect brokerage account.");
        });
      return;
    }

    // No authorizationId — async brokerage (e.g. IBKR). Try to resolve
    // server-side by polling SnapTrade for accounts.
    snaptradeResolvePending()
      .then((res) => {
        if (res.status === "resolved" && res.connections_created > 0) {
          setStatus("success");
          setMessage(`Successfully connected ${res.connections_created} account${res.connections_created !== 1 ? "s" : ""}. Heading ${returnLabel}…`);
          setTimeout(() => router.push(returnTarget), 1500);
        } else {
          setStatus("pending");
          setMessage(
            "Your brokerage is still processing the connection — this can take up to 48 hours for some brokers (e.g. Interactive Brokers). " +
            "We'll automatically sync your holdings once it's ready. You can close this page."
          );
        }
      })
      .catch(() => {
        setStatus("pending");
        setMessage(
          "Your brokerage connection is being set up. Some brokers take up to 48 hours to complete. " +
          "We'll automatically sync your holdings once it's ready."
        );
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
      {status === "pending" && (
        <>
          <div className="schwabCallbackIcon schwabCallbackIcon--success" style={{ color: "#f59e0b" }}>&#9203;</div>
          <p>{message}</p>
          <button onClick={() => router.push("/")} className="schwabCallbackBtn">
            Return to app
          </button>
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
