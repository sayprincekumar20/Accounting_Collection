import { describe, expect, it } from "vitest";
import { NAV_GROUPS, activeTab, groupFor } from "../src/lib/nav-groups";

describe("nav groups", () => {
  it("has eight entries and puts every old page in one", () => {
    expect(NAV_GROUPS).toHaveLength(8);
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

describe("Messages", () => {
  it("opens on All clients, one inbox with a row per client", () => {
    const g = groupFor("/conversations")!;
    expect(g.id).toBe("messages");
    expect(g.to).toBe("/conversations");
    expect(g.tabs[0]).toEqual({ label: "All clients", to: "/conversations" });
    expect(groupFor("/email")!.id).toBe("messages");
  });
});

describe("no leftover tabs", () => {
  it("Follow-ups has Escalations and Promises only; Messages has no Notifications tab", () => {
    expect(groupFor("/escalations")!.tabs.map((x) => x.label)).toEqual(["Escalations", "Promises"]);
    expect(groupFor("/conversations")!.tabs.some((x) => x.label === "Notifications")).toBe(false);
    // the old addresses still belong somewhere (they redirect)
    expect(groupFor("/worklist")!.id).toBe("followups");
    expect(groupFor("/notifications")!.id).toBe("followups");
  });
});
