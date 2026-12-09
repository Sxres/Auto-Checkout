import asyncio
import io
import json
from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image
from store import Store

from app import telemetry
from app.main import app
from app.storage import get_store


@pytest.fixture
def store(tmp_path):
    return Store(str(tmp_path / "bucket"))


def make_jpeg(size=(640, 480), color=(180, 90, 60)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="JPEG")
    return buf.getvalue()


def call(store, method, path, **kwargs):
    async def run():
        app.dependency_overrides[get_store] = lambda: store
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                return await client.request(method, path, **kwargs)
        finally:
            app.dependency_overrides.clear()

    return asyncio.run(run())


def test_review_queue_and_dataset_empty_by_default(store):
    res = call(store, "GET", "/review")
    assert res.status_code == 200
    assert res.json() == {"items": [], "correctedToday": 0, "approvedTotal": 0}

    ds = call(store, "GET", "/dataset")
    assert ds.status_code == 200
    assert ds.json() == {"scans": 0, "bySku": {}, "negatives": 0}


def test_enqueue_serve_and_approve_review_scan(store, monkeypatch):
    t1 = datetime(2026, 12, 6, 15, 0, tzinfo=UTC).timestamp()  # 10:00 AM EST
    monkeypatch.setattr(telemetry, "clock", lambda: t1)

    upload = call(
        store,
        "POST",
        "/review",
        files={"file": ("frame.jpg", make_jpeg((1280, 960)), "image/jpeg")},
        data={
            "suggested_sku": "COKE-330",
            "confidence": "0.482",
            "x": "20",
            "y": "10",
            "w": "40",
            "h": "60",
            "reason": "low_confidence",
            "kiosk_id": "kiosk-1",
            "kiosk_name": "Kiosk 01",
        },
    )
    assert upload.status_code == 201
    item = upload.json()
    assert item["id"] == "REV-0001"
    assert item["suggestedSku"] == "COKE-330"
    assert item["suggested"] == "Coca-Cola 330ml"
    assert item["match"] == 48.2
    assert item["reason"] == "low_confidence"
    assert item["box"] == {"x": 20.0, "y": 10.0, "w": 40.0, "h": 60.0}

    # Image served full-size (clamped to MAX_FRAME_EDGE=960) and resized thumbnail
    full_img = call(store, "GET", f"/review/frames/{item['frameId']}")
    assert full_img.status_code == 200
    assert full_img.headers["cache-control"] == "private, max-age=31536000, immutable"
    with Image.open(io.BytesIO(full_img.content)) as im:
        assert max(im.size) == 960

    thumb_img = call(store, "GET", f"/review/frames/{item['frameId']}", params={"w": 160})
    assert thumb_img.status_code == 200
    with Image.open(io.BytesIO(thumb_img.content)) as im:
        assert im.width == 160

    # Appears in GET /review
    listed = call(store, "GET", "/review", params={"tzOffset": 300})
    assert listed.status_code == 200
    assert len(listed.json()["items"]) == 1

    # Approve and correct SKU to HEINZ-570
    resolved = call(
        store,
        "POST",
        "/review/REV-0001/resolve",
        params={"tzOffset": 300},
        json={"action": "approve", "sku": "HEINZ-570", "useForTraining": True},
    )
    assert resolved.status_code == 200
    body = resolved.json()
    assert body["action"] == "approve"
    assert body["sku"] == "HEINZ-570"
    assert body["trained"] is True
    assert body["correctedToday"] == 1
    assert body["approvedTotal"] == 1

    # Approved files written in YOLO normalized center format: cx=0.4, cy=0.4, bw=0.4, bh=0.6
    assert store.exists("review/approved/REV-0001.jpg")
    label = store.get("review/approved/REV-0001.txt").decode().strip()
    assert label == "0 0.400000 0.400000 0.400000 0.600000"
    meta = json.loads(store.get("review/approved/REV-0001.json"))
    assert meta["sku"] == "HEINZ-570"
    assert meta["suggestedSku"] == "COKE-330"

    # Pending frame cleaned up & queue now empty
    assert not store.exists(f"review/frames/{item['frameId']}.jpg")
    after = call(store, "GET", "/review", params={"tzOffset": 300}).json()
    assert after["items"] == []
    assert after["correctedToday"] == 1
    assert after["approvedTotal"] == 1

    # Dataset summary + Overview correctedToday reflect the approval
    assert call(store, "GET", "/dataset").json() == {"scans": 1, "bySku": {"HEINZ-570": 1}, "negatives": 0}
    ov = call(store, "GET", "/overview", params={"tzOffset": 300}).json()
    assert ov["correctedToday"] == 1


