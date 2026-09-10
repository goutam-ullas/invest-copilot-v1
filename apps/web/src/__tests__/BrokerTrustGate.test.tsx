/** The screen before a broker connection: short, and once per person. */
import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { BrokerTrustGate, connectWithTrust, brokerTrustAcknowledged } from "@/components/onboarding/BrokerTrustGate";
import { BROKER_CONNECT_SENTENCE, TRUST_GATE } from "@/lib/trust";

// This environment's localStorage is a bare object with no methods; give the
// gate a real one so the once-per-person flag can be exercised.
function storage(): Storage {
  const m = new Map<string, string>();
  return {
    get length() { return m.size; }, clear: () => m.clear(), key: (i: number) => [...m.keys()][i] ?? null,
    getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => { m.set(k, String(v)); },
    removeItem: (k: string) => { m.delete(k); },
  } as Storage;
}
let store: Storage;
beforeEach(() => { store = storage(); Object.defineProperty(globalThis, "localStorage", { value: store, configurable: true, writable: true }); });
const storedKeys = () => Array.from({ length: store.length }, (_, i) => store.key(i) || "");

describe("BrokerTrustGate", () => {
  it("shows the three nevers, where data goes and how to leave, then continues to SnapTrade", () => {
    const onContinue = vi.fn(); const onClose = vi.fn();
    render(<BrokerTrustGate open who="a@b.c" onContinue={onContinue} onClose={onClose} />);
    for (const line of TRUST_GATE.never) expect(screen.getByText(line)).toBeTruthy();
    expect(screen.getByText(TRUST_GATE.where)).toBeTruthy();
    expect(screen.getByText(TRUST_GATE.leave)).toBeTruthy();
    expect(screen.getAllByRole("listitem").length).toBe(3);                        // a screen, not a policy
    expect(brokerTrustAcknowledged("a@b.c")).toBe(false);
    fireEvent.click(screen.getByText("Continue to SnapTrade →"));
    expect(onContinue).toHaveBeenCalledTimes(1);
    expect(brokerTrustAcknowledged("a@b.c")).toBe(true);
  });

  it("'Not now' closes without acknowledging, and the gate is asked for again", () => {
    const onContinue = vi.fn(); const onClose = vi.fn(); const openGate = vi.fn();
    render(<BrokerTrustGate open who="a@b.c" onContinue={onContinue} onClose={onClose} />);
    fireEvent.click(screen.getByText("Not now"));
    expect(onClose).toHaveBeenCalled();
    connectWithTrust(onContinue, openGate, "a@b.c");
    expect(openGate).toHaveBeenCalledTimes(1);
    expect(onContinue).not.toHaveBeenCalled();
  });

  it("is once per person: the same person connects again without it, another person sees it", () => {
    render(<BrokerTrustGate open who="A@b.c" onContinue={() => {}} onClose={() => {}} />);
    fireEvent.click(screen.getByText("Continue to SnapTrade →"));
    const connect = vi.fn(); const openGate = vi.fn();
    connectWithTrust(connect, openGate, "a@b.c");                                  // case-insensitive
    expect(connect).toHaveBeenCalledTimes(1);
    connectWithTrust(connect, openGate, "contact@example.com");
    expect(openGate).toHaveBeenCalledTimes(1);
    expect(storedKeys().some((k) => k.includes("a@b.c"))).toBe(false);           // no address in storage
    expect(storedKeys().length).toBe(1);
  });

  it("names one connector everywhere", () => {
    expect(BROKER_CONNECT_SENTENCE).toContain("SnapTrade");
    expect(BROKER_CONNECT_SENTENCE).not.toMatch(/Plaid|Schwab/);
  });
});
