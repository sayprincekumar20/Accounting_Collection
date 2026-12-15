// SERVER-ONLY. The Finance Hub's window on the RGF Sales Module (salesplatform.rareglobalfood.com), through the
// backend in core/ (a Backend-for-Frontend). Read-only: only the views listed here can be reached, the browser never
// sees the backend key nor the Sales Platform's key, and nothing here changes an order (hold, release and re-check
// come in phase 2, once the Sales team has an accounting role).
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
