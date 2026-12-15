# Sales Orders (RGF Sales Module), phase 1: read-only

The Finance Hub's Sales Orders page (menu **Sales Orders**: tabs On hold and All orders) reads the RGF Sales Module
(salesplatform.rareglobalfood.com, Zoho Catalyst function `sales_order_api`) through this backend. The browser only
talks to the dashboard; the dashboard calls `/v1/sales/*` here; this backend calls the Sales API with its own key.

Nothing changes an order. Hold, release and balance re-check (phase 2) wait for the Sales team's accounting role.

## Settings (Dokploy > Environment of rgf-core)

| Variable | What |
| --- | --- |
| `SALES_API_URL` | Base of the Sales API, e.g. `https://salesplatform.rareglobalfood.com/server/sales_order_api` or the integration route the Sales team provides |
| `SALES_API_KEY` | The service key the Sales team issues for the Finance Hub |
| `SALES_API_KEY_HEADER` | Header that carries the key (default `X-API-Key`; use what the Sales team specifies) |
| `SALES_API_TIMEOUT_SECONDS` | Default 15 |

Without `SALES_API_URL` and `SALES_API_KEY` the page shows "not connected" and nothing else is affected. Every call
also sends `X-Acting-User` (the name given in the dashboard) so the Sales Platform can record who looked.

## Endpoints (service key required, GET only)

| Path | Sales API call |
| --- | --- |
| `/v1/sales/status` | none: is it configured? |
| `/v1/sales/me` | `GET /me` (proves the key works) |
| `/v1/sales/orders` | `GET /orders` with status, q, channel, delivery_from, delivery_to, sort, dir, page |
| `/v1/sales/held` | `GET /orders?status=held` |
| `/v1/sales/orders/{id}` | `GET /orders/{id}` |
| `/v1/sales/orders/{id}/attachments` | `GET /orders/{id}/attachments` |
| `/v1/sales/customers?q=` | `GET /customers` (3 characters minimum) |

Field mapping lives in `app/domain/sales_orders.py` (both snake_case and camelCase are read; margin and cost fields
are left out). Reads are retried once on a network error or a 5xx; a refused key is reported as 502.
