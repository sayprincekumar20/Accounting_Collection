# Sales Orders on AR hold (RGF Sales Module)

The Finance Hub's **Sales Orders** page shows the RGF Sales Module's orders (salesplatform.rareglobalfood.com, Zoho
Catalyst function `sales_order_api`), **On hold (AR)** by default, laid out like the Sales Platform's own page: the
list on the left, the order on the right. The browser only talks to the dashboard; the dashboard calls `/v1/sales/*`
here; this backend calls the Sales API with its own key.

The AR team can do two things, both written back to the Sales Platform under the person's name:

- **Release** a held order, giving a reason (3 to 300 characters). The Sales Platform moves it to Confirmed, or to For
  Approval if it still needs approval.
- **Re-check balance**: the Sales Platform checks the customer's balance again and releases the order itself if it
  is settled.

Before sending either, this backend reads the order again and sends the action only if the order's own
`allowedOrderActions` includes it (otherwise 409). Actions are never retried; each carries an `Idempotency-Key` and is
recorded in `audit_log` (`sales_order.release`, `sales_order.recheck-balance`). Edit, confirm and void stay in the
Sales Platform.

## Settings (Dokploy > Environment of rgf-core)

| Variable | What |
| --- | --- |
| `SALES_API_URL` | Base of the Sales API, e.g. `https://salesplatform.rareglobalfood.com/server/sales_order_api` or the integration route the Sales team provides |
| `SALES_API_KEY` | The service key the Sales team issues for the Finance Hub |
| `SALES_API_KEY_HEADER` | Header that carries the key (default `X-API-Key`; use what the Sales team specifies) |
| `SALES_API_TIMEOUT_SECONDS` | Default 15 |

Without `SALES_API_URL` and `SALES_API_KEY` the page shows "not connected" and nothing else is affected. Every call
also sends `X-Acting-User` (the name given in the dashboard) so the Sales Platform can record who looked.

## Endpoints (service key required)

| Path | Sales API call |
| --- | --- |
| `/v1/sales/status` | none: is it configured? |
| `/v1/sales/me` | `GET /me` (proves the key works) |
| `/v1/sales/orders` | `GET /orders` with status, q, channel, delivery_from, delivery_to, sort, dir, page |
| `/v1/sales/held` | `GET /orders?status=held` |
| `/v1/sales/orders/{id}` | `GET /orders/{id}` |
| `/v1/sales/orders/{id}/attachments` | `GET /orders/{id}/attachments` |
| `/v1/sales/customers?q=` | `GET /customers` (3 characters minimum) |
| `POST /v1/sales/orders/{id}/release` `{"reason"}` | `POST /orders/{id}/release` (needs `X-Acting-User`) |
| `POST /v1/sales/orders/{id}/recheck-balance` | `POST /orders/{id}/recheck-balance` (needs `X-Acting-User`) |

To confirm with the Sales team: the body field name for the release reason (sent as `reason`), and the field names
of the hold details (`held_at`, `heldByName`, the hold limit, the AR snapshot), read in `app/domain/sales_orders.py`.

Field mapping lives in `app/domain/sales_orders.py` (both snake_case and camelCase are read). Reads are retried once
on a network error or a 5xx; a refused key is reported as 502.
