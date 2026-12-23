// The side menu: six entries, each a group of pages shown as tabs under the page title. Pure: unit-tested in
// tests/nav-groups.test.ts. Document verification stays a separate entry and is not part of any group.
import { PURCHASE_MODULES } from "./purchases-modules";

export interface NavTab {
  label: string;
  to: string;
  search?: Record<string, string>;
}
export interface NavGroup {
  id: string;
  label: string;
  /** Where the menu entry goes. */
  to: string;
  tabs: NavTab[];
  /** Pages listed under the entry in the side menu itself, nested like Zoho Books' Purchases menu. */
  sub?: NavTab[];
  /** Does this path belong to the group? */
  has: (path: string) => boolean;
}

const exact =
  (...paths: string[]) =>
  (p: string) =>
    paths.includes(p);

export const NAV_GROUPS: NavGroup[] = [
  {
    // Overview and Reports in one entry: both answer "how are we doing?" (Prince, 18 Dec).
    id: "home",
    label: "Home",
    to: "/",
    tabs: [
      { label: "Overview", to: "/" },
      { label: "Reports", to: "/reports" },
    ],
    has: exact("/", "/reports"),
  },
  {
    id: "clients",
    label: "Clients",
    to: "/clients",
    tabs: [
      { label: "Clients", to: "/clients" },
      { label: "Contacts to fix", to: "/contacts" },
    ],
    has: (p) => p === "/clients" || p.startsWith("/clients/") || p === "/contacts",
  },
  {
    id: "reminders",
    label: "Reminders",
    to: "/approvals",
    tabs: [
      { label: "Approve", to: "/approvals" },
      { label: "Queue", to: "/queue" },
      { label: "Other accounts", to: "/other-accounts" },
    ],
    has: exact("/approvals", "/queue", "/other-accounts", "/engine"),
  },
  {
    // Messages and Follow-ups in one entry: everything that needs a person (Prince, 18 Dec).
    id: "todo",
    label: "To do",
    to: "/conversations",
    tabs: [
      { label: "Inbox", to: "/conversations" },
      { label: "Email", to: "/email" },
      { label: "SMS", to: "/sms" },
      { label: "Viber", to: "/viber" },
      { label: "WhatsApp", to: "/whatsapp" },
      { label: "Calls", to: "/voice" },
      { label: "Escalations", to: "/escalations" },
      { label: "Promises", to: "/promises" },
    ],
    // /worklist and /notifications are old addresses that open Escalations (and its System notifications tab)
    has: exact(
      "/conversations",
      "/email",
      "/sms",
      "/viber",
      "/whatsapp",
      "/voice",
      "/escalations",
      "/promises",
      "/worklist",
      "/notifications",
    ),
  },
  {
    id: "sales",
    label: "Sales orders",
    to: "/sales-orders",
    tabs: [],
    has: exact("/sales-orders"),
  },
  {
    // Zoho Books' Purchases, in Zoho's own order (Prince, 21 Dec): a read-only copy for the accounts team.
    id: "purchases",
    label: "Purchases",
    to: "/purchases/vendors",
    tabs: [],
    // Zoho's submenu, nested under Purchases in the side menu itself, as in Zoho (Prince, 22 Dec).
    // Then Sync status (not in Zoho): what has been copied, and today's Zoho calls (Prince, 22 Dec).
    sub: [
      ...PURCHASE_MODULES.map((m) => ({ label: m.label, to: `/purchases/${m.id}` })),
      { label: "Sync status", to: "/purchases/sync" },
    ],
    has: (p) => p === "/purchases" || p === "/purchases/" || p.startsWith("/purchases/"),
  },
];

export function groupFor(path: string): NavGroup | undefined {
  return NAV_GROUPS.find((g) => g.has(path));
}

/** The tab that is open: a tab with a search value wins when the page has it, otherwise the plain one. */
export function activeTab(
  group: NavGroup,
  path: string,
  search: Record<string, unknown>,
): NavTab | undefined {
  const here = group.tabs.filter((t) => t.to === path);
  const withSearch = here.find(
    (t) => t.search && Object.entries(t.search).every(([k, v]) => search[k] === v),
  );
  return withSearch ?? here.find((t) => !t.search);
}

/** Which menu entries a login sees (Prince, 18 Dec): Sales only Document verification; AR everything but it; a
 * Purchases employee only Purchases; the admin login, or a team not known yet, everything. The server enforces the same rules (auth.ts teamAllows). */
export function menuFor(team: "admin" | "ar" | "sales" | "purchases" | undefined): {
  groups: NavGroup[];
  verification: boolean;
} {
  if (team === "sales") return { groups: [], verification: true };
  if (team === "purchases")
    return { groups: NAV_GROUPS.filter((g) => g.id === "purchases"), verification: false };
  if (team === "ar") return { groups: NAV_GROUPS, verification: false };
  return { groups: NAV_GROUPS, verification: true };
}
