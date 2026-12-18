// Single shared login for the dashboard (one ID + password, set in the server environment:
// DASHBOARD_USER, DASHBOARD_PASSWORD, optional DASHBOARD_SESSION_SECRET).
// Sessions are a signed cookie (HMAC-SHA256), so no database is needed.

export const SESSION_COOKIE = "rgf_session";
export const SESSION_MAX_AGE = 7 * 24 * 60 * 60; // 7 days, in seconds

export type Team = "admin" | "ar" | "sales";

export interface AuthConfig {
  user: string;
  password: string;
  secret: string;
  /** Optional team logins (Prince, 18 Dec): DASHBOARD_AR_USER / _PASSWORD and DASHBOARD_SALES_USER / _PASSWORD. */
  teams?: { team: Exclude<Team, "admin">; user: string; password: string }[];
}

/** Reads the login settings from the Worker env. Returns null when no password is set (login off). */
export function authConfig(env: unknown): AuthConfig | null {
  const e = (env || {}) as Record<string, unknown>;
  const password = String(e["DASHBOARD_PASSWORD"] || "");
  if (!password) return null;
  const user = String(e["DASHBOARD_USER"] || "admin");
  const secret =
    String(e["DASHBOARD_SESSION_SECRET"] || "") || `rgf-dashboard::${user}::${password}`;
  const teams: NonNullable<AuthConfig["teams"]> = [];
  for (const [team, key] of [
    ["ar", "AR"],
    ["sales", "SALES"],
  ] as const) {
    const u = String(e[`DASHBOARD_${key}_USER`] || "").trim();
    const p = String(e[`DASHBOARD_${key}_PASSWORD`] || "");
    if (u && p && u !== user) teams.push({ team, user: u, password: p });
  }
  return { user, password, secret, teams };
}

const enc = new TextEncoder();

function b64url(bytes: ArrayBuffer | Uint8Array): string {
  const arr = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  let s = "";
  for (const b of arr) s += String.fromCharCode(b);
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

async function sign(secret: string, data: string): Promise<string> {
  const key = await crypto.subtle.importKey(
    "raw",
    enc.encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  return b64url(await crypto.subtle.sign("HMAC", key, enc.encode(data)));
}

/** Constant-time string comparison (avoids leaking how many characters matched). */
export function safeEqual(a: string, b: string): boolean {
  const x = enc.encode(a);
  const y = enc.encode(b);
  let diff = x.length ^ y.length;
  const len = Math.max(x.length, y.length);
  for (let i = 0; i < len; i++) diff |= (x[i] ?? 0) ^ (y[i] ?? 0);
  return diff === 0;
}

/** The team whose name and password these are, or null. */
export function matchLogin(cfg: AuthConfig, user: string, pass: string): Team | null {
  if (safeEqual(user, cfg.user) && safeEqual(pass, cfg.password)) return "admin";
  for (const t of cfg.teams ?? [])
    if (safeEqual(user, t.user) && safeEqual(pass, t.password)) return t.team;
  return null;
}

/** What each team may open. The admin login opens everything. Pure. */
export function teamAllows(team: Team, path: string): boolean {
  if (team === "admin") return true;
  const dv =
    path === "/verification" || path.startsWith("/verification/") || path.startsWith("/api/dv-");
  if (team === "sales") return dv || path === "/api/auth/me";
  return !dv; // ar
}

/** Where a team lands: the first page it may open. */
export const teamHome = (team: Team) => (team === "sales" ? "/verification" : "/");

export async function createSessionToken(cfg: AuthConfig, team: Team = "admin"): Promise<string> {
  const user = team === "admin" ? cfg.user : (cfg.teams ?? []).find((t) => t.team === team)!.user;
  const payload = b64url(
    enc.encode(JSON.stringify({ u: user, t: team, exp: Date.now() + SESSION_MAX_AGE * 1000 })),
  );
  return `${payload}.${await sign(cfg.secret, payload)}`;
}

/** The signed-in team, or null for no valid session. A team login removed from the settings ends its sessions. */
export async function sessionTeam(
  token: string | undefined,
  cfg: AuthConfig,
): Promise<Team | null> {
  if (!token || !token.includes(".")) return null;
  const [payload, sig] = token.split(".");
  if (!payload || !sig) return null;
  if (!safeEqual(sig, await sign(cfg.secret, payload))) return null;
  try {
    const json = JSON.parse(atob(payload.replace(/-/g, "+").replace(/_/g, "/"))) as {
      u?: string;
      t?: string;
      exp?: number;
    };
    if (typeof json.exp !== "number" || json.exp <= Date.now()) return null;
    const team = (json.t ?? "admin") as Team;
    if (team === "admin") return json.u === cfg.user ? "admin" : null;
    const login = (cfg.teams ?? []).find((t) => t.team === team);
    return login && json.u === login.user ? team : null;
  } catch {
    return null;
  }
}

export async function isValidSession(token: string | undefined, cfg: AuthConfig): Promise<boolean> {
  return (await sessionTeam(token, cfg)) !== null;
}

export function readCookie(request: Request, name: string): string | undefined {
  const header = request.headers.get("cookie") || "";
  for (const part of header.split(";")) {
    const [k, ...v] = part.trim().split("=");
    if (k === name) return decodeURIComponent(v.join("="));
  }
  return undefined;
}

export function sessionCookie(token: string): string {
  return `${SESSION_COOKIE}=${encodeURIComponent(token)}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=${SESSION_MAX_AGE}`;
}

export function clearedSessionCookie(): string {
  return `${SESSION_COOKIE}=; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=0`;
}

/** Only allow redirects back into this dashboard (no open redirect). */
export function safeNext(next: string | null | undefined): string {
  const n = String(next || "/");
  // Same-site paths only. Browsers treat a backslash like a slash, so "/\\evil.example" means
  // "//evil.example" (another site): reject any backslash, and control characters (tab/newline tricks).
  if (!n.startsWith("/") || n.startsWith("//") || n.startsWith("/api/")) return "/";
  if (n.includes("\\") || [...n].some((ch) => ch.charCodeAt(0) < 32)) return "/";
  return n;
}
