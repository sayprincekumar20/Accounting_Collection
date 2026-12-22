import { Assistant } from "@/components/assistant/Assistant";
import { AssistantBoundary } from "@/components/assistant/AssistantBoundary";
import { Link, useRouterState } from "@tanstack/react-router";
import { activeTab, groupFor, menuFor } from "@/lib/nav-groups";
import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import {
  LayoutDashboard,
  Users,
  ListChecks,
  Phone,
  Mail,
  MessageCircle,
  Smartphone,
  ClipboardCheck,
  CalendarClock,
  ChevronDown,
  FileCheck2,
  ShieldCheck,
  ShoppingBag,
  ShoppingCart,
} from "lucide-react";

const GROUP_ICON: Record<string, ReactNode> = {
  home: <LayoutDashboard className="h-4 w-4" />,
  clients: <Users className="h-4 w-4" />,
  reminders: <ShieldCheck className="h-4 w-4" />,
  todo: <ClipboardCheck className="h-4 w-4" />,
  sales: <ShoppingCart className="h-4 w-4" />,
  purchases: <ShoppingBag className="h-4 w-4" />,
};

const linkBase =
  "flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium text-ink-muted transition-colors hover:bg-ink-hover hover:text-ink-foreground";

export function AppShell({
  title,
  subtitle,
  actions,
  children,
  fill = false,
  assistantInHeader = false,
}: {
  title: string;
  subtitle?: string;
  actions?: ReactNode;
  children: ReactNode;
  /** The page fills the screen and scrolls inside its own panes (the Messages inbox): no page scrollbar, and the AI
   * assistant opens from the header so it covers nothing. */
  fill?: boolean;
  /** The AI assistant opens from the header, so its button never covers a row action or a Send button. */
  assistantInHeader?: boolean;
}) {
  const headerAssistant = fill || assistantInHeader;
  // Which team is signed in decides the menu (the server enforces the same rules).
  const me = useQuery({
    queryKey: ["auth-me"],
    queryFn: async () => {
      const r = await fetch("/api/auth/me");
      return r.ok ? ((await r.json()) as { team?: "admin" | "ar" | "sales" }) : {};
    },
    staleTime: 300000,
  });
  const menu = menuFor(me.data?.team);
  const loc = useRouterState({ select: (st) => st.location });
  const group = groupFor(loc.pathname);
  const tab = group
    ? activeTab(group, loc.pathname, loc.search as Record<string, unknown>)
    : undefined;
  return (
    <div className={`flex bg-background ${fill ? "h-dvh overflow-hidden" : "min-h-screen"}`}>
      <aside className="sticky top-0 hidden h-screen w-64 shrink-0 flex-col bg-ink px-4 py-5 lg:flex">
        <Link to="/" className="mb-8 flex items-center gap-3 px-2">
          <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-primary text-sm font-bold text-primary-foreground">
            R
          </span>
          <span className="leading-tight">
            <span className="block text-sm font-bold tracking-wide text-ink-foreground">
              RARE GLOBAL FOOD
            </span>
            <span className="block text-[11px] uppercase tracking-[0.14em] text-ink-muted">
              Finance Hub
            </span>
          </span>
        </Link>

        <nav className="space-y-1">
          {menu.groups.map((g) => (
            <div key={g.id}>
              <Link
                to={g.to as "/"}
                className={`${linkBase} ${group?.id === g.id ? (g.sub ? "bg-white/10 text-ink-foreground" : "bg-primary text-primary-foreground hover:bg-primary") : ""}`}
              >
                {GROUP_ICON[g.id]}
                {g.label}
                {g.sub ? (
                  <ChevronDown
                    className={`ml-auto h-3.5 w-3.5 transition-transform ${group?.id === g.id ? "" : "-rotate-90"}`}
                  />
                ) : null}
                {g.id === "todo" ? <OpenEscalationsBadge /> : null}
              </Link>
              {g.sub && group?.id === g.id ? (
                // Nested pages, as in Zoho Books' side menu (Purchases > Vendors, Expenses, ...).
                <div className="mt-1 space-y-0.5 pl-7">
                  {g.sub.map((t) => (
                    <Link
                      key={t.to}
                      to={t.to as "/"}
                      className={`block rounded-md px-3 py-1.5 text-[13px] ${loc.pathname === t.to ? "bg-primary font-medium text-primary-foreground" : "text-ink-foreground/80 hover:bg-white/5 hover:text-ink-foreground"}`}
                    >
                      {t.label}
                    </Link>
                  ))}
                </div>
              ) : null}
            </div>
          ))}
          {menu.verification ? (
            <Link
              to="/verification"
              className={linkBase}
              activeProps={{ className: "bg-primary text-primary-foreground hover:bg-primary" }}
            >
              <FileCheck2 className="h-4 w-4" />
              Document verification
            </Link>
          ) : null}
        </nav>

        <div className="mt-auto rounded-lg bg-ink-hover p-3">
          <p className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
            Automation
          </p>
          <p className="mt-1 text-xs text-ink-foreground">Reminder engine connected</p>
          <div className="mt-2 flex items-center gap-1.5 text-[11px] font-semibold text-success">
            <span className="h-1.5 w-1.5 rounded-full bg-success" />
            Live
          </div>
        </div>
        <a
          href="/api/auth/logout"
          className="mt-3 block rounded-lg px-3 py-2 text-center text-xs font-semibold text-ink-foreground/80 hover:bg-white/5 hover:text-ink-foreground"
        >
          Sign out
        </a>
      </aside>

      <div className={`flex min-w-0 flex-1 flex-col ${fill ? "min-h-0" : ""}`}>
        <header
          className={
            fill
              ? "z-10 shrink-0 border-b border-border bg-background px-4 py-2.5 md:px-6"
              : assistantInHeader
                ? // no backdrop blur here: it would trap the assistant's floating panel inside the header
                  "sticky top-0 z-10 border-b border-border bg-background px-5 py-4 md:px-8"
                : "sticky top-0 z-10 border-b border-border bg-background/85 px-5 py-4 backdrop-blur md:px-8"
          }
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h1 className="text-xl font-bold md:text-2xl">{title}</h1>
              {subtitle ? (
                <p
                  className={`mt-0.5 text-sm text-muted-foreground ${fill ? "hidden md:block" : ""}`}
                >
                  {subtitle}
                </p>
              ) : null}
            </div>
            <div
              className={`flex items-center gap-3 ${fill ? "w-full min-w-0 justify-end md:w-auto" : ""}`}
            >
              <div
                className={`items-center gap-1.5 rounded-full border border-success/30 bg-success/10 px-2.5 py-1 text-xs font-semibold text-success ${fill ? "hidden shrink-0 sm:flex" : "flex"}`}
              >
                <span className="h-1.5 w-1.5 rounded-full bg-success" />
                Live
              </div>
              {actions}
              {headerAssistant ? (
                <AssistantBoundary>
                  <Assistant inHeader />
                </AssistantBoundary>
              ) : null}
            </div>
          </div>
          <nav
            className={`flex gap-1 overflow-x-auto pr-8 [mask-image:linear-gradient(to_right,black_85%,transparent)] [scrollbar-width:none] lg:hidden ${fill ? "mt-2" : "mt-3"}`}
          >
            {menu.groups.map((g) => (
              <Link
                key={g.id}
                to={g.to as "/"}
                className={`whitespace-nowrap rounded-md px-3 py-1.5 text-xs font-medium ${group?.id === g.id ? "bg-secondary text-secondary-foreground" : "text-muted-foreground"}`}
              >
                {g.label}
              </Link>
            ))}
            {menu.verification ? (
              <Link
                to="/verification"
                className="whitespace-nowrap rounded-md px-3 py-1.5 text-xs font-medium text-muted-foreground"
                activeProps={{ className: "bg-secondary text-secondary-foreground" }}
              >
                Document verification
              </Link>
            ) : null}
          </nav>
          {group?.sub ? (
            <nav
              className={`flex gap-1.5 overflow-x-auto [scrollbar-width:none] lg:hidden ${fill ? "mt-2" : "mt-3"}`}
              aria-label={group.label}
            >
              {group.sub.map((t) => (
                <Link
                  key={t.to}
                  to={t.to as "/"}
                  className={`shrink-0 whitespace-nowrap rounded-full px-3 py-1.5 text-[13px] font-semibold ${loc.pathname === t.to ? "bg-primary text-primary-foreground" : "border border-border hover:bg-muted"}`}
                >
                  {t.label}
                </Link>
              ))}
            </nav>
          ) : null}
          {group && group.tabs.length > 1 ? (
            <nav
              className={`flex gap-1.5 overflow-x-auto [scrollbar-width:none] ${fill ? "mt-2" : "mt-3"}`}
              role="tablist"
              aria-label={group.label}
            >
              {group.tabs.map((t) => (
                <Link
                  key={t.label}
                  to={t.to as "/"}
                  search={(t.search ?? {}) as never}
                  role="tab"
                  aria-selected={tab === t}
                  className={`shrink-0 whitespace-nowrap rounded-full px-3 py-1.5 text-[13px] font-semibold ${tab === t ? "bg-primary text-primary-foreground" : "border border-border hover:bg-muted"}`}
                >
                  {t.label}
                </Link>
              ))}
            </nav>
          ) : null}
        </header>
        {fill ? (
          <main className="flex min-h-0 flex-1 flex-col">{children}</main>
        ) : (
          <>
            <main className="flex-1 px-5 pb-24 pt-6 md:px-8">{children}</main>
            {headerAssistant ? null : (
              <AssistantBoundary>
                <Assistant />
              </AssistantBoundary>
            )}
          </>
        )}
      </div>
    </div>
  );
}

/** Number of open / in-progress client escalations (same data as the Escalations page). */
function OpenEscalationsBadge() {
  const { data } = useQuery({
    queryKey: ["worklist"],
    queryFn: async () => {
      const r = await fetch("/api/worklist");
      if (!r.ok) throw new Error("Fetch failed");
      return ((await r.json()).items ?? []) as { status?: string }[];
    },
    refetchInterval: 300000,
    refetchOnWindowFocus: true,
  });
  const open = (data ?? []).filter((e) => (e.status || "OPEN") !== "DONE").length;
  if (!open) return null;
  return (
    <span
      className="ml-auto rounded-full bg-destructive px-2 py-0.5 text-[10px] font-bold text-destructive-foreground"
      aria-label={`${open} open escalations`}
    >
      {open}
    </span>
  );
}
