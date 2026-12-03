/** The Reminder Queue shows only the entries that are still waiting for something. Sent, skipped, paid, held,
 *  suppressed and failed entries stay reachable through the status filter, but they are not "in the queue". */
export const WAITING_STATUSES = [
  "WAITING_APPROVAL",
  "WAITING_SCHEDULE",
  "PENDING",
  "WAITING_QUOTA",
] as const;

export function isWaiting(status: string | null | undefined): boolean {
  return (WAITING_STATUSES as readonly string[]).includes(String(status ?? "").toUpperCase());
}
