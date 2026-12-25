# Phase 5: MCP integration

## Why Phase 5 matters

Phase 5 gives Genie and other MCP clients one authenticated tool interface for the Commerce operations built in Phases 3 and 4. The MCP layer does not calculate prices, relax food restrictions, or create orders on its own. It calls the same database-backed services as the HTTP API, so cart, checkout, and order rules have one source of truth.

## What is implemented

The FastAPI process serves MCP Streamable HTTP at `POST /mcp` using the MCP Python SDK 2.x. Every MCP HTTP request requires `Authorization: Bearer <access token>`. The token can come from normal login or `POST /api/eval/token`. The server resolves the user from the signed token and checks that the user still exists. Tools never accept a user ID from the caller.

The eight registered tools are `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, and `cancel_order`. Their input and output models are in [mcp-contracts.md](mcp-contracts.md). Tool discovery publishes input and output schemas. Successful calls return both a text block and `structuredContent`. Commerce failures return `isError: true`, a JSON text block with `code`, `message`, and `details`, and `structuredContent.error` with the same detail. The MCP SDK handles malformed tool arguments as tool errors.

The checkout boundary still applies. `preview_order` issues an expiring confirmation tied to the current user and cart. `place_order` requires its ID and an idempotency key. Orders above ₹2,000 require `high_value_approved: true` after a client obtains explicit user approval. A direct MCP client is responsible for that conversation step.

## How the files connect

| File | Job |
| --- | --- |
| `backend/main.py` | Starts the MCP session manager with FastAPI, checks the bearer token at the HTTP boundary, and mounts the MCP ASGI app. Existing API routes and `/health` remain available. |
| `backend/mcp/server.py` | Registers eight MCP tools with the official SDK, validates tool inputs, resolves the user from request headers, and maps Commerce errors to MCP tool errors. |
| `backend/mcp/handlers.py` | Defines the typed tool boundary and forwards calls to the gateway. |
| `backend/mcp/gateway.py` | Opens database transactions and calls the Phase 3 search/cart services and Phase 4 checkout/order services. It shapes search and menu data into MCP outputs. |
| `backend/mcp/contracts.py` | Defines the input, output, cart, dish, and order schemas. Search ETA may be `null` when a normal user has no saved coordinate. |
| `backend/eval_routes.py` | Creates an isolated evaluation user, token, profile, and simulated default address using the lowest-ID seeded restaurant in the requested city. This gives city-only evaluation requests deterministic coordinates for ETA and checkout. A city absent from the catalogue gets no default address. |
| `tests/test_mcp.py` | Exercises the mounted Streamable HTTP endpoint with a temporary database and actual JSON-RPC tool calls. |

The call path is `MCP client → /mcp bearer check → registered tool → typed handler → database gateway → Commerce service → database`. The Commerce service owns all cart and order rules. No schema migration is required for Phase 5.

## Local use

Apply existing migrations and seed the catalogue before starting the API. Set `DATABASE_URL` and `AUTH_SECRET_KEY` in `.env`, then run:

```powershell
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\python.exe -m backend.seed
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --port 8000
```

An MCP client should connect to `http://127.0.0.1:8000/mcp` with an access token in its `Authorization` header. Call `tools/list` to discover schemas. For a checkout flow, call search/menu, edit the cart, call `preview_order`, display its cart and total to the user, then call `place_order` only after approval. Use `track_order` and `cancel_order` with the resulting order ID.

The [MCP Inspector](https://github.com/modelcontextprotocol/inspector) can be pointed at the URL using Streamable HTTP and the same bearer header. Inspector was not run in this workspace. The integration test uses the mounted MCP transport directly.

## Verification and limits

Run the self-contained MCP test with:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_mcp.py -q
```

It verifies unauthorized and invalid tokens, tool discovery, search, menu, cart, preview, placement, tracking, cancellation, owner isolation, reused confirmations, the high-value gate, and an evaluation-token ETA search. The local Phase 3 and 4 regression selection plus this test finished with 171 passed and one skipped. The Phase 2 database integration test requires the configured PostgreSQL host; it could not complete here because that host did not resolve.

[Phase 6](phase-6.md) connects the Genie agent to these tools. Website chat is planned for Phase 7. The default evaluation address simulates delivery using catalogue coordinates.
