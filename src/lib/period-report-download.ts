// Daily / weekly report as an Excel file in the browser (Reports page and the AI assistant): the server sends the
// sheets, the browser writes the .xlsx and saves it.
import type { Cell } from "@/lib/batch-report";

export async function downloadPeriodReport(kind: "daily" | "weekly", date: string) {
  const r = await fetch(`/api/period-report?kind=${kind}&date=${date}&format=xlsx`);
  const j = (await r.json().catch(() => ({}))) as {
    file_name?: string;
    sheets?: {
      name: string;
      rows: Cell[][];
      headerRow: number;
      boldRows: number;
      widths: number[];
    }[];
    error?: string;
  };
  if (!r.ok || !j.sheets) throw new Error(j.error || `Download failed (${r.status})`);
  const { buildXlsx } = await import("@/lib/xlsx-writer");
  const bytes = buildXlsx(j.sheets);
  const url = URL.createObjectURL(
    new Blob([bytes.slice().buffer as ArrayBuffer], {
      type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }),
  );
  const a = document.createElement("a");
  a.href = url;
  a.download = j.file_name || "Report.xlsx";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
