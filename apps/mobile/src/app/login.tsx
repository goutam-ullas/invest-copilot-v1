/**
 * P2 login / sign-up screen. Email + password against Supabase (OAuth is
 * intentionally off — matches the web's OAUTH_ENABLED=false gate). On success
 * the AuthProvider's onAuthStateChange fires and the root nav redirects to the
 * tabs.
 */
import React, { useState } from "react";
import {
  View,
  TextInput,
  Pressable,
  ActivityIndicator,
  KeyboardAvoidingView,
  Platform,
  StyleSheet,
  Image,
} from "react-native";
import { fontSize, radius, space } from "@dawo/tokens";
import { Screen, Txt, Button, useTheme } from "../ui";
import { useAuth } from "../auth/AuthProvider";

export default function LoginScreen() {
  const t = useTheme();
  const { signIn, signUp, configured } = useAuth();
  const [mode, setMode] = useState<"signin" | "signup">("signin");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const submit = async () => {
    setError(null);
    setNotice(null);
    if (!email.trim() || !password) {
      setError("Enter your email and password.");
      return;
    }
    setBusy(true);
    const res =
      mode === "signin"
        ? await signIn(email, password)
        : await signUp(email, password);
    setBusy(false);
    if (!res.ok) {
      setError(res.error ?? "Something went wrong.");
      return;
    }
    if (mode === "signup") {
      setNotice("Account created. Check your email to confirm, then sign in.");
      setMode("signin");
    }
    // signin success → AuthProvider redirects.
  };

  return (
    <Screen edges={["top", "bottom"]}>
      <KeyboardAvoidingView
        behavior={Platform.OS === "ios" ? "padding" : undefined}
        style={{ flex: 1, justifyContent: "center", padding: space.xl }}
      >
        <View style={{ gap: space.lg }}>
          <View style={{ gap: 4 }}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 10 }}>
              <Image source={require("../../assets/images/logo-mark.png")} style={{ width: 48, height: 48 }} resizeMode="contain" />
              <Txt variant="title" weight="800">
                Dawo
              </Txt>
            </View>
            <Txt variant="body" tone="muted">
              {mode === "signin"
                ? "Sign in to your portfolio intelligence."
                : "Create your account — Pro is free during beta."}
            </Txt>
          </View>

          {!configured ? (
            <View
              style={{
                backgroundColor: t.toneWarnBg,
                borderColor: t.toneWarnBorder,
                borderWidth: StyleSheet.hairlineWidth,
                borderRadius: radius.md,
                padding: space.md,
              }}
            >
              <Txt variant="caption" tone="warn">
                Auth isn&apos;t configured. Add EXPO_PUBLIC_SUPABASE_URL and
                EXPO_PUBLIC_SUPABASE_ANON_KEY to apps/mobile/.env.
              </Txt>
            </View>
          ) : null}

          <View style={{ gap: space.sm }}>
            <Field
              t={t}
              placeholder="contact@example.com"
              value={email}
              onChangeText={setEmail}
              keyboardType="email-address"
              autoCapitalize="none"
              autoComplete="email"
            />
            <Field
              t={t}
              placeholder="Password"
              value={password}
              onChangeText={setPassword}
              secureTextEntry
              autoCapitalize="none"
              autoComplete={mode === "signin" ? "current-password" : "new-password"}
            />
          </View>

          {error ? (
            <Txt variant="caption" tone="bad">
              {error}
            </Txt>
          ) : null}
          {notice ? (
            <Txt variant="caption" tone="good">
              {notice}
            </Txt>
          ) : null}

          {busy ? (
            <View style={{ paddingVertical: 12, alignItems: "center" }}>
              <ActivityIndicator color={t.accent} />
            </View>
          ) : (
            <Button
              title={mode === "signin" ? "Sign in" : "Create account"}
              onPress={submit}
              disabled={!configured}
            />
          )}

          <Pressable
            onPress={() => {
              setMode((m) => (m === "signin" ? "signup" : "signin"));
              setError(null);
              setNotice(null);
            }}
            style={{ alignSelf: "center", paddingVertical: 8 }}
          >
            <Txt variant="caption" tone="accent">
              {mode === "signin"
                ? "New here? Create an account"
                : "Already have an account? Sign in"}
            </Txt>
          </Pressable>
        </View>
      </KeyboardAvoidingView>
    </Screen>
  );
}

function Field({
  t,
  ...props
}: React.ComponentProps<typeof TextInput> & { t: ReturnType<typeof useTheme> }) {
  return (
    <TextInput
      placeholderTextColor={t.muted}
      style={{
        backgroundColor: t.inputBg,
        borderColor: t.border,
        borderWidth: StyleSheet.hairlineWidth,
        borderRadius: radius.md,
        paddingHorizontal: 14,
        paddingVertical: 12,
        fontSize: fontSize.body,
        color: t.text,
      }}
      {...props}
    />
  );
}
