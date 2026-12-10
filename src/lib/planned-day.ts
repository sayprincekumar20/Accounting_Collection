// The day an approved client is planned to be texted and called this week (Prince, 10 Dec 2026): its preferred day from
// Zoho's Collection Schedule if one is still ahead, otherwise Wednesday to Friday. Pure.
const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function plannedDayLabel(day: string, by: string): { day: string; why: string } {
  if (by === "no_day_left") return { day: "No day left", why: "Approved too late this week" };
  if (!day) return { day: "", why: "" };
  const d = new Date(day.slice(0, 10) + "T00:00:00Z");
  return {
    day: `${DAYS[d.getUTCDay()]}, ${MONTHS[d.getUTCMonth()]} ${d.getUTCDate()}`,
    why: by === "preference" ? "Client's preferred day" : "Default (Wed to Fri)",
  };
}

const DONE_TEXT = new Set(["SENT", "DELIVERED", "LOCKED"]);

/** What happened to one text or call row of the weekly plan, in a word. */
export function planOutcome(status: string, kind: "text" | "call"): string {
  const s = String(status ?? "").toUpperCase();
  if (!s) return "—";
  if (s === "SUPPRESSED") return "Paused";
  if (kind === "text") return DONE_TEXT.has(s) ? "Sent" : s === "FAILED" ? "Failed" : "Waiting";
  if (s === "LOCKED") return "Picked up";
  if (s === "CALL_NOT_REACHED") return "Not reached";
  if (s === "CALLING") return "Calling";
  return "Waiting";
}
