# Phase 7 · Warm Kitchen frontend

The React app opens at sign-in. Use an existing account, create one, or start an isolated evaluation session through **Try a demo**. Sign-up opens the profile so you can choose a city, save dietary preferences, and add a default delivery address. Delivery estimates and checkout require latitude and longitude. The address form accepts manual coordinates or the browser’s location when available.

## Local setup

Configure the database and signing secret as described in the [project README](../README.md). Apply migrations and seed an empty catalogue. From the repository root, start the backend.

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --port 8000
```

From `frontend`, run `npm ci` on a fresh checkout and `npm run dev`. Open [Twiggy](http://localhost:5173). With `VITE_API_BASE_URL` unset, the browser uses the page's origin and Vite proxies `/api` to `http://127.0.0.1:8000`. A same-origin deployment needs to route `/api` to the backend and pass through SSE frames as they arrive.

For a separate API origin, set `VITE_API_BASE_URL` to the backend origin before `npm run build` or before starting Vite. The client adds `/api` to request paths. Add the exact frontend origin, including its port when applicable, to the backend's comma-separated `CORS_ORIGINS` and restart the backend. Local defaults allow both `http://localhost:5173` and `http://127.0.0.1:5173`.

## Ordering flow

1. Send a meal request to Genie. Select a dish or ask a follow-up. The frontend sends each message with the same conversation ID and renders live activity while tools run.
2. Check the live cart. On desktop it sits beside the conversation. On phones, **View cart** opens it. Quantity buttons use the same Genie cart flow as typed edits.
3. Choose **Review order**, inspect the total, and approve. Orders above ₹2,000 require a separate final approval. After expiry, request a fresh review. Checkout is simulated.
4. The receipt opens live order tracking. Use **My orders** to reopen a previous order. Orders can be cancelled before preparation starts.

## API wiring

| Screen | API |
| --- | --- |
| Sign-in and demo | `POST /api/auth/signup`, `POST /api/auth/login`, `POST /api/eval/token` |
| Profile | `GET /api/profile`, `PATCH /api/profile`, `POST /api/profile/addresses`, `POST /api/profile/addresses/{address_id}/default` |
| Chat | `POST /api/chat/stream` for Server-Sent Events and `POST /api/chat` for the JSON `ChatResponse` |
| Cart | `GET /api/cart` to load and reconcile totals, streamed chat for edits and checkout |
| Orders | `GET /api/orders` for recent orders, `GET /api/orders/{order_id}` for status history, `POST /api/orders/{order_id}/cancel` |

The browser remembers the session token for the current tab. A new chat or reload can start a new conversation. Profiles, carts, and order history are stored by the backend. Food photos are illustrative and appear only for the corresponding named dishes.

Both chat endpoints accept the same bearer access token and request body. Send `message` and include the returned `conversation_id` on follow-up turns. The streaming endpoint sends `data:` frames with `type: "tool"` and the MCP tool name in `name`, followed by `type: "reply"` with a `ChatResponse` in `reply`. An unexpected failure after the stream starts sends `type: "error"` with a user-safe `message`. Authentication, request validation, and conversation lookup failures return HTTP errors before streaming. Check the cart or orders before retrying an interrupted turn because a server-side cart edit or checkout can finish after the browser disconnects.

## Trace a failed request

Open the browser developer console and find the `[Twiggy api.js]` entry. It shows the failing stage, HTTP status when available, and `requestId` when Twiggy received the request and returned an `X-Request-ID` response header. Search the backend console for that ID to follow the request through authentication, the chat turn, and MCP. Each backend entry includes the Python module and line number. Unexpected failures include a stack of module and function names with line numbers.

Set `TWIGGY_LOG_LEVEL` in the backend `.env` before restarting. The default is `INFO`. To keep a local copy of the application logs in PowerShell, start the backend with the following command.

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --port 8000 --no-access-log 2>&1 | Tee-Object -FilePath twiggy.log
```

Use `Select-String -LiteralPath twiggy.log -SimpleMatch 'request_id=<id>'` to find every entry for one request.

Twiggy's diagnostics record route templates, statuses, tool names, and error codes. They omit credentials, chat text, tool arguments, and raw exception messages.
