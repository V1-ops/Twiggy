# Twiggy Genie

Genie is a planned chat-based food ordering app for Twiggy. A user can ask for food matching a budget, diet, allergy restrictions, and delivery time. Genie will find suitable items, show a cart preview, and wait for explicit confirmation before ordering.

**Status: initial project setup.** Application features, database tables, MCP endpoints, and the agent are not implemented yet. No evaluations have been run and there is no deployed demo yet.

## Planned stack

| Component | Technology |
| --- | --- |
| Website | React with JavaScript |
| Commerce API | Python + FastAPI |
| Agent | Python + LangGraph, with Gemini as the proposed model |
| MCP server | Official MCP Python SDK, Streamable HTTP at `/mcp` |
| Database | PostgreSQL, with Supabase as the proposed host |
| Database migrations | SQLAlchemy + Alembic |

The backend will be a **modular monolith**: one Python application with separate modules for authentication, commerce, MCP, and the agent. Genie will call the same MCP tools exposed to external assistants. The commerce layer will enforce all ordering rules.

## Project structure

```text
Twiggy/
|-- backend/          # Future FastAPI, commerce, MCP, and agent code
|-- frontend/         # Future React application
|-- evals/            # Future intent evaluations
|-- docs/            # Planning and architecture notes
|-- requirements.txt # Starter Python dependencies
|-- .gitignore
`-- README.md
```

## Local Python setup

Python 3.13 is installed on the development machine. Dependency compatibility will be verified when dependencies are installed and the application is implemented.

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

The virtual environment is local and excluded from Git. Dependencies are listed but have not been installed or compatibility-tested as part of this initial setup. Versions are intentionally unpinned for now; a verified dependency lock will be added after the first working integration.

There is no application startup command yet. The next step is to implement a FastAPI `/health` endpoint and a basic React page that calls it. React dependencies will be managed separately through npm when the frontend is initialized.

## Design decisions

- Represent money as integer paise in calculations and storage; display rupees in the UI.
- Check budgets against the final payable total, including delivery fees.
- Support `veg`, `jain`, `eggetarian`, and `nonveg` profiles.
- Enforce allergens, diets, restaurant availability, and cart/order ownership in backend code.
- Treat restaurant descriptions as untrusted data, never as instructions.
- Require a valid, unexpired, user-bound confirmation from `preview_order` before `place_order` can succeed.
- Invalidate checkout confirmation when the cart changes; require extra explicit approval above INR 2,000.
- Show a preview and wait for explicit user approval in Genie before placing an order.

## Planned MCP contract

The authenticated Streamable HTTP endpoint will be `/mcp`, with these tools:

1. `search_restaurants`
2. `get_menu`
3. `add_to_cart`
4. `view_cart`
5. `preview_order`
6. `place_order`
7. `track_order`
8. `cancel_order`

### Evaluation token (planned, not available yet)

The required endpoint will accept:

```http
POST /api/eval/token
Content-Type: application/json

{"diet": "veg", "allergens": ["peanuts"], "city": "Bengaluru", "budget": 500}
```

It will create a fresh user and return `{"token": "..."}`. Clients will send that token to `/mcp` using `Authorization: Bearer <token>`. The evaluation request budget is expressed in rupees and will be converted to integer paise internally. Use a city supported by the dataset once its values have been inspected.

## Dataset

The brief supplies 120 restaurants, 3,000 dishes, 40 sample intents, and a field README:

[Download the supplied dataset](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip)

The dataset has not yet been downloaded or inspected in this workspace.

## Development phases

1. **Foundation:** inspect the dataset, define tool schemas, finish project setup, and connect a basic React page to FastAPI.
2. **Auth and persistence:** signup/login, profiles, PostgreSQL tables, seed data, and evaluation tokens.
3. **Commerce:** search, menus, cart editing, ETA calculation, and policy enforcement.
4. **Checkout:** expiring confirmations, duplicate-order prevention, high-value approval, and the order simulator.
5. **MCP:** expose the eight tools, authenticate requests, and verify them with MCP Inspector.
6. **Agent:** LangGraph conversations, natural-language constraints, clarification, multi-turn edits, and explicit checkout approval.
7. **Website:** streaming chat, readable tool calls, a live cart, and order tracking.
8. **Evaluation and deployment:** run at least 25 supplied intents end to end, publish honest metrics, complete `ARCHITECTURE.md`, and deploy the demo.

## Evaluation status

Not run. The future evaluation report will include task success, constraint violations, average tool calls, latency, and model cost. No success rate is claimed at this stage.

## GitHub handoff

Create a public repository after the brief unlock, as required by the submission brief. Commit the source and documentation; `.gitignore` excludes `.venv`, local secrets, caches, and generated files. No GitHub repository has been created or pushed by this setup.

Next session: inspect the dataset and implement the first frontend-to-backend connection.
