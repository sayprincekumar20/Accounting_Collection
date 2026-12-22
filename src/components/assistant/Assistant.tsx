import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useRouterState } from "@tanstack/react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  Bot,
  BrainCircuit,
  Maximize2,
  Minimize2,
  Paperclip,
  Plus,
  Send,
  X,
  History,
  Loader2,
  Square,
} from "lucide-react";
import { setLogFilters } from "@/lib/log-filters";
import { AssistantHome } from "./AssistantHome";
import { ActionPicker, ListReview, SheetPicker } from "./ListReview";
import { ListBoundary } from "./AssistantBoundary";
import { conversationsApi, type SavedMessage } from "./conversations-api";
import { ConversationHistory } from "./ConversationHistory";
import { installGlobalErrorReporting } from "./client-error";
import { ProgressSteps } from "./ProgressSteps";
import { ReminderComposer } from "./ReminderComposer";
import { REMINDER_CHANNELS, type ReminderChannel } from "@/lib/reminder-templates";
import {
  durationLabel,
  failActive,
  fileSize,
  markStep,
  newSteps,
  type ProgressStep,
  type StepKey,
} from "@/lib/assistant/progress";
import { fileStore, reviewStore } from "./list-store";
import { parseListFile, sheetsContextText } from "@/lib/assistant/list-file";
import {
  LIST_ACTIONS,
  compareText,
  contactabilityText,
  customerListText,
  normalizeReviewRows,
  reviewContextText,
  reviewSummaryText,
  type ListAction,
  type ReviewRow,
} from "@/lib/assistant/list-match";
import { EXAMPLE_COMMANDS, fetchAssistantHome } from "./home-data";

// AI operations assistant: floating button -> side panel / full screen. Conversations are kept in this
// browser; every question is answered by /api/assistant/chat (OpenAI + the dashboard's Action Registry).
type Role = "user" | "assistant";
interface ToolStatus {
  id: string;
  status: string;
  summary?: string;
}
interface ConfirmReq {
  id: string;
  args: unknown;
  description: string;
  /** What will change, worked out by the server (shown instead of the raw arguments). */
  preview?: string;
  state?: "pending" | "done" | "cancelled";
}
interface Msg {
  role: Role;
  content: string;
  /** Its number in the saved conversation (none yet: only in this window). */
  seq?: number;
  tools?: ToolStatus[];
  confirm?: ConfirmReq;
  /** Contact lists: identifies this message when it is updated later. */
  uid?: string;
  /** Contact lists: the attached file whose sheets the user can pick (data lives in list-store, in memory). */
  sheetPick?: { fileId: string; action?: ListAction };
  /** Contact lists: "What do you want to do?" after a file is attached. */
  actionPick?: { fileId: string };
  /** Contact lists: the review table of one sheet (data lives in list-store, in memory). */
  review?: { id: string };
  /** Contact lists: what the file / sheet contains, sent to the chat AI with the conversation (not shown). */
  context?: string;
  /** Contact lists: the real processing stages (uploaded, processing, analysis, results, completed/failed). */
  progress?: ProgressStep[];
  /** Reminder composer opened by the assistant (prepare_reminder). */
  reminder?: { clientId: string; channel?: ReminderChannel };
}
interface Convo {
  id: string;
  title: string;
  updated: number;
  messages: Msg[];
  workingSet: { ids: string[]; label: string } | null;
  /** The messages were read from the server (a conversation in the list is loaded when opened). */
  loaded?: boolean;
}

/** A saved message as the chat window shows it. */
const fromSaved = (m: SavedMessage): Msg => {
  const meta = m.meta ?? {};
  const out: Msg = { role: m.role, content: m.content, seq: m.seq };
  if (Array.isArray(meta["tools"])) out.tools = meta["tools"] as ToolStatus[];
  if (meta["confirm"] && typeof meta["confirm"] === "object")
    out.confirm = meta["confirm"] as ConfirmReq;
  if (typeof meta["context"] === "string") out.context = meta["context"];
  const r = meta["reminder"] as { clientId?: string; channel?: string } | undefined;
  if (r?.clientId) {
    const ch = String(r.channel ?? "").toUpperCase();
    out.reminder = {
      clientId: r.clientId,
      ...((REMINDER_CHANNELS as string[]).includes(ch) ? { channel: ch as ReminderChannel } : {}),
    };
  }
  return out;
};

