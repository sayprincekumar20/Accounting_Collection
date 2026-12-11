import { dayLabel } from "@/lib/chat-scroll";
import { ArrowDown } from "lucide-react";

/** Floating 'Latest' button shown while the user reads older messages. Place inside a `relative` wrapper. */
export function LatestButton({ visible, onClick }: { visible: boolean; onClick: () => void }) {
  if (!visible) return null;
  return (
    <button
      type="button"
      onClick={onClick}
      className="absolute bottom-3 left-1/2 z-10 inline-flex -translate-x-1/2 items-center gap-1 rounded-full border border-border bg-card px-3 py-1.5 text-xs font-semibold shadow-lg hover:bg-muted"
    >
      <ArrowDown className="h-3.5 w-3.5" /> Latest
    </button>
  );
}

/** Centred day separator between messages. */
export function DaySeparator({ at }: { at: number }) {
  return (
    <div className="my-2 flex items-center justify-center" role="separator">
      <span className="rounded-full bg-muted px-3 py-0.5 text-[11px] font-semibold text-muted-foreground shadow-sm">
        {dayLabel(at)}
      </span>
    </div>
  );
}
