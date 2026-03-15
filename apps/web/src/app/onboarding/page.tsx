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
  activateTrial,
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
// Step 0 — Plan Selection
// ─────────────────────────────────────────────────────────────
const PLAN_OPTIONS = [
  {
    tier: "starter",
    label: "Starter",
    price: "Free",
    badge: null as string | null,
    features: ["5 analyst coverage slots", "Daily brief & ideas", "Basic conviction scoring", "Portfolio upload"],
  },
  {
    tier: "investor",
    label: "Investor",
    price: "$19/mo",
    badge: "Most popular",
    features: ["25 analyst coverage slots", "Trade plan & rebalance", "Forensic quality signals", "Unlimited advisor chat", "14-day free trial"],
  },
  {
    tier: "pro",
    label: "Pro",
    price: "$49/mo",
    badge: null as string | null,
    features: ["Unlimited coverage", "Forward model (DCF)", "Debate agent", "Factor exposure & attribution", "Priority analysis"],
  },
] as const;

function Step0({
  selectedTier,
  onSelect,
  onNext,
}: {
  selectedTier: string;
  onSelect: (tier: string) => void;
  onNext: () => void;
}) {
  return (
    <>
      <div className="onboardingStepLabel">Step 1 of 4</div>
      <h1 className="onboardingTitle">Choose your plan</h1>
      <p className="onboardingSubtitle">
        Investor is pre-selected with a 14-day free trial — no credit card required.
        You can upgrade or downgrade any time.
      </p>

      <div style={{ display: "flex", flexDirection: "column", gap: 12, marginBottom: 24 }}>
        {PLAN_OPTIONS.map((plan) => {
          const isSelected = selectedTier === plan.tier;
          return (
            <button
              key={plan.tier}
              onClick={() => onSelect(plan.tier)}
              style={{
                background: isSelected ? "rgba(10,132,255,0.1)" : "rgba(255,255,255,0.03)",
                border: `2px solid ${isSelected ? "#3b82f6" : "rgba(255,255,255,0.08)"}`,
                borderRadius: 10,
                padding: "14px 16px",
                cursor: "pointer",
                textAlign: "left",
                width: "100%",
                transition: "border-color 0.15s",
              }}
            >
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 8 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <span style={{ fontWeight: 700, fontSize: "0.95rem", color: "#f0f4f8" }}>{plan.label}</span>
                  {plan.badge && (
                    <span style={{
                      fontSize: "0.7rem", fontWeight: 700, padding: "2px 8px", borderRadius: 20,
                      background: "rgba(106,198,142,0.15)", color: "#6ac68e",
                    }}>
                      {plan.badge}
                    </span>
                  )}
                  {plan.tier === "investor" && (
                    <span style={{ fontSize: "0.7rem", color: "var(--muted)" }}>14-day free trial</span>
                  )}
                </div>
                <span style={{ fontWeight: 700, fontSize: "0.95rem", color: plan.tier === "investor" ? "#6ac68e" : "#f0f4f8" }}>
                  {plan.price}
                </span>
              </div>
              <ul style={{ margin: 0, padding: 0, listStyle: "none", display: "flex", flexWrap: "wrap", gap: "4px 16px" }}>
                {plan.features.map((f) => (
                  <li key={f} style={{ fontSize: "0.78rem", color: "var(--muted)" }}>
                    &#10003; {f}
                  </li>
                ))}
              </ul>
            </button>
          );
        })}
      </div>

      <div className="onboardingActions">
        <button
          className="btn btnPrimary"
          onClick={onNext}
          style={{ padding: "11px 28px" }}
        >
          {selectedTier === "investor" ? "Start free trial →" : "Continue →"}
        </button>
      </div>

      <p style={{ fontSize: "0.75rem", color: "var(--muted)", textAlign: "center", marginTop: 12 }}>
        <a href="/pricing" target="_blank" rel="noopener noreferrer" style={{ color: "var(--muted)", textDecoration: "underline" }}>
          Compare all plans →
        </a>
      </p>
    </>
  );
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
      <div className="onboardingStepLabel">Step 2 of 4</div>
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
      <div className="onboardingStepLabel">Step 3 of 4</div>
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
      <div className="onboardingStepLabel">Step 4 of 4</div>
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
  const [step, setStep] = useState<0 | 1 | 2 | 3>(0);
  const [userId, setUserId] = useState<string | null>(null);
  const [userEmail, setUserEmail] = useState<string | null>(null);
  const [savingProfile, setSavingProfile] = useState(false);
  const [selectedTier, setSelectedTier] = useState("investor");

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
      // Restore tier selection from localStorage if user returns mid-onboarding
      const saved = localStorage.getItem("onboarding_tier");
      if (saved) setSelectedTier(saved);
    }).catch(() => router.replace("/login"));
  }, [router]);

  function handleStep0Next() {
    localStorage.setItem("onboarding_tier", selectedTier);
    setStep(1);
  }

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

  async function handleFinish() {
    // Activate trial if investor or pro was selected (and tier is not starter)
    if (selectedTier !== "starter") {
      activateTrial(selectedTier).catch(() => {});
    }
    localStorage.removeItem("onboarding_tier");
    if (userId) markOnboardingDone(userId);
    router.replace("/");
  }

  const dots: (0 | 1 | 2 | 3)[] = [0, 1, 2, 3];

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
        {step === 0 && (
          <Step0
            selectedTier={selectedTier}
            onSelect={setSelectedTier}
            onNext={handleStep0Next}
          />
        )}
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
