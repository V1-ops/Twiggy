# Phase 4 - Checkout and orders

## Why this phase matters

Phase 3 produces an editable cart. Checkout must establish exactly what the user
is approving before an order can be created. A saved preview binds the items,
quantities, prices, fees, delivery address and restrictions to a short-lived
confirmation. This prevents an earlier approval from authorizing a changed cart.

Order records preserve purchase-time prices and delivery details even when the
catalogue or profile changes later. Database uniqueness and transactions
prevent duplicate orders when a client retries a request. Persisted status events
make delivery simulation and cancellation traceable across server restarts.

## Implementation sequence

1. Create confirmation, order, order-item and status-event models and migration.
2. Add an authenticated preview endpoint and confirmation validation service.
3. Implement atomic order placement, confirmation consumption and idempotency.
4. Implement owned order tracking and cancellation.
5. Implement restart-safe delivery simulation and lifecycle tests.

## Checkout

The checkout API now supports preview and simulated order placement.

- [x] Add four models and an additive Alembic migration.
- [x] Preview the order and revalidate the cart.
- [x] Generate confirmation IDs that expire in ten minutes.
- [x] Detect stale confirmations using the cart version and checkout snapshot.
- [x] Consume each confirmation once in the order transaction.
- [x] Require extra approval above ₹2,000.
- [x] Test migration upgrade/downgrade and confirmation persistence on PostgreSQL.

## Orders

- [x] Place the order and clear the cart in one transaction.
- [x] Prevent duplicates with an owner lock, single-use confirmation and unique retry key per owner.
- [x] Track an owned order with timestamped status history.
- [x] Cancel during PLACED or ACCEPTED and return the original result on repeated cancellation.
- [x] Persist every simulated transition and recover missed events after restart.

The [order API guide](order-api.md) traces each function from the HTTP handlers
to the database. It includes Postman examples and the simulator command.

| Request | Handler and service | Result |
| --- | --- | --- |
| `POST /api/orders` | `place_order` in checkout routes calls `CheckoutService.place_order` | Original purchase receipt |
| `GET /api/orders/{order_id}` | `track_order` in order routes calls `OrderService.track_order` | Current status, saved items and ordered events |
| `POST /api/orders/{order_id}/cancel` | `cancel_order` in order routes calls `OrderService.cancel_order` | Cancellation time or a conflict if preparation has started |

Run `.venv/Scripts/python.exe -m backend.commerce.simulator` in another terminal
for background updates. Tracking and cancellation also call the same
`advance()` function. Both take the order lock before reading the clock, so an
order cannot be cancelled at or after 90 seconds even if the worker is offline.

## Database tables

- `checkout_confirmations` stores an opaque UUID, owner, cart/version, JSON
  snapshot, creation/expiry times and optional consumption time.
- `orders` stores owner, confirmation, idempotency key, request snapshot,
  purchase-time address, totals, ETA and current status.
- `order_items` stores dish IDs as historical values, dish snapshots, quantities
  and purchase-time prices. Catalogue deletion must not erase order history.
- `order_status_events` stores an order's timestamped state changes.

[The migration](../migrations/versions/6e813a4d920b_checkout_order_tables.py) follows revision `2b1047a6c301`. Apply it with
`python -m alembic upgrade head`. A downgrade deletes the four new tables and
their data. It leaves existing catalogue and cart tables in place.

The configured development database has been upgraded and verified at revision
`6e813a4d920b` (head).

## How checkout is connected

[main.py](../backend/main.py) imports the checkout router and registers it with
`app.include_router(checkout_router)`. In [checkout_routes.py](../backend/checkout_routes.py),
the router prefix `/api` combines with `/checkout/preview` and `/orders`.
Both handlers receive the signed-in user from [get_current_user](../backend/auth.py)
and a database session from [get_db](../backend/db.py). The token identifies the
owner. The request body cannot select another user's cart.

