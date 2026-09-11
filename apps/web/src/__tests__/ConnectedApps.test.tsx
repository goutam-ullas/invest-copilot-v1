/** Connected apps: the grants a person gave to assistants, revocable here. */
import React from "react";
import { describe, it, expect, vi } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";

const { oauth } = vi.hoisted(() => ({ oauth: { listGrants: vi.fn(), revokeGrant: vi.fn() } }));
vi.mock("@/lib/supabase", () => ({ supabase: { auth: { oauth } } }));
import { ConnectedApps } from "@/components/settings/ConnectedApps";

describe("ConnectedApps", () => {
  it("lists grants and revokes one", async () => {
    oauth.listGrants.mockResolvedValueOnce({ data: [{ client: { client_id: "c1", name: "Claude", client_uri: "https://claude.ai" }, scopes: ["openid"], granted_at: "2026-09-11T10:00:00Z" }], error: null })
      .mockResolvedValueOnce({ data: [], error: null });
    oauth.revokeGrant.mockResolvedValue({ data: {}, error: null });
    render(<ConnectedApps />);
    await waitFor(() => expect(screen.getByText("Claude")).toBeTruthy());
    expect(screen.getByText(/since 2026-09-11/)).toBeTruthy();
    fireEvent.click(screen.getByText("Revoke"));
    await waitFor(() => expect(oauth.revokeGrant).toHaveBeenCalledWith({ clientId: "c1" }));
    await waitFor(() => expect(screen.getByText("No app is connected.")).toBeTruthy());
    expect(screen.getByText(/Claude no longer has access/)).toBeTruthy();
  });
});
