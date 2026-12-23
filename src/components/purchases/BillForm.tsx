// New Bill and Edit Bill, laid out like Zoho Books' own form (docs: purchases/docs/zoho-bills-reference.md). Drafts
// only (Prince, 23 Dec 2026): there is no "Save and Submit" here. The logic is in lib/purchases-bill-form.ts.
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronDown, CircleX, FileText, Plus, Search, X } from "lucide-react";
import { SkeletonRows } from "@/components/collections/Skeleton";
import { Popover, PopoverAnchor, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { figure } from "@/lib/purchases-bill";
import {
  dueDate,
  emptyBill,
  fromSaved,
  isBlank,
  lineAmount,
  newLine,
  payload,
  problems,
  sums,
  type BillDraft,
  type FormOptions,
  type ItemPick,
  type Line,
  type SavedForm,
  type VendorPick,
} from "@/lib/purchases-bill-form";
import { ZOHO_FONT } from "@/lib/purchases-ui";

export interface SavedBill {
  id: number;
  bill_number: string;
  /** Fields Zoho Books did not take over as typed. */
  not_kept: string[];
}

async function read<T>(params: Record<string, string>): Promise<T> {
  const r = await fetch(`/api/purchases?${new URLSearchParams(params)}`);
  const body = (await r.json().catch(() => ({}))) as T & { error?: string };
  if (!r.ok) throw new Error(body.error || "The form could not be loaded");
  return body;
}

const BOX =
  "w-full rounded-md border border-[#d7d5e2] bg-white px-2.5 text-[13px] text-[#21263c] outline-none hover:border-[#408dfb] focus:border-[#408dfb] focus:shadow-[0_0_0_3px_rgba(64,141,251,0.16)] disabled:bg-[#f7f7f7] disabled:hover:border-[#d7d5e2]";
const INPUT = `${BOX} h-[34px]`;

export function BillForm({
  id,
  onClose,
  onSaved,
}: {
  /** null: a new bill. */
  id: number | null;
  onClose: () => void;
  onSaved: (b: SavedBill) => void;
}) {
  const [round, setRound] = useState(0);
  const options = useQuery({
    queryKey: ["purchases", "bill-options"],
    queryFn: () => read<FormOptions>({ view: "bill-options" }),
    staleTime: 300_000,
  });
  const saved = useQuery({
    queryKey: ["purchases", "bill-form", id, round],
    queryFn: () => read<SavedForm>({ view: "bill-form", id: String(id) }),
    enabled: id !== null,
    staleTime: Infinity, // never refilled under the person's hands
    gcTime: 0,
  });
  const error = options.error ?? saved.error;
  const ready = options.data && (id === null || saved.data);
  return (
    <section className="flex min-h-0 flex-1 flex-col" aria-label={id ? "Edit Bill" : "New Bill"}>
      <header className="flex h-[65px] shrink-0 items-center justify-between border-b border-[#ebeaf2] px-5">
        <h2
          className="flex items-center gap-2.5 text-xl font-medium text-black"
          style={ZOHO_FONT}
        >
          <FileText className="h-5 w-5 text-[#4c526c]" /> {id ? "Edit Bill" : "New Bill"}
        </h2>
        <button type="button" onClick={onClose} aria-label="Close">
          <X className="h-5 w-5 text-[#e54643]" />
        </button>
      </header>
      {error ? (
        <Alert>{error.message}</Alert>
      ) : !ready ? (
        <SkeletonRows rows={8} />
      ) : saved.data && !saved.data.editable ? (
        <Alert>{saved.data.reason}</Alert>
      ) : (
        <Editor
          key={round}
          id={id}
          o={options.data!}
          start={saved.data ? fromSaved(saved.data) : emptyBill(options.data!)}
          version={saved.data?.expected_modified ?? null}
          onClose={onClose}
          onSaved={onSaved}
          onReload={() => setRound((n) => n + 1)}
        />
      )}
    </section>
  );
}

function Alert({ children }: { children: ReactNode }) {
  return (
    <div role="alert" className="mx-5 mt-4 rounded-md bg-[#fdeaec] px-4 py-3 text-[13px] text-[#21263c]">
      {children}
    </div>
  );
}

interface Problem {
  text: string[];
  code?: string;
}

function Editor({
  id,
  o,
  start,
  version,
  onClose,
  onSaved,
  onReload,
}: {
  id: number | null;
  o: FormOptions;
  start: BillDraft;
  version: string | null;
  onClose: () => void;
  onSaved: (b: SavedBill) => void;
  onReload: () => void;
}) {
  const [b, setB] = useState(start);
  // One id per form: pressing Save again after a lost answer is recognised, so the bill is never made twice.
  const [requestId] = useState(() => crypto.randomUUID());
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<Problem | null>(null);
  const top = useRef<HTMLDivElement>(null);
  const dirty = b !== start;
  // After a lost answer the form is kept as it was sent: what matters now is finding out whether it was saved.
  const frozen = saving || problem?.code === "unclear" || problem?.code === "conflict";
  const set = (p: Partial<BillDraft>) => setB((x) => ({ ...x, ...p }));
  const setLine = (key: string, p: Partial<Line>) =>
    setB((x) => ({ ...x, lines: x.lines.map((l) => (l.key === key ? { ...l, ...p } : l)) }));

  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  const term = (date: string, days: number | null, label: string) => {
    const due = dueDate(date, days, label);
    return due ? { due_date: due } : {};
  };
  const pickVendor = (v: VendorPick) => {
    const label = v.payment_terms_label;
    const days = v.payment_terms ?? o.payment_terms.find((t) => t.label === label)?.days ?? null;
    set({
      vendor: v,
      ...(label
        ? {
            payment_terms: days,
            payment_terms_label: label,
            ...term(b.date, days, label),
          }
        : {}),
    });
  };

  const fail = (p: Problem) => {
    setProblem(p);
    top.current?.scrollTo({ top: 0 });
  };
  const save = async () => {
    const wrong = problems(b, o);
    if (wrong.length) return fail({ text: wrong });
    setSaving(true);
    try {
      const r = await fetch("/api/purchases/bills", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...(id === null ? {} : { id }), form: payload(b, requestId, version) }),
      });
      const body = (await r.json().catch(() => null)) as
        | (Partial<SavedBill> & { saved?: boolean; error?: string; code?: string })
        | null;
      if (r.ok && body?.saved && body.id)
        return onSaved({
          id: body.id,
          bill_number: body.bill_number ?? "",
          not_kept: body.not_kept ?? [],
        });
      if (!body?.error) throw new Error();
      fail({ text: [body.error], ...(body.code ? { code: body.code } : {}) });
    } catch {
      fail({
        text: [
          "The connection was lost, so the bill may or may not be saved. Wait a minute, then press Save again: Zoho Books is checked first, so it is not saved twice.",
        ],
        code: "unclear",
      });
    } finally {
      setSaving(false);
    }
  };

  const s = sums(b, o);
  const terms = o.payment_terms.map((t) => ({ id: t.label, name: t.label }));
  const sym = "₱";
  return (
    <>
      <div ref={top} className="min-h-0 flex-1 overflow-y-auto pb-10">
        {problem ? (
          <Alert>
            {problem.text.length === 1 ? (
              problem.text[0]
            ) : (
              <ul className="list-disc space-y-0.5 pl-4">
                {problem.text.map((t) => (
                  <li key={t}>{t}</li>
                ))}
              </ul>
            )}
            {problem.code === "conflict" ? (
              <button type="button" onClick={onReload} className="mt-2 block text-[#1c5bd9] underline">
                Open the current bill
              </button>
            ) : null}
          </Alert>
        ) : null}
        <fieldset disabled={frozen} className="min-w-0">
          <div className="mb-6 space-y-4 bg-[#f9f9fb] px-5 py-5">
            <Row label="Vendor Name" required>
              <Lookup<VendorPick>
                kind="vendors"
                label="Vendor Name"
                value={b.vendor?.name ?? ""}
                placeholder="Select a Vendor"
                onPick={pickVendor}
                className="max-w-[520px]"
                render={(v) => (
                  <>
                    {v.name}
                    {v.currency === o.currency ? null : (
                      <span className="ml-2 text-xs opacity-70">{v.currency}</span>
                    )}
                  </>
                )}
              />
              {b.vendor?.address.length ? (
                <div className="mt-3 text-xs leading-5 text-[#4c526c]">
                  <p className="font-medium uppercase text-[#6c718a]">Billing Address</p>
                  {b.vendor.address.map((x, i) => (
                    <p key={i}>{x}</p>
                  ))}
                </div>
              ) : null}
            </Row>
            <Row label="Branch">
              <Choice
                label="Branch"
                value={b.branch_id}
                options={o.branches}
                onPick={(v) => set({ branch_id: v ?? "" })}
                className="max-w-[320px]"
              />
            </Row>
          </div>
          <div className="space-y-4 px-5">
            <Row label="Bill#" required>
              <input
                aria-label="Bill#"
                className={`${INPUT} max-w-[320px]`}
                value={b.bill_number}
                maxLength={50}
                onChange={(e) => set({ bill_number: e.target.value })}
              />
            </Row>
            <Row label="Order Number">
              <input
                aria-label="Order Number"
                className={`${INPUT} max-w-[320px]`}
                value={b.reference_number}
                maxLength={100}
                onChange={(e) => set({ reference_number: e.target.value })}
              />
            </Row>
            {o.custom_fields.map((f) => (
              <Row key={f.index} label={f.label}>
                <input
                  type="checkbox"
                  aria-label={f.label}
                  className="mt-2.5 h-3.5 w-3.5 accent-[#408dfb]"
                  checked={b.custom_fields[f.index] ?? false}
                  onChange={(e) =>
                    set({ custom_fields: { ...b.custom_fields, [f.index]: e.target.checked } })
                  }
                />
              </Row>
            ))}
            <Row label="Bill Date" required>
              <input
                type="date"
                aria-label="Bill Date"
                className={`${INPUT} max-w-[320px]`}
                value={b.date}
                onChange={(e) =>
                  set({
                    date: e.target.value,
                    ...term(e.target.value, b.payment_terms, b.payment_terms_label),
                  })
                }
              />
            </Row>
            <Row label="Transaction Posting Date" required>
              <input
                type="date"
                aria-label="Transaction Posting Date"
                className={`${INPUT} max-w-[320px]`}
                value={b.posting_date}
                onChange={(e) => set({ posting_date: e.target.value })}
              />
            </Row>
            <Row label="Due Date">
              <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
                <input
                  type="date"
                  aria-label="Due Date"
                  className={`${INPUT} max-w-[320px]`}
                  value={b.due_date}
                  onChange={(e) =>
                    set({
                      due_date: e.target.value,
                      payment_terms: null,
                      payment_terms_label: "Custom",
                    })
                  }
                />
                <span className="text-[13px]">Payment Terms</span>
                <Choice
                  label="Payment Terms"
                  value={b.payment_terms_label}
                  options={
                    terms.some((t) => t.id === b.payment_terms_label) || !b.payment_terms_label
                      ? terms
                      : [...terms, { id: b.payment_terms_label, name: b.payment_terms_label }]
                  }
                  onPick={(v) => {
                    const t = o.payment_terms.find((x) => x.label === v);
                    if (t)
                      set({
                        payment_terms: t.days,
                        payment_terms_label: t.label,
                        ...term(b.date, t.days, t.label),
                      });
                  }}
                  className="!w-[220px]"
                />
              </div>
            </Row>
          </div>
          <div className="mx-5 mt-7 border-t border-[#ebeaf2] pt-4">
            <Choice
              label="Item rates are"
              value={b.is_inclusive_tax ? "in" : "ex"}
              options={[
                { id: "ex", name: "Tax Exclusive" },
                { id: "in", name: "Tax Inclusive" },
              ]}
              onPick={(v) => set({ is_inclusive_tax: v === "in" })}
              className="!w-[180px]"
            />
          </div>
          <div className="relative mt-3 overflow-x-auto px-5">
            <table className="w-full min-w-[1040px] border-collapse border border-[#ebeaf2] text-[13px]">
              <caption className="border border-b-0 border-[#ebeaf2] bg-[#f9f9fb] px-3 py-2.5 text-left text-[13px] font-semibold">
                Item Table
              </caption>
              <thead className="text-[11px] font-semibold uppercase text-[#4c526c]">
                <tr className="border-b border-[#ebeaf2] text-left">
                  <th className="min-w-[250px] px-3 py-2">Item Details</th>
                  <th className="w-[190px] border-l border-[#ebeaf2] px-3 py-2">Account</th>
                  <th className="w-[105px] border-l border-[#ebeaf2] px-3 py-2 text-right">
                    Quantity
                  </th>
                  <th className="w-[115px] border-l border-[#ebeaf2] px-3 py-2 text-right">Rate</th>
                  <th className="w-[140px] border-l border-[#ebeaf2] px-3 py-2">Tax</th>
                  <th className="w-[140px] border-l border-[#ebeaf2] px-3 py-2">TDS</th>
                  <th className="w-[120px] border-l border-[#ebeaf2] px-3 py-2 text-right">
                    Amount
                  </th>
                  <th className="w-9">
                    <span className="sr-only">Remove</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {b.lines.map((l, i) => (
                  <LineRow
                    key={l.key}
                    n={i + 1}
                    l={l}
                    o={o}
                    onChange={(p) => setLine(l.key, p)}
                    onRemove={() =>
                      set({
                        lines:
                          b.lines.length > 1 ? b.lines.filter((x) => x.key !== l.key) : [newLine()],
                      })
                    }
                  />
                ))}
              </tbody>
            </table>
          </div>
          <div className="flex flex-wrap items-start justify-between gap-8 px-5 pt-4">
            <div className="min-w-[280px] flex-1">
              <button
                type="button"
                onClick={() => set({ lines: [...b.lines, newLine()] })}
                disabled={frozen || b.lines.length >= 100}
                className="flex h-8 items-center gap-1.5 rounded-md bg-[#f1f4ff] px-2.5 text-[13px] hover:bg-[#e3e9ff]"
              >
                <Plus className="h-4 w-4 rounded-full bg-[#408dfb] p-0.5 text-white" /> Add New Row
              </button>
              <label className="mt-8 block max-w-[420px] text-[13px]">
                Notes
                <textarea
                  className={`${BOX} mt-1.5 min-h-[64px] py-2`}
                  value={b.notes}
                  maxLength={5000}
                  onChange={(e) => set({ notes: e.target.value })}
                />
                <span className="mt-1 block text-xs text-[#6c718a]">
                  It will not be shown in PDF
                </span>
              </label>
            </div>
            <dl className="w-full max-w-[460px] space-y-3.5 rounded-lg bg-[#f9f9fb] p-5 text-[13px]">
              <Sum
                label="Sub Total"
                note={b.is_inclusive_tax ? "(Tax Inclusive)" : ""}
                value={figure(s.subTotal)}
                strong
              />
              {s.taxes.map((t) => (
                <Sum key={t.label} label={t.label} value={figure(t.amount)} />
              ))}
              {s.tds ? <Sum label="TDS" value={`- ${figure(s.tds)}`} /> : null}
              <div className="flex items-center justify-between gap-3">
                <dt className="flex min-w-0 items-center gap-3">
                  <input
                    aria-label="Adjustment label"
                    className={`${INPUT} !w-[130px] border-dashed`}
                    value={b.adjustment_description}
                    maxLength={100}
                    onChange={(e) => set({ adjustment_description: e.target.value })}
                  />
                  <input
                    aria-label="Adjustment"
                    inputMode="decimal"
                    className={`${INPUT} !w-[110px] text-right`}
                    value={b.adjustment}
                    onChange={(e) => set({ adjustment: e.target.value })}
                  />
                </dt>
                <dd>{figure(Number(b.adjustment.replace(/,/g, "")) || 0) || "0.00"}</dd>
              </div>
              <div className="border-t border-[#dddce8] pt-3.5 text-base">
                <Sum label={`Total ( ${sym} )`} value={figure(s.total)} strong />
              </div>
            </dl>
          </div>
        </fieldset>
      </div>
      <footer className="flex shrink-0 flex-wrap items-center gap-2.5 border-t border-[#ebeaf2] bg-white px-5 py-3 shadow-[0_-4px_10px_rgba(33,38,60,0.06)]">
        <button
          type="button"
          onClick={() => void save()}
          disabled={saving || problem?.code === "conflict"}
          className="h-8 rounded bg-[#408dfb] px-3 text-[13px] text-white hover:bg-[#2f7ae5] disabled:opacity-60"
        >
          {saving ? "Saving…" : id === null ? "Save as Draft" : "Save"}
        </button>
        <button
          type="button"
          onClick={onClose}
          disabled={saving}
          className="h-8 rounded border border-[#d7d5e2] bg-[#f5f5f5] px-3 text-[13px] hover:bg-[#ebebeb] disabled:opacity-60"
        >
          Cancel
        </button>
        <span className="ml-auto text-xs text-[#6c718a]">
          Saved in Zoho Books as a draft. Submit it for approval there.
        </span>
      </footer>
    </>
  );
}

