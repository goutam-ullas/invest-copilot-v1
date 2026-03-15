"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { supabase } from "@/lib/supabase";
import { usePlaidLink } from "react-plaid-link";
import {
  userStrategyPlan,
  plaidCreateLinkToken,
  plaidExchangeToken,
  schwabGetAuthUrl,
} from "@/lib/client";

function getOnboardingKey(userId: string) {
  return `onboarding_done_${userId}`;
}

function markOnboardingDone(userId: string) {
  if (typeof window !== "undefined") {
    localStorage.setItem(getOnboardingKey(userId), "1");
  }
}

// ─────────────────────────────────────────────────────────────
// Step 1 — Investment Profile
// ─────────────────────────────────────────────────────────────
interface Step1Data {
  objective: string;
  riskProfile: string;
  horizonYears: number;
}

function Step1({
  data,
  onChange,
  onNext,
  busy,
}: {
  data: Step1Data;
  onChange: (d: Step1Data) => void;
  onNext: () => void;
  busy: boolean;
}) {
  return (
    <>
      <div className="onboardingStepLabel">Step 1 of 3</div>
      <h1 className="onboardingTitle">Your investment profile</h1>
      <p className="onboardingSubtitle">
        Tell Onyx what you&apos;re trying to achieve. This shapes your personalized research
        and portfolio recommendations.
      </p>

      <div className="onboardingFieldRow">
        <label className="onboardingFieldLabel">Investment goal</label>
        <input
          className="input"
          value={data.objective}
          onChange={(e) => onChange({ ...data, objective: e.target.value })}
          placeholder="e.g. Long-term risk-adjusted equity growth"
        />
      </div>

      <div className="onboardingFieldRow">
        <label className="onboardingFieldLabel">Risk tolerance</label>
        <select
          className="input"
          value={data.riskProfile}
          onChange={(e) => onChange({ ...data, riskProfile: e.target.value })}
        >
          <option value="conservative">Conservative — capital preservation first</option>
          <option value="moderate">Moderate — balanced growth and stability</option>
          <option value="aggressive">Aggressive — maximum long-term growth</option>
        </select>
      </div>

      <div className="onboardingFieldRow">
        <label className="onboardingFieldLabel">Investment horizon (years)</label>
        <select
          className="input"
          value={data.horizonYears}
          onChange={(e) => onChange({ ...data, horizonYears: Number(e.target.value) })}
        >
          <option value={1}>1 year</option>
          <option value={3}>3 years</option>
          <option value={5}>5 years</option>
          <option value={7}>7 years</option>
          <option value={10}>10 years</option>
          <option value={15}>15+ years</option>
        </select>
      </div>

      <div className="onboardingActions">
        <button
          className="btn btnPrimary"
          onClick={onNext}
          disabled={busy || !data.objective.trim()}
          style={{ padding: "11px 28px" }}
        >
          {busy ? "Saving..." : "Next →"}
        </button>
      </div>
    </>
  );
}

