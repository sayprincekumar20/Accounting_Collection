import { useState } from "react";
import { FileText } from "lucide-react";
import { StatementLink } from "@/components/collections/StatementLink";
import {
  useStatementHistory,
  useStatements,
  type LatestStatement,
} from "@/components/collections/statements-data";

const day = (iso: string) =>
  new Date(iso).toLocaleString("en-PH", {
    timeZone: "Asia/Manila",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });

function one(s: LatestStatement) {
  const n = s.invoice_numbers?.length ?? 0;
  return `Statement v${s.version} (${day(s.confirmed_at)})${n ? ` · ${n} invoice${n === 1 ? "" : "s"}` : ""}`;
}

function Row({ s }: { s: LatestStatement }) {
  return (
    <li className="flex flex-wrap items-center gap-x-2">
      <a
        href={`/api/statements?file=${s.id}`}
        target="_blank"
        rel="noreferrer"
        title="Open a preview of this statement"
        className="inline-flex items-center gap-1 font-semibold text-primary hover:underline"
      >
        <FileText className="h-3 w-3" /> {one(s)}
      </a>
      <span className="text-muted-foreground">
        {s.total ? `PHP ${s.total} · ` : ""}
        {s.source === "approval" ? "made at approval" : `confirmed by ${s.confirmed_by}`}
      </span>
      {s.drive_file_id ? (
        <a
          href={`https://drive.google.com/file/d/${encodeURIComponent(s.drive_file_id)}/view`}
          target="_blank"
          rel="noreferrer"
          className="text-primary hover:underline"
        >
          Drive
        </a>
      ) : null}
    </li>
  );
}

/**
 * The statement PDFs the client was sent. Once the backend makes the PDF at approval, this shows the real PDF of each
 * approval (version, date, how many invoices) and lets staff open the earlier ones. Until then (or when the client has
 * none yet) it shows the old single Drive link, so nothing disappears.
 */
export function StatementHistory(props: {
  clientId: string;
  fileId?: string | null | undefined;
  at?: string | null | undefined;
}) {
  const { clientId, fileId, at } = props;
  const { data } = useStatements();
  const [open, setOpen] = useState(false);
  const mode = data?.mode ?? "n8n";
  const latest = data?.latest.find((l) => l.client_id === clientId);
  const past = useStatementHistory(clientId, open && mode !== "n8n");
  if (mode === "n8n" || !latest) return <StatementLink fileId={fileId} at={at} />;
  const older = (past.data ?? []).filter((s) => s.id !== latest.id);
  return (
    <span className="inline-block align-top">
      <ul>
        <Row s={latest} />
      </ul>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="mt-0.5 text-[10px] font-semibold text-muted-foreground hover:underline"
      >
        {open ? "Hide past statements" : "Past statements"}
      </button>
      {open ? (
        past.isLoading ? (
          <p>Loading…</p>
        ) : older.length ? (
          <ul className="mt-0.5 space-y-0.5">
            {older.map((s) => (
              <Row key={s.id} s={s} />
            ))}
          </ul>
        ) : (
          <p className="text-muted-foreground">No earlier statements.</p>
        )
      ) : null}
    </span>
  );
}
