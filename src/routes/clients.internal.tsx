import { createFileRoute } from "@tanstack/react-router";
import { AppShell } from "@/components/AppShell";
import { OtherAccountsContent } from "./other-accounts";

export const Route = createFileRoute("/clients/internal")({
  head: () => ({ meta: [{ title: "Internal Rare accounts | Rare Global Food Collections" }] }),
  component: Page,
});

function Page() {
  return (
    <AppShell
      title="Internal Rare accounts"
      subtitle="Rare group accounts. Never texted or called."
    >
      <OtherAccountsContent view="internal" />
    </AppShell>
  );
}
