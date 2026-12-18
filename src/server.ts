import "./lib/error-capture";

import { consumeLastCapturedError } from "./lib/error-capture";
import { renderErrorPage } from "./lib/error-page";
import { handleAuth } from "./lib/auth-gate";
import { clearResponseCache } from "./lib/response-cache";

type ServerEntry = {
  fetch: (request: Request, env: unknown, ctx: unknown) => Promise<Response> | Response;
};

let serverEntryPromise: Promise<ServerEntry> | undefined;

async function getServerEntry(): Promise<ServerEntry> {
  if (!serverEntryPromise) {
    serverEntryPromise = import("@tanstack/react-start/server-entry").then(
      (m) => (m.default ?? m) as ServerEntry,
    );
  }
  return serverEntryPromise;
}

// h3 swallows in-handler throws into a normal 500 Response with body
// {"unhandled":true,"message":"HTTPError"} — try/catch alone never fires for those.
async function normalizeCatastrophicSsrResponse(response: Response): Promise<Response> {
  if (response.status < 500) return response;
  const contentType = response.headers.get("content-type") ?? "";
  if (!contentType.includes("application/json")) return response;

  const body = await response.clone().text();
  if (!isH3SwallowedErrorBody(body)) return response;

  console.error(consumeLastCapturedError() ?? new Error(`h3 swallowed SSR error: ${body}`));
  return new Response(renderErrorPage(), {
    status: 500,
    headers: { "content-type": "text/html; charset=utf-8" },
  });
}

function isH3SwallowedErrorBody(body: string): boolean {
  try {
    const payload = JSON.parse(body) as { unhandled?: unknown; message?: unknown };
    return payload.unhandled === true && payload.message === "HTTPError";
  } catch {
    return false;
  }
}

// Health check for Dokploy / Docker: answered before the login gate (no data, no secrets needed).
const HEALTH_PATH = "/api/health";

export default {
  // The framework calls this handler as fetch(request) only: `env` and `ctx` can be undefined.
  async fetch(request: Request, env?: unknown, ctx?: unknown) {
    try {
      if (new URL(request.url).pathname === HEALTH_PATH)
        return new Response(JSON.stringify({ status: "ok" }), {
          status: 200,
          headers: { "content-type": "application/json", "cache-control": "no-store" },
        });
      // Login gate (single shared ID + password): fail-closed until DASHBOARD_* are set.
      const authResponse = await handleAuth(request);
      if (authResponse) return authResponse;
      const handler = await getServerEntry();
      const response = await handler.fetch(request, env, ctx);
      // A change (an approval, a send, an edit, an incoming webhook): the saved lists may be out of date now.
      if (request.method !== "GET" && request.method !== "HEAD") clearResponseCache();
      return await normalizeCatastrophicSsrResponse(response);
    } catch (error) {
      console.error(error);
      return new Response(renderErrorPage(), {
        status: 500,
        headers: { "content-type": "text/html; charset=utf-8" },
      });
    }
  },
};
