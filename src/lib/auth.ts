// Single shared login for the dashboard (one ID + password, set in the server environment:
// DASHBOARD_USER, DASHBOARD_PASSWORD, optional DASHBOARD_SESSION_SECRET).
// Sessions are a signed cookie (HMAC-SHA256), so no database is needed.

export const SESSION_COOKIE = "rgf_session";
export const SESSION_MAX_AGE = 7 * 24 * 60 * 60; // 7 days, in seconds

export type Team = "admin" | "ar" | "sales" | "purchases";

/** One person's own login (Prince, 23 Dec: every bill saved needs the employee's name on the audit trail). Made with
 * `python -m app.tools.employee "Maria Santos" maria` on rgf-purchases; only a hash of the password is kept. */
export interface Employee {
  name: string;
  login: string;
  team: Exclude<Team, "sales">;
  /** "rounds.salthex.hashhex" (PBKDF2, SHA-256) */
  hash: string;
}

/** Who is signed in. `name` only for an employee's own login: a shared login does not say who the person is. */
export interface Who {
  team: Team;
  login: string;
  name?: string;
}

export interface AuthConfig {
  user: string;
  password: string;
  secret: string;
  /** Optional team logins (Prince, 18 Dec): DASHBOARD_AR_USER / _PASSWORD and DASHBOARD_SALES_USER / _PASSWORD. */
  teams?: { team: "ar" | "sales"; user: string; password: string }[];
  /** DASHBOARD_EMPLOYEES: `Name|login|role|hash` entries joined with ";". */
  employees?: Employee[];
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
  const shared = new Set([user, ...teams.map((t) => t.user)]);
  const employees = parseEmployees(String(e["DASHBOARD_EMPLOYEES"] || "")).filter(
    (p) => !shared.has(p.login),
  );
  return { user, password, secret, teams, ...(employees.length ? { employees } : {}) };
}

/** The employee logins in the settings; a broken or repeated entry is left out (that person cannot sign in). */
export function parseEmployees(text: string): Employee[] {
  const out = new Map<string, Employee>();
  for (const entry of text.split(";")) {
    const [name = "", login = "", team = "", hash = ""] = entry.split("|").map((x) => x.trim());
    if (!name || name.length > 80 || !/^[a-z0-9._-]{2,40}$/.test(login) || out.has(login)) continue;
    if (team !== "purchases" && team !== "ar" && team !== "admin") continue;
    const rounds = Number(/^(\d{5,7})\.[0-9a-f]{32}\.[0-9a-f]{64}$/.exec(hash)?.[1] ?? 0);
    if (rounds < 100_000 || rounds > 1_000_000) continue;
    out.set(login, { name, login, team, hash });
  }
  return [...out.values()];
}

async function passwordFits(hash: string, password: string): Promise<boolean> {
  const [rounds, salt = "", want = ""] = hash.split(".");
  const bytes = Uint8Array.from(salt.match(/../g) ?? [], (h) => parseInt(h, 16));
  const key = await crypto.subtle.importKey("raw", enc.encode(password), "PBKDF2", false, [
    "deriveBits",
  ]);
  const got = await crypto.subtle.deriveBits(
    { name: "PBKDF2", hash: "SHA-256", salt: bytes, iterations: Number(rounds) },
    key,
    256,
  );
  return safeEqual(
    [...new Uint8Array(got)].map((b) => b.toString(16).padStart(2, "0")).join(""),
    want,
  );
}