```mermaid
sequenceDiagram
    participant C as Client
    participant R as FastAPI routes
    participant S as CheckoutService
    participant D as Database
    C->>R: POST /api/checkout/preview with {}
    R->>S: preview(user.id)
    S->>D: Lock owner and read current cart, profile, address and menu
    S->>S: _review checks rules and calculates totals
    S->>D: Save confirmation, snapshot and expiry
    R->>D: Commit preview
    R-->>C: Cart, confirmation ID, expiry and approval flag
    Note over C: Show the preview and collect approval
    C->>R: POST /api/orders with confirmation ID and retry key
    R->>S: place_order(user.id, payload)
    S->>D: Lock owner and check for a previous order
    alt Matching retry with an unexpired confirmation
        S-->>R: Return saved order
        R-->>C: Same order ID
    else New valid placement
        S->>S: _validate calls _review, then place_order calls _consume
        S->>D: Save order, items and PLACED event, then clear cart
        R->>D: Commit together
        R-->>C: Saved order
    else Failed validation
        R->>D: Roll back
        R-->>C: Error code and message
    end
```

The client makes two separate requests. It carries the confirmation ID between
them. [CheckoutService.__init__](../backend/commerce/checkout.py) creates a
[CartService](../backend/commerce/cart.py) using the same session. Checkout
calls the cart functions directly, so it needs no internal HTTP request to
`/api/cart`. Each route commits its own request and rolls back on exceptions.

### 1. How preview_order builds a quote

Send `POST /api/checkout/preview` with `Authorization: Bearer <token>` and
the JSON body `{}`. [PreviewOrderInput](../backend/mcp/contracts.py) rejects
extra fields such as `user_id` or a client-supplied price.

1. `preview_order()` calls `CheckoutService.preview(user.id)`.
2. `CartService._cart()` locks the user row on PostgreSQL and loads the
   current cart. Cart edits use the same lock, so an edit and a preview for
   that user cannot change the cart concurrently.
3. `_review()` reloads the profile, restaurant, owned default address and
   dishes under database locks. It locks dishes in ID order and builds a
   snapshot, a saved copy of the values used for this decision.
4. `CartService._budget()` selects the lowest saved profile or cart limit.
   `CartService._response(enforce=True)` checks restaurant ownership,
   availability, diet, allergens, opening hours and the final payable total.
   It calculates the ETA from the longest preparation time plus travel.
5. An empty cart raises `CART_EMPTY`. A missing delivery location can be a
   warning when browsing a cart. Checkout turns it into `LOCATION_REQUIRED`
   and stops before saving a confirmation.

For example, two ₹100 dishes plus one ₹40 delivery fee give a total of ₹240.
This shortened `PreviewOrderOutput` shows the fields the client needs next.
The ID and times are illustrative.

```json
{
  "cart": {
    "version": 3,
    "subtotal_paise": 20000,
    "delivery_fee_paise": 4000,
    "total_paise": 24000
  },
  "confirmation_id": "4dd79cca-174a-42bc-acd0-09b8c38c8311",
  "expires_at": "2026-12-25T12:10:00+00:00",
  "requires_extra_confirmation": false
}
```

### 2. How the confirmation ID expires

After a successful review, `preview()` generates a fresh `str(uuid4())`.
It stores the ID, user ID, cart ID, cart version, a copy of the snapshot,
`created_at` and `expires_at` in [CheckoutConfirmation](../backend/models.py).
The expiry is `created_at + CONFIRMATION_TTL`, where the constant is ten minutes.

`utc_now()` supplies the default clock. `as_utc()` normalizes timestamps,
including the timezone-free values returned by SQLite tests. Tests can supply
a fixed clock to check the boundary without waiting ten minutes.

A preview created at 12:00 UTC expires at 12:10 UTC. At exactly 12:10,
`now >= expires_at` is true. `_validate()` checks before and after loading
the current state because waiting for locks takes time. `_consume()` checks
once more before recording use. An expired ID requires a new preview.

### 3. How a changed order becomes stale

At placement, `_validate()` looks up the confirmation by both ID and owner,
locks it and calls `_review(cart, confirmation)`. That function compares the
saved cart ID, version and snapshot with current values.

| What changed after preview | How checkout detects it |
|---|---|
| The user sets quantity to 2, then back to 1 | `CartService.update()` increments `cart.version` on every successful edit. Version 3 becomes 5 even if the final quantity is identical. |
| A dish price, availability, allergy tag or preparation time changes | The saved dish fields differ from the newly loaded dish fields. |
| The default address, coordinates, diet, allergens or budget changes | The profile, address or cart restrictions differ from the saved copy. |
| A fee, restaurant operating flag or schedule changes | The current fee or restaurant fields differ from the preview. |
| Time passes beyond closing while the stored hours stay the same | The snapshot can still match. The live opening-hours check then raises `RESTAURANT_CLOSED`. |