function Row({
  label,
  required,
  children,
}: {
  label: string;
  required?: boolean;
  children: ReactNode;
}) {
  return (
    <div className="grid gap-1.5 md:grid-cols-[170px_minmax(0,1fr)] md:gap-4">
      <span className={`pt-2 text-[13px] ${required ? "text-[#d92c2c]" : "text-[#21263c]"}`}>
        {label}
        {required ? "*" : ""}
      </span>
      <div className="min-w-0">{children}</div>
    </div>
  );
}

function Sum({
  label,
  note,
  value,
  strong,
}: {
  label: string;
  note?: string;
  value: string;
  strong?: boolean;
}) {
  return (
    <div className={`flex justify-between gap-4 ${strong ? "font-semibold" : ""}`}>
      <dt>
        {label}
        {note ? <span className="block text-[11px] font-normal text-[#6c718a]">{note}</span> : null}
      </dt>
      <dd className="whitespace-nowrap">{value}</dd>
    </div>
  );
}

function LineRow({
  n,
  l,
  o,
  onChange,
  onRemove,
}: {
  n: number;
  l: Line;
  o: FormOptions;
  onChange: (p: Partial<Line>) => void;
  onRemove: () => void;
}) {
  const cell = "border-l border-[#ebeaf2] p-1.5 align-top";
  const bare = `${INPUT} border-transparent`;
  const names = (kind: string) => `${kind}, line ${n}`;
  return (
    <>
      <tr className="border-t border-[#ebeaf2]">
        <td className="p-1.5 align-top">
          <ItemCell n={n} l={l} onChange={onChange} />
        </td>
        <td className={cell}>
          <Choice
            bare
            label={names("Account")}
            placeholder="Select an account"
            value={l.account_id === null ? null : String(l.account_id)}
            options={o.accounts.map((a) => ({
              id: String(a.id),
              name: a.code ? `[ ${a.code} ] ${a.name}` : a.name,
              group: (a.type ?? "").replace(/_/g, " "),
            }))}
            onPick={(v) => onChange({ account_id: v === null ? null : Number(v) })}
          />
        </td>
        <td className={cell}>
          <input
            aria-label={names("Quantity")}
            inputMode="decimal"
            className={`${bare} text-right`}
            value={l.quantity}
            onFocus={(e) => e.target.select()}
            onChange={(e) => onChange({ quantity: e.target.value })}
          />
          {l.unit ? <p className="px-2 text-right text-[11px] text-[#6c718a]">{l.unit}</p> : null}
        </td>
        <td className={cell}>
          <input
            aria-label={names("Rate")}
            inputMode="decimal"
            className={`${bare} text-right`}
            value={l.rate}
            onFocus={(e) => e.target.select()}
            onChange={(e) => onChange({ rate: e.target.value })}
          />
        </td>
        <td className={cell}>
          <Choice
            bare
            clearable
            label={names("Tax")}
            placeholder="Select a Tax"
            value={l.tax_id === null ? null : String(l.tax_id)}
            options={o.taxes.map((t) => ({
              id: String(t.id),
              name: `${t.name} [${Number(t.percentage)}%]`,
            }))}
            onPick={(v) => onChange({ tax_id: v === null ? null : Number(v) })}
          />
        </td>
        <td className={cell}>
          <Choice
            bare
            clearable
            label={names("TDS")}
            placeholder="Select a Tax"
            value={l.tds_tax_id}
            options={o.tds_taxes.map((t) => ({
              id: t.id,
              name: `${t.name}${t.percentage === null ? "" : ` [${Number(t.percentage)}%]`}`,
            }))}
            onPick={(v) => onChange({ tds_tax_id: v })}
          />
        </td>
        <td className={`${cell} pr-3 pt-3.5 text-right font-medium`}>{figure(lineAmount(l))}</td>
        <td className="pt-3.5 align-top">
          <button type="button" aria-label={`Remove line ${n}`} onClick={onRemove}>
            <CircleX className="h-4 w-4 text-[#e54643]" />
          </button>
        </td>
      </tr>
      {o.tags.length ? (
        <tr>
          <td colSpan={8} className="bg-[#fbfbfd] px-3 py-1.5">
            <div className="flex flex-wrap items-center gap-x-5 gap-y-1.5 text-xs">
              {o.tags.map((t) => (
                <span key={t.id} className="flex items-center gap-2">
                  <span className={t.required && !isBlank(l) ? "text-[#d92c2c]" : "text-[#4c526c]"}>
                    {t.name}
                    {t.required ? "*" : ""}
                  </span>
                  <Choice
                    clearable={!t.required}
                    label={names(t.name)}
                    placeholder="Select"
                    value={l.tags[t.id] ?? null}
                    options={t.options}
                    onPick={(v) => {
                      const tags = { ...l.tags };
                      if (v === null) delete tags[t.id];
                      else tags[t.id] = v;
                      onChange({ tags });
                    }}
                    className="!w-[190px]"
                  />
                </span>
              ))}
            </div>
          </td>
        </tr>
      ) : null}
    </>
  );
}

