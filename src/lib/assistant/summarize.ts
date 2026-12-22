// Rolling summary of a long assistant conversation (Prince, 22 Dec 2026): older messages are folded into one short
// summary that keeps the findings, decisions and open questions. Amounts and statuses in it are history, never the
// current truth: the assistant reads current data with its tools.
import { modelText, type StoredMessage } from "./context-window";

const MAX_SUMMARY = 6000;

const SYSTEM = [
  "You keep the running summary of a conversation between an AR (accounts receivable) team member and the",
  "collections assistant of Rare Global Food.",
  "Write a new summary that merges the previous summary with the new messages. Keep:",
  "- the clients discussed (by name) and what was asked about each;",
  "- findings and decisions (what was approved, confirmed, cancelled or agreed);",
  "- unresolved questions and what the user still wants to do;",
  "- filters or lists the user was working with.",
  "Amounts, balances and statuses from the messages are history and not current: write them as 'at the time'.",
  "Do not invent anything. Plain sentences or short bullets, at most about 250 words.",
].join("\n");

export async function summarizeConversation(opts: {
  previous: string;
  messages: StoredMessage[];
  /** One model call: (system, user) → text. */
  ask: (system: string, user: string) => Promise<string>;
}): Promise<string> {
  const lines = opts.messages.map(
    (m) => `${m.role === "user" ? "User" : "Assistant"}: ${modelText(m).slice(0, 4000)}`,
  );
  const user = [
    `Previous summary:\n${opts.previous.trim() || "(none)"}`,
    `New messages:\n${lines.join("\n")}`,
  ].join("\n\n");
  const text = (await opts.ask(SYSTEM, user)).trim();
  if (!text) throw new Error("the summary came back empty");
  return text.slice(0, MAX_SUMMARY);
}
