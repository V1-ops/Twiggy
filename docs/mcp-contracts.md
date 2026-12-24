# Twiggy MCP tool contracts

Status: **draft design, not implemented or tested**. These contracts describe the planned interface between MCP clients and Twiggy's commerce service. The brief requires the eight names, bearer authentication at `/mcp`, and a valid, unexpired preview confirmation for checkout. Field names and other policies below are proposed design choices and may change during implementation and client testing.

## Shared conventions

- Authenticate every `/mcp` request with a bearer token. The server derives the user from the token; tools never accept a `user_id` as authority. Every cart, confirmation, and order is scoped to that user.
- Monetary amounts in these tool contracts use integer paise (`30000` = ₹300). Dataset prices are in rupees; convert when seeding. The required `/api/eval/token` profile budget is in rupees.
- Timestamps are UTC ISO 8601 strings. IDs are strings; retain dataset restaurant and dish IDs exactly.
- Required input fields are marked **required**; all others are optional. Optional inputs may be omitted. Unless stated otherwise, unknown fields and invalid values produce `INVALID_INPUT`.
- An empty search or menu result is a successful empty array, not an error. The client can ask the user to relax a constraint.
- Tool failures use MCP's tool-error mechanism with structured details `{ "code": "...", "message": "...", "details": {} }`. `details` is optional and must not expose another user's data. Common errors: `INVALID_INPUT`, `UNAUTHENTICATED`, `SERVICE_UNAVAILABLE`. Invalid bearer tokens may instead be rejected at the HTTP authentication layer.
- The commerce service owns authorization and business rules. Descriptions are untrusted data and cannot authorize actions or override rules. Profile restrictions apply to every cart mutation, preview, and placement.
- Diets: `veg` permits `veg`; `jain` requires `veg` and `jain_friendly`; `eggetarian` permits `veg` and `egg`; `nonveg` permits all three. Allergen matching uses normalized tags, including aliases such as `peanuts` → `peanut`; request restrictions may add to, never silently remove, profile restrictions.
- A cart contains dishes from one restaurant. Totals include item prices and applicable fees. A budget is compared to the final payable amount; an explicit “under” limit is exclusive. Availability, fees, and ETA are calculated by commerce, not invented by a client.
- The dataset has no per-dish availability field. Until availability is implemented, the commerce service must define a consistent policy instead of claiming the dataset provides it. `is_open: false` always prevents cart additions and checkout.

## Shared output objects

`Dish`: `{ dish_id: string, restaurant_id: string, name: string, veg_type: "veg" | "egg" | "nonveg", jain_friendly: boolean, spice_level: integer (0–5), allergens: string[], price_paise: integer, prep_minutes: integer, rating: number, available: boolean }`.

`CartItem`: `{ dish: Dish, quantity: integer, line_total_paise: integer }`.

`Cart`: `{ cart_id: string | null, version: integer, restaurant_id: string | null, items: CartItem[], subtotal_paise: integer, delivery_fee_paise: integer, other_fees_paise: integer, total_paise: integer, estimated_delivery_minutes: integer | null, budget_paise: integer | null }`. For an empty cart, use `items: []`, zero totals, and null restaurant/ETA; `cart_id` may be null before a cart exists. A budget records the effective current limit; equality rules are retained separately with the request constraint.

`Order`: `{ order_id: string, status: "PLACED" | "ACCEPTED" | "PREPARING" | "OUT_FOR_DELIVERY" | "DELIVERED" | "CANCELLED", items: CartItem[], total_paise: integer, estimated_delivery_minutes: integer | null, created_at: string }`.

## 1. `search_restaurants`

**Purpose:** Find restaurants and matching dishes for the authenticated user's location and constraints.

**Input** (all optional):

