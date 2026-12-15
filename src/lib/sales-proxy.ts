// SERVER-ONLY. The Finance Hub's window on the RGF Sales Module (salesplatform.rareglobalfood.com), through the
// backend in core/ (a Backend-for-Frontend). Only the views listed here can be read, and only two actions exist, both
// for the AR team on held orders: release (with a reason) and re-check balance. The browser never sees the backend
// key nor the Sales Platform's key; the backend checks the order's own allowed actions before sending anything.
import { coreConfig, coreFetch } from "@/lib/core-client";

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });

const SAFE = /^[\w .,@&'()/+-]{0,80}$/;
const DATE = /^\d{4}-\d{2}-\d{2}$/;
const ORDER_ID = /^[\w-]{1,64}$/;
const FILTERS: Record<string, RegExp> = {
  status: /^[a-z_]{1,20}$/,
  q: SAFE,
  channel: SAFE,
  delivery_from: DATE,
  delivery_to: DATE,
  sort: /^[\w]{1,20}$/,
  dir: /^(asc|desc)$/,
  page: /^\d{1,3}$/,
};

/** The backend path for a view, or null when the view or its id is not allowed. */
export function salesPath(view: string, params: URLSearchParams): string | null {
  const qs = new URLSearchParams();
  const keep = (...keys: string[]) => {
    for (const k of keys) {
      const v = params.get(k);
      if (v && FILTERS[k]?.test(v)) qs.set(k, v);
    }
  };
  const id = params.get("id") ?? "";
  let path: string;
  if (view === "status") path = "/v1/sales/status";
  else if (view === "me") path = "/v1/sales/me";
  else if (view === "held") {
    path = "/v1/sales/held";
    keep("page");
  } else if (view === "orders") {
    path = "/v1/sales/orders";
    keep(...Object.keys(FILTERS));
  } else if (view === "order" || view === "attachments") {
    if (!ORDER_ID.test(id)) return null;
    path = `/v1/sales/orders/${id}${view === "attachments" ? "/attachments" : ""}`;
  } else if (view === "customers") {
    const q = params.get("q") ?? "";
    if (q.length < 3 || !SAFE.test(q)) return null;
    path = "/v1/sales/customers";
    qs.set("q", q);
  } else return null;
  return `${path}${qs.size ? `?${qs}` : ""}`;
}

export async function salesView(view: string, params: URLSearchParams): Promise<Response> {
  const path = salesPath(view, params);
  if (!path) return json({ error: "unknown view or bad filter" }, 400);
  if (!(await coreConfig())) return json({ configured: false });
  const who = (params.get("who") ?? "").trim();
  try {
    const res = await coreFetch(path, {
      method: "GET",
      actor: who && who.length <= 80 ? who : "dashboard",
      timeoutMs: 40_000,
    });
    const body = (await res.json().catch(() => ({}))) as Record<string, unknown>;
    if (res.status === 503) return json({ configured: false });
    if (res.status === 404) return json({ error: "Not found in the Sales Platform" }, 404);
    if (!res.ok) {
      const detail = typeof body["detail"] === "string" ? body["detail"] : `backend ${res.status}`;
      return json({ error: detail }, 502);
    }
    return json({ configured: true, ...body });
  } catch {
    return json({ error: "backend not reachable" }, 502);
  }
}

interface ActionBody {
  action?: string;
  id?: string;
  reason?: string;
  who?: string;
  key?: string;
}

/** Release a held order (reason required) or re-check its balance, as the person acting. */
export async function salesAction(input: unknown): Promise<Response> {
  const b = (input && typeof input === "object" ? input : {}) as ActionBody;
  const who = String(b.who ?? "").trim();
  if (!who || who.length > 80) return json({ error: "your name is required" }, 400);
  const id = String(b.id ?? "");
  if (!ORDER_ID.test(id)) return json({ error: "order id is not valid" }, 400);
  let path: string;
  let body: unknown = {};
  if (b.action === "release") {
    const reason = String(b.reason ?? "").trim();
    if (reason.length < 3 || reason.length > 300)
      return json({ error: "a reason (3 to 300 characters) is required" }, 400);
    path = `/v1/sales/orders/${id}/release`;
    body = { reason };
  } else if (b.action === "recheck-balance") {
    path = `/v1/sales/orders/${id}/recheck-balance`;
  } else return json({ error: "unknown action" }, 400);
  if (!(await coreConfig())) return json({ configured: false }, 503);
  try {
    const cfg = (await coreConfig())!;
    const res = await fetch(`${cfg.url}${path}`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-API-Key": cfg.key,
        "X-Acting-User": encodeURIComponent(who),
        ...(b.key && /^[\w-]{8,80}$/.test(b.key) ? { "Idempotency-Key": b.key } : {}),
      },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(60_000),
    });
    const out = (await res.json().catch(() => ({}))) as Record<string, unknown>;
    if (res.ok) return json(out);
    const detail = typeof out["detail"] === "string" ? out["detail"] : `backend ${res.status}`;
    return json({ error: detail }, res.status === 409 || res.status === 404 ? res.status : 502);
  } catch {
    return json({ error: "backend not reachable" }, 502);
  }
}
