import { createFileRoute } from "@tanstack/react-router";
import { AppShell } from "@/components/AppShell";
import { OtherAccountsContent } from "./other-accounts";

export const Route = createFileRoute("/clients/not-sales-team")({
  head: () => ({
    meta: [{ title: "Not contacted: owner not in Sales Team | Rare Global Food Collections" }],
  }),
  component: Page,
});

function Page() {
  return (
    <AppShell
      title="Not contacted: owner not in Sales Team"
      subtitle="Clients with unpaid invoices whose Zoho account owner is not in the Sales Team group. Never texted or called."
    >
      <OtherAccountsContent view="sales-team" />
    </AppShell>
  );
}
