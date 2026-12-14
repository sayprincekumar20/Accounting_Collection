// Where an approval batch came from: its label on the batch report and the filter.
export type Origin = "dashboard" | "assistant" | "assistant_list" | "other";
/** Where a batch came from, for its label and the filter. */
export function batchOrigin(source: string, note: string): { kind: Origin; label: string } {
  const src = String(source || "").toLowerCase();
  if (src === "assistant_list") {
    const file = String(note || "")
      .replace(/^List:\s*/i, "")
      .trim();
    return { kind: "assistant_list", label: file ? `Uploaded list · ${file}` : "Uploaded list" };
  }
  if (src === "assistant") return { kind: "assistant", label: "AI Assistant chat" };
  if (src === "rebuilt") return { kind: "other", label: "Rebuilt from approval records" };
  if (src === "dashboard") return { kind: "dashboard", label: "Collection Approvals (AR team)" };
  return { kind: "other", label: "Collection Approvals (before the new backend)" };
}
