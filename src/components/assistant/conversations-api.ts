// Browser side of the assistant's saved conversations (/api/assistant/conversations...). The server decides whose
// history it is from the login; the browser keeps no copy of conversations (Prince, 22 Dec 2026).
import { CONVERSATIONS_KEY } from "./store-key";

export interface ConversationItem {
  id: string;
  title: string;
  status: "active" | "archived";
  message_count: number;
  updated_at: string | null;
  snippet?: string;
}
export interface SavedMessage {
  seq: number;
  role: "user" | "assistant";
  content: string;
  meta: Record<string, unknown>;
}
export interface SavedConversation extends ConversationItem {
  messages: SavedMessage[];
  summary: { content: string; covers_through_seq: number; version: number } | null;
  context: { focus_client: string; working_set: { ids?: string[]; label?: string } } | null;
}
export interface BusinessMemoryItem {
  id: number;
  title: string;
  content: string;
  version: number;
  updated_by: string;
  updated_at: string;
}

/** The typed name (a label only: the login decides whose history it is). */
const who = () => {
  try {
    return encodeURIComponent(sessionStorage.getItem("rgf-handler-name") || "");
  } catch {
    return "";
  }
};

async function call<T>(method: string, url: string, body?: unknown): Promise<T> {
  const res = await fetch(url, {
    method,
    headers: { "Content-Type": "application/json", "x-assistant-user": who() },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
  const j = (await res.json().catch(() => ({}))) as { error?: string };
  if (!res.ok) throw new Error(j.error || `Conversation history unavailable (${res.status})`);
  return j as T;
}

const C = "/api/assistant/conversations";
export const conversationsApi = {
  list: (status: "active" | "archived" = "active") =>
    call<{ items: ConversationItem[] }>("GET", `${C}?status=${status}`).then((r) => r.items),
  search: (q: string) =>
    call<{ items: ConversationItem[] }>("GET", `${C}?q=${encodeURIComponent(q)}`).then(
      (r) => r.items,
    ),
  get: (id: string) => call<SavedConversation>("GET", `${C}/${id}`),
  rename: (id: string, title: string) => call("PATCH", `${C}/${id}`, { title }),
  setStatus: (id: string, status: "active" | "archived") => call("PATCH", `${C}/${id}`, { status }),
  remove: (id: string) => call("DELETE", `${C}/${id}`),
  clearAll: () => call<{ deleted: number }>("DELETE", `${C}?confirm=true`),
  resetMemory: (conversationId?: string) =>
    call<{ reset: number }>(
      "POST",
      "/api/assistant/memory-reset",
      conversationId ? { conversation_id: conversationId } : {},
    ),
  saveMessages: (
    id: string,
    messages: { role: "user" | "assistant"; content: string; meta?: Record<string, unknown> }[],
    title?: string,
  ) =>
    call<{ seqs: number[] }>("POST", `${C}/${id}/messages`, {
      messages,
      ...(title ? { title } : {}),
    }),
  setConfirm: (id: string, seq: number, state: "done" | "cancelled") =>
    call("PATCH", `${C}/${id}/messages/${seq}`, { confirm_state: state }),
  business: () =>
    call<{ items: BusinessMemoryItem[] }>("GET", "/api/assistant/business-memory").then(
      (r) => r.items,
    ),
  addBusiness: (title: string, content: string) =>
    call("POST", "/api/assistant/business-memory", { title, content }),
  updateBusiness: (id: number, title: string, content: string) =>
    call("PATCH", `/api/assistant/business-memory/${id}`, { title, content }),
  removeBusiness: (id: number) => call("DELETE", `/api/assistant/business-memory/${id}`),
};

// ---- conversations saved only in this browser before Dec 2026: moved to the login's history once, then removed.
interface LocalConvo {
  id: string;
  title: string;
  messages: { role: string; content: string; context?: string }[];
}

export function localConversations(): LocalConvo[] {
  try {
    const list = JSON.parse(localStorage.getItem(CONVERSATIONS_KEY) || "[]") as LocalConvo[];
    return Array.isArray(list) ? list.filter((c) => c && Array.isArray(c.messages)) : [];
  } catch {
    return [];
  }
}

export function forgetLocalConversations(): void {
  try {
    localStorage.removeItem(CONVERSATIONS_KEY);
  } catch {
    // storage unavailable
  }
}

/** Move this browser's old conversations into the login's history; then remove them from the browser. */
export async function moveLocalConversations(): Promise<number> {
  let moved = 0;
  for (const c of localConversations()) {
    const messages = c.messages
      .filter((m) => (m.role === "user" || m.role === "assistant") && typeof m.content === "string")
      .filter((m) => m.content.trim())
      .slice(0, 50)
      .map((m) => ({
        role: m.role as "user" | "assistant",
        content: m.content,
        meta: m.context ? { context: m.context } : {},
      }));
    if (!messages.length) continue;
    await conversationsApi.saveMessages(
      crypto.randomUUID(),
      messages,
      c.title || "Saved conversation",
    );
    moved++;
  }
  forgetLocalConversations();
  return moved;
}