function ItemCell({
  n,
  l,
  onChange,
}: {
  n: number;
  l: Line;
  onChange: (p: Partial<Line>) => void;
}) {
  const [open, setOpen] = useState(false);
  const found = useLookup<ItemPick>("items", l.description, open && l.item_id === null);
  const text = (placeholder: string) => (
    <textarea
      aria-label={`${l.item_id === null ? "Item Details" : "Description"}, line ${n}`}
      rows={l.item_id === null ? 1 : 2}
      className={`${BOX} min-h-[34px] resize-y border-transparent py-1.5`}
      placeholder={placeholder}
      maxLength={2000}
      value={l.description}
      onFocus={() => setOpen(true)}
      onBlur={() => setOpen(false)}
      onChange={(e) => onChange({ description: e.target.value })}
    />
  );
  if (l.item_id !== null)
    return (
      <>
        <p className="flex items-start justify-between gap-2 px-2.5 pt-1.5 font-medium">
          {l.item_name || "Item"}
          <button
            type="button"
            aria-label={`Clear item, line ${n}`}
            onClick={() => onChange({ item_id: null, item_name: "", unit: "" })}
          >
            <X className="mt-0.5 h-3.5 w-3.5 text-[#6c718a]" />
          </button>
        </p>
        {text("Add a description to your item")}
      </>
    );
  return (
    <Popover open={open && found.length > 0}>
      <PopoverAnchor asChild>
        <div>{text("Type or click to select an item.")}</div>
      </PopoverAnchor>
      <PopoverContent
        align="start"
        className="max-h-[260px] w-[340px] overflow-y-auto bg-white p-1"
        style={ZOHO_FONT}
        onOpenAutoFocus={(e) => e.preventDefault()}
        onMouseDown={(e) => e.preventDefault()} // the text box keeps the focus
      >
        {found.map((i) => (
          <button
            key={i.id}
            type="button"
            className="block w-full rounded px-2.5 py-1.5 text-left text-[13px] hover:bg-[#408dfb] hover:text-white"
            onClick={() => {
              setOpen(false);
              onChange({
                item_id: i.id,
                item_name: i.name,
                unit: i.unit ?? "",
                description: i.description,
                ...(i.rate === null ? {} : { rate: figure(i.rate) }),
                ...(i.account_id === null ? {} : { account_id: i.account_id }),
                ...(i.tax_id === null ? {} : { tax_id: i.tax_id }),
              });
            }}
          >
            {i.name}
            <span className="block text-[11px] opacity-70">
              {[i.sku ? `SKU: ${i.sku}` : "", i.rate ? `Rate: ₱${figure(i.rate)}` : ""]
                .filter(Boolean)
                .join("   ")}
            </span>
          </button>
        ))}
      </PopoverContent>
    </Popover>
  );
}

