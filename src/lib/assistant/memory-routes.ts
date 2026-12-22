// SERVER-ONLY. The dashboard's assistant memory routes pass through to the backend as the signed-in owner. The owner
// comes from the session cookie only: owner headers a browser might send are never forwarded.
import { MemoryError, memoryCall } from "./memory-store";
import { ownerOf } from "./owner";

export const CONVERSATION_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const reply = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json", "cache-control": "no-store" },
  });

export const badRequest = (error: string, status = 400) => reply({ error }, status);

/** Read the JSON body, or undefined when there is none. */
export async function jsonBody(request: Request): Promise<unknown> {
  const text = await request.text().catch(() => "");
  if (!text) return undefined;
  try {
    return JSON.parse(text);
  } catch {
    throw new MemoryError("invalid JSON", 400);
  }
}

/** Call the backend's assistant memory API as the signed-in owner and answer the browser. */
export async function forward(
  request: Request,
  method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE",
  path: string,
  body?: unknown,
): Promise<Response> {
  // The typed name is a label only (who in the team did it); the owner is the login.
  const owner = await ownerOf(
    request,
    decodeURIComponent(request.headers.get("x-assistant-user") ?? ""),
  );
  if (!owner) return badRequest("Not signed in", 401);
  try {
    return reply(await memoryCall(owner, method, path, body));
  } catch (e) {
    if (e instanceof MemoryError && e.status < 500) return reply({ error: e.message }, e.status);
    console.error("[assistant-memory]", method, path, e);
    return reply(
      { error: "Conversation history is unavailable right now. Please try again." },
      503,
    );
  }
}
