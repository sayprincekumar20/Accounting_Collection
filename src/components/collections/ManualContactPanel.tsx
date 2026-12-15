import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Loader2, Phone, Send } from "lucide-react";
import { getHandlerName } from "@/lib/handler-name";
import { dayDate, money } from "@/lib/client-list";
import type { ContactChannel, ContactClient } from "@/lib/contact-channels";

// Clients -> Contact: a manual reminder (text with the statement PDF, or one Grace call) to this client now, for the
// invoices AR ticks (all by default). AR reviews everything, then confirms (Prince, 15 Dec 2026). It is extra: the
// weekly automation still runs, and nothing is retried by itself.

interface Invoice {
  number: string;
  branch: string;
  due_date: string;
  balance: number;
  status: string;
  selected: boolean;
}
interface Preview {
  client_name: string;
  contact_person: string;
  phone: string;
  email: string;
  invoices: Invoice[];
  total: number;
  overdue: number;
  warnings: { kind: string; text: string }[];
  can_call_now: boolean;
}

const NAME: Record<ContactChannel, string> = {
  sms: "SMS",
  viber: "Viber",
  whatsapp: "WhatsApp",
  email: "Email",
  call: "Call",
};
const key = (i: Invoice) => `${i.branch}\u0000${i.number}`;

