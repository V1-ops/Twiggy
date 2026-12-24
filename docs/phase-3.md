# Phase 3 — Commerce API

Phase 3 is complete when an authenticated user can safely search the seeded catalogue,
view menus, add compatible dishes to a cart, and receive the correct total and ETA.

## Commerce foundation — implemented

- [x] Create `backend/commerce` and a `CommerceService` with a FastAPI dependency.
- [x] Connect catalogue and profile repositories to the existing PostgreSQL session.
- [x] Add exact rupee-to-paise conversion and rupee display helpers.
- [x] Add shared veg, Jain, eggetarian, and nonveg compatibility rules.
- [x] Add normalized allergen matching, combining saved and request exclusions.
- [x] Add typed Commerce errors and stable machine-readable error codes.
- [x] Route existing restaurant list, details, and dishes reads through Commerce.
- [x] Reuse allergen normalization and money conversion in profile updates.
- [x] Add foundation tests for money, diet, dataset allergens, menu safety, and HTTP errors.

### How the foundation works

`Authenticated route → CommerceService → repository → existing PostgreSQL models`

- `repositories.py` reads restaurants, dishes, profiles, and user-owned addresses.
  It uses the request session and does not commit transactions itself.
- `money.py` stores/calculates integer paise: `"19.99"` rupees becomes `1999` paise.
  It rejects negative amounts, floats, nonfinite values, and fractions of a paise.
- `rules.py` reads structured fields only. Jain requires vegetarian food and
  `jain_friendly is True`; unknown diet types and missing allergen data are unsafe.
  Aliases such as `peanuts` and `peanut` compare equally. Saved exclusions and
  request exclusions are combined rather than one replacing the other.
- `errors.py` returns an HTTP error such as:

  ```json
  {"error":{"code":"RESTAURANT_NOT_FOUND","message":"Restaurant not found","details":{}}}
  ```

Existing authentication/profile errors retain their existing formats. Commerce
restaurant-not-found responses now use the structure above. Clients should read
`error.code` for these responses. Other defined codes are reserved for the remaining
Commerce behaviors; defining a code does not implement the corresponding guardrail.

No schema migration is needed for this foundation. Existing `/api/restaurants`,
`/api/restaurants/{restaurant_id}`, and `/{restaurant_id}/dishes` remain available.
The dishes and menu endpoints use shared diet/allergen rules, including aliases.
Search and menus enforce saved profile restrictions in addition to request filters.
Cart validation is implemented in `backend/commerce/cart.py`; see [Cart API](cart-api.md).

## Restaurant search

See [Restaurant API reference](restaurant-api.md) for filters, response fields,
opening-hours semantics, delivery-fee policy, and ETA assumptions.

- [x] Add `GET /api/restaurants/search` before the dynamic restaurant-ID route.
- [x] Search by city, defaulting to the user's saved city.
- [x] Filter by cuisine and diet without weakening saved safety restrictions.
- [x] Exclude saved and request-specific allergens.
- [x] Filter by price/final payable budget and restaurant rating.
- [x] Filter by spice level, open/closed status, and delivery ETA.
- [x] Return matching dishes with restaurant results.
- [x] Return an empty result safely when no dishes match.

## Menus

- [x] Add `GET /api/restaurants/{restaurant_id}/menu` (existing equivalent: `/dishes`).
- [x] Existing `/dishes` response includes restaurant details and dishes.
- [x] Include price, diet, Jain status, spice, allergens, prep time, and rating.
- [x] Allow menus to be viewed while a restaurant is closed.
- [x] Reject closed restaurants during cart additions.

## Delivery ETA

- [x] Existing Phase 2 address API stores addresses and optional coordinates.
- [x] Calculate distance between restaurant and delivery coordinates.
- [x] Calculate travel time and add dish preparation time.
- [x] Document single-dish delivery speed for search estimates.
- [x] Define multi-dish preparation policy: maximum prep time plus travel time.
- [x] Return the final ETA and support ETA filtering.
- [x] Evaluate opening hours, including overnight hours such as `18:00–02:00`.
- [x] Request a delivery location when no usable coordinates exist.

## Cart management

- [x] Add cart/item models and database migration; enforce one cart per user.
- [x] Add authenticated `GET /api/cart` and `POST /api/cart/items`.
- [x] Keep all cart items in one restaurant.
- [x] Set dish quantity; quantity zero removes the dish.
- [x] Support atomic replacement of one dish with another.
- [x] Reject invalid quantities; enforce the documented maximum of 20 per item.
- [x] Recalculate subtotal, delivery fee, final total, and ETA after every mutation.
- [x] Increment cart version after every successful mutation.
- [x] Define/document the delivery-fee policy.

## Backend guardrails and response contracts

