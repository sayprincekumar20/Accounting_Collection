// Types, loader and example commands of the assistant home screen (/api/assistant/home, read-only).
export interface HomePriority {
  id: string;
  title: string;
  detail: string;
  badge: string;
  tone: "danger" | "warning" | "info" | "ok";
  prompt?: string;
}
export interface HomeHealthEvent {
  event_key: string;
  severity: string;
  title: string;
  detail: string;
  affected: string;
  suggested_fix: string;
  last_seen: string;
}
export type { MorningBrief } from "@/lib/assistant/brief";
import type { MorningBrief } from "@/lib/assistant/brief";

export interface HomeData {
  today: string;
  /** When the server worked the numbers out (ISO). */
  generated_at?: string;
  /** The morning brief: only while the reminder engine runs on the backend. */
  brief?: MorningBrief | null;
  stats: {
    /** Overdue clients reminders can reach (Sales Team, not internal accounts). */
    overdue_accounts: number | null;
    /** Every client with an overdue amount (as on the Clients page). */
    overdue_all?: number | null;
    overdue_all_amount?: number | null;
    /** Overdue amount of the clients reminders can reach. */
    overdue_amount?: number | null;
    approved_this_week?: number | null;
    waiting_amount?: number | null;
    open_escalations: number | null;
    promises_due: number | null;
    /** What the companies with a due or missed promise still owe. */
    promises_owed?: number | null;
    workflow_issues: number | null;
  };
  detail: { health: { urgent: number; warning: number } };
  priorities: HomePriority[];
  health_events: HomeHealthEvent[];
  errors: string[];
}

export async function fetchAssistantHome(): Promise<HomeData> {
  const res = await fetch("/api/assistant/home", { cache: "no-store" });
  if (!res.ok) throw new Error(`Home unavailable (${res.status})`);
  return (await res.json()) as HomeData;
}

export const EXAMPLE_COMMANDS: { label: string; prompt: string }[] = [
  {
    label: "Analyse escalations",
    prompt:
      "Analyse the open escalations: group them by type and tell me which need AR action first.",
  },
  {
    label: "Show overdue promises",
    prompt: "Show the promises that are due today or missed, with the balance still owed.",
  },
  {
    label: "Check workflows",
    prompt: "Check the workflows and tell me what needs attention and what to do.",
  },
  { label: "Who is due today", prompt: "Who is due for a text or a call today, and why that day?" },
  { label: "This week's report", prompt: "Give me this week's report compared with last week." },
];
