// SERVER-ONLY. Sales orders on AR hold, through the backend in core/. The RGF Sales Platform sends its held orders to
// the backend by webhook; this reads the backend's copy and passes on the AR team's decisions (release, keep on hold,
// re-check balance), which the backend signs and sends to the Sales Platform. The browser never sees a key or secret.
import { coreConfig, coreFetch } from "@/lib/core-client";

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });

const SAFE = /^[\w .,@&'()/+-]{0,80}$/;
const ORDER_ID = /^[\w-]{1,64}$/;
export const SALES_ACTIONS = ["release", "keep_on_hold", "recheck_balance"] as const;
const NEEDS_REASON = new Set(["release", "keep_on_hold"]);

/** The backend path for a view, or null when the view, the id or a filter is not allowed. */
export function salesPath(view: string, params: URLSearchParams): string | null {
  if (view === "status") return "/v1/sales/status";
  if (view === "order") {
    const id = params.get("id") ?? "";
    return ORDER_ID.test(id) ? `/v1/sales/orders/${id}` : null;
  }
  if (view !== "orders") return null;
  const qs = new URLSearchParams();
  const status = params.get("status");
  if (status && /^[a-z_]{1,30}$/.test(status)) qs.set("status", status);
  const q = params.get("q");
  if (q && SAFE.test(q)) qs.set("q", q);
  const page = params.get("page");
  if (page && /^\d{1,3}$/.test(page)) qs.set("page", page);
  return `/v1/sales/orders${qs.size ? `?${qs}` : ""}`;
}

export async function salesView(view: string, params: URLSearchParams): Promise<Response> {
  const path = salesPath(view, params);
  if (!path) return json({ error: "unknown view or bad filter" }, 400);
  if (!(await coreConfig())) return json({ configured: false });
  try {
    const res = await coreFetch(path, { method: "GET", actor: "dashboard", timeoutMs: 20_000 });
    const body = (await res.json().catch(() => ({}))) as Record<string, unknown>;
    if (res.ok) return json(body);
    const detail = typeof body["detail"] === "string" ? body["detail"] : `backend ${res.status}`;
    return json({ error: detail }, res.status === 404 ? 404 : 502);
  } catch {
    return json({ error: "backend not reachable" }, 502);
  }
}

interface DecisionInput {
  id?: unknown;
  action?: unknown;
  reason?: unknown;
  who?: unknown;
}

/** One AR decision on a held order, as the person acting. The backend checks it, saves it and sends it. */
export async function salesDecision(input: unknown): Promise<Response> {
  const b = (input && typeof input === "object" ? input : {}) as DecisionInput;
  const who = String(b.who ?? "").trim();
  if (!who || who.length > 80) return json({ error: "your name is required" }, 400);
  const id = String(b.id ?? "");
  if (!ORDER_ID.test(id)) return json({ error: "order id is not valid" }, 400);
  const action = String(b.action ?? "");
  if (!(SALES_ACTIONS as readonly string[]).includes(action))
    return json({ error: "unknown action" }, 400);
  const reason = String(b.reason ?? "").trim();
  if (NEEDS_REASON.has(action) && (reason.length < 3 || reason.length > 300))
    return json({ error: "a reason (3 to 300 characters) is required" }, 400);
  if (reason.length > 300) return json({ error: "the reason is too long" }, 400);
  if (!(await coreConfig())) return json({ error: "backend not configured" }, 503);
  try {
    const res = await coreFetch(`/v1/sales/orders/${id}/decision`, {
      method: "POST",
      actor: who,
      body: { action, reason },
      timeoutMs: 30_000,
    });
    const out = (await res.json().catch(() => ({}))) as Record<string, unknown>;
    if (res.ok) return json(out);
    const detail = typeof out["detail"] === "string" ? out["detail"] : `backend ${res.status}`;
    return json({ error: detail }, [404, 409, 422, 503].includes(res.status) ? res.status : 502);
  } catch {
    return json({ error: "backend not reachable" }, 502);
  }
}
