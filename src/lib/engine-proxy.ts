// SERVER-ONLY. The dashboard's window on the reminder engine in core/. Only the views and actions listed here can be
// reached; the browser never sees the backend key. Nothing here sends a message: "call-again" asks the backend, which
// still checks the outbound lock, the kill switch and the daily limit, and which only dials in core mode.
import { coreConfig, coreFetch } from "@/lib/core-client";

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const VIEWS: Record<string, string> = {
  status: "/v1/engine/status",
  alerts: "/v1/engine/alerts",
  queue: "/v1/engine/queue",
  "call-not-reached": "/v1/engine/call-not-reached",
  "contacts-to-fix": "/v1/engine/contacts-to-fix",
  readiness: "/v1/engine/readiness",
  "shadow-compare": "/v1/engine/shadow-compare",
  weekly: "/v1/engine/reports/weekly",
  "weekly.csv": "/v1/engine/reports/weekly.csv",
  plan: "/v1/engine/plan",
};
const KILL_KEYS = ["all", "voice", "sms", "viber", "whatsapp", "email"];
const SAFE = /^[\w .@+-]{0,80}$/;

export async function engineView(view: string, params: URLSearchParams): Promise<Response> {
  const path = VIEWS[view];
  if (!path) return json({ error: "unknown view" }, 400);
  if (!(await coreConfig())) return json({ configured: false });
  const qs = new URLSearchParams();
  for (const k of ["status", "kind", "q", "cycle_id"]) {
    const v = params.get(k);
    if (v && SAFE.test(v)) qs.set(k, v);
  }
  try {
    const res = await coreFetch(`${path}${qs.size ? `?${qs}` : ""}`, {
      method: "GET",
      actor: "dashboard",
    });
    if (!res.ok) return json({ error: `backend ${res.status}` }, 502);
    if (view === "weekly.csv")
      return new Response(await res.text(), {
        headers: {
          "Content-Type": "text/csv",
          "Content-Disposition": res.headers.get("content-disposition") ?? "attachment",
        },
      });
    return json({ configured: true, ...(await res.json()) });
  } catch {
    return json({ error: "backend not reachable" }, 502);
  }
}

interface ActionBody {
  action?: string;
  who?: string;
  key?: string;
  on?: boolean;
  reason?: string;
  id?: number;
}

export async function engineAction(input: unknown): Promise<Response> {
  const b = (input && typeof input === "object" ? input : {}) as ActionBody;
  const who = String(b.who ?? "").trim();
  if (!who || who.length > 80) return json({ error: "your name is required" }, 400);
  let path: string;
  let body: unknown;
  if (b.action === "kill-switch") {
    const reason = String(b.reason ?? "").trim();
    if (!KILL_KEYS.includes(String(b.key)) || typeof b.on !== "boolean")
      return json({ error: "key and on are required" }, 400);
    if (reason.length < 1 || reason.length > 300)
      return json({ error: "a reason is required" }, 400);
    path = "/v1/engine/kill-switch";
    body = { key: b.key, on: b.on, reason };
  } else if (b.action === "resolve-alert" || b.action === "call-again") {
    if (!Number.isInteger(b.id) || (b.id as number) < 1) return json({ error: "id required" }, 400);
    path =
      b.action === "call-again"
        ? `/v1/engine/queue/${b.id}/call-again`
        : `/v1/engine/alerts/${b.id}/resolve`;
    body = {};
  } else return json({ error: "unknown action" }, 400);
  if (!(await coreConfig())) return json({ error: "backend not configured" }, 409);
  try {
    const res = await coreFetch(path, { method: "POST", actor: who, body });
    return json(await res.json().catch(() => ({})), res.status);
  } catch {
    return json({ error: "backend not reachable" }, 502);
  }
}
