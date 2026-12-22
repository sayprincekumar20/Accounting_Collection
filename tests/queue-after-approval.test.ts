// After saving, AR is told where each client stands in the Queue, and the Queue page's saved copy is dropped.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { approvalMessage, type QueueStanding } from "../src/lib/queue-after-approval";

const c = (status: string, planned_day: string | null = null, reason = ""): QueueStanding => ({
  client_id: `C${Math.random()}`,
  status,
  planned_day,
  reason,
  kinds: ["TEXT", "CALL"],
});
const built = (...clients: QueueStanding[]) => ({ built: true, why: "", clients });

describe("the message after approving", () => {
  it("groups the clients by their day", () => {
    expect(
      approvalMessage(
        true,
        4,
        built(
          c("WAITING_SCHEDULE", "2026-12-24"),
          c("PENDING", "2026-12-22"),
          c("WAITING_SCHEDULE", "2026-12-23"),
          c("WAITING_SCHEDULE", "2026-12-23"),
        ),
      ),
    ).toBe(
      "Approved 4 clients. In the Queue now: 1 ready to contact in the next sending hours; 2 planned for Wednesday, Dec 23; 1 planned for Thursday, Dec 24.",
    );
  });
  it("says which clients are not in the queue, and why", () => {
    expect(
      approvalMessage(
        true,
        3,
        built(
          c("PENDING"),
          c("NOT_LISTED"),
          c("SKIPPED", null, "6 branches: statement PDF only, never contacted"),
        ),
      ),
    ).toBe(
      "Approved 3 clients. In the Queue now: 1 ready to contact in the next sending hours. Not in the Queue: 1 not contacted: 6 branches: statement PDF only, never contacted; 1 with a contact problem, see Contacts to fix.",
    );
  });
  it("a weekend approval is for next week", () => {
    expect(approvalMessage(true, 1, { built: false, why: "WEEKEND", clients: [] })).toBe(
      "Approved 1 client. A weekend approval counts for next week, so the Queue shows it from Monday.",
    );
  });
  it("a failed refresh does not hide that the approval was saved", () => {
    expect(approvalMessage(true, 2, null)).toBe(
      "Approved 2 clients. The Queue could not be updated right now; it updates by itself.",
    );
  });
  it("a removed approval warns when the client was already contacted", () => {
    expect(approvalMessage(false, 1, built(c("WAITING_APPROVAL")))).toBe(
      "Approval removed for 1 client. No longer in the Queue.",
    );
    expect(approvalMessage(false, 1, built(c("SENT")))).toContain("had already been contacted");
  });
});

describe("saving an approval", () => {
  let calls: { url: string; body: unknown }[] = [];
  let approvals: () => Response;
  let refresh: () => Response;
  beforeEach(() => {
    calls = [];
    approvals = () => Response.json({ ok: true, saved: 1, warnings: [] });
    refresh = () => Response.json(built(c("PENDING")));
    process.env["CORE_URL"] = "https://core.example";
    process.env["CORE_API_KEY"] = "k";
    vi.resetModules();
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        calls.push({ url: String(url), body: JSON.parse(String(init?.body)) });
        return String(url).endsWith("/refresh") ? refresh() : approvals();
      }),
    );
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    delete process.env["CORE_URL"];
    delete process.env["CORE_API_KEY"];
  });
  const save = async () => {
    const { saveApprovals } = await import("../src/lib/approvals-engine");
    return saveApprovals([{ client_id: "A___a@x.co", approved: true }], "Ana");
  };

  it("refreshes the queue for the same clients and forgets the saved Queue list", async () => {
    const cache = await import("../src/lib/response-cache");
    const list = vi.fn(async () => Response.json({ queue: [] }));
    const req = new Request("https://x/api/reminder-queue-list");
    await cache.cachedResponse("q", req, list);
    expect((await save()).queue?.clients[0]?.status).toBe("PENDING");
    expect(calls[1]).toEqual({
      url: "https://core.example/v1/engine/queue/refresh",
      body: { client_ids: ["A___a@x.co"] },
    });
    await cache.cachedResponse("q", req, list);
    expect(list).toHaveBeenCalledTimes(2);
  });
  it("still succeeds when the refresh fails or the backend is older", async () => {
    refresh = () => new Response("no", { status: 404 });
    expect(await save()).toMatchObject({ saved: 1, queue: null });
  });
  it("refreshes when the approval was saved but its copy failed, and not when it was refused", async () => {
    approvals = () => Response.json({ detail: { saved_in_backend: true } }, { status: 502 });
    await expect(save()).rejects.toThrow("backend approval failed");
    expect(calls).toHaveLength(2);
    calls = [];
    approvals = () => Response.json({ detail: "no" }, { status: 409 });
    await expect(save()).rejects.toThrow();
    expect(calls).toHaveLength(1);
  });
});
