import { describe, expect, it } from "vitest";
import { NAV_GROUPS, activeTab, groupFor } from "../src/lib/nav-groups";

describe("nav groups", () => {
  it("has six entries and puts every old page in one", () => {
    expect(NAV_GROUPS).toHaveLength(6);
    const old = [
      "/",
      "/clients",
      "/clients/abc",
      "/other-accounts",
      "/queue",
      "/approvals",
      "/escalations",
      "/promises",
      "/worklist",
      "/contacts",
      "/reports",
      "/email",
      "/sms",
      "/viber",
      "/whatsapp",
      "/voice",
      "/notifications",
    ];
    for (const p of old) expect(groupFor(p), p).toBeDefined();
  });
  it("has no Engine tab, but the page still opens under Reminders", () => {
    const g = groupFor("/engine")!;
    expect(g.id).toBe("reminders");
    expect(g.tabs.some((x) => x.to === "/engine")).toBe(false);
  });
  it("leaves Document Verification alone", () => {
    expect(groupFor("/verification")).toBeUndefined();
    expect(groupFor("/verification/requests")).toBeUndefined();
  });
  it("orders the Reminders tabs Approve, Queue, Other accounts, Engine", () => {
    const g = groupFor("/approvals")!;
    expect(g.tabs.map((x) => x.label)).toEqual(["Approve", "Queue", "Other accounts"]);
    expect(groupFor("/other-accounts")!.id).toBe("reminders");
    expect(activeTab(g, "/other-accounts", { section: "not-sales-team" })?.label).toBe(
      "Other accounts",
    );
    expect(activeTab(g, "/queue", {})?.label).toBe("Queue");
  });
  it("moved the two other-account lists out of Clients", () => {
    expect(groupFor("/clients")!.tabs.map((x) => x.label)).toEqual(["Clients"]);
  });
});

describe("To do (Messages and Follow-ups in one entry, Prince 18 Dec)", () => {
  it("opens on the inbox and holds every channel, Escalations and Promises", () => {
    const g = groupFor("/conversations")!;
    expect(g.id).toBe("todo");
    expect(g.label).toBe("To do");
    expect(g.to).toBe("/conversations");
    expect(g.tabs.map((t) => t.label)).toEqual([
      "Inbox", "Email", "SMS", "Viber", "WhatsApp", "Calls", "Escalations", "Promises",
    ]); // prettier-ignore
    for (const p of [
      "/email",
      "/voice",
      "/escalations",
      "/promises",
      "/worklist",
      "/notifications",
    ])
      expect(groupFor(p)!.id, p).toBe("todo");
  });
  it("has no separate Messages or Follow-ups entry any more", () => {
    expect(NAV_GROUPS.map((g) => g.label)).not.toContain("Messages");
    expect(NAV_GROUPS.map((g) => g.label)).not.toContain("Follow-ups");
  });
});

describe("no leftover tabs", () => {
  it("To do has no Notifications tab; the old addresses still belong to it (they redirect)", () => {
    expect(groupFor("/conversations")!.tabs.some((x) => x.label === "Notifications")).toBe(false);
    expect(groupFor("/worklist")!.id).toBe("todo");
    expect(groupFor("/notifications")!.id).toBe("todo");
  });
});

describe("Home (Overview and Reports in one entry, Prince 18 Dec)", () => {
  it("opens on the Overview and has Reports as its second tab", () => {
    const g = groupFor("/")!;
    expect(g.id).toBe("home");
    expect(g.label).toBe("Home");
    expect(g.tabs.map((t) => [t.label, t.to])).toEqual([
      ["Overview", "/"],
      ["Reports", "/reports"],
    ]);
    expect(groupFor("/reports")!.id).toBe("home");
    expect(NAV_GROUPS.map((x) => x.label)).not.toContain("Reports");
  });
});
