// Read a JSON answer from our own API; when it failed, throw the server's own explanation so the page can show it
// (a missing key or a refused login) instead of an empty list.
export async function readOrThrow<T>(res: Response, fallback: string): Promise<T> {
  const body = (await res.json().catch(() => ({}))) as { detail?: string; error?: string };
  if (!res.ok) throw new Error(body.detail || body.error || fallback);
  return body as T;
}
