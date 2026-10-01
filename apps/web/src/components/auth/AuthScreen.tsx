"use client";
import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { supabase } from "@/lib/supabase";
import { trackEvent } from "@/providers/PostHogProvider";
import { readDemoHandoff, type DemoHandoff } from "@/lib/demoHandoff";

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

/** Always returns false — the four-step onboarding wizard was retired
 *  2026-05-17. New users land in the app and get the inline WelcomeCard.
 *  Kept as a no-op so existing callers don't need to change shape. */
async function needsOnboarding(_userId: string): Promise<boolean> {
  return false;
}

type Mode = "signin" | "signup" | "reset";

/** Google/Apple OAuth buttons. The handlers are wired (signInWithOAuth); each
 *  provider is gated by its own flag. Flip a provider on only once it's enabled
 *  in the Supabase dashboard AND the app's redirect URLs are allowlisted there
 *  (Supabase → Authentication → URL Configuration → Redirect URLs), otherwise
 *  the button errors on click.
 *  Google: enabled 2026-06-11. Apple: still pending dashboard config. */
const OAUTH_GOOGLE_ENABLED = true;
const OAUTH_APPLE_ENABLED = false;
const DEFAULT_AUTH_DESTINATION = "/#portfolio";
const DEFAULT_OAUTH_DESTINATION = "/?auth_destination=portfolio";

/** A same-origin path to return to after sign-in (the connector consent page
 *  sets one so the authorization survives the login). Anything else falls
 *  back to the portfolio surface. */
function nextPath(): string | null {
  if (typeof window === "undefined") return null;
  const n = new URLSearchParams(window.location.search).get("next");
  return n && n.startsWith("/") && !n.startsWith("//") ? n : null;
}

function getInitialMode(fallback: Mode = "signin"): Mode {
  if (typeof window === "undefined") return fallback;
  const p = new URLSearchParams(window.location.search).get("mode");
  if (p === "signup" || p === "signin" || p === "reset") return p;
  return fallback;
}

/** Shared auth screen used by both /login (initialMode=signin) and /signup
 *  (initialMode=signup). A `?mode=` query param still overrides the default. */
