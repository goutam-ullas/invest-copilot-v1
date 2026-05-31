/**
 * @dawo/core public surface.
 *
 * P0: the platform-adapter seam is in place. P1 will move the following from
 * apps/web/src/lib into this package (routed through the adapter):
 *   - api/client.ts         (283 fns; localStorage/window/document → adapter)
 *   - types/*.ts            (types.ts, symbolTypes.ts, chat-types.ts — as-is)
 *   - lib/*                 (format, glossary, signals, labels, screenerFilters)
 *   - state/*               (chat/watchlist/auth/runs state-machines, React-free)
 */
export * from "./adapter";
