// The list furniture of Zoho Books' Purchases pages, measured on Rare Global Food's own Bills page (23 Dec 2026):
// view menu, more menu with Sort by, column menu, payables bar, pager. Used by all nine Purchases modules.
import { useState, type ReactNode } from "react";
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  ArrowUpRight,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  Columns3,
  Download,
  MoreHorizontal,
  RefreshCw,
  Search,
  Settings,
  SlidersHorizontal,
  WrapText,
} from "lucide-react";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useStored, ZOHO_FONT } from "@/lib/purchases-ui";
import { money, type ModuleDef, type SortChoice } from "@/lib/purchases-modules";

const ITEM =
  "cursor-pointer gap-2 rounded px-2.5 py-2 text-[13px] text-[#4c526c] focus:bg-[#408dfb] focus:text-white data-[state=open]:bg-[#408dfb] data-[state=open]:text-white";
const ICON_BTN =
  "flex h-8 items-center justify-center rounded border border-[#d7d5e2] bg-[#f5f5f5] px-2 text-[#21263c] hover:bg-[#ebebeb]";

export function ViewPicker({
  title,
  views,
  value,
  onPick,
  small = false,
}: {
  title: string;
  views: { id: string; label: string }[];
  value: string;
  onPick: (id: string) => void;
  small?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const shown = views.filter((v) => v.label.toLowerCase().includes(q.trim().toLowerCase()));
  return (
    <Popover
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        setQ("");
      }}
    >
      <PopoverTrigger
        className={`flex min-w-0 items-center gap-1.5 rounded-md px-2.5 py-1 font-semibold text-[#212529] hover:bg-[#f1f1fa] data-[state=open]:bg-[#f1f1fa] ${small ? "text-[15px]" : "text-lg"}`}
      >
        <span className="truncate">{title}</span>
        {open ? (
          <ChevronUp className="h-4 w-4 shrink-0 text-[#1c5bd9]" />
        ) : (
          <ChevronDown className="h-4 w-4 shrink-0 text-[#1c5bd9]" />
        )}
      </PopoverTrigger>
      <PopoverContent
        align="start"
        sideOffset={4}
        className="w-[260px] bg-white p-1"
        style={ZOHO_FONT}
      >
        <label className="flex items-center gap-2 rounded-md border border-[#408dfb] px-3 py-1.5">
          <Search className="h-4 w-4 text-[#6c718a]" />
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            aria-label="Search views"
            className="w-full bg-transparent text-[13px] outline-none"
          />
        </label>
        <ul className="mt-1 max-h-[340px] overflow-y-auto">
          {shown.map((v) => (
            <li key={v.id}>
              <button
                type="button"
                aria-current={v.id === value}
                onClick={() => {
                  onPick(v.id);
                  setOpen(false);
                }}
                className={`flex w-full items-center justify-between rounded px-6 py-2.5 text-left text-[13px] text-[#212529] hover:bg-[#f1f1fa] ${v.id === value ? "font-semibold" : ""}`}
              >
                {v.label}
                {v.id === value ? <Check className="h-4 w-4 text-[#408dfb]" /> : null}
              </button>
            </li>
          ))}
          {shown.length === 0 ? (
            <li className="px-6 py-3 text-[13px] text-[#6c718a]">No results found</li>
          ) : null}
        </ul>
      </PopoverContent>
    </Popover>
  );
}

