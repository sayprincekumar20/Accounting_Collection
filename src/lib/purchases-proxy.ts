// SERVER-ONLY. Purchases pages read the private rgf-purchases service (its read-only copy of Zoho Books) through
// here. Only the read views, only the known modules, only checked filters; the browser never sees the key.
import { getEnv } from "@/lib/env";
import { PURCHASE_MODULES } from "@/lib/purchases-modules";

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });

export async function purchasesConfig(): Promise<{ url: string; key: string } | null> {
  const url = (await getEnv("PURCHASES_URL"))?.trim().replace(/\/+$/, "");
  const key = (await getEnv("PURCHASES_API_KEY"))?.trim();
  return url && key ? { url, key } : null;
}

const MODULES = new Set(PURCHASE_MODULES.map((m) => m.id));
const ID = /^\d{1,12}$/;
const SAFE = /^[\w .,@&'()/#+-]{0,80}$/;
const DATE = /^\d{4}-\d{2}-\d{2}$/;
const SORT = /^-?[a-z_]{1,40}$/;
const STATUS = /^[a-z_]{1,30}$/;

/** The backend path for a view, or null when anything is not allowed. */
export function purchasesPath(params: URLSearchParams): string | null {
  const view = params.get("view") ?? "list";
  if (view === "status") return "/v1/purchases/sync/status";
  if (view === "summary") return "/v1/purchases/summary/bills";
  const module = params.get("module") ?? "";
  if (!MODULES.has(module)) return null;
  if (view === "record" || view === "transactions") {
    const id = params.get("id") ?? "";
    if (!ID.test(id)) return null;
    if (view === "transactions")
      return module === "vendors" ? `/v1/purchases/vendors/${id}/transactions` : null;
    return `/v1/purchases/${module}/${id}`;
  }
  if (view !== "list") return null;
  const qs = new URLSearchParams();
  const checks: [string, RegExp][] = [
    ["q", SAFE],
    ["status", STATUS],
    ["sort", SORT],
    ["date_from", DATE],
    ["date_to", DATE],
    ["vendor_id", ID],
    ["page", /^\d{1,4}$/],
    ["per_page", /^(25|50|100|200)$/],
  ];
  for (const [name, re] of checks) {
    const v = params.get(name);
    if (v === null || v === "") continue;
    if (!re.test(v)) return null;
    qs.set(name, v);
  }
  return `/v1/purchases/${module}${qs.size ? `?${qs}` : ""}`;
}

export async function purchasesView(params: URLSearchParams): Promise<Response> {
  const path = purchasesPath(params);
  if (!path) return json({ error: "unknown view or bad filter" }, 400);
  const cfg = await purchasesConfig();
  if (!cfg) return json({ configured: false });
  try {
    const res = await fetch(`${cfg.url}${path}`, {
      headers: { "X-API-Key": cfg.key, Accept: "application/json" },
      signal: AbortSignal.timeout(20_000),
    });
    const body = (await res.json().catch(() => ({}))) as Record<string, unknown>;
    if (res.ok) return json(body);
    const detail = typeof body["detail"] === "string" ? body["detail"] : `purchases ${res.status}`;
    return json({ error: detail }, res.status === 404 ? 404 : 502);
  } catch {
    return json({ error: "Purchases service not reachable" }, 502);
  }
}
