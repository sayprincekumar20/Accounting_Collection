import { createFileRoute } from "@tanstack/react-router";
import { periodReport, periodWorkbook } from "@/lib/period-report-server";

// Daily and weekly (Monday-Sunday, Manila) reports from the backend. ?format=xlsx gives the Excel content (the
// browser writes the file); otherwise the figures for the page.
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });

export const Route = createFileRoute("/api/period-report")({
  server: {
    handlers: {
      GET: async ({ request }) => {
        const p = new URL(request.url).searchParams;
        const kind = p.get("kind") === "weekly" ? "weekly" : "daily";
        const day = p.get("date") || "";
        if (!/^\d{4}-\d{2}-\d{2}$/.test(day))
          return json({ error: "date must be YYYY-MM-DD" }, 400);
        try {
          return json(
            p.get("format") === "xlsx"
              ? await periodWorkbook(kind, day)
              : await periodReport(kind, day),
          );
        } catch (err) {
          console.error("[period-report] error:", err);
          return json(
            { error: err instanceof Error ? err.message : "Could not build the report" },
            500,
          );
        }
      },
    },
  },
});
