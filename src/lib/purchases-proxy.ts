// SERVER-ONLY. Purchases pages reach the private rgf-purchases service (its copy of Zoho Books) through here. Only the
// known views and modules, only checked filters; the browser never sees the key. The one thing that can be saved is a
// draft bill (saveBill, Prince 23 Dec), by the admin login or an employee signed in with their own name (billSaver).
import { billSaver } from "@/lib/auth";
import { requestWho } from "@/lib/auth-gate";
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
  if (view === "bill-saving") return "/v1/purchases/bills/saving";
  if (view === "bill-options") return "/v1/purchases/bills/form-options";
  if (view === "bill-form") {
    const id = params.get("id") ?? "";
    return ID.test(id) ? `/v1/purchases/bills/${id}/form` : null;
  }
  if (view === "lookup") {
    const kind = params.get("kind");
    const q = params.get("q") ?? "";
    if ((kind !== "vendors" && kind !== "items") || q.length > 80) return null;
    return `/v1/purchases/bills/lookup/${kind}?${new URLSearchParams({ q })}`;
  }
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

/** Is this request sent by the Finance Hub's own page? (Another site cannot save a bill with someone's session.) */
function sameSite(request: Request): boolean {
  const from = request.headers.get("sec-fetch-site");
  if (from) return from === "same-origin";
  const origin = request.headers.get("origin");
  const host = request.headers.get("x-forwarded-host") ?? request.headers.get("host");
  try {
    return origin !== null && new URL(origin).host === (host ?? new URL(request.url).host);
  } catch {
    return false;
  }
}

const refuse = (error: string, status: number, code = "refused") => json({ error, code }, status);
const UNSURE =
  "No answer yet, so the bill may or may not be saved. Wait a minute, then press Save again: Zoho Books is checked first, so it is not saved twice.";

/** Create (no id) or edit a draft bill. rgf-purchases checks everything again and talks to Zoho. */
export async function saveBill(request: Request): Promise<Response> {
  if (!sameSite(request)) return refuse("Not sent from the Finance Hub", 403);
  const who = await requestWho(request);
  const saver = billSaver(who);
  if (!who || !saver) return refuse("This login cannot save bills. Use the admin login.", 403);
  const text = await request.text().catch(() => "");
  if (text.length > 300_000) return refuse("The bill is too large", 413);
  let input: { id?: unknown; form?: unknown };
  try {
    input = JSON.parse(text) as typeof input;
  } catch {
    return refuse("Bad request", 400);
  }
  const id = input?.id === undefined || input.id === null ? null : String(input.id);
  if ((id !== null && !ID.test(id)) || typeof input.form !== "object" || input.form === null)
    return refuse("Bad request", 400);
  const cfg = await purchasesConfig();
  if (!cfg) return refuse("Purchases is not connected", 503, "not_sent");
  let res: Response;
  try {
    res = await fetch(`${cfg.url}/v1/purchases/bills${id === null ? "" : `/${id}`}`, {
      method: id === null ? "POST" : "PUT",
      headers: {
        "X-API-Key": cfg.key,
        "Content-Type": "application/json",
        "X-Acting-User": encodeURIComponent(saver),
        "X-Acting-Login": who.login,
      },
      body: JSON.stringify(input.form),
      signal: AbortSignal.timeout(100_000),
    });
  } catch {
    return refuse(UNSURE, 504, "unclear");
  }
  const body = (await res.json().catch(() => null)) as Record<string, unknown> | null;
  if (res.ok && body) return json(body);
  if (typeof body?.["detail"] === "string")
    return refuse(body["detail"], res.status, String(body["code"] ?? "refused"));
  if (res.status === 422) return refuse(fieldProblem(body?.["detail"]), 422);
  return refuse(UNSURE, 504, "unclear");
}

/** The service's own field check, in words: "Bill number: String should have at least 1 character". */
function fieldProblem(detail: unknown): string {
  const first = (Array.isArray(detail) ? detail[0] : null) as {
    loc?: unknown[];
    msg?: string;
  } | null;
  const where = (first?.loc ?? [])
    .slice(1)
    .map((x) => (typeof x === "number" ? `line ${x + 1}` : String(x).replace(/_/g, " ")))
    .filter((x) => x !== "lines")
    .join(", ");
  return `Please check ${where || "the form"}${first?.msg ? `: ${first.msg}` : ""}`.slice(0, 300);
}
