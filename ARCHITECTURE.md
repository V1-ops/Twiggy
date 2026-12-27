# Twiggy architecture

Twiggy runs a React/Vite storefront, a FastAPI backend, and an order simulator backed by PostgreSQL. The backend hosts both Genie and the Streamable HTTP MCP endpoint. Genie and external MCP clients use the same Commerce services and the same ordering rules.

```mermaid
flowchart LR
    Web["React storefront"]
    Client["External MCP client"]
    Worker["Order simulator"]
    DB[("PostgreSQL")]

    subgraph API["FastAPI backend"]
        Chat["Genie · LangGraph"]
        Rest["Account and Commerce HTTP routes"]
        MCP["Streamable HTTP · /mcp"]
        Commerce["Catalogue, cart, checkout and orders"]
        Chat -->|"MCP calls with the user's bearer token"| MCP
        MCP --> Commerce
        Rest --> Commerce
    end

    Web -->|"POST /api/chat/stream · SSE"| Chat
    Web -->|"Profile, cart and order history"| Rest
    Client -->|"Bearer token"| MCP
    Rest -->|"Accounts and profiles"| DB
    Commerce --> DB
    Worker -->|"Order status and history"| DB
```

## Components

| Component | Responsibility |
| --- | --- |
| [Storefront](frontend/src/App.jsx) | Sign-in, profile and delivery address, chat, visible tool calls, cart preview, and order tracking. The browser consumes Server-Sent Events from `/api/chat/stream`. |
| [Genie](backend/agent/graph.py) | LangGraph routes user turns and keeps conversation state for search options, cart edits, and approval. The local parser works without a provider. Optional Groq or Gemini calls interpret search text only. |
| [MCP adapter](backend/mcp/server.py) | Publishes eight tools with typed schemas. It resolves the bearer token to a user and delegates to the same services used by the HTTP routes. Genie's in-process MCP requests use this same endpoint and authentication path. |
| [Commerce](backend/commerce/) | Searches the catalogue, calculates payable totals and ETAs, validates carts and checkout, and owns order mutations. |
| [Simulator](backend/commerce/simulator.py) | Advances due deliveries independently of frontend requests. Tracking and cancellation also apply elapsed transitions when an order is read. |

## Data and ownership

PostgreSQL stores accounts and profiles, user addresses, restaurant and dish records, carts and cart items, checkout confirmations, and orders with their item snapshots and status history. The seed command loads 120 restaurants and 3,000 dishes and preserves their supplied IDs. SQLAlchemy defines the [data model](backend/models.py), and [Alembic](migrations/) manages schema changes.

Passwords use scrypt. Signed access tokens carry the user identity and an expiration time. The caller's token determines ownership for cart, preview, and order operations. `POST /api/eval/token` creates a fresh account and a simulated address for evaluation or demo use.

Each account has one cart, which holds dishes from one restaurant at a time. Cart updates and placement serialize on the owning user's database row. Order history keeps a copy of the ordered dishes, the payable total, and the delivery address recorded at checkout.

## Ordering rules and checkout

- Search evaluates saved diet and allergen restrictions alongside request filters. Money is stored as integer paise. Budget checks use the payable total, including the delivery fee.
- Restaurant availability uses the seed's open flag and local opening hours. ETA uses prep time and travel time derived from the restaurant and delivery coordinates. Cart ETA uses the longest prep time among its items.
- Commerce enforces restrictions on writes. Milk matches dairy tags, and broad nut restrictions exclude peanuts and tree nuts. Restaurant descriptions remain catalogue data and are excluded from the agent's model prompt and MCP results.
- `preview_order` checks the current cart and saves a confirmation tied to its owner, version, and checkout snapshot. Genie shows the preview and waits for approval. Orders above ₹2,000 require a second explicit approval in Genie. External MCP clients collect that approval before sending the high-value flag.
- `place_order` enforces the ten-minute expiry and rechecks the bound state. Placement consumes the confirmation, saves the order and its first event, and clears the cart in one transaction. An identical retry can retrieve the original receipt until the confirmation expires. The order history remains available afterward.

The lifecycle is `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`. Cancellation is available during `PLACED` and `ACCEPTED`. The demo simulator advances an order through delivery over five minutes. The customer-facing ETA is calculated separately.

## Deployment and operations

| Setting | Purpose |
| --- | --- |
| `DATABASE_URL` | PostgreSQL connection shared by the API, migrations, seed command, and simulator. |
| `AUTH_SECRET_KEY` | Private signing key shared by all API instances that validate the same access tokens. |
| `VITE_API_BASE_URL` | Backend origin baked into the frontend build. Leave it blank when the frontend origin routes `/api` to the backend. |
| `CORS_ORIGINS` | Comma-separated browser origins permitted to call the API when the frontend and backend use separate origins. |
| `MCP_ALLOWED_HOSTS` | Comma-separated deployed MCP Host header values, such as `api.example.com`. Use a hostname with the port if the gateway forwards one. |
| `MCP_ALLOWED_ORIGINS` | Comma-separated origins for MCP requests that send an `Origin` header, such as `https://app.example.com`. |

Apply migrations before running the API and seed a new database once. Serve the storefront build separately or route `/api` and `/mcp` through a gateway. Forward the bearer header, preserve SSE delivery on `/api/chat/stream`, and include the forwarded MCP hostname in the allowlist. Use `GET /health` for a process health check. For separate simulator execution, run `python -m backend.commerce.simulator` against the same database.

Use one backend worker for Genie because the conversation store is in process. A restart can interrupt an active chat, while persisted carts and orders remain available. Delivery distance is an estimate and checkout currently has no city or service-radius boundary.

The [README](README.md#intent-evaluation) records the reproducible evaluation. The runner seeds an isolated SQLite database, creates a fresh user for each supplied scenario, and exercises streaming chat through the actual MCP adapter and Commerce services.
