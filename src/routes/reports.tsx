import { useState } from "react";
import { createFileRoute } from "@tanstack/react-router";
import { AppShell } from "@/components/AppShell";
import { BatchReports } from "@/components/reports/BatchReports";
import { PeriodReport } from "@/components/reports/PeriodReports";

// Reports: three sections. Approval batch reports (one per approval: Collection Approvals, the AI assistant chat, or a
// list uploaded to the AI assistant), the Daily report and the Weekly report (Monday to Sunday). All from the
// reminder engine; only invoices the AR team approved count.
export const Route = createFileRoute("/reports")({
  head: () => ({
    meta: [
      { title: "Reports | Rare Global Food Finance Hub" },
      {
        name: "description",
        content:
          "Approval batch reports, the daily report and the weekly report from the reminder engine, with Excel downloads.",
      },
      { property: "og:title", content: "Reports | Rare Global Food Finance Hub" },
    ],
  }),
  component: ReportsPage,
});

const SECTIONS = [
  { id: "batches", label: "Approval batches" },
  { id: "daily", label: "Daily report" },
  { id: "weekly", label: "Weekly report" },
] as const;
type Section = (typeof SECTIONS)[number]["id"];

function ReportsPage() {
  const [section, setSection] = useState<Section>("batches");
  return (
    <AppShell
      title="Home"
      subtitle="Reports: each approval batch, and the daily and weekly results of the reminders"
    >
      <div role="tablist" aria-label="Reports" className="mb-5 flex flex-wrap gap-2">
        {SECTIONS.map((s) => (
          <button
            key={s.id}
            type="button"
            role="tab"
            aria-selected={section === s.id}
            onClick={() => setSection(s.id)}
            className={`rounded-lg px-4 py-2 text-sm font-semibold ${section === s.id ? "bg-primary text-primary-foreground" : "border border-border hover:bg-muted"}`}
          >
            {s.label}
          </button>
        ))}
      </div>
      {section === "batches" ? <BatchReports /> : <PeriodReport kind={section} />}
    </AppShell>
  );
}
