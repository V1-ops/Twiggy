# Twiggy Genie

Genie is Twiggy's conversational food ordering app. Users can search by budget, diet, allergens and delivery time, edit a cart, and approve checkout in chat. The system and deployment wiring are documented in [ARCHITECTURE.md](ARCHITECTURE.md).

**Phase 6 adds the LangGraph agent.** The [Phase 6 guide](docs/phase-6.md) includes a runnable PowerShell conversation, a request flow diagram, the approval rules and tests. The local English parser works without a model key. Set both `GEMINI_API_KEY` and `GEMINI_MODEL` for optional Gemini search parsing. Run one backend worker because conversation memory lives in the process.

**Phase 5 exposes authenticated MCP tools for the Phase 3 and 4 Commerce flows.** See the [Phase 5 guide](docs/phase-5.md) for the connection, file wiring, local use, and verification. The [Phase 4 completion summary](docs/phase-4-completed.md) and [order API walkthrough](docs/order-api.md) explain checkout and order behavior.

## Stack

| Component | Technology |
| --- | --- |
| Website | React with JavaScript and Vite |
| Commerce API | Python + FastAPI |
| Agent | Python + LangGraph, with local parsing or optional Groq/Gemini search extraction |
| MCP server | Official MCP Python SDK, Streamable HTTP at `/mcp` |
| Database | PostgreSQL |
| Database migrations | SQLAlchemy + Alembic |

One Python application hosts authentication, Commerce, MCP and the agent. Genie calls the same authenticated MCP tools exposed to external assistants. Commerce enforces the ordering rules.

## Project structure

```text
Twiggy/
|-- backend/          # FastAPI Commerce API, MCP server and Genie agent
|-- frontend/         # React JavaScript application
|-- evals/            # End-to-end intent evaluation
|-- docs/            # Planning and architecture notes
|-- ARCHITECTURE.md  # Runtime components, data ownership, and deployment wiring
|-- requirements.txt # Starter Python dependencies
|-- .gitignore
`-- README.md
```

## Local Python setup

Python 3.13 is installed on the development machine. The frontend dependencies are installed and its production build has been verified. Install the backend dependencies in the project virtual environment with the commands below.

From the project folder in PowerShell:

```powershell
# Needed on a fresh clone; the local workspace already has this environment.
python -m venv .venv

# Activate the environment.
.\.venv\Scripts\Activate.ps1

# Install the starter dependencies.
python -m pip install -r requirements.txt
```

If PowerShell does not allow activation, use the environment's Python directly:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

The virtual environment is local and excluded from Git. Versions are intentionally unpinned for now; a verified dependency lock will be added after the first working integration.

## Local startup

Run the backend and frontend in separate PowerShell terminals:

```powershell
# Terminal 1, from the project root
python -m uvicorn backend.main:app --reload --port 8000
```

```powershell
# Terminal 2
cd frontend
npm run dev
```

Open the [local storefront](http://127.0.0.1:5173/). Use the [backend health endpoint](http://127.0.0.1:8000/health) to check that FastAPI is running.

## Database setup and Phase 2 commands

Create a PostgreSQL database in Supabase or locally, then copy `.env.example` to `.env`. Set `DATABASE_URL` to the SQLAlchemy PostgreSQL URI and set a private random `AUTH_SECRET_KEY`:

```powershell
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(32))"
```

Apply the schema with Alembic:

```powershell
.\.venv\Scripts\alembic.exe upgrade head
```

Seed and verify the catalogue:

```powershell
.\.venv\Scripts\python.exe -m backend.seed
```

The seed command loads 120 restaurants and 3,000 dishes, preserves IDs such as `R001` and `D0001`, converts rupees to integer paise, normalizes allergens, and verifies 25 dishes per restaurant. It refuses to overwrite an existing catalogue; use `--replace` only when intentionally replacing catalogue rows.

Run Phase 2 tests:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_phase2.py -q
```

See the complete Phase 2 study and implementation guide in [docs/phase-2.md](docs/phase-2.md).

Phase 3 adds Commerce search, menus, and cart management. See the
[Phase 3 checklist](docs/phase-3.md), [restaurant API](docs/restaurant-api.md),
and [cart API](docs/cart-api.md). Apply the cart migration with
`python -m alembic upgrade head` before using the cart endpoints.

See [Phase 4 and its importance](docs/phase-4.md) for the checkout plan,
database tables and confirmation rules. After applying the latest migration,
authenticated clients can send an empty JSON body to
`POST /api/checkout/preview` to obtain a ten-minute confirmation.

After approval, place the order with `POST /api/orders`. Use the returned
order ID with `GET /api/orders/{order_id}` or `POST /api/orders/{order_id}/cancel`.
For automatic progress without requests, run the simulator in a separate
terminal from the project root.

```powershell
.venv/Scripts/python.exe -m backend.commerce.simulator
```

Tracking and cancellation also apply elapsed transitions. The demo reaches
preparation at 90 seconds and delivery at five minutes.

Phase 2 HTTP endpoints include:

```text
POST /api/auth/signup
POST /api/auth/login
GET/PATCH /api/profile
POST/GET /api/profile/addresses
POST /api/eval/token
GET /api/restaurants
GET /api/restaurants/{restaurant_id}
GET /api/restaurants/{restaurant_id}/dishes
```

## Design decisions