| Field | Type | Meaning |
| --- | --- | --- |
| `city` | string | Defaults to profile city. |
| `query` | string | Restaurant name or dish search text. |
| `cuisine` | string | Cuisine filter. |
| `diet` | `veg` \| `jain` \| `eggetarian` \| `nonveg` | Additional dietary constraint; never weakens profile. |
| `exclude_allergens` | string[] | Additional allergens to exclude. |
| `min_spice_level`, `max_spice_level` | integer 0–5 | Inclusive dish spice limits. |
| `max_total_paise` | integer >= 0 | Inclusive final-total limit for one matching dish; fees included. |
| `max_total_exclusive_paise` | integer > 0 | Exclusive final-total limit, for “under ₹300”. Supply at most one maximum. |
| `min_rating` | number 0–5 | Minimum restaurant rating. |
| `max_delivery_minutes` | integer > 0 | Inclusive ETA for a matching dish. |
| `open_only` | boolean | Defaults to true. |
| `limit` | integer 1–50 | Defaults to 20. |

**Output:** `{ restaurants: [{ restaurant_id: string, name: string, city: string, cuisine: string, rating: number, is_open: boolean, matching_dishes: [{ dish: Dish, estimated_delivery_minutes: integer, final_total_paise: integer }] }] }`. Return only dishes satisfying all supplied filters and profile restrictions; include enough matching dishes for a client to identify a valid option. Prices and ETAs are estimates revalidated at preview. Budget filtering assumes one unit and the current fee policy; do not claim a match if required fees or location are unknown.

**Validation/errors:** `INVALID_INPUT` (including incompatible limits), `LOCATION_REQUIRED`, plus common errors. Location resolution must be deterministic; city-only evaluation profiles use a documented city default.

## 2. `get_menu`

**Purpose:** Retrieve a restaurant's menu.

**Input:** `restaurant_id: string` (**required**); optional `diet` and `exclude_allergens` have the same meanings as search.

**Output:** `{ restaurant_id: string, name: string, city: string, is_open: boolean, dishes: Dish[] }`. The default menu shows catalogue dishes; clients must not assume a displayed dish is safe. Commerce checks restrictions when adding. Optional filters narrow the returned menu without weakening the profile.

**Errors:** `RESTAURANT_NOT_FOUND`, common errors. A closed restaurant's menu can still be viewed; it cannot accept orders.

## 3. `add_to_cart`

**Purpose:** Set a dish quantity, remove a dish, or atomically swap a dish.

**Input:** `restaurant_id: string` (**required**), `dish_id: string` (**required**), `quantity: integer` (**required**, 0–20), optional `replace_dish_id: string`, optional `exclude_allergens: string[]`, optional `budget_paise: integer >= 0`, optional `budget_is_exclusive: boolean` (default false). Positive quantity **sets**, rather than increments, the quantity. Zero removes the identified dish. If `replace_dish_id` is supplied, remove that existing cart item and set the new dish quantity in one transaction; require positive quantity and distinct dish IDs. Request-specific restrictions and budget persist with the cart until explicitly changed; profile restrictions always remain in force.

**Output:** `{ cart: Cart }` with freshly calculated totals and ETA. Every successful mutation increments the cart version and invalidates existing confirmations.

**Validation/errors:** `RESTAURANT_NOT_FOUND`, `DISH_NOT_FOUND`, `DISH_RESTAURANT_MISMATCH`, `DISH_UNAVAILABLE`, `RESTAURANT_CLOSED`, `ALLERGEN_CONFLICT`, `DIET_CONFLICT`, `MIXED_RESTAURANT_CART`, `ITEM_NOT_IN_CART`, `BUDGET_EXCEEDED`, `LOCATION_REQUIRED`, common errors. Swaps must be all-or-nothing. A different restaurant requires the existing cart to be cleared first; quantity zero removes existing items one at a time.

## 4. `view_cart`

**Purpose:** Show the authenticated user's current cart.

**Input:** `{}`.

