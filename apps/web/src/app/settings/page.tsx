"use client";

import "@/app/app.css";
import { Suspense, useEffect, useState, useRef } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { supabase } from "@/lib/supabase";
import {
  brokerConnections as fetchBrokerConnections,
  snaptradeConnectUrl,
  syncBrokerConnection,
  deleteBrokerConnection,
  getUserPlan,
  createCheckoutSession,
  getBillingPortalUrl,
  activateTrial,
  getMe,
  updatePreferences,
  getTaxConfig,
  updateTaxConfig,
  getTaxProfile,
  saveTaxResidence,
  getDerivedTaxRates,
  cancelSubscription,
  deleteAccount,
  downloadMyData,
  listApiKeys,
  createApiKey,
  revokeApiKey,
  type ApiKeyItem,
} from "@/lib/client";
import { BrokerTrustGate, connectWithTrust } from "@/components/onboarding/BrokerTrustGate";
import { ConnectedApps } from "@/components/settings/ConnectedApps";
import type { BrokerConnection } from "@/lib/types";
import { useFormat } from "@/lib/useFormat";
import { useTheme } from "@/lib/useTheme";
import { Icon, type IconName } from "@/components/ui/Icon";

type PlanInfo = {
  tier: string;
  status: string;
  trialing: boolean;
  days_remaining: number | null;
  trial_ends_at: string | null;
};

type SectionKey = "billing" | "account" | "appearance" | "notifications" | "preferences" | "brokers" | "api_keys" | "tax" | "feedback" | "danger";

const TAX_COUNTRIES = [
  { code: "US", label: "United States" }, { code: "GB", label: "United Kingdom" },
  { code: "DE", label: "Germany" }, { code: "FR", label: "France" },
  { code: "NL", label: "Netherlands" }, { code: "IE", label: "Ireland" },
  { code: "IT", label: "Italy" }, { code: "ES", label: "Spain" },
  { code: "BE", label: "Belgium" }, { code: "AT", label: "Austria" },
  { code: "PT", label: "Portugal" }, { code: "SE", label: "Sweden" },
  { code: "DK", label: "Denmark" }, { code: "FI", label: "Finland" },
  { code: "NO", label: "Norway" }, { code: "CH", label: "Switzerland" },
  { code: "PL", label: "Poland" }, { code: "CZ", label: "Czech Republic" },
  { code: "GR", label: "Greece" }, { code: "HU", label: "Hungary" },
  { code: "RO", label: "Romania" }, { code: "LU", label: "Luxembourg" },
  { code: "CA", label: "Canada" }, { code: "AU", label: "Australia" },
  { code: "OTHER", label: "Other" },
];

