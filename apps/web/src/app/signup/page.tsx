"use client";
import { AuthScreen } from "@/components/auth/AuthScreen";

/** Dedicated /signup route so the dominant "Get started free" CTA lands on the
 *  account-creation form (not the "Welcome back" sign-in view) and the tab
 *  title reads "Create account" (see ./layout.tsx). */
export default function SignupPage() {
  return <AuthScreen initialMode="signup" />;
}
