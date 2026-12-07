import { describe, expect, it } from "vitest";
import {
  accountClass,
  isEmployeeOwner,
  parseEmployeeOwners,
  otherSection,
} from "../src/lib/account-class";

describe("employee owners", () => {
  it("parses a comma list and defaults to Mark Yap", () => {
    expect(parseEmployeeOwners(undefined)).toEqual(["mark yap"]);
    expect(parseEmployeeOwners(" Mark  Yap, Jan ")).toEqual(["mark yap", "jan"]);
  });
  it("matches ignoring case and spacing", () => {
    expect(isEmployeeOwner("MARK   YAP", ["mark yap"])).toBe(true);
    expect(isEmployeeOwner("Carla", ["mark yap"])).toBe(false);
    expect(isEmployeeOwner("", ["mark yap"])).toBe(false);
  });
});

describe("account class", () => {
  const base = {
    internal_account: false,
    employee_account: false,
    sales_team: true as boolean | null,
  };
  it("normal sales-team accounts are not other accounts", () => {
    expect(accountClass(base)).toBeNull();
    expect(accountClass({ ...base, sales_team: null })).toBeNull();
  });
  it("internal wins over employee wins over not-sales-team", () => {
    expect(
      accountClass({ internal_account: true, employee_account: true, sales_team: false }),
    ).toBe("internal");
    expect(accountClass({ ...base, employee_account: true, sales_team: false })).toBe("employee");
    expect(accountClass({ ...base, sales_team: false })).toBe("not-sales-team");
  });
  it("employee and internal both land in the Internal section", () => {
    expect(otherSection("internal")).toBe("internal");
    expect(otherSection("employee")).toBe("internal");
    expect(otherSection("not-sales-team")).toBe("not-sales-team");
  });
});
