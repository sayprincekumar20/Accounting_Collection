// SERVER-ONLY. Client of the backend (core/), which does all the work since n8n was retired. Every dashboard
// server route reaches it with CORE_URL and CORE_API_KEY.
import { getEnv } from "@/lib/env";

export async function coreConfig(): Promise<{ url: string; key: string } | null> {
  const url = (await getEnv("CORE_URL"))?.trim().replace(/\/+$/, "");
  const key = (await getEnv("CORE_API_KEY"))?.trim();
  return url && key ? { url, key } : null;
}

/** A call to the backend as the person who is acting (their name is stamped on audit lines and approvals). */
export async function coreFetch(
  path: string,
  init: {
    method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
    body?: unknown;
    actor: string;
    timeoutMs?: number;
    /** Extra headers (e.g. the assistant's owner headers). */
    headers?: Record<string, string>;
  },
): Promise<Response> {
  const cfg = await coreConfig();
  if (!cfg) throw new Error("CORE_URL / CORE_API_KEY are not configured");
  return fetch(`${cfg.url}${path}`, {
    method: init.method,
    headers: {
      "Content-Type": "application/json",
      "X-API-Key": cfg.key,
      "X-Acting-User": encodeURIComponent(init.actor),
      ...init.headers,
    },
    ...(init.body === undefined ? {} : { body: JSON.stringify(init.body) }),
    signal: AbortSignal.timeout(init.timeoutMs ?? 30_000),
  });
}