// ─────────────────────────────────────────────────────────────
// Step 2 — Connect Portfolio
// ─────────────────────────────────────────────────────────────
function Step2({
  onConnected,
  onSkip,
}: {
  onConnected: (method: string) => void;
  onSkip: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [plaidToken, setPlaidToken] = useState<string | null>(null);

  async function handlePlaid() {
    setBusy(true);
    setMsg(null);
    try {
      const { link_token } = await plaidCreateLinkToken();
      setPlaidToken(link_token);
    } catch (e: any) {
      setMsg(`Plaid error: ${e?.message || "unknown"}`);
      setBusy(false);
    }
  }

  async function handleSchwab() {
    setBusy(true);
    setMsg(null);
    try {
      const { auth_url } = await schwabGetAuthUrl();
      window.location.href = auth_url;
    } catch (e: any) {
      setMsg(`Schwab error: ${e?.message || "unknown"}`);
      setBusy(false);
    }
  }

  const { open: openPlaid, ready: plaidReady } = usePlaidLink({
    token: plaidToken ?? "",
    onSuccess: async (publicToken, metadata) => {
      setBusy(true);
      setMsg(null);
      try {
        const res = await plaidExchangeToken(publicToken, metadata as Record<string, any>);
        setMsg(`Connected ${res.connections_created} account${res.connections_created !== 1 ? "s" : ""} via Plaid.`);
        setTimeout(() => onConnected("plaid"), 1200);
      } catch (e: any) {
        setMsg(`Plaid error: ${e?.message || "unknown"}`);
      } finally {
        setBusy(false);
        setPlaidToken(null);
      }
    },
    onExit: () => { setPlaidToken(null); setBusy(false); },
  });

  useEffect(() => {
    if (plaidToken && plaidReady) openPlaid();
  }, [plaidToken, plaidReady, openPlaid]);

  return (
    <>
      <div className="onboardingStepLabel">Step 2 of 3</div>
      <h1 className="onboardingTitle">Connect your portfolio</h1>
      <p className="onboardingSubtitle">
        Link your brokerage to get alignment scores, a rebalance plan, and trade ideas
        tailored to your actual holdings. You can always connect later in Settings.
      </p>

      <div className="onboardingConnectRow">
        <div className="onboardingConnectOption">
          <div className="onboardingConnectMeta">
            <div className="onboardingConnectLabel">Connect via Plaid</div>
            <div className="onboardingConnectSub">IBKR, Fidelity, Vanguard, E*Trade + 10,000 brokers</div>
          </div>
          <button
            className="btn btnPrimary"
            onClick={handlePlaid}
            disabled={busy}
            style={{ flexShrink: 0 }}
          >
            Connect
          </button>
        </div>

        <div className="onboardingConnectOption">
          <div className="onboardingConnectMeta">
            <div className="onboardingConnectLabel">Connect Schwab</div>
            <div className="onboardingConnectSub">Direct OAuth — syncs positions & transactions</div>
          </div>
          <button
            className="btn"
            onClick={handleSchwab}
            disabled={busy}
            style={{ flexShrink: 0 }}
          >
            Connect
          </button>
        </div>

        <div className="onboardingConnectOption">
          <div className="onboardingConnectMeta">
            <div className="onboardingConnectLabel">Upload a CSV</div>
            <div className="onboardingConnectSub">Import positions from any broker via spreadsheet</div>
          </div>
          <button
            className="btn"
            onClick={() => onConnected("csv-later")}
            style={{ flexShrink: 0 }}
          >
            Do later
          </button>
        </div>
      </div>

      {msg && (
        <div
          className="small"
          style={{
            marginTop: 8,
            padding: "8px 12px",
            borderRadius: 8,
            background: msg.includes("error") ? "rgba(255,80,80,0.08)" : "rgba(106,198,142,0.08)",
            color: msg.includes("error") ? "#ff9090" : "#7edc9a",
            border: `1px solid ${msg.includes("error") ? "rgba(255,80,80,0.18)" : "rgba(106,198,142,0.18)"}`,
          }}
        >
          {msg}
        </div>
      )}

      <div className="onboardingActions">
        <button className="onboardingSkip" onClick={onSkip}>
          Skip for now
        </button>
        <button
          className="btn btnPrimary"
          onClick={() => onConnected("skip")}
          disabled={busy}
          style={{ padding: "11px 28px" }}
        >
          Next →
        </button>
      </div>
    </>
  );
}

// ─────────────────────────────────────────────────────────────
// Step 3 — Ready
// ─────────────────────────────────────────────────────────────
function Step3({ email, onFinish }: { email: string | null; onFinish: () => void }) {
  return (
    <>
      <div className="onboardingStepLabel">Step 3 of 3</div>
      <h1 className="onboardingTitle">You&apos;re all set{email ? ` 👋` : "!"}</h1>
      <p className="onboardingSubtitle">
        {email ? `Welcome, ${email.split("@")[0]}.` : "Welcome."}{" "}
        Your AI analysts are ready. Here&apos;s what Onyx will do for you every day:
      </p>

      <div className="onboardingReadyGrid">
        <div className="onboardingReadyCard">
          <div className="onboardingReadyIcon">⚡</div>
          <div className="onboardingReadyTitle">Daily brief</div>
          <div className="onboardingReadySub">
            Earnings this week, thesis updates, and new ideas — every morning.
          </div>
        </div>
        <div className="onboardingReadyCard">
          <div className="onboardingReadyIcon">📊</div>
          <div className="onboardingReadyTitle">Portfolio health</div>
          <div className="onboardingReadySub">
            Alignment score, forensic flags, and a ranked rebalance plan.
          </div>
        </div>
        <div className="onboardingReadyCard">
          <div className="onboardingReadyIcon">🎯</div>
          <div className="onboardingReadyTitle">Conviction tracking</div>
          <div className="onboardingReadySub">
            See how accurate your conviction scores are over time.
          </div>
        </div>
      </div>

      <div className="onboardingActions">
        <button
          className="btn btnPrimary"
          onClick={onFinish}
          style={{ padding: "13px 36px", fontSize: "1rem" }}
        >
          Go to dashboard →
        </button>
      </div>
    </>
  );
}

// ─────────────────────────────────────────────────────────────
// Onboarding page
// ─────────────────────────────────────────────────────────────
export default function OnboardingPage() {
  const router = useRouter();
  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [userId, setUserId] = useState<string | null>(null);
  const [userEmail, setUserEmail] = useState<string | null>(null);
  const [savingProfile, setSavingProfile] = useState(false);

  const [profile, setProfile] = useState<Step1Data>({
    objective: "Long-term risk-adjusted equity growth",
    riskProfile: "moderate",
    horizonYears: 7,
  });

  useEffect(() => {
    supabase.auth.getSession().then(({ data }) => {
      if (!data.session) { router.replace("/login"); return; }
      setUserId(data.session.user.id);
      setUserEmail(data.session.user.email ?? null);
    }).catch(() => router.replace("/login"));
  }, [router]);

  async function handleStep1Next() {
    setSavingProfile(true);
    try {
      await userStrategyPlan({
        goalsText: profile.objective,
        goalsJson: { objective: profile.objective },
        riskProfile: profile.riskProfile,
        horizonYears: profile.horizonYears,
        useLlm: false,
      });
    } catch {
      // Non-blocking — user can update IPS from Settings later
    } finally {
      setSavingProfile(false);
      setStep(2);
    }
  }

  function handleStep2Next() {
    setStep(3);
  }

  function handleFinish() {
    if (userId) markOnboardingDone(userId);
    router.replace("/");
  }

  const dots: (1 | 2 | 3)[] = [1, 2, 3];

  return (
    <div className="onboardingPage">
      <div className="onboardingHeader">
        <div className="onboardingBrand">Onyx</div>
        <div className="onboardingProgress">
          {dots.map((d) => (
            <div
              key={d}
              className={`onboardingDot ${d < step ? "onboardingDotDone" : d === step ? "onboardingDotActive" : ""}`}
            />
          ))}
        </div>
      </div>

      <div className="onboardingCard">
        {step === 1 && (
          <Step1
            data={profile}
            onChange={setProfile}
            onNext={handleStep1Next}
            busy={savingProfile}
          />
        )}
        {step === 2 && (
          <Step2
            onConnected={handleStep2Next}
            onSkip={handleStep2Next}
          />
        )}
        {step === 3 && (
          <Step3
            email={userEmail}
            onFinish={handleFinish}
          />
        )}
      </div>
    </div>
  );
}