async function post(body: Record<string, unknown>) {
  const r = await fetch("/api/manual-contact", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const j = (await r.json().catch(() => ({}))) as Record<string, unknown>;
  if (!r.ok) throw new Error(String(j["error"] ?? `Failed (${r.status})`));
  return j;
}

export function ManualContactPanel({
  client,
  channel,
}: {
  client: ContactClient;
  channel: ContactChannel;
}) {
  const qc = useQueryClient();
  const { data, isLoading, error } = useQuery({
    queryKey: ["manual-contact-preview", client.client_id],
    queryFn: async () => (await post({ client_id: client.client_id })) as unknown as Preview,
    staleTime: 30_000,
  });
  const [unticked, setUnticked] = useState<Set<string>>(new Set());
  const [step, setStep] = useState<"pick" | "review" | "done">("pick");
  const [agree, setAgree] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  const name = NAME[channel];
  const isCall = channel === "call";

  if (isLoading)
    return (
      <p className="inline-flex items-center gap-1 text-xs text-muted-foreground">
        <Loader2 className="h-3 w-3 animate-spin" /> Loading the open invoices…
      </p>
    );
  if (error || !data)
    return (
      <p className="text-xs text-destructive">{(error as Error)?.message ?? "Not available"}</p>
    );

  const chosen = data.invoices.filter((i) => !unticked.has(key(i)));
  const total = chosen.reduce((sum, i) => sum + i.balance, 0);
  const excluded = data.invoices.filter((i) => unticked.has(key(i))).map((i) => i.number);
  const to =
    isCall || channel !== "email" ? data.phone || client.phone : data.email || client.email;
  const callClosed = isCall && !data.can_call_now;

  async function send() {
    const who = getHandlerName();
    if (!who) return;
    setBusy(true);
    try {
      const out = await post({
        client_id: client.client_id,
        action: "send",
        channel: isCall ? "voice" : channel,
        excluded_invoices: excluded,
        confirm_warnings: agree,
        sent_by: who,
      });
      const ok = ["SENT", "STARTED", "UNKNOWN"].includes(String(out["result"]));
      setResult({ ok, text: String(out["message"] ?? "") });
      setStep("done");
      void qc.invalidateQueries();
    } catch (e) {
      setResult({ ok: false, text: e instanceof Error ? e.message : "Not sent." });
      setStep("done");
    } finally {
      setBusy(false);
    }
  }

  if (step === "done" && result)
    return (
      <div className="space-y-2 text-sm">
        <p className={result.ok ? "text-success" : "text-destructive"}>{result.text}</p>
        <p className="text-xs text-muted-foreground">
          It is in the client's timeline with your name, the invoices and the PDF.
        </p>
        <button
          type="button"
          onClick={() => {
            setResult(null);
            setAgree(false);
            setStep("pick");
          }}
          className="rounded-lg border border-border px-3 py-1.5 text-xs font-semibold hover:bg-muted"
        >
          Back
        </button>
      </div>
    );

  if (step === "review")
    return (
      <div className="space-y-3 text-sm" aria-label="Review before sending">
        <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          Review before {isCall ? "calling" : "sending"}
        </p>
        <dl className="grid grid-cols-[7rem_1fr] gap-x-2 gap-y-1 text-xs">
          <dt className="text-muted-foreground">Customer</dt>
          <dd className="font-semibold">{data.client_name}</dd>
          <dt className="text-muted-foreground">Channel</dt>
          <dd>
            {isCall ? "Call with Grace" : name} to {to}
          </dd>
          <dt className="text-muted-foreground">Invoices</dt>
          <dd>{chosen.map((i) => i.number).join(", ")}</dd>
          <dt className="text-muted-foreground">Total</dt>
          <dd className="font-semibold tabular-nums">{money(total)}</dd>
          {!isCall && channel !== "sms" ? (
            <>
              <dt className="text-muted-foreground">PDF</dt>
              <dd>A new statement of these invoices, dated today, is attached</dd>
            </>
          ) : null}
        </dl>
        {data.warnings.length ? (
          <div className="rounded-xl border border-warning-strong/40 bg-warning-soft p-3 text-xs">
            {data.warnings.map((w) => (
              <p key={w.text} className="flex items-start gap-1 font-semibold text-warning-strong">
                <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" /> {w.text}
              </p>
            ))}
            <label className="mt-2 flex items-center gap-2">
              <input type="checkbox" checked={agree} onChange={(e) => setAgree(e.target.checked)} />
              I have read this and want to {isCall ? "call" : "send"} anyway
            </label>
          </div>
        ) : null}
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => setStep("pick")}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-semibold hover:bg-muted"
          >
            Back
          </button>
          <button
            type="button"
            disabled={busy || (data.warnings.length > 0 && !agree)}
            onClick={() => void send()}
            className="inline-flex items-center gap-1 rounded-lg bg-primary px-3 py-1.5 text-xs font-semibold text-primary-foreground disabled:opacity-40"
          >
            {busy ? (
              <Loader2 className="h-3 w-3 animate-spin" />
            ) : isCall ? (
              <Phone className="h-3 w-3" />
            ) : (
              <Send className="h-3 w-3" />
            )}
            {isCall ? "Call now" : `Send ${name} now`}
          </button>
        </div>
      </div>
    );

  return (
    <div className="space-y-2 text-sm">
      <p className="text-xs text-muted-foreground">
        {isCall
          ? "Grace calls the client once, now, about the ticked invoices. Not retried if unanswered."
          : `A ${name} reminder of the ticked invoices${channel === "sms" ? "" : " with a new statement PDF"}, sent now. Not retried if it fails.`}{" "}
        This is extra: the weekly reminder still goes out.
      </p>
      <ul className="max-h-48 space-y-1 overflow-y-auto rounded-xl border border-border p-2">
        {data.invoices.map((i) => (
          <li key={key(i)}>
            <label className="flex items-center gap-2 text-xs">
              <input
                type="checkbox"
                checked={!unticked.has(key(i))}
                onChange={(e) => {
                  const next = new Set(unticked);
                  if (e.target.checked) next.delete(key(i));
                  else next.add(key(i));
                  setUnticked(next);
                }}
                aria-label={`Include invoice ${i.number}`}
              />
              <span className="font-semibold">{i.number}</span>
              <span className="text-muted-foreground">{i.branch}</span>
              <span className="text-muted-foreground">due {dayDate(i.due_date)}</span>
              <span
                className={`ml-auto tabular-nums ${i.status === "OVERDUE" ? "text-destructive" : ""}`}
              >
                {money(i.balance)}
              </span>
            </label>
          </li>
        ))}
      </ul>
      <p className="text-xs">
        {chosen.length} of {data.invoices.length} invoices ·{" "}
        <span className="font-semibold tabular-nums">{money(total)}</span>
      </p>
      {callClosed ? (
        <p className="text-xs text-warning-strong">
          Grace only calls Monday to Friday, 12:00 to 18:00. Try again then.
        </p>
      ) : null}
      <button
        type="button"
        disabled={!chosen.length || callClosed}
        onClick={() => setStep("review")}
        className="rounded-lg bg-primary px-3 py-1.5 text-xs font-semibold text-primary-foreground disabled:opacity-40"
      >
        Review
      </button>
    </div>
  );
}
