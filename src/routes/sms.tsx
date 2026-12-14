import { createFileRoute } from "@tanstack/react-router";
import { MessagesInbox } from "./conversations";

// SMS: the Messages inbox opened on the SMS channel. Conversations come from the new backend (messages it sent and
// received through Telerivet). No n8n.
export const Route = createFileRoute("/sms")({
  head: () => ({
    meta: [
      { title: "SMS Inbox | Rare Global Food Finance Hub" },
      { property: "og:title", content: "SMS Inbox | Rare Global Food Finance Hub" },
    ],
  }),
  component: () => <MessagesInbox initialChannel="sms" />,
});
