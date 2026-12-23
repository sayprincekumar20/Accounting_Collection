// Login gate for every request: session cookie check, login / logout, fail-closed when the login
// settings are missing. Kept separate from server.ts so it can be unit-tested.
import { clearFailures, clientKey, isBlocked, recordFailure } from "./login-throttle";
import { getEnv } from "./env";
import { isForwardablePath, isMediaPath } from "./webhook-forward";
import {
  authConfig,
  clearedSessionCookie,
  readCookie,
  safeNext,
  SESSION_COOKIE,
  sessionCookie,
  sessionFor,
  sessionWho,
  signIn,
  teamAllows,
  teamHome,
  type Team,
  type Who,
} from "./auth";

export const PUBLIC_PATHS = new Set([
  "/login",
  "/api/auth/login",
  "/api/auth/logout",
  "/api/zoho-events",
]);
// Static files (built assets, icons) load without a session. Never for /api/ paths: an API route with an
// ID in the path (e.g. /api/dv-reviews/<id>) must not skip the login just because the ID ends in ".json".
export const isStaticAsset = (path: string) =>
  !path.startsWith("/api/") &&
  /\.(js|css|map|png|jpe?g|svg|ico|webp|gif|woff2?|ttf|txt|json)$/i.test(path);

// Document request upload page (customer or Account Owner, no login): only the page and its three engine
// calls, only with a well-formed code; the engine checks the code (unguessable, expires) on every call.
const UPLOAD_PAGE = /^\/upload\/[A-Za-z0-9_-]{30,64}$/;
const UPLOAD_API = /^\/api\/upload\/[A-Za-z0-9_-]{30,64}(\/(files|submit))?$/;
export const isUploadPath = (path: string) => UPLOAD_PAGE.test(path) || UPLOAD_API.test(path);

function isProviderMediaFetch(request: Request, path: string) {
  return (
    (request.method === "GET" || request.method === "HEAD") &&
    /^\/api\/outbound-media\/[a-f0-9]{64}$/.test(path)
  );
}

async function loadAuthConfig() {
  // Read the login settings the same way as every other secret (getEnv: the server environment).
  return authConfig({
    DASHBOARD_USER: await getEnv("DASHBOARD_USER"),
    DASHBOARD_PASSWORD: await getEnv("DASHBOARD_PASSWORD"),
    DASHBOARD_SESSION_SECRET: await getEnv("DASHBOARD_SESSION_SECRET"),
    DASHBOARD_AR_USER: await getEnv("DASHBOARD_AR_USER"),
    DASHBOARD_AR_PASSWORD: await getEnv("DASHBOARD_AR_PASSWORD"),
    DASHBOARD_SALES_USER: await getEnv("DASHBOARD_SALES_USER"),
    DASHBOARD_SALES_PASSWORD: await getEnv("DASHBOARD_SALES_PASSWORD"),
    DASHBOARD_EMPLOYEES: await getEnv("DASHBOARD_EMPLOYEES"),
  });
}

/** Who sent the signed-in request, or null; with a name only for an employee's own login. */
export async function requestWho(request: Request): Promise<Who | null> {
  const cfg = await loadAuthConfig();
  return cfg ? sessionWho(readCookie(request, SESSION_COOKIE), cfg) : null;
}

/** The team of the signed-in request, or null. For records such as the audit log. */
export async function requestTeam(request: Request): Promise<Team | null> {
  return (await requestWho(request))?.team ?? null;
}

export async function handleAuth(request: Request): Promise<Response | null> {
  const cfg = await loadAuthConfig();
  const url = new URL(request.url);
  const path = url.pathname;
  if (cfg && isProviderMediaFetch(request, path)) return null;
  if (!cfg) {
    // Fail closed: without DASHBOARD_USER / DASHBOARD_PASSWORD / DASHBOARD_SESSION_SECRET nobody can sign in,
    // so nothing but static files is served (previously the dashboard stayed open without a login).
    if (isStaticAsset(path)) return null;
    const body =
      "Dashboard login is not configured. Access is blocked until DASHBOARD_USER, DASHBOARD_PASSWORD and DASHBOARD_SESSION_SECRET are set.";
    return path.startsWith("/api/")
      ? new Response(JSON.stringify({ error: body }), {
          status: 503,
          headers: { "content-type": "application/json" },
        })
      : new Response(body, {
          status: 503,
          headers: { "content-type": "text/plain; charset=utf-8" },
        });
  }

  if (path === "/api/auth/login" && request.method === "POST") {
    const form = await request.formData().catch(() => null);
    const user = String(form?.get("username") || "").trim();
    const pass = String(form?.get("password") || "");
    const next = safeNext(String(form?.get("next") || "/"));
    const who = clientKey(request);
    if (isBlocked(who)) {
      return new Response(null, {
        status: 303,
        headers: { location: `/login?error=locked&next=${encodeURIComponent(next)}` },
      });
    }
    const person = await signIn(cfg, user, pass);
    if (person) {
      clearFailures(who);
      const to = teamAllows(person.team, next) ? next : teamHome(person.team);
      return new Response(null, {
        status: 303,
        headers: { location: to, "set-cookie": sessionCookie(await sessionFor(cfg, person)) },
      });
    }
    recordFailure(who);
    return new Response(null, {
      status: 303,
      headers: { location: `/login?error=1&next=${encodeURIComponent(next)}` },
    });
  }
  if (path === "/api/auth/logout") {
    return new Response(null, {
      status: 303,
      headers: { location: "/login", "set-cookie": clearedSessionCookie() },
    });
  }
  if (PUBLIC_PATHS.has(path) || isStaticAsset(path)) return null;
  if (isUploadPath(path)) return null;
  // Provider webhooks (exact paths only): the backend checks each provider's own secret or signature.
  if (isForwardablePath(path) || isMediaPath(path)) return null;

  const signedIn = await sessionWho(readCookie(request, SESSION_COOKIE), cfg);
  if (signedIn) {
    const { team, name } = signedIn;
    if (path === "/api/auth/me")
      return new Response(JSON.stringify({ team, ...(name ? { name } : {}) }), {
        status: 200,
        headers: { "content-type": "application/json", "cache-control": "no-store" },
      });
    if (teamAllows(team, path)) return null;
    // Signed in, but not this team's page: pages go to the team's home, APIs answer 403.
    return path.startsWith("/api/")
      ? new Response(JSON.stringify({ error: "Not available for this login" }), {
          status: 403,
          headers: { "content-type": "application/json" },
        })
      : new Response(null, { status: 303, headers: { location: teamHome(team) } });
  }

  if (path.startsWith("/api/")) {
    return new Response(JSON.stringify({ error: "Not signed in" }), {
      status: 401,
      headers: { "content-type": "application/json" },
    });
  }
  return new Response(null, {
    status: 303,
    headers: { location: `/login?next=${encodeURIComponent(path + url.search)}` },
  });
}