const US_STATES = [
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

const INCOME_RANGES = [
  { value: "low", label: "Under $50k" },
  { value: "medium", label: "$50k \u2013 $190k" },
  { value: "high", label: "$190k \u2013 $600k" },
  { value: "very_high", label: "Over $600k" },
];

const SECTIONS: { key: SectionKey; label: string; icon: IconName; proOnly?: boolean }[] = [
  { key: "billing", label: "Plan & Billing", icon: "billing" },
  { key: "account", label: "Account", icon: "account" },
  { key: "appearance", label: "Appearance", icon: "appearance" },
  { key: "notifications", label: "Notifications", icon: "bell" },
  { key: "preferences", label: "Region & Currency", icon: "region" },
  { key: "brokers", label: "Broker Connections", icon: "connect" },
  // API Keys removed from the settings nav 2026-08-25. Programmatic access
  // (MCP server, per-user keys) was built for a developer-analyst, not for the
  // customer this product is now aimed at. The routes, the key store and the
  // MCP package all stay in the tree and keep working for anyone holding a key
  // — this unadvertises the surface rather than destroying the work.
  { key: "tax", label: "Tax Settings", icon: "tax" },
  { key: "feedback", label: "Feedback", icon: "dawo" },
  { key: "danger", label: "Advanced", icon: "settings" },
];

function SettingsPageInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { fmtDT } = useFormat();
  const { theme, setTheme } = useTheme();
  const [activeSection, setActiveSection] = useState<SectionKey>("billing");
  const [email, setEmail] = useState<string | null>(null);
  const [connections, setConnections] = useState<BrokerConnection[]>([]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [dataMsg, setDataMsg] = useState<string | null>(null);
  // API keys (MCP/CLI — Pro). mintedKey holds the show-once plaintext.
  const [apiKeys, setApiKeys] = useState<ApiKeyItem[]>([]);
  const [keyBusy, setKeyBusy] = useState(false);
  const [keyMsg, setKeyMsg] = useState<string | null>(null);
  const [keysLocked, setKeysLocked] = useState(false);
  const [newKeyName, setNewKeyName] = useState("");
  const [mintedKey, setMintedKey] = useState<string | null>(null);
  const [keyCopied, setKeyCopied] = useState(false);
  const [revokeTarget, setRevokeTarget] = useState<string | null>(null);
  const [billingMsg, setBillingMsg] = useState<string | null>(null);
  const [plan, setPlan] = useState<PlanInfo | null>(null);
  const [billingBusy, setBillingBusy] = useState(false);
  const [country, setCountry] = useState("US");
  const [currency, setCurrency] = useState("USD");
  const [prefsBusy, setPrefsBusy] = useState(false);
  const [prefsMsg, setPrefsMsg] = useState<string | null>(null);
  const [notifyCadence, setNotifyCadence] = useState<"daily" | "weekly" | "off">("weekly");
  const [notifyDepth, setNotifyDepth] = useState<"concise" | "detailed">("concise");
  const [emailPaused, setEmailPaused] = useState(false);
  const [notifBusy, setNotifBusy] = useState(false);
  const [notifMsg, setNotifMsg] = useState<string | null>(null);
  const [taxJurisdiction, setTaxJurisdiction] = useState("US");
  const [taxFiling, setTaxFiling] = useState("single");
  const [taxFedBracket, setTaxFedBracket] = useState("0.24");
  const [taxStateRate, setTaxStateRate] = useState("0");
  const [taxLtcgRate, setTaxLtcgRate] = useState("0.15");
  const [taxNiit, setTaxNiit] = useState(false);
  const [taxUkBasicRate, setTaxUkBasicRate] = useState("0.10");
  const [taxUkHigherRate, setTaxUkHigherRate] = useState("0.20");
  const [taxUkExempt, setTaxUkExempt] = useState("3000");
  const [taxBusy, setTaxBusy] = useState(false);
  const [taxMsg, setTaxMsg] = useState<string | null>(null);
  const [taxCitizenship, setTaxCitizenship] = useState("US");
  const [taxResidenceCountry, setTaxResidenceCountry] = useState("US");
  const [taxState, setTaxState] = useState("");
  const [taxIncomeBracket, setTaxIncomeBracket] = useState("medium");
  const [taxProfileBusy, setTaxProfileBusy] = useState(false);
  const [taxProfileMsg, setTaxProfileMsg] = useState<string | null>(null);
  const [derivedRates, setDerivedRates] = useState<Record<string, any> | null>(null);
  const [taxAwareEnabled, setTaxAwareEnabled] = useState(true);
  const [showRateOverrides, setShowRateOverrides] = useState(false);

  // Password change state
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [pwBusy, setPwBusy] = useState(false);
  const [pwMsg, setPwMsg] = useState<string | null>(null);

  // Danger zone state
  const [showCancelConfirm, setShowCancelConfirm] = useState(false);
  const [cancelBusy, setCancelBusy] = useState(false);
  const [cancelMsg, setCancelMsg] = useState<string | null>(null);
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false);
  const [deleteInput, setDeleteInput] = useState("");
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [deleteMsg, setDeleteMsg] = useState<string | null>(null);

  // Section refs for scrolling
  const sectionRefs = useRef<Record<SectionKey, HTMLDivElement | null>>({
    billing: null, account: null, appearance: null, notifications: null, preferences: null, brokers: null, api_keys: null, tax: null, feedback: null, danger: null,
  });

  useEffect(() => {
    supabase.auth.getSession().then(({ data }) => {
      if (!data.session) { router.replace("/login"); return; }
      setEmail(data.session.user.email ?? null);
    }).catch(() => router.replace("/login"));
    void loadConnections();
    void loadApiKeys();
    void loadPlan();
    void loadPrefs();
    void loadTaxConfig();
    void loadTaxProfile();
  }, [router]);

  useEffect(() => {
    if (searchParams.get("upgraded") === "1") {
      setBillingMsg("Welcome to Pro! Your subscription is active.");
      window.history.replaceState({}, "", "/settings");
    }
  }, [searchParams]);

  // Deep-link to a section (e.g. the notification bell's gear → ?section=notifications).
  useEffect(() => {
    const target = searchParams.get("section") as SectionKey | null;
    if (!target) return;
    const t = setTimeout(() => {
      setActiveSection(target);
      sectionRefs.current[target]?.scrollIntoView({ behavior: "smooth", block: "start" });
    }, 120); // let the section cards mount before scrolling
    return () => clearTimeout(t);
  }, [searchParams]);

  function scrollToSection(key: SectionKey) {
    setActiveSection(key);
    sectionRefs.current[key]?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  // Track which section is in view for active menu highlight
  useEffect(() => {
    // Skip the initial observation cycle so the default "billing" isn't overwritten
    let initialized = false;
    const observer = new IntersectionObserver(
      (entries) => {
        if (!initialized) { initialized = true; return; }
        for (const entry of entries) {
          if (entry.isIntersecting) {
            const key = entry.target.getAttribute("data-section") as SectionKey | null;
            if (key) setActiveSection(key);
          }
        }
      },
      // root: null = viewport (the page scrolls via <body>, not .settingsContent)
      { root: null, rootMargin: "-20% 0px -60% 0px", threshold: 0 },
    );
    Object.entries(sectionRefs.current).forEach(([, el]) => {
      if (el) observer.observe(el);
    });
    return () => observer.disconnect();
  }, [plan]);

  async function loadPlan() {
    try { const res = await getUserPlan(); setPlan(res); } catch { /* billing may not be enabled */ }
  }

  const COUNTRY_CURRENCY: Record<string, string> = {
    US: "USD", GB: "GBP", DE: "EUR", FR: "EUR", NL: "EUR",
    AT: "EUR", BE: "EUR", IE: "EUR", IT: "EUR", ES: "EUR", PT: "EUR",
    FI: "EUR", LU: "EUR", GR: "EUR", CH: "CHF", CA: "CAD", AU: "AUD",
    NZ: "NZD", JP: "JPY", SG: "SGD", HK: "HKD", IN: "INR", SE: "SEK",
    DK: "DKK", NO: "NOK",
  };
  const COUNTRIES = [
    { code: "US", label: "United States" }, { code: "GB", label: "United Kingdom" },
    { code: "DE", label: "Germany" }, { code: "FR", label: "France" },
    { code: "NL", label: "Netherlands" }, { code: "AT", label: "Austria" },
    { code: "BE", label: "Belgium" }, { code: "IE", label: "Ireland" },
    { code: "IT", label: "Italy" }, { code: "ES", label: "Spain" },
    { code: "PT", label: "Portugal" }, { code: "FI", label: "Finland" },
    { code: "LU", label: "Luxembourg" }, { code: "CH", label: "Switzerland" },
    { code: "CA", label: "Canada" }, { code: "AU", label: "Australia" },
    { code: "NZ", label: "New Zealand" }, { code: "JP", label: "Japan" },
    { code: "SG", label: "Singapore" }, { code: "HK", label: "Hong Kong" },
    { code: "IN", label: "India" }, { code: "SE", label: "Sweden" },
    { code: "DK", label: "Denmark" }, { code: "NO", label: "Norway" },
    { code: "PL", label: "Poland" }, { code: "CZ", label: "Czech Republic" },
    { code: "GR", label: "Greece" }, { code: "HU", label: "Hungary" },
    { code: "RO", label: "Romania" }, { code: "AE", label: "United Arab Emirates" },
    { code: "ZA", label: "South Africa" }, { code: "BR", label: "Brazil" },
    { code: "MX", label: "Mexico" },
  ];
  const CURRENCIES = [
    { code: "USD", label: "USD ($)" }, { code: "EUR", label: "EUR (\u20AC)" },
    { code: "GBP", label: "GBP (\u00A3)" }, { code: "CHF", label: "CHF" },
    { code: "CAD", label: "CAD" }, { code: "AUD", label: "AUD" },
    { code: "NZD", label: "NZD" }, { code: "JPY", label: "JPY" },
    { code: "SGD", label: "SGD" }, { code: "HKD", label: "HKD" },
    { code: "INR", label: "INR" }, { code: "SEK", label: "SEK" },
    { code: "DKK", label: "DKK" }, { code: "NOK", label: "NOK" },
  ];

  async function loadPrefs() {
    try {
      const me = await getMe();
      if (me?.country_code) setCountry(me.country_code);
      if (me?.display_currency) setCurrency(me.display_currency);
      if (me?.notify_cadence) setNotifyCadence(me.notify_cadence);
      if (me?.notify_depth) setNotifyDepth(me.notify_depth);
      if (typeof me?.email_optout === "boolean") setEmailPaused(me.email_optout);
    } catch { /* prefs may not exist yet */ }
  }

  // Notification prefs save immediately on change (no Save button — a calmer,
  // lighter interaction than the Region form). Optimistic local update + PATCH.
  async function saveNotif(patch: { notify_cadence?: "daily" | "weekly" | "off"; notify_depth?: "concise" | "detailed"; email_optout?: boolean }) {
    if (patch.notify_cadence) setNotifyCadence(patch.notify_cadence);
    if (patch.notify_depth) setNotifyDepth(patch.notify_depth);
    if (typeof patch.email_optout === "boolean") setEmailPaused(patch.email_optout);
    setNotifBusy(true); setNotifMsg(null);
    try {
      await updatePreferences(patch);
      setNotifMsg("Saved");
    } catch (e: any) {
      setNotifMsg(`Error: ${e?.message || "unknown"}`);
    } finally { setNotifBusy(false); }
  }

  function handleCountryChange(code: string) {
    setCountry(code);
    if (COUNTRY_CURRENCY[code]) setCurrency(COUNTRY_CURRENCY[code]);
  }

  async function handleSavePrefs() {
    setPrefsBusy(true); setPrefsMsg(null);
    try {
      await updatePreferences({ country_code: country, display_currency: currency });
      setPrefsMsg("Saved!");
    } catch (e: any) {
      setPrefsMsg(`Error: ${e?.message || "unknown"}`);
    } finally { setPrefsBusy(false); }
  }

  async function loadTaxConfig() {
    try {
      const cfg = await getTaxConfig();
      if (cfg.jurisdiction) setTaxJurisdiction(cfg.jurisdiction);
      if (cfg.filing_status) setTaxFiling(cfg.filing_status);
      if (cfg.federal_bracket != null) setTaxFedBracket(String(cfg.federal_bracket));
      if (cfg.state_rate != null) setTaxStateRate(String(cfg.state_rate));
      if (cfg.ltcg_rate != null) setTaxLtcgRate(String(cfg.ltcg_rate));
      setTaxNiit(!!cfg.niit_applies);
      if (cfg.uk_basic_rate != null) setTaxUkBasicRate(String(cfg.uk_basic_rate));
      if (cfg.uk_higher_rate != null) setTaxUkHigherRate(String(cfg.uk_higher_rate));
      if (cfg.uk_annual_exempt != null) setTaxUkExempt(String(cfg.uk_annual_exempt));
      if (cfg.tax_aware_enabled != null) setTaxAwareEnabled(!!cfg.tax_aware_enabled);
      if (cfg.income_bracket) setTaxIncomeBracket(cfg.income_bracket);
    } catch { /* tax config may not exist yet */ }
  }

  async function loadTaxProfile() {
    try {
      const profile = await getTaxProfile();
      if (profile?.citizenship) setTaxCitizenship(profile.citizenship);
      if (profile?.tax_residence) setTaxResidenceCountry(profile.tax_residence);
      if (profile?.state) setTaxState(profile.state);
    } catch { /* may not exist yet */ }
  }

  async function fetchDerivedRates(residence?: string, state?: string, filing?: string, bracket?: string) {
    try {
      const rates = await getDerivedTaxRates({
        tax_residence: residence || taxResidenceCountry,
        state: state ?? taxState,
        filing_status: filing || taxFiling,
        income_bracket: bracket || taxIncomeBracket,
      });
      setDerivedRates(rates);
      // Auto-fill rate fields from derived rates
      if (rates.federal_bracket != null) setTaxFedBracket(String(rates.federal_bracket));
      if (rates.state_rate != null) setTaxStateRate(String(rates.state_rate));
      if (rates.ltcg_rate != null) setTaxLtcgRate(String(rates.ltcg_rate));
      if (rates.niit_applies != null) setTaxNiit(!!rates.niit_applies);
      if (rates.uk_basic_rate != null) setTaxUkBasicRate(String(rates.uk_basic_rate));
      if (rates.uk_higher_rate != null) setTaxUkHigherRate(String(rates.uk_higher_rate));
      if (rates.uk_annual_exempt != null) setTaxUkExempt(String(rates.uk_annual_exempt));
      if (rates.jurisdiction) setTaxJurisdiction(rates.jurisdiction);
    } catch { /* derive not available */ }
  }

  async function handleSaveTaxProfile() {
    setTaxProfileBusy(true); setTaxProfileMsg(null);
    try {
      await saveTaxResidence(taxCitizenship, taxResidenceCountry, taxState || undefined);
      // Also save rate config if Pro
      if (isPro) {
        await updateTaxConfig({
          jurisdiction: taxJurisdiction, filing_status: taxFiling,
          federal_bracket: parseFloat(taxFedBracket) || null,
          state_rate: parseFloat(taxStateRate) || 0,
          ltcg_rate: parseFloat(taxLtcgRate) || 0.15,
          niit_applies: taxNiit,
          uk_basic_rate: parseFloat(taxUkBasicRate) || 0.10,
          uk_higher_rate: parseFloat(taxUkHigherRate) || 0.20,
          uk_annual_exempt: parseFloat(taxUkExempt) || 3000,
          state: taxState || null,
          income_bracket: taxIncomeBracket,
          tax_aware_enabled: taxAwareEnabled,
        });
      }
      setTaxProfileMsg("Tax settings saved.");
    } catch (e: any) {
      setTaxProfileMsg(`Error: ${e?.message || "unknown"}`);
    } finally { setTaxProfileBusy(false); }
  }

  async function handleSaveTaxConfig() {
    setTaxBusy(true); setTaxMsg(null);
    try {
      await updateTaxConfig({
        jurisdiction: taxJurisdiction, filing_status: taxFiling,
        federal_bracket: parseFloat(taxFedBracket) || null,
        state_rate: parseFloat(taxStateRate) || 0,
        ltcg_rate: parseFloat(taxLtcgRate) || 0.15,
        niit_applies: taxNiit,
        uk_basic_rate: parseFloat(taxUkBasicRate) || 0.10,
        uk_higher_rate: parseFloat(taxUkHigherRate) || 0.20,
        uk_annual_exempt: parseFloat(taxUkExempt) || 3000,
        state: taxState || null,
        income_bracket: taxIncomeBracket,
        tax_aware_enabled: taxAwareEnabled,
      });
      setTaxMsg("Tax settings saved.");
    } catch (e: any) {
      setTaxMsg(`Error: ${e?.message || "unknown"}`);
    } finally { setTaxBusy(false); }
  }

  async function handleUpgrade(tier: string, billingPeriod: "monthly" | "annual" = "monthly") {
    setBillingBusy(true);
    try {
      const res = await createCheckoutSession(tier, { billingPeriod });
      if (res.checkout_url) window.location.href = res.checkout_url;
    } catch (e: any) {
      setBillingMsg(`Billing error: ${e?.message || "unknown"}`);
    } finally { setBillingBusy(false); }
  }

  async function handleManageBilling() {
    setBillingBusy(true);
    try {
      const res = await getBillingPortalUrl();
      if (res.portal_url) window.location.href = res.portal_url;
    } catch (e: any) {
      setBillingMsg(`Billing portal error: ${e?.message || "unknown"}`);
    } finally { setBillingBusy(false); }
  }

  async function handleStartTrial(tier: string) {
    setBillingBusy(true);
    try {
      await activateTrial(tier);
      await loadPlan();
      setBillingMsg(`Pro unlocked — free during beta.`);
    } catch (e: any) {
      setBillingMsg(`Trial error: ${e?.message || "unknown"}`);
    } finally { setBillingBusy(false); }
  }

  function tierLabel(tier: string) {
    if (tier === "starter") return "Starter (Free)";
    if (tier === "pro") return "Pro";
    return tier;
  }

  async function loadConnections() {
    try {
      const res = await fetchBrokerConnections();
      setConnections(res.connections ?? []);
    } catch { /* broker integration may not be enabled */ }
  }

  async function loadApiKeys() {
    try {
      const res = await listApiKeys();
      setApiKeys(res.keys ?? []);
      setKeysLocked(false);
    } catch {
      // 403 for Starter (Pro feature) or transient — show the Pro nudge.
      setKeysLocked(true);
    }
  }

  async function handleCreateApiKey() {
    if (keyBusy) return;
    setKeyBusy(true); setKeyMsg(null);
    try {
      const res = await createApiKey(newKeyName.trim() || undefined);
      if (res.ok && res.plaintext) {
        setMintedKey(res.plaintext);
        setKeyCopied(false);
        setNewKeyName("");
        await loadApiKeys();
      } else {
        setKeyMsg(res.error === "key_limit_reached" ? "You've reached the API key limit — revoke one first." : "Error: couldn't create key.");
      }
    } catch {
      setKeyMsg("Error: couldn't create key (Pro required).");
    } finally { setKeyBusy(false); }
  }

  async function handleRevokeApiKey(keyId: string) {
    setKeyBusy(true); setKeyMsg(null);
    try {
      await revokeApiKey(keyId);
      setRevokeTarget(null);
      await loadApiKeys();
    } catch {
      setKeyMsg("Error: couldn't revoke key.");
    } finally { setKeyBusy(false); }
  }

  async function handleSignOut() {
    await supabase.auth.signOut().catch(() => {});
    router.replace("/login");
  }

  async function handleChangePassword() {
    setPwMsg(null);
    if (!currentPassword) { setPwMsg("Error: Please enter your current password."); return; }
    if (newPassword.length < 8) { setPwMsg("Error: New password must be at least 8 characters."); return; }
    if (!/[A-Za-z]/.test(newPassword) || !/[0-9]/.test(newPassword)) { setPwMsg("Error: Password must include both letters and numbers."); return; }
    if (newPassword !== confirmPassword) { setPwMsg("Error: New passwords do not match."); return; }
    if (newPassword === currentPassword) { setPwMsg("Error: New password must be different from current."); return; }

    setPwBusy(true);
    try {
      // Verify current password by re-authenticating
      const { error: signInErr } = await supabase.auth.signInWithPassword({
        email: email || "",
        password: currentPassword,
      });
      if (signInErr) { setPwMsg("Error: Current password is incorrect."); return; }

      // Update to new password
      const { error: updateErr } = await supabase.auth.updateUser({ password: newPassword });
      if (updateErr) { setPwMsg(`Error: ${updateErr.message}`); return; }

      setPwMsg("Password changed successfully.");
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
    } catch (e: any) {
      setPwMsg(`Error: ${e?.message || "Something went wrong."}`);
    } finally {
      setPwBusy(false);
    }
  }

  const [gateOpen, setGateOpen] = useState(false);
  async function startConnect() {
    setBusy(true); setMsg(null);
    try {
      const { redirect_url } = await snaptradeConnectUrl();
      window.location.href = redirect_url;
    } catch (e: any) {
      setMsg(`Failed to connect: ${e?.message || "unknown"}`);
      setBusy(false);
    }
  }
  function handleConnect() { connectWithTrust(() => { void startConnect(); }, () => setGateOpen(true), email); }

  async function handleSync(id: string) {
    setBusy(true); setMsg(null);
    try {
      const res = await syncBrokerConnection(id);
      setMsg(`Synced: ${res.positions_synced} positions, ${res.lots_inserted} new lots.`);
      await loadConnections();
    } catch (e: any) {
      setMsg(`Sync failed: ${e?.message || "unknown"}`);
    } finally { setBusy(false); }
  }

  async function handleDelete(id: string) {
    if (!confirm("Remove this broker connection?")) return;
    setBusy(true); setMsg(null);
    try {
      await deleteBrokerConnection(id);
      setMsg("Connection removed.");
      await loadConnections();
    } catch (e: any) {
      setMsg(`Error: ${e?.message || "unknown"}`);
    } finally { setBusy(false); }
  }

  async function handleCancelSubscription() {
    setCancelBusy(true); setCancelMsg(null);
    try {
      const res = await cancelSubscription();
      if (res.cancel_at) {
        setCancelMsg(`Subscription will end on ${new Date(res.cancel_at).toLocaleDateString()}.`);
      } else {
        setCancelMsg("Subscription cancelled. You're now on the Starter plan.");
      }
      setShowCancelConfirm(false);
      await loadPlan();
    } catch (e: any) {
      setCancelMsg(`Error: ${e?.message || "unknown"}`);
    } finally { setCancelBusy(false); }
  }

  async function handleDeleteAccount() {
    setDeleteBusy(true); setDeleteMsg(null);
    try {
      await deleteAccount("DELETE");
      await supabase.auth.signOut().catch(() => {});
      router.replace("/login");
    } catch (e: any) {
      setDeleteMsg(`Error: ${e?.message || "unknown"}`);
      setDeleteBusy(false);
    }
  }

  const isError = (m: string) =>
    m.startsWith("Sync failed") || m.startsWith("Failed") || m.startsWith("Error") || m.startsWith("Plaid error");

  const isPro = plan && plan.tier === "pro";
  const isCancelled = plan && plan.status === "cancelled";
  const visibleSections = SECTIONS.filter((s) => !s.proOnly || isPro);

  return (
    <>
    <BrokerTrustGate open={gateOpen} who={email} onClose={() => setGateOpen(false)} onContinue={() => { setGateOpen(false); void startConnect(); }} />
    <div className="settingsPage">
      <div className="settingsHeader">
        <a href="/" className="settingsBack">&larr; Back to app</a>
        <h1 className="settingsTitle rd-display">Settings</h1>
      </div>

      <div className="settingsLayout">
        {/* ── Left sidebar nav ── */}
        <nav className="settingsNav">
          {visibleSections.map((s) => (
            <button
              key={s.key}
              className={`settingsNavItem ${activeSection === s.key ? "settingsNavItemActive" : ""}`}
              onClick={() => scrollToSection(s.key)}
            >
              <span className="settingsNavIcon"><Icon name={s.icon} size={16} /></span>
              {s.label}
            </button>
          ))}
        </nav>

        {/* ── Right content ── */}
        <div className="settingsContent">
          {/* ── Plan & Billing ── */}
          {plan && (
            <div
              className="settingsCard"
              data-section="billing"
              ref={(el) => { sectionRefs.current.billing = el; }}
            >
              <h2 className="settingsSectionTitle rd-display">Plan &amp; Billing</h2>
              <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 10 }}>
                <span
                  className="small"
                  style={{
                    padding: "3px 10px", borderRadius: 20, fontWeight: 700,
                    background: isPro ? "var(--accent-bg)" : "var(--card2)",
                    color: isPro ? "var(--accent-text)" : "var(--muted)",
                    border: isPro ? "1px solid var(--accent-border)" : undefined,
                  }}
                >
                  {tierLabel(plan.tier)}
                </span>
                {plan.trialing && plan.days_remaining != null && (
                  <span className="small rd-num" style={{ color: plan.days_remaining <= 3 ? "var(--tone-warn)" : "var(--muted)" }}>
                    Trial: {plan.days_remaining}d left
                  </span>
                )}
                {plan.status === "past_due" && <span className="small" style={{ color: "var(--tone-bad)" }}>Payment past due</span>}
                {isCancelled && <span className="small" style={{ color: "var(--tone-bad)" }}>Cancelled</span>}
              </div>

              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                {plan.tier === "starter" && (
                  <>
                    <button className="btn btnPrimary" onClick={() => void handleStartTrial("pro")} disabled={billingBusy} style={{ fontSize: "0.82rem" }}>
                      Unlock Pro — free in beta
                    </button>
                    <button className="btn" onClick={() => void handleUpgrade("pro")} disabled={billingBusy} style={{ fontSize: "0.82rem" }}>
                      Upgrade to Pro
                    </button>
                  </>
                )}
                {isPro && (
                  <button className="btn" onClick={() => void handleManageBilling()} disabled={billingBusy} style={{ fontSize: "0.82rem" }}>
                    Manage billing
                  </button>
                )}
                <button
                  className="btn"
                  onClick={() => router.push("/settings/wallet")}
                  style={{ fontSize: "0.82rem" }}
                >
                  Wallet & analyses →
                </button>
                {(plan.status === "past_due" || isCancelled) && (
                  <button className="btn btnPrimary" onClick={() => void handleUpgrade("pro")} disabled={billingBusy} style={{ fontSize: "0.82rem" }}>
                    Reactivate
                  </button>
                )}
              </div>
              {billingMsg && (
                <div className="small" style={{ marginTop: 10, color: billingMsg.includes("error") || billingMsg.includes("Error") ? "var(--tone-bad)" : "var(--tone-good)" }}>
                  {billingMsg}
                </div>
              )}

              {/* Cancel subscription — lives in billing (reversible action) */}
              {isPro && !isCancelled && (
                <div style={{ borderTop: "1px solid var(--border-soft)", marginTop: 16, paddingTop: 16 }}>
                  {!showCancelConfirm ? (
                    <button
                      className="btn"
                      onClick={() => setShowCancelConfirm(true)}
                      style={{ fontSize: "0.82rem", color: "var(--tone-warn)", borderColor: "var(--tone-warn-border)" }}
                    >
                      Cancel subscription
                    </button>
                  ) : (
                    <div style={{ padding: 12, background: "var(--tone-warn-bg)", borderRadius: 8 }}>
                      <p className="small" style={{ marginBottom: 8, color: "var(--tone-warn)" }}>
                        Are you sure? You&apos;ll keep Pro access until the end of your billing period, then downgrade to Starter.
                      </p>
                      <div style={{ display: "flex", gap: 8 }}>
                        <button className="btn" onClick={() => void handleCancelSubscription()} disabled={cancelBusy}
                          style={{ fontSize: "0.82rem", color: "var(--tone-warn)", borderColor: "var(--tone-warn-border)" }}>
                          {cancelBusy ? "Cancelling\u2026" : "Yes, cancel"}
                        </button>
                        <button className="btn" onClick={() => setShowCancelConfirm(false)} style={{ fontSize: "0.82rem" }}>
                          Keep Pro
                        </button>
                      </div>
                    </div>
                  )}
                  {cancelMsg && <div className="small" style={{ marginTop: 8, color: cancelMsg.startsWith("Error") ? "var(--tone-bad)" : "var(--tone-good)" }}>{cancelMsg}</div>}
                </div>
              )}
            </div>
          )}

          {/* ── Account ── */}
          <div
            className="settingsCard"
            data-section="account"
            ref={(el) => { sectionRefs.current.account = el; }}
          >
            <h2 className="settingsSectionTitle rd-display">Account</h2>

            {/* Email + Sign out */}
            <div style={{ marginBottom: 20 }}>
              <p className="settingsEmail">{email || "\u2014"}</p>
              <button className="btn" onClick={() => void handleSignOut()} style={{ fontSize: "0.82rem" }}>Sign out</button>
            </div>

            {/* Your data (GDPR / data portability) */}
            <div style={{ borderTop: "1px solid var(--border-soft)", paddingTop: 18, marginBottom: 20 }}>
              <h3 className="rd-sechead" style={{ margin: "0 0 8px", fontSize: "0.9rem", fontWeight: 600, color: "var(--text)" }}>Your data</h3>
              <p className="small settingsMuted" style={{ marginBottom: 10 }}>
                Download everything Dawo stores about you — portfolio, theses, goals, preferences, chat history — as a JSON file.
              </p>
              <button
                className="btn"
                onClick={() => {
                  setDataMsg(null);
                  downloadMyData().catch((e: any) =>
                    setDataMsg(e?.status === 429 ? "Please wait a bit before exporting again." : "Export failed \u2014 please try again."),
                  );
                }}
                style={{ fontSize: "0.82rem" }}
              >
                Download my data
              </button>
              {dataMsg && <div className="small" style={{ marginTop: 8, color: "var(--tone-bad)" }}>{dataMsg}</div>}
            </div>

            {/* Change Password */}
            <div style={{ borderTop: "1px solid var(--border-soft)", paddingTop: 18 }}>
              <h3 className="rd-sechead" style={{ margin: "0 0 12px", fontSize: "0.9rem", fontWeight: 600, color: "var(--text)" }}>Change Password</h3>
              <div style={{ display: "flex", flexDirection: "column", gap: 10, maxWidth: 340 }}>
                <input
                  type="password"
                  className="input"
                  placeholder="Current password"
                  value={currentPassword}
                  onChange={(e) => setCurrentPassword(e.target.value)}
                  autoComplete="current-password"
                />
                <input
                  type="password"
                  className="input"
                  placeholder="New password (min 8 chars, letters + numbers)"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  autoComplete="new-password"
                />
                <input
                  type="password"
                  className="input"
                  placeholder="Confirm new password"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  autoComplete="new-password"
                />
                <button
                  className="btn btnPrimary"
                  onClick={() => void handleChangePassword()}
                  disabled={pwBusy || !currentPassword || !newPassword || !confirmPassword}
                  style={{ fontSize: "0.82rem", alignSelf: "flex-start" }}
                >
                  {pwBusy ? "Changing\u2026" : "Change Password"}
                </button>
              </div>
              {pwMsg && (
                <div className="small" style={{ marginTop: 8, color: pwMsg.startsWith("Error") ? "var(--tone-bad)" : "var(--tone-good)" }}>
                  {pwMsg}
                </div>
              )}
            </div>
          </div>

          {/* ── Appearance ── */}
          <div
            className="settingsCard"
            data-section="appearance"
            ref={(el) => { sectionRefs.current.appearance = el; }}
          >
            <h2 className="settingsSectionTitle rd-display">Appearance</h2>
            <p className="small settingsMuted" style={{ marginBottom: 12 }}>Choose your color theme. System follows your device.</p>
            <div style={{ display: "flex", gap: 12 }}>
              {(["system", "light", "dark"] as const).map((t) => (
                <button
                  key={t}
                  onClick={() => setTheme(t)}
                  className={`settingsThemeBtn${theme === t ? " settingsThemeBtnActive" : ""}`}
                >
                  <span className="settingsThemePreview" data-preview={t} />
                  <span style={{ textTransform: "capitalize" }}>{t}</span>
                </button>
              ))}
            </div>
          </div>

          {/* ── Notifications ── */}
          <div
            className="settingsCard"
            data-section="notifications"
            ref={(el) => { sectionRefs.current.notifications = el; }}
          >
            <h2 className="settingsSectionTitle rd-display">Notifications</h2>
            <p className="small settingsMuted" style={{ marginBottom: 14 }}>
              Dawo only pings you when something material happens to a name you hold or watch &mdash; at most a couple of times a week. Choose how you&rsquo;d like the bigger picture summarized.
            </p>

            {/* Email summary cadence */}
            <div style={{ marginBottom: 16 }}>
              <div className="small settingsMuted" style={{ marginBottom: 6 }}>Email me a summary</div>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                {([["daily", "Daily"], ["weekly", "Weekly"], ["off", "Off"]] as const).map(([v, label]) => (
                  <button
                    key={v}
                    onClick={() => void saveNotif({ notify_cadence: v })}
                    disabled={notifBusy}
                    className={`settingsThemeBtn${notifyCadence === v ? " settingsThemeBtnActive" : ""}`}
                  >
                    <span>{label}</span>
                  </button>
                ))}
              </div>
            </div>

            {/* Depth */}
            <div style={{ marginBottom: 16 }}>
              <div className="small settingsMuted" style={{ marginBottom: 6 }}>Level of detail</div>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                {([["concise", "Concise"], ["detailed", "Detailed"]] as const).map(([v, label]) => (
                  <button
                    key={v}
                    onClick={() => void saveNotif({ notify_depth: v })}
                    disabled={notifBusy || notifyCadence === "off"}
                    className={`settingsThemeBtn${notifyDepth === v ? " settingsThemeBtnActive" : ""}`}
                    style={notifyCadence === "off" ? { opacity: 0.5 } : undefined}
                  >
                    <span>{label}</span>
                  </button>
                ))}
              </div>
              <div className="small settingsMuted" style={{ marginTop: 6, fontSize: "0.72rem" }}>
                Concise &mdash; the headline and the one line that matters. Detailed &mdash; the full Analyst&rsquo;s Note.
              </div>
            </div>

            {/* In-app bell note + pause-all-email */}
            <div style={{ borderTop: "1px solid var(--border-soft, var(--border))", paddingTop: 12, marginTop: 4 }}>
              <label style={{ display: "flex", alignItems: "center", gap: 8, cursor: "pointer" }}>
                <input
                  type="checkbox"
                  checked={emailPaused}
                  onChange={(e) => void saveNotif({ email_optout: e.target.checked })}
                />
                <span className="small">Pause all emails</span>
              </label>
              <div className="small settingsMuted" style={{ marginTop: 8, fontSize: "0.72rem" }}>
                The in-app bell (<Icon name="bell" size={13} style={{ display: "inline", verticalAlign: "middle" }} />) always shows material events on your holdings &mdash; but stays rare, at most ~2 a week. It can&rsquo;t flood you.
              </div>
            </div>

            {notifMsg && <div className="small" style={{ marginTop: 10, color: notifMsg.startsWith("Error") ? "var(--tone-bad)" : "var(--tone-good)" }}>{notifMsg}</div>}
          </div>

          {/* ── Region & Currency ── */}
          <div
            className="settingsCard"
            data-section="preferences"
            ref={(el) => { sectionRefs.current.preferences = el; }}
          >
            <h2 className="settingsSectionTitle rd-display">Region &amp; Currency</h2>
            <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "flex-end" }}>
              <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                <span className="small settingsMuted">Country</span>
                <select value={country} onChange={(e) => handleCountryChange(e.target.value)} className="settingsSelect">
                  {COUNTRIES.map((c) => <option key={c.code} value={c.code}>{c.label}</option>)}
                </select>
              </label>
              <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                <span className="small settingsMuted">Currency</span>
                <select value={currency} onChange={(e) => setCurrency(e.target.value)} className="settingsSelect">
                  {CURRENCIES.map((c) => <option key={c.code} value={c.code}>{c.label}</option>)}
                </select>
              </label>
              <button className="btn btnPrimary" onClick={() => void handleSavePrefs()} disabled={prefsBusy} style={{ fontSize: "0.82rem" }}>
                {prefsBusy ? "Saving\u2026" : "Save"}
              </button>
            </div>
            {prefsMsg && <div className="small" style={{ marginTop: 8, color: prefsMsg.startsWith("Error") ? "var(--tone-bad)" : "var(--tone-good)" }}>{prefsMsg}</div>}
          </div>

          {/* ── Broker Connections ── */}
          <div
            className="settingsCard"
            data-section="brokers"
            ref={(el) => { sectionRefs.current.brokers = el; }}
          >
            <h2 className="settingsSectionTitle rd-display">Broker Connections</h2>
            <ConnectedApps />
            <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", marginBottom: 10 }}>
              <button className="btn btnPrimary" onClick={() => void handleConnect()} disabled={busy} style={{ fontSize: "0.82rem" }}>
                Connect Brokerage
              </button>
              <span className="small settingsMuted">Fidelity, Vanguard, Schwab + more</span>
            </div>

            {connections.length > 0 ? (
              <div className="brokerConnectedList">
                {connections.map((bc) => (
                  <div key={bc.connection_id} className="brokerConnectedRow">
                    <span className="brokerConnectedName">{bc.display_name || bc.plaid_institution_name || bc.account_id}</span>
                    <span className="brokerStatusDot" style={{ background: bc.status === "active" ? "var(--tone-good)" : bc.status === "error" ? "var(--tone-bad)" : "var(--muted)" }} />
                    <span className="small settingsMuted">
                      {bc.status === "error" && bc.last_error ? bc.last_error.slice(0, 40) : bc.last_sync_at ? fmtDT(bc.last_sync_at) : "never synced"}
                    </span>
                    <button className="btn" onClick={() => void handleSync(bc.connection_id)} disabled={busy} style={{ padding: "2px 8px", fontSize: "0.75rem" }}>Sync</button>
                    <button className="btn" onClick={() => void handleDelete(bc.connection_id)} disabled={busy} style={{ padding: "2px 8px", fontSize: "0.75rem", color: "var(--tone-bad)" }}>&times;</button>
                  </div>
                ))}
              </div>
            ) : (
              <p className="small settingsMuted">No broker accounts connected.</p>
            )}
            {msg && <div className="small" style={{ marginTop: 8, color: isError(msg) ? "var(--tone-bad)" : "var(--tone-good)" }}>{msg}</div>}
          </div>

          {/* ── API Keys (MCP / CLI — Pro) ── */}
          <div
            className="settingsCard"
            data-section="api_keys"
            ref={(el) => { sectionRefs.current.api_keys = el; }}
          >
            <h2 className="settingsSectionTitle rd-display">API Keys</h2>
            {keysLocked ? (
              <div>
                <p className="small settingsMuted" style={{ marginBottom: 8 }}>
                  Use Dawo&apos;s research tools from Claude Desktop, Cursor, or any MCP host. API keys are a Pro feature.
                </p>
                <a href="/pricing" className="btn btnPrimary" style={{ fontSize: "0.82rem", textDecoration: "none" }}>Upgrade to Pro</a>
              </div>
            ) : (
              <>
                <p className="small settingsMuted" style={{ marginBottom: 10 }}>
                  Connect Dawo to Claude Desktop or any MCP host. Create a key, then set it as <code>DAWO_API_KEY</code> in your MCP config. Treat it like a password — it grants access to your Pro tools.
                </p>

                {mintedKey && (
                  <div style={{ marginBottom: 12, padding: "10px 12px", borderRadius: 10, background: "var(--tone-good-bg)", border: "1px solid var(--tone-good-border)" }}>
                    <div className="small" style={{ marginBottom: 6, color: "var(--tone-good)", fontWeight: 600 }}>Key created — copy it now, it won&apos;t be shown again.</div>
                    <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                      <code style={{ flex: 1, minWidth: 200, padding: "6px 8px", borderRadius: 6, background: "var(--input-bg, var(--bg))", border: "1px solid var(--border)", fontSize: "0.78rem", wordBreak: "break-all" }}>{mintedKey}</code>
                      <button className="btn" style={{ fontSize: "0.78rem" }} onClick={() => { navigator.clipboard?.writeText(mintedKey).then(() => setKeyCopied(true)).catch(() => {}); }}>{keyCopied ? "Copied!" : "Copy"}</button>
                      <button className="btn btnPrimary" style={{ fontSize: "0.78rem" }} onClick={() => { setMintedKey(null); setKeyCopied(false); }}>Done</button>
                    </div>
                  </div>
                )}

                {apiKeys.length > 0 ? (
                  <div className="brokerConnectedList">
                    {apiKeys.map((k) => (
                      <div key={k.key_id} className="brokerConnectedRow">
                        <span className="brokerConnectedName">{k.name || "API key"}</span>
                        <code className="small settingsMuted">{k.prefix + "…"}</code>
                        <span className="small settingsMuted">{k.last_used_at ? `used ${fmtDT(k.last_used_at)}` : k.created_at ? `created ${fmtDT(k.created_at)}` : ""}</span>
                        <button className="btn" onClick={() => setRevokeTarget(k.key_id)} disabled={keyBusy} style={{ padding: "2px 8px", fontSize: "0.75rem", color: "var(--tone-bad)" }}>Revoke</button>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="small settingsMuted">No API keys yet.</p>
                )}

                {revokeTarget && (
                  <div style={{ marginTop: 10, padding: "10px 12px", borderRadius: 10, background: "var(--tone-bad-bg)", border: "1px solid var(--tone-bad-border)" }}>
                    <div className="small" style={{ marginBottom: 6, color: "var(--tone-bad)" }}>Revoke this key? Any MCP host or script using it stops working immediately.</div>
                    <div style={{ display: "flex", gap: 8 }}>
                      <button className="btn" style={{ fontSize: "0.78rem", color: "var(--tone-bad)" }} onClick={() => void handleRevokeApiKey(revokeTarget)} disabled={keyBusy}>Revoke</button>
                      <button className="btn" style={{ fontSize: "0.78rem" }} onClick={() => setRevokeTarget(null)}>Cancel</button>
                    </div>
                  </div>
                )}

                <div style={{ display: "flex", gap: 8, alignItems: "flex-end", marginTop: 12, flexWrap: "wrap" }}>
                  <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                    <span className="small settingsMuted">Key name (optional)</span>
                    <input value={newKeyName} onChange={(e) => setNewKeyName(e.target.value)} placeholder="e.g. Claude Desktop" className="settingsSelect" />
                  </label>
                  <button className="btn btnPrimary" onClick={() => void handleCreateApiKey()} disabled={keyBusy} style={{ fontSize: "0.82rem" }}>{keyBusy ? "Creating…" : "Create key"}</button>
                </div>
                {keyMsg && <div className="small" style={{ marginTop: 8, color: keyMsg.startsWith("Error") ? "var(--tone-bad)" : "var(--tone-good)" }}>{keyMsg}</div>}
              </>
            )}
          </div>

          {/* ── Tax Profile (all tiers) ── */}
          <div
            className="settingsCard"
            data-section="tax"
            ref={(el) => { sectionRefs.current.tax = el; }}
          >
            <h2 className="settingsSectionTitle rd-display">Tax Settings</h2>

            {/* Tax Profile — free for all tiers */}
            <p className="small settingsMuted" style={{ marginBottom: 12 }}>
              Set your residence so Dawo can classify each account correctly.
            </p>
            <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "flex-end", marginBottom: 12 }}>
              <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                <span className="small settingsMuted">Residence</span>
                <select value={taxResidenceCountry} onChange={(e) => { setTaxResidenceCountry(e.target.value); if (isPro) void fetchDerivedRates(e.target.value, taxState); }} className="settingsSelect">
                  {TAX_COUNTRIES.map((c) => <option key={c.code} value={c.code}>{c.label}</option>)}
                </select>
              </label>
              {taxResidenceCountry === "US" && (
                <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                  <span className="small settingsMuted">State</span>
                  <select value={taxState} onChange={(e) => { setTaxState(e.target.value); if (isPro) void fetchDerivedRates(undefined, e.target.value); }} className="settingsSelect">
                    <option value="">Select state</option>
                    {US_STATES.map((s) => <option key={s.code} value={s.code}>{s.name}</option>)}
                  </select>
                </label>
              )}
              <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                <span className="small settingsMuted">Citizenship</span>
                <select value={taxCitizenship} onChange={(e) => setTaxCitizenship(e.target.value)} className="settingsSelect">
                  {TAX_COUNTRIES.map((c) => <option key={c.code} value={c.code}>{c.label}</option>)}
                </select>
              </label>
            </div>

            {/* Rate configuration — Pro only */}
            {isPro && (
              <>
                <div style={{ borderTop: "1px solid var(--border-soft, #333)", margin: "16px 0", opacity: 0.5 }} />
                <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 8 }}>
                  <h3 className="rd-sechead" style={{ fontSize: "0.95rem", color: "var(--text)", margin: 0 }}>Rate Configuration</h3>
                  <label style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer", marginLeft: "auto" }}>
                    <span className="small settingsMuted">Enable</span>
                    <input type="checkbox" checked={taxAwareEnabled} onChange={(e) => setTaxAwareEnabled(e.target.checked)} />
                  </label>
                </div>

                {taxAwareEnabled && (
                  <>
                    {/* US-specific configuration */}
                    {taxResidenceCountry === "US" && (
                      <>
                        <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "flex-end", marginBottom: 12 }}>
                          <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                            <span className="small settingsMuted">Filing status</span>
                            <select value={taxFiling} onChange={(e) => { setTaxFiling(e.target.value); void fetchDerivedRates(undefined, undefined, e.target.value, undefined); }} className="settingsSelect">
                              <option value="single">Single</option>
                              <option value="married_joint">Married filing jointly</option>
                              <option value="married_separate">Married filing separately</option>
                              <option value="head_of_household">Head of household</option>
                            </select>
                          </label>
                          <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                            <span className="small settingsMuted">Income range</span>
                            <select value={taxIncomeBracket} onChange={(e) => { setTaxIncomeBracket(e.target.value); void fetchDerivedRates(undefined, undefined, undefined, e.target.value); }} className="settingsSelect">
                              {INCOME_RANGES.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
                            </select>
                          </label>
                        </div>

                        {derivedRates && (
                          <div style={{ padding: "10px 14px", background: "var(--accent-bg)", borderRadius: 8, border: "1px solid var(--accent-border)", marginBottom: 12 }}>
                            <div style={{ display: "flex", gap: 16, flexWrap: "wrap", fontSize: "0.82rem" }}>
                              <span>Federal: <strong className="rd-num">{(Number(derivedRates.federal_bracket || 0) * 100).toFixed(1)}%</strong></span>
                              <span>Long-term: <strong className="rd-num">{(Number(derivedRates.ltcg_rate || 0) * 100).toFixed(1)}%</strong></span>
                              <span>State: <strong className="rd-num">{(Number(derivedRates.state_rate || 0) * 100).toFixed(1)}%</strong></span>
                              <span>NIIT (3.8%): <strong>{derivedRates.niit_applies ? "Yes" : "No"}</strong></span>
                            </div>
                            <div style={{ display: "flex", gap: 16, flexWrap: "wrap", fontSize: "0.78rem", marginTop: 6, color: "var(--muted)" }}>
                              <span className="rd-num">Effective short-term: {(Number(derivedRates.effective_stcg || 0) * 100).toFixed(1)}%</span>
                              <span className="rd-num">Effective long-term: {(Number(derivedRates.effective_ltcg || 0) * 100).toFixed(1)}%</span>
                            </div>
                          </div>
                        )}

                        <button className="small" onClick={() => setShowRateOverrides(!showRateOverrides)} style={{ background: "none", border: "none", color: "var(--accent)", cursor: "pointer", padding: 0, marginBottom: 8 }}>
                          {showRateOverrides ? "Hide custom overrides" : "Customize rates"}
                        </button>

                        {showRateOverrides && (
                          <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "flex-end", marginBottom: 8, padding: "10px", background: "var(--bg-inset)", borderRadius: 6 }}>
                            <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                              <span className="small settingsMuted">Federal rate</span>
                              <input type="number" step="0.01" min="0" max="0.5" value={taxFedBracket} onChange={(e) => setTaxFedBracket(e.target.value)} className="settingsSelect" style={{ minWidth: 80 }} />
                            </label>
                            <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                              <span className="small settingsMuted">State rate</span>
                              <input type="number" step="0.001" min="0" max="0.15" value={taxStateRate} onChange={(e) => setTaxStateRate(e.target.value)} className="settingsSelect" style={{ minWidth: 80 }} />
                            </label>
                            <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                              <span className="small settingsMuted">Long-term rate</span>
                              <input type="number" step="0.01" min="0" max="0.3" value={taxLtcgRate} onChange={(e) => setTaxLtcgRate(e.target.value)} className="settingsSelect" style={{ minWidth: 80 }} />
                            </label>
                            <label style={{ display: "flex", flexDirection: "column", gap: 4, cursor: "pointer" }}>
                              <span className="small settingsMuted">NIIT surcharge</span>
                              <div style={{ display: "flex", alignItems: "center", gap: 6, padding: "6px 0" }}>
                                <input type="checkbox" checked={taxNiit} onChange={(e) => setTaxNiit(e.target.checked)} />
                                <span className="small">{taxNiit ? "Yes" : "No"}</span>
                              </div>
                            </label>
                          </div>
                        )}
                      </>
                    )}

                    {/* UK-specific configuration */}
                    {taxResidenceCountry === "GB" && (
                      <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "flex-end", marginBottom: 8 }}>
                        <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                          <span className="small settingsMuted">Basic rate</span>
                          <input type="number" step="0.01" min="0" max="1" value={taxUkBasicRate} onChange={(e) => setTaxUkBasicRate(e.target.value)} className="settingsSelect" style={{ minWidth: 80 }} />
                        </label>
                        <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                          <span className="small settingsMuted">Higher rate</span>
                          <input type="number" step="0.01" min="0" max="1" value={taxUkHigherRate} onChange={(e) => setTaxUkHigherRate(e.target.value)} className="settingsSelect" style={{ minWidth: 80 }} />
                        </label>
                        <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                          <span className="small settingsMuted">Annual exempt amount</span>
                          <input type="number" step="100" min="0" value={taxUkExempt} onChange={(e) => setTaxUkExempt(e.target.value)} className="settingsSelect" style={{ minWidth: 100 }} />
                        </label>
                        <div style={{ fontSize: "0.72rem", color: "var(--muted)", maxWidth: 280 }}>
                          Section 104 pooled cost basis. Year runs Apr 6 to Apr 5.
                        </div>
                      </div>
                    )}

                    {/* Other countries — show derived info if available */}
                    {taxResidenceCountry !== "US" && taxResidenceCountry !== "GB" && (
                      <div style={{ marginBottom: 8 }}>
                        {derivedRates && derivedRates.label ? (
                          <div style={{ padding: "10px 14px", background: "var(--accent-bg)", borderRadius: 8, border: "1px solid var(--accent-border)", marginBottom: 10 }}>
                            <div style={{ fontSize: "0.85rem" }}>
                              <strong className="rd-num">{(Number(derivedRates.cgt_rate || derivedRates.ltcg_rate || 0) * 100).toFixed(1)}%</strong>
                              <span className="small settingsMuted" style={{ marginLeft: 8 }}>{derivedRates.label}</span>
                            </div>
                            {derivedRates.exemption > 0 && (
                              <div className="small settingsMuted" style={{ marginTop: 4 }}>
                                Annual exemption: {derivedRates.exemption.toLocaleString()}
                              </div>
                            )}
                            {derivedRates.note && (
                              <div className="small settingsMuted" style={{ marginTop: 4, fontStyle: "italic" }}>{derivedRates.note}</div>
                            )}
                          </div>
                        ) : (
                          <p className="small settingsMuted">No pre-filled defaults for this country. Enter your rates below.</p>
                        )}
                        <div style={{ display: "flex", gap: 12, flexWrap: "wrap", alignItems: "flex-end" }}>
                          <label style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                            <span className="small settingsMuted">Gains rate</span>
                            <input type="number" step="0.01" min="0" max="1" value={taxLtcgRate} onChange={(e) => setTaxLtcgRate(e.target.value)} className="settingsSelect" style={{ minWidth: 80 }} />
                          </label>
                        </div>
                      </div>
                    )}

                    <p className="small settingsMuted" style={{ marginBottom: 8, fontStyle: "italic" }}>
                      Approximate defaults from public rate schedules. Consult a professional for your situation.
                    </p>
                  </>
                )}
              </>
            )}
            <div style={{ display: "flex", gap: 8, marginTop: 12 }}>
              <button className="btn btnPrimary" onClick={() => void handleSaveTaxProfile()} disabled={taxProfileBusy} style={{ fontSize: "0.82rem" }}>
                {taxProfileBusy ? "Saving\u2026" : "Save Tax Settings"}
              </button>
            </div>
            {taxProfileMsg && <div className="small" style={{ marginTop: 8, color: taxProfileMsg.startsWith("Error") ? "var(--tone-bad)" : "var(--tone-good)" }}>{taxProfileMsg}</div>}

            {!isPro && (
              <>
                <div style={{ borderTop: "1px solid var(--border-soft, #333)", margin: "16px 0", opacity: 0.5 }} />
                <div style={{ padding: "12px 16px", background: "var(--accent-bg)", borderRadius: 8, border: "1px solid var(--accent-border)" }}>
                  <p className="small" style={{ color: "var(--text-secondary)", margin: 0 }}>
                    Upgrade to Pro for rate configuration, gain/loss tracking, and harvesting estimates.
                  </p>
                </div>
              </>
            )}
          </div>

          {/* ── Feedback ── */}
          <div
            className="settingsCard"
            data-section="feedback"
            ref={(el) => { sectionRefs.current.feedback = el; }}
          >
            <h2 className="settingsSectionTitle rd-display">Feedback</h2>
            <p className="small settingsMuted" style={{ marginBottom: 12 }}>
              Bug, suggestion, or just want to share what&apos;s working? We read every message.
            </p>
            <a href="/contact" className="btn" style={{ display: "inline-block", textDecoration: "none", fontSize: "0.82rem" }}>
              Send feedback &rarr;
            </a>
          </div>

          {/* ── Advanced ── */}
          <div
            className="settingsCard"
            data-section="danger"
            ref={(el) => { sectionRefs.current.danger = el; }}
          >
            <h2 className="settingsSectionTitle rd-display">Advanced</h2>
            {!showDeleteConfirm ? (
              <button
                className="btn"
                onClick={() => setShowDeleteConfirm(true)}
                style={{ fontSize: "0.82rem", color: "var(--tone-bad)", borderColor: "var(--tone-bad-border)" }}
              >
                Delete account
              </button>
            ) : (
              <div style={{ padding: 12, background: "var(--tone-bad-bg)", borderRadius: 8 }}>
                <p className="small" style={{ marginBottom: 8, color: "var(--tone-bad)" }}>
                  This will permanently delete your account and all data. This action cannot be undone.
                </p>
                <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                  <input
                    type="text"
                    value={deleteInput}
                    onChange={(e) => setDeleteInput(e.target.value)}
                    placeholder='Type "DELETE" to confirm'
                    className="settingsSelect"
                    style={{ minWidth: 180, borderColor: "var(--tone-bad-border)" }}
                  />
                  <button
                    className="btn"
                    onClick={() => void handleDeleteAccount()}
                    disabled={deleteBusy || deleteInput !== "DELETE"}
                    style={{
                      fontSize: "0.82rem",
                      color: "#fff",
                      background: deleteInput === "DELETE" ? "var(--tone-bad)" : "var(--tone-bad-bg)",
                      borderColor: "transparent",
                      opacity: deleteInput === "DELETE" ? 1 : 0.5,
                    }}
                  >
                    {deleteBusy ? "Deleting\u2026" : "Delete permanently"}
                  </button>
                  <button className="btn" onClick={() => { setShowDeleteConfirm(false); setDeleteInput(""); }} style={{ fontSize: "0.82rem" }}>
                    Cancel
                  </button>
                </div>
              </div>
            )}
            {deleteMsg && <div className="small" style={{ marginTop: 8, color: "var(--tone-bad)" }}>{deleteMsg}</div>}
          </div>
        </div>
      </div>

      {/* Footer */}
      <div className="settingsFooter">
        <a href="/privacy" className="settingsMuted small">Privacy Policy</a>
        <span className="settingsMuted small" style={{ margin: "0 8px" }}>&middot;</span>
        <a href="/terms" className="settingsMuted small">Terms of Service</a>
        <span className="settingsMuted small" style={{ margin: "0 8px" }}>&middot;</span>
        <a href="/contact" className="settingsMuted small">Contact</a>
      </div>
    </div>
    </>
  );
}

export default function SettingsPage() {
  return (
    <Suspense fallback={<div className="settingsPage" style={{ padding: 40, textAlign: "center", color: "var(--muted)" }}>Loading settings...</div>}>
      <SettingsPageInner />
    </Suspense>
  );
}
