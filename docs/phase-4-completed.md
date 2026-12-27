# Phase 4 completed work

Phase 4 turns an authenticated, eligible cart into a simulated order. It saves
the approved checkout details, prevents duplicate placement, preserves the
purchase record, and tracks delivery through a persisted status history.

## What a user can do

| Action | HTTP request | Result |
| --- | --- | --- |
| Review checkout | `POST /api/checkout/preview` with `{}` | Current cart total and ETA, a confirmation ID, expiry time, and high-value approval flag |
| Place the approved order | `POST /api/orders` with the confirmation ID and an idempotency key | Saved order and initial PLACED status |
| See progress | `GET /api/orders/{order_id}` | Current status and the timestamped status history |
| Cancel while eligible | `POST /api/orders/{order_id}/cancel` | CANCELLED status and cancellation time |

All four routes use the bearer token to identify the user. The [order API
guide](order-api.md) gives request bodies, example responses, and instructions
for running the delivery simulator.

## Checkout and placement

The preview service reads the cart, profile, owned delivery address, restaurant,
and dishes in one request. It recalculates the final payable amount and ETA
using the Phase 3 cart rules. Checkout blocks an empty cart, missing delivery
coordinates, closed restaurant, unavailable or incompatible dish, allergen
conflict, and a total above the effective budget.

A valid preview saves a random confirmation ID for ten minutes. Its snapshot
contains the cart version, item data and quantities, prices, fee, delivery
address, and relevant restrictions. Placement compares that snapshot with
current data. A cart edit, price change, address change, or changed restriction
requires a new preview. The confirmation is bound to its owner and can be
consumed once.

The final amount includes the delivery fee. An amount above ₹2,000 sets
`requires_extra_confirmation` in the preview and requires
`high_value_approved: true` in the placement request. Exactly ₹2,000 does
not trigger the extra approval check.

The placement transaction consumes the confirmation, writes the order and its
item snapshots, appends the PLACED event, and clears the cart. A failure rolls
back all those changes. Retrying an identical request with the same owner and
idempotency key returns the original placement receipt until the confirmation
expires. Reusing that key with
different input raises `IDEMPOTENCY_CONFLICT`. A unique database constraint
also protects the owner and key pair.

## Tracking, cancellation, and simulation

Tracking and cancellation load an order by both order ID and authenticated
owner. Another user's ID receives the same `ORDER_NOT_FOUND` result as an
unknown ID. The service locks the owned order before applying elapsed status
changes. Each change is stored as a numbered event, so the history survives a
server restart.

The simulator uses this demonstration schedule, measured from the saved order
creation time.

| Elapsed time | Status | Cancellation |
| --- | --- | --- |
| 0 seconds | PLACED | Allowed |
| 30 seconds | ACCEPTED | Allowed |
| 90 seconds | PREPARING | Rejected |
| 180 seconds | OUT_FOR_DELIVERY | Rejected |
| 300 seconds | DELIVERED | Rejected |

A cancellation from PLACED or ACCEPTED adds one CANCELLED event. Repeating it
returns the original cancellation time without adding another event. Later
requests raise `ORDER_CANNOT_BE_CANCELLED`. The worker processes due orders
in database batches. Tracking and cancellation also catch up elapsed
transitions, so a stopped worker cannot extend the cancellation window.

Run the persistent worker from the project root in a separate terminal.

```powershell
.venv/Scripts/python.exe -m backend.commerce.simulator
```

The five-minute schedule is for the simulator. The ETA quoted at checkout is
calculated separately from preparation time and distance.

## Files and connections

| File | Phase 4 responsibility |
| --- | --- |
| [backend/main.py](../backend/main.py) | Registers the checkout and order routers and the Commerce error handler |
| [backend/checkout_routes.py](../backend/checkout_routes.py) | Authenticated preview and placement handlers, with commit or rollback |
| [backend/order_routes.py](../backend/order_routes.py) | Authenticated tracking and cancellation handlers |
| [backend/commerce/checkout.py](../backend/commerce/checkout.py) | Preview validation, expiry, snapshot comparison, single use, high-value approval, and atomic placement |
| [backend/commerce/orders.py](../backend/commerce/orders.py) | Owned order reads, event history, and cancellation rules |
| [backend/commerce/simulator.py](../backend/commerce/simulator.py) | Status schedule, event recording, background polling, and restart recovery |
| [backend/commerce/cart.py](../backend/commerce/cart.py) | Shared cart validation, totals, budget, and owner locking |
| [backend/commerce/errors.py](../backend/commerce/errors.py) | Stable checkout and order error codes |
| [backend/mcp/contracts.py](../backend/mcp/contracts.py) | Typed request and response models, including a strict high-value approval boolean |
| [backend/models.py](../backend/models.py) | Confirmation, order, purchased-item, and status-event tables |
| [migrations/versions/6e813a4d920b_checkout_order_tables.py](../migrations/versions/6e813a4d920b_checkout_order_tables.py) | Additive PostgreSQL migration for the four tables |

The migration follows the Phase 3 cart migration. It was applied to the
configured development database at revision `6e813a4d920b`. A fresh
database needs `python -m alembic upgrade head` before checkout requests.

## Verification

The final local run passed **170 tests**. It covered expired, reused, stale,
and cross-user confirmations, changed carts, prices and addresses, the
₹2,000 threshold, transaction rollback, every delivery state, cancellation
cutoffs, and Phase 3 regressions. One opt-in PostgreSQL test was skipped by
the local command.

The separate PostgreSQL concurrency and catalogue run passed **five tests**.
It covered concurrent
placement with the same and different retry keys, concurrent cart writes,
and reads of the seeded catalogue. The migration integration run passed
**two tests**, one on SQLite and one in an isolated PostgreSQL schema for upgrade,
downgrade, placement, replay, and persisted delivery history. Its test schema
and records were rolled back.

The tests are in [test_checkout.py](../tests/test_checkout.py),
[test_orders.py](../tests/test_orders.py),
[test_orders_postgres.py](../tests/test_orders_postgres.py), and
[test_checkout_migration.py](../tests/test_checkout_migration.py).

## Current boundary

This phase implements a simulated order lifecycle. Payment and refunds are
outside the current API. The background worker needs a separate running
process for automatic updates, although tracking and cancellation can catch
up from persisted time. Phase 5 will connect the MCP tools to these Commerce
services. The later agent and website phases will collect explicit user
approval in the conversation and interface.

For function-level flow and example errors, see [Phase 4 implementation
details](phase-4.md) and the [order API guide](order-api.md).
