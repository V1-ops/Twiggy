# Phase 6 · Genie conversations

Genie turns a conversation into calls to the eight Phase 5 tools. A customer can ask for dinner under ₹300, pick a result, change the quantity and review the payable total without having to copy dish IDs or checkout tokens. The chat API can now support a website or a test client. The streaming website is planned for Phase 7.

**Entry point** — Send one message at a time to `POST /api/chat` using the same bearer token as the Commerce API. Keep the returned `conversation_id` for follow-ups. An order requires a preview followed by a separate approval message.

## Try a conversation

Use the [project setup](../README.md#local-python-setup) to install dependencies, configure `DATABASE_URL` and `AUTH_SECRET_KEY`, and apply migrations. Run `python -m backend.seed` only if the catalogue is empty. Phase 6 uses the existing tables.

From the project root, start one backend process in PowerShell.

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --port 8000
```

In a second terminal, create an isolated evaluation profile. The evaluation budget is in rupees. For a seeded city this gives the profile a simulated delivery address. A normal login token works too. A normal user needs a default address with coordinates for ETA filtering and checkout.

```powershell
$api = 'http://127.0.0.1:8000/api'
$profile = @{ diet = 'veg'; allergens = @('peanut'); city = 'Bengaluru'; budget = 800 }
$login = Invoke-RestMethod -Method Post -Uri "$api/eval/token" -ContentType 'application/json' -Body ($profile | ConvertTo-Json)
$headers = @{ Authorization = "Bearer $($login.token)" }

function Send-GenieMessage([string]$Message, [string]$ConversationId) {
    $body = @{ message = $Message }
    if ($ConversationId) { $body.conversation_id = $ConversationId }
    Invoke-RestMethod -Method Post -Uri "$api/chat" -Headers $headers -ContentType 'application/json' -Body ($body | ConvertTo-Json)
}

$reply = Send-GenieMessage 'Find vegetarian food under 800'
$chat = $reply.conversation_id
$reply.message
if ($reply.status -eq 'choices') {
    $added = Send-GenieMessage '1' $chat
    $added.message
    if ($added.status -eq 'cart') {
        $review = Send-GenieMessage 'checkout' $chat
        $review.message
    }
}
```

This walkthrough stops at review. Restaurant hours, restrictions and budget affect the results. If the review says `awaiting_approval`, send `Send-GenieMessage 'no' $chat` to stop or `Send-GenieMessage 'yes' $chat` to approve the simulated order. Use `track my order` or `cancel my order` in the same chat after placement. A cancellation can succeed while the order is `PLACED` or `ACCEPTED`.

## A complete example

The integration test uses a small catalogue with ₹110 paneer, ₹100 rice and ₹40 delivery. The user has a saved peanut allergy. The following turns share one conversation ID.

| Customer message | Genie’s decision | MCP tools in order |
| --- | --- | --- |
| Find spicy vegetarian paneer under ₹300 in 15 minutes without dairy | Only the matching paneer remains. Genie asks the user to select it. | `search_restaurants` |
| Add the first one | Set the quantity to one. The total is ₹150. | `add_to_cart` |
| Make it two | Resolve “it” from the cart. The total is ₹260. | `view_cart`, `add_to_cart` |
| Make it three | Commerce rejects ₹370. The cart still holds two portions. | `view_cart`, `add_to_cart` |
| Swap the paneer for something less spicy | Two portions of rice fit. The swap uses one cart mutation. | `view_cart`, `get_menu`, `add_to_cart` |
| Place my order | Display two portions, fees, ₹240 total and ETA. Wait for approval. | `preview_order` |
| Yes | Submit the stored preview and return the order ID. | `place_order` |
| Track my order | Show the current status. | `track_order` |
| Cancel my order | Cancel if still eligible. | `cancel_order` |

If “it” could mean several items, Genie lists them and waits. Replying with the item number, unique name or dish ID completes the pending edit. If several replacements fit, the user chooses one. An empty cart prompts a question.

## How a message reaches Commerce

```mermaid
flowchart TD
    A["POST /api/chat + bearer token"] --> B["get_current_user and session_for"]
    B --> C["LangGraph interpret"]
    C --> D["Search or browse"]
    C --> E["Select, edit or swap"]
    C --> F["Preview or approve"]
    C --> G["Track or cancel"]
    C --> H["Clarify or stop"]
    D --> I["CommerceTools.call"]
    E --> I
    F --> I
    G --> I
    I --> J["POST /mcp with the same bearer token"]
    J --> K["MCP server → handlers → database gateway"]
    K --> L["Catalogue, cart, checkout and order services"]
    L --> M["Typed result → ChatResponse"]
    H --> M
```

Each request runs the graph once. The server stores only the conversation context needed for the next turn. The database remains authoritative for prices, cart versions, restrictions, checkout and order history.

| File | Functions and responsibilities |
| --- | --- |
| [main.py](../backend/main.py) | `lifespan` initializes the chat store and starts the MCP manager. The chat router is registered before the catch-all MCP mount. |
| [chat_routes.py](../backend/chat_routes.py) | `session_for` checks the authenticated user and chat ID, expires idle sessions and creates new ones. `chat_turn` serializes turns, invokes Genie and translates validation and tool errors into replies. |
| [state.py](../backend/agent/state.py) | `Conversation` remembers restrictions, choices, pending edits, preview and most recent order. `clear_review` drops approval state. `clear_choices` resets selections and pending edits. `respond`, `summary` and `money` build replies and format paise as rupees. |
| [language.py](../backend/agent/language.py) | `number` reads quantities. `parse_search` extracts local English constraints. `model_parser` builds the optional Gemini parser. `understand` merges its result with local constraints. `tighten` combines restrictions, `over_budget` checks a proposed amount and `filters` validates search arguments. |
| [graph.py](../backend/agent/graph.py) | `build_graph` connects `interpret` to the appropriate action. `search` and `menu` fetch results. `offer` lists up to five. `choose` resolves a selection. `cart` reads, disambiguates or finds a replacement. `update` submits one cart change. `preview` and `approve` implement the checkout steps. `orders` handles tracking and cancellation. |
| [tools.py](../backend/agent/tools.py) | `CommerceTools.call` validates arguments with the [tool catalogue](../backend/mcp/tool_catalog.py), posts a JSON-RPC `tools/call` through the mounted ASGI app and validates the structured reply. The local transport stays inside the FastAPI process. |
| [Phase 5 gateway](../backend/mcp/gateway.py) | Each tool delegates to the same Commerce services as the corresponding REST routes. See the [MCP wiring](phase-5.md) and [contracts](mcp-contracts.md). |

### Search interpretation

The local parser works without a model key. It recognizes common English phrases from the supplied requests, the seeded cities and cuisines, diet, allergen exclusions, quantities, spice and time limits. “Spicy” means a minimum of 4 out of 5. “Mild” means at most 2. “Under ₹300” excludes ₹300 and “₹300 or less” includes it. Search totals cover one portion with fees. Menu prices exclude fees. Commerce recalculates the whole cart after a change.

Set `GROQ_API_KEY` in the backend `.env` and restart the server to enable Groq. `GROQ_MODEL` defaults to `openai/gpt-oss-20b`. If no Groq key is set, Genie can use Gemini when both `GEMINI_API_KEY` and `GEMINI_MODEL` are configured.

The model receives the search message or requested replacement phrase, extraction instructions, and the search schema. Genie validates the result and merges locally recognized restrictions before LangGraph calls the authenticated MCP search tool. If the model's dish name finds no matches, Genie tries the locally parsed name with the same filters. If model parsing fails, Genie uses the local interpretation.

The model can return search fields. Backend routing controls mutations and approvals. Saved restrictions are enforced on the server. Chat diet, allergen, budget and ETA preferences can tighten during the conversation and reset after successful placement. City, cuisine, dish and spice apply to the current search. A fresh conversation starts with fresh chat preferences. The same user's stored cart and profile continue to apply. Local parsing has a limited vocabulary. For example, “light” has no nutrition field in the catalogue, so the agent cannot verify calories.

## API reference

A first request can contain just `{"message":"Find a vegetarian dinner under 350"}`. Follow-ups include the returned UUID.

```json
{
  "message": "make it two",
  "conversation_id": "33113a53-99b0-4907-94a2-862660311f11"
}
```

The request accepts 1–1,000 characters after trimming. Unknown fields are rejected. A response includes `conversation_id`, `message`, `status`, `options` and the ordered list of tool names in `tools`. Depending on the action, it can also include `cart`, `expires_at`, `order` or `error_code`. Structured money values are integer paise. An example reply to “yes” without a pending preview follows.

```json
{
  "conversation_id": "33113a53-99b0-4907-94a2-862660311f11",
  "message": "Please request checkout to review your cart first.",
  "status": "clarify",
  "options": [],
  "tools": []
}
```

| Response status | What the client should do |
| --- | --- |
| `choices`, `clarify`, `no_match` | Display the question and available options. Ask the user to choose or refine the request. |
| `cart` | Render the latest cart and any warning text. |
| `awaiting_approval` | Show the full preview and expiry. Wait for the next user message. |
| `awaiting_extra_approval` | Show the high total and ask for the distinct approval phrase. |
| `stopped`, `blocked`, `error` | Display the message and any error code. For a stale or expired preview request checkout again. |
| `placed`, `tracking`, `cancelled` | Show the receipt or status. Tracking and cancellation also accept an explicit UUID, for example `track order <uuid>`. |

Missing or invalid credentials return HTTP 401. Unknown, expired and other users’ conversations return 404. Overlapping requests for one conversation return 409. Invalid request bodies return 422. A full conversation store returns 503 for new chats. Business errors arrive in an HTTP 200 chat response with a status and message.

## Checkout rules

1. “Checkout” or “place my order” requests a Phase 4 preview. Genie checks the returned cart against chat restrictions and shows the items, fee breakdown, total and ETA. Its private preview contains a confirmation ID and a ten-minute expiry.
2. A separate “yes” or “confirm” approves the displayed preview. Exactly ₹2,000 needs one approval. Above ₹2,000 Genie asks again. The user must then reply “approve high value”. A repeated “yes” keeps the second question open.
3. “No” stops checkout. Other messages outside the approval vocabulary clear the pending review. An edit therefore needs a new preview. Commerce rechecks the owner, expiry, prices, address and cart snapshot even if a change came from another client.
4. The agent derives a stable idempotency key from the confirmation ID. A retry of the same pending placement uses that key. Success clears the preview. A further “yes” cannot repeat the order. See the [Phase 4 walkthrough](order-api.md) for transactional behavior.

## Verification and limits

Run the chat tests from the repository root with the project environment configured. The fixtures use temporary SQLite databases and disable live Gemini requests.

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_agent.py tests/test_agent_intents.py -q
```

- [Conversation tests](../tests/test_agent.py) cover the complete ordering example, ambiguous edits, refusal, authentication, isolation, stale and expired previews, both approval boundaries and a mocked model. The fixture includes instruction-like restaurant text.
- [Catalogue tests](../tests/test_agent_intents.py) send the first 13 supplied requests through evaluation tokens, chat and MCP at 19:00 India time. When a sample omits a budget, the fixture supplies ₹5,000 because the evaluation endpoint requires one. For sample 1, the fastest eligible option takes 55 minutes at the evaluation location. The same request finds dish D0459 in 21 minutes at the Phase 3 test address. The 30-minute filter stays active in both cases.
- These checks cover the first turns and selected cart additions with the local parser. The broader model evaluation, latency and cost report belong to Phase 8.

**Deployment limit** — Conversation memory is local to one worker, capped at 1,000 chats and discarded after 30 idle minutes or a restart. Expired entries are removed when another request arrives. Use a single worker for this version. Orders and carts persist independently. After a restart, start a new conversation and use `cart` or `track order <uuid>`. A shared conversation store would be needed for multiple workers.
