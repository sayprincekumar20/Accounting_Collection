import { createFileRoute } from "@tanstack/react-router";
import { fetchAllDataTableRows, RECENT_60_DAYS } from "@/lib/tables";
import { companyKey, cycleStart } from "@/lib/client-activity";
import { approvalCounts } from "@/lib/cycle";
import { isNotReachedAlert } from "@/lib/authorship";
import { ESCALATION_TYPES, escalationAgeHours, escalationType } from "@/lib/escalation-type";
import { isSystemRow } from "@/lib/escalation-alerts";
import { withoutTestAccount } from "@/lib/test-account";

// AR management summary for the Overview page: aging with the promised part, promise pipeline,
// escalations by type, this cycle's contact funnel and the top overdue clients.
type Row = Record<string, unknown>;
const s = (v: unknown) => (v == null ? "" : String(v));
const n = (v: unknown) => Number(v) || 0;
const r2 = (v: number) => Math.round(v * 100) / 100;
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });
const manilaDay = (t: number) => new Date(t + 8 * 3600000).toISOString().slice(0, 10);
const at = (r: Row) => new Date(s(r["timestamp"]) || s(r["createdAt"])).getTime() || 0;

export const BUCKETS = ["Current", "1-30 days", "31-60 days", "61-90 days", "90+ days"] as const;
export function bucketOf(
  dueIso: string,
  status: string,
  todayIso: string,
): (typeof BUCKETS)[number] {
  if (status === "CURRENT" || !dueIso) return "Current";
  const days = Math.floor(
    (new Date(todayIso).getTime() - new Date(dueIso.slice(0, 10)).getTime()) / 86400000,
  );
  if (days <= 0) return "Current";
  if (days <= 30) return "1-30 days";
  if (days <= 60) return "31-60 days";
  if (days <= 90) return "61-90 days";
  return "90+ days";
}

