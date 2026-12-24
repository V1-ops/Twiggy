# Cart API

Both endpoints require `Authorization: Bearer <token>`. The token determines the
owner; no cart ID or user ID is accepted as an input.

Apply the additive migration before starting the updated API:

```powershell
.venv/Scripts/python.exe -m alembic upgrade head
```

## Read the cart

`GET /api/cart` returns `{"cart": {...}, "warnings": []}`. The first request creates
an empty cart at version zero. Each user has one persistent cart, even after it is
cleared. A unique database constraint and user-row lock prevent duplicate carts
and serialize simultaneous edits.

## Add, set quantity, remove, or replace

`POST /api/cart/items`

```json
{"restaurant_id":"R001","dish_id":"D0001","quantity":2}
```

This **sets** the quantity to two; sending it again leaves the quantity at two.
Quantity must be a JSON integer from 0 to 20. Floats, booleans, and numeric strings
are rejected. Quantity zero removes that dish. Removing an already absent dish
is a successful no-op that still increments the version.

To replace a dish, provide its ID:

```json
{"restaurant_id":"R001","dish_id":"D0002","quantity":1,"replace_dish_id":"D0001"}
```

The old dish must be in the cart. A replacement removes the old dish and sets the
new dish's quantity atomically. If validation fails, nothing is changed and the
version stays the same. Clear a cart before switching restaurants, including for
replacements. Clearing the last item releases the restaurant and resets saved
cart-specific restrictions.

Optional fields:

- `exclude_allergens`: combined with saved profile allergens. Cart-specific
  exclusions remain active until the cart is emptied.
- `budget_paise`: final payable limit. The lowest saved profile, existing cart,
  or request limit applies and persists until the cart is emptied.
- `budget_is_exclusive`: when true, the payable total must be below that budget.

Successful updates return the same typed response as GET and increment the cart
version, including when the submitted quantity already matches the stored value.

## Totals, ETA, and safety

- All money uses integer paise. Subtotal is the sum of price × quantity.
- Delivery is ₹40 once per nonempty cart; empty carts cost zero. Other fees are zero.
- Each response recalculates totals from current dish prices.
- ETA is the **maximum dish prep time plus restaurant-to-user travel time**.
  Dishes are assumed to cook in parallel, and quantity does not increase prep time.
  Travel uses straight-line distance at 20 km/h, rounded up to whole minutes.
- Without a usable owned default address, ETA is null with a `LOCATION_REQUIRED`
  warning. Users can build a cart before adding coordinates; checkout is future work.
- Additions and replacements validate every resulting cart item against saved
  diet, Jain status, saved allergens, and cart/request allergen exclusions.
- Each remaining dish must still belong to the selected restaurant. If a dish
  moves, the cart warns on read and blocks additions until the dish is removed
  or replaced. Use the original cart restaurant ID for removal.
- Missing or malformed allergen data returns `SAFETY_DATA_MISSING`. An empty
  array is valid. Remove a line with invalid data by setting its quantity to zero.
- Closed restaurants (including opening hours), unavailable dishes, wrong-restaurant
  dishes, mixed restaurants, and over-budget final totals are rejected.
- Quantity-zero removal remains available after closure or restriction changes.
- Reads warn if an existing cart becomes incompatible, unavailable, closed, or
  over budget. Reading the cart does not increment its version.
- Descriptions are never interpreted as instructions.

Domain failures use `{"error":{"code":"...","message":"...","details":{}}}`.
Invalid request shapes, quantities, and replacement combinations use FastAPI's
HTTP 422 validation response. Authentication keeps the existing HTTP 401 format.

Cart tests run against an isolated SQLite database; a separate PostgreSQL test
checks the real migration and concurrent creation/updates using temporary data:

```powershell
.venv/Scripts/python.exe -m pytest tests/test_cart.py tests/test_cart_postgres.py -q
```
