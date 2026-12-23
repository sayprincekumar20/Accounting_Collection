import { describe, expect, it } from "vitest";
import { NAV_GROUPS, activeTab, groupFor } from "../src/lib/nav-groups";

describe("nav groups", () => {
  it("has six entries (Purchases added 21 Dec) and puts every old page in one", () => {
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
  it("leaves Document verification alone", () => {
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
  it("Clients holds Contacts to fix as its second tab; it is no longer its own entry (Prince, 18 Dec)", () => {
    expect(groupFor("/clients")!.tabs.map((x) => [x.label, x.to])).toEqual([
      ["Clients", "/clients"],
      ["Contacts to fix", "/contacts"],
    ]);
    expect(groupFor("/contacts")!.id).toBe("clients");
    expect(NAV_GROUPS.map((g) => g.label)).not.toContain("Contacts to fix");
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

describe("menu by team (Prince, 18 Dec)", () => {
  it("the Sales login sees Document verification only", async () => {
    const { menuFor } = await import("../src/lib/nav-groups");
    expect(menuFor("sales")).toEqual({ groups: [], verification: true });
  });
  it("the AR login sees every AR entry and Sales orders, but not Document verification", async () => {
    const { menuFor } = await import("../src/lib/nav-groups");
    const m = menuFor("ar");
    expect(m.verification).toBe(false);
    expect(m.groups.map((g) => g.id)).toEqual(NAV_GROUPS.map((g) => g.id));
    expect(m.groups.some((g) => g.id === "sales")).toBe(true);
  });
  it("a Purchases employee sees Purchases only", async () => {
    const { menuFor } = await import("../src/lib/nav-groups");
    const m = menuFor("purchases");
    expect([m.groups.map((g) => g.id), m.verification]).toEqual([["purchases"], false]);
  });
  it("the admin login, or an unknown team while it loads, sees everything", async () => {
    const { menuFor } = await import("../src/lib/nav-groups");
    for (const team of ["admin", undefined] as const)
      expect(menuFor(team)).toEqual({ groups: NAV_GROUPS, verification: true });
  });
});

describe("Purchases menu", () => {
  it("is one entry, and every /purchases page belongs to it", () => {
    const g = NAV_GROUPS.find((x) => x.id === "purchases")!;
    expect(g.to).toBe("/purchases/vendors");
    expect(g.tabs).toEqual([]); // no tabs under the title: the pages sit in the side menu instead
    expect(groupFor("/purchases/bills")?.id).toBe("purchases");
    expect(groupFor("/purchases")?.id).toBe("purchases");
  });

  it("lists Zoho's nine pages under Purchases in the side menu, in Zoho's order, then Sync status", () => {
    const g = NAV_GROUPS.find((x) => x.id === "purchases")!;
    expect(g.sub?.map((t) => t.label)).toEqual([
      "Vendors",
      "Expenses",
      "Recurring Expenses",
      "Purchase Orders",
      "Purchase Receives",
      "Bills",
      "Recurring Bills",
      "Payments Made",
      "Vendor Credits",
      "Sync status",
    ]);
    expect(g.sub?.[5].to).toBe("/purchases/bills");
    expect(NAV_GROUPS.filter((x) => x.sub).map((x) => x.id)).toEqual(["purchases"]);
  });
});
