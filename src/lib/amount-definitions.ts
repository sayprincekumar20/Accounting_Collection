// One explanation per kind of amount, used by every page that shows money. Plain words for the AR team: what the
// amount is, how it is worked out, and where the numbers come from. Tested in tests/amount-info.test.ts.

export interface AmountDefinition {
  name: string;
  meaning: string;
  how: string;
  source: string;
}

export const AMOUNTS = {
  outstanding: {
    name: "Total outstanding",
    meaning: "Everything clients still owe: every unpaid invoice, whether it is late or not.",
    how: "Overdue + Not yet due. Each invoice counts its unpaid balance, not its original total.",
    source:
      "Zoho Books invoices, refreshed through the day. Same figure on Home, Clients and Reminders > Approve.",
  },
  overdue: {
    name: "Overdue",
    meaning: "The part of the balance that is past its due date.",
    how: "Sum of the unpaid balance of every invoice whose due date is before today (Manila time).",
    source:
      "Zoho Books invoices, checked against today's date every time the page loads. Same figure on Home and Clients.",
  },
  notYetDue: {
    name: "Not yet due",
    meaning: "Unpaid invoices that are not late yet.",
    how: "Sum of the unpaid balance of every invoice due today or later.",
    source: "Zoho Books invoices.",
  },
  over90: {
    name: "90+ days overdue",
    meaning: "Overdue balance of clients whose oldest unpaid invoice is more than 90 days late.",
    how: "Sum of the Overdue amount of those clients (the whole client counts, not only the old invoices).",
    source: "Zoho Books invoices.",
  },
  approved: {
    name: "Approved amount",
    meaning:
      "Only the invoices Accounting approved for this week's reminders. Invoices left unticked are not included.",
    how: "Sum of the unpaid balance of the approved invoices, taken when this week's queue was built (Monday). A payment made since then lowers Total outstanding but not this amount.",
    source: "Reminders > Approve, then this week's reminder queue.",
  },
  waiting: {
    name: "Waiting amount",
    meaning: "Approved amount of the clients not contacted yet this week.",
    how: "Each client counted once, with its approved amount.",
    source: "This week's reminder queue.",
  },
  collected: {
    name: "Collected this week",
    meaning: "Payments received this week on invoices that were approved for reminders.",
    how: "For each approved invoice: its unpaid balance when it was approved, minus its unpaid balance now, counted when the payment date is in this week (Monday to Sunday).",
    source: "Zoho Books payments, compared with this week's approved invoices.",
  },
  section: {
    name: "Outstanding in this group",
    meaning: "Total outstanding of the clients counted in this card.",
    how: "Overdue + Not yet due of each client in the card. Hover the card to see the split by section.",
    source: "Zoho Books invoices. Matches Total outstanding on Home when every client is included.",
  },
} satisfies Record<string, AmountDefinition>;

export type AmountKey = keyof typeof AMOUNTS;
