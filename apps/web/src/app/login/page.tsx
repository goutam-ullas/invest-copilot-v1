"use client";
import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { supabase } from "@/lib/supabase";

async function withTimeout<T>(promise: Promise<T>, timeoutMs = 12000): Promise<T> {
  let timeoutId: ReturnType<typeof setTimeout> | null = null;
  const timeout = new Promise<never>((_, reject) => {
    timeoutId = setTimeout(() => reject(new Error("Request timed out. Check your network and try again.")), timeoutMs);
  });
  try {
    return await Promise.race([promise, timeout]);
  } finally {
    if (timeoutId) clearTimeout(timeoutId);
  }
}

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [pw, setPw] = useState("");
  const [msg, setMsg] = useState<string>("");
  const [busy, setBusy] = useState<null | "signin" | "signup" | "oauth-google" | "oauth-apple">(null);
  const emailRef = useRef<HTMLInputElement | null>(null);
  const pwRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    let mounted = true;
    supabase.auth.getSession().then(({ data }) => {
      if (!mounted) return;
      if (data.session) router.replace("/");
    }).catch(() => {
      // Ignore bootstrap errors on login screen.
    });
    return () => {
      mounted = false;
    };
  }, [router]);

  function readCredentials() {
    const nextEmail = String(emailRef.current?.value ?? email).trim();
    const nextPw = String(pwRef.current?.value ?? pw);
    if (nextEmail !== email) setEmail(nextEmail);
    if (nextPw !== pw) setPw(nextPw);
    return { nextEmail, nextPw };
  }

  async function signUp() {
    setMsg("");
    const { nextEmail, nextPw } = readCredentials();
    if (!nextEmail || !nextPw.trim()) {
      setMsg("Enter both email and password.");
      return;
    }
    setBusy("signup");
    try {
      setMsg("Creating account...");
      const { error } = await withTimeout(supabase.auth.signUp({ email: nextEmail, password: nextPw }), 15000);
      setMsg(error ? error.message : "Check your email to confirm sign-up (if enabled).");
    } catch (e: any) {
      setMsg(e?.message || "Sign-up failed. Try again.");
    } finally {
      setBusy(null);
    }
  }

  async function signIn() {
    setMsg("");
    const { nextEmail, nextPw } = readCredentials();
    if (!nextEmail || !nextPw.trim()) {
      setMsg("Enter both email and password.");
      return;
    }
    setBusy("signin");
    try {
      setMsg("Signing in...");
      const { data, error } = await withTimeout(
        supabase.auth.signInWithPassword({ email: nextEmail, password: nextPw }),
        15000,
      );
      if (error) {
        setMsg(error.message);
        return;
      }
      if (!data?.session) {
        setMsg("Sign-in completed, but no session was created. Please try again.");
        return;
      }
      setMsg("Signed in. Redirecting...");
      router.replace("/");
      router.refresh();
      window.setTimeout(() => {
        if (window.location.pathname === "/login") window.location.assign("/");
      }, 350);
    } catch (e: any) {
      setMsg(e?.message || "Sign-in failed. Try again.");
    } finally {
      setBusy(null);
    }
  }

  async function oauth(provider: "google" | "apple") {
    setMsg("");
    setBusy(provider === "google" ? "oauth-google" : "oauth-apple");
    try {
      const { error } = await withTimeout(supabase.auth.signInWithOAuth({ provider }), 15000);
      if (error) setMsg(error.message);
    } catch (e: any) {
      setMsg(e?.message || "OAuth sign-in failed. Try again.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div style={{ maxWidth: 420, margin: "40px auto", fontFamily: "system-ui" }}>
      <h1>Onyx</h1>
      <p>Sign in to your workspace</p>

      <input
        ref={emailRef}
        placeholder="Email"
        autoComplete="email"
        value={email}
        onChange={(e) => setEmail(e.target.value)}
        onInput={(e) => setEmail((e.target as HTMLInputElement).value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            void signIn();
          }
        }}
        style={{ width: "100%", padding: 10 }}
      />
      <input
        ref={pwRef}
        placeholder="Password"
        type="password"
        autoComplete="current-password"
        value={pw}
        onChange={(e) => setPw(e.target.value)}
        onInput={(e) => setPw((e.target as HTMLInputElement).value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            void signIn();
          }
        }}
        style={{ width: "100%", padding: 10, marginTop: 8 }}
      />

      <div style={{ display: "flex", gap: 8, marginTop: 12 }}>
        <button type="button" onClick={() => void signIn()} disabled={busy !== null}>
          {busy === "signin" ? "Signing In..." : "Sign In"}
        </button>
        <button type="button" onClick={() => void signUp()} disabled={busy !== null}>
          {busy === "signup" ? "Signing Up..." : "Sign Up"}
        </button>
      </div>

      <div style={{ marginTop: 16, display: "flex", gap: 8 }}>
        <button type="button" onClick={() => oauth("google")} disabled={busy !== null}>
          {busy === "oauth-google" ? "Opening Google..." : "Continue with Google"}
        </button>
        <button type="button" onClick={() => oauth("apple")} disabled={busy !== null}>
          {busy === "oauth-apple" ? "Opening Apple..." : "Continue with Apple"}
        </button>
      </div>

      {msg && (
        <p
          style={{ marginTop: 12, color: msg.toLowerCase().includes("fail") || msg.toLowerCase().includes("error") ? "#ff8f8f" : "#9ecbff" }}
          aria-live="polite"
        >
          {msg}
        </p>
      )}

      <p style={{ marginTop: 32, fontSize: 12, color: "#64748b" }}>
        By signing in you agree to our{" "}
        <a href="/privacy" style={{ color: "#64b3f4" }}>Privacy Policy</a>.
      </p>
    </div>
  );
}