A mismatch raises `CONFIRMATION_STALE`. The client must fetch a new preview
and obtain approval again. A second preview alone leaves the first usable
until an edit, placement or expiry invalidates it. For profile and catalogue
fields the comparison uses current values. A change reversed before validation
can match the original snapshot because those fields have no version counter.

### 4. How a confirmation is used once

After ordinary approval, the client sends `POST /api/orders` with the same
bearer token. For the ₹240 example, the client can omit `high_value_approved`.
Use a fresh key of 8 to 200 characters for each new placement attempt and
keep it for retries of the same request.

```json
{
  "confirmation_id": "4dd79cca-174a-42bc-acd0-09b8c38c8311",
  "idempotency_key": "checkout-example-001"
}
```

`CheckoutService.place_order()` takes the owner lock and checks for an order
with the same owner and key **before** checking whether the confirmation
has been consumed. The original receipt is available through a retry until
the confirmation expires. After expiry, use order history to find the result.

| Request after a successful placement | Result |
|---|---|
| Same user, same key and same payload, unexpired confirmation | `order_response()` reconstructs the result from the saved order and purchased items. |
| Same user and key, different payload | HTTP 409 `IDEMPOTENCY_CONFLICT` |
| Identical retry or new key, expired confirmation | HTTP 422 `CONFIRMATION_EXPIRED` |
| New key, same consumed and unexpired confirmation | HTTP 422 `CONFIRMATION_ALREADY_USED` |
| New key, another unexpired preview of the old cart | HTTP 422 `CONFIRMATION_STALE` |

For a new request, `_validate()` requires `consumed_at` to be empty. After all
checks pass, `_consume()` records the UTC time. `place_order()` creates the
`Order`, copies each dish and purchase price into an `OrderItem`, and inserts
the first `OrderStatusEvent` with status `PLACED`. It clears the cart items,
restaurant and cart-specific restrictions, then increments the cart version.

`db.flush()` sends these changes to the database inside the transaction.
The route calls `db.commit()` only after the service succeeds. A failed
commit rolls back the order, consumption marker and cart changes together.
The database also enforces uniqueness for `orders.confirmation_id` and
`(user_id, idempotency_key)`.

The service exposes two Python helpers for callers that manage their own
transaction. `validate_confirmation()` checks without consuming.
`consume_confirmation()` validates and records use. Neither is an HTTP
endpoint. Placement calls `_validate()` and `_consume()` directly so it can
reuse the freshly calculated quote.

### 5. How extra approval works above ₹2,000

Both `preview()` and `_validate()` compare the final total, including fees,
with `HIGH_VALUE_PAISE = 200000`. The comparison uses strict greater-than.

| Items | Delivery | Final total | Preview flag | What the client must do |
|---|---|---|---|---|
| ₹1,960 | ₹40 | ₹2,000 | `false` | Obtain ordinary approval. |
| ₹1,960.01 | ₹40 | ₹2,000.01 | `true` | Ask for separate approval for this preview and send `"high_value_approved": true`. |

[PlaceOrderInput](../backend/mcp/contracts.py) defaults the field to `false`
and requires a JSON boolean. The string `"true"` fails request validation.
If the amount is above the threshold and approval is missing, `_validate()`
raises `HIGH_VALUE_CONFIRMATION_REQUIRED` before `_consume()` runs. The
same unexpired, unchanged preview can be submitted after the user approves.

The backend checks the flag supplied by the authenticated client. The client
is responsible for showing the preview and collecting both approvals. The
current API cannot independently verify a human response. An approval flag
cannot override an expired preview, a closed restaurant or a budget conflict.

### How to identify a failed checkout

[CommerceError](../backend/commerce/errors.py) carries the domain error code.
After rollback, the handler registered in [main.py](../backend/main.py)
returns it under `error.code`. FastAPI uses `detail` for authentication and
request validation failures.

