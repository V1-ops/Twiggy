# Phase 1 — Foundation status

Phase 1 establishes the project structure, inspects the supplied data, defines the contracts and rules, and verifies that React can reach FastAPI.

## Completed

- Created `backend/`, `frontend/`, `evals/`, and `docs/`.
- Created `.venv/`, `requirements.txt`, `.gitignore`, and `.env.example`.
- Downloaded and inspected the dataset and its README.
- Reviewed all 40 sample intents.
- Recorded the full dataset reference in [data.md](data.md).
- Defined and implemented typed contracts for all eight MCP tools in `backend/mcp/`.
- Recorded the brief requirements and project decisions in [ordering-rules.md](ordering-rules.md).
- Created the FastAPI app and verified `GET /health` returns HTTP 200.
- Initialized the React JavaScript app in `frontend/`.
- Connected React to `/health` with `fetch` and configured development CORS.
- Installed frontend dependencies and verified `npm run build` succeeds.
- Configured the Git remote for `https://github.com/V1-ops/Twiggy.git`.

## Verification

Backend:

```text
GET /health → 200
{"status":"ok","service":"twiggy-commerce-api"}
```

Frontend:

```text
npm run build → successful Vite production build
```

The live servers are started manually during development. They are not expected to remain running after a terminal session ends.

## Remaining handoff items

- Install and verify all backend dependencies inside `.venv`.
- Review, commit, and push the local files to the configured public GitHub repository.

## Next phase

Implement the Commerce API and persistence:

1. Create database models and migrations.
2. Seed 120 restaurants and 3,000 dishes while preserving their IDs.
3. Implement search and menu endpoints.
4. Add users, profiles, carts, orders, and the order simulator.
5. Connect the existing MCP handlers to the Commerce service.
