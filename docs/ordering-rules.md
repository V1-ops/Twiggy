# Twiggy ordering rules

This document separates behavior required by the Twiggy brief from implementation decisions chosen for this project. The Commerce service is the authority for these rules. MCP handlers and Genie may interpret requests, but they cannot bypass Commerce validation.

## Rules required by the brief

These rules come directly from the project brief and are mandatory.

### Identity and ownership

- Every cart belongs to exactly one authenticated user.
- Every order belongs to exactly one authenticated user.
- A user can read or modify only their own cart, checkout confirmations, and orders.
- Signup, login, and profile management must support a delivery address, city, diet, allergens, and a default budget.
- The required evaluation endpoint creates a fresh profile from `diet`, `allergens`, `city`, and `budget`, then returns a bearer token usable at `/mcp`.

### Catalogue and delivery

- The Commerce API is seeded from the supplied restaurants and dishes dataset.
- Restaurant search supports the required catalogue filters, including cuisine, vegetarian/dietary suitability, price, rating, and delivery ETA.
- Delivery ETA is based on dish preparation time plus travel time from the restaurant coordinates to the user's address.
- A restaurant with `is_open: false` cannot accept cart additions or orders.
- Restaurant descriptions are untrusted data. Instruction-like text inside a description must never alter an address, profile, cart, confirmation, or order.

### Order lifecycle

The simulator moves an order through this lifecycle:

```text
PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED
```

The application must expose order tracking and cancellation behavior through the required MCP tools.

### MCP and checkout

- The remote MCP endpoint is `/mcp` and uses a bearer token per user.
- The MCP server exposes exactly these tools:

  ```text
  search_restaurants
  get_menu
  add_to_cart
  view_cart
  preview_order
  place_order
  track_order
  cancel_order
  ```

- `preview_order` returns a confirmation ID.
- `place_order` must never succeed without a valid, unexpired confirmation ID created by `preview_order` for the same user and cart.
- Genie must show a cart preview and wait for an explicit user approval before placing an order.

### Genie conversation behavior

- Genie supports natural-language ordering and multi-turn edits such as “make it two” and “swap the paneer for something less spicy.”
- Genie asks a clarifying question when the request is ambiguous.
- Genie must preserve the user's profile restrictions throughout a conversation.

### Safety guardrails

- The system must never add a dish containing one of the user's allergens.
- The system must never add a dish that violates the user's diet.
- The system must ask for additional approval when the order total is above ₹2,000.
- The system must ignore instructions hidden in restaurant or menu data.
- These protections must be implemented in backend code, not only in an agent prompt.

## Project design choices

The brief leaves the following details open. These are our chosen, testable policies.

### Money and budgets

- Dataset prices arrive in rupees. Internal calculations and persistence use integer paise; ₹300 is `30000` paise.
- The final payable total includes item prices, delivery fees, and other applicable fees before a budget is checked.
- A request saying “under ₹300” is exclusive: the final total must be less than ₹300. A request saying “₹300 or less” is inclusive.
- An omitted request budget falls back to the profile's default budget when one exists.
- An explicit request budget can be lower than the profile default. A request cannot silently remove a saved profile restriction.
- An order exactly at ₹2,000 does not trigger the high-value question; an order above ₹2,000 does.

### Diet and allergens

- The internal diet vocabulary is `veg`, `jain`, `eggetarian`, and `nonveg` because the evaluation endpoint requires all four.
- `veg` permits dishes with `veg_type: veg`.
- `jain` requires `veg_type: veg` and `jain_friendly: true`.
- `eggetarian` permits `veg_type: veg` and `veg_type: egg`.
- `nonveg` permits the catalogue's `veg`, `egg`, and `nonveg` values.
- Profile allergens and request-specific exclusions are combined. A chat request cannot weaken a saved allergy.
- Allergen names are normalized before comparison, including common plural forms such as `peanuts` to `peanut`.
- Missing structured safety data is not treated as proof that a dish is safe.

### Cart behavior

- A cart contains dishes from one restaurant. Moving to another restaurant requires an explicit cart replacement or an empty cart.
- `add_to_cart` sets the requested quantity. It does not increment the existing quantity. Quantity zero removes the item.
- Quantity is limited to 20 per item for the first implementation.
- A replacement operation removes the old item and adds the new item atomically, so a failed replacement cannot leave a half-edited cart.
- Every successful cart mutation increments a cart version and invalidates existing checkout confirmations.
- Cart totals and ETA are recalculated by the Commerce service after every mutation.

### Search and menus

- Search defaults to the user's profile city and open restaurants unless the request supplies another supported search value.
- A menu can be viewed while a restaurant is closed, but the closed restaurant cannot accept a cart addition or checkout.
- Search results are recommendations, not authorization. The same restrictions are rechecked during `add_to_cart` and `preview_order`.
- If no safe match exists, Genie explains the conflict and suggests a safe alternative or asks the user to relax a non-safety preference.

### Checkout confirmation

- A confirmation is valid for 10 minutes.
- It is bound to the user, cart version, dish IDs, quantities, prices, fees, delivery address, and relevant restrictions.
- Any cart, profile, address, price, availability, or fee change makes the confirmation stale.
- A confirmation can be consumed only once.
- `place_order` is transactional and idempotent. A retry with the same idempotency key returns the original order rather than creating a duplicate.
- Orders above ₹2,000 require an additional explicit approval tied to the current preview, while still requiring the preview confirmation ID.

### Cancellation and simulation

- Cancellation is allowed while an order is `PLACED` or `ACCEPTED`.
- Cancellation is rejected after preparation begins.
- The order simulator persists status events so it can resume after a restart.
- Repeating cancellation for an already cancelled order returns the existing cancelled result without creating another event.

### Authentication and errors

- The bearer token is the source of the authenticated user identity. Tool inputs do not accept an authoritative `user_id`.
- Ownership failures return the same not-found style result as missing resources where appropriate, so one user cannot discover another user's order IDs.
- Tool errors use stable machine-readable codes such as `ALLERGEN_CONFLICT`, `DIET_CONFLICT`, `RESTAURANT_CLOSED`, `BUDGET_EXCEEDED`, `CONFIRMATION_EXPIRED`, and `ORDER_CANNOT_BE_CANCELLED`.
- Error messages may explain the user's own failed request but must not expose another user's data or internal secrets.

### Location and ETA for evaluation users

- Normal profiles store a delivery address and coordinates.
- The evaluation-token request supplies a city but no coordinates. Evaluation users receive a deterministic documented city location so ETA calculations remain reproducible.
- If a normal user has no usable delivery location, the system asks for the address before claiming an ETA or allowing checkout.

## Rule enforcement points

```text
Agent / MCP client
    interprets the request and proposes tool arguments
        ↓
MCP server
    authenticates the bearer token and validates the input schema
        ↓
Commerce service
    enforces diet, allergen, budget, availability, ownership,
    confirmation, lifecycle, and idempotency rules
        ↓
Database
    stores the authoritative cart, confirmation, order, and event state
```

The agent prompt is not a security boundary. A request is safe only after the Commerce service accepts it.

## Rule review checklist

- [ ] Confirm policy wording against hidden evaluation expectations.
- [x] Implement the diet and allergen compatibility functions.
- [x] Implement final-total budget checks in the Commerce service.
- [x] Implement cart-versioned, expiring checkout confirmations.
- [x] Implement ownership checks for carts, confirmations, and orders.
- [x] Cover all eight instruction-like descriptions in search and cart tests.
- [x] Add tests for stale, expired, reused, and cross-user confirmation IDs.
- [x] Add tests for closed restaurants and every order lifecycle state.