export function MoreMenu({
  sorts,
  sort,
  onSort,
  onExport,
  exporting,
  onRefresh,
}: {
  sorts: SortChoice[];
  sort: string;
  onSort: (sort: string) => void;
  onExport: () => void;
  exporting: boolean;
  onRefresh: () => void;
}) {
  const key = sort.replace(/^-/, "");
  return (
    <DropdownMenu>
      <DropdownMenuTrigger className={ICON_BTN} aria-label="More options">
        <MoreHorizontal className="h-4 w-4" />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="min-w-[128px] bg-white p-1" style={ZOHO_FONT}>
        <DropdownMenuSub>
          <DropdownMenuSubTrigger className={ITEM}>
            <ArrowUpDown className="h-4 w-4" /> Sort by
          </DropdownMenuSubTrigger>
          <DropdownMenuSubContent className="min-w-[200px] bg-white p-1" style={ZOHO_FONT}>
            {sorts.map((s) => {
              const on = s.key === key;
              const down = on && sort.startsWith("-");
              return (
                <DropdownMenuItem
                  key={s.key}
                  className={`${ITEM} justify-between ${on ? "bg-[#408dfb] text-white" : ""}`}
                  onSelect={() => onSort(down ? s.key : `-${s.key}`)}
                >
                  {s.label}
                  {on ? (
                    down ? (
                      <ArrowDown className="h-4 w-4" />
                    ) : (
                      <ArrowUp className="h-4 w-4" />
                    )
                  ) : null}
                </DropdownMenuItem>
              );
            })}
          </DropdownMenuSubContent>
        </DropdownMenuSub>
        <DropdownMenuItem className={ITEM} disabled={exporting} onSelect={onExport}>
          <Download className="h-4 w-4" /> {exporting ? "Exporting…" : "Export"}
        </DropdownMenuItem>
        <DropdownMenuItem className={ITEM} onSelect={onRefresh}>
          <RefreshCw className="h-4 w-4" /> Refresh List
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** The slider icon at the left of the column titles: Customize Columns and Clip Text, as in Zoho. */
export function ColumnsMenu({
  def,
  hidden,
  onHidden,
  clip,
  onClip,
}: {
  def: ModuleDef;
  hidden: string[];
  onHidden: (keys: string[]) => void;
  clip: boolean;
  onClip: (on: boolean) => void;
}) {
  const [choosing, setChoosing] = useState(false);
  return (
    <Popover onOpenChange={(o) => (o ? undefined : setChoosing(false))}>
      <PopoverTrigger aria-label="Column options" className="text-[#408dfb]">
        <SlidersHorizontal className="h-3.5 w-3.5" />
      </PopoverTrigger>
      <PopoverContent
        align="start"
        className="w-[230px] bg-white p-1 normal-case tracking-normal"
        style={ZOHO_FONT}
      >
        {choosing ? (
          <ul className="max-h-[340px] overflow-y-auto">
            {def.cols.map((c) => {
              const fixed = c.kind === "link"; // the record's own number always shows, as in Zoho
              const on = !hidden.includes(c.key);
              return (
                <li key={c.key}>
                  <label className="flex cursor-pointer items-center gap-2 rounded px-2.5 py-2 text-[13px] font-normal text-[#212529] hover:bg-[#f1f1fa]">
                    <input
                      type="checkbox"
                      checked={on}
                      disabled={fixed}
                      onChange={() =>
                        onHidden(on ? [...hidden, c.key] : hidden.filter((k) => k !== c.key))
                      }
                      className="h-3.5 w-3.5 accent-[#408dfb]"
                    />
                    {c.label}
                  </label>
                </li>
              );
            })}
          </ul>
        ) : (
          <>
            <button
              type="button"
              onClick={() => setChoosing(true)}
              className="flex w-full items-center gap-2 rounded px-2.5 py-2 text-[13px] font-normal text-[#4c526c] hover:bg-[#408dfb] hover:text-white"
            >
              <Columns3 className="h-4 w-4" /> Customize Columns
            </button>
            <button
              type="button"
              onClick={() => onClip(!clip)}
              className="flex w-full items-center gap-2 rounded px-2.5 py-2 text-[13px] font-normal text-[#4c526c] hover:bg-[#408dfb] hover:text-white"
            >
              <WrapText className="h-4 w-4" /> {clip ? "Wrap Text" : "Clip Text"}
            </button>
          </>
        )}
      </PopoverContent>
    </Popover>
  );
}

export interface BillsSummary {
  total_outstanding: string;
  due_today: string;
  due_within_30_days: string;
  overdue: string;
}

export function PayablesBar({ s }: { s: BillsSummary }) {
  const [hidden, setHidden] = useStored("finance-hub:bills-payables-hidden", false);
  const toggle = (
    <button
      type="button"
      onClick={() => setHidden(!hidden)}
      className="flex items-center gap-1 rounded px-1 py-0.5 text-[13px] text-black hover:bg-[#ebeaf2]"
    >
      {hidden ? (
        <ChevronDown className="h-3.5 w-3.5 text-[#1c5bd9]" />
      ) : (
        <ChevronUp className="h-3.5 w-3.5 text-[#1c5bd9]" />
      )}
      {hidden ? "Show Payables Summary" : "Hide"}
    </button>
  );
  if (hidden) return <div className="mx-2.5 mt-2 flex justify-end">{toggle}</div>;
  const cell = (label: string, value: string, tone = "text-black") => (
    <div className="min-w-[150px] flex-1">
      <p className="text-sm text-[#4c526c]">{label}</p>
      <p className={`mt-1.5 text-[15px] ${tone}`}>{money(value) || "PHP0.00"}</p>
    </div>
  );
  return (
    <div className="relative mx-2.5 my-2.5 flex shrink-0 flex-wrap items-center gap-x-6 gap-y-3 rounded-lg bg-[#f9f9fb] px-5 py-6">
      <div className="flex min-w-[250px] items-center gap-2.5 sm:border-r sm:border-[#e3e3ec] sm:pr-10">
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-[#f6c583]">
          <ArrowUpRight className="h-5 w-5 text-[#8a5a12]" strokeWidth={2.5} />
        </span>
        <div>
          <p className="text-sm text-[#6c718a]">Total Outstanding Payables</p>
          <p className="mt-1 text-[15px] font-semibold text-black">
            {money(s.total_outstanding) || "PHP0.00"}
          </p>
        </div>
      </div>
      {cell("Due Today", s.due_today, "text-[#e59a1a]")}
      {cell("Due Within 30 Days", s.due_within_30_days)}
      {cell("OverDue Bills", s.overdue)}
      <div className="absolute right-2 top-2">{toggle}</div>
    </div>
  );
}

const PAGE_SIZES = [25, 50, 100, 200];

export function Pager({
  page,
  size,
  total,
  onPage,
  onSize,
  compact = false,
}: {
  page: number;
  size: number;
  total: number;
  onPage: (p: number) => void;
  onSize: (n: number) => void;
  compact?: boolean;
}) {
  const from = total ? (page - 1) * size + 1 : 0;
  const to = Math.min(page * size, total);
  const arrow = (label: string, off: boolean, go: number, icon: ReactNode) => (
    <button
      type="button"
      aria-label={label}
      disabled={off}
      onClick={() => onPage(go)}
      className="px-1.5 text-[#1c5bd9] disabled:text-[#c5c7d3]"
    >
      {icon}
    </button>
  );
  return (
    <div
      className={`flex flex-wrap items-center justify-between gap-3 text-[13px] ${compact ? "px-4 py-3" : "px-5 py-6"}`}
    >
      <p className="text-[#4c526c]">
        Total Count: <span className="text-black">{total.toLocaleString()}</span>
      </p>
      <div className="flex h-9 items-stretch rounded-md border border-[#d7d5e2]">
        {compact ? null : (
          <label className="flex items-center gap-1.5 border-r border-[#d7d5e2] bg-[#f5f5fa] px-2 text-[#4c526c]">
            <Settings className="h-3.5 w-3.5" />
            <select
              aria-label="Records per page"
              value={size}
              onChange={(e) => onSize(Number(e.target.value))}
              className="cursor-pointer bg-transparent outline-none"
            >
              {PAGE_SIZES.map((n) => (
                <option key={n} value={n}>
                  {n} per page
                </option>
              ))}
            </select>
          </label>
        )}
        <div className="flex items-center px-1.5">
          {arrow("Previous page", page <= 1, page - 1, <ChevronLeft className="h-4 w-4" />)}
          <span className="px-1 text-black">
            {from} - {to}
          </span>
          {arrow("Next page", to >= total, page + 1, <ChevronRight className="h-4 w-4" />)}
        </div>
      </div>
    </div>
  );
}