/** Whose name and password these are: a shared team login or one employee's own. */
export async function signIn(cfg: AuthConfig, user: string, pass: string): Promise<Who | null> {
  const team = matchLogin(cfg, user, pass);
  if (team) return { team, login: user };
  const person = (cfg.employees ?? []).find((p) => p.login === user.toLowerCase());
  if (!person || !(await passwordFits(person.hash, pass))) return null;
  return { team: person.team, login: person.login, name: person.name };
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
export function matchLogin(cfg: AuthConfig, user: string, pass: string): SharedTeam | null {
  if (safeEqual(user, cfg.user) && safeEqual(pass, cfg.password)) return "admin";
  for (const t of cfg.teams ?? [])
    if (safeEqual(user, t.user) && safeEqual(pass, t.password)) return t.team;
  return null;
}

/** The name on the audit trail for a saved bill, or null when this login may not save: an employee's own login, or the
 * shared admin login until roles are built (Prince, 23 Dec). A shared login does not say which person it was. */
export function billSaver(who: { team?: Team; name?: string } | null | undefined): string | null {
  return who?.name ?? (who?.team === "admin" ? "Admin (shared login)" : null);
}

/** What each team may open. The admin login opens everything. Pure. */
export function teamAllows(team: Team, path: string): boolean {
  if (team === "admin") return true;
  const dv =
    path === "/verification" || path.startsWith("/verification/") || path.startsWith("/api/dv-");
  if (team === "sales") return dv || path === "/api/auth/me";
  if (team === "purchases")
    return (
      path === "/purchases" ||
      path.startsWith("/purchases/") ||
      path === "/api/purchases" ||
      path.startsWith("/api/purchases/") ||
      path === "/api/auth/me"
    );
  return !dv; // ar
}

/** Where a team lands: the first page it may open. */
export const teamHome = (team: Team) =>
  team === "sales" ? "/verification" : team === "purchases" ? "/purchases/bills" : "/";

type SharedTeam = "admin" | "ar" | "sales";

async function token(cfg: AuthConfig, data: Record<string, string>): Promise<string> {
  const payload = b64url(
    enc.encode(JSON.stringify({ ...data, exp: Date.now() + SESSION_MAX_AGE * 1000 })),
  );
  return `${payload}.${await sign(cfg.secret, payload)}`;
}

/** The session after signIn(). An employee's session also ends when the password is changed. */
export async function sessionFor(cfg: AuthConfig, who: Who): Promise<string> {
  const person = who.name && (cfg.employees ?? []).find((p) => p.login === who.login);
  if (!person) return createSessionToken(cfg, who.team as SharedTeam);
  return token(cfg, { e: person.login, h: await sign(cfg.secret, person.hash) });
}

export async function createSessionToken(
  cfg: AuthConfig,
  team: SharedTeam = "admin",
): Promise<string> {
  const user = team === "admin" ? cfg.user : (cfg.teams ?? []).find((t) => t.team === team)!.user;
  return token(cfg, { u: user, t: team });
}

/** The signed-in team, or null for no valid session. */
export async function sessionTeam(
  token: string | undefined,
  cfg: AuthConfig,
): Promise<Team | null> {
  return (await sessionWho(token, cfg))?.team ?? null;
}

/** Who is signed in, or null for no valid session. A login removed from the settings ends its sessions. */
export async function sessionWho(token: string | undefined, cfg: AuthConfig): Promise<Who | null> {
  if (!token || !token.includes(".")) return null;
  const [payload, sig] = token.split(".");
  if (!payload || !sig) return null;
  if (!safeEqual(sig, await sign(cfg.secret, payload))) return null;
  try {
    const json = JSON.parse(atob(payload.replace(/-/g, "+").replace(/_/g, "/"))) as {
      u?: string;
      t?: string;
      e?: string;
      h?: string;
      exp?: number;
    };
    if (typeof json.exp !== "number" || json.exp <= Date.now()) return null;
    if (json.e !== undefined) {
      const p = (cfg.employees ?? []).find((x) => x.login === json.e);
      return p && safeEqual(String(json.h), await sign(cfg.secret, p.hash))
        ? { team: p.team, login: p.login, name: p.name }
        : null;
    }
    const team = json.t ?? "admin";
    if (team === "admin") return json.u === cfg.user ? { team, login: cfg.user } : null;
    const shared = (cfg.teams ?? []).find((t) => t.team === team);
    return shared && json.u === shared.user ? { team: shared.team, login: shared.user } : null;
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
