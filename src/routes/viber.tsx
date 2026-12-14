import { createFileRoute } from "@tanstack/react-router";
import { MessagesInbox } from "./conversations";

// Viber: the Messages inbox opened on the Viber channel. Conversations come from the new backend (messages it sent and
// received through Telerivet). No n8n.
export const Route = createFileRoute("/viber")({
  head: () => ({
    meta: [
      { title: "Viber Inbox | Rare Global Food Finance Hub" },
      { property: "og:title", content: "Viber Inbox | Rare Global Food Finance Hub" },
    ],
  }),
  component: () => <MessagesInbox initialChannel="viber" />,
});
