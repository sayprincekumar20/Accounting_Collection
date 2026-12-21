// The three sections of Collection Approvals, with their clients and amounts, for the cards' breakdown (Prince,
// 21 Dec 2026). A 5+ branch client is counted in 5+ only, whatever it owes.

export interface SectionClient {
  overdue: number;
  total: number;
  multibranch: boolean;
}
export interface Section {
  key: "OVERDUE" | "CURRENT" | "MULTI";
  label: string;
  clients: number;
  amount: number;
}

export function sectionBreakdown(list: SectionClient[]): Section[] {
  const out: Section[] = [
    { key: "OVERDUE", label: "Overdue", clients: 0, amount: 0 },
    { key: "CURRENT", label: "Current only", clients: 0, amount: 0 },
    { key: "MULTI", label: "5+ branches (PDF only)", clients: 0, amount: 0 },
  ];
  for (const i of list) {
    const s = out[i.multibranch ? 2 : i.overdue > 0 ? 0 : 1]!;
    s.clients += 1;
    s.amount = Math.round((s.amount + i.total) * 100) / 100;
  }
  return out;
}
