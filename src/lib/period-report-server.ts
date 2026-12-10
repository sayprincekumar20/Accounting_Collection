// SERVER-ONLY. Daily and weekly (Monday-Sunday) reports from the backend, and their Excel content.
// The weekly file's "AR invoices" sheet reuses the batch report's 22 AR columns, for the approved invoices of every
// client with activity that week (each client through its latest approval before the week ended); the remarks it
// carries are saved in the backend so next week shows them as "remarks from last week".
import { coreFetch } from "@/lib/core-client";
import { fetchAllDataTableRows } from "@/lib/n8n-datatable";
import { AR_COLUMNS, batchReportRows, companyKey, type Cell } from "./batch-report";
import { computeBatches } from "./batch-report-server";
import {
  actionRows,
  clientRows,
  dayRows,
  periodFileName,
  summaryRows,
  type PeriodAction,
  type PeriodClient,
  type PeriodSummary,
} from "./period-report";

type Row = Record<string, unknown>;
const WEEKLY_REMARKS = "6YWtxR7cYbBfgkYS";

export interface PeriodReport {
  date?: string;
  week_start?: string;
  week_end?: string;
  start: string;
  end: string;
  summary: PeriodSummary;
  actions: PeriodAction[];
  clients: (PeriodClient & { key: string })[];
  days?: { date: string; summary: PeriodSummary }[];
  previous?: PeriodSummary;
}

export async function periodReport(kind: "daily" | "weekly", day: string): Promise<PeriodReport> {
  const path =
    kind === "daily"
      ? `/v1/reports/daily?date=${encodeURIComponent(day)}`
      : `/v1/reports/weekly?week=${encodeURIComponent(day)}`;
  const res = await coreFetch(path, { method: "GET", actor: "dashboard", timeoutMs: 60_000 });
  if (!res.ok) throw new Error(`The backend could not build the report (${res.status})`);
  return (await res.json()) as PeriodReport;
}

const MONTHS = [
  "JANUARY",
  "FEBRUARY",
  "MARCH",
  "APRIL",
  "MAY",
  "JUNE",
  "JULY",
  "AUGUST",
  "SEPTEMBER",
  "OCTOBER",
  "NOVEMBER",
  "DECEMBER",
];
const longDate = (ymd: string) => {
  const d = new Date(ymd + "T00:00:00Z");
  return `${MONTHS[d.getUTCMonth()]} ${d.getUTCDate()}, ${d.getUTCFullYear()}`;
};

/** The 22 AR columns for the approved invoices of the week's clients, plus the remarks to keep for this week. */
async function weeklyArRows(report: PeriodReport): Promise<{
  rows: Cell[][];
  remarks: { client_id: string; invoice_number: string; remarks: string }[];
}> {
  const keys = new Set(report.clients.map((c) => c.key));
  const end = report.end;
  const { results, clients } = await computeBatches();
  const weeklyRemarks = await fetchAllDataTableRows<Row>(WEEKLY_REMARKS).catch(() => [] as Row[]);
  const rows: Cell[][] = [];
  const remarks: { client_id: string; invoice_number: string; remarks: string }[] = [];
  const done = new Set<string>();
  // results are newest first: the first batch found for a client is its latest approval before the week ended.
  for (const r of results) {
    if (r.batch.approved_at >= end) continue;
    r.batch.clients.forEach((bc, i) => {
      const key = companyKey(bc.client_id);
      if (!keys.has(key) || done.has(key)) return;
      done.add(key);
      const one = batchReportRows({
        batch: { ...r.batch, clients: [bc] },
        outcomes: [r.outcomes[i]!],
        clients,
        weeklyRemarks,
      });
      for (const row of one.slice(8)) {
        rows.push(row.slice(0, AR_COLUMNS.length));
        if (row[5])
          remarks.push({
            client_id: bc.client_id,
            invoice_number: String(row[5]),
            remarks: String(row[18] ?? ""),
          });
      }
    });
  }
  rows.sort(
    (x, y) => String(x[3]).localeCompare(String(y[3])) || String(x[5]).localeCompare(String(y[5])),
  );
  return { rows, remarks };
}

export async function periodWorkbook(kind: "daily" | "weekly", day: string) {
  const report = await periodReport(kind, day);
  const start = kind === "daily" ? (report.date ?? day) : (report.week_start ?? day);
  const title =
    kind === "daily"
      ? `DAILY REPORT: ${longDate(start)}`
      : `WEEKLY REPORT: ${longDate(start)} TO ${longDate(report.week_end ?? start)} (MONDAY TO SUNDAY)`;
  const sheets: {
    name: string;
    rows: Cell[][];
    headerRow: number;
    boldRows: number;
    widths: number[];
  }[] = [
    {
      name: "Summary",
      rows: summaryRows(title, report.summary, kind === "weekly" ? report.previous : undefined),
      headerRow: 2,
      boldRows: 1,
      widths: [34, 14, 14],
    },
  ];
  if (kind === "weekly" && report.days)
    sheets.push({
      name: "Day by day",
      rows: dayRows(report.days),
      headerRow: 0,
      boldRows: 0,
      widths: [14, 12, 12, 11, 11, 10, 8, 10, 12, 9, 10, 12, 12],
    });
  sheets.push({
    name: "Clients",
    rows: clientRows(report.clients),
    headerRow: 0,
    boldRows: 0,
    widths: [40, 12, 10, 10, 10, 8, 10, 12, 9, 13, 11, 13],
  });
  if (kind === "weekly") {
    const ar = await weeklyArRows(report);
    sheets.push({
      name: "AR invoices",
      rows: [AR_COLUMNS as unknown as Cell[], ...ar.rows],
      headerRow: 0,
      boldRows: 0,
      widths: [
        16, 16, 10, 34, 30, 14, 11, 12, 11, 13, 13, 11, 12, 12, 12, 12, 12, 26, 40, 26, 12, 40,
      ],
    });
    // Only the current week keeps its remarks: a finished week keeps what it had (never today's view of it).
    if (ar.remarks.length && Date.parse(report.end) > Date.now())
      await coreFetch(`/v1/reports/weekly/remarks?week=${encodeURIComponent(start)}`, {
        method: "POST",
        actor: "dashboard",
        body: { rows: ar.remarks },
      }).catch((e) => console.warn("[period-report] remarks not saved:", String(e).slice(0, 120)));
  }
  sheets.push({
    name: "Actions",
    rows: actionRows(report.actions),
    headerRow: 0,
    boldRows: 0,
    widths: [18, 40, 60],
  });
  return { file_name: periodFileName(kind, start), sheets };
}
