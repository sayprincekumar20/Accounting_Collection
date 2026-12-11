// AI assistant home: the morning brief (reminder engine on the backend). Pure: the loader passes the sources in;
// a source that could not be read is null and shows as "—", never as zero.
import { isOpenEscalation } from "./home-calc";

type Row = Record<string, unknown>;
const s = (v: unknown) => (v == null ? "" : String(v));
const manilaDay = (d: Date) => new Date(d.getTime() + 8 * 3600000).toISOString().slice(0, 10);

export interface MorningBrief {
  today: string;
  due_today: { client: string; text: string; call: string }[] | null;
  not_reached: { client: string; reason: string; attempts: number }[] | null;
  new_escalations: { client: string; reason: string }[] | null;
  drafts_waiting: number | null;
}

export function buildBrief(input: {
  now: Date;
  plan: { days?: { date: string; clients?: Row[] }[] } | null;
  notReached: Row[] | null;
  escalations: Row[] | null;
  drafts: Row[] | null;
}): MorningBrief {
  const today = manilaDay(input.now);
  const since = input.now.getTime() - 24 * 3600000;
  return {
    today,
    due_today: input.plan
      ? (input.plan.days?.find((d) => d.date === today)?.clients ?? []).map((c) => ({
          client: s(c["client"]),
          text: s(c["text"]),
          call: s(c["call"]),
        }))
      : null,
    not_reached: input.notReached
      ? input.notReached.map((r) => ({
          client: s(r["payer"]),
          reason: s(r["reason"]),
          attempts: Number(r["attempts"]) || 0,
        }))
      : null,
    new_escalations: input.escalations
      ? input.escalations
          .filter(
            (e) => isOpenEscalation(e) && (new Date(s(e["timestamp"])).getTime() || 0) >= since,
          )
          .map((e) => ({ client: s(e["client_name"]), reason: s(e["reason"]) }))
      : null,
    drafts_waiting: input.drafts ? input.drafts.length : null,
  };
}
