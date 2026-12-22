import { createFileRoute, redirect } from "@tanstack/react-router";

// The Purchases menu opens on Vendors, as Zoho Books does.
export const Route = createFileRoute("/purchases/")({
  beforeLoad: () => {
    throw redirect({ to: "/purchases/$module", params: { module: "vendors" } });
  },
});
