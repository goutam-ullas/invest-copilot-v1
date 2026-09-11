/** The connector consent page: who is asking, what is shared, approve or deny
 *  through supabase-js, and back to the client with its redirect URL. */
import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";

const { auth, oauth } = vi.hoisted(() => {
  const oauth = { getAuthorizationDetails: vi.fn(), approveAuthorization: vi.fn(), denyAuthorization: vi.fn() };
  return { oauth, auth: { getSession: vi.fn(), oauth } };
});
vi.mock("@/lib/supabase", () => ({ supabase: { auth } }));
import OAuthConsentPage from "@/app/oauth/consent/page";

const replace = vi.fn();
beforeEach(() => {
  vi.clearAllMocks();
  Object.defineProperty(window, "location", { value: { search: "?authorization_id=auth-1", replace, pathname: "/oauth/consent", origin: "https://www.dawo.ai" }, writable: true, configurable: true });
});

describe("OAuth consent", () => {
  it("sends a signed-out user to login with next set to this authorization", async () => {
    auth.getSession.mockResolvedValue({ data: { session: null } });
    render(<OAuthConsentPage />);
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/login?next=%2Foauth%2Fconsent%3Fauthorization_id%3Dauth-1"));
  });

  it("shows the client and what is shared, and approves back to the client", async () => {
    auth.getSession.mockResolvedValue({ data: { session: { user: { id: "u" } } } });
    oauth.getAuthorizationDetails.mockResolvedValue({ data: { client: { name: "Claude", client_uri: "https://claude.ai" }, user: { email: "a@b.c" }, scope: "openid email" }, error: null });
    oauth.approveAuthorization.mockResolvedValue({ data: { redirect_url: "https://claude.ai/cb?code=x" }, error: null });
    render(<OAuthConsentPage />);
    await waitFor(() => expect(screen.getByText("Claude")).toBeTruthy());
    expect(screen.getByText(/wants to use Dawo on your behalf/)).toBeTruthy();
    expect(screen.getByText(/A view you state in the conversation/)).toBeTruthy();
    expect(screen.getByText(/Trade, move money, or change anything at a broker/)).toBeTruthy();
    fireEvent.click(screen.getByText(/Allow Claude/));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("https://claude.ai/cb?code=x"));
    expect(oauth.approveAuthorization).toHaveBeenCalledWith("auth-1");
  });

  it("denies back to the client, and redirects at once when already consented", async () => {
    auth.getSession.mockResolvedValue({ data: { session: { user: { id: "u" } } } });
    oauth.getAuthorizationDetails.mockResolvedValue({ data: { client: { name: "ChatGPT" }, scope: "openid" }, error: null });
    oauth.denyAuthorization.mockResolvedValue({ data: { redirect_url: "https://chatgpt.com/cb?error=access_denied" }, error: null });
    render(<OAuthConsentPage />);
    await waitFor(() => expect(screen.getByText("Deny")).toBeTruthy());
    fireEvent.click(screen.getByText("Deny"));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("https://chatgpt.com/cb?error=access_denied"));
    oauth.getAuthorizationDetails.mockResolvedValue({ data: { client: { name: "ChatGPT" }, redirect_url: "https://chatgpt.com/cb?code=y" }, error: null });
    render(<OAuthConsentPage />);
    await waitFor(() => expect(replace).toHaveBeenCalledWith("https://chatgpt.com/cb?code=y"));
  });
});
