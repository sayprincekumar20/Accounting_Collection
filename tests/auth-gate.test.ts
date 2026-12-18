import { beforeEach, describe, expect, it, vi } from "vitest";

// The gate reads the login settings through getEnv(); each test sets them.
let env: Record<string, string | undefined> = {};
vi.mock("../src/lib/env", () => ({ getEnv: async (k: string) => env[k] }));
const { handleAuth } = await import("../src/lib/auth-gate");
const { createSessionToken, SESSION_COOKIE } = await import("../src/lib/auth");

const CFG = {
  DASHBOARD_USER: "team",
  DASHBOARD_PASSWORD: "pw-123",
  DASHBOARD_SESSION_SECRET: "sess-secret",
};
const req = (path: string, init?: RequestInit) => new Request("https://dash.example" + path, init);

describe("login not configured: fail closed", () => {
  beforeEach(() => (env = {}));
  it("blocks pages with 503", async () => {
    const r = await handleAuth(req("/clients"));
    expect(r?.status).toBe(503);
  });
  it("blocks APIs with 503 JSON", async () => {
    const r = await handleAuth(req("/api/clients-list"));
    expect(r?.status).toBe(503);
    expect(r?.headers.get("content-type")).toContain("application/json");
  });
  it("still serves static files", async () => {
    expect(await handleAuth(req("/assets/index-abc.js"))).toBeNull();
  });
});

describe("login configured", () => {
  beforeEach(() => (env = { ...CFG }));
  it("redirects a page without a session to /login", async () => {
    const r = await handleAuth(req("/clients?x=1"));
    expect(r?.status).toBe(303);
    expect(r?.headers.get("location")).toBe("/login?next=%2Fclients%3Fx%3D1");
  });
  it("answers 401 for an API without a session", async () => {
    const r = await handleAuth(req("/api/clients-list"));
    expect(r?.status).toBe(401);
  });
  it("only bypasses login for a random-token outbound media GET", async () => {
    expect(await handleAuth(req(`/api/outbound-media/${"a".repeat(64)}`))).toBeNull();
    expect(
      (await handleAuth(req(`/api/outbound-media/${"a".repeat(64)}`, { method: "POST" })))?.status,
    ).toBe(401);
    expect(
      await handleAuth(req(`/api/outbound-media/${"a".repeat(64)}`, { method: "HEAD" })),
    ).toBeNull();
    expect((await handleAuth(req(`/api/outbound-media/${"z".repeat(64)}`)))?.status).toBe(401);
  });
  it("REGRESSION: an API path ending in .json/.txt/.png does NOT skip the login", async () => {
    for (const p of [
      "/api/dv-reviews/abc.json",
      "/api/dv-reviews/x.txt",
      "/api/clients-list.png",
    ]) {
      expect((await handleAuth(req(p)))?.status).toBe(401);
    }
  });
  it("lets /login and static files through", async () => {
    expect(await handleAuth(req("/login"))).toBeNull();
    expect(await handleAuth(req("/favicon.ico"))).toBeNull();
  });
  it("accepts a valid session cookie for pages and APIs", async () => {
    const t = await createSessionToken({
      user: CFG.DASHBOARD_USER,
      password: CFG.DASHBOARD_PASSWORD,
      secret: CFG.DASHBOARD_SESSION_SECRET,
    });
    const headers = { cookie: `${SESSION_COOKIE}=${t}` };
    expect(await handleAuth(req("/clients", { headers }))).toBeNull();
    expect(await handleAuth(req("/api/clients-list", { headers }))).toBeNull();
  });
  it("rejects a session signed with another secret", async () => {
    const t = await createSessionToken({ user: "team", password: "pw-123", secret: "other" });
    expect(
      (
        await handleAuth(
          req("/api/clients-list", { headers: { cookie: `${SESSION_COOKIE}=${t}` } }),
        )
      )?.status,
    ).toBe(401);
  });
  const login = (u: string, p: string, next = "/") => {
    const body = new URLSearchParams({ username: u, password: p, next });
    return req("/api/auth/login", {
      method: "POST",
      body,
      headers: { "content-type": "application/x-www-form-urlencoded" },
    });
  };
  it("logs in with the right password (sets a session cookie)", async () => {
    const r = await handleAuth(login("team", "pw-123", "/worklist"));
    expect(r?.status).toBe(303);
    expect(r?.headers.get("location")).toBe("/worklist");
    expect(r?.headers.get("set-cookie")).toContain(`${SESSION_COOKIE}=`);
  });
  it("refuses a wrong password (no cookie)", async () => {
    const r = await handleAuth(login("team", "wrong"));
    expect(r?.headers.get("location")).toContain("/login?error=1");
    expect(r?.headers.get("set-cookie")).toBeNull();
  });
  it("never redirects to another site after login", async () => {
    const r = await handleAuth(login("team", "pw-123", "https://evil.example"));
    expect(r?.headers.get("location")).toBe("/");
  });
  it("logout clears the cookie", async () => {
    const r = await handleAuth(req("/api/auth/logout"));
    expect(r?.headers.get("set-cookie")).toMatch(/Max-Age=0|expires=/i);
  });
});