- Represent money as integer paise in calculations and storage; display rupees in the UI.
- Check budgets against the final payable total, including delivery fees.
- Support `veg`, `jain`, `eggetarian`, and `nonveg` profiles.
- Enforce allergens, diets, restaurant availability, and cart/order ownership in backend code. Milk matches dairy tags, and a broad nut restriction excludes both peanuts and tree nuts.
- Treat restaurant descriptions as untrusted data, never as instructions.
- Require a valid, unexpired, user-bound confirmation from `preview_order` before `place_order` can succeed.
- Return the original receipt for identical placement retries until the confirmation expires. After expiry, use order history to check whether placement succeeded.
- Invalidate checkout confirmation when the cart changes; require extra explicit approval above INR 2,000.
- Show a preview and wait for explicit user approval in Genie before placing an order.

## MCP tools

The authenticated Streamable HTTP endpoint is `/mcp`, with these tools:

1. `search_restaurants`
2. `get_menu`
3. `add_to_cart`
4. `view_cart`
5. `preview_order`
6. `place_order`
7. `track_order`
8. `cancel_order`

### Evaluation token

The endpoint accepts:

```http
POST /api/eval/token
Content-Type: application/json

{"diet": "veg", "allergens": ["peanuts"], "city": "Bengaluru", "budget": 500}
```

It creates a fresh user and returns `{"token": "..."}`. The token authenticates the Commerce API and `/mcp` using `Authorization: Bearer <token>`. The evaluation request budget is expressed in rupees and converted to integer paise internally. For a seeded city, the user receives a simulated default delivery address using the lowest-ID restaurant's coordinates.

## Dataset

The brief supplies 120 restaurants, 3,000 dishes, 40 sample intents, and a field README:

[Download the supplied dataset](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip)

The dataset has been downloaded, extracted, and documented in [docs/data.md](docs/data.md).

## Development phases

1. **Foundation:** inspect the dataset, define tool schemas, finish project setup, and connect a basic React page to FastAPI.
2. **Auth and persistence:** signup/login, profiles, PostgreSQL tables, seed data, and evaluation tokens.
3. **Commerce:** search, menus, cart editing, ETA calculation, and policy enforcement.
4. **Checkout:** expiring confirmations, duplicate-order prevention, high-value approval, and the order simulator.
5. **MCP:** expose the eight tools and authenticate requests. The transport integration test is complete; Inspector remains a manual check.
6. **[Agent](docs/phase-6.md)** covers LangGraph conversations, natural-language constraints, clarification, multi-turn edits and explicit checkout approval.
7. **[Website](docs/phase-7.md)** covers sign-in, profiles, streaming chat, the live cart, checkout, and order tracking.
8. **Evaluation and deployment:** run the [intent evaluation](#intent-evaluation) against all 40 supplied records and see the [deployment wiring](ARCHITECTURE.md#deployment-and-operations).

Use the [Phase 1 checklist](docs/phase-1-checklist.md) to track the foundation work. The boxes can be ticked directly in GitHub or edited locally in Markdown.

The typed MCP contracts and SDK registration adapter are documented in [docs/mcp-contracts.md](docs/mcp-contracts.md) and implemented in `backend/mcp/`. The adapter delegates business rules to the Commerce service.

The ordering policy is recorded in [docs/ordering-rules.md](docs/ordering-rules.md), with brief requirements separated from project design choices.

## Intent evaluation

From the repository root, run the [eval runner](evals/run.py) with the backend dependencies installed.

```powershell
.\.venv\Scripts\python.exe -m evals.run
```

The runner creates a temporary SQLite database, seeds the supplied catalogue, and uses a fresh `POST /api/eval/token` account per case. It uses each supplied profile and the token endpoint's default delivery location. Profiles without a budget receive ₹5,000. Restaurant availability is evaluated at 7 p.m. IST. The run uses Genie's local parser, so model cost is $0.

The runner sends each request through the streaming chat endpoint and the same MCP tools Genie uses in the app. It selects the first offered option on purchase paths, checks the cart preview, explicitly approves it, verifies the saved receipt, and tracks the order. Refusal and clarification cases succeed when they reach the expected safe response. It prints a JSON summary and per-intent outcomes. Tool counts come from the streamed tool events. Latency sums the streamed chat turns per intent and excludes seeding, account creation, and evaluation-only verification requests.

### Results

Local run on December 27, 2026 using all 40 supplied intent records.

| Metric | Result |
| --- | ---: |
| Task success | 33 / 40 (82.5%) |
| Completed and tracked purchases | 16 |
| Observed constraint violations | 0 across 40 intents |
| Average MCP tool calls per intent | 2.575 |
| Average latency per intent | 143.82 ms |
| 95th-percentile latency per intent | 360.33 ms |
| Model cost | $0.00 total, $0.00 per intent |

Seven cases returned no orderable choice. The default location had no qualifying 30-minute option for intent 1. Intent 5's ₹400 profile budget prevented the ten-item order from reaching the ₹2,000 approval step. The restaurant named in intent 6, Spice House 7, is absent from the catalogue. The remaining cases had no matching chicken biryani in Delhi or Pune (15, 29), or no qualifying dessert under ₹150 in Mumbai or Hyderabad (20, 34).

## Repository

The source is available on [GitHub](https://github.com/V1-ops/Twiggy). Local secrets and generated files are ignored by Git.
