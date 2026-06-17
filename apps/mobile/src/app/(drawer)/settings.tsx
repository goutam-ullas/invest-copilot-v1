/**
 * Settings (mobile) — account, appearance, legal, about, and the destructive
 * delete-account flow. App-Store prerequisite (a discoverable account surface
 * with sign-out + delete-account + privacy links). Phase: mobile parity v2.
 */
import { useState, useEffect } from "react";
import { ScrollView, View, Pressable, TextInput, Linking, ActivityIndicator, Switch } from "react-native";
import Constants from "expo-constants";
import { useQuery } from "@tanstack/react-query";
import * as LocalAuthentication from "expo-local-authentication";
import * as SecureStore from "expo-secure-store";
import {
  deleteAccount, getTaxUnrealized, getTaxHarvestCandidates,
  snaptradeConnectUrl, sendFeedback, getMe, updatePreferences,
} from "@dawo/core";
import * as WebBrowser from "expo-web-browser";
import { radius, space } from "@dawo/tokens";
import { Screen, Section, Card, Txt, Pill, Button, useTheme } from "../../ui";
import { useThemeMode } from "../../theme/ThemeProvider";
import { useAuth } from "../../auth/AuthProvider";
import { money } from "../../lib/verdict";

const MODES = [
  { key: "system" as const, label: "System" },
  { key: "light" as const, label: "Light" },
  { key: "dark" as const, label: "Dark" },
];

export default function Settings() {
  const t = useTheme();
  const { session, signOut } = useAuth();
  const { mode, setMode } = useThemeMode();
  const [confirmText, setConfirmText] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [delMsg, setDelMsg] = useState<string | null>(null);
  const [biometricAvailable, setBiometricAvailable] = useState(false);
  const [biometricEnabled, setBiometricEnabled] = useState(false);
  const version = Constants.expoConfig?.version ?? "1.0.0";

  useEffect(() => {
    (async () => {
      const compatible = await LocalAuthentication.hasHardwareAsync();
      const enrolled = await LocalAuthentication.isEnrolledAsync();
      setBiometricAvailable(compatible && enrolled);
      const stored = await SecureStore.getItemAsync("dawo_biometric_lock");
      setBiometricEnabled(stored === "1");
    })();
  }, []);

  async function toggleBiometric(val: boolean) {
    if (val) {
      const result = await LocalAuthentication.authenticateAsync({
        promptMessage: "Enable biometric unlock",
      });
      if (result.success) {
        await SecureStore.setItemAsync("dawo_biometric_lock", "1");
        setBiometricEnabled(true);
      }
    } else {
      await SecureStore.setItemAsync("dawo_biometric_lock", "0");
      setBiometricEnabled(false);
    }
  }

  async function handleDelete() {
    if (confirmText !== "DELETE" || deleting) return;
    setDeleting(true);
    setDelMsg(null);
    try {
      const r = await deleteAccount("DELETE");
      if (r.ok) {
        await signOut(); // the root auth gate redirects to /login
      } else {
        setDelMsg("Couldn't delete the account. Try again or contact support.");
      }
    } catch {
      setDelMsg("Couldn't delete the account. Try again or contact support.");
    } finally {
      setDeleting(false);
    }
  }

  return (
    <Screen edges={[]}>
      <ScrollView contentContainerStyle={{ padding: space.lg, gap: space.md }}>
        {/* title now lives in the top bar */}
        {/* Account */}
        <Section title="Account">
          <Card>
            <Txt variant="caption" tone="muted">Signed in as</Txt>
            <Txt weight="700">{session?.user?.email ?? "—"}</Txt>
            <View style={{ marginTop: space.md }}>
              <Button title="Sign out" variant="secondary" onPress={() => void signOut()} />
            </View>
          </Card>
        </Section>

        {/* Appearance */}
        <Section title="Appearance">
          <Card>
            <View style={{ flexDirection: "row", gap: 8 }}>
              {MODES.map((m) => {
                const active = mode === m.key;
                return (
                  <Pressable
                    key={m.key}
                    onPress={() => setMode(m.key)}
                    style={{
                      flex: 1, alignItems: "center", paddingVertical: 10, borderRadius: radius.md,
                      backgroundColor: active ? t.accent : t.card2,
                      borderWidth: 1, borderColor: active ? t.accent : t.border,
                    }}
                  >
                    <Txt weight="700" style={{ color: active ? "#fff" : t.text }}>{m.label}</Txt>
                  </Pressable>
                );
              })}
            </View>
          </Card>
        </Section>

        {/* Notifications */}
        <NotificationsSection theme={t} />

        {/* Security */}
        {biometricAvailable ? (
          <Section title="Security">
            <Card>
              <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center" }}>
                <View>
                  <Txt weight="700">Biometric unlock</Txt>
                  <Txt variant="caption" tone="muted">Require Face ID / Touch ID after 5 min</Txt>
                </View>
                <Switch
                  value={biometricEnabled}
                  onValueChange={toggleBiometric}
                  trackColor={{ true: t.accent, false: t.bgInset }}
                />
              </View>
            </Card>
          </Section>
        ) : null}

        {/* Broker connect */}
        <Section title="Broker">
          <Card>
            <Txt weight="700" style={{ marginBottom: 4 }}>Connect a broker</Txt>
            <Txt variant="caption" tone="muted" style={{ marginBottom: 10 }}>
              Link your brokerage via SnapTrade to auto-sync holdings.
            </Txt>
            <Button
              title="Connect broker"
              onPress={async () => {
                try {
                  const res = await snaptradeConnectUrl();
                  if (res.redirect_url) {
                    await WebBrowser.openBrowserAsync(res.redirect_url);
                  }
                } catch { /* best-effort */ }
              }}
            />
          </Card>
        </Section>

        {/* Tax */}
        <TaxSection theme={t} />

        {/* Feedback */}
        <FeedbackSection theme={t} />

        {/* Legal */}
        <Section title="Legal">
          <Card>
            <Pressable onPress={() => Linking.openURL("https://dawo.ai/privacy")} style={{ paddingVertical: 8 }}>
              <Txt tone="accent">Privacy Policy</Txt>
            </Pressable>
            <Pressable onPress={() => Linking.openURL("https://dawo.ai/terms")} style={{ paddingVertical: 8 }}>
              <Txt tone="accent">Terms of Service</Txt>
            </Pressable>
          </Card>
        </Section>

        {/* About */}
        <Section title="About">
          <Card>
            <Txt tone="muted">Dawo · v{version}</Txt>
          </Card>
        </Section>

        {/* Danger zone */}
        <Section title="Danger zone">
          <Card>
            <Txt weight="700" tone="bad">Delete account</Txt>
            <Txt variant="caption" tone="muted" style={{ marginTop: 4 }}>
              Permanently deletes your account and all data. This cannot be undone. Type DELETE to confirm.
            </Txt>
            <TextInput
              value={confirmText}
              onChangeText={setConfirmText}
              placeholder="DELETE"
              placeholderTextColor={t.muted}
              autoCapitalize="characters"
              autoCorrect={false}
              style={{
                marginTop: 10, padding: 10, borderRadius: radius.md, borderWidth: 1,
                borderColor: t.border, backgroundColor: t.bgInset, color: t.text,
              }}
            />
            <View style={{ marginTop: 10 }}>
              <Button
                title={deleting ? "Deleting…" : "Delete my account"}
                variant="secondary"
                disabled={confirmText !== "DELETE" || deleting}
                onPress={() => void handleDelete()}
              />
            </View>
            {delMsg ? <Txt variant="caption" tone="bad" style={{ marginTop: 8 }}>{delMsg}</Txt> : null}
          </Card>
        </Section>
      </ScrollView>
    </Screen>
  );
}

