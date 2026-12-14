import { useCallback, useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { FileSearch, FileText } from "lucide-react";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { statementFileName } from "@/lib/statement-file";
import { useStatements, type LatestStatement } from "@/components/collections/statements-data";

type Phase = "loading" | "ready" | "confirming" | "confirmed" | "error";

function StatementDialog(props: {
  clientId: string;
  clientName: string;
  excluded: string[];
  canConfirm: boolean;
  who: string;
  /** Other accounts: never sent to anyone, so the PDF is only previewed and downloaded. */
  downloadOnly?: boolean | undefined;
  onClose: () => void;
}) {
  const { clientId, clientName, excluded, canConfirm, who, downloadOnly, onClose } = props;
  const qc = useQueryClient();
  const [phase, setPhase] = useState<Phase>("loading");
  const [url, setUrl] = useState("");
  const [hash, setHash] = useState("");
  const [fileName, setFileName] = useState("");
  const [confirmedId, setConfirmedId] = useState<number | null>(null);
  const [message, setMessage] = useState("");
  const urlRef = useRef("");

  const load = useCallback(async () => {
    setPhase("loading");
    setMessage("");
    try {
      const res = await fetch("/api/statements", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: "preview",
          client_id: clientId,
          excluded_invoices: excluded,
          approved_by: who,
        }),
      });
      if (!res.ok) {
        const out = (await res.json().catch(() => ({}))) as { error?: string };
        throw new Error(out.error || `The preview could not be made (${res.status}).`);
      }
      const blob = await res.blob();
      if (urlRef.current) URL.revokeObjectURL(urlRef.current);
      urlRef.current = URL.createObjectURL(blob);
      setUrl(urlRef.current);
      setHash(res.headers.get("X-Content-Hash") ?? "");
      const named = res.headers.get("X-File-Name");
      setFileName(named ? decodeURIComponent(named) : statementFileName(clientName));
      setPhase("ready");
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "The preview could not be made.");
      setPhase("error");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clientId, who, excluded.join("|")]);

  useEffect(() => {
    void load();
    return () => {
      if (urlRef.current) URL.revokeObjectURL(urlRef.current);
    };
  }, [load]);

  async function confirm() {
    setPhase("confirming");
    try {
      const res = await fetch("/api/statements", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: "confirm",
          client_id: clientId,
          excluded_invoices: excluded,
          approved_by: who,
          expected_hash: hash,
        }),
      });
      const out = (await res.json().catch(() => ({}))) as {
        error?: string;
        version?: number;
        id?: number;
      };
      if (res.status === 409) {
        await load();
        setMessage(
          "The invoices changed after the preview was made. Here is the new preview: check it, then confirm.",
        );
        return;
      }
      if (!res.ok) throw new Error(out.error || `Confirming failed (${res.status}).`);
      setMessage(`Confirmed as version ${out.version ?? ""}.`);
      setConfirmedId(typeof out.id === "number" ? out.id : null);
      setPhase("confirmed");
      await qc.invalidateQueries({ queryKey: ["statements"] });
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Confirming failed.");
      setPhase("error");
    }
  }

  return (
    <Dialog open onOpenChange={(o) => (!o ? onClose() : undefined)}>
      <DialogContent className="max-w-3xl">
        <DialogHeader>
          <DialogTitle>Statement for {clientName}</DialogTitle>
        </DialogHeader>
        <p className="text-xs text-muted-foreground">
          {downloadOnly
            ? "The statement with only the chosen invoices. Saving keeps this version; nothing is sent to the client."
            : "This is what the client will receive, with only the ticked invoices."}
          {downloadOnly
            ? ""
            : canConfirm
              ? " Confirming records that you checked this PDF."
              : " (Preview only.)"}
        </p>
        {phase === "loading" || phase === "confirming" ? (
          <p className="py-10 text-center text-sm">Please wait…</p>
        ) : null}
        {url && (phase === "ready" || phase === "confirming" || phase === "confirmed") ? (
          <iframe
            title="Statement preview"
            src={`${url}#toolbar=0`}
            className="h-[60vh] w-full rounded border border-border"
          />
        ) : null}
        {message ? (
          <p
            role="status"
            className={`text-sm font-semibold ${phase === "error" ? "text-destructive" : "text-primary"}`}
          >
            {message}
          </p>
        ) : null}
        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            className="rounded-md border border-border px-3 py-1.5 text-sm font-semibold hover:bg-muted"
          >
            Close
          </button>
          {url ? (
            <a
              href={url}
              download={fileName || statementFileName(clientName)}
              className="rounded-md border border-border px-3 py-1.5 text-sm font-semibold hover:bg-muted"
            >
              Download PDF
            </a>
          ) : null}
          {phase === "confirmed" && confirmedId !== null ? (
            <a
              href={`/api/statements?file=${confirmedId}`}
              className="rounded-md bg-primary px-3 py-1.5 text-sm font-semibold text-primary-foreground"
            >
              Download confirmed PDF
            </a>
          ) : null}
          {canConfirm && phase === "ready" ? (
            <button
              type="button"
              onClick={() => void confirm()}
              className="rounded-md bg-primary px-3 py-1.5 text-sm font-semibold text-primary-foreground"
            >
              Confirm this PDF
            </button>
          ) : null}
        </div>
      </DialogContent>
    </Dialog>
  );
}

