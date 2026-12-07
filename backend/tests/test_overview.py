import asyncio
from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient
from store import Store

from app import telemetry
from app.main import app
from app.storage import get_store


@pytest.fixture
def store(tmp_path):
    return Store(str(tmp_path / "bucket"))


def call(store, method, path, **kwargs):
    async def run():
        app.dependency_overrides[get_store] = lambda: store
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                return await client.request(method, path, **kwargs)
        finally:
            app.dependency_overrides.clear()

    return asyncio.run(run())


def test_overview_empty_by_default(store):
    res = call(store, "GET", "/overview")
    assert res.status_code == 200
    body = res.json()
    assert body["checkoutsToday"] == 0
    assert body["revenueToday"] == 0
    assert body["avgCheckoutSeconds"] is None
    assert body["recognitionRate"] is None
    assert body["chart"]["heights"] == []
    assert body["checkouts"] == []


def test_record_checkouts_and_overview_aggregation(store, monkeypatch):
    # 2026-12-06 14:30:00 UTC = 9:30 AM EST (tzOffset=300)
    t1 = datetime(2026, 12, 6, 14, 30, tzinfo=UTC).timestamp()
    t2 = datetime(2026, 12, 6, 16, 15, tzinfo=UTC).timestamp()  # 11:15 AM EST
    t3 = datetime(2026, 12, 6, 16, 45, tzinfo=UTC).timestamp()  # 11:45 AM EST

    monkeypatch.setattr(telemetry, "clock", lambda: t1)
    r1 = call(
        store,
        "POST",
        "/checkouts",
        json={
            "kioskId": "kiosk-1",
            "kioskName": "Kiosk 01",
            "items": [{"sku": "PRD-001", "name": "Whole milk", "qty": 2, "price": 2.5}],
            "durationSeconds": 12,
            "edited": False,
        },
    )
    assert r1.status_code == 201
    assert r1.json()["id"] == "CHK-0001"
    assert r1.json()["total"] == 5.0
    assert r1.json()["status"] == "Completed"

    monkeypatch.setattr(telemetry, "clock", lambda: t2)
    r2 = call(
        store,
        "POST",
        "/checkouts",
        json={
            "kioskId": "kiosk-1",
            "kioskName": "Kiosk 01",
            "items": [
                {"sku": "PRD-002", "name": "Gala apple", "qty": 1, "price": 1.25},
                {"sku": "PRD-003", "name": "Oat milk", "qty": 1, "price": 4.25},
            ],
            "durationSeconds": 24,
            "edited": True,
        },
    )
    assert r2.status_code == 201
    assert r2.json()["status"] == "Adjusted"

    monkeypatch.setattr(telemetry, "clock", lambda: t3)
    r3 = call(
        store,
        "POST",
        "/checkouts",
        json={
            "kioskId": "kiosk-1",
            "kioskName": "Kiosk 01",
            "items": [{"sku": "PRD-001", "name": "Whole milk", "qty": 1, "price": 2.5}],
            "durationSeconds": 9,
            "edited": False,
        },
    )
    assert r3.status_code == 201

    res = call(store, "GET", "/overview", params={"tzOffset": 300})
    assert res.status_code == 200
    body = res.json()
    assert body["checkoutsToday"] == 3
    assert body["revenueToday"] == 13.0
    assert body["itemsToday"] == 5
    assert body["avgCheckoutSeconds"] == 15
    assert body["correctedToday"] == 1
    assert body["recognitionRate"] == "66.7%"
    assert body["recognitionSource"] == "checkouts"

    # 9 AM has 1 checkout ($5.00), 11 AM has 2 checkouts ($8.00)
    labels = body["chart"]["labels"]
    heights = body["chart"]["heights"]
    revenues = body["chart"]["revenues"]
    assert "9 AM" in labels and "11 AM" in labels
    assert heights[labels.index("9 AM")] == 1
    assert heights[labels.index("11 AM")] == 2
    assert revenues[labels.index("11 AM")] == 8.0

    # Newest first in Recent checkouts
    assert [c["id"] for c in body["checkouts"]] == ["CHK-0003", "CHK-0002", "CHK-0001"]
    assert body["checkouts"][1]["items"] == "2 items · Gala apple, Oat milk"
    assert body["checkouts"][1]["status"] == "Adjusted"


def test_checkout_rejects_empty_items(store):
    res = call(store, "POST", "/checkouts", json={"kioskId": "kiosk-1", "items": []})
    assert res.status_code == 422


def test_uptime_history_builds_from_heartbeats(store, monkeypatch):
    t1 = datetime(2026, 12, 6, 15, 10, tzinfo=UTC).timestamp()  # 10:10 AM EST
    t2 = datetime(2026, 12, 6, 17, 20, tzinfo=UTC).timestamp()  # 12:20 PM EST

    monkeypatch.setattr(telemetry, "clock", lambda: t1)
    assert call(store, "POST", "/kiosks/k1/heartbeat", json={"camera_connected": True, "name": "Kiosk 01"}).status_code == 200

    monkeypatch.setattr(telemetry, "clock", lambda: t2)
    assert call(store, "POST", "/kiosks/k1/heartbeat", json={"camera_connected": True, "name": "Kiosk 01"}).status_code == 200

    res = call(store, "GET", "/overview", params={"tzOffset": 300})
    assert res.status_code == 200
    uptime = res.json()["uptime"]
    assert len(uptime["labels"]) == 12
    assert uptime["labels"][-1] == "12 PM"
    assert uptime["values"][uptime["labels"].index("10 AM")] == 100.0
    assert uptime["values"][uptime["labels"].index("11 AM")] == 0.0
    assert uptime["values"][uptime["labels"].index("12 PM")] == 100.0
    assert uptime["uptimePct"] == 66.7
    assert len(uptime["strip"]) == 12
