import { useQuery } from "@tanstack/react-query";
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
    since: string;
    contact_number?: string;
    attempts?: { at: string }[];
  } | null;
}

export function CallFollowUps() {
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
              <span className="shrink-0 text-right text-xs text-muted-foreground">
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