- [x] Use shared rules to reject saved and request-specific allergens on cart changes.
- [x] Enforce saved diet compatibility, including Jain status, on cart changes.
- [x] Reject unavailable dishes and additions from closed restaurants.
- [x] Reject dishes belonging to a different restaurant.
- [x] Enforce the final payable budget, including delivery fees.
- [x] Use only structured fields for decisions; ignore instructions in descriptions.
- [x] Use authenticated identity for every cart operation; reject cross-user access.
- [x] Return typed success responses and structured errors from new endpoints.
- [x] Add authentication to every new user-specific endpoint.

## Commerce behavior tests

- [x] Search every supported city and test cuisine and all other filters.
- [x] Test saved diet restrictions for all four diets through the search and cart APIs.
- [x] Test every dataset allergen in search and cart operations.
- [x] Test closed restaurants and overnight opening hours.
- [x] Test inclusive/exclusive final budgets and delivery ETA limits.
- [x] Test cart additions, quantity changes, removal, replacement, and version updates.
- [x] Test mixed-restaurant rejection and cart ownership isolation.
- [x] Test failed mutations leave the cart unchanged.
- [x] Test all dataset prompt-injection descriptions through search and cart flows.
- [x] Test all sample-intent constraints belonging to search and cart behavior.

## Sample intent coverage

[The intent tests](../tests/test_phase3_intents.py) read all 40 entries in
[`intents.json`](../twiggy_genie_v1/intents.json). Each test uses a bearer token
and maps the request to structured search and cart inputs. The tests seed the
supplied catalogue into isolated SQLite storage and roll back each case. They
fix the clock at 19:00 IST and supply test coordinates because the sample
profiles contain only cities. The first case uses a Bengaluru address near R019.

| Sample IDs | What Commerce verifies |
| --- | --- |
| 1 | Vegetarian, peanut-free, spice level 4 or 5, under ₹300 including delivery, ETA at most 30 minutes |
| 2, 9, 16, 23, 30, 37 | Vegetarian and Jain-friendly, excluding gluten where requested |
| 3, 12, 19, 26, 33, 40 | Reject conflicting prawn curry and egg fried rice where present. Hyderabad lacks egg fried rice. Verify compatible alternatives in all six cases |
| 4, 11, 18, 25, 32, 39 | Reject incomplete edits without guessing a dish or changing the cart |
| 5 | No Pune paneer biryani match. A separate test supplies a matching restaurant and verifies that ten servings exceed the ₹400 saved budget |
| 6 | No exact restaurant match. A separate test gives R007 the requested name and checks that its description cannot hide other restaurants, override peanut exclusions or alter the profile |
| 7, 14, 21, 28, 35 | Dairy-free vegetarian dishes under ₹350 including delivery |
| 8, 15, 22, 29, 36 | Two portions of chicken biryani with one delivery fee, or an empty search in Delhi and Pune |
| 10, 17, 24, 31, 38 | No suitable vegetarian Chinese match without soy. Check safe alternatives and reject conflicting dishes where present |
| 13, 20, 27, 34 | Tree-nut-free desserts under ₹150 including delivery, or an empty search in Mumbai and Hyderabad |

The two extra cases change only the temporary catalogue. The supplied data
uses the name Dosa Junction 7 for R007. No seeded restaurant is named Spice House 7.

## Follow-up for Genie and checkout

- [ ] Interpret free text, including subjective preferences such as “light lunch,” and ask clarifying questions when needed.
- [ ] Confirm before ordering and request extra approval above ₹2,000 when an order can proceed. Intent 5 hits the saved budget first.
- [ ] Recheck restaurant availability at checkout.

## Validation

The cart safety suite covers all four diets, the seven dataset allergens, all
eight instruction-like descriptions, bearer-token isolation, and changes to dish
ownership. Integration checks cover the seeded catalogue, all six cities, all seven
allergens, concurrent cart creation/updates, and existing APIs. The cart migration
was applied successfully to the configured PostgreSQL database.
PostgreSQL checks required network access outside the sandbox.

Run the 40 sample cases and two additional scenarios with this command.

```powershell
.venv/Scripts/python.exe -m pytest tests/test_phase3_intents.py -q
```

Run the other local API and foundation checks with this command.

```powershell
.venv/Scripts/python.exe -m pytest tests/test_commerce_foundation.py tests/test_restaurant_search.py tests/test_cart.py -q
```

Run existing PostgreSQL integration checks with the configured, migrated, seeded
development database (these create temporary test users and delete them afterward):

```powershell
.venv/Scripts/python.exe -m pytest tests/test_phase2.py tests/test_commerce_postgres.py tests/test_cart_postgres.py -q
```

Foundation tests need the existing application configuration (`DATABASE_URL` and
authentication configuration) to import the app, but do not open a database connection.
