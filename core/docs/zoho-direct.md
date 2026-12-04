# Direct Zoho connection (replaces the n8n feeds 36 and 37)

The backend reads Zoho itself, read-only, when all three secrets are set on `rgf-core-staging` (Dokploy, Environment):

| Variable | What it is |
|---|---|
| ZOHO_CLIENT_ID | Client ID of a NEW Self Client made only for the backend |
| ZOHO_CLIENT_SECRET | its Client Secret |
| ZOHO_REFRESH_TOKEN | refresh token generated from that Self Client |
| ZOHO_ORG_ID | Zoho Inventory organization id (826683343) |
| ZOHO_ACCOUNTS_URL, ZOHO_INVENTORY_URL, ZOHO_CRM_URL | only if the Zoho data centre is not .com (for example https://accounts.zoho.eu) |

Scopes (read only): `ZohoInventory.invoices.READ`, `ZohoCRM.modules.accounts.READ`.
With the three secrets set, `/v1/accounts/sync` and `/v1/invoices/sync` use Zoho directly; without them they still use the
n8n feeds. Nothing in the backend can change a record in Zoho.

## Customer contacts

`python -m app.tools.sync_contacts --by NAME` (add `--dry-run` first) loads every CRM contact and, customer by customer,
the Inventory record (CRM links, payment terms) of each customer that has a collectible invoice. About 400 customers per
run: run it again until `customers_to_read` is 0. After that the automatic refresh keeps it current (customers older
than 7 days are read again). `GET /v1/customers/directory` shows, per customer, the contact that will be used.
Scopes needed (already in the list): `ZohoInventory.contacts.READ`, `ZohoCRM.modules.contacts.READ`.
