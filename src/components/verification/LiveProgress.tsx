import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "@tanstack/react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { dvRequest } from "@/lib/dv";
import { displayPercent, type ProgressItem } from "@/lib/dv-progress";

const TONE = {
  ok: { bar: "bg-success", text: "text-success", label: "Done" },
  no_documents: { bar: "bg-warning", text: "text-warning", label: "No readable documents" },
  failed: { bar: "bg-destructive", text: "text-destructive", label: "Could not be completed" },
} as const;

/** "Running now": one animated bar per verification in progress, with the customer name and the
 *  step the engine is working on; at the end the bar is full and links to the review. */
export function LiveProgress() {
  const queryClient = useQueryClient();
  const { data } = useQuery({
    queryKey: ["dv-progress"],
    queryFn: () => dvRequest<{ items: ProgressItem[] }>("/api/dv-progress"),
    refetchInterval: 3000,
  });
  const items = useMemo(() => data?.items ?? [], [data]);
  const [now, setNow] = useState(() => Date.now());
  const running = items.some((i) => !i.finished);

  useEffect(() => {
    if (!items.length) return;
    const t = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(t);
  }, [items.length]);

  // a check just finished: refresh the list so its review appears
  const seenFinished = useRef(new Set<string>());
  useEffect(() => {
    let fresh = false;
    for (const i of items) {
      if (i.finished && !seenFinished.current.has(i.job_id)) {
        seenFinished.current.add(i.job_id);
        fresh = true;
      }
    }
    if (fresh) void queryClient.invalidateQueries({ queryKey: ["dv-reviews"] });
  }, [items, queryClient]);

  if (!items.length) return null;
  return (
    <section
      aria-label="Verifications in progress"
      className="surface-card mb-5 p-4"
      aria-live="polite"
    >
      <div className="mb-3 flex items-center gap-2">
        <span
          className={`inline-block h-2.5 w-2.5 rounded-full ${running ? "animate-pulse bg-primary" : "bg-success"}`}
        />
        <h2 className="text-sm font-semibold uppercase tracking-wider">
          {running ? "Running now" : "Just finished"}
        </h2>
      </div>
      <ul className="space-y-3">
        {items.map((i) => {
          const pct = displayPercent(i, now);
          const tone = i.outcome ? TONE[i.outcome] : null;
          return (
            <li key={i.job_id}>
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <p className="font-semibold">
                  {i.account_name}
                  {i.customer_number ? (
                    <span className="ml-2 text-xs font-normal text-muted-foreground">
                      {i.customer_number}
                    </span>
                  ) : null}
                  {i.source === "batch" ? (
                    <span className="ml-2 rounded-full bg-muted px-2 py-0.5 text-[10px] font-semibold uppercase">
                      Batch check
                    </span>
                  ) : null}
                </p>
                <p className={`text-xs ${tone ? tone.text : "text-muted-foreground"}`}>
                  {tone ? tone.label : i.label}
                  {i.finished && i.review_id ? (
                    <>
                      {" · "}
                      <Link
                        to="/verification/$reviewId"
                        params={{ reviewId: i.review_id }}
                        className="font-semibold underline"
                      >
                        Open {i.review_number}
                      </Link>
                    </>
                  ) : null}
                </p>
              </div>
              <div
                role="progressbar"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={pct}
                aria-label={`${i.account_name}: ${i.label}`}
                className="mt-1.5 flex items-center gap-3"
              >
                <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-muted">
                  <div
                    className={`h-full rounded-full transition-all duration-500 ease-out ${tone ? tone.bar : "bg-primary"}`}
                    style={{ width: `${pct}%` }}
                  />
                </div>
                <span className="w-10 text-right text-xs tabular-nums text-muted-foreground">
                  {pct}%
                </span>
              </div>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