describe("document request upload page (no login)", () => {
  const code = "aB3_dE6-gH9iJ2kL5mN8oP1qR4sT7uV0wX3yZ6";
  it("opens only the page and its three engine calls with a well-formed code", async () => {
    const { isUploadPath } = await import("../src/lib/auth-gate");
    expect(isUploadPath(`/upload/${code}`)).toBe(true);
    expect(isUploadPath(`/api/upload/${code}`)).toBe(true);
    expect(isUploadPath(`/api/upload/${code}/files`)).toBe(true);
    expect(isUploadPath(`/api/upload/${code}/submit`)).toBe(true);
    expect(isUploadPath("/upload/short")).toBe(false);
    expect(isUploadPath(`/api/upload/${code}/other`)).toBe(false);
    expect(isUploadPath(`/api/dv-requests`)).toBe(false);
    expect(isUploadPath(`/verification`)).toBe(false);
    expect(isUploadPath(`/upload/${code}/../../verification`)).toBe(false);
  });
});

describe("team logins (Prince, 18 Dec): AR sees all but Document Verification, Sales only Document Verification", () => {
  const TEAMS = {
    ...CFG,
    DASHBOARD_AR_USER: "ar",
    DASHBOARD_AR_PASSWORD: "ar-pw-456",
    DASHBOARD_SALES_USER: "sales",
    DASHBOARD_SALES_PASSWORD: "sales-pw-789",
  };
  beforeEach(() => (env = { ...TEAMS }));
  const login = async (username: string, password: string) => {
    const body = new FormData();
    body.set("username", username);
    body.set("password", password);
    body.set("next", "/");
    const r = await handleAuth(req("/api/auth/login", { method: "POST", body }));
    return r!;
  };
  const cookieOf = (r: Response) => (r.headers.get("set-cookie") ?? "").split(";")[0]!;
  const asCookie = (cookie: string, path: string) => handleAuth(req(path, { headers: { cookie } }));

  it("each team signs in with its own name and password; the Sales login lands on Document Verification", async () => {
    const ar = await login("ar", "ar-pw-456");
    expect(ar.headers.get("location")).toBe("/");
    expect(cookieOf(ar)).toContain(SESSION_COOKIE);
    const sales = await login("sales", "sales-pw-789");
    expect(sales.headers.get("location")).toBe("/verification");
    expect((await login("ar", "sales-pw-789")).headers.get("location")).toContain("error=1");
  });
  it("the AR login opens AR pages and Sales Orders, never Document Verification", async () => {
    const c = cookieOf(await login("ar", "ar-pw-456"));
    expect(await asCookie(c, "/approvals")).toBeNull();
    expect(await asCookie(c, "/sales-orders")).toBeNull();
    expect(await asCookie(c, "/api/clients-list")).toBeNull();
    expect((await asCookie(c, "/verification"))?.status).toBe(303);
    expect((await asCookie(c, "/verification/requests"))?.headers.get("location")).toBe("/");
    expect((await asCookie(c, "/api/dv-reviews"))?.status).toBe(403);
  });
  it("the Sales login opens Document Verification only", async () => {
    const c = cookieOf(await login("sales", "sales-pw-789"));
    expect(await asCookie(c, "/verification")).toBeNull();
    expect(await asCookie(c, "/verification/batches")).toBeNull();
    expect(await asCookie(c, "/api/dv-reviews")).toBeNull();
    expect((await asCookie(c, "/"))?.headers.get("location")).toBe("/verification");
    expect((await asCookie(c, "/sales-orders"))?.status).toBe(303);
    expect((await asCookie(c, "/api/clients-list"))?.status).toBe(403);
  });
  it("the admin login still opens everything", async () => {
    const c = cookieOf(await login("team", "pw-123"));
    for (const p of ["/", "/verification", "/api/dv-reviews", "/sales-orders", "/api/clients-list"])
      expect(await asCookie(c, p), p).toBeNull();
  });
  it("without team logins set, only the admin login exists", async () => {
    env = { ...CFG };
    expect((await login("ar", "ar-pw-456")).headers.get("location")).toContain("error=1");
  });
  it("tells the page which team is signed in", async () => {
    const c = cookieOf(await login("sales", "sales-pw-789"));
    const r = await asCookie(c, "/api/auth/me");
    expect(await r!.json()).toEqual({ team: "sales" });
  });
});