def test_approve_without_training_and_dismiss(store, monkeypatch):
    t1 = datetime(2026, 12, 6, 16, 0, tzinfo=UTC).timestamp()
    monkeypatch.setattr(telemetry, "clock", lambda: t1)

    r1 = call(
        store,
        "POST",
        "/review",
        files={"file": ("a.jpg", make_jpeg(), "image/jpeg")},
        data={"suggested_sku": "COKE-330", "confidence": "0.5", "x": "10", "y": "10", "w": "30", "h": "30"},
    ).json()
    r2 = call(
        store,
        "POST",
        "/review",
        files={"file": ("b.jpg", make_jpeg(), "image/jpeg")},
        data={"suggested_sku": "NUT-750", "confidence": "0.4", "x": "15", "y": "15", "w": "30", "h": "30", "reason": "removed_at_kiosk"},
    ).json()

    # Approve r1 with useForTraining=False
    res1 = call(
        store,
        "POST",
        f"/review/{r1['id']}/resolve",
        json={"action": "approve", "sku": "COKE-330", "useForTraining": False},
    )
    assert res1.status_code == 200
    assert res1.json()["trained"] is False
    assert res1.json()["correctedToday"] == 1
    assert res1.json()["approvedTotal"] == 0
    assert not store.exists(f"review/approved/{r1['id']}.json")

    # Dismiss r2 via DELETE
    res2 = call(store, "DELETE", f"/review/{r2['id']}")
    assert res2.status_code == 200
    assert res2.json()["action"] == "dismiss"
    assert res2.json()["correctedToday"] == 1
    assert not store.exists(f"review/frames/{r2['frameId']}.jpg")


def test_review_validation_errors(store):
    bad_mime = call(
        store,
        "POST",
        "/review",
        files={"file": ("note.txt", b"hello", "text/plain")},
    )
    assert bad_mime.status_code == 415

    bad_img = call(
        store,
        "POST",
        "/review",
        files={"file": ("bad.jpg", b"not-a-jpeg", "image/jpeg")},
    )
    assert bad_img.status_code == 400

    missing_frame = call(store, "GET", "/review/frames/not-a-hex-id")
    assert missing_frame.status_code == 404

    ok = call(
        store,
        "POST",
        "/review",
        files={"file": ("ok.jpg", make_jpeg(), "image/jpeg")},
        data={"suggested_sku": "COKE-330", "confidence": "0.5"},
    ).json()
    unknown_sku = call(
        store,
        "POST",
        f"/review/{ok['id']}/resolve",
        json={"action": "approve", "sku": "NO-SUCH-SKU"},
    )
    assert unknown_sku.status_code == 400


def enqueue(store, box=(20, 10, 40, 60)):
    x, y, w, h = box
    return call(
        store,
        "POST",
        "/review",
        files={"file": ("f.jpg", make_jpeg(), "image/jpeg")},
        data={"suggested_sku": "COKE-330", "confidence": "0.4", "x": x, "y": y, "w": w, "h": h},
    ).json()


def test_approve_with_redrawn_box_uses_the_reviewers_box(store):
    item = enqueue(store, box=(0, 0, 100, 100))
    res = call(
        store,
        "POST",
        f"/review/{item['id']}/resolve",
        json={"action": "approve", "sku": "COKE-330", "box": {"x": 10, "y": 20, "w": 30, "h": 40}},
    )
    assert res.status_code == 200 and res.json()["trained"] is True
    assert store.get(f"review/approved/{item['id']}.txt").decode().strip() == "0 0.250000 0.400000 0.300000 0.400000"
    meta = json.loads(store.get(f"review/approved/{item['id']}.json"))
    assert meta["box"] == {"x": 10, "y": 20, "w": 30, "h": 40}
    assert meta["modelBox"] == {"x": 0.0, "y": 0.0, "w": 100.0, "h": 100.0}


def test_approve_rejects_an_empty_redrawn_box(store):
    item = enqueue(store)
    res = call(
        store,
        "POST",
        f"/review/{item['id']}/resolve",
        json={"action": "approve", "sku": "COKE-330", "box": {"x": 10, "y": 10, "w": 0, "h": 5}},
    )
    assert res.status_code == 400 and res.json()["detail"]["code"] == "invalid_box"
    assert call(store, "GET", "/review").json()["items"][0]["id"] == item["id"]  # still queued


def test_no_product_saves_a_hard_negative(store):
    item = enqueue(store)
    res = call(store, "POST", f"/review/{item['id']}/resolve", json={"action": "no_product"})
    assert res.status_code == 200
    assert res.json()["trained"] is True and res.json()["sku"] is None
    assert res.json()["correctedToday"] == 1
    assert store.get(f"review/approved/{item['id']}.txt") == b""
    assert json.loads(store.get(f"review/approved/{item['id']}.json"))["negative"] is True
    assert call(store, "GET", "/dataset").json() == {"scans": 1, "bySku": {}, "negatives": 1}
