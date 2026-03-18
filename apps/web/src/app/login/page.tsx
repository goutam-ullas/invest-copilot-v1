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

function getOnboardingKey(userId: string) {
  return `onboarding_done_${userId}`;
}

function needsOnboarding(userId: string): boolean {
  if (typeof window === "undefined") return false;
  return !localStorage.getItem(getOnboardingKey(userId));
}

type Mode = "signin" | "signup" | "reset";

function getInitialMode(): Mode {
  if (typeof window === "undefined") return "signin";
  const p = new URLSearchParams(window.location.search).get("mode");
  return p === "signup" ? "signup" : "signin";
}

export default function LoginPage() {
  const router = useRouter();
  const [mode, setMode] = useState<Mode>(getInitialMode);
  const [email, setEmail] = useState("");
  const [pw, setPw] = useState("");
  const [msg, setMsg] = useState<string>("");
  const [msgType, setMsgType] = useState<"info" | "error" | "success">("info");
  const [busy, setBusy] = useState<null | "signin" | "signup" | "oauth-google" | "oauth-apple" | "reset">(null);
  const emailRef = useRef<HTMLInputElement | null>(null);
  const pwRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    let mounted = true;
    supabase.auth.getSession().then(({ data }) => {
      if (!mounted) return;
      if (data.session) router.replace("/");
    }).catch(() => {});
    return () => { mounted = false; };
  }, [router]);

  function readCredentials() {
    const nextEmail = String(emailRef.current?.value ?? email).trim();
    const nextPw = String(pwRef.current?.value ?? pw);
    if (nextEmail !== email) setEmail(nextEmail);
    if (nextPw !== pw) setPw(nextPw);
    return { nextEmail, nextPw };
  }

  function setError(m: string) { setMsg(m); setMsgType("error"); }
  function setInfo(m: string) { setMsg(m); setMsgType("info"); }
  function setSuccess(m: string) { setMsg(m); setMsgType("success"); }

  async function signUp() {
    setMsg("");
    const { nextEmail, nextPw } = readCredentials();
    if (!nextEmail || !nextPw.trim()) { setError("Enter both email and password."); return; }
    setBusy("signup");
    try {
      setInfo("Creating account...");
      const { data, error } = await withTimeout(supabase.auth.signUp({ email: nextEmail, password: nextPw }), 15000);
      if (error) { setError(error.message); return; }
      if (data.session) {
        const userId = data.session.user.id;
        if (needsOnboarding(userId)) {
          router.replace("/onboarding");
        } else {
          router.replace("/");
        }
        return;
      }
      setSuccess("Check your email to confirm your account, then sign in.");
      setMode("signin");
    } catch (e: any) {
      setError(e?.message || "Sign-up failed. Try again.");
    } finally {
      setBusy(null);
    }
  }

  async function signIn() {
    setMsg("");
    const { nextEmail, nextPw } = readCredentials();
    if (!nextEmail || !nextPw.trim()) { setError("Enter both email and password."); return; }
    setBusy("signin");
    try {
      setInfo("Signing in...");
      const { data, error } = await withTimeout(
        supabase.auth.signInWithPassword({ email: nextEmail, password: nextPw }),
        15000,
      );
      if (error) { setError(error.message); return; }
      if (!data?.session) { setError("Sign-in completed, but no session was created. Please try again."); return; }
      const userId = data.session.user.id;
      if (needsOnboarding(userId)) {
        router.replace("/onboarding");
      } else {
        router.replace("/");
        router.refresh();
        window.setTimeout(() => {
          if (window.location.pathname === "/login") window.location.assign("/");
        }, 350);
      }
    } catch (e: any) {
      setError(e?.message || "Sign-in failed. Try again.");
    } finally {
      setBusy(null);
    }
  }

  async function resetPassword() {
    setMsg("");
    const nextEmail = String(emailRef.current?.value ?? email).trim();
    if (!nextEmail) { setError("Enter your email address."); return; }
    setBusy("reset");
    try {
      const { error } = await withTimeout(
        supabase.auth.resetPasswordForEmail(nextEmail, {
          redirectTo: `${window.location.origin}/login`,
        }),
        15000,
      );
      if (error) { setError(error.message); return; }
      setSuccess("Password reset email sent — check your inbox.");
    } catch (e: any) {
      setError(e?.message || "Reset failed. Try again.");
    } finally {
      setBusy(null);
    }
  }

  async function oauth(provider: "google" | "apple") {
    setMsg("");
    setBusy(provider === "google" ? "oauth-google" : "oauth-apple");
    try {
      const { error } = await withTimeout(supabase.auth.signInWithOAuth({ provider }), 15000);
      if (error) setError(error.message);
    } catch (e: any) {
      setError(e?.message || "OAuth sign-in failed. Try again.");
    } finally {
      setBusy(null);
    }
  }

  const anyBusy = busy !== null;
  const msgClass = msgType === "error" ? "authMsgError" : msgType === "success" ? "authMsgSuccess" : "authMsgInfo";

  const title = mode === "signup" ? "Create your account"
    : mode === "reset" ? "Reset your password"
    : "Welcome back";

  return (
    <div className="authPage">
      {/* ── Left: Marketing hero ───────────────────────────────── */}
      <div className="authHero">
        <div className="authHeroContent">
          <div className="authLogo">Onyx</div>
          <p className="authTagline">
            Institutional-grade equity research.<br />
            <span className="authTaglineAccent">Built for your portfolio.</span>
          </p>
          <ul className="authValueProps">
            <li>
              <span className="authVpIcon">⚡</span>
              <span>
                <strong>AI analysts covering 2,000+ stocks</strong> — earnings previews, thesis tracking,
                forensic signals, and conviction scores updated daily.
              </span>
            </li>
            <li>
              <span className="authVpIcon">📊</span>
              <span>
                <strong>Portfolio intelligence</strong> — alignment scores, factor exposure,
                rebalance plans, and attribution — all in one place.
              </span>
            </li>
            <li>
              <span className="authVpIcon">🎯</span>
              <span>
                <strong>Outcome-first design</strong> — see your P&amp;L, conviction accuracy,
                and alpha vs the market at a glance.
              </span>
            </li>
          </ul>

          <div style={{ marginTop: 36, display: "flex", gap: 20, alignItems: "center" }}>
            <a
              href="/demo"
              style={{ fontSize: 13, color: "var(--accent)", textDecoration: "none", fontWeight: 600, borderBottom: "1px solid rgba(91,143,185,0.3)", paddingBottom: 1 }}
            >
              Live demo →
            </a>
            <a
              href="/pricing"
              style={{ fontSize: 13, color: "var(--muted)", textDecoration: "none", borderBottom: "1px solid rgba(166,176,192,0.3)", paddingBottom: 1 }}
            >
              View pricing →
            </a>
          </div>
        </div>
      </div>

      {/* ── Right: Auth form ───────────────────────────────────── */}
      <div className="authFormPanel">
        <div className="authFormInner">
          <h2 className="authFormTitle">{title}</h2>

          {mode !== "reset" && (
            <>
              {/* OAuth buttons */}
              <button
                type="button"
                className="authOAuthBtn"
                onClick={() => void oauth("google")}
                disabled={anyBusy}
              >
                <svg width="18" height="18" viewBox="0 0 18 18" fill="none">
                  <path d="M17.64 9.2c0-.637-.057-1.251-.164-1.84H9v3.481h4.844c-.209 1.125-.843 2.078-1.796 2.717v2.258h2.908c1.702-1.567 2.684-3.875 2.684-6.615z" fill="#4285F4"/>
                  <path d="M9 18c2.43 0 4.467-.806 5.956-2.18l-2.908-2.259c-.806.54-1.837.86-3.048.86-2.344 0-4.328-1.584-5.036-3.711H.957v2.332A8.997 8.997 0 009 18z" fill="#34A853"/>
                  <path d="M3.964 10.71A5.41 5.41 0 013.682 9c0-.593.102-1.17.282-1.71V4.958H.957A8.996 8.996 0 000 9c0 1.452.348 2.827.957 4.042l3.007-2.332z" fill="#FBBC05"/>
                  <path d="M9 3.58c1.321 0 2.508.454 3.44 1.345l2.582-2.58C13.463.891 11.426 0 9 0A8.997 8.997 0 00.957 4.958L3.964 7.29C4.672 5.163 6.656 3.58 9 3.58z" fill="#EA4335"/>
                </svg>
                {busy === "oauth-google" ? "Opening Google..." : "Continue with Google"}
              </button>

              <button
                type="button"
                className="authOAuthBtn"
                onClick={() => void oauth("apple")}
                disabled={anyBusy}
              >
                <svg width="18" height="18" viewBox="0 0 814 1000" fill="currentColor">
                  <path d="M788.1 340.9c-5.8 4.5-108.2 62.2-108.2 190.5 0 148.4 130.3 200.9 134.2 202.2-.6 3.2-20.7 71.9-68.7 141.9-42.8 61.6-87.5 123.1-155.5 123.1s-85.5-39.5-164-39.5c-76 0-103.7 40.8-165.9 40.8s-105-37.5-155.5-93.1c-58.3-62.7-109.8-163.2-109.8-258.5 0-174.2 113.5-266.3 224.8-266.3 60.1 0 110 39.5 147.2 39.5 35.5 0 91.2-41.8 159.2-41.8 25.7 0 108.2 2.6 168.7 74.3zm-164.5-150.2c31-36.8 53.1-87.9 53.1-139 0-7.1-.6-14.3-1.9-20.1-50.6 1.9-110.8 33.7-147.1 75.8-28.5 32.4-55.1 83.5-55.1 135.5 0 7.8 1.3 15.6 1.9 18.1 3.2.6 8.4 1.3 13.6 1.3 45.4 0 102.5-30.4 135.5-71.6z"/>
                </svg>
                {busy === "oauth-apple" ? "Opening Apple..." : "Continue with Apple"}
              </button>

              <div className="authDivider"><span>or continue with email</span></div>
            </>
          )}

          {/* Email field — always shown */}
          <input
            ref={emailRef}
            className="input authInput"
            placeholder="Email address"
            type="email"
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            onInput={(e) => setEmail((e.target as HTMLInputElement).value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                void (mode === "signin" ? signIn() : mode === "signup" ? signUp() : resetPassword());
              }
            }}
          />

          {/* Password field — hidden in reset mode */}
          {mode !== "reset" && (
            <input
              ref={pwRef}
              className="input authInput"
              placeholder="Password"
              type="password"
              autoComplete={mode === "signin" ? "current-password" : "new-password"}
              value={pw}
              onChange={(e) => setPw(e.target.value)}
              onInput={(e) => setPw((e.target as HTMLInputElement).value)}
              onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); void (mode === "signin" ? signIn() : signUp()); } }}
            />
          )}

          {/* Forgot password link — sign-in mode only */}
          {mode === "signin" && (
            <div style={{ textAlign: "right", marginTop: -4, marginBottom: 4 }}>
              <button
                type="button"
                onClick={() => { setMode("reset"); setMsg(""); }}
                style={{ background: "none", border: "none", color: "var(--muted)", fontSize: 12, cursor: "pointer", padding: 0 }}
              >
                Forgot password?
              </button>
            </div>
          )}

          <button
            type="button"
            className="btn btnPrimary authSubmit"
            onClick={() => void (mode === "signin" ? signIn() : mode === "signup" ? signUp() : resetPassword())}
            disabled={anyBusy}
          >
            {mode === "signin"
              ? (busy === "signin" ? "Signing in..." : "Sign in")
              : mode === "signup"
              ? (busy === "signup" ? "Creating account..." : "Create account")
              : (busy === "reset" ? "Sending..." : "Send reset email")}
          </button>

          {msg && (
            <div className={`authMsg ${msgClass}`} aria-live="polite">{msg}</div>
          )}

          <div className="authSwitchRow">
            {mode === "signin" ? (
              <>New to Onyx?{" "}
                <button onClick={() => { setMode("signup"); setMsg(""); }}>Create account</button>
              </>
            ) : mode === "signup" ? (
              <>Already have an account?{" "}
                <button onClick={() => { setMode("signin"); setMsg(""); }}>Sign in</button>
              </>
            ) : (
              <>
                <button onClick={() => { setMode("signin"); setMsg(""); }}>← Back to sign in</button>
              </>
            )}
          </div>

          <div className="authFooter">
            By signing in you agree to our{" "}
            <a href="/terms">Terms of Service</a> and <a href="/privacy">Privacy Policy</a>.
          </div>
        </div>
      </div>
    </div>
  );
}
