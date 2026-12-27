"""MCP Streamable HTTP integration with a temporary Commerce database."""

import json
from datetime import datetime
from functools import partial

import httpx
import pytest

from backend.auth import create_access_token
from backend.commerce.checkout import CheckoutService
from backend.main import app
from backend.mcp import gateway


def request(method, params=None, request_id=1):
    return {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}}


async def rpc(client, method, params=None, request_id=1):
    response = await client.post("/mcp", json=request(method, params, request_id))
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.asyncio
async def test_hosted_mcp_allows_configured_hosts_and_origins(mcp_db, monkeypatch):
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", "api.example.com, alternate.example.com")
    monkeypatch.setenv("MCP_ALLOWED_ORIGINS", "https://app.example.com")
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="https://alternate.example.com") as client:
            payload = request("tools/list")
            assert (await client.post("/mcp", json=payload)).status_code == 401
            client.headers["Authorization"] = "Bearer " + create_access_token("U1")
            assert "tools" in (await rpc(client, "tools/list"))["result"]
            client.headers["Origin"] = "https://app.example.com"
            assert "tools" in (await rpc(client, "tools/list"))["result"]
            blocked_origin = await client.post("/mcp", json=payload, headers={"Origin": "https://unknown.example.com"})
            assert blocked_origin.status_code == 403
            blocked_host = await client.post("/mcp", json=payload, headers={"Host": "unknown.example.com"})
            assert blocked_host.status_code == 421


@pytest.mark.asyncio
async def test_mcp_full_flow_and_identity(mcp_db, monkeypatch):
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8000") as client:
            assert (await client.get("/health")).json()["status"] == "ok"
            no_token = await client.post("/mcp", json=request("initialize"))
            assert no_token.status_code == 401
            client.headers["Authorization"] = "Bearer invalid"
            assert (await client.post("/mcp", json=request("initialize"))).status_code == 401
            client.headers["Authorization"] = "Bearer " + create_access_token("U1")
            initialize = await rpc(client, "initialize", {
                "protocolVersion": "2025-06-18", "capabilities": {},
                "clientInfo": {"name": "test", "version": "1"}})
            assert "result" in initialize, initialize
            listed = await rpc(client, "tools/list")
            names = {tool["name"] for tool in listed["result"]["tools"]}
            assert names == {"search_restaurants", "get_menu", "add_to_cart", "view_cart",
                             "preview_order", "place_order", "track_order", "cancel_order"}
            assert all(tool.get("outputSchema") for tool in listed["result"]["tools"])

            async def call(name, **arguments):
                result = await rpc(client, "tools/call", {"name": name, "arguments": arguments})
                return result["result"]

            def data(result):
                assert result["isError"] is False, result
                content = json.loads(result["content"][0]["text"])
                assert result["structuredContent"] == content
                return content

            search = data(await call("search_restaurants", city="Test"))
            assert search["restaurants"][0]["matching_dishes"][0]["dish"]["dish_id"] == "D1"
            bad_filter = await call("search_restaurants", min_spice_level=4, max_spice_level=1)
            assert bad_filter["isError"] is True
            assert "INVALID_INPUT" in bad_filter["content"][0]["text"]
            menu = data(await call("get_menu", restaurant_id="R1"))
            assert menu["dishes"][0]["dish_id"] == "D1"
            cart = data(await call("add_to_cart", restaurant_id="R1", dish_id="D1", quantity=1))
            assert cart["cart"]["total_paise"] == 14000
            preview = data(await call("preview_order"))
            client.headers["Authorization"] = "Bearer " + create_access_token("U2")
            other = data(await call("view_cart"))
            assert other["cart"]["items"] == []
            foreign_preview = await call("place_order", confirmation_id=preview["confirmation_id"],
                                         idempotency_key="other-user-001")
            assert foreign_preview["isError"] is True
            assert json.loads(foreign_preview["content"][0]["text"])["code"] == "CONFIRMATION_INVALID"
            client.headers["Authorization"] = "Bearer " + create_access_token("U1")
            order = data(await call("place_order", confirmation_id=preview["confirmation_id"],
                                    idempotency_key="test-order-001"))
            order_id = order["order"]["order_id"]
            tracked = data(await call("track_order", order_id=order_id))
            assert tracked["order"]["status"] == "PLACED"
            cancelled = data(await call("cancel_order", order_id=order_id))
            assert cancelled["status"] == "CANCELLED"
            reused = await call("place_order", confirmation_id=preview["confirmation_id"],
                                idempotency_key="new-order-001")
            assert json.loads(reused["content"][0]["text"])["code"] == "CONFIRMATION_ALREADY_USED"

            with monkeypatch.context() as clock:
                expires_at = datetime.fromisoformat(preview["expires_at"])
                clock.setattr(gateway, "CheckoutService", partial(CheckoutService, clock=lambda: expires_at))
                retry = await call("place_order", confirmation_id=preview["confirmation_id"],
                                   idempotency_key="test-order-001")
                assert retry["isError"] is True
                assert retry["structuredContent"]["error"]["code"] == "CONFIRMATION_EXPIRED"

            data(await call("add_to_cart", restaurant_id="R1", dish_id="D1", quantity=0))
            data(await call("add_to_cart", restaurant_id="R1", dish_id="D2", quantity=1))
            expensive = data(await call("preview_order"))
            assert expensive["requires_extra_confirmation"] is True
            unapproved = await call("place_order", confirmation_id=expensive["confirmation_id"],
                                    idempotency_key="expensive-001")
            assert json.loads(unapproved["content"][0]["text"])["code"] == "HIGH_VALUE_CONFIRMATION_REQUIRED"
            approved = data(await call("place_order", confirmation_id=expensive["confirmation_id"],
                                       idempotency_key="expensive-001", high_value_approved=True))
            assert approved["order"]["total_paise"] == 204000
            response = await client.post("/api/eval/token", json={
                "diet": "veg", "allergens": [], "city": "Test", "budget": 500,
            })
            assert response.status_code == 200, response.text
            client.headers["Authorization"] = "Bearer " + response.json()["token"]
            found = await rpc(client, "tools/call", {"name": "search_restaurants", "arguments": {
                "max_delivery_minutes": 10,
            }})
            dishes = found["result"]["structuredContent"]["restaurants"][0]["matching_dishes"]
            assert [match["dish"]["dish_id"] for match in dishes] == ["D1"]
            assert dishes[0]["estimated_delivery_minutes"] == 10
