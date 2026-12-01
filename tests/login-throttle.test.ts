import { beforeEach, describe, expect, it } from "vitest";
import {
  MAX_FAILURES,
  WINDOW_MS,
  clearFailures,
  clientKey,
  isBlocked,
  recordFailure,
} from "../src/lib/login-throttle";

describe("login throttle", () => {
  beforeEach(() => clearFailures("1.2.3.4"));

  it("blocks after too many failures and recovers after the window", () => {
    const t0 = 1_000_000;
    for (let i = 0; i < MAX_FAILURES - 1; i++) recordFailure("1.2.3.4", t0 + i);
    expect(isBlocked("1.2.3.4", t0 + 100)).toBe(false);
    recordFailure("1.2.3.4", t0 + 200);
    expect(isBlocked("1.2.3.4", t0 + 300)).toBe(true);
    expect(isBlocked("1.2.3.4", t0 + WINDOW_MS + 1000)).toBe(false);
  });

  it("counts each address separately and a good login clears the count", () => {
    for (let i = 0; i < MAX_FAILURES; i++) recordFailure("1.2.3.4");
    expect(isBlocked("1.2.3.4")).toBe(true);
    expect(isBlocked("9.9.9.9")).toBe(false);
    clearFailures("1.2.3.4");
    expect(isBlocked("1.2.3.4")).toBe(false);
  });

  it("reads the caller from X-Forwarded-For", () => {
    const r = new Request("https://x", { headers: { "x-forwarded-for": "5.6.7.8, 10.0.0.1" } });
    expect(clientKey(r)).toBe("5.6.7.8");
    expect(clientKey(new Request("https://x"))).toBe("unknown");
  });
});
