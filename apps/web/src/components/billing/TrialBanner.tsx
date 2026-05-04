"use client";

import { useEffect, useState } from "react";
import { getUserPlan } from "@/lib/client";
import { supabase } from "@/lib/supabase";

type Plan = {
  tier: string;
  status: string;
  trialing: boolean;
  days_remaining: number | null;
  trial_ends_at: string | null;
};

function dismissKey(uid: string, day: string) {
  return `dawo_trial_banner_${uid}_${day}`;
}

export function TrialBanner({ isDemoSession }: { isDemoSession: boolean }) {
  const [userId, setUserId] = useState<string | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [dismissed, setDismissed] = useState(false);

  useEffect(() => {
    if (isDemoSession) return;
    supabase.auth.getSession().then(({ data }) => {
      setUserId(data?.session?.user?.id || null);
    });
  }, [isDemoSession]);

  useEffect(() => {
    if (isDemoSession || !userId) return;
    getUserPlan().then((res) => {
      if (!res?.ok) return;
      setPlan({
        tier: res.tier,
        status: res.status,
        trialing: res.trialing,
        days_remaining: res.days_remaining,
        trial_ends_at: res.trial_ends_at,
      });
    }).catch(() => {});
  }, [userId, isDemoSession]);

  useEffect(() => {
    if (!userId) return;
    const day = new Date().toISOString().slice(0, 10);
    if (typeof window !== "undefined" && localStorage.getItem(dismissKey(userId, day))) {
      setDismissed(true);
    }
  }, [userId]);

  if (isDemoSession || !plan || !userId || dismissed) return null;

  const days = plan.days_remaining;
  const trialing = plan.trialing && plan.tier !== "starter";
  const expired = !trialing && plan.tier === "starter" && plan.trial_ends_at && days != null && days <= 0;

  if (!trialing && !expired) return null;

  let className = "trialBanner";
  let text = "";
  if (expired) {
    className += " trialBannerExpired";
    text = "Trial expired — upgrade to keep Pro features";
  } else if (days == null) {
    className += " trialBannerInfo";
    text = "Pro trial active";
  } else if (days <= 3) {
    className += " trialBannerWarn";
    text = `Pro trial ends in ${days === 0 ? "today" : `${days} day${days === 1 ? "" : "s"}`}`;
  } else {
    className += " trialBannerInfo";
    text = `Pro trial: ${days} days remaining`;
  }

  const handleDismiss = () => {
    const day = new Date().toISOString().slice(0, 10);
    try { localStorage.setItem(dismissKey(userId, day), "1"); } catch {}
    setDismissed(true);
  };

  return (
    <div className={className}>
      <span className="trialBannerText">{text}</span>
      <a href="/settings#billing" className="trialBannerLink">
        {expired ? "Upgrade" : "Manage billing"}
      </a>
      {!expired && (
        <button onClick={handleDismiss} className="trialBannerDismiss" aria-label="Dismiss for today">✕</button>
      )}
    </div>
  );
}