export interface PickInvoice {
  number: string;
  due: string;
  balance: number;
}

const pesoShort = (v: number) =>
  "PHP " +
  Number(v || 0).toLocaleString("en-PH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const dayShort = (v: string) =>
  v ? new Date(v).toLocaleDateString("en-PH", { month: "short", day: "numeric" }) : "";

/** A dropdown of the client's open invoices with a tick box each: the ticked ones go into the PDF. */
function InvoicePicker({
  invoices,
  unticked,
  onChange,
}: {
  invoices: PickInvoice[];
  unticked: Set<string>;
  onChange: (next: Set<string>) => void;
}) {
  const [open, setOpen] = useState(false);
  const chosen = invoices.filter((v) => !unticked.has(v.number));
  const total = chosen.reduce((sum, v) => sum + Number(v.balance || 0), 0);
  const label =
    chosen.length === invoices.length
      ? `Invoices in PDF: all ${invoices.length}`
      : `Invoices in PDF: ${chosen.length} of ${invoices.length}`;
  return (
    <span className="relative inline-block">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="inline-flex items-center gap-1 rounded-md border border-border px-1.5 py-0.5 text-[10px] font-semibold hover:bg-muted"
      >
        {label} ▾
      </button>
      {open ? (
        <div
          className="absolute left-0 z-30 mt-1 w-80 rounded-lg border border-border bg-card p-2 text-xs shadow-lg"
          onKeyDown={(e) => {
            if (e.key === "Escape") setOpen(false);
          }}
        >
          <div className="mb-1 flex items-center gap-2">
            <button
              type="button"
              onClick={() => onChange(new Set())}
              className="rounded border border-border px-1.5 py-0.5 font-semibold hover:bg-muted"
            >
              All
            </button>
            <button
              type="button"
              onClick={() => onChange(new Set(invoices.map((v) => v.number)))}
              className="rounded border border-border px-1.5 py-0.5 font-semibold hover:bg-muted"
            >
              None
            </button>
            <span className="ml-auto font-semibold tabular-nums">{pesoShort(total)}</span>
          </div>
          <ul className="max-h-64 overflow-y-auto">
            {invoices.map((v) => (
              <li key={v.number}>
                <label className="flex cursor-pointer items-center gap-2 rounded px-1 py-1 hover:bg-muted">
                  <input
                    type="checkbox"
                    aria-label={`Include invoice ${v.number}`}
                    checked={!unticked.has(v.number)}
                    onChange={() => {
                      const next = new Set(unticked);
                      if (next.has(v.number)) next.delete(v.number);
                      else next.add(v.number);
                      onChange(next);
                    }}
                    className="h-3.5 w-3.5 accent-primary"
                  />
                  <span className="font-semibold">{v.number}</span>
                  <span className="text-muted-foreground">
                    {v.due ? `due ${dayShort(v.due)}` : ""}
                  </span>
                  <span className="ml-auto tabular-nums">{pesoShort(v.balance)}</span>
                </label>
              </li>
            ))}
          </ul>
          <div className="mt-1 text-right">
            <button
              type="button"
              onClick={() => setOpen(false)}
              className="rounded bg-primary px-2 py-0.5 font-semibold text-primary-foreground"
            >
              Done
            </button>
          </div>
        </div>
      ) : null}
    </span>
  );
}

const approvedWhen = (iso: string) =>
  new Date(iso).toLocaleString("en-PH", {
    timeZone: "Asia/Manila",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });

/** One stored PDF as a link: its "As of" date, total, and who approved it when. */
function PdfLink(props: { pdf: LatestStatement; label: string; title: string; className: string }) {
  const { pdf, label, title, className } = props;
  return (
    <a
      href={`/api/statements?file=${pdf.id}`}
      target="_blank"
      rel="noreferrer"
      title={title}
      className={`inline-flex items-center gap-1 text-[10px] font-semibold hover:underline ${className}`}
    >
      <FileText className="h-3 w-3" /> {label}
      {pdf.as_of ? ` As of ${pdf.as_of} ·` : ""} PHP {pdf.total} · approved by {pdf.confirmed_by},{" "}
      {approvedWhen(pdf.confirmed_at)}
    </a>
  );
}

/** Preview (and, for an approved client, confirm) the statement PDF. Shows nothing until the backend is switched on. */
export function StatementActions(props: {
  clientId: string;
  clientName: string;
  excluded: string[];
  approved: boolean;
  getName: () => string;
  /** Other accounts: never sent anything, so the PDF is only previewed and downloaded (nothing saved or confirmed). */
  pdfWithoutApproval?: boolean;
  /** Other accounts: pick the invoices that go into the PDF from a dropdown. */
  invoices?: PickInvoice[];
}) {
  const { clientId, clientName, excluded, approved, getName, pdfWithoutApproval, invoices } = props;
  const { data } = useStatements();
  const [who, setWho] = useState<string | null>(null);
  const [unticked, setUnticked] = useState<Set<string>>(new Set());
  const mode = data?.mode ?? "off";
  if (mode !== "core") return null;
  const last = data?.latest.find((l) => l.client_id === clientId);
  // Other accounts: preview and download only. Nothing is saved, so there is nothing to confirm.
  const downloadOnly = pdfWithoutApproval === true;
  const canConfirm = mode === "core" && approved && !downloadOnly;
  const left = [...excluded, ...[...unticked].filter((n) => !excluded.includes(n))];
  const nothingChosen =
    invoices !== undefined && invoices.length > 0 && unticked.size >= invoices.length;
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      {invoices && invoices.length ? (
        <InvoicePicker invoices={invoices} unticked={unticked} onChange={setUnticked} />
      ) : null}
      <button
        type="button"
        disabled={nothingChosen}
        title={nothingChosen ? "Choose at least one invoice" : undefined}
        onClick={() => {
          const name = getName();
          if (name) setWho(name);
        }}
        className="inline-flex items-center gap-1 rounded-md border border-border px-1.5 py-0.5 text-[10px] font-semibold hover:bg-muted disabled:cursor-not-allowed disabled:opacity-50"
      >
        <FileSearch className="h-3 w-3" /> Preview statement
      </button>
      {canConfirm ? (
        last ? (
          <PdfLink
            pdf={last}
            label="PDF for texts and calls:"
            title="Open the statement PDF that goes with this client's texts and calls"
            className="text-primary"
          />
        ) : (
          <span className="text-[10px] font-semibold text-amber-600">PDF not confirmed yet</span>
        )
      ) : null}
      {last?.previous && !(canConfirm && last.previous.id === last.id) ? (
        <PdfLink
          pdf={last.previous}
          label="Previous PDF:"
          title="Open the last statement PDF approved before this week"
          className="text-muted-foreground"
        />
      ) : null}
      {who ? (
        <StatementDialog
          clientId={clientId}
          clientName={clientName}
          excluded={left}
          canConfirm={canConfirm}
          downloadOnly={downloadOnly}
          who={who}
          onClose={() => setWho(null)}
        />
      ) : null}
    </span>
  );
}
