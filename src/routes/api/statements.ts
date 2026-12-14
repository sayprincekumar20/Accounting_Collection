// Statement preview and confirmation (Collection Approvals), through the new backend. Nothing here sends a message.
// Behind the switch "wave2.statements": while it is on n8n the screen shows nothing new. Shadow = preview only,
// core = preview and confirm.
import { createFileRoute } from "@tanstack/react-router";
import { coreFetch, switchMode } from "@/lib/core-client";

const SWITCH = "wave2.statements";
const s = (v: unknown) => (v == null ? "" : String(v));
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });

export const Route = createFileRoute("/api/statements")({
  server: {
    handlers: {
      /** What the screen needs: the mode of the switch and the latest confirmed statement of each client. */
      GET: async ({ request }) => {
        const mode = await switchMode(SWITCH);
        const file = new URL(request.url).searchParams.get("file");
        const history = new URL(request.url).searchParams.get("history");
        if (history !== null) {
          // Every statement PDF of one client, newest first.
          if (mode === "n8n" || !history || history.length > 250) return json({ items: [] });
          try {
            const res = await coreFetch(`/v1/statements?client_id=${encodeURIComponent(history)}`, {
              method: "GET",
              actor: "dashboard",
              timeoutMs: 8_000,
            });
            if (!res.ok) throw new Error(`backend ${res.status}`);
            const out = (await res.json()) as { items?: unknown[] };
            return json({ items: out.items ?? [] });
          } catch (err) {
            console.warn("[statements] history unreadable:", String(err).slice(0, 120));
            return json({ items: [] });
          }
        }
        if (file !== null) {
          // The confirmed PDF itself, named "<customer> - Statement - <date>.pdf".
          if (!/^\d{1,9}$/.test(file)) return json({ error: "Bad statement number." }, 400);
          if (mode === "n8n") return json({ error: "Statements are not switched on." }, 409);
          try {
            const res = await coreFetch(`/v1/statements/${file}/file`, {
              method: "GET",
              actor: "dashboard",
              timeoutMs: 20_000,
            });
            if (!res.ok)
              return json({ error: "Statement not found." }, res.status === 404 ? 404 : 502);
            const name = res.headers.get("x-file-name") ?? "statement.pdf";
            return new Response(res.body, {
              status: 200,
              headers: {
                "Content-Type": "application/pdf",
                // a preview in the browser (its PDF viewer still lets staff download it), not a direct download
                "Content-Disposition": `inline; filename*=UTF-8''${name}`,
                "Cache-Control": "no-store",
              },
            });
          } catch (err) {
            console.warn("[statements] file unreadable:", String(err).slice(0, 120));
            return json({ error: "Statement could not be read." }, 502);
          }
        }
        if (mode === "n8n") return json({ mode, latest: [] });
        try {
          const res = await coreFetch("/v1/statements/latest", {
            method: "GET",
            actor: "dashboard",
            timeoutMs: 8_000,
          });
          if (!res.ok) throw new Error(`backend ${res.status}`);
          const out = (await res.json()) as { items?: unknown[] };
          // What each customer really received (attached to a sent reminder); a failure here only hides that line.
          const got = await coreFetch("/v1/statements/received", {
            method: "GET",
            actor: "dashboard",
            timeoutMs: 8_000,
          })
            .then(async (r) =>
              r.ok ? (((await r.json()) as { items?: unknown[] }).items ?? []) : [],
            )
            .catch(() => [] as unknown[]);
          return json({ mode, latest: out.items ?? [], received: got });
        } catch (err) {
          console.warn(
            "[statements] backend unreadable, hiding the buttons:",
            String(err).slice(0, 120),
          );
          return json({ mode: "n8n", latest: [] });
        }
      },
      POST: async ({ request }) => {
        try {
          const b = (await request.json()) as {
            action?: string;
            client_id?: string;
            approved_by?: string;
            excluded_invoices?: unknown;
            expected_hash?: string;
          };
          const who = s(b.approved_by).trim();
          const clientId = s(b.client_id).trim();
          if (!who) return json({ error: "Your name is required." }, 400);
          if (!clientId) return json({ error: "client_id is required." }, 400);
          if (b.action !== "preview" && b.action !== "confirm")
            return json({ error: "Unknown action." }, 400);
          const mode = await switchMode(SWITCH);
          if (mode === "n8n" || (b.action === "confirm" && mode !== "core"))
            return json({ error: "Statement preview and confirmation are not switched on." }, 409);
          const excluded = (Array.isArray(b.excluded_invoices) ? b.excluded_invoices : [])
            .map((x) => s(x).slice(0, 80))
            .filter(Boolean)
            .slice(0, 500);
          const payload =
            b.action === "confirm"
              ? {
                  client_id: clientId,
                  excluded_invoices: excluded,
                  ...(b.expected_hash ? { expected_hash: s(b.expected_hash) } : {}),
                }
              : { client_id: clientId, excluded_invoices: excluded };
          const res = await coreFetch(`/v1/statements/${b.action}`, {
            method: "POST",
            actor: who.slice(0, 80),
            body: payload,
            timeoutMs: 45_000,
          });
          if (b.action === "preview" && res.ok)
            return new Response(res.body, {
              status: 200,
              headers: {
                "Content-Type": "application/pdf",
                "X-Content-Hash": res.headers.get("x-content-hash") ?? "",
                "X-File-Name": res.headers.get("x-file-name") ?? "",
                "Cache-Control": "no-store",
              },
            });
          const out = (await res.json().catch(() => ({}))) as { detail?: unknown };
          if (!res.ok) {
            const detail = out.detail;
            const message =
              typeof detail === "string"
                ? detail
                : typeof detail === "object" && detail && "message" in detail
                  ? s((detail as { message: unknown }).message)
                  : "The statement could not be made.";
            return json(
              { error: message, ...(typeof detail === "object" && detail ? { detail } : {}) },
              res.status === 409 ? 409 : res.status >= 500 ? 502 : res.status,
            );
          }
          return json(out);
        } catch (err) {
          console.error("[statements] POST error:", err);
          return json({ error: "The statement service is not reachable." }, 502);
        }
      },
    },
  },
});
