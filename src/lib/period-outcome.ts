import type { PeriodClient } from "@/lib/period-report";

const peso = (n: number) =>
  "PHP " + n.toLocaleString("en-PH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** One client's result in the period, most important first. */
export function clientOutcome(c: PeriodClient): string {
  if (c.collected > 0) return `Paid ${peso(c.collected)}`;
  if (c.promise_date) return `Promise ${c.promise_date.slice(0, 10)}`;
  if (c.escalated) return "Escalated to AR";
  if (c.picked_up) return "Call answered";
  if (c.replies > 0) return "Replied";
  if (c.not_reached) return "Not reached by phone";
  if (c.texts_sent > 0) return "Texted, no answer yet";
  if (c.texts_failed > 0) return "Text failed";
  return "Not contacted yet";
}