export function AuthScreen({ initialMode = "signin" }: { initialMode?: Mode }) {
  const router = useRouter();
  const [mode, setMode] = useState<Mode>(() => getInitialMode(initialMode));
  const [email, setEmail] = useState("");
  const [pw, setPw] = useState("");
  const [msg, setMsg] = useState<string>("");
  const [msgType, setMsgType] = useState<"info" | "error" | "success">("info");
  const [busy, setBusy] = useState<null | "signin" | "signup" | "oauth-google" | "oauth-apple" | "reset">(null);
  const [demoHandoff, setDemoHandoff] = useState<DemoHandoff | null>(null);
  const emailRef = useRef<HTMLInputElement | null>(null);
  const pwRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    setDemoHandoff(readDemoHandoff());
  }, []);

  useEffect(() => {
    let mounted = true;
    supabase.auth.getSession().then(({ data }) => {
      if (!mounted) return;
      if (data.session) router.replace(nextPath() ?? DEFAULT_AUTH_DESTINATION);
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
    if (nextPw.length < 8) { setError("Password must be at least 8 characters."); return; }
    if (!/[A-Za-z]/.test(nextPw) || !/[0-9]/.test(nextPw)) { setError("Password must include both letters and numbers."); return; }
    setBusy("signup");
    try {
      setInfo("Creating account...");
      const { data, error } = await withTimeout(supabase.auth.signUp({ email: nextEmail, password: nextPw }), 15000);
      if (error) {
        // Phase Q-PostHog (2026-05-15) — capture signup failures so we
        // can spot common errors (weak password, email taken, etc.).
        trackEvent("signup_failed", { error_message: error.message.slice(0, 120) });
        setError(error.message);
        return;
      }
      // Capture signup_completed BEFORE the redirect so the event lands
      // on the current distinct_id (which will be stitched to the new
      // user_id via the auth state change handler).
      trackEvent("signup_completed", {
        has_session: !!data.session,
        needs_email_verification: !data.session,
        user_id: data.user?.id ?? null,
        from_demo: !!demoHandoff,
      });
      if (data.session) {
        const userId = data.session.user.id;
        const next = nextPath();
        if (next) {
          router.replace(next);
        } else if (await needsOnboarding(userId)) {
          router.replace("/onboarding");
        } else {
          router.replace(DEFAULT_AUTH_DESTINATION);
        }
        return;
      }
      setSuccess("Check your email to confirm your account, then sign in.");
      setMode("signin");
    } catch (e: any) {
      trackEvent("signup_failed", { error_message: String(e?.message || e).slice(0, 120) });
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
      if (error) {
        trackEvent("login_failed", {
          provider: "email",
          error_message: error.message.slice(0, 120),
        });
        setError(error.message);
        return;
      }
      if (!data?.session) {
        trackEvent("login_failed", { provider: "email", error_message: "no_session" });
        setError("Sign-in completed, but no session was created. Please try again.");
        return;
      }
      // login_success itself is fired by AuthProvider.onAuthStateChange
      // when the SIGNED_IN event arrives — single source of truth so
      // OAuth callbacks ALSO emit login_success without us reasoning
      // about every entry point.
      const userId = data.session.user.id;
      const next = nextPath();
      if (next) {
        router.replace(next);
        window.setTimeout(() => {
          if (window.location.pathname === "/login") window.location.assign(next);
        }, 350);
      } else if (await needsOnboarding(userId)) {
        router.replace("/onboarding");
      } else {
        router.replace(DEFAULT_AUTH_DESTINATION);
        router.refresh();
        window.setTimeout(() => {
          if (window.location.pathname === "/login") window.location.assign(DEFAULT_AUTH_DESTINATION);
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
    // Phase Q-PostHog (2026-05-15) — fire oauth_initiated so we can
    // measure how many users START an OAuth flow vs complete it.
    // The eventual login_success / signup_completed fires from the
    // AuthProvider callback once the OAuth redirect returns.
    trackEvent("oauth_initiated", { provider });
    try {
      const { error } = await withTimeout(
        supabase.auth.signInWithOAuth({
          provider,
          // Return to the current origin with a query destination; the Supabase client's
          // detectSessionInUrl picks up the session and AuthProvider's
          // onAuthStateChange signs the user in. Keep the default out of the
          // URL fragment because implicit OAuth tokens may need that space.
          // This origin must be in the Supabase Redirect URLs allowlist
          // (dawo.ai, localhost, preview).
          options: { redirectTo: `${window.location.origin}${nextPath() ?? DEFAULT_OAUTH_DESTINATION}` },
        }),
        15000,
      );
      if (error) {
        trackEvent("oauth_failed", { provider, error_message: error.message.slice(0, 120) });
        setError(error.message);
      }
    } catch (e: any) {
      trackEvent("oauth_failed", { provider, error_message: String(e?.message || e).slice(0, 120) });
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
    <div className="authPageCentered">
      <div className="authFormPanel">
        <div className="authFormInner">
          <a href="/" className="authBackHome">← Back to home</a>
          <div className="authLogo">
            Dawo
          </div>
          <h2 className="authFormTitle">{title}</h2>

          {demoHandoff && mode === "signup" && (
            <div className="authDemoHandoff" role="status">
              <strong>{demoHandoff.decision?.symbol ? `Continue the ${demoHandoff.decision.symbol} decision` : "Continue with your own portfolio"}</strong>
              <span>
                {demoHandoff.decision?.question
                  ? `${demoHandoff.decision.question} After signup, add your holdings and Dawo will rebuild the answer with your data.`
                  : "After signup, you will return to Portfolio. The sample holdings will not be copied into your account."}
              </span>
            </div>
          )}

          {/* OAuth buttons — each provider gated by its own flag (see top of file). */}
          {mode !== "reset" && (OAUTH_GOOGLE_ENABLED || OAUTH_APPLE_ENABLED) && (
            <>
              {OAUTH_GOOGLE_ENABLED && (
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
              )}

              {OAUTH_APPLE_ENABLED && (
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
              )}

              <div className="authDivider"><span>or continue with email</span></div>
            </>
          )}

          {/* Email field — always shown */}
          <label className="authFieldLabel" htmlFor="auth-email">Email</label>
          <input
            id="auth-email"
            name="email"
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
            <>
              <label className="authFieldLabel" htmlFor="auth-password">Password</label>
              <input
                id="auth-password"
                name="password"
                ref={pwRef}
                className="input authInput"
                placeholder="Password"
                type="password"
                autoComplete={mode === "signin" ? "current-password" : "new-password"}
                aria-describedby={mode === "signup" ? "auth-password-hint" : undefined}
                value={pw}
                onChange={(e) => setPw(e.target.value)}
                onInput={(e) => setPw((e.target as HTMLInputElement).value)}
                onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); void (mode === "signin" ? signIn() : signUp()); } }}
              />
              {mode === "signup" && (
                <p id="auth-password-hint" className="authPasswordHint">At least 8 characters with letters and numbers.</p>
              )}
            </>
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
              <>New to Dawo?{" "}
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
