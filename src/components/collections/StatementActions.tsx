import { useCallback, useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { FileSearch } from "lucide-react";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { statementFileName } from "@/lib/statement-file";
import { useStatements } from "@/components/collections/statements-data";

type Phase = "loading" | "ready" | "confirming" | "confirmed" | "error";

function StatementDialog(props: {
  clientId: string;
  clientName: string;
  excluded: string[];
  canConfirm: boolean;
  who: string;
  onClose: () => void;
}) {
  const { clientId, clientName, excluded, canConfirm, who, onClose } = props;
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
          This is what the client will receive, with only the ticked invoices.
          {canConfirm ? " Confirming records that you checked this PDF." : " (Preview only.)"}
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
              Download preview (marked PREVIEW)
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

/** Preview (and, for an approved client, confirm) the statement PDF. Shows nothing until the backend is switched on. */
export function StatementActions(props: {
  clientId: string;
  clientName: string;
  excluded: string[];
  approved: boolean;
  getName: () => string;
  /** Other accounts have no approval step: the PDF can be built (confirmed) without one. */
  pdfWithoutApproval?: boolean;
}) {
  const { clientId, clientName, excluded, approved, getName, pdfWithoutApproval } = props;
  const { data } = useStatements();
  const [who, setWho] = useState<string | null>(null);
  const mode = data?.mode ?? "n8n";
  if (mode === "n8n") return null;
  const last = data?.latest.find((l) => l.client_id === clientId);
  const canConfirm = mode === "core" && (approved || pdfWithoutApproval === true);
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <button
        type="button"
        onClick={() => {
          const name = getName();
          if (name) setWho(name);
        }}
        className="inline-flex items-center gap-1 rounded-md border border-border px-1.5 py-0.5 text-[10px] font-semibold hover:bg-muted"
      >
        <FileSearch className="h-3 w-3" /> Preview statement
      </button>
      {canConfirm ? (
        last ? (
          <span className="text-[10px] font-semibold text-primary">
            PDF v{last.version} confirmed by {last.confirmed_by}
          </span>
        ) : (
          <span className="text-[10px] font-semibold text-amber-600">PDF not confirmed yet</span>
        )
      ) : null}
      {who ? (
        <StatementDialog
          clientId={clientId}
          clientName={clientName}
          excluded={excluded}
          canConfirm={canConfirm}
          who={who}
          onClose={() => setWho(null)}
        />
      ) : null}
    </span>
  );
}
