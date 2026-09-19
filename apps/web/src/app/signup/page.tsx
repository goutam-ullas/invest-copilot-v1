"use client";
import { AuthScreen } from "@/components/auth/AuthScreen";

/** Dedicated /signup route for account creation, separate from the default
 *  "Welcome back" sign-in view. */
export default function SignupPage() {
  return <AuthScreen initialMode="signup" />;
}
