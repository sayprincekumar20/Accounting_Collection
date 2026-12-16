// The ZOHO FORM TEST ACCOUNT is the account used for live tests; the Overview leaves it out of every figure and list
// (Prince, 16 Dec). The backend's reports do the same unless asked (include_test=true).
const TEST_ACCOUNT = "zoho form test account";

export function isTestAccount(nameOrId: unknown): boolean {
  return String(nameOrId ?? "")
    .toLowerCase()
    .includes(TEST_ACCOUNT);
}

/** The rows whose client_id, client_name, client or company_key is not the test account. */
export function withoutTestAccount<T>(rows: T[]): T[] {
  return rows.filter((r) => {
    const x = r as Record<string, unknown>;
    return ![x["client_id"], x["client_name"], x["client"], x["company_key"]].some(isTestAccount);
  });
}
