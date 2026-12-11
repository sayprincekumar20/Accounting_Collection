// How the Messages inbox shows dates, names, waits and email text. Pure: tested in tests/inbox-format.test.ts.

const TZ = "Asia/Manila";
const dayKey = (d: Date) => new Intl.DateTimeFormat("en-CA", { timeZone: TZ }).format(d);
const fmt = (d: Date, o: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat("en-US", { timeZone: TZ, ...o }).format(d);

/** "2:10 PM" today, "Yesterday", a weekday within the last week, then "Nov 11" (with the year if not this year). */
export function relativeWhen(iso: string, now: Date = new Date()): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const days = Math.round((Date.parse(dayKey(now)) - Date.parse(dayKey(d))) / 86_400_000);
  if (days <= 0) return fmt(d, { hour: "numeric", minute: "2-digit" });
  if (days === 1) return "Yesterday";
  if (days < 7) return fmt(d, { weekday: "short" });
  const sameYear = fmt(d, { year: "numeric" }) === fmt(now, { year: "numeric" });
  return fmt(d, { month: "short", day: "numeric", ...(sameYear ? {} : { year: "numeric" }) });
}

/** The full date and time, for a hover title. */
export const fullWhen = (iso: string) =>
  fmt(new Date(iso), { dateStyle: "medium", timeStyle: "short" });

const KEEP_UPPER = new Set(["OPC", "SM", "BGC", "USA", "PH", "LLC", "II", "III", "IV"]);
/** Names stored in capitals shown in title case (the data is not changed). Mixed-case names are kept as they are. */
export function displayName(name: string): string {
  if (!name || /[a-z]/.test(name)) return name;
  return name
    .toLowerCase()
    .replace(/[a-z0-9]+/g, (w) =>
      KEEP_UPPER.has(w.toUpperCase()) || /\d/.test(w)
        ? w.toUpperCase()
        : w[0]!.toUpperCase() + w.slice(1),
    );
}

/** An email's own text, and the quoted earlier message / signature folded away under it. */
export function splitQuoted(text: string): { body: string; quoted: string } {
  const t = text.replace(/\r\n/g, "\n");
  const marks = [
    /\n\s*On [^\n]{4,200}wrote:\s*\n/,
    /\n\s*-{2,}\s*Original Message\s*-{2,}/i,
    /\nFrom: [^\n]+\n(?:Sent|Date): /,
    /\n>/,
    /\n-- ?\n/,
  ];
  let cut = t.length;
  for (const m of marks) {
    const hit = m.exec(t);
    if (hit && hit.index < cut) cut = hit.index;
  }
  if (t.startsWith(">")) cut = 0;
  return { body: t.slice(0, cut).trim(), quoted: t.slice(cut).trim() };
}

/** "1 client", "10 drafts". */
export const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

/** How long a client has waited for AR; red once it is more than 14 days. */
export function waitBadge(
  since: string,
  now: Date = new Date(),
): { text: string; urgent: boolean } {
  const hours = Math.max(0, (now.getTime() - new Date(since).getTime()) / 3_600_000);
  if (hours < 1) return { text: "Waiting under an hour", urgent: false };
  if (hours < 48) return { text: `Waiting ${plural(Math.round(hours), "hour")}`, urgent: false };
  const days = Math.round(hours / 24);
  return { text: `Waiting ${plural(days, "day")}`, urgent: days > 14 };
}

// Which conversations AR has opened on this browser, so new client messages can be marked unread.
const SEEN = "rgf-inbox-seen";
export function seenMap(): Record<string, string> {
  try {
    return JSON.parse(localStorage.getItem(SEEN) || "{}") as Record<string, string>;
  } catch {
    return {};
  }
}
export function markSeen(key: string, at: string): Record<string, string> {
  const next = { ...seenMap(), [key]: at };
  try {
    localStorage.setItem(SEEN, JSON.stringify(next));
  } catch {
    // storage unavailable: unread marks just won't persist
  }
  return next;
}
/** Unread: the client wrote last and AR has not opened the conversation since. */
export const isUnread = (
  seen: Record<string, string>,
  key: string,
  last: { at: string; kind: string },
) => (last.kind === "client" || last.kind === "call") && (!seen[key] || seen[key]! < last.at);