const CADENCES = [
  { key: "daily" as const, label: "Daily" },
  { key: "weekly" as const, label: "Weekly" },
  { key: "off" as const, label: "Off" },
];
const DEPTHS = [
  { key: "concise" as const, label: "Concise" },
  { key: "detailed" as const, label: "Detailed" },
];

/**
 * Notification preferences — parity with web Settings → Notifications.
 * The rare in-app bell alerts stay always-on + capped; the user controls the
 * email SUMMARY cadence + depth. Saves on tap (optimistic), same
 * /auth/preferences endpoint as web.
 */
function NotificationsSection({ theme: t }: { theme: ReturnType<typeof useTheme> }) {
  const [cadence, setCadence] = useState<"daily" | "weekly" | "off">("weekly");
  const [depth, setDepth] = useState<"concise" | "detailed">("concise");
  const [emailPaused, setEmailPaused] = useState(false);

  const meQ = useQuery({ queryKey: ["me", "notify-prefs"], queryFn: () => getMe() });
  useEffect(() => {
    const me = meQ.data;
    if (!me) return;
    if (me.notify_cadence) setCadence(me.notify_cadence);
    if (me.notify_depth) setDepth(me.notify_depth);
    if (typeof me.email_optout === "boolean") setEmailPaused(me.email_optout);
  }, [meQ.data]);

  async function save(patch: {
    notify_cadence?: "daily" | "weekly" | "off";
    notify_depth?: "concise" | "detailed";
    email_optout?: boolean;
  }) {
    if (patch.notify_cadence) setCadence(patch.notify_cadence);
    if (patch.notify_depth) setDepth(patch.notify_depth);
    if (typeof patch.email_optout === "boolean") setEmailPaused(patch.email_optout);
    try { await updatePreferences(patch); } catch { /* best-effort; optimistic UI */ }
  }

  return (
    <Section title="Notifications">
      <Card>
        <Txt variant="caption" tone="muted" style={{ marginBottom: space.md }}>
          Dawo only pings you when something material happens to a name you hold or watch — at most a couple of times a week. Choose how to get the bigger picture.
        </Txt>

        <Txt variant="caption" tone="muted" style={{ marginBottom: 6 }}>Email me a summary</Txt>
        <View style={{ flexDirection: "row", gap: 8, marginBottom: space.md }}>
          {CADENCES.map((c) => {
            const active = cadence === c.key;
            return (
              <Pressable
                key={c.key}
                onPress={() => void save({ notify_cadence: c.key })}
                style={{
                  flex: 1, alignItems: "center", paddingVertical: 10, borderRadius: radius.md,
                  backgroundColor: active ? t.accent : t.card2,
                  borderWidth: 1, borderColor: active ? t.accent : t.border,
                }}
              >
                <Txt weight="700" style={{ color: active ? "#fff" : t.text }}>{c.label}</Txt>
              </Pressable>
            );
          })}
        </View>

        <Txt variant="caption" tone="muted" style={{ marginBottom: 6 }}>Level of detail</Txt>
        <View style={{ flexDirection: "row", gap: 8 }}>
          {DEPTHS.map((d) => {
            const active = depth === d.key;
            const disabled = cadence === "off";
            return (
              <Pressable
                key={d.key}
                disabled={disabled}
                onPress={() => void save({ notify_depth: d.key })}
                style={{
                  flex: 1, alignItems: "center", paddingVertical: 10, borderRadius: radius.md,
                  opacity: disabled ? 0.5 : 1,
                  backgroundColor: active ? t.accent : t.card2,
                  borderWidth: 1, borderColor: active ? t.accent : t.border,
                }}
              >
                <Txt weight="700" style={{ color: active ? "#fff" : t.text }}>{d.label}</Txt>
              </Pressable>
            );
          })}
        </View>
        <Txt variant="caption" tone="muted" style={{ marginTop: 6 }}>
          Concise — the headline and the one line that matters. Detailed — the full Analyst's Note.
        </Txt>

        <View style={{
          flexDirection: "row", justifyContent: "space-between", alignItems: "center",
          marginTop: space.md, paddingTop: space.md, borderTopWidth: 1, borderTopColor: t.border,
        }}>
          <View style={{ flex: 1, paddingRight: 8 }}>
            <Txt weight="700">Pause all emails</Txt>
            <Txt variant="caption" tone="muted">The in-app bell stays on but rare — at most ~2 a week. It can't flood you.</Txt>
          </View>
          <Switch
            value={emailPaused}
            onValueChange={(v) => void save({ email_optout: v })}
            trackColor={{ true: t.accent, false: t.bgInset }}
          />
        </View>
      </Card>
    </Section>
  );
}

