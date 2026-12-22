// SERVER-ONLY. The assistant's conversations and memory in the backend (core /v1/assistant). Every call carries the
// owner from the session, so the backend only ever returns that owner's history.
import { coreFetch } from "@/lib/core-client";
import { ownerHeaders, type AssistantOwner } from "./owner";
import type { StoredMessage, StoredSummary } from "./context-window";

export interface StoredContext {
  focus_client: string;
  working_set: { ids?: string[]; label?: string };
  filters: Record<string, unknown>;
  last_tools: unknown[];
}
export interface StoredConversation {
  id: string;
  title: string;
  status: "active" | "archived";
  message_count: number;
  messages: StoredMessage[];
  summary: (StoredSummary & { version: number }) | null;
  context: StoredContext | null;
}
export interface BusinessMemory {
  id: number;
  title: string;
  content: string;
  version: number;
  updated_by: string;
  updated_at: string;
}

export class MemoryError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

/** One call to the backend's assistant memory API, as this owner. */
export async function memoryCall<T>(
  owner: AssistantOwner,
  method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE",
  path: string,
  body?: unknown,
): Promise<T> {
  const res = await coreFetch(`/v1/assistant${path}`, {
    method,
    body,
    actor: owner.actor,
    headers: ownerHeaders(owner),
    timeoutMs: 15_000,
  });
  if (!res.ok) {
    const detail = await res
      .json()
      .then((j: { detail?: unknown }) => String(j.detail ?? ""))
      .catch(() => "");
    throw new MemoryError(detail || `assistant memory answered ${res.status}`, res.status);
  }
  return (await res.json()) as T;
}

const enc = encodeURIComponent;

export const memory = {
  ensure: (o: AssistantOwner, id: string, title?: string) =>
    memoryCall<{ id: string; title: string }>(o, "PUT", `/conversations/${enc(id)}`, {
      ...(title ? { title } : {}),
    }),
  get: (o: AssistantOwner, id: string) =>
    memoryCall<StoredConversation>(o, "GET", `/conversations/${enc(id)}`),
  append: (
    o: AssistantOwner,
    id: string,
    messages: { role: "user" | "assistant"; content: string; meta?: Record<string, unknown> }[],
  ) =>
    memoryCall<{ seqs: number[] }>(o, "POST", `/conversations/${enc(id)}/messages`, { messages }),
  putContext: (o: AssistantOwner, id: string, ctx: Partial<StoredContext>) =>
    memoryCall<{ ok: boolean }>(o, "PUT", `/conversations/${enc(id)}/context`, ctx),
  putSummary: (o: AssistantOwner, id: string, content: string, coversThroughSeq: number) =>
    memoryCall<{ version: number }>(o, "PUT", `/conversations/${enc(id)}/summary`, {
      content,
      covers_through_seq: coversThroughSeq,
    }),
  business: (o: AssistantOwner) =>
    memoryCall<{ items: BusinessMemory[] }>(o, "GET", "/business-memory"),
};
