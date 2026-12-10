import { FileText } from "lucide-react";
import { StatementLink } from "@/components/collections/StatementLink";
import { useStatements } from "@/components/collections/statements-data";

const when = (iso: string) =>
  new Date(iso).toLocaleString("en-PH", {
    timeZone: "Asia/Manila",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
const CHANNEL: Record<string, string> = {
  email: "Email",
  sms: "SMS",
  viber: "Viber",
  whatsapp: "WhatsApp",
};
const company = (id: string) => id.split("___")[0]!.trim().toLowerCase();

/**
 * The latest statement PDF the customer really received: the one attached to a reminder that was sent (Prince, 10 Dec).
 * A statement that was only built (at approval) is not shown here; "Preview statement" shows what would be sent.
 * While statements are still on n8n it keeps the old single Drive link, so nothing disappears.
 */
export function StatementHistory(props: {
  clientId: string;
  fileId?: string | null | undefined;
  at?: string | null | undefined;
}) {
  const { clientId, fileId, at } = props;
  const { data } = useStatements();
  const mode = data?.mode ?? "n8n";
  if (mode === "n8n") return <StatementLink fileId={fileId} at={at} />;
  const got =
    data?.received?.find((r) => r.client_id === clientId) ??
    data?.received?.find((r) => company(r.client_id) === company(clientId));
  if (!got) return <span className="text-muted-foreground">No statement sent yet</span>;
  return (
    <a
      href={`/api/statements?file=${got.id}`}
      target="_blank"
      rel="noreferrer"
      title="Open a preview of the statement the customer received"
      className="inline-flex items-center gap-1 font-semibold text-primary hover:underline"
    >
      <FileText className="h-3 w-3" /> Statement received: v{got.version} · via{" "}
      {CHANNEL[got.channel] ?? got.channel}, {when(got.sent_at)}
    </a>
  );
}
