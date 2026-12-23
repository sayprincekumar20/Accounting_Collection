import { Assistant } from "@/components/assistant/Assistant";
import { AssistantBoundary } from "@/components/assistant/AssistantBoundary";
import { Link, useRouterState } from "@tanstack/react-router";
import { useMe } from "@/lib/use-me";
import { activeTab, groupFor, menuFor } from "@/lib/nav-groups";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";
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
  PanelLeftClose,
  PanelLeftOpen,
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

const narrowBase =
  "flex flex-col items-center gap-1 rounded-lg px-1 py-2 text-center text-[10px] font-medium leading-tight text-ink-muted transition-colors hover:bg-ink-hover hover:text-ink-foreground";

const subLink = (on: boolean) =>
  `block rounded-md px-3 py-1.5 text-[13px] ${on ? "bg-primary font-medium text-primary-foreground" : "text-ink-foreground/80 hover:bg-white/5 hover:text-ink-foreground"}`;

const NARROW_KEY = "finance-hub:menu-narrow";

/** The side menu can shrink to icons (Zoho Books' collapse button); the choice is kept in this browser. */
function useNarrowMenu(): [boolean, () => void] {
  const [narrow, setNarrow] = useState(false);
  useEffect(() => {
    try {
      setNarrow(window.localStorage.getItem(NARROW_KEY) === "1");
    } catch {
      // storage blocked: the menu just starts wide
    }
  }, []);
  const toggle = () =>
    setNarrow((n) => {
      try {
        window.localStorage.setItem(NARROW_KEY, n ? "0" : "1");
      } catch {
        // ignore
      }
      return !n;
    });
  return [narrow, toggle];
}

const linkBase =
  "flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium text-ink-muted transition-colors hover:bg-ink-hover hover:text-ink-foreground";