| Response | Client action |
|---|---|
| 401, missing or invalid token | Authenticate and repeat with the correct user's token. |
| 404 `CONFIRMATION_INVALID` | Request a preview for this account. Unknown IDs and IDs owned by someone else give the same response. |
| 422 `CONFIRMATION_EXPIRED` or `CONFIRMATION_STALE` | Show a fresh preview and ask again. |
| 422 `LOCATION_REQUIRED` | Save a default address with usable coordinates and retry preview. |
| 422 `BUDGET_EXCEEDED`, `DIET_CONFLICT` or `ALLERGEN_CONFLICT` | Edit the cart to meet the saved restrictions before requesting a new preview. |
| 422 with validation `detail` | Correct the request fields or types. |

### Where the behavior is tested

In [test_checkout.py](../tests/test_checkout.py), start with these tests.

| Test | What it demonstrates |
|---|---|
| `test_preview_persists_recalculated_snapshot_and_expiry` | Fresh prices, a saved address and the ten-minute lifetime. |
| `test_expiry_is_checked_after_loading_state` | A preview can expire while locks are being acquired. |
| `test_changed_checkout_state_invalidates_preview` | Price, profile, address and availability changes invalidate the saved quote. |
| `test_placement_consumes_once_and_replays_only_until_expiry` | Ownership, single use, stale sibling previews and the retry expiry boundary. |
| `test_placement_rollback_after_consumption` | A failed commit leaves the cart and confirmation usable. |
| `test_placement_approval` | The ₹2,000 boundary, refusal without approval and success with a boolean approval. |

[The migration test](../tests/test_checkout_migration.py) also runs placement
and a retry against the tables created by the actual migration.

## Testing

- [x] Reject expired and reused confirmations.
- [x] Reject cart edits after preview, including a repeated quantity.
- [x] Detect price and delivery address changes.
- [x] Reject another user's confirmation and prevent cross-user tracking and cancellation.
- [x] Check ₹2,000 and ₹2,000.01 with and without the required approval.
- [x] Submit simultaneous placement requests with matching and different keys on PostgreSQL.
- [x] Check every lifecycle state and recover missed transitions in a fresh session.
- [x] Check cancellation before, at and after preparation, including repeated cancellation.
- [x] Run the Phase 3 local and PostgreSQL regression suites.

[test_orders.py](../tests/test_orders.py) advances a controlled clock to test
the exact cutoffs without waiting five minutes. It also checks that changing
a catalogue price leaves the receipt unchanged and that a failed cancellation
still saves elapsed events. The restart test closes one database session and
runs another worker pass with a new session using the same database.

[test_orders_postgres.py](../tests/test_orders_postgres.py) starts two independent
transactions at a barrier. For equal keys, both callers receive the same order
ID. For different keys using one confirmation, one caller succeeds and the other
gets `CONFIRMATION_ALREADY_USED`. Both cases check there is only one order,
one purchased line and one PLACED event, with the cart cleared once.

MCP registration belongs to Phase 5 and explicit conversation approval belongs
to the agent/UI phases. This phase supplies the backend checks those clients use.

## Verification

The Phase 4 run passed 170 local cases and five PostgreSQL concurrency/catalogue
cases. The first
command skips the opt-in PostgreSQL migration test. The second runs the
concurrency and seeded catalogue tests. The third runs the migration test in
a temporary schema, verifies delivery history and placement replay, and rolls
back the transaction. Run these from the project root with the development
database configured, migrated and seeded.

```powershell
.venv/Scripts/python.exe -m pytest tests/test_checkout.py tests/test_checkout_migration.py tests/test_orders.py tests/test_commerce_foundation.py tests/test_restaurant_search.py tests/test_cart.py tests/test_phase3_intents.py -q --tb=short

.venv/Scripts/python.exe -m pytest tests/test_orders_postgres.py tests/test_cart_postgres.py tests/test_commerce_postgres.py -q --tb=short

$env:RUN_POSTGRES_CHECKOUT = '1'
.venv/Scripts/python.exe -m pytest tests/test_checkout_migration.py::test_checkout_migration_roundtrip_postgres -q --tb=short
```

The PostgreSQL concurrency tests create temporary records and remove them
afterward. The migration test needs permission to create a schema.
