# Zoho webhooks: keeping invoices and account fields live

Nothing here sends a message or writes to Zoho. Zoho calls the dashboard; the dashboard relays to the backend; the backend
stores the event (and, only when `wave2.zoho_sync` is `core`, updates its copy).

## Address and secret
- URL: `https://<dashboard host>/api/zoho-events` (staging: `https://dashboard-staging.apps.rareglobalfood.com/api/zoho-events`)
- Secret: set `ZOHO_EVENTS_SECRET` in the dashboard's environment (Dokploy). Send it as header `x-zoho-secret`. If a rule
  cannot set a header, use `?secret=...` on the URL (it can appear in logs, so prefer the header).
- Zoho gets `401` for a wrong secret, `503` while `wave2.zoho_sync` is still `n8n` (nothing taken), `200` when stored.

## Zoho Inventory (admin: Settings > Automation > Workflow Rules)
One rule per module, "when a record is created or edited" (and one for deleted). Action: Webhook, method POST,
body type JSON. Modules: Invoices; Credit Notes; Customer Payments.
Body for Invoices (merge fields): `{"invoice": {"invoice_id": "%invoice.invoice_id%", "invoice_number": "%invoice.invoice_number%",
"customer_id": "%invoice.customer_id%", "customer_name": "%invoice.customer_name%", "status": "%invoice.status%",
"date": "%invoice.date%", "due_date": "%invoice.due_date%", "total": "%invoice.total%", "balance": "%invoice.balance%",
"currency_code": "%invoice.currency_code%", "salesperson_name": "%invoice.salesperson_name%"}}`
For a deletion rule add `"action": "deleted"` next to `"invoice"`.
Payments and credit notes are recorded; the safety poll refreshes the invoice they touch.

## Zoho CRM (admin: Setup > Automation > Workflow Rules, module Accounts)
Rule: "Create or Edit" (and "Delete"), action Webhook, POST, JSON. Body: `{"account": {"id": "${Accounts.Id}",
"Account_Name": "${Accounts.Account Name}", "Customer_Status": "${Accounts.Customer Status}", "Channel": "${Accounts.Channel}",
"Sub_Channel": "${Accounts.Sub Channel}", "Account_Level": "${Accounts.Account Level}"}}`.

## Check
`GET /v1/zoho/status` (backend, service key): last event time, events by kind, live invoices, open balance.
Every event is also kept as received in table `zoho_events`.
