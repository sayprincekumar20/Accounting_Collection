# Sales orders on AR hold (RGF Sales Platform, webhooks both ways)

The RGF Sales Platform (salesplatform.rareglobalfood.com, Node.js/Express + Postgres) puts an order ON HOLD (AR) when
the customer's balance is overdue. It sends that order to the Finance Hub by webhook; the AR team reviews it on the
**Sales orders** page and decides; the decision goes back to the Sales Platform by webhook; the Sales Platform applies
it and confirms.

```
Sales Platform --order.held / updated / status_changed--> /v1/webhooks/sales --> sales_orders (our copy)
AR team: Release (reason) | Keep on hold (note) | Re-check balance --> sales_decisions --signed ar.decision--> Sales Platform
Sales Platform --order.decision_applied (applied | rejected)--> /v1/webhooks/sales --> decision closed, order updated
Sales Platform --orders.held_snapshot (nightly)--> held orders missing from it leave the On hold list
```

## Settings (rgf-core, Dokploy > Environment)

| Variable | What |
| --- | --- |
| `SALES_WEBHOOK_SECRET` | Checks the signature of every Sales Platform webhook. Same value as their `FINANCE_HUB_WEBHOOK_SECRET` |
| `SALES_DECISION_SECRET` | Signs every AR decision we send. Same value as their `FINANCE_HUB_INBOUND_SECRET` |
| `SALES_DECISION_URL` | Their endpoint for AR decisions, once they confirm it (an unsigned POST to it must answer 401) |
| `SALES_HELD_STATUS` | Their status value for ON HOLD (AR); default `held` |

Without `SALES_WEBHOOK_SECRET` the receiver answers 503 and the page says "not connected". Without
`SALES_DECISION_URL` held orders can be reviewed but no decision can be taken.

## Incoming: `POST /v1/webhooks/sales`

Forwarded untouched by the dashboard (accounting.rareglobalfood.com). Headers: `X-Sales-Event`, `X-Sales-Delivery`,
`X-Sales-Timestamp` (Unix seconds), `X-Sales-Signature` = `sha256=` + hex HMAC-SHA256(secret, `timestamp + "." + raw body`).
Refused with 401 when the signature is wrong or the timestamp is more than 5 minutes off. A delivery id already seen
changes nothing; an order event older than what we hold changes nothing.

Events: `order.held`, `order.updated`, `order.status_changed`, `order.decision_applied` (with
`decision: {decision_id, result: applied|rejected, message}`), `orders.held_snapshot` (`orders: [{id}]`). Order bodies
follow the agreed shape: header fields, `hold`, `ar`, `release`, `recheck` and `lines[]` (read in
`app/domain/sales_orders.py`).

## Outgoing: AR decisions

`POST /v1/sales/orders/{id}/decision` (`{action: release|keep_on_hold|recheck_balance, reason}`, `X-Acting-User`)
checks the order is still held and has no decision on its way, saves the decision and the audit line, then sends:

```
POST SALES_DECISION_URL
X-Finance-Event: ar.decision
X-Finance-Delivery: <decision_id>        (the same on every retry: the Sales Platform applies it once)
X-Finance-Timestamp: <unix seconds>
X-Finance-Signature: sha256=<hex HMAC-SHA256(SALES_DECISION_SECRET, timestamp + "." + body)>
{"decision_id","order_id","so_ref","action","reason","decided_by","decided_at"}
```

2xx = sent (waiting for `order.decision_applied`). 400/409/410/422 = refused, not retried. Anything else (401, 404,
429, 5xx, no connection) is retried by the `sales_decisions` job (every 5 minutes; gaps 1, 5, 30 minutes, then hourly)
for 24 hours, then marked failed so AR can decide again. This job only talks to the Sales Platform, never to a client.

## Page reads

`GET /v1/sales/status`, `GET /v1/sales/orders?status=held&q=&page=`, `GET /v1/sales/orders/{id}` (with its decisions).
