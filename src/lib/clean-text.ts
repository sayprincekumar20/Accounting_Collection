// Tidy message text for the log tables.
const ENTITY: Record<string, string> = {
  amp: "&",
  lt: "<",
  gt: ">",
  quot: '"',
  apos: "'",
  nbsp: " ",
  "#39": "'",
};

/** Decode HTML entities (Gmail snippets arrive as "I&#39;ve"), drop quoted replies, tidy spaces. */
export function cleanText(raw: string | null | undefined): string {
  let s = String(raw || "");
  s = s.replace(/&(#x?[0-9a-f]+|[a-z]+);/gi, (m, code: string) => {
    const k = code.toLowerCase();
    if (ENTITY[k]) return ENTITY[k];
    if (k.startsWith("#x")) return String.fromCodePoint(parseInt(k.slice(2), 16));
    if (k.startsWith("#")) return String.fromCodePoint(parseInt(k.slice(1), 10));
    return m;
  });
  // Cut the quoted previous message: "On Tue, 13 Oct 2026 ... wrote:" and "> ..." lines.
  s = s.split(/\s+On\s+(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*,?\s/)[0] ?? "";
  s = s.split(/\n>/)[0] ?? "";
  return s.replace(/\s+/g, " ").trim();
}
