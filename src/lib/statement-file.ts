/** '<customer> - Statement - YYYY-MM-DD.pdf', the day in Manila. Characters Windows refuses become spaces. */
export function statementFileName(clientName: string, now: Date = new Date()): string {
  const day = new Date(now.getTime() + 8 * 3600000).toISOString().slice(0, 10);
  const name = clientName
    .replace(/[\\/:*?"<>|]+/g, " ")
    .split(/\s+/)
    .filter(Boolean)
    .join(" ");
  return `${name || "Statement"} - Statement - ${day}.pdf`;
}
