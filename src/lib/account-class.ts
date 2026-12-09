// Which accounts are "Other accounts": never texted or called, statement PDF still allowed.
export type AccountClass = "internal" | "employee" | "not-sales-team";
export type OtherSection = "internal" | "not-sales-team";

const key = (v: unknown) =>
  String(v ?? "")
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .join(" ");

/** Zoho account owners who are Rare employees. Default: Mark Yap. Override with EMPLOYEE_OWNERS (comma separated). */
export function parseEmployeeOwners(raw: string | undefined): string[] {
  if (raw === undefined) return ["mark yap"];
  return raw.split(",").map(key).filter(Boolean);
}

export function isEmployeeOwner(owner: unknown, list: string[]): boolean {
  const k = key(owner);
  return k !== "" && list.includes(k);
}

/** Jackson Lim's accounts count as internal / employee accounts (never contacted). */
export function isJacksonLim(salesPerson: unknown): boolean {
  return key(salesPerson).includes("jackson lim");
}

export function accountClass(i: {
  internal_account: boolean;
  employee_account: boolean;
  sales_team: boolean | null;
}): AccountClass | null {
  if (i.internal_account) return "internal";
  if (i.employee_account) return "employee";
  if (i.sales_team === false) return "not-sales-team";
  return null;
}

/** Employee-owned accounts are shown together with the internal Rare accounts. */
export function otherSection(c: AccountClass): OtherSection {
  return c === "not-sales-team" ? "not-sales-team" : "internal";
}
