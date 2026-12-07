import { describe, expect, it } from "vitest";
import { NAV_GROUPS, activeTab, groupFor } from "../src/lib/nav-groups";

describe("nav groups", () => {
  it("has seven entries and puts every old page in one", () => {
    expect(NAV_GROUPS).toHaveLength(7);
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
  it("shows the reminder engine as a tab of Reminders", () => {
    const g = groupFor("/engine")!;
    expect(g.id).toBe("reminders");
    expect(activeTab(g, "/engine", {})?.label).toBe("Engine");
  });
  it("leaves Document Verification alone", () => {
    expect(groupFor("/verification")).toBeUndefined();
    expect(groupFor("/verification/requests")).toBeUndefined();
  });
  it("tells the 5+ branches tab from Approve", () => {
    const g = groupFor("/approvals")!;
    expect(activeTab(g, "/approvals", {})?.label).toBe("Approve");
    expect(activeTab(g, "/approvals", { tab: "multibranch" })?.label).toBe(
      "5+ branches (PDF only)",
    );
    expect(activeTab(g, "/queue", {})?.label).toBe("Queue");
  });
});