function TaxSection({ theme: t }: { theme: ReturnType<typeof useTheme> }) {
  const [expanded, setExpanded] = useState(false);

  const unrealizedQ = useQuery({
    queryKey: ["tax", "unrealized"],
    queryFn: () => getTaxUnrealized(),
    enabled: expanded,
  });

  const harvestQ = useQuery({
    queryKey: ["tax", "harvest-candidates"],
    queryFn: () => getTaxHarvestCandidates(),
    enabled: expanded,
  });

  const unrealized = unrealizedQ.data;
  const candidates: any[] = harvestQ.data?.candidates ?? [];

  return (
    <Section title="Tax">
      <Card>
        <Pressable
          onPress={() => setExpanded((e) => !e)}
          style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center" }}
        >
          <View>
            <Txt weight="700">Tax awareness</Txt>
            <Txt variant="caption" tone="muted">Unrealized gains, harvest candidates</Txt>
          </View>
          <Txt variant="caption" tone="muted">{expanded ? "▲" : "▼"}</Txt>
        </Pressable>

        {expanded ? (
          <View style={{ marginTop: space.md, gap: space.sm }}>
            {/* Unrealized summary */}
            {unrealizedQ.isLoading ? (
              <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
                <ActivityIndicator size="small" color={t.accent} />
                <Txt variant="caption" tone="muted">Loading tax data…</Txt>
              </View>
            ) : unrealizedQ.isError ? (
              <Txt variant="caption" tone="muted">Tax data requires a Pro plan.</Txt>
            ) : unrealized ? (
              <View style={{ gap: 6 }}>
                <View style={{ flexDirection: "row", justifyContent: "space-between" }}>
                  <Txt variant="small" tone="muted">Total unrealized</Txt>
                  <Txt variant="small" weight="700" tone={
                    (unrealized.total_unrealized ?? 0) >= 0 ? "good" : "bad"
                  }>
                    {money(unrealized.total_unrealized)}
                  </Txt>
                </View>
                {unrealized.short_term_gains != null ? (
                  <View style={{ flexDirection: "row", justifyContent: "space-between" }}>
                    <Txt variant="caption" tone="muted">Short-term gains</Txt>
                    <Txt variant="caption" weight="700">{money(unrealized.short_term_gains)}</Txt>
                  </View>
                ) : null}
                {unrealized.long_term_gains != null ? (
                  <View style={{ flexDirection: "row", justifyContent: "space-between" }}>
                    <Txt variant="caption" tone="muted">Long-term gains</Txt>
                    <Txt variant="caption" weight="700">{money(unrealized.long_term_gains)}</Txt>
                  </View>
                ) : null}
              </View>
            ) : null}

            {/* Harvest candidates */}
            {harvestQ.isLoading ? null : candidates.length > 0 ? (
              <View style={{ marginTop: 4 }}>
                <Txt variant="caption" weight="700" style={{ marginBottom: 6 }}>
                  Harvest candidates ({candidates.length})
                </Txt>
                {candidates.slice(0, 5).map((c: any) => (
                  <View key={c.symbol} style={{
                    flexDirection: "row", justifyContent: "space-between",
                    paddingVertical: 4,
                  }}>
                    <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
                      <Txt variant="small" weight="700">{c.symbol}</Txt>
                      {c.lot_type ? (
                        <Pill tone={c.lot_type === "short_term" ? "warn" : "accent"}>
                          {c.lot_type === "short_term" ? "ST" : "LT"}
                        </Pill>
                      ) : null}
                    </View>
                    <Txt variant="small" tone="bad" weight="700">
                      {money(c.unrealized_loss ?? c.loss)}
                    </Txt>
                  </View>
                ))}
                {candidates.length > 5 ? (
                  <Txt variant="caption" tone="muted" style={{ marginTop: 4 }}>
                    +{candidates.length - 5} more
                  </Txt>
                ) : null}
              </View>
            ) : null}

            {/* Web link */}
            <Pressable
              onPress={() => Linking.openURL("https://dawo.ai/#portfolio")}
              style={{ marginTop: 4 }}
            >
              <Txt variant="caption" tone="accent">See full analysis on web →</Txt>
            </Pressable>
          </View>
        ) : null}
      </Card>
    </Section>
  );
}

