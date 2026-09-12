/** The last weekday strictly before `now`, ISO date. A ledger whose newest row
 *  is older than that has missed a trading day: the daily refresh has stopped
 *  (register item 67), and the page says so rather than showing a stale count.
 *  Lives here, not in the page file: a Next page module may export only the
 *  page and its metadata, or the build's type check refuses it. */
export function lastWeekdayBefore(now: Date): string {
  const d = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate()));
  do { d.setUTCDate(d.getUTCDate() - 1); } while (d.getUTCDay() === 0 || d.getUTCDay() === 6);
  return d.toISOString().slice(0, 10);
}
export function ledgerIsStale(lastRead: string | null | undefined, now: Date = new Date()): boolean {
  if (!lastRead) return false;
  return lastRead.slice(0, 10) < lastWeekdayBefore(now);
}