const TOOL_LABEL: Record<string, string> = {
  get_overview: "Reading the overview",
  contact_client_now: "Contacting the client",
  approve_clients: "Saving the approval",
  prepare_reminder: "Opening the reminder composer",
  list_issues: "Reading escalations and system notifications",
  diagnose_issue: "Diagnosing the issue",
  update_issue: "Updating the issue",
  run_recovery: "Running the recovery action",
  find_clients: "Searching clients",
  get_client: "Loading the client",
  list_invoices: "Loading invoices",
  message_history: "Reading message history",
  failed_messages: "Checking failed messages",
  promises: "Checking promises",
  escalations: "Reading the AR worklist",
  queue_status: "Reading the reminder queue",
  reports: "Listing reports",
  run_logs: "Reading run logs",
  workflow_health: "Checking workflow health",
  navigate: "Opening the page",
  refresh_data: "Refreshing",
  contact_plan: "Reading this week's contact plan",
  period_report: "Building the report",
  client_statement: "Finding the statement received",
  why_not_contacted: "Checking why",
  reply_drafts: "Reading reply drafts",
  download_report: "Downloading the Excel",
};

const newId = () => Math.random().toString(36).slice(2) + Date.now().toString(36);

/** `inHeader`: the launcher sits in the page header instead of floating over the page (pages that fill the screen). */
export function Assistant({ inHeader = false }: { inHeader?: boolean } = {}) {
  const [open, setOpen] = useState(false);
  const [full, setFull] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [convos, setConvos] = useState<Convo[]>([]);
  const [activeId, setActiveId] = useState<string>("");
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  // The answer being streamed: Stop aborts it.
  const streamRef = useRef<AbortController | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  useEffect(() => {
    installGlobalErrorReporting();
  }, []);
  const navigate = useNavigate();
  const qc = useQueryClient();
  const path = useRouterState({ select: (s) => s.location.pathname });
  const home = useQuery({
    queryKey: ["assistant-home"],
    queryFn: fetchAssistantHome,
    enabled: open,
    staleTime: 30_000,
    refetchInterval: open ? 60_000 : false,
    retry: 1,
  });

  // Conversations live on the server, per login (Prince, 22 Dec 2026): the list is read when the window opens and a
  // conversation's messages when it is opened. Nothing is kept in the browser.
  const [historyNote, setHistoryNote] = useState("");
  const loadList = async (pickFirst: boolean) => {
    try {
      const items = await conversationsApi.list("active");
      setConvos((prev) => {
        const byId = new Map(prev.map((c) => [c.id, c]));
        const fromServer: Convo[] = items.map((i) => ({
          ...(byId.get(i.id) ?? { messages: [], workingSet: null }),
          id: i.id,
          title: i.title,
          updated: new Date(i.updated_at ?? Date.now()).getTime(),
        }));
        // Conversations started in this window and not saved yet stay at the top.
        const unsaved = prev.filter((c) => !items.some((i) => i.id === c.id) && c.messages.length);
        return [...unsaved, ...fromServer].sort((a, b) => b.updated - a.updated);
      });
      if (pickFirst && items[0]) setActiveId((cur) => cur || items[0]!.id);
      setHistoryNote("");
    } catch (e) {
      setHistoryNote(e instanceof Error ? e.message : "Conversation history unavailable");
    }
  };
  useEffect(() => {
    if (open) void loadList(true);
  }, [open]);
  const active = useMemo(() => convos.find((c) => c.id === activeId), [convos, activeId]);
  // Open a saved conversation: read its messages from the server once.
  useEffect(() => {
    if (!active || active.loaded || active.messages.length) return;
    let gone = false;
    conversationsApi
      .get(active.id)
      .then((saved) => {
        if (gone) return;
        const ws = saved.context?.working_set;
        setConvos((prev) =>
          prev.map((c) =>
            c.id === saved.id
              ? {
                  ...c,
                  title: saved.title,
                  loaded: true,
                  messages: saved.messages.map(fromSaved),
                  workingSet: ws?.ids?.length
                    ? { ids: ws.ids, label: String(ws.label ?? "") }
                    : null,
                }
              : c,
          ),
        );
      })
      .catch((e: unknown) => {
        if (gone) return;
        setConvos((prev) => prev.map((c) => (c.id === active.id ? { ...c, loaded: true } : c)));
        setHistoryNote(e instanceof Error ? e.message : "This conversation could not be loaded");
      });
    return () => {
      gone = true;
    };
  }, [active]);
  // Scroll to the newest message when one arrives or the last one grows while streaming.
  const messageCount = active?.messages.length;
  const lastContent = active?.messages.at(-1)?.content;
  useEffect(() => {
    // Block body on purpose: in Chrome 157+ scrollIntoView() returns a Promise, and an effect that
    // RETURNS it hands React a non-function as its clean-up ("TypeError: l is not a function").
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messageCount, lastContent]);

  const update = (id: string, fn: (c: Convo) => Convo) =>
    setConvos((prev) =>
      prev.map((c) => (c.id === id ? fn(c) : c)).sort((a, b) => b.updated - a.updated),
    );

  const newConvo = () => {
    const c: Convo = {
      id: crypto.randomUUID(),
      title: "New conversation",
      updated: Date.now(),
      messages: [],
      workingSet: null,
      loaded: true,
    };
    setConvos((prev) => [c, ...prev]);
    setActiveId(c.id);
    setShowHistory(false);
    return c;
  };

  const userName = () => {
    try {
      let n = sessionStorage.getItem("rgf-handler-name") || "";
      if (!n) {
        n = (window.prompt("Your name (recorded in the assistant's audit log):", "") || "").trim();
        if (n) sessionStorage.setItem("rgf-handler-name", n);
      }
      return n || "dashboard user";
    } catch {
      return "dashboard user";
    }
  };

  const clientOnPage = path.startsWith("/clients/")
    ? decodeURIComponent(path.slice("/clients/".length))
    : "";

  // Other pages (e.g. Escalations: "Diagnose with AI") open the assistant with a question.
  const askRef = useRef<(text: string) => void>(() => undefined);
  useEffect(() => {
    const onAsk = (e: Event) => {
      const text = String((e as CustomEvent<{ text?: string }>).detail?.text ?? "").trim();
      if (!text) return;
      setOpen(true);
      askRef.current(text);
    };
    window.addEventListener("rgf-assistant-ask", onAsk);
    return () => {
      window.removeEventListener("rgf-assistant-ask", onAsk);
    };
  }, []);

  async function ask(text: string, confirm?: { id: string; args: unknown }) {
    if (busy) return;
    // Typing a sheet name ("GRACE", "sheet dave") after attaching a file opens that sheet, like clicking it.
    if (text && active && !confirm) {
      const wanted = text
        .trim()
        .toLowerCase()
        .replace(/^(sheet|review|open)\s+/, "");
      const pick = [...active.messages]
        .reverse()
        .find((m) => m.sheetPick && fileStore.has(m.sheetPick.fileId));
      const sheet = pick
        ? fileStore
            .get(pick.sheetPick!.fileId)!
            .sheets.find((s) => s.rows.length && s.name.toLowerCase() === wanted)
        : undefined;
      if (pick && sheet) {
        appendMsg(active.id, { role: "user", content: text });
        pickSheet(pick.sheetPick!.fileId, sheet.name, pick.sheetPick!.action ?? "review");
        return;
      }
    }
    const convo = active ?? newConvo();
    const id = convo.id;
    const userMsgs: Msg[] = text
      ? [...convo.messages, { role: "user", content: text }]
      : convo.messages;
    const history = userMsgs
      .filter((m) => m.content)
      .map((m) => ({
        role: m.role,
        content: m.context
          ? `${m.content}\n\n[LIST CONTEXT, not shown to the user]\n${m.context}`
          : m.content,
      }));
    update(id, (c) => ({
      ...c,
      title: c.messages.length || !text ? c.title : text.slice(0, 60),
      updated: Date.now(),
      messages: [...userMsgs, { role: "assistant", content: "", tools: [] }],
    }));
    setInput("");
    setBusy(true);
    const patchLast = (fn: (m: Msg) => Msg) =>
      update(id, (c) => ({
        ...c,
        messages: c.messages.map((m, i) => (i === c.messages.length - 1 ? fn(m) : m)),
      }));
    const ctrl = new AbortController();
    streamRef.current = ctrl;
    // An answer ends with a "done" or "error" event; a stream that stops without one was cut off.
    let ended = false;
    // Messages that exist only in this window (a contact list attached, its review) are saved first, with the
    // list's context, so the assistant can read them now and in later sessions.
    const unsaved = convo.messages.filter((m) => m.seq == null && m.content.trim());
    if (unsaved.length) {
      try {
        const { seqs } = await conversationsApi.saveMessages(
          id,
          unsaved.map((m) => ({
            role: m.role,
            content: m.content,
            meta: m.context ? { context: m.context } : {},
          })),
          convo.title === "New conversation" ? undefined : convo.title,
        );
        update(id, (c) => ({
          ...c,
          messages: c.messages.map((m) => {
            const seq = seqs[unsaved.indexOf(m)];
            return seq != null ? { ...m, seq } : m;
          }),
        }));
      } catch {
        // History unavailable: the chat still works from this window (the server says so).
      }
    }
    try {
      const res = await fetch("/api/assistant/chat", {
        method: "POST",
        signal: ctrl.signal,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          messages: history,
          context: { page: path, client: clientOnPage, workingSet: convo.workingSet ?? undefined },
          user_name: userName(),
          session_id: id,
          confirm,
          conversation_id: id,
          ...(text ? { message: { content: text } } : {}),
        }),
      });
      if (!res.ok || !res.body) {
        const j = (await res.json().catch(() => ({}))) as { error?: string };
        throw new Error(j.error || `Assistant unavailable (${res.status})`);
      }
      const reader = res.body.getReader();
      const dec = new TextDecoder();
      let buf = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let i;
        while ((i = buf.indexOf("\n\n")) >= 0) {
          const chunk = buf.slice(0, i).trim();
          buf = buf.slice(i + 2);
          if (!chunk.startsWith("data:")) continue;
          const ev = JSON.parse(chunk.slice(5)) as Record<string, unknown>;
          if (ev["type"] === "done" || ev["type"] === "error") ended = true;
          if (ev["type"] === "memory") {
            if (ev["saved"] === false || ev["warning"])
              setHistoryNote(String(ev["message"] ?? ev["warning"] ?? ""));
            if (ev["saved"] === true && ev["assistant_seq"] != null) {
              const userSeq = ev["user_seq"] as number | null;
              const aSeq = ev["assistant_seq"] as number;
              update(id, (c) => ({
                ...c,
                loaded: true,
                messages: c.messages.map((m, i, all) =>
                  i === all.length - 1
                    ? { ...m, seq: aSeq }
                    : i === all.length - 2 && userSeq != null && m.role === "user"
                      ? { ...m, seq: userSeq }
                      : m,
                ),
              }));
              setHistoryNote("");
            }
          }
          if (ev["type"] === "text")
            patchLast((m) => ({ ...m, content: m.content + String(ev["delta"] ?? "") }));
          else if (ev["type"] === "tool")
            patchLast((m) => {
              const tools = [...(m.tools ?? [])];
              const t: ToolStatus = { id: String(ev["id"]), status: String(ev["status"]) };
              if (ev["summary"] != null) t.summary = String(ev["summary"]);
              const k = tools.findIndex((x) => x.id === t.id && x.status === "running");
              if (k >= 0) tools[k] = t;
              else tools.push(t);
              return { ...m, tools };
            });
          else if (ev["type"] === "working_set")
            update(id, (c) => ({
              ...c,
              workingSet: { ids: (ev["ids"] as string[]) ?? [], label: String(ev["label"] ?? "") },
            }));
          else if (ev["type"] === "ui") {
            if (ev["op"] === "navigate" && ev["to"]) {
              const search = (ev["search"] as Record<string, string>) ?? {};
              if (Object.keys(search).length) setLogFilters(String(ev["to"]), search);
              void navigate({ to: String(ev["to"]) as "/" });
            } else if (ev["op"] === "refresh") void qc.invalidateQueries();
            else if (ev["op"] === "download_report" && ev["date"]) {
              const kind = ev["kind"] === "weekly" ? "weekly" : "daily";
              void import("@/lib/period-report-download")
                .then((m) => m.downloadPeriodReport(kind, String(ev["date"])))
                .catch((err: unknown) =>
                  patchLast((m) => ({
                    ...m,
                    content: `${m.content}\n\n_The download failed: ${err instanceof Error ? err.message : String(err)}_`,
                  })),
                );
            } else if (ev["op"] === "reminder" && ev["client_id"]) {
              const ch = String(ev["channel"] ?? "").toUpperCase();
              const reminder: { clientId: string; channel?: ReminderChannel } = {
                clientId: String(ev["client_id"]),
              };
              if ((REMINDER_CHANNELS as string[]).includes(ch))
                reminder.channel = ch as ReminderChannel;
              patchLast((m) => ({ ...m, reminder }));
            }
          } else if (ev["type"] === "confirm")
            patchLast((m) => ({
              ...m,
              confirm: {
                id: String(ev["id"]),
                args: ev["args"],
                description: String(ev["description"] ?? ""),
                ...(ev["preview"] ? { preview: String(ev["preview"]) } : {}),
                state: "pending",
              },
            }));
          else if (ev["type"] === "error")
            patchLast((m) => ({
              ...m,
              content: m.content + `\n\n_Error: ${String(ev["message"])}_`,
            }));
        }
      }
      if (!ended)
        patchLast((m) => ({
          ...m,
          content:
            m.content +
            "\n\n_The answer was cut off before it finished. Ask again; nothing was changed without your confirmation._",
        }));
    } catch (e) {
      const stopped = ctrl.signal.aborted;
      patchLast((m) => ({
        ...m,
        content:
          m.content +
          (stopped
            ? "\n\n_Stopped._"
            : `\n\n_${e instanceof Error ? e.message : "Something went wrong"}_`),
      }));
    } finally {
      streamRef.current = null;
      setBusy(false);
    }
  }

  // ---- contact lists: attach an Excel / CSV file, pick a sheet, review the matched clients
  const appendMsg = (convoId: string, m: Msg) =>
    update(convoId, (c) => ({
      ...c,
      updated: Date.now(),
      title: c.messages.length ? c.title : "Contact list",
      messages: [...c.messages, m],
    }));
  const patchMsg = (convoId: string, uid: string, fn: (m: Msg) => Msg) =>
    update(convoId, (c) => ({
      ...c,
      messages: c.messages.map((m) => (m.uid === uid ? fn(m) : m)),
    }));
  askRef.current = (text: string) => void ask(text);

  const failMsg = (convoId: string, uid: string, e: unknown) =>
    patchMsg(convoId, uid, (m) => {
      const reason = e instanceof Error ? e.message : "something went wrong";
      return {
        ...m,
        content: `I could not do that: ${reason}`,
        ...(m.progress ? { progress: failActive(m.progress, reason) } : {}),
      };
    });

  async function matchSheet(
    convoId: string,
    uid: string,
    fileId: string,
    sheetName: string,
    action: ListAction = "review",
  ) {
    const f = fileStore.get(fileId);
    const sheet = f?.sheets.find((s) => s.name === sheetName);
    if (!f || !sheet) {
      failMsg(convoId, uid, new Error("the file is no longer loaded, please attach it again"));
      return;
    }
    // The real stages: the file was already read in the browser; then the server matches the names.
    const t0 = Date.now();
    const keys: StepKey[] =
      action === "list"
        ? ["uploaded", "processing", "results", "completed"]
        : ["uploaded", "processing", "analysis", "results", "completed"];
    let steps = markStep(newSteps(keys), "uploaded", "done", {
      detail: f.size ? `${f.name} · ${fileSize(f.size)}` : f.name,
      started: t0,
      ended: t0,
    });
    steps = markStep(steps, "processing", "done", {
      detail: `sheet "${sheetName}": ${sheet.rows.length} customers`,
      started: t0 - (f.parseMs ?? 0),
      ended: t0,
    });
    const show = (patch: Partial<Msg> = {}) =>
      patchMsg(convoId, uid, (m) => ({ ...m, ...patch, progress: steps }));
    if (action === "list") {
      // The sheet as it is in the file: no lookup needed.
      steps = markStep(steps, "results", "active");
      const content = customerListText(sheetName, sheet.rows);
      steps = markStep(steps, "results", "done");
      steps = markStep(steps, "completed", "done", { started: t0 });
      show({ content, context: sheetsContextText({ ...f, sheets: [sheet] }) });
      return;
    }
    steps = markStep(steps, "analysis", "active", {
      detail: `matching ${sheet.rows.length} customers to our clients`,
    });
    show({ content: `Checking sheet "${sheetName}" against our clients…` });
    try {
      const res = await fetch("/api/assistant/list-match", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ rows: sheet.rows }),
      });
      const j = (await res.json().catch(() => ({}))) as {
        rows?: unknown;
        error?: string;
        timing?: { total_ms?: number };
      };
      if (!res.ok || !Array.isArray(j.rows))
        throw new Error(j.error || `Matching failed (${res.status})`);
      // Never trust the exact shape of the server's answer: rebuild every row with safe types.
      const rows: ReviewRow[] = normalizeReviewRows(j.rows);
      if (!rows.length) throw new Error("The matching returned no rows to review.");
      steps = markStep(steps, "analysis", "done", {
        detail: `${rows.filter((r) => r.client).length} of ${rows.length} matched${
          typeof j.timing?.total_ms === "number"
            ? ` · server ${durationLabel(j.timing.total_ms)}`
            : ""
        }`,
      });
      steps = markStep(steps, "results", "active");
      show();
      const ids = [
        ...new Set(rows.filter((r) => r.client && r.selectable).map((r) => r.client!.client_id)),
      ];
      if (ids.length)
        update(convoId, (c) => ({ ...c, workingSet: { ids, label: `list ${sheetName}` } }));
      const finish = (patch: Partial<Msg>) => {
        steps = markStep(steps, "results", "done");
        steps = markStep(steps, "completed", "done", { started: t0 });
        show(patch);
      };
      if (action === "compare" || action === "contact") {
        finish({
          content:
            action === "compare"
              ? compareText(sheetName, rows)
              : contactabilityText(sheetName, rows),
          context: reviewContextText(f.name, sheetName, rows),
        });
        return;
      }
      const summary = reviewSummaryText(sheetName, rows);
      const reviewId = newId();
      reviewStore.set(reviewId, {
        id: reviewId,
        fileName: f.name,
        sheet: sheetName,
        rows,
        result: null,
      });
      finish({
        content: summary,
        review: { id: reviewId },
        context: reviewContextText(f.name, sheetName, rows),
      });
    } catch (e) {
      failMsg(convoId, uid, e);
    }
  }

  async function onFile(file: File) {
    if (busy) return;
    const convo = active ?? newConvo();
    const id = convo.id;
    const uid = newId();
    appendMsg(id, { role: "user", content: `Attached ${file.name}` });
    const t0 = Date.now();
    let steps = markStep(newSteps(["uploaded", "processing"]), "uploaded", "done", {
      detail: `${file.name} · ${fileSize(file.size)}`,
      started: t0,
      ended: t0,
    });
    steps = markStep(steps, "processing", "active", { detail: "reading the sheets", now: t0 });
    appendMsg(id, { role: "assistant", content: "Reading the file…", uid, progress: steps });
    // Start loading the client data now, while the person chooses what to do (the analysis then finds it
    // ready in the server's cache instead of waiting for n8n).
    void fetch("/api/assistant/list-warm", { method: "POST" }).catch(() => undefined);
    try {
      const parsed = await parseListFile(file);
      parsed.size = file.size;
      parsed.parseMs = Date.now() - t0;
      fileStore.set(parsed.id, parsed);
      const customers = parsed.sheets.reduce((n, s) => n + s.rows.length, 0);
      steps = markStep(
        steps,
        "processing",
        parsed.sheets.some((s) => s.rows.length) ? "done" : "failed",
        {
          detail: `${parsed.sheets.filter((s) => s.rows.length).length} sheet(s), ${customers} customers`,
        },
      );
      patchMsg(id, uid, (m) => ({ ...m, progress: steps }));
      const usable = parsed.sheets.filter((s) => s.rows.length);
      if (!usable.length) {
        patchMsg(id, uid, (m) => ({
          ...m,
          content:
            `I could not find customer names in ${file.name}. ${parsed.sheets[0]?.note ?? ""}`.trim(),
        }));
        return;
      }
      // First ask what to do with the file; the sheet is asked after the choice.
      patchMsg(id, uid, (m) => ({
        ...m,
        content: `**${file.name}**: ${usable.length} sheet${usable.length === 1 ? "" : "s"} with customers (${usable
          .map((s) => `${s.name} ${s.rows.length}`)
          .join(" · ")}).${
          parsed.hiddenSheets?.length
            ? ` ${parsed.hiddenSheets.length} hidden sheet${parsed.hiddenSheets.length === 1 ? " was" : "s were"} left out (${parsed.hiddenSheets.join(", ")}): unhide ${parsed.hiddenSheets.length === 1 ? "it" : "them"} in Excel to include ${parsed.hiddenSheets.length === 1 ? "it" : "them"}.`
            : ""
        } What do you want to do?`,
        actionPick: { fileId: parsed.id },
        context: sheetsContextText(parsed),
      }));
    } catch (e) {
      failMsg(id, uid, e);
    }
  }

  const pickSheet = (fileId: string, sheetName: string, action: ListAction = "review") => {
    if (!active || busy) return;
    const uid = newId();
    appendMsg(active.id, { role: "assistant", content: "", uid });
    void matchSheet(active.id, uid, fileId, sheetName, action);
  };

  // "What do you want to do?" -> then the sheet (asked only when the file has more than one).
  const chooseAction = (fileId: string, action: ListAction) => {
    if (!active || busy) return;
    const f = fileStore.get(fileId);
    if (!f) return;
    const label = LIST_ACTIONS.find((a) => a.action === action)?.label ?? action;
    appendMsg(active.id, { role: "user", content: label });
    const usable = f.sheets.filter((s) => s.rows.length);
    if (usable.length === 1) {
      pickSheet(fileId, usable[0]!.name, action);
      return;
    }
    appendMsg(active.id, {
      role: "assistant",
      content: `${label}: which sheet? Pick one below (or type its name).`,
      sheetPick: { fileId, action },
      context: sheetsContextText(f),
    });
  };

  const decide = (msgIndex: number, ok: boolean) => {
    if (!active) return;
    const m = active.messages[msgIndex];
    if (!m?.confirm || m.confirm.state !== "pending") return;
    update(active.id, (c) => ({
      ...c,
      messages: c.messages.map((x, i) =>
        i === msgIndex && x.confirm
          ? { ...x, confirm: { ...x.confirm, state: ok ? "done" : "cancelled" } }
          : x,
      ),
    }));
    if (m.seq != null)
      void conversationsApi
        .setConfirm(active.id, m.seq, ok ? "done" : "cancelled")
        .catch(() => undefined);
    if (ok) void ask("", { id: m.confirm.id, args: m.confirm.args });
  };

  if (!open)
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-label="Open the AI assistant"
        title="AI assistant"
        className={
          inHeader
            ? "flex h-8 w-8 items-center justify-center rounded-full bg-primary text-primary-foreground hover:opacity-90"
            : "fixed bottom-5 right-5 z-30 flex h-14 w-14 items-center justify-center rounded-full bg-primary text-primary-foreground shadow-lg hover:opacity-90"
        }
      >
        <Bot className={inHeader ? "h-4 w-4" : "h-6 w-6"} />
      </button>
    );

  const panel = full
    ? "fixed inset-3 z-50 md:inset-6"
    : "fixed bottom-5 right-5 z-50 h-[min(720px,calc(100vh-40px))] w-[min(460px,calc(100vw-40px))]";
  return (
    <div
      className={`${panel} flex flex-col overflow-hidden rounded-2xl border border-border bg-background shadow-2xl`}
    >
      <div className="flex items-center gap-2 bg-primary px-4 py-3 text-primary-foreground">
        <BrainCircuit className="h-6 w-6 shrink-0" />
        <div className="min-w-0 flex-1">
          <p className="text-sm font-semibold leading-tight">Rare Global AI</p>
          <p className="truncate text-[11px] opacity-80">
            {active?.workingSet?.ids.length
              ? `Working set: ${active.workingSet.ids.length} clients · ${active.workingSet.label}`
              : "Collections Intelligence Center"}
          </p>
        </div>
        <span
          className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${home.isError ? "bg-white/20" : "bg-emerald-400/25 text-emerald-100"}`}
        >
          {home.isError ? "Offline" : "Online"}
        </span>
        <button
          type="button"
          title="Conversation history"
          aria-label="Conversation history"
          aria-pressed={showHistory}
          onClick={() => setShowHistory((v) => !v)}
          className="rounded p-1.5 hover:bg-white/15"
        >
          <History className="h-4 w-4" />
        </button>
        <button
          type="button"
          title="New conversation"
          onClick={newConvo}
          className="rounded p-1.5 hover:bg-white/15"
        >
          <Plus className="h-4 w-4" />
        </button>
        <button
          type="button"
          title={full ? "Exit full screen" : "Full screen"}
          onClick={() => setFull((v) => !v)}
          className="rounded p-1.5 hover:bg-white/15"
        >
          {full ? <Minimize2 className="h-4 w-4" /> : <Maximize2 className="h-4 w-4" />}
        </button>
        <button
          type="button"
          title="Close"
          onClick={() => setOpen(false)}
          className="rounded p-1.5 hover:bg-white/15"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {showHistory ? (
        <div className="relative flex-1 overflow-hidden">
          <ConversationHistory
            activeId={activeId}
            onOpen={(id) => {
              setConvos((prev) =>
                prev.some((c) => c.id === id)
                  ? prev
                  : [
                      { id, title: "", updated: Date.now(), messages: [], workingSet: null },
                      ...prev,
                    ],
              );
              setActiveId(id);
              setShowHistory(false);
            }}
            onNew={() => newConvo()}
            onRemoved={(id) => {
              setConvos((prev) => (id === "all" ? [] : prev.filter((c) => c.id !== id)));
              if (id === "all" || id === activeId) setActiveId("");
            }}
            onMemoryReset={(id) =>
              setConvos((prev) =>
                prev.map((c) => (id === "all" || c.id === id ? { ...c, workingSet: null } : c)),
              )
            }
          />
        </div>
      ) : (
        <div className="flex-1 space-y-3 overflow-y-auto p-4">
          {historyNote ? (
            <p role="status" className="rounded-md bg-warning/10 px-3 py-1.5 text-xs">
              {historyNote}
            </p>
          ) : null}
          {!active?.messages.length ? (
            <AssistantHome
              data={home.data}
              loading={home.isLoading || home.isFetching}
              failed={home.isError}
              onRefresh={() => void home.refetch()}
              onAsk={(q) => void ask(q)}
              onNavigate={(to) => void navigate({ to: to as "/" })}
            />
          ) : null}
          {active?.messages.map((m, i) => (
            <div key={i} className={m.role === "user" ? "flex justify-end" : ""}>
              <div
                className={
                  m.role === "user"
                    ? "max-w-[85%] rounded-2xl bg-primary px-3 py-2 text-sm text-primary-foreground"
                    : "w-full text-sm"
                }
              >
                {m.tools?.length ? (
                  <div className="mb-2 flex flex-wrap gap-1">
                    {m.tools.map((t, k) => (
                      <span
                        key={k}
                        className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] ${t.status === "error" ? "bg-destructive/12 text-destructive" : "bg-muted text-muted-foreground"}`}
                        title={t.summary}
                      >
                        {t.status === "running" ? (
                          <Loader2 className="h-3 w-3 animate-spin" />
                        ) : null}
                        {TOOL_LABEL[t.id] ?? t.id}
                        {t.status === "error" ? " (failed)" : ""}
                      </span>
                    ))}
                  </div>
                ) : null}
                {m.role === "assistant" ? (
                  <div className="assistant-md">
                    <ReactMarkdown
                      remarkPlugins={[remarkGfm]}
                      components={{
                        // Links (a statement preview, a page) open in a new tab: the chat stays where it is.
                        a: ({ href, children }) => (
                          <a href={href} target="_blank" rel="noreferrer">
                            {children}
                          </a>
                        ),
                      }}
                    >
                      {m.content || (busy && i === active.messages.length - 1 ? "…" : "")}
                    </ReactMarkdown>
                  </div>
                ) : (
                  <span style={{ whiteSpace: "pre-wrap" }}>{m.content}</span>
                )}
                {m.confirm ? (
                  <div className="mt-2 rounded-lg border border-warning/40 bg-warning/10 p-3">
                    <p className="text-xs font-semibold">Confirmation needed: {m.confirm.id}</p>
                    {m.confirm.preview ? (
                      <p className="mt-1 whitespace-pre-wrap text-xs font-medium">
                        {m.confirm.preview}
                      </p>
                    ) : (
                      <p className="mt-1 text-xs text-muted-foreground">{m.confirm.description}</p>
                    )}
                    <details className="mt-1 text-[11px] text-muted-foreground">
                      <summary className="cursor-pointer">Technical details</summary>
                      <pre className="max-h-32 overflow-auto">
                        {JSON.stringify(m.confirm.args, null, 2)}
                      </pre>
                    </details>
                    {m.confirm.state === "pending" ? (
                      <div className="mt-2 flex gap-2">
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => decide(i, true)}
                          className="rounded-md bg-primary px-3 py-1 text-xs font-semibold text-primary-foreground disabled:opacity-50"
                        >
                          Confirm
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => decide(i, false)}
                          className="rounded-md border border-border px-3 py-1 text-xs font-semibold"
                        >
                          Cancel
                        </button>
                      </div>
                    ) : (
                      <p className="mt-2 text-xs font-semibold">
                        {m.confirm.state === "done" ? "Confirmed" : "Cancelled"}
                      </p>
                    )}
                  </div>
                ) : null}
                {m.progress?.length ? <ProgressSteps steps={m.progress} /> : null}
                {m.reminder ? (
                  <ListBoundary>
                    <ReminderComposer
                      clientId={m.reminder.clientId}
                      initialChannel={m.reminder.channel}
                      getUserName={userName}
                    />
                  </ListBoundary>
                ) : null}
                {m.actionPick ? (
                  <ListBoundary>
                    <ActionPicker
                      fileId={m.actionPick.fileId}
                      onPick={(a) => chooseAction(m.actionPick!.fileId, a)}
                    />
                  </ListBoundary>
                ) : null}
                {m.sheetPick ? (
                  <ListBoundary>
                    <SheetPicker
                      fileId={m.sheetPick.fileId}
                      onPick={(name) =>
                        pickSheet(m.sheetPick!.fileId, name, m.sheetPick!.action ?? "review")
                      }
                    />
                  </ListBoundary>
                ) : null}
                {m.review && active ? (
                  <ListBoundary>
                    <ListReview
                      reviewId={m.review.id}
                      sessionId={active.id}
                      getUserName={userName}
                    />
                  </ListBoundary>
                ) : null}
              </div>
            </div>
          ))}
          <div ref={endRef} />
        </div>
      )}

      {!showHistory && !active?.messages.length ? (
        <div className="border-t border-border px-3 pt-2">
          <p className="mb-1 text-[11px] text-muted-foreground">Example commands</p>
          <div className="flex flex-wrap gap-1.5">
            {EXAMPLE_COMMANDS.map((c) => (
              <button
                key={c.label}
                type="button"
                disabled={busy}
                onClick={() => void ask(c.prompt)}
                className="rounded-full bg-muted px-2.5 py-1 text-[11px] font-medium hover:bg-muted/70 disabled:opacity-50"
              >
                {c.label}
              </button>
            ))}
          </div>
        </div>
      ) : null}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (input.trim()) void ask(input.trim());
        }}
        className="flex items-end gap-2 border-t border-border p-3"
      >
        <input
          ref={fileInput}
          type="file"
          accept=".xlsx,.csv"
          className="hidden"
          onChange={(e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (f) void onFile(f);
          }}
        />
        <button
          type="button"
          title="Attach an Excel or CSV list of customers"
          aria-label="Attach a customer list"
          disabled={busy}
          onClick={() => fileInput.current?.click()}
          className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-border hover:bg-muted disabled:opacity-40"
        >
          <Paperclip className="h-4 w-4" />
        </button>
        <textarea
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              if (input.trim()) void ask(input.trim());
            }
          }}
          rows={1}
          placeholder="Ask anything or give a command…"
          className="max-h-32 min-h-[40px] flex-1 resize-none rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary/40"
        />
        {busy && streamRef.current ? (
          <button
            type="button"
            onClick={() => streamRef.current?.abort()}
            aria-label="Stop"
            title="Stop the answer"
            className="flex h-10 w-10 items-center justify-center rounded-lg border border-border bg-background text-foreground"
          >
            <Square className="h-4 w-4" />
          </button>
        ) : (
          <button
            type="submit"
            disabled={busy || !input.trim()}
            aria-label="Send"
            className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary text-primary-foreground disabled:opacity-40"
          >
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
          </button>
        )}
      </form>
    </div>
  );
}
