# Restaurant search and menus

Both endpoints require `Authorization: Bearer <token>`. Saved diet and allergen
restrictions always apply; request filters can narrow them. Description text is
display data and never controls filtering or changes application state.

## Search

`GET /api/restaurants/search`

| Query parameter | Meaning |
| --- | --- |
| `city` | Case-insensitive exact city; defaults to the saved profile city |
| `cuisine` | Case-insensitive exact cuisine |
| `query` | Case-insensitive substring in restaurant or dish name |
| `diet` | `veg`, `jain`, `eggetarian`, `nonveg`; intersects the saved diet |
| `exclude_allergens` | Repeat for multiple exclusions; combined with saved allergens |
| `min_price_paise`, `max_price_paise` | Inclusive individual dish price range |
| `max_total_paise` | Inclusive single-dish payable budget, including delivery |
| `max_total_exclusive_paise` | Exclusive payable budget; cannot combine with `max_total_paise` |
| `min_rating` | Minimum restaurant rating, 0–5 |
| `min_spice_level`, `max_spice_level` | Inclusive dish spice range, 0–5 |
| `open_only` | Defaults to `true`; `false` includes both open and closed restaurants |
| `is_open` | Explicit `true` or `false`; takes precedence over `open_only` |
| `max_delivery_minutes` | Maximum estimated delivery time; requires saved coordinates |
| `limit` | Matching restaurants to return, 1–50; applied after dish filters |

All money parameters use integer paise: `30000` means ₹300. Search applies the
saved default budget as well; a request cannot raise it. Current delivery fee is
₹40 (`4000` paise), with no other fees. Each returned `final_total_paise` is for
one unit of that dish plus this fee, rather than a quote for a multi-item cart.

Example:

```text
/api/restaurants/search?city=Bengaluru&diet=veg&exclude_allergens=peanut&exclude_allergens=dairy&max_total_paise=30000&max_spice_level=2
```

The typed response contains `restaurants`, each with restaurant details and
`matching_dishes`. Each match contains the full `dish`,
`estimated_delivery_minutes`, and `final_total_paise`.

No matches returns HTTP 200 with `{"restaurants":[],"location_required":false}`.
Search only recommends available dishes with known structured safety data.

## Menu

`GET /api/restaurants/{restaurant_id}/menu`

The existing `/{restaurant_id}/dishes` endpoint remains an alias. Optional `diet`
and repeated `exclude_allergens` narrow the saved restrictions. Responses include
restaurant details plus `dishes`, with price in paise, veg type, Jain status,
spice level, allergens, preparation time, rating, and availability. Unavailable
dishes may appear in menus with `available: false`, but are excluded from search.
Closed menus remain accessible. Missing restaurants return HTTP 404 with
`error.code: RESTAURANT_NOT_FOUND`.

## Opening hours and ETA

Search and menu `is_open` combines the stored operational flag with opening hours
in India time (UTC+05:30). Opening is inclusive and closing exclusive.
`18:00–02:00` crosses midnight; equal boundaries mean 24 hours. Invalid hours
fail closed. The clock is checked once per restaurant; this does not reserve availability.

ETA uses the authenticated user's owned default address coordinates:

```text
distance = Haversine great-circle distance, Earth radius 6371 km
travel minutes = ceil(distance / 20 km/h * 60)
ETA = dish prep_minutes + travel minutes
```

These are deterministic estimates, without live traffic or road routing. Without
usable saved coordinates, ordinary search still works and returns null ETAs with
`location_required: true` when matches need a location. An ETA-filtered request
instead returns HTTP 422 with `error.code: LOCATION_REQUIRED`. Save an address
with latitude and longitude through the existing profile address API and select
it as default. City alone is never used to invent normal-user coordinates.

Missing city returns `CITY_REQUIRED`; missing profile returns `PROFILE_NOT_FOUND`.
Invalid query values or reversed ranges return FastAPI validation errors with
HTTP 422. Existing authentication errors keep their current format.
