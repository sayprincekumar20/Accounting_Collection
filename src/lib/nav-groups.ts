// The side menu: seven entries, each a group of pages shown as tabs under the page title. Pure: unit-tested in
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
    tabs: [
      { label: "Clients", to: "/clients" },
      { label: "Owner not in Sales Team", to: "/clients/not-sales-team" },
      { label: "Internal Rare accounts", to: "/clients/internal" },
    ],
    has: (p) => p === "/clients" || p.startsWith("/clients/") || p === "/other-accounts",
  },
  {
    id: "reminders",
    label: "Reminders",
    to: "/approvals",
    tabs: [
      { label: "Approve", to: "/approvals" },
      { label: "Queue", to: "/queue" },
      { label: "5+ branches (PDF only)", to: "/approvals", search: { tab: "multibranch" } },
    ],
    has: exact("/approvals", "/queue"),
  },
  {
    id: "followups",
    label: "Follow-ups",
    to: "/escalations",
    tabs: [
      { label: "Escalations", to: "/escalations" },
      { label: "Promises", to: "/promises" },
      { label: "Worklist", to: "/worklist" },
      { label: "Reply drafts", to: "/drafts" },
    ],
    has: exact("/escalations", "/promises", "/worklist", "/drafts"),
  },
  {
    id: "messages",
    label: "Messages",
    to: "/email",
    tabs: [
      { label: "Email", to: "/email" },
      { label: "SMS", to: "/sms" },
      { label: "Viber", to: "/viber" },
      { label: "WhatsApp", to: "/whatsapp" },
      { label: "Voice", to: "/voice" },
      { label: "Notifications", to: "/notifications" },
    ],
    has: exact("/email", "/sms", "/viber", "/whatsapp", "/voice", "/notifications"),
  },
  { id: "contacts", label: "Contacts to Fix", to: "/contacts", tabs: [], has: exact("/contacts") },
  { id: "reports", label: "Reports", to: "/reports", tabs: [], has: exact("/reports") },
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
