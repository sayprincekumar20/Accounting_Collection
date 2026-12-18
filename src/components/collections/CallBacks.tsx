import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { PhoneIncoming } from "lucide-react";
import { ContactClientButton } from "@/components/collections/ContactClientDialog";
import { Panel } from "@/components/collections/Bits";
import { getHandlerName } from "@/lib/handler-name";
import { displayName, plural, relativeWhen } from "@/lib/inbox-format";

// To do -> Calls: people who called RGF Voice - PH (Grace's number) back and are not sales leads. They heard that the line is outgoing-only; AR clients got
// one thank-you text. AR calls them back by hand and presses Done; a new call opens the item again (Prince, 18 Dec 2026).

interface Row {
  phone: string;
  client_id: string;
  client_name: string;
  calls: number;
  last_call_at: string | null;
  texted: boolean;
}

export function CallBacks() {
  const qc = useQueryClient();
  const [msg, setMsg] = useState("");
  const { data } = useQuery({
    queryKey: ["callbacks"],
    refetchOnWindowFocus: true,
    queryFn: async () => {
      const r = await fetch("/api/callbacks");
      if (!r.ok) return { items: [] as Row[] };
      return (await r.json()) as { items: Row[] };
    },
  });
  const markDone = async (r: Row) => {
    const who = getHandlerName();
    if (!who) return;
    setMsg("");
    const res = await fetch("/api/callbacks", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ phone: r.phone, done_by: who }),
    });
    if (!res.ok) {
      const out = (await res.json().catch(() => ({}))) as { error?: string };
      setMsg(out.error || "Could not mark it done. Try again.");
      return;
    }
    await qc.invalidateQueries({ queryKey: ["callbacks"] });
  };
  const rows = data?.items ?? [];
  if (!rows.length) return null;
  return (
    <div className="mt-5">
      <Panel title="Called back" description={`${plural(rows.length, "customer")} called back`}>
        <p className="flex items-start gap-2 px-4 pt-3 text-sm text-muted-foreground">
          <PhoneIncoming className="mt-0.5 h-4 w-4 shrink-0" />
          These people called Grace's number. They heard it is for outgoing calls only. Please call
          them back, then press Done.
        </p>
        {msg ? <p className="px-4 pt-2 text-xs text-destructive">{msg}</p> : null}
        <ul className="divide-y divide-border">
          {rows.map((r) => {
            const name = r.client_id ? displayName(r.client_name) : "Unknown caller";
            return (
              <li
                key={r.phone}
                className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5 text-sm"
              >
                {r.client_id ? (
                  <a
                    href={`/clients/${encodeURIComponent(r.client_id)}`}
                    className="truncate font-semibold hover:underline"
                  >
                    {name}
                  </a>
                ) : (
                  <span className="truncate font-semibold">{name}</span>
                )}
                <span className="ml-auto shrink-0 text-right text-xs text-muted-foreground">
                  {[
                    `+${r.phone}`,
                    plural(r.calls, "call"),
                    r.client_id ? (r.texted ? "texted" : "not texted") : "not an AR client",
                    r.last_call_at ? `last ${relativeWhen(r.last_call_at)}` : "",
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
                <span className="flex shrink-0 items-center gap-1.5">
                  {r.client_id ? (
                    <ContactClientButton
                      label={`Contact ${name}`}
                      client={{
                        client_id: r.client_id,
                        client_name: r.client_name,
                        phone: r.phone,
                      }}
                    />
                  ) : null}
                  <button
                    type="button"
                    aria-label={`Done: ${name}`}
                    onClick={() => void markDone(r)}
                    className="h-8 rounded-lg border border-border px-2.5 text-xs font-semibold hover:bg-muted"
                  >
                    Done
                  </button>
                </span>
              </li>
            );
          })}
        </ul>
      </Panel>
    </div>
  );
}