/** Vendors or items by part of the name, a moment after typing stops. From the Finance Hub's copy. */
function useLookup<T>(kind: "vendors" | "items", q: string, on: boolean): T[] {
  const [term, setTerm] = useState(q);
  useEffect(() => {
    const t = setTimeout(() => setTerm(q.trim().slice(0, 80)), 250);
    return () => clearTimeout(t);
  }, [q]);
  const r = useQuery({
    queryKey: ["purchases", "lookup", kind, term],
    queryFn: () => read<{ items: T[] }>({ view: "lookup", kind, q: term }),
    enabled: on,
    staleTime: 60_000,
  });
  return r.data?.items ?? [];
}

const DROP_ITEM =
  "block w-full rounded px-2.5 py-1.5 text-left text-[13px] hover:bg-[#408dfb] hover:text-white focus:bg-[#408dfb] focus:text-white focus:outline-none";

function DropButton({
  label,
  text,
  placeholder,
  bare,
  className = "",
}: {
  label: string;
  text: string;
  placeholder: string;
  bare?: boolean;
  className?: string;
}) {
  return (
    <PopoverTrigger
      aria-label={text ? `${label}: ${text}` : label}
      title={text}
      className={`${INPUT} ${bare ? "border-transparent" : ""} flex items-center justify-between gap-1.5 text-left ${className}`}
    >
      <span className={`truncate ${text ? "" : "text-[#8b90a5]"}`}>{text || placeholder}</span>
      <ChevronDown className="h-3.5 w-3.5 shrink-0 text-[#6c718a]" />
    </PopoverTrigger>
  );
}

