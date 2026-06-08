import { redirect } from "next/navigation";

// Pricing is hidden during beta (not price-gated yet). Server-side redirect so
// crawlers get a real HTTP 307 to the homepage instead of an empty client-
// rendered shell (the old useEffect(router.replace) read as a soft-404).
// Restore a real, indexable /pricing page with Starter/Pro tiers when pricing
// goes live.
export default function PricingRedirect() {
  redirect("/");
}