const FEEDBACK_CATEGORIES = ["Bug", "Feature request", "Question", "Other"];

function FeedbackSection({ theme: t }: { theme: ReturnType<typeof useTheme> }) {
  const [category, setCategory] = useState("Bug");
  const [message, setMessage] = useState("");
  const [sending, setSending] = useState(false);
  const [sent, setSent] = useState(false);

  async function handleSend() {
    if (!message.trim() || sending) return;
    setSending(true);
    try {
      await sendFeedback({ category, message: message.trim(), page: "mobile-settings" });
      setSent(true);
      setMessage("");
    } catch { /* best-effort */ }
    setSending(false);
  }

  return (
    <Section title="Feedback">
      <Card>
        {sent ? (
          <View style={{ alignItems: "center", paddingVertical: 10 }}>
            <Txt weight="700" tone="good">Thanks for your feedback!</Txt>
          </View>
        ) : (
          <>
            <Txt weight="700" style={{ marginBottom: 8 }}>Send feedback</Txt>
            <View style={{ flexDirection: "row", gap: 6, marginBottom: 10, flexWrap: "wrap" }}>
              {FEEDBACK_CATEGORIES.map((cat) => (
                <Pressable
                  key={cat}
                  onPress={() => setCategory(cat)}
                  style={{
                    paddingHorizontal: 10, paddingVertical: 5, borderRadius: radius.md,
                    backgroundColor: category === cat ? t.accentBg : t.card2,
                    borderWidth: 0.5,
                    borderColor: category === cat ? t.accentBorder : t.border,
                  }}
                >
                  <Txt variant="caption" weight="700" tone={category === cat ? "accent" : "muted"}>
                    {cat}
                  </Txt>
                </Pressable>
              ))}
            </View>
            <TextInput
              value={message}
              onChangeText={setMessage}
              placeholder="What's on your mind?"
              placeholderTextColor={t.muted}
              multiline
              style={{
                minHeight: 80, padding: 10, borderRadius: radius.md,
                borderWidth: 1, borderColor: t.border,
                backgroundColor: t.inputBg, color: t.text,
                textAlignVertical: "top",
              }}
            />
            <View style={{ marginTop: 10 }}>
              <Button
                title={sending ? "Sending…" : "Send"}
                disabled={!message.trim() || sending}
                onPress={() => void handleSend()}
              />
            </View>
          </>
        )}
      </Card>
    </Section>
  );
}
