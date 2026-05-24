"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

export default function PricingRedirect() {
  const router = useRouter();
  // Pricing section removed during beta (not price-gated yet). Send /pricing
  // visitors to the home page instead of a now-missing anchor.
  useEffect(() => {
    router.replace("/");
  }, [router]);
  return null;
}
