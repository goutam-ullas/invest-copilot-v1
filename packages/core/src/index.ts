/**
 * @dawo/core public surface.
 *
 * P1 (in progress): self-contained logic now lives here (types + pure libs),
 * shared by web + mobile. The 283-fn API client moves next, routed through the
 * PlatformAdapter (see adapter.ts; `getAuthToken` keeps @supabase out of core).
 */
export * from "./adapter";
export * from "./types";
export * from "./lib";
export * from "./api/http";
export * from "./api/endpoints";
