import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ContactClientButton } from "@/components/collections/ContactClientDialog";
import { getHandlerName } from "@/lib/handler-name";
import { PhoneCall } from "lucide-react";
import { Panel } from "@/components/collections/Bits";
import { displayName, plural, relativeWhen } from "@/lib/inbox-format";
import { withoutTestAccount } from "@/lib/test-account";

// Overview: clients Grace could not reach (the call and its retry unanswered). A friendly to-do for AR, never an
// escalation; each opens the client, where AR can call by hand, ask Grace to call again, or see the call history.

interface Row {
  client_id: string;
  client_name: string;
  call_followup: {
    queue_id?: number;
    since: string;
    contact_number?: string;
    attempts?: { at: string }[];
  } | null;
}

export function CallFollowUps() {
  const qc = useQueryClient();
  const [msg, setMsg] = useState("");
  // Done: AR handled it another way (paid, answered by email). Who and why are recorded; nothing is sent.
  const markDone = async (r: Row) => {
    const id = r.call_followup?.queue_id;
    if (!id) return;
    const note = window.prompt(
      `Why is ${displayName(r.client_name)} done? (optional, e.g. paid, answered by email)`,
      "",
    );
    if (note === null) return;
    const who = getHandlerName();
    if (!who) return;
    setMsg("");
    const res = await fetch("/api/followup-done", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ queue_id: id, note: note.trim(), done_by: who }),
    });
    if (!res.ok) {
      const out = (await res.json().catch(() => ({}))) as { error?: string };
      setMsg(out.error || "Could not mark it done. Try again.");
      return;
    }
    await qc.invalidateQueries({ queryKey: ["conversations", "followup"] });
  };
  const { data } = useQuery({
    queryKey: ["conversations", "followup"],
    refetchOnWindowFocus: true,
    queryFn: async () => {
      const r = await fetch("/api/conversations?state=followup");
      if (!r.ok) return { items: [] as Row[] };
      return (await r.json()) as { items: Row[] };
    },
  });
  // Only clients with an open follow-up (Grace's two calls unanswered this week), never the test account.
  const rows = withoutTestAccount(data?.items ?? []).filter((r) => r.call_followup);
  if (!rows.length) return null;
  return (
    <div className="mt-5">
      <Panel
        title="Call follow-ups"
        description={`${plural(rows.length, "customer")} to try by phone`}
      >
        <p className="flex items-start gap-2 px-4 pt-3 text-sm text-muted-foreground">
          <PhoneCall className="mt-0.5 h-4 w-4 shrink-0" />
          Grace tried calling these customers twice, but there was no answer. You can try contacting
          them manually.
        </p>
        {msg ? <p className="px-4 pt-2 text-xs text-destructive">{msg}</p> : null}
        <ul className="divide-y divide-border">
          {rows.slice(0, 8).map((r) => (
            <li
              key={r.client_id}
              className="flex items-center justify-between gap-3 px-4 py-2.5 text-sm"
            >
              <a
                href={`/clients/${encodeURIComponent(r.client_id)}`}
                className="truncate font-semibold hover:underline"
              >
                {displayName(r.client_name)}
              </a>
              <span className="ml-auto shrink-0 text-right text-xs text-muted-foreground">
                {[
                  r.call_followup?.attempts?.length
                    ? plural(r.call_followup.attempts.length, "call")
                    : "",
                  r.call_followup?.contact_number ?? "",
                  r.call_followup ? `last ${relativeWhen(r.call_followup.since)}` : "",
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </span>
              <span className="flex shrink-0 items-center gap-1.5">
                <ContactClientButton
                  label={`Contact ${displayName(r.client_name)}`}
                  client={{
                    client_id: r.client_id,
                    client_name: r.client_name,
                    phone: r.call_followup?.contact_number ?? "",
                  }}
                />
                <button
                  type="button"
                  aria-label={`Done: ${displayName(r.client_name)}`}
                  onClick={() => void markDone(r)}
                  className="h-8 rounded-lg border border-border px-2.5 text-xs font-semibold hover:bg-muted"
                >
                  Done
                </button>
              </span>
            </li>
          ))}
        </ul>
        {rows.length > 8 ? (
          <a href="/conversations" className="block px-4 py-2.5 text-xs font-semibold text-primary">
            See all {rows.length} in Messages
          </a>
        ) : null}
      </Panel>
    </div>
  );
}
