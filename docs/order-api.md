# Orders and the delivery simulator

The order API records a simulated purchase and lets its owner track or cancel
it. Start with a signed-in user, a cart that passes checkout checks and a
default address with coordinates. Use the same bearer token throughout.

## Try an order

In Postman, use the base URL `http://127.0.0.1:8000` and select Bearer Token
for authorization. Set the body type to JSON when sending a body.

| Step | Method and path | What to send or read |
| --- | --- | --- |
| Preview | `POST /api/checkout/preview` | Send `{}`. Show the cart, amount and ETA. Keep the returned `confirmation_id`. |
| Place | `POST /api/orders` | After approval, send the body below. Copy `order.order_id` from the result. |
| Track | `GET /api/orders/{order_id}` | Substitute that ID. The response includes the purchased items, current status and ordered event history. |
| Cancel | `POST /api/orders/{order_id}/cancel` | Send no body or `{}`. A successful response includes the cancellation time. |

This example places an approved order at or below ₹2,000.

```json
{
  "confirmation_id": "4dd79cca-174a-42bc-acd0-09b8c38c8311",
  "idempotency_key": "checkout-example-001"
}
```

Use your own preview ID and a fresh key of 8 to 200 characters. For totals
above ₹2,000, collect additional approval for this preview and include
`"high_value_approved": true`. The [checkout guide](phase-4.md) explains the
ten-minute expiry and how changes to prices, addresses or cart contents
invalidate the preview.

If the connection drops after placement, resend the identical request with
the same key before the preview expires. The API returns the original PLACED
receipt. Once the preview expires, the API returns HTTP 422
`CONFIRMATION_EXPIRED` for the retry. Use order history to check the outcome.
A different payload with that key returns HTTP 409 `IDEMPOTENCY_CONFLICT`.
A new key with a consumed, unexpired confirmation returns HTTP 422
`CONFIRMATION_ALREADY_USED`.

## Watch the order progress

Run the API and simulator in separate PowerShell terminals from the project
root after applying the [Phase 4 migration](phase-4.md#database-tables).

```powershell
.venv/Scripts/python.exe -m uvicorn backend.main:app --port 8000
```

```powershell
.venv/Scripts/python.exe -m backend.commerce.simulator
```

The simulator uses an accelerated five-minute demo schedule. The quoted
`estimated_delivery_minutes` still comes from cooking time and distance.
All offsets below start at the persisted order creation time.

| Elapsed time | Status | Can the owner cancel? |
| --- | --- | --- |
| 0 to under 30 seconds | PLACED | Yes |
| 30 to under 90 seconds | ACCEPTED | Yes |
| 90 to under 180 seconds | PREPARING | No |
| 180 to under 300 seconds | OUT_FOR_DELIVERY | No |
| 300 seconds onward | DELIVERED | No |
| After successful cancellation | CANCELLED | A retry returns the first cancellation time. |

For example, the following shortened tracking response shows an order
placed at noon and checked 45 seconds later. Timestamps are in UTC.

```json
{
  "order": {
    "order_id": "e4512208-4603-48ac-897f-0855ce3acb5d",
    "status": "ACCEPTED",
    "total_paise": 24000,
    "estimated_delivery_minutes": 10,
    "created_at": "2026-12-25T12:00:00+00:00"
  },
  "status_history": [
    {"status": "PLACED", "timestamp": "2026-12-25T12:00:00+00:00"},
    {"status": "ACCEPTED", "timestamp": "2026-12-25T12:00:30+00:00"}
  ]
}
```

Cancelling at that point appends a single CANCELLED event and returns this result.

```json
{
  "order_id": "e4512208-4603-48ac-897f-0855ce3acb5d",
  "status": "CANCELLED",
  "cancelled_at": "2026-12-25T12:00:45+00:00"
}
```

The optional JSON field `reason` accepts up to 500 characters. The API
validates it and retains only the status and timestamp. Cancellation leaves
the cart empty. This simulation has no payment or refund operation.

## How the routes and database work together

```mermaid
flowchart TD
    P[POST /api/orders] --> C[CheckoutService.place_order]
    C --> D[(orders and order_status_events)]
    T[GET order] --> G[OrderService.track_order]
    X[POST cancel] --> K[OrderService.cancel_order]
    G --> H[_current locks the owned order]
    K --> H
    H --> A[advance applies elapsed transitions]
    W[Simulator run_once locks due rows] --> A
    A --> R[record_status updates status and appends an event]
    R --> D
```

1. [main.py](../backend/main.py) registers the checkout and order routers.
   [checkout_routes.py](../backend/checkout_routes.py) handles placement.
   [order_routes.py](../backend/order_routes.py) combines the prefix
   `/api/orders` with the order ID and optional `/cancel` suffix. Both routes
   resolve `get_current_user` and `get_db` through FastAPI dependencies.
2. [CheckoutService.place_order](../backend/commerce/checkout.py) serializes
   requests on the user row. It looks for an earlier request with the same
   owner and key before consuming a new confirmation. The route commits the
   purchase, purchased items, initial event and emptied cart together.
   `order_response()` reads the stored dish snapshots so later menu edits
   cannot change the receipt.
3. [OrderService._current](../backend/commerce/orders.py) filters by both
   order ID and authenticated owner. PostgreSQL locks that order with
   `FOR UPDATE`. The service reads UTC time after obtaining the lock and
   calls `advance()` before deciding whether cancellation is still possible.
4. `track_order()` builds `TrackOrderOutput` from the current order and its
   events in sequence order. The GET handler commits any transitions it
   discovered. Repeated reads at the same time add no events.
5. `cancel_order()` records CANCELLED only from PLACED or ACCEPTED.
   If already cancelled, it returns the stored timestamp. If preparation
   has begun, the route commits elapsed delivery events and returns HTTP
   409 `ORDER_CANNOT_BE_CANCELLED`. No cancellation event is written.

Both endpoints return HTTP 401 without a valid token. A missing order and
another user's order produce the same HTTP 404 `ORDER_NOT_FOUND`.

## How progress survives a restart

[simulator.py](../backend/commerce/simulator.py) shares the same transition
logic with tracking and cancellation.

- `main()` runs each batch in its own transaction. It polls every five
  seconds and immediately processes another batch after a full batch.
- `run_once()` locks up to 100 due orders, skipping rows locked by other
  workers. Its return value counts orders processed.
- `advance()` starts from the stored status and walks each elapsed step.
  When a worker resumes at 190 seconds after a placement, it can record
  ACCEPTED at 30, PREPARING at 90 and OUT_FOR_DELIVERY at 180 in one pass.
- `record_status()` updates `orders.status` and appends the next numbered
  event to `order_status_events`. The primary key is the order ID plus
  sequence number. CANCELLED and DELIVERED have no outgoing transitions.

Stopping the worker pauses background writes. Tracking, cancellation or the
next worker run catches up using the original schedule. A stopped worker
therefore cannot extend the cancellation window.