export function computeInsights(
  allClients: Row[],
  everyPromise: Row[],
  allEscalations: Row[],
  allApprovals: Row[],
  allLogs: Row[],
  allConvos: Row[],
  now = Date.now(),
) {
  // The test account is used for live tests: it never counts here (Prince, 16 Dec).
  const clients = withoutTestAccount(allClients);
  const allPromises = withoutTestAccount(everyPromise);
  const escalations = withoutTestAccount(allEscalations);
  const approvals = withoutTestAccount(allApprovals);
  const logs = withoutTestAccount(allLogs);
  const convos = withoutTestAccount(allConvos);
  const today = manilaDay(now);
  // A cancelled promise (wrong or test, Cancel promise) is no promise at all (Prince, 15 Dec).
  const promises = allPromises.filter((p) => s(p["status"]).toLowerCase() !== "cancelled");
  const active = clients.filter(
    (c) =>
      s(c["status"]).toUpperCase() !== "INACTIVE" &&
      s(c["client_id"]) &&
      n(c["collection_amount"]) > 0,
  );
  // latest promise per company
  const latest = new Map<string, Row>();
  for (const p of promises) {
    const k = companyKey(p["client_id"]);
    if (!latest.has(k) || at(p) > at(latest.get(k)!)) latest.set(k, p);
  }
  const promisedCo = new Set(
    [...latest.entries()]
      .filter(([, p]) => s(p["promise_date"]).slice(0, 10) >= today)
      .map(([k]) => k),
  );

  // aging
  const aging = BUCKETS.map((b) => ({ bucket: b, amount: 0, promised: 0, invoices: 0 }));
  const top: {
    client_id: string;
    client_name: string;
    overdue: number;
    total: number;
    oldest_days: number;
    promised: boolean;
  }[] = [];
  const invoicesOf = new Map<string, Map<string, number>>(); // company -> invoice number -> balance
  for (const c of active) {
    const k = companyKey(c["client_id"]);
    let oldest = 0;
    try {
      for (const b of JSON.parse(s(c["branches_data"]) || "[]") as Row[]) {
        let inv: Row[] = [];
        try {
          inv = JSON.parse(s(b["invoice_details"]) || "[]");
        } catch {
          inv = [];
        }
        for (const i of inv) {
          const bal = n(i["balance"]);
          if (bal <= 0) continue;
          if (!invoicesOf.has(k)) invoicesOf.set(k, new Map());
          invoicesOf.get(k)!.set(s(i["invoice_number"]), bal);
          const bk = bucketOf(s(i["due_date"]), s(i["status"]).toUpperCase(), today);
          const row = aging.find((a) => a.bucket === bk)!;
          row.amount += bal;
          row.invoices += 1;
          if (promisedCo.has(k)) row.promised += bal;
          if (bk !== "Current")
            oldest = Math.max(
              oldest,
              Math.floor(
                (new Date(today).getTime() - new Date(s(i["due_date"]).slice(0, 10)).getTime()) /
                  86400000,
              ),
            );
        }
      }
    } catch {
      // unreadable invoice data
    }
    if (n(c["overdue_total"]) > 0)
      top.push({
        client_id: s(c["client_id"]),
        client_name: s(c["client_name"]),
        overdue: n(c["overdue_total"]),
        total: n(c["collection_amount"]),
        oldest_days: oldest,
        promised: promisedCo.has(k),
      });
  }

  // promise pipeline (Monday-Sunday weeks, Manila)
  const wd = new Date(now + 8 * 3600000).getUTCDay() || 7;
  const weekStart = manilaDay(now - (wd - 1) * 86400000);
  const nextWeekStart = manilaDay(now + (8 - wd) * 86400000);
  const weekAfter = manilaDay(now + (15 - wd) * 86400000);
  const totalByCo = new Map(
    active.map((c) => [companyKey(c["client_id"]), n(c["collection_amount"])]),
  );
  const pipeline = {
    this_week: { clients: 0, amount: 0 },
    next_week: { clients: 0, amount: 0 },
    kept: 0,
    broken: 0,
  };
  for (const [k, p] of latest) {
    const d = s(p["promise_date"]).slice(0, 10);
    const amt = totalByCo.get(k) ?? 0;
    if (d >= weekStart && d < nextWeekStart && d >= today) {
      pipeline.this_week.clients++;
      pipeline.this_week.amount += amt;
    } else if (d >= nextWeekStart && d < weekAfter) {
      pipeline.next_week.clients++;
      pipeline.next_week.amount += amt;
    }
    if (d < today && d >= manilaDay(now - 30 * 86400000)) {
      // The backend's own verdict when there is one; old n8n rows: still owing means broken.
      const st = s(p["status"]).toLowerCase();
      if (st === "kept" || (st !== "broken" && amt <= 0)) pipeline.kept++;
      else pipeline.broken++;
    }
  }

  // escalations by type
  const esc = escalations.filter(
    (e) => !isSystemRow(e) && !isNotReachedAlert(e["reason"]) && s(e["entry_id"]),
  );
  const byType = ESCALATION_TYPES.map((t) => ({
    type: t,
    open: 0,
    in_progress: 0,
    done: 0,
    avg_open_hours: 0,
    avg_resolve_hours: 0,
  }));
  const openHours = new Map<string, number[]>();
  const resolveHours = new Map<string, number[]>(); // raised -> resolved, for the resolved ones
  for (const e of esc) {
    const t = escalationType(e["reason"]);
    const st = s(e["status"]).toUpperCase() || "OPEN";
    const row = byType.find((x) => x.type === t)!;
    if (st === "DONE") row.done++;
    else if (st === "IN_PROGRESS") row.in_progress++;
    else row.open++;
    if (st === "DONE" && s(e["handled_at"])) {
      const list = resolveHours.get(t) ?? [];
      list.push(
        escalationAgeHours(s(e["timestamp"]) || s(e["createdAt"]), st, s(e["handled_at"]), now),
      );
      resolveHours.set(t, list);
    }
    if (st !== "DONE") {
      const list = openHours.get(t) ?? [];
      list.push(
        escalationAgeHours(s(e["timestamp"]) || s(e["createdAt"]), st, s(e["handled_at"]), now),
      );
      openHours.set(t, list);
    }
  }
  const avg = (list: number[]) =>
    list.length ? Math.round(list.reduce((a, b) => a + b, 0) / list.length) : 0;
  for (const row of byType) {
    row.avg_open_hours = avg(openHours.get(row.type) ?? []);
    row.avg_resolve_hours = avg(resolveHours.get(row.type) ?? []);
  }
  const avgResolveHours = avg([...resolveHours.values()].flat());

  // contact funnel this cycle
  const cs = cycleStart(new Date(now)).getTime();
  // Approved this week: each company's newest approval, with the invoices AR unticked.
  const approvedRows = new Map<string, Row>();
  for (const a of approvals) {
    const k = s(a["company_key"]).toLowerCase();
    const prev = approvedRows.get(k);
    if (
      !prev ||
      (new Date(s(a["approved_at"])).getTime() || 0) >
        (new Date(s(prev["approved_at"])).getTime() || 0)
    )
      approvedRows.set(k, a);
  }
  const approved = new Set(
    [...approvedRows.entries()]
      .filter(
        ([, a]) =>
          (a["approved"] === true || s(a["approved"]) === "true") &&
          approvalCounts(new Date(s(a["approved_at"])).getTime() || 0, cs),
      )
      .map(([k]) => k),
  );
  const excludedOf = (k: string): Set<string> => {
    const raw = approvedRows.get(k)?.["excluded_invoices"];
    try {
      const list = Array.isArray(raw) ? raw : (JSON.parse(s(raw) || "[]") as unknown[]);
      return new Set(list.map((x) => s(x)));
    } catch {
      return new Set();
    }
  };
  const since = (r: Row) => at(r) >= cs;
  const coSet = (rows: Row[]) => new Set(rows.map((r) => companyKey(r["client_id"])));
  // The funnel follows this week's automatic reminders only: AR's manual contacts are left out (Prince, 16 Dec).
  const auto = (l: Row) => s(l["trigger_source"]).toUpperCase() !== "MANUAL";
  const texted = coSet(
    logs.filter(
      (l) =>
        since(l) &&
        auto(l) &&
        s(l["event_type"]).toUpperCase() === "SEND_SUCCESS" &&
        s(l["channel"]).toUpperCase() !== "VOICE",
    ),
  );
  const called = coSet(
    logs.filter(
      (l) =>
        since(l) &&
        auto(l) &&
        s(l["channel"]).toUpperCase() === "VOICE" &&
        s(l["event_type"]).toUpperCase() === "CALL_INITIATED",
    ),
  );
  const answered = new Set(
    [
      ...coSet(
        convos.filter(
          (c) =>
            since(c) &&
            s(c["channel"]).toUpperCase() === "VOICE" &&
            !/no transcript available/i.test(s(c["message_text"])),
        ),
      ),
    ].filter((k) => called.has(k)), // an answer counts only for an automatic call
  );
  const replied = coSet(
    convos.filter(
      (c) =>
        since(c) &&
        s(c["direction"]).toUpperCase() === "INBOUND" &&
        s(c["channel"]).toUpperCase() !== "VOICE",
    ),
  );
  const promisedCycle = coSet(promises.filter(since));
  // Each step: how many clients, what they owe, their share of the approved clients and who they are (Prince, 16 Dec).
  // What each client was approved for: its open invoices minus the ones AR unticked (its whole balance when the
  // invoice list is not known).
  const owed = new Map(
    active.map((c) => {
      const k = companyKey(c["client_id"]);
      const inv = invoicesOf.get(k);
      if (!inv || !inv.size) return [k, n(c["collection_amount"])] as const;
      const out = excludedOf(k);
      return [
        k,
        [...inv.entries()].reduce((t, [no, bal]) => t + (out.has(no) ? 0 : bal), 0),
      ] as const;
    }),
  );
  const named = new Map(active.map((c) => [companyKey(c["client_id"]), s(c["client_name"])]));
  const step = (name: string, keys: Set<string>) => {
    const list = [...keys].filter(Boolean);
    const amount = list.reduce((t, k) => t + (owed.get(k) ?? 0), 0);
    return {
      step: name,
      clients: list.length,
      amount: r2(amount),
      pct: approved.size ? Math.round((list.length / approved.size) * 100) : 0,
      names: list
        .sort((a, b) => (owed.get(b) ?? 0) - (owed.get(a) ?? 0))
        .slice(0, 50)
        .map((k) => named.get(k) || k),
    };
  };
  const funnel = [
    step("Approved", approved),
    step("Texted", texted),
    step("Replied", replied),
    step("Called", called),
    step("Answered", answered),
    step("Promised", promisedCycle),
  ];

  return {
    today,
    aging: aging.map((a) => ({ ...a, amount: r2(a.amount), promised: r2(a.promised) })),
    pipeline: {
      ...pipeline,
      this_week: { ...pipeline.this_week, amount: r2(pipeline.this_week.amount) },
      next_week: { ...pipeline.next_week, amount: r2(pipeline.next_week.amount) },
    },
    escalations: byType,
    avg_resolve_hours: avgResolveHours,
    funnel,
    top_overdue: top.sort((a, b) => b.overdue - a.overdue).slice(0, 10),
  };
}

export const Route = createFileRoute("/api/insights")({
  server: {
    handlers: {
      GET: async () => {
        try {
          const [clients, promises, escalations, approvals, logs, convos] = await Promise.all([
            fetchAllDataTableRows<Row>("rJpqXxmxhqJnlLrJ"),
            fetchAllDataTableRows<Row>("JyGFOqTqI3QXHJbb").catch(() => [] as Row[]),
            fetchAllDataTableRows<Row>("ANfkZZDIrDuC4RjK").catch(() => [] as Row[]),
            fetchAllDataTableRows<Row>("3IvKKI4AwrBlDeOo").catch(() => [] as Row[]),
            // the funnel only uses this cycle: last 60 days are enough
            fetchAllDataTableRows<Row>("a32Z5oGcNi0xzefb", RECENT_60_DAYS).catch(() => [] as Row[]),
            fetchAllDataTableRows<Row>("2WtfkEaHiBSzgItW", RECENT_60_DAYS).catch(() => [] as Row[]),
          ]);
          return json(computeInsights(clients, promises, escalations, approvals, logs, convos));
        } catch (err) {
          console.error("[insights] error:", err);
          return json({ error: "Failed to load insights" }, 500);
        }
      },
    },
  },
});
