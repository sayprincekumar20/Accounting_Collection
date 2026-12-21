import { StatCard } from "@/components/collections/Bits";
import { peso } from "@/lib/collections";
import { sectionBreakdown, type SectionClient } from "@/lib/approval-sections";

// A Collection Approvals card whose clients and amount include all three sections; hovering it (or moving the
// keyboard focus onto it) shows how many clients and how much each section holds. Clicking still filters.
export function SectionsCard({
  label,
  list,
  tone,
  onClick,
  active,
}: {
  label: string;
  list: SectionClient[];
  tone?: "default" | "primary";
  onClick: () => void;
  active: boolean;
}) {
  const sections = sectionBreakdown(list);
  const total = sections.reduce((t, s) => t + s.amount, 0);
  return (
    <div className="group relative">
      <StatCard
        label={label}
        value={String(list.length)}
        hint={`${peso(total)} outstanding`}
        info="section"
        tone={tone}
        onClick={onClick}
        active={active}
      />
      <div
        role="group"
        aria-label={`${label} by section`}
        className="absolute left-0 top-full z-30 mt-2 hidden w-80 rounded-xl border border-border bg-card p-3 text-sm text-foreground shadow-lg group-focus-within:block group-hover:block"
      >
        <p className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
          By section
        </p>
        {sections.map((s) => (
          <div key={s.key} className="flex items-baseline justify-between gap-3 py-1">
            <span className="font-semibold">{s.label}</span>
            <span className="text-right tabular-nums">
              {`${s.clients} ${s.clients === 1 ? "client" : "clients"} · ${peso(s.amount)}`}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
