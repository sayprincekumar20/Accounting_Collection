import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Archive, ArchiveRestore, Pencil, Plus, Search, Trash2 } from "lucide-react";
import {
  conversationsApi,
  localConversations,
  moveLocalConversations,
  forgetLocalConversations,
  type BusinessMemoryItem,
  type ConversationItem,
} from "./conversations-api";

// The assistant's conversation history (Prince, 22 Dec 2026): saved on the server for this login, searchable,
// with rename, archive / restore, delete, Clear all history and memory settings. Destructive steps ask first.

interface Ask {
  title: string;
  body: string;
  confirm: string;
  run: () => Promise<unknown>;
}

const when = (iso: string | null) =>
  iso
    ? new Intl.DateTimeFormat("en-PH", {
        dateStyle: "medium",
        timeStyle: "short",
        timeZone: "Asia/Manila",
      }).format(new Date(iso))
    : "";

export function ConversationHistory(props: {
  activeId: string;
  onOpen: (id: string) => void;
  onNew: () => void;
  /** A conversation (or all of them) is gone: the window drops it. */
  onRemoved: (id: string | "all") => void;
  /** The memory of a conversation (or all) was reset. */
  onMemoryReset: (id: string | "all") => void;
}) {
  const qc = useQueryClient();
  const [tab, setTab] = useState<"active" | "archived">("active");
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [renaming, setRenaming] = useState<{ id: string; title: string } | null>(null);
  const [ask, setAsk] = useState<Ask | null>(null);
  const [working, setWorking] = useState(false);
  const [error, setError] = useState("");
  const [showMemory, setShowMemory] = useState(false);
  const [local, setLocal] = useState(0);

  useEffect(() => {
    setLocal(localConversations().length);
  }, []);
  // Search as the user types (a short pause first).
  useEffect(() => {
    const t = setTimeout(() => setQuery(q.trim().length >= 2 ? q.trim() : ""), 300);
    return () => clearTimeout(t);
  }, [q]);

  const list = useQuery({
    queryKey: ["assistant-convos", tab, query],
    queryFn: () => (query ? conversationsApi.search(query) : conversationsApi.list(tab)),
    retry: 1,
  });
  const refresh = () => qc.invalidateQueries({ queryKey: ["assistant-convos"] });

  const run = async (fn: () => Promise<unknown>) => {
    setWorking(true);
    setError("");
    try {
      await fn();
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setWorking(false);
    }
  };

  const items: ConversationItem[] = list.data ?? [];

  return (
    <div className="flex h-full flex-col">
      <div className="space-y-2 border-b border-border p-3">
        <div className="flex items-center gap-2">
          <label className="relative flex-1">
            <span className="sr-only">Search conversations</span>
            <Search className="pointer-events-none absolute left-2 top-2.5 h-3.5 w-3.5 text-muted-foreground" />
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Search conversations"
              className="w-full rounded-lg border border-border bg-background py-1.5 pl-7 pr-2 text-sm"
            />
          </label>
          <button
            type="button"
            onClick={props.onNew}
            className="inline-flex items-center gap-1 rounded-lg bg-primary px-2.5 py-1.5 text-xs font-semibold text-primary-foreground"
          >
            <Plus className="h-3.5 w-3.5" /> New chat
          </button>
        </div>
        {!query ? (
          <div role="tablist" className="flex gap-1 text-xs">
            {(["active", "archived"] as const).map((t) => (
              <button
                key={t}
                type="button"
                role="tab"
                aria-selected={tab === t}
                onClick={() => setTab(t)}
                className={`rounded-md px-2 py-1 ${tab === t ? "bg-secondary font-semibold" : "text-muted-foreground hover:bg-muted"}`}
              >
                {t === "active" ? "Conversations" : "Archived"}
              </button>
            ))}
          </div>
        ) : null}
      </div>

      <div className="flex-1 overflow-y-auto p-3">
        {local > 0 ? (
          <div className="mb-3 rounded-lg border border-warning/40 bg-warning/10 p-3 text-xs">
            <p className="font-semibold">
              {local} conversation{local === 1 ? "" : "s"} saved only on this computer
            </p>
            <p className="mt-1 text-muted-foreground">
              Move them to your login&apos;s history (then they show on every device), or remove
              them from this computer.
            </p>
            <div className="mt-2 flex gap-2">
              <button
                type="button"
                disabled={working}
                onClick={() =>
                  void run(async () => {
                    await moveLocalConversations();
                    setLocal(0);
                  })
                }
                className="rounded-md bg-primary px-2 py-1 font-semibold text-primary-foreground disabled:opacity-50"
              >
                Move to my history
              </button>
              <button
                type="button"
                disabled={working}
                onClick={() =>
                  setAsk({
                    title: "Remove the conversations saved on this computer?",
                    body: "They are deleted from this browser and cannot be brought back.",
                    confirm: "Remove",
                    run: async () => {
                      forgetLocalConversations();
                      setLocal(0);
                    },
                  })
                }
                className="rounded-md border border-border px-2 py-1"
              >
                Remove
              </button>
            </div>
          </div>
        ) : null}

        {error ? <p className="mb-2 text-xs text-destructive">{error}</p> : null}
        {list.isError ? (
          <p className="text-sm text-destructive">
            {list.error instanceof Error ? list.error.message : "History unavailable"}
          </p>
        ) : list.isLoading ? (
          <p className="text-sm text-muted-foreground">Loading…</p>
        ) : items.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            {query
              ? "No conversation matches."
              : tab === "archived"
                ? "No archived conversations."
                : "No conversations yet."}
          </p>
        ) : null}

        <ul className="space-y-1">
          {items.map((c) => (
            <li
              key={c.id}
              className={`group rounded-lg px-2 py-1.5 hover:bg-muted ${c.id === props.activeId ? "bg-secondary" : ""}`}
            >
              {renaming?.id === c.id ? (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    const title = renaming.title.trim();
                    if (title)
                      void run(async () => {
                        await conversationsApi.rename(c.id, title);
                        setRenaming(null);
                      });
                  }}
                  className="flex gap-1"
                >
                  <input
                    autoFocus
                    aria-label="Conversation name"
                    value={renaming.title}
                    maxLength={200}
                    onChange={(e) => setRenaming({ id: c.id, title: e.target.value })}
                    className="flex-1 rounded border border-border bg-background px-2 py-1 text-sm"
                  />
                  <button
                    type="submit"
                    className="rounded bg-primary px-2 text-xs text-primary-foreground"
                  >
                    Save
                  </button>
                  <button type="button" onClick={() => setRenaming(null)} className="px-1 text-xs">
                    Cancel
                  </button>
                </form>
              ) : (
                <div className="flex items-start gap-1">
                  <button
                    type="button"
                    onClick={() => props.onOpen(c.id)}
                    className="min-w-0 flex-1 text-left"
                  >
                    <p className="truncate text-sm font-medium">{c.title}</p>
                    <p className="truncate text-[11px] text-muted-foreground">
                      {c.snippet && query ? c.snippet : when(c.updated_at)}
                      {c.status === "archived" && query ? " · archived" : ""}
                    </p>
                  </button>
                  <div className="flex shrink-0 gap-0.5 opacity-70 group-hover:opacity-100">
                    <IconButton
                      label={`Rename ${c.title}`}
                      onClick={() => setRenaming({ id: c.id, title: c.title })}
                    >
                      <Pencil className="h-3.5 w-3.5" />
                    </IconButton>
                    {c.status === "archived" ? (
                      <IconButton
                        label={`Restore ${c.title}`}
                        onClick={() => void run(() => conversationsApi.setStatus(c.id, "active"))}
                      >
                        <ArchiveRestore className="h-3.5 w-3.5" />
                      </IconButton>
                    ) : (
                      <IconButton
                        label={`Archive ${c.title}`}
                        onClick={() => void run(() => conversationsApi.setStatus(c.id, "archived"))}
                      >
                        <Archive className="h-3.5 w-3.5" />
                      </IconButton>
                    )}
                    <IconButton
                      label={`Delete ${c.title}`}
                      onClick={() =>
                        setAsk({
                          title: `Delete "${c.title}"?`,
                          body: "Its messages, summary and remembered context are deleted for good. Clients, invoices, reminders and audit logs are not touched.",
                          confirm: "Delete",
                          run: async () => {
                            await conversationsApi.remove(c.id);
                            props.onRemoved(c.id);
                          },
                        })
                      }
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </IconButton>
                  </div>
                </div>
              )}
            </li>
          ))}
        </ul>

        {showMemory ? (
          <MemorySettings
            activeId={props.activeId}
            onAsk={setAsk}
            onMemoryReset={props.onMemoryReset}
          />
        ) : null}
      </div>

      <div className="flex flex-wrap gap-2 border-t border-border p-3 text-xs">
        <button
          type="button"
          onClick={() => setShowMemory((v) => !v)}
          aria-expanded={showMemory}
          className="rounded-md border border-border px-2 py-1"
        >
          Memory settings
        </button>
        <button
          type="button"
          onClick={() =>
            setAsk({
              title: "Clear all chat history?",
              body: "Every conversation of this login (also archived ones), with its messages, summaries and remembered context, is deleted for good. Business memory, clients, invoices, reminders and audit logs stay.",
              confirm: "Delete everything",
              run: async () => {
                await conversationsApi.clearAll();
                props.onRemoved("all");
              },
            })
          }
          className="rounded-md border border-destructive/40 px-2 py-1 text-destructive"
        >
          Clear all history
        </button>
      </div>

      {ask ? (
        <ConfirmBox
          ask={ask}
          working={working}
          onCancel={() => setAsk(null)}
          onConfirm={() =>
            void run(async () => {
              await ask.run();
              setAsk(null);
            })
          }
        />
      ) : null}
    </div>
  );
}

