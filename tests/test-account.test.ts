// The ZOHO FORM TEST ACCOUNT is used for live tests and is kept out of the Overview's figures (Prince, 16 Dec).
import { describe, expect, it } from "vitest";
import { isTestAccount, withoutTestAccount } from "../src/lib/test-account";

describe("test account", () => {
  it("is recognised by its name or client id, in any case", () => {
    expect(isTestAccount("ZOHO FORM TEST ACCOUNT")).toBe(true);
    expect(isTestAccount("Zoho Form Test Account___x@y.z")).toBe(true);
    expect(isTestAccount("zoho form test account")).toBe(true);
    expect(isTestAccount("Acme Foods___a@b.c")).toBe(false);
    expect(isTestAccount(undefined)).toBe(false);
  });
  it("rows of the test account are dropped, whichever of client_id, client_name or company_key names it", () => {
    const rows = [
      { client_id: "ZOHO FORM TEST ACCOUNT___x" },
      { client_name: "Zoho Form Test Account" },
      { company_key: "zoho form test account" },
      { client_id: "Acme___a", client_name: "Acme" },
    ];
    expect(withoutTestAccount(rows)).toEqual([{ client_id: "Acme___a", client_name: "Acme" }]);
  });
});
