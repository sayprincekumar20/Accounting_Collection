import { createFileRoute, redirect } from "@tanstack/react-router";

export const Route = createFileRoute("/clients/internal")({
  // Moved to Reminders > Other accounts (kept as a redirect so old links keep working).
  beforeLoad: () => {
    throw redirect({ to: "/other-accounts", search: {} });
  },
});