function IconButton(props: { label: string; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      aria-label={props.label}
      title={props.label}
      onClick={props.onClick}
      className="rounded p-1 text-muted-foreground hover:bg-background hover:text-foreground"
    >
      {props.children}
    </button>
  );
}

function ConfirmBox(props: {
  ask: Ask;
  working: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && props.onCancel();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [props]);
  return (
    <div className="absolute inset-0 z-10 flex items-center justify-center bg-black/30 p-4">
      <div
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="assistant-confirm-title"
        className="w-full max-w-sm rounded-xl border border-border bg-card p-4 shadow-lg"
      >
        <p id="assistant-confirm-title" className="text-sm font-semibold">
          {props.ask.title}
        </p>
        <p className="mt-2 text-xs text-muted-foreground">{props.ask.body}</p>
        <div className="mt-4 flex justify-end gap-2">
          <button
            type="button"
            autoFocus
            onClick={props.onCancel}
            className="rounded-md border border-border px-3 py-1.5 text-xs"
          >
            Cancel
          </button>
          <button
            type="button"
            disabled={props.working}
            onClick={props.onConfirm}
            className="rounded-md bg-destructive px-3 py-1.5 text-xs font-semibold text-destructive-foreground disabled:opacity-50"
          >
            {props.ask.confirm}
          </button>
        </div>
      </div>
    </div>
  );
}

