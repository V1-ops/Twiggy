"""Exercise the order API with a controllable clock and real persisted events."""

from datetime import datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from backend.auth import create_access_token, get_current_user
from backend.commerce.simulator import run_once
from backend.main import app
from backend.models import Dish, Order
from test_cart import setup_cart, update
from test_checkout import place, preview


@pytest.fixture
def delivery(setup_cart, monkeypatch):
    client, db, _, _ = setup_cart
    update(client, quantity=2)
    cid = preview(client).json()["confirmation_id"]
    receipt = place(client, cid).json()
    order = receipt["order"]
    start = datetime.fromisoformat(order["created_at"])
    elapsed = [0]
    monkeypatch.setattr("backend.commerce.orders.utc_now", lambda: start + timedelta(seconds=elapsed[0]))
    return client, db, "/api/orders/" + order["order_id"], start, elapsed, cid, receipt


def test_tracking_every_transition_and_original_receipt(delivery):
    client, db, url, start, elapsed, cid, receipt = delivery
    db.get(Dish, "D1").price_paise = 50000
    db.commit()
    history = []
    for seconds, status in [(0, "PLACED"), (30, "ACCEPTED"), (90, "PREPARING"),
                            (180, "OUT_FOR_DELIVERY"), (300, "DELIVERED")]:
        elapsed[0] = seconds
        history.append({"status": status, "timestamp": (start + timedelta(seconds=seconds)).isoformat()})
        result = client.get(url).json()
        assert result["order"] == {**receipt["order"], "status": status}
        assert result["status_history"] == history
        assert client.get(url).json() == result
    elapsed[0] = 86400
    assert client.get(url).json() == result
    assert place(client, cid).json() == receipt


@pytest.mark.parametrize("seconds", [0, 29, 30, 89])
def test_cancel_eligible_and_repeat(delivery, seconds):
    client, db, url, start, elapsed, cid, receipt = delivery
    elapsed[0] = seconds
    result = client.post(url + "/cancel", json={"reason": "Change of plans"})
    assert result.status_code == 200
    assert result.json() == {"order_id": receipt["order"]["order_id"], "status": "CANCELLED",
                             "cancelled_at": (start + timedelta(seconds=seconds)).isoformat()}
    elapsed[0] = 600
    assert client.post(url + "/cancel").json() == result.json()
    tracked = client.get(url).json()
    expected = ["PLACED", "ACCEPTED"] if seconds >= 30 else ["PLACED"]
    assert [e["status"] for e in tracked["status_history"]] == expected + ["CANCELLED"]
    assert tracked["order"]["status"] == "CANCELLED"
    assert place(client, cid).json() == receipt
    assert run_once(db, start + timedelta(days=1)) == 0


@pytest.mark.parametrize("seconds,status", [(90, "PREPARING"), (180, "OUT_FOR_DELIVERY"), (300, "DELIVERED")])
def test_cancel_too_late_without_previous_tracking(delivery, seconds, status):
    client, db, url, _, elapsed, _, receipt = delivery
    elapsed[0] = seconds
    response = client.post(url + "/cancel", json={})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ORDER_CANNOT_BE_CANCELLED"
    db.expire_all()
    saved = db.get(Order, receipt["order"]["order_id"])
    assert saved.status == saved.events[-1].status == status
    assert all(event.status != "CANCELLED" for event in saved.events)


def test_authentication_and_cross_user_isolation(delivery, monkeypatch):
    client, _, url, _, elapsed, _, _ = delivery
    app.dependency_overrides.pop(get_current_user)
    monkeypatch.setenv("AUTH_SECRET_KEY", "order-isolation-tests-only-secret")
    assert client.get(url).status_code == 401
    assert client.post(url + "/cancel").status_code == 401
    client.headers["Authorization"] = "Bearer " + create_access_token("U2")
    for path in (url, "/api/orders/missing"):
        for response in (client.get(path), client.post(path + "/cancel")):
            assert response.status_code == 404
            assert response.json()["error"]["code"] == "ORDER_NOT_FOUND"
    client.headers["Authorization"] = "Bearer " + create_access_token("U1")
    assert client.post(url + "/cancel", json={"user_id": "U2"}).status_code == 422
    assert client.post(url + "/cancel", json={"reason": "x" * 501}).status_code == 422
    assert client.get(url).json()["order"]["status"] == "PLACED"


def test_worker_resumes_after_restart_without_requests(delivery):
    _, db, _, start, _, _, receipt = delivery
    order_id = receipt["order"]["order_id"]
    engine = db.get_bind()
    with Session(engine) as first:
        assert run_once(first, start + timedelta(seconds=29)) == 0
        assert run_once(first, start + timedelta(seconds=31)) == 1
        first.commit()
    # A new session has no in-memory state. Catch up all missed transitions.
    with Session(engine) as restarted:
        assert restarted.get(Order, order_id).status == "ACCEPTED"
        assert run_once(restarted, start + timedelta(seconds=305)) == 1
        restarted.commit()
    with Session(engine) as check:
        assert run_once(check, start + timedelta(days=1)) == 0
        row = check.get(Order, order_id)
        assert row.status == "DELIVERED"
        assert [e.sequence for e in row.events] == list(range(5))
        assert [e.occurred_at for e in row.events] == [
            start.replace(tzinfo=None) + timedelta(seconds=n) for n in (0, 30, 90, 180, 300)]