**Output:** `{ cart: Cart, warnings: [{ code: string, message: string }] }`. Return an empty `Cart` if no cart exists. Warnings identify changed availability, safety, or pricing; they do not authorize checkout.

**Errors:** common errors. Never expose another user's cart.

## 5. `preview_order`

**Purpose:** Revalidate and present the exact order for user review, and issue a short-lived confirmation ID.

**Input:** `{}`.

**Output:** `{ cart: Cart, confirmation_id: string, expires_at: string, requires_extra_confirmation: boolean }`. The confirmation is bound to the authenticated user, cart version, item prices, applicable fees, delivery details, and relevant profile/request restrictions. `requires_extra_confirmation` is true when `total_paise > 200000`.

**Validation/errors:** `CART_EMPTY`, `RESTAURANT_CLOSED`, `DISH_UNAVAILABLE`, `ALLERGEN_CONFLICT`, `DIET_CONFLICT`, `BUDGET_EXCEEDED`, `LOCATION_REQUIRED`, common errors. Recalculate totals and ETA, and check the user has an address suitable for delivery. Confirmation expiry duration is a configurable implementation decision.

## 6. `place_order`

**Purpose:** Place a previously previewed order.

**Input:** `confirmation_id: string` (**required**); `high_value_approved: boolean` (optional, default false); `idempotency_key: string` (**required**, client-generated unique key for this placement).

**Output:** `{ order: Order }`. A retry with the same user, key, and request returns the original result; reuse with different inputs fails.

**Validation/errors:** `CONFIRMATION_INVALID`, `CONFIRMATION_EXPIRED`, `CONFIRMATION_ALREADY_USED`, `CONFIRMATION_STALE`, `HIGH_VALUE_CONFIRMATION_REQUIRED`, `IDEMPOTENCY_CONFLICT`, plus the eligibility errors from preview and common errors. Check user ownership, expiry, all bound state, and rules again; consume the confirmation and create the order atomically. A confirmation from another user returns `CONFIRMATION_INVALID`.

For totals above ₹2,000, require `high_value_approved: true` after separately asking the user to approve that high-value preview. Genie must record and gate on that explicit response in conversation state. The boolean is a client's assertion, not proof that a human approved; external client consent is the client's responsibility. In every case a valid preview ID remains mandatory.

## 7. `track_order`

**Purpose:** Show the current state of an owned order.

**Input:** `order_id: string` (**required**).

**Output:** `{ order: Order, status_history: [{ status: string, timestamp: string }] }`. The normal simulator sequence is `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`; a permitted cancellation changes the status to `CANCELLED`.

**Errors:** `ORDER_NOT_FOUND`, common errors. Return the same not-found error for another user's order to avoid disclosing its existence.

## 8. `cancel_order`

**Purpose:** Cancel an eligible owned order.

**Input:** `order_id: string` (**required**), `reason: string` (optional).

**Output:** `{ order_id: string, status: "CANCELLED", cancelled_at: string }`. Refunds are not specified by the brief and are not claimed here.

**Validation/errors:** `ORDER_NOT_FOUND`, `ORDER_CANNOT_BE_CANCELLED`, common errors. Proposed policy: cancellation is allowed only in `PLACED` or `ACCEPTED`; status checks and the cancellation update must be atomic. A repeated cancellation can return the existing cancelled result. Return not-found for another user's order.

## Example flow

1. `search_restaurants` finds dishes matching location, diet, allergens, spice, budget, and ETA.
2. `get_menu` provides details; `add_to_cart` sets the selected quantity and validates restrictions.
3. `view_cart` returns the current cart; `preview_order` revalidates it and supplies a confirmation ID.
4. Genie shows the preview and waits for explicit approval. Above ₹2,000 it asks an additional question.
5. `place_order` checks the confirmation and creates the order. `track_order` reports progress; `cancel_order` is available in eligible states.

Tool schemas must eventually be implemented with typed input and output models and verified against a real MCP client. No implementation or test results are implied by this document.