function MemorySettings(props: {
  activeId: string;
  onAsk: (a: Ask) => void;
  onMemoryReset: (id: string | "all") => void;
}) {
  const qc = useQueryClient();
  const me = useQuery({
    queryKey: ["auth-me"],
    queryFn: async () =>
      ((await (await fetch("/api/auth/me")).json()) as { team?: string }).team ?? "",
    staleTime: 300_000,
  });
  const business = useQuery({
    queryKey: ["assistant-business"],
    queryFn: conversationsApi.business,
  });
  const admin = me.data === "admin";
  const [edit, setEdit] = useState<{ id: number | null; title: string; content: string } | null>(
    null,
  );
  const [error, setError] = useState("");
  const save = async () => {
    if (!edit) return;
    setError("");
    try {
      if (edit.id == null) await conversationsApi.addBusiness(edit.title, edit.content);
      else await conversationsApi.updateBusiness(edit.id, edit.title, edit.content);
      setEdit(null);
      await qc.invalidateQueries({ queryKey: ["assistant-business"] });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <section
      aria-label="Memory settings"
      className="mt-4 space-y-3 rounded-xl border border-border p-3 text-xs"
    >
      <div>
        <p className="font-semibold">Conversation memory</p>
        <p className="mt-1 text-muted-foreground">
          The assistant remembers the client you discussed, your last list and a summary of long
          conversations. Resetting forgets that; the messages stay.
        </p>
        <div className="mt-2 flex flex-wrap gap-2">
          {props.activeId ? (
            <button
              type="button"
              onClick={() =>
                props.onAsk({
                  title: "Reset the memory of this conversation?",
                  body: "The summary and the remembered client and list are forgotten. The messages and business memory stay.",
                  confirm: "Reset",
                  run: async () => {
                    await conversationsApi.resetMemory(props.activeId);
                    props.onMemoryReset(props.activeId);
                  },
                })
              }
              className="rounded-md border border-border px-2 py-1"
            >
              Reset this conversation
            </button>
          ) : null}
          <button
            type="button"
            onClick={() =>
              props.onAsk({
                title: "Reset the memory of every conversation?",
                body: "All summaries and remembered clients and lists of this login are forgotten. Messages and business memory stay.",
                confirm: "Reset all",
                run: async () => {
                  await conversationsApi.resetMemory();
                  props.onMemoryReset("all");
                },
              })
            }
            className="rounded-md border border-border px-2 py-1"
          >
            Reset all conversation memory
          </button>
        </div>
      </div>

      <div>
        <div className="flex items-center justify-between">
          <p className="font-semibold">Business memory</p>
          {admin && !edit ? (
            <button
              type="button"
              onClick={() => setEdit({ id: null, title: "", content: "" })}
              className="rounded-md border border-border px-2 py-0.5"
            >
              Add
            </button>
          ) : null}
        </div>
        <p className="mt-1 text-muted-foreground">
          Company rules and terms the assistant follows in every conversation.{" "}
          {admin ? "You can change them (admin login)." : "Only the admin login can change them."}
        </p>
        {error ? <p className="mt-1 text-destructive">{error}</p> : null}
        {edit ? (
          <div className="mt-2 space-y-1.5">
            <input
              aria-label="Title"
              value={edit.title}
              maxLength={200}
              onChange={(e) => setEdit({ ...edit, title: e.target.value })}
              placeholder="Title, e.g. Reminder week"
              className="w-full rounded border border-border bg-background px-2 py-1"
            />
            <textarea
              aria-label="Content"
              value={edit.content}
              maxLength={4000}
              rows={3}
              onChange={(e) => setEdit({ ...edit, content: e.target.value })}
              placeholder="What the assistant should know"
              className="w-full rounded border border-border bg-background px-2 py-1"
            />
            <div className="flex gap-2">
              <button
                type="button"
                disabled={!edit.title.trim() || !edit.content.trim()}
                onClick={() => void save()}
                className="rounded-md bg-primary px-2 py-1 font-semibold text-primary-foreground disabled:opacity-50"
              >
                Save
              </button>
              <button type="button" onClick={() => setEdit(null)} className="px-1">
                Cancel
              </button>
            </div>
          </div>
        ) : null}
        <ul className="mt-2 space-y-1.5">
          {(business.data ?? []).map((m: BusinessMemoryItem) => (
            <li key={m.id} className="rounded-lg bg-muted/50 p-2">
              <div className="flex items-start justify-between gap-2">
                <p className="font-medium">{m.title}</p>
                {admin ? (
                  <span className="flex shrink-0 gap-1">
                    <button
                      type="button"
                      onClick={() => setEdit({ id: m.id, title: m.title, content: m.content })}
                      className="underline"
                    >
                      Edit
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        props.onAsk({
                          title: `Delete "${m.title}" from business memory?`,
                          body: "The assistant will no longer follow it in any conversation.",
                          confirm: "Delete",
                          run: async () => {
                            await conversationsApi.removeBusiness(m.id);
                            await qc.invalidateQueries({ queryKey: ["assistant-business"] });
                          },
                        })
                      }
                      className="text-destructive underline"
                    >
                      Delete
                    </button>
                  </span>
                ) : null}
              </div>
              <p className="mt-0.5 whitespace-pre-wrap text-muted-foreground">{m.content}</p>
            </li>
          ))}
          {business.data && !business.data.length ? (
            <li className="text-muted-foreground">Nothing saved yet.</li>
          ) : null}
        </ul>
      </div>
    </section>
  );
}
