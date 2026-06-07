/**
 * Settings (mobile) — account, appearance, legal, about, and the destructive
 * delete-account flow. App-Store prerequisite (a discoverable account surface
 * with sign-out + delete-account + privacy links). Phase: mobile parity v2.
 */
import { useState } from "react";
import { ScrollView, View, Pressable, TextInput, Linking } from "react-native";
import Constants from "expo-constants";
import { deleteAccount } from "@dawo/core";
import { radius, space } from "@dawo/tokens";
import { Screen, Section, Card, Txt, Button, useTheme } from "../../ui";
import { useThemeMode } from "../../theme/ThemeProvider";
import { useAuth } from "../../auth/AuthProvider";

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
  const version = Constants.expoConfig?.version ?? "1.0.0";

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