function SearchBox({ q, onQ }: { q: string; onQ: (v: string) => void }) {
  return (
    <div className="mb-1 flex h-8 items-center gap-2 rounded-md border border-[#408dfb] px-2">
      <Search className="h-3.5 w-3.5 shrink-0 text-[#6c718a]" />
      <input
        autoFocus
        aria-label="Search"
        placeholder="Search"
        value={q}
        maxLength={80}
        onChange={(e) => onQ(e.target.value)}
        className="w-full bg-transparent text-[13px] outline-none"
      />
    </div>
  );
}

/** Zoho's dropdown with a search box, over a list that is already here. */
function Choice({
  label,
  value,
  options,
  onPick,
  placeholder = "Select",
  bare,
  clearable,
  className,
}: {
  label: string;
  value: string | null;
  options: { id: string; name: string; group?: string }[];
  onPick: (id: string | null) => void;
  placeholder?: string;
  bare?: boolean;
  clearable?: boolean;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const listId = useId();
  const picked = options.find((x) => x.id === value);
  const shown = options.filter((x) => x.name.toLowerCase().includes(q.trim().toLowerCase()));
  const pick = (v: string | null) => {
    onPick(v);
    setOpen(false);
  };
  // Zoho groups the accounts by type.
  const groups = [...new Set(shown.map((x) => x.group ?? ""))].sort();
  return (
    <Popover
      open={open}
      onOpenChange={(v) => {
        setOpen(v);
        setQ("");
      }}
    >
      <DropButton
        label={label}
        text={picked?.name ?? (value ? "Kept from Zoho Books" : "")}
        placeholder={placeholder}
        {...(bare ? { bare } : {})}
        {...(className ? { className } : {})}
      />
      <PopoverContent align="start" className="w-[300px] bg-white p-1.5" style={ZOHO_FONT}>
        {options.length > 6 ? <SearchBox q={q} onQ={setQ} /> : null}
        <div id={listId} className="max-h-[260px] overflow-y-auto">
          {clearable && value ? (
            <button type="button" className={DROP_ITEM} onClick={() => pick(null)}>
              None
            </button>
          ) : null}
          {groups.map((g) => (
            <div key={g}>
              {g ? <p className="px-2 pb-1 pt-2 text-[13px] font-semibold capitalize">{g}</p> : null}
              {shown
                .filter((x) => (x.group ?? "") === g)
                .map((x) => (
                  <button
                    key={x.id}
                    type="button"
                    aria-current={x.id === value}
                    className={`${DROP_ITEM} ${x.id === value ? "bg-[#f0f0fb]" : ""}`}
                    onClick={() => pick(x.id)}
                  >
                    {x.name}
                  </button>
                ))}
            </div>
          ))}
          {shown.length ? null : (
            <p className="px-2.5 py-3 text-xs text-[#6c718a]">NO RESULTS FOUND</p>
          )}
        </div>
      </PopoverContent>
    </Popover>
  );
}

/** The same dropdown over a long list that is searched on the server. */
function Lookup<T extends { id: number }>({
  kind,
  label,
  value,
  placeholder,
  onPick,
  render,
  className,
}: {
  kind: "vendors" | "items";
  label: string;
  value: string;
  placeholder: string;
  onPick: (x: T) => void;
  render: (x: T) => ReactNode;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const found = useLookup<T>(kind, q, open);
  return (
    <Popover
      open={open}
      onOpenChange={(v) => {
        setOpen(v);
        setQ("");
      }}
    >
      <DropButton
        label={label}
        text={value}
        placeholder={placeholder}
        {...(className ? { className } : {})}
      />
      <PopoverContent align="start" className="w-[420px] bg-white p-1.5" style={ZOHO_FONT}>
        <SearchBox q={q} onQ={setQ} />
        <div className="max-h-[260px] overflow-y-auto">
          {found.map((x) => (
            <button
              key={x.id}
              type="button"
              className={DROP_ITEM}
              onClick={() => {
                onPick(x);
                setOpen(false);
              }}
            >
              {render(x)}
            </button>
          ))}
          {found.length ? null : (
            <p className="px-2.5 py-3 text-xs text-[#6c718a]">NO RESULTS FOUND</p>
          )}
        </div>
      </PopoverContent>
    </Popover>
  );
}
