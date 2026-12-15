// The side menu: eight entries, each a group of pages shown as tabs under the page title. Pure: unit-tested in
// tests/nav-groups.test.ts. Document Verification stays a separate entry and is not part of any group.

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
  /** Does this path belong to the group? */
  has: (path: string) => boolean;
}

const exact =
  (...paths: string[]) =>
  (p: string) =>
    paths.includes(p);

export const NAV_GROUPS: NavGroup[] = [
  { id: "overview", label: "Overview", to: "/", tabs: [], has: exact("/") },
  {
    id: "clients",
    label: "Clients",
    to: "/clients",
    tabs: [{ label: "Clients", to: "/clients" }],
    has: (p) => p === "/clients" || p.startsWith("/clients/"),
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
    id: "followups",
    label: "Follow-ups",
    to: "/escalations",
    tabs: [
      { label: "Escalations", to: "/escalations" },
      { label: "Promises", to: "/promises" },
    ],
    // /worklist and /notifications are old addresses that open Escalations (and its System notifications tab)
    has: exact("/escalations", "/promises", "/worklist", "/notifications"),
  },
  {
    id: "messages",
    label: "Messages",
    to: "/conversations",
    tabs: [
      { label: "All clients", to: "/conversations" },
      { label: "Email", to: "/email" },
      { label: "SMS", to: "/sms" },
      { label: "Viber", to: "/viber" },
      { label: "WhatsApp", to: "/whatsapp" },
      { label: "Calls", to: "/voice" },
    ],
    has: exact("/conversations", "/email", "/sms", "/viber", "/whatsapp", "/voice"),
  },
  { id: "contacts", label: "Contacts to Fix", to: "/contacts", tabs: [], has: exact("/contacts") },
  { id: "reports", label: "Reports", to: "/reports", tabs: [], has: exact("/reports") },
  {
    id: "sales",
    label: "Sales Orders",
    to: "/sales-orders",
    tabs: [
      { label: "On hold", to: "/sales-orders" },
      { label: "All orders", to: "/sales-orders", search: { view: "all" } },
    ],
    has: exact("/sales-orders"),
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
