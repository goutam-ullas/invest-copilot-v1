/** The screen before a broker connection: the facts, once per session. */
import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { BrokerTrustGate, connectWithTrust, brokerTrustAcknowledged } from "@/components/onboarding/BrokerTrustGate";
import { BROKER_CONNECT_SENTENCE, TRUST_FACTS } from "@/lib/trust";

beforeEach(() => sessionStorage.clear());

describe("BrokerTrustGate", () => {
  it("shows what Dawo sees, never does, where data goes and how to leave, then continues to SnapTrade", () => {
    const onContinue = vi.fn(); const onClose = vi.fn();
    render(<BrokerTrustGate open onContinue={onContinue} onClose={onClose} />);
    for (const group of Object.values(TRUST_FACTS)) for (const line of group) expect(screen.getByText(line)).toBeTruthy();
    expect(brokerTrustAcknowledged()).toBe(false);
    fireEvent.click(screen.getByText("Continue to SnapTrade →"));
    expect(onContinue).toHaveBeenCalledTimes(1);
    expect(brokerTrustAcknowledged()).toBe(true);
  });

  it("'Not now' closes without acknowledging, and the gate is asked for again", () => {
    const onContinue = vi.fn(); const onClose = vi.fn(); const openGate = vi.fn();
    render(<BrokerTrustGate open onContinue={onContinue} onClose={onClose} />);
    fireEvent.click(screen.getByText("Not now"));
    expect(onClose).toHaveBeenCalled();
    connectWithTrust(onContinue, openGate);
    expect(openGate).toHaveBeenCalledTimes(1);
    expect(onContinue).not.toHaveBeenCalled();
  });

  it("once acknowledged this session, connects without the gate", () => {
    sessionStorage.setItem("dawo_broker_trust_ack", "1");
    const connect = vi.fn(); const openGate = vi.fn();
    connectWithTrust(connect, openGate);
    expect(connect).toHaveBeenCalledTimes(1);
    expect(openGate).not.toHaveBeenCalled();
  });

  it("names one connector everywhere", () => {
    expect(BROKER_CONNECT_SENTENCE).toContain("SnapTrade");
    expect(BROKER_CONNECT_SENTENCE).not.toMatch(/Plaid|Schwab/);
  });
});