export function AppShell({
  title,
  subtitle,
  actions,
  children,
  fill = false,
  assistantInHeader = false,
  topBar,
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
  /** Purchases: Zoho Books' slim dark bar (with the search) in place of the big title, for pages that fill the screen. */
  topBar?: ReactNode;
}) {
  const headerAssistant = fill || assistantInHeader;
  // Which team is signed in decides the menu (the server enforces the same rules).
  const me = useMe();
  const menu = menuFor(me.data?.team);
  const [narrow, toggleNarrow] = useNarrowMenu();
  const [openSub, setOpenSub] = useState<Record<string, boolean>>({});
  const loc = useRouterState({ select: (st) => st.location });
  const group = groupFor(loc.pathname);
  const tab = group
    ? activeTab(group, loc.pathname, loc.search as Record<string, unknown>)
    : undefined;
  return (
    <div className={`flex bg-background ${fill ? "h-dvh overflow-hidden" : "min-h-screen"}`}>
      <aside
        className={`sticky top-0 hidden h-screen shrink-0 flex-col bg-ink py-5 transition-[width] duration-150 lg:flex ${narrow ? "w-[76px] px-2" : "w-64 px-4"}`}
      >
        <Link
          to="/"
          className={`mb-8 flex items-center gap-3 ${narrow ? "justify-center" : "px-2"}`}
          title="Rare Global Food Finance Hub"
        >
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-primary text-sm font-bold text-primary-foreground">
            R
          </span>
          {narrow ? null : (
            <span className="leading-tight">
              <span className="block text-sm font-bold tracking-wide text-ink-foreground">
                RARE GLOBAL FOOD
              </span>
              <span className="block text-[11px] uppercase tracking-[0.14em] text-ink-muted">
                Finance Hub
              </span>
            </span>
          )}
        </Link>

        <nav className="space-y-1">
          {menu.groups.map((g) => {
            const here = group?.id === g.id;
            if (narrow) {
              // Shrunk menu, as in Zoho Books: an icon with a short label under it; a group with pages opens them
              // in a small panel on hover.
              return (
                <div key={g.id} className="group/nav relative">
                  <Link
                    to={g.to as "/"}
                    className={`${narrowBase} ${here ? "bg-primary text-primary-foreground hover:bg-primary" : ""}`}
                  >
                    {GROUP_ICON[g.id]}
                    <span className="w-full truncate">{g.label}</span>
                  </Link>
                  {g.sub ? (
                    <div className="invisible absolute left-full top-0 z-30 pl-2 opacity-0 transition-opacity group-hover/nav:visible group-hover/nav:opacity-100">
                      <div className="w-52 rounded-lg bg-ink p-2 shadow-xl ring-1 ring-white/10">
                        <p className="px-3 pb-1 pt-1 text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                          {g.label}
                        </p>
                        {g.sub.map((t) => (
                          <Link
                            key={t.to}
                            to={t.to as "/"}
                            className={subLink(loc.pathname === t.to)}
                          >
                            {t.label}
                          </Link>
                        ))}
                      </div>
                    </div>
                  ) : null}
                </div>
              );
            }
            // The arrow opens or closes the group's pages without leaving the page, as in Zoho Books; by default the
            // group is open while one of its pages is showing.
            const open = g.sub ? (openSub[g.id] ?? here) : false;
            return (
              <div key={g.id}>
                <div className="relative">
                  <Link
                    to={g.to as "/"}
                    className={`${linkBase} ${g.sub ? "pr-10" : ""} ${here ? (g.sub ? "bg-white/10 text-ink-foreground" : "bg-primary text-primary-foreground hover:bg-primary") : ""}`}
                  >
                    {GROUP_ICON[g.id]}
                    {g.label}
                    {g.id === "todo" ? <OpenEscalationsBadge /> : null}
                  </Link>
                  {g.sub ? (
                    <button
                      type="button"
                      onClick={() => setOpenSub((o) => ({ ...o, [g.id]: !open }))}
                      aria-expanded={open}
                      aria-label={`${open ? "Hide" : "Show"} ${g.label} pages`}
                      title={`${open ? "Hide" : "Show"} ${g.label} pages`}
                      className="absolute right-1.5 top-1/2 flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-md text-ink-muted hover:bg-white/10 hover:text-ink-foreground"
                    >
                      <ChevronDown
                        className={`h-3.5 w-3.5 transition-transform ${open ? "" : "-rotate-90"}`}
                      />
                    </button>
                  ) : null}
                </div>
                {g.sub && open ? (
                  // Nested pages, as in Zoho Books' side menu (Purchases > Vendors, Expenses, ...).
                  <div className="mt-1 space-y-0.5 pl-7">
                    {g.sub.map((t) => (
                      <Link key={t.to} to={t.to as "/"} className={subLink(loc.pathname === t.to)}>
                        {t.label}
                      </Link>
                    ))}
                  </div>
                ) : null}
              </div>
            );
          })}
          {menu.verification ? (
            <Link
              to="/verification"
              className={narrow ? narrowBase : linkBase}
              activeProps={{ className: "bg-primary text-primary-foreground hover:bg-primary" }}
              title="Document verification"
            >
              <FileCheck2 className="h-4 w-4" />
              {narrow ? (
                <span className="w-full truncate">Documents</span>
              ) : (
                "Document verification"
              )}
            </Link>
          ) : null}
        </nav>

        {narrow ? (
          <div className="mt-auto" />
        ) : (
          <>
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
            {me.data?.name ? (
              <p className="mt-3 truncate px-3 text-center text-xs text-ink-muted">
                Signed in as {me.data.name}
              </p>
            ) : null}
            <a
              href="/api/auth/logout"
              className="mt-3 block rounded-lg px-3 py-2 text-center text-xs font-semibold text-ink-foreground/80 hover:bg-white/5 hover:text-ink-foreground"
            >
              Sign out
            </a>
          </>
        )}
        <button
          type="button"
          onClick={toggleNarrow}
          className={`mt-2 flex items-center rounded-lg p-2 text-ink-muted hover:bg-white/5 hover:text-ink-foreground ${narrow ? "justify-center" : "justify-end"}`}
          title={narrow ? "Expand menu" : "Collapse menu"}
          aria-label={narrow ? "Expand menu" : "Collapse menu"}
        >
          {narrow ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
        </button>
      </aside>

      <div className={`flex min-w-0 flex-1 flex-col ${fill ? "min-h-0" : ""}`}>
        <header
          className={
            fill
              ? topBar
                ? "z-10 shrink-0 bg-background print:hidden"
                : "z-10 shrink-0 border-b border-border bg-background px-4 py-2.5 md:px-6"
              : assistantInHeader
                ? // no backdrop blur here: it would trap the assistant's floating panel inside the header
                  "sticky top-0 z-10 border-b border-border bg-background px-5 py-4 md:px-8"
                : "sticky top-0 z-10 border-b border-border bg-background/85 px-5 py-4 backdrop-blur md:px-8"
          }
        >
          {topBar ? (
            <div className="flex h-12 items-center justify-between gap-3 bg-[#21263c] px-4">
              <h1 className="sr-only">{title}</h1>
              {topBar}
              {me.data?.team === "purchases" ? null : ( // this login cannot use the assistant
                <AssistantBoundary>
                  <Assistant inHeader />
                </AssistantBoundary>
              )}
            </div>
          ) : (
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
          )}
          <nav
            className={`flex gap-1 overflow-x-auto pr-8 [mask-image:linear-gradient(to_right,black_85%,transparent)] [scrollbar-width:none] lg:hidden ${topBar ? "px-3 py-1.5" : fill ? "mt-2" : "mt-3"}`}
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
              className={`flex gap-1.5 overflow-x-auto [scrollbar-width:none] lg:hidden ${topBar ? "px-3 py-1.5" : fill ? "mt-2" : "mt-3"}`}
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
