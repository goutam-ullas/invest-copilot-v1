"use client";

import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { supabase } from "@/lib/supabase";
import {
  userStrategyPlan,
  snaptradeConnectUrl,
  portfolioImportCsv,
  activateTrial,
  updatePreferences,
  fetchGoals,
  saveTaxResidence,
} from "@/lib/client";
import CsvUploadModal from "@/app/portfolio/CsvUploadModal";

function getOnboardingKey(userId: string) {
  return `onboarding_done_${userId}`;
}

function markOnboardingDone(userId: string) {
  if (typeof window !== "undefined") {
    localStorage.setItem(getOnboardingKey(userId), "1");
  }
}

// ─────────────────────────────────────────────────────────────
// Step 0 — Investment Profile
// ─────────────────────────────────────────────────────────────
interface ProfileData {
  objective: string;
  riskProfile: string;
  horizonYears: number;
}

function StepProfile({
  data,
  onChange,
  onNext,
  busy,
}: {
  data: ProfileData;
  onChange: (d: ProfileData) => void;
  onNext: () => void;
  busy: boolean;
}) {
  return (
    <>
      <div className="onboardingStepLabel">Step 1 of 4</div>
      <h1 className="onboardingTitle">Your investment profile</h1>
      <p className="onboardingSubtitle">
        Tell Dawo what you&apos;re trying to achieve. This shapes your personalized research
        and portfolio recommendations.
      </p>
      <p className="onboardingHint">
        We&apos;ve suggested common defaults below &mdash; adjust to match your situation.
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
// Step 1 — Tax Residence
// ─────────────────────────────────────────────────────────────
const TAX_COUNTRIES = [
  { code: "US", label: "United States" }, { code: "GB", label: "United Kingdom" },
  { code: "DE", label: "Germany" }, { code: "FR", label: "France" },
  { code: "NL", label: "Netherlands" }, { code: "IE", label: "Ireland" },
  { code: "IT", label: "Italy" }, { code: "ES", label: "Spain" },
  { code: "BE", label: "Belgium" }, { code: "AT", label: "Austria" },
  { code: "PT", label: "Portugal" }, { code: "SE", label: "Sweden" },
  { code: "CH", label: "Switzerland" }, { code: "CA", label: "Canada" },
  { code: "AU", label: "Australia" }, { code: "OTHER", label: "Other" },
];

const US_STATES_ONBOARDING = [
  { code: "AL", name: "Alabama" }, { code: "AK", name: "Alaska" },
  { code: "AZ", name: "Arizona" }, { code: "AR", name: "Arkansas" },
  { code: "CA", name: "California" }, { code: "CO", name: "Colorado" },
  { code: "CT", name: "Connecticut" }, { code: "DE", name: "Delaware" },
  { code: "DC", name: "District of Columbia" }, { code: "FL", name: "Florida" },
  { code: "GA", name: "Georgia" }, { code: "HI", name: "Hawaii" },
  { code: "ID", name: "Idaho" }, { code: "IL", name: "Illinois" },
  { code: "IN", name: "Indiana" }, { code: "IA", name: "Iowa" },
  { code: "KS", name: "Kansas" }, { code: "KY", name: "Kentucky" },
  { code: "LA", name: "Louisiana" }, { code: "ME", name: "Maine" },
  { code: "MD", name: "Maryland" }, { code: "MA", name: "Massachusetts" },
  { code: "MI", name: "Michigan" }, { code: "MN", name: "Minnesota" },
  { code: "MS", name: "Mississippi" }, { code: "MO", name: "Missouri" },
  { code: "MT", name: "Montana" }, { code: "NE", name: "Nebraska" },
  { code: "NV", name: "Nevada" }, { code: "NH", name: "New Hampshire" },
  { code: "NJ", name: "New Jersey" }, { code: "NM", name: "New Mexico" },
  { code: "NY", name: "New York" }, { code: "NC", name: "North Carolina" },
  { code: "ND", name: "North Dakota" }, { code: "OH", name: "Ohio" },
  { code: "OK", name: "Oklahoma" }, { code: "OR", name: "Oregon" },
  { code: "PA", name: "Pennsylvania" }, { code: "RI", name: "Rhode Island" },
  { code: "SC", name: "South Carolina" }, { code: "SD", name: "South Dakota" },
  { code: "TN", name: "Tennessee" }, { code: "TX", name: "Texas" },
  { code: "UT", name: "Utah" }, { code: "VT", name: "Vermont" },
  { code: "VA", name: "Virginia" }, { code: "WA", name: "Washington" },
  { code: "WV", name: "West Virginia" }, { code: "WI", name: "Wisconsin" },
  { code: "WY", name: "Wyoming" },
];

function StepTaxResidence({
  onNext,
  onSkip,
}: {
  onNext: (citizenship: string, taxResidence: string) => void;
  onSkip: () => void;
}) {
  const [taxResidence, setTaxResidence] = useState("US");
  const [citizenship, setCitizenship] = useState("US");
  const [taxState, setTaxState] = useState("");
  const [busy, setBusy] = useState(false);

  // Pre-select from browser locale
  useEffect(() => {
    try {
      const lang = navigator.language || "";
      const region = lang.split("-")[1]?.toUpperCase();
      if (region && TAX_COUNTRIES.some((c) => c.code === region)) {
        setTaxResidence(region);
        setCitizenship(region);
      }
    } catch { /* Non-blocking */ }
  }, []);

  async function handleNext() {
    setBusy(true);
    try {
      await saveTaxResidence(citizenship, taxResidence, taxState || undefined);
    } catch { /* Non-blocking — can set later in Settings */ }
    setBusy(false);
    onNext(citizenship, taxResidence);
  }

  return (
    <>
      <div className="onboardingStepLabel">Step 2 of 4</div>
      <h1 className="onboardingTitle">Where do you pay taxes?</h1>
      <p className="onboardingSubtitle">
        Your location determines how Dawo classifies accounts and calculates gains.
        With this, you'll get holding period tracking, harvest opportunities, and estimated liability.
      </p>

      <div className="onboardingFieldRow">
        <label className="onboardingFieldLabel">Tax residence</label>
        <select
          className="input"
          value={taxResidence}
          onChange={(e) => setTaxResidence(e.target.value)}
        >
          {TAX_COUNTRIES.map((c) => (
            <option key={c.code} value={c.code}>{c.label}</option>
          ))}
        </select>
      </div>

      {taxResidence === "US" && (
        <div className="onboardingFieldRow">
          <label className="onboardingFieldLabel">State</label>
          <select
            className="input"
            value={taxState}
            onChange={(e) => setTaxState(e.target.value)}
          >
            <option value="">Select state</option>
            {US_STATES_ONBOARDING.map((s) => (
              <option key={s.code} value={s.code}>{s.name}</option>
            ))}
          </select>
        </div>
      )}

      <div className="onboardingFieldRow">
        <label className="onboardingFieldLabel">Citizenship</label>
        <select
          className="input"
          value={citizenship}
          onChange={(e) => setCitizenship(e.target.value)}
        >
          {TAX_COUNTRIES.map((c) => (
            <option key={c.code} value={c.code}>{c.label}</option>
          ))}
        </select>
      </div>

      <p className="onboardingHint" style={{ marginTop: 8 }}>
        {citizenship !== taxResidence
          ? "Dawo will account for cross-border obligations."
          : taxResidence === "US"
          ? "You'll get short/long-term tracking, state rates, and harvest alerts."
          : taxResidence === "GB"
          ? "You'll get Section 104 pooled cost basis and CGT annual exemption tracking."
          : "You'll get local capital gains rate defaults and gain/loss tracking."}
      </p>

      <div className="onboardingActions">
        <button className="onboardingSkip" onClick={onSkip}>
          Skip for now
        </button>
        <button
          className="btn btnPrimary"
          onClick={handleNext}
          disabled={busy}
          style={{ padding: "11px 28px" }}
        >
          {busy ? "Saving..." : "Next \u2192"}
        </button>
      </div>
    </>
  );
}

// ─────────────────────────────────────────────────────────────
// Step 2 — Connect Portfolio (SnapTrade + CSV)
// ─────────────────────────────────────────────────────────────
function StepConnect({
  onConnected,
  onSkip,
}: {
  onConnected: (method: string) => void;
  onSkip: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [showCsvModal, setShowCsvModal] = useState(false);

  async function handleSnapTrade() {
    setBusy(true);
    setMsg(null);
    try {
      // Persist origin so the callback page knows to route back to onboarding
      // step 2 instead of dropping the user on the dashboard.
      try { sessionStorage.setItem("dawo_snap_return", "onboarding-step-2"); } catch {}
      const res = await snaptradeConnectUrl();
      if (res?.redirect_url) {
        window.location.href = res.redirect_url;
      } else {
        setMsg("Error: No redirect URL received. Please try again.");
        setBusy(false);
      }
    } catch (e: any) {
      setMsg(`Connection error: ${e?.message || "unknown"}`);
      setBusy(false);
    }
  }

  return (
    <>
      <div className="onboardingStepLabel">Step 3 of 4</div>
      <h1 className="onboardingTitle">Connect your portfolio</h1>
      <p className="onboardingSubtitle">
        Link your brokerage or upload a CSV to get portfolio health scores,
        concentration alerts, and AI-powered research on your holdings.
        You can always import later from the top bar.
      </p>

      <div className="onboardingConnectRow">
        <div className="onboardingConnectOption">
          <div className="onboardingConnectMeta">
            <div className="onboardingConnectLabel">Drop a screenshot or CSV</div>
            <div className="onboardingConnectSub">
              Fastest way to try Dawo. Drag in screenshots of your brokerage app — we&apos;ll
              read positions automatically. CSV from any spreadsheet works too.
            </div>
          </div>
          <button
            className="btn btnPrimary"
            onClick={() => setShowCsvModal(true)}
            style={{ flexShrink: 0 }}
          >
            Upload
          </button>
        </div>

        <div className="onboardingConnectOption">
          <div className="onboardingConnectMeta">
            <div className="onboardingConnectLabel">Or connect your broker</div>
            <div className="onboardingConnectSub">Live sync via SnapTrade — Fidelity, Schwab, Vanguard, IBKR, and 400+ brokers</div>
          </div>
          <button
            className="btn"
            onClick={handleSnapTrade}
            disabled={busy}
            style={{ flexShrink: 0 }}
          >
            {busy ? "Connecting..." : "Connect"}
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
            background: msg.includes("rror") ? "rgba(255,80,80,0.08)" : "rgba(106,198,142,0.08)",
            color: msg.includes("rror") ? "#ff9090" : "#7edc9a",
            border: `1px solid ${msg.includes("rror") ? "rgba(255,80,80,0.18)" : "rgba(106,198,142,0.18)"}`,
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

      {showCsvModal && (
        <CsvUploadModal
          busy={false}
          onUpload={async (file: File, mode?: string, accountId?: string | null) => {
            await portfolioImportCsv(file, accountId ?? undefined, mode);
            setShowCsvModal(false);
            setMsg("Portfolio imported successfully!");
            setTimeout(() => onConnected("csv"), 1200);
          }}
          onClose={() => setShowCsvModal(false)}
        />
      )}
    </>
  );
}

// ─────────────────────────────────────────────────────────────
// Step 3 — Ready
// ─────────────────────────────────────────────────────────────
function StepReady({ email, onFinish }: { email: string | null; onFinish: () => void }) {
  return (
    <>
      <div className="onboardingStepLabel">Step 4 of 4</div>
      <h1 className="onboardingTitle">You&apos;re all set{email ? " \u{1F44B}" : "!"}</h1>
      <p className="onboardingSubtitle">
        {email ? `Welcome, ${email.split("@")[0]}.` : "Welcome."}{" "}
        You have <strong>30 days of full Pro access</strong> — unlimited research, AI chat,
        and risk analytics. No credit card needed, no auto-charge. Your AI analysts are ready.
      </p>

      <div className="onboardingReadyGrid">
        <div className="onboardingReadyCard">
          <div className="onboardingReadyIcon">{"\u{1F4AC}"}</div>
          <div className="onboardingReadyTitle">Ask Dawo anything</div>
          <div className="onboardingReadySub">
            Your AI copilot knows your portfolio. Ask about any holding, simulate trades, or get recommendations.
          </div>
        </div>
        <div className="onboardingReadyCard">
          <div className="onboardingReadyIcon">{"\u{1F4CA}"}</div>
          <div className="onboardingReadyTitle">Portfolio intelligence</div>
          <div className="onboardingReadySub">
            Health scores, concentration alerts, sector gaps, and risk analytics — updated daily.
          </div>
        </div>
        <div className="onboardingReadyCard">
          <div className="onboardingReadyIcon">{"\u{1F50D}"}</div>
          <div className="onboardingReadyTitle">Deep research</div>
          <div className="onboardingReadySub">
            Multi-signal analysis on every holding — valuation, forensics, sentiment, sell-side consensus, and more.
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
// Onboarding page — 4 steps (profile → tax → portfolio → ready)
// During beta, all users auto-get 30-day Pro trial.
// ─────────────────────────────────────────────────────────────
function OnboardingPageInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const initialStep = ((): 0 | 1 | 2 | 3 => {
    const v = parseInt(searchParams.get("step") || "", 10);
    return v === 1 || v === 2 || v === 3 ? (v as 1 | 2 | 3) : 0;
  })();
  const [step, setStep] = useState<0 | 1 | 2 | 3>(initialStep);
  const [userId, setUserId] = useState<string | null>(null);
  const [userEmail, setUserEmail] = useState<string | null>(null);
  const [savingProfile, setSavingProfile] = useState(false);

  const [profile, setProfile] = useState<ProfileData>({
    // Default objective populated to match the "We've suggested common defaults"
    // copy and keep the Next button enabled by default. Users can override.
    objective: "Long-term risk-adjusted equity growth",
    riskProfile: "moderate",
    horizonYears: 7,
  });

  useEffect(() => {
    supabase.auth.getSession().then(async ({ data }) => {
      if (!data.session) { router.replace("/login"); return; }
      setUserId(data.session.user.id);
      setUserEmail(data.session.user.email ?? null);

      // Pre-populate from existing goal if user has one (e.g. returning to onboarding)
      try {
        const res = await fetchGoals();
        const goals = res?.goals;
        if (goals && goals.length > 0) {
          const g = goals[0] as any;
          setProfile((prev) => ({
            objective: g.name || g.goal_type || prev.objective,
            riskProfile: g.risk_tolerance || prev.riskProfile,
            horizonYears: g.timeline_years || prev.horizonYears,
          }));
        }
      } catch {
        // Non-blocking — use defaults
      }
    }).catch(() => router.replace("/login"));
  }, [router]);

  async function handleProfileNext() {
    setSavingProfile(true);
    try {
      await userStrategyPlan({
        goalsText: profile.objective,
        goalsJson: { objective: profile.objective },
        riskProfile: profile.riskProfile,
        horizonYears: profile.horizonYears,
        useLlm: false,
      });

      // Auto-create an investment goal based on the profile
      try {
        const { createGoal } = await import("@/lib/client");
        const goalType = profile.objective.toLowerCase().includes("income")
          ? "income"
          : profile.objective.toLowerCase().includes("preserv")
          ? "preservation"
          : profile.objective.toLowerCase().includes("retire")
          ? "retirement"
          : "growth";
        await createGoal({
          name: profile.objective.slice(0, 50),
          goal_type: goalType,
          target_amount: 0,
          timeline_years: profile.horizonYears,
        });
      } catch {
        // Non-blocking
      }
    } catch {
      // Non-blocking — user can update IPS from Settings later
    } finally {
      setSavingProfile(false);
      setStep(1);
    }
  }

  function handleConnectNext() {
    setStep(3);
  }

  async function handleFinish() {
    // Persist to localStorage immediately (fast path for same-device)
    if (userId) markOnboardingDone(userId);

    // Await backend persistence before navigating — prevents re-trigger on next login
    try {
      await Promise.all([
        activateTrial("pro").catch(() => {}),
        updatePreferences({ onboarding_done: true }),
      ]);
    } catch {
      // Non-blocking — localStorage already set as fallback
    }

    router.replace("/");
  }

  const dots: (0 | 1 | 2 | 3)[] = [0, 1, 2, 3];

  return (
    <div className="onboardingPage">
      <div className="onboardingHeader">
        <div className="onboardingBrand">Dawo</div>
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
          <StepProfile
            data={profile}
            onChange={setProfile}
            onNext={handleProfileNext}
            busy={savingProfile}
          />
        )}
        {step === 1 && (
          <StepTaxResidence
            onNext={() => setStep(2)}
            onSkip={() => setStep(2)}
          />
        )}
        {step === 2 && (
          <StepConnect
            onConnected={handleConnectNext}
            onSkip={handleConnectNext}
          />
        )}
        {step === 3 && (
          <StepReady
            email={userEmail}
            onFinish={handleFinish}
          />
        )}
      </div>
    </div>
  );
}

// Suspense wrapper required by Next.js 15 — useSearchParams() inside the inner
// component triggers a CSR bailout during static prerender otherwise.
export default function OnboardingPage() {
  return (
    <Suspense fallback={<div className="onboardingShell" />}>
      <OnboardingPageInner />
    </Suspense>
  );
}
