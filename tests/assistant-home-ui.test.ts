import { describe, expect, it } from "vitest";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { AssistantHome } from "../src/components/assistant/AssistantHome";
import type { HomeData } from "../src/components/assistant/home-data";

const data: HomeData = {
  today: "2026-11-12",
  generated_at: "2026-11-12T01:44:00Z",
  stats: {
    overdue_accounts: 142,
    overdue_all: 232,
    overdue_all_amount: 41782027.07,
    overdue_amount: 36033685.39,
    open_escalations: 12,
    promises_due: 8,
    promises_owed: 125000,
    workflow_issues: 2,
  },
  detail: { health: { urgent: 1, warning: 1 } },
  priorities: [
    {
      id: "escalations",
      title: "Review escalated customers",
      detail: "3 disputes need AR attention.",
      badge: "3 pending",
      tone: "danger",
      prompt: "Analyse the open escalations",
    },
    {
      id: "promises",
      title: "Payment promises",
      detail: "8 due today",
      badge: "8 due",
      tone: "warning",
      prompt: "Show the promises",
    },
  ],
  health_events: [
    {
      event_key: "sms_phone_offline",
      severity: "urgent",
      title: "SMS phone offline",
      detail: "Last contacted Telerivet 3 days ago.",
      affected: "",
      suggested_fix: "Charge the phone",
      last_seen: "2026-11-12T01:30:00Z",
    },
  ],
  errors: [],
};
const render = (props: Partial<Parameters<typeof AssistantHome>[0]>) =>
  renderToStaticMarkup(
    createElement(AssistantHome, {
      data,
      loading: false,
      failed: false,
      onAsk: () => {},
      onNavigate: () => {},
      ...props,
    }),
  );

describe("AssistantHome", () => {
  it("shows the greeting, the four numbers and the priority cards", () => {
    const html = render({});
    expect(html).toMatch(/Good (morning|afternoon|evening), AR Team!/);
    for (const [num, label] of [
      ["232", "Overdue clients"],
      ["12", "Open escalations"],
      ["8", "Promises due"],
      ["2", "Workflow issues"],
    ] as const) {
      expect(html).toContain(num);
      expect(html).toContain(label);
    }
    expect(html).toContain("Review escalated customers");
    expect(html).toContain("3 pending");
    expect(html).toContain("Review cases"); // link to the Escalations page
    expect(html).toContain("What would you like me to do?");
  });

  it("explains each number: of how many overdue, the amounts, and when it was loaded", () => {
    const html = render({ onRefresh: () => {} });
    expect(html).toContain("142 can be reminded");
    expect(html).toContain("PHP 41,782,027.07");
    expect(html).toContain("PHP 125,000.00 still owed");
    expect(html).toContain("Updated 9:44 AM");
    expect(html).toContain('aria-label="Refresh the numbers"');
    expect(html).toContain("Sales Team clients that are not internal accounts"); // the explanation
  });

  it("shows dashes instead of numbers while loading or when a source failed", () => {
    const html = render({
      data: { ...data, stats: { ...data.stats, open_escalations: null }, errors: ["escalations"] },
    });
    expect(html).toContain("—");
    expect(html).toContain("Some numbers could not be loaded: escalations");
  });

  it("still renders (with a notice) when the numbers are unavailable", () => {
    const html = render({ data: undefined, failed: true });
    expect(html).toContain("Live numbers are unavailable right now");
    expect(html).toContain("Today&#x27;s priorities");
  });
});

describe("AssistantHome: morning brief", () => {
  const brief = {
    today: "2026-12-11",
    due_today: [{ client: "Today Co", text: "PENDING", call: "WAITING_SCHEDULE" }],
    not_reached: [{ client: "Hard To Reach", reason: "no answer", attempts: 3 }],
    new_escalations: [{ client: "New Case", reason: "paid claim" }],
    drafts_waiting: 2,
  };
  it("shows who is due today, calls not reached, new escalations and replies waiting", () => {
    const html = render({ data: { ...data, brief } });
    expect(html).toContain("Today&#x27;s brief");
    for (const t of ["Due today", "Today Co", "Call not reached", "Hard To Reach", "New escalations", "New Case", "Replies to review", ">2<"])
      expect(html).toContain(t);
  }); // prettier-ignore
  it("is not shown while the reminder engine is not on the backend", () => {
    expect(render({})).not.toContain("Today&#x27;s brief");
  });
  it("a source that could not be read shows a dash, not zero", () => {
    const html = render({ data: { ...data, brief: { ...brief, drafts_waiting: null } } });
    expect(html).toMatch(/Replies to review[^]*?—/);
  });
});
