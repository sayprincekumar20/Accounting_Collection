// Email previews: what the client wrote, without the quoted earlier message under it (Overview review, 16 Dec 2026:
// the quote carried a personal email address into the Overview).
const MARKERS = [
  /\s*On\s.{0,200}?\swrote:/i, // Gmail and most clients: "On Wed, 16 Dec 2026 ... wrote:"
  /\n\s*From:\s.*$/is, // Outlook header block
  /\n\s*-{2,}\s*Original Message\s*-{2,}/i,
];

export function stripQuoted(text: string): string {
  let out = String(text ?? "");
  for (const m of MARKERS) {
    const hit = out.match(m);
    if (hit && hit.index !== undefined) out = out.slice(0, hit.index);
  }
  out = out
    .split("\n")
    .filter((line) => !line.trimStart().startsWith(">"))
    .join("\n")
    .trim();
  return out || (String(text ?? "").trim() ? "(quoted reply)" : "");
}
