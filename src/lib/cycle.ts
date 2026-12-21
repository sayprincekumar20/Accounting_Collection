// The weekly cycle runs Monday 00:00 to Sunday 23:59 Manila (Prince, 10 Dec 2026; it ran Wednesday to Tuesday before).
// Pure (no server code), usable in pages and on the server.
export function cycleStart(now: Date = new Date()): Date {
  const manila = new Date(now.getTime() + 8 * 3600000);
  const back = (manila.getUTCDay() + 6) % 7; // days since Monday
  return new Date(
    Date.UTC(manila.getUTCFullYear(), manila.getUTCMonth(), manila.getUTCDate() - back) -
      8 * 3600000,
  );
}

/** An approval made on Saturday or Sunday counts for the next week (its own week has no sending day left). */
const WEEKEND_MS = 2 * 86400000;
export function approvalCounts(approvedMs: number, weekStartMs: number): boolean {
  return approvedMs > 0 && approvedMs >= weekStartMs - WEEKEND_MS;
}

/** The Monday-to-Sunday week an approval made now counts for: this week, or next week on Saturday and Sunday. Both
 * values are Manila calendar days at 00:00 expressed as UTC (format them with timeZone: "UTC"). */
export function approvalWeek(now: Date = new Date()): { startMs: number; endMs: number } {
  const manila = new Date(now.getTime() + 8 * 3600000);
  const dow = manila.getUTCDay(); // 0 Sunday .. 6 Saturday
  const back = (dow + 6) % 7;
  const ahead = dow === 6 || dow === 0 ? 7 : 0;
  const startMs = Date.UTC(
    manila.getUTCFullYear(),
    manila.getUTCMonth(),
    manila.getUTCDate() - back + ahead,
  );
  return { startMs, endMs: startMs + 6 * 86400000 };
}

/** The last `count` Monday-to-Sunday weeks (Manila), newest first, for the Weekly report's week picker. value is the
 * Monday (YYYY-MM-DD); label is e.g. "Dec 21 – Dec 27 (this week)". */
export function recentWeeks(
  now: Date = new Date(),
  count = 12,
): { value: string; label: string }[] {
  const manila = new Date(now.getTime() + 8 * 3600000);
  const back = (manila.getUTCDay() + 6) % 7;
  const monday = Date.UTC(
    manila.getUTCFullYear(),
    manila.getUTCMonth(),
    manila.getUTCDate() - back,
  );
  const md = (ms: number) =>
    new Date(ms).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
  return Array.from({ length: count }, (_, i) => {
    const start = monday - i * 7 * 86400000;
    const tag = i === 0 ? " (this week)" : i === 1 ? " (last week)" : "";
    return {
      value: new Date(start).toISOString().slice(0, 10),
      label: `${md(start)} – ${md(start + 6 * 86400000)}${tag}`,
    };
  });
}
