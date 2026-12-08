// The Engine page's "Contacts to fix" list as a spreadsheet for the AR team.
export interface EngineFixItem {
  payer_name: string;
  code: string;
  detail: string;
  /** The accounts in a parent problem, e.g. "A > B". */
  chain?: string | undefined;
  label?: string | undefined;
  how_to_fix?: string | undefined;
}

export const FIX_CSV_HEADER = [
  "Client",
  "Problem",
  "Accounts involved",
  "Invoices",
  "How to fix",
  "Code",
];

export function fixCsvRows(items: EngineFixItem[]): string[][] {
  return items
    .map((f) => [
      f.payer_name,
      f.label || f.code,
      f.chain ?? "",
      f.detail,
      f.how_to_fix ?? "",
      f.code,
    ])
    .sort(
      (a, b) => (a[1] ?? "").localeCompare(b[1] ?? "") || (a[0] ?? "").localeCompare(b[0] ?? ""),
    );
}
