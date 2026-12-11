import asyncio
import io
import json
import os
import threading
import time
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image
from store import Store

from app import inference
from app.inference import (
    ModelReloader,
    ModelUnavailable,
    RawDetection,
    parse_pointer,
    reset_predictor,
    start_model_watcher,
    stop_model_watcher,
)
from app.main import app, require_predictor

WIDTH, HEIGHT = 640, 480


def png_bytes(width=WIDTH, height=HEIGHT):
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (120, 40, 40)).save(buffer, format="PNG")
    return buffer.getvalue()


class FakePredictor:
    def __init__(self, detections):
        self.detections = detections
        self.calls = 0

    def predict(self, image):
        self.calls += 1
        return self.detections


def post(data, content_type="image/png", predictor=None, form=None):
    async def run():
        if predictor is not None:
            app.dependency_overrides[require_predictor] = lambda: predictor
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                return await client.post(
                    "/recognize",
                    files={"file": ("frame.png", data, content_type)},
                    data=form,
                )
        finally:
            app.dependency_overrides.clear()

    return asyncio.run(run())


def test_known_detection_maps_to_catalog():
    # Box (64, 48, 192, 240) on 640x480 -> 10%, 10%, 20%, 40%.
    predictor = FakePredictor([RawDetection(0, 0.93, (64, 48, 192, 240))])
    response = post(png_bytes(), predictor=predictor)

    assert response.status_code == 200
    body = response.json()
    assert body["items"] == [
        {
            "key": "COKE-330",
            "sku": "COKE-330",
            "name": "Coca-Cola 330ml",
            "price": 1.99,
            "art": "can",
        }
    ]
    assert body["detections"] == [
        {
            "label": "Coca-Cola 330ml",
            "sku": "COKE-330",
            "class_id": 0,
            "confidence": 0.93,
            "x": 10.0,
            "y": 10.0,
            "w": 20.0,
            "h": 40.0,
        }
    ]
    assert body["image"] == {"width": WIDTH, "height": HEIGHT}
    assert predictor.calls == 1


def test_no_detections_is_a_success():
    response = post(png_bytes(), predictor=FakePredictor([]))

    assert response.status_code == 200
    assert response.json() == {
        "items": [],
        "detections": [],
        "image": {"width": WIDTH, "height": HEIGHT},
        "add": None,
        "charge": 0,
        "review": None,
        "skipped": False,
    }


def test_only_a_detection_counts_as_activity(tmp_path, monkeypatch):
    activity = tmp_path / "last-detection"
    monkeypatch.setenv("AVC_ACTIVITY_FILE", str(activity))

    post(png_bytes(), predictor=FakePredictor([]))
    assert not activity.exists()

    post(png_bytes(), predictor=FakePredictor([RawDetection(0, 0.93, (64, 48, 192, 240))]))
    assert activity.exists()


def test_unknown_class_id_is_ignored():
    predictor = FakePredictor([RawDetection(99, 0.99, (0, 0, 10, 10))])
    response = post(png_bytes(), predictor=predictor)

    assert response.status_code == 200
    assert response.json()["items"] == []
    assert response.json()["detections"] == []


def test_detections_sorted_and_items_deduplicated():
    predictor = FakePredictor(
        [
            RawDetection(3, 0.40, (0, 0, 64, 48)),
            RawDetection(0, 0.95, (64, 48, 192, 240)),
            RawDetection(0, 0.60, (128, 96, 256, 192)),
        ]
    )
    body = post(png_bytes(), predictor=predictor).json()

    assert [d["confidence"] for d in body["detections"]] == [0.95, 0.6, 0.4]
    assert [i["sku"] for i in body["items"]] == ["COKE-330", "NUT-750"]


def test_undecodable_upload_is_a_client_error():
    response = post(b"this is not an image", predictor=FakePredictor([]))

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "invalid_image"


def test_non_image_content_type_is_rejected():
    response = post(png_bytes(), content_type="text/plain", predictor=FakePredictor([]))

    assert response.status_code == 415
    assert response.json()["detail"]["code"] == "unsupported_media_type"


def test_oversized_upload_is_rejected():
    response = post(b"x" * (10 * 1024 * 1024 + 1), predictor=FakePredictor([]))

    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "image_too_large"


def test_missing_weights_is_unavailable():
    previous = os.environ.get("AVC_MODEL_PATH")
    os.environ["AVC_MODEL_PATH"] = "ml/model/does-not-exist.pt"
    reset_predictor()
    try:
        response = post(png_bytes())
    finally:
        reset_predictor()
        if previous is None:
            del os.environ["AVC_MODEL_PATH"]
        else:
            os.environ["AVC_MODEL_PATH"] = previous

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "model_unavailable"


def _write_model(store: Store, version: str, payload: bytes, *, publish: bool = True) -> None:
    key = f"models/{version}/best.pt"
    store.put(key, payload)
    if publish:
        store.put(
            "models/latest.json",
            json.dumps({"version": version, "weights": key, "dataset": "test"}).encode(),
        )


def test_parse_pointer_handles_gcs_local_and_weights(tmp_path, monkeypatch):
    monkeypatch.delenv("AVC_STORE", raising=False)
    assert parse_pointer("ml/model/best.pt") is None
    assert parse_pointer("gs://my-bucket/models/latest.json") == ("gs://my-bucket", "models/latest.json")

    local_ptr = tmp_path / "models" / "latest.json"
    assert parse_pointer(str(local_ptr)) == (str(tmp_path), "models/latest.json")

    with pytest.raises(ModelUnavailable):
        parse_pointer("gs://my-bucket/models/best.pt")


def test_latest_json_hot_swap_warms_up_reloads_catalog_and_never_blocks(tmp_path, monkeypatch):
    store_dir = tmp_path / "store"
    cache_dir = tmp_path / "cache"
    store = Store(str(store_dir))

    catalog_doc = json.loads((Path(__file__).parents[1] / "app" / "catalog.json").read_text(encoding="utf-8"))
    store.put("catalog.json", json.dumps(catalog_doc).encode())
    _write_model(store, "v1", b"0")  # payload encodes class_id to return

    v2_loading = threading.Event()
    allow_v2_finish = threading.Event()
    warmups: list[tuple[str, tuple[int, int]]] = []

    class ScriptedPredictor:
        def __init__(self, weights: Path, conf: float) -> None:
            raw_class = int(weights.read_bytes().decode())
            self.class_id = raw_class
            self.weights_name = weights.name
            self.calls = 0
            if raw_class == 4:
                v2_loading.set()
                assert allow_v2_finish.wait(timeout=5.0)

        def predict(self, image: Image.Image) -> list[RawDetection]:
            self.calls += 1
            if self.calls == 1:
                warmups.append((self.weights_name, image.size))
            return [RawDetection(self.class_id, 0.91, (64, 48, 192, 240))]

    monkeypatch.setenv("AVC_STORE", str(store_dir))
    monkeypatch.setenv("AVC_MODEL_PATH", str(store_dir / "models" / "latest.json"))
    monkeypatch.setenv("AVC_MODEL_CACHE_DIR", str(cache_dir))
    monkeypatch.setenv("AVC_MODEL_POLL_SECONDS", "0.05")
    monkeypatch.setattr(inference, "YoloPredictor", ScriptedPredictor)

    reset_predictor()
    try:
        start_model_watcher()
        assert inference.get_model_version() == "v1"
        assert warmups == [("v1.pt", (640, 640))]

        # First scan serves v1 (COKE-330) without triggering warmup again.
        r1 = post(png_bytes())
        assert r1.status_code == 200
        assert [i["sku"] for i in r1.json()["items"]] == ["COKE-330"]

        # Add a new product (class_id 4) to catalog.json and publish v2.
        catalog_doc["products"].append(
            {
                "class_id": 4,
                "sku": "PRD-004",
                "name": "Sparkling Water",
                "price": 2.25,
                "art": "can",
                "category": "Drinks",
                "retired": False,
            }
        )
        store.put("catalog.json", json.dumps(catalog_doc).encode())
        _write_model(store, "v2", b"4")

        # Wait until the background thread starts loading v2, and prove scans keep serving v1 immediately.
        assert v2_loading.wait(timeout=3.0)
        mid_swap = post(png_bytes())
        assert mid_swap.status_code == 200
        assert [i["sku"] for i in mid_swap.json()["items"]] == ["COKE-330"]

        # Let v2 finish loading and warming up; wait for the atomic swap.
        allow_v2_finish.set()
        deadline = time.monotonic() + 3.0
        while inference.get_model_version() != "v2" and time.monotonic() < deadline:
            time.sleep(0.02)
        assert inference.get_model_version() == "v2"
        assert warmups == [("v1.pt", (640, 640)), ("v2.pt", (640, 640))]

        # Next scan serves v2 with the reloaded catalog entry, and old cached weights are pruned.
        r2 = post(png_bytes())
        assert r2.status_code == 200
        assert [i["sku"] for i in r2.json()["items"]] == ["PRD-004"]
        assert r2.json()["items"][0]["price"] == 2.25
        assert sorted(p.name for p in cache_dir.glob("*.pt")) == ["v2.pt"]
    finally:
        stop_model_watcher()
        reset_predictor()


def test_latest_json_failed_swap_keeps_current_model_and_skips_unchanged(tmp_path):
    store = Store(str(tmp_path / "store"))
    cache_dir = tmp_path / "cache"
    _write_model(store, "v1", b"ok-v1")

    loads: list[str] = []

    class FakeLoaderPredictor:
        def __init__(self, weights: Path, conf: float) -> None:
            content = weights.read_bytes()
            loads.append(weights.name)
            if content == b"corrupt":
                raise ModelUnavailable("corrupt checkpoint")
            self.tag = content.decode()

        def predict(self, image: Image.Image) -> list[RawDetection]:
            return [RawDetection(0, 0.9, (0, 0, 10, 10))]

    reloader = ModelReloader(store, "models/latest.json", 0.35, loader=FakeLoaderPredictor, cache_dir=cache_dir)
    assert reloader.check_once() is True
    assert reloader.version == "v1"
    assert reloader.current().tag == "ok-v1"

    # Polling again with the same version does nothing.
    assert reloader.check_once() is False
    assert loads == ["v1.pt"]

    # Point latest.json at missing weights -> keeps v1.
    store.put(
        "models/latest.json",
        json.dumps({"version": "v2", "weights": "models/v2/missing.pt"}).encode(),
    )
    assert reloader.check_once() is False
    assert reloader.version == "v1"
    assert reloader.current().tag == "ok-v1"

    # Point latest.json at corrupt weights -> keeps v1.
    _write_model(store, "v3", b"corrupt")
    assert reloader.check_once() is False
    assert reloader.version == "v1"
    assert reloader.current().tag == "ok-v1"

    # Invalid JSON in latest.json -> keeps v1.
    store.put("models/latest.json", b"{not-json")
    assert reloader.check_once() is False
    assert reloader.version == "v1"

    # Publish a good v4 -> swaps cleanly.
    _write_model(store, "v4", b"ok-v4")
    assert reloader.check_once() is True
    assert reloader.version == "v4"
    assert reloader.current().tag == "ok-v4"


def test_watcher_recovers_when_latest_json_appears_after_startup(tmp_path, monkeypatch):
    store_dir = tmp_path / "store"
    store = Store(str(store_dir))

    class StubPredictor:
        def __init__(self, weights: Path, conf: float) -> None:
            self.weights = weights

        def predict(self, image: Image.Image) -> list[RawDetection]:
            return [RawDetection(1, 0.88, (0, 0, 64, 48))]

    monkeypatch.setenv("AVC_MODEL_PATH", str(store_dir / "models" / "latest.json"))
    monkeypatch.setenv("AVC_MODEL_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("AVC_MODEL_POLL_SECONDS", "0.05")
    monkeypatch.setattr(inference, "YoloPredictor", StubPredictor)

    reset_predictor()
    try:
        start_model_watcher()
        # No latest.json yet -> 503 immediately without crashing startup.
        r_missing = post(png_bytes())
        assert r_missing.status_code == 503
        assert r_missing.json()["detail"]["code"] == "model_unavailable"

        # Publish v1 -> background thread picks it up without restarting the app.
        _write_model(store, "v1", b"weights")
        deadline = time.monotonic() + 3.0
        while inference.get_model_version() != "v1" and time.monotonic() < deadline:
            time.sleep(0.02)
        assert inference.get_model_version() == "v1"

        r_ready = post(png_bytes())
        assert r_ready.status_code == 200
        assert [i["sku"] for i in r_ready.json()["items"]] == ["HEINZ-570"]
    finally:
        stop_model_watcher()
        reset_predictor()


def test_publish_model_writes_weights_report_and_latest_pointer(tmp_path):
    import publish_model

    weights = tmp_path / "best.pt"
    weights.write_bytes(b"fake-yolo-weights")
    store_dir = tmp_path / "store"

    latest = publish_model.publish(
        weights, str(store_dir), version="20261202T050000Z", dataset="v4", force=True
    )

    assert latest == {
        "version": "20261202T050000Z",
        "weights": "models/20261202T050000Z/best.pt",
        "dataset": "v4",
    }
    store = Store(str(store_dir))
    assert store.get("models/20261202T050000Z/best.pt") == b"fake-yolo-weights"
    report = json.loads(store.get("models/20261202T050000Z/report.json"))
    assert report["version"] == "20261202T050000Z"
    assert report["dataset"] == "v4"
    assert report["gate"]["passed"] is True
    assert report["gate"]["forced"] is True
    assert json.loads(store.get("models/latest.json")) == latest


def test_publish_model_enforces_passed_gate_and_matching_checksum(tmp_path):
    import publish_model

    weights = tmp_path / "best.pt"
    weights.write_bytes(b"candidate-weights")
    store_dir = tmp_path / "store"
    store = Store(str(store_dir))

    # Refuses without a gate (and uploads nothing)
    with pytest.raises(publish_model.GateRefused, match="No gate result"):
        publish_model.publish(weights, str(store_dir), version="v2", dataset="ds2")
    assert not store.exists("models/latest.json")
    assert not store.exists("models/v2/best.pt")

    # Refuses a failed gate
    failed_gate = {
        "passed": False,
        "reasons": ["below the 75% floor"],
        "weights_sha256": publish_model.sha256(weights),
        "candidate": {"clips": 4, "right": 2, "accuracy": 0.5, "per_sku": {}},
        "baseline": None,
        "rules": {"min_accuracy": 0.75, "tolerance": 1, "conf": 0.25},
    }
    with pytest.raises(publish_model.GateRefused, match="Gate failed"):
        publish_model.publish(weights, str(store_dir), version="v2", dataset="ds2", gate=failed_gate)
    assert not store.exists("models/latest.json")

    # Refuses when gate.json was generated for different weights
    wrong_hash_gate = failed_gate | {"passed": True, "weights_sha256": "0" * 64}
    with pytest.raises(publish_model.GateRefused, match="different weights"):
        publish_model.publish(weights, str(store_dir), version="v2", dataset="ds2", gate=wrong_hash_gate)
    assert not store.exists("models/latest.json")

    # Succeeds when gate passed and matches weights sha256
    passed_gate = failed_gate | {
        "passed": True,
        "reasons": ["4/4 swipe clips right (100%)"],
        "candidate": {"clips": 4, "right": 4, "accuracy": 1.0, "per_sku": {"COKE-330": {"clips": 4, "right": 4}}},
        "val": {"epoch": 12, "epochs_run": 32, "mAP50": 0.96, "mAP50-95": 0.81},
    }
    latest = publish_model.publish(weights, str(store_dir), version="v2", dataset="ds2", gate=passed_gate)
    assert latest["version"] == "v2"
    report = json.loads(store.get("models/v2/report.json"))
    assert report["gate"]["passed"] is True
    assert report["gate"]["forced"] is False
    assert report["gate"]["candidate_swipes"]["accuracy"] == 1.0
    assert report["val"]["mAP50-95"] == 0.81
    assert json.loads(store.get("models/latest.json")) == latest

def stream_post(predictor, stream, t):
    return post(png_bytes(), predictor=predictor, form={"stream": stream, "t": str(t)}).json()


def test_stream_votes_server_side_and_charges_once_per_swipe():
    from app import streams

    streams.reset()
    predictor = FakePredictor([RawDetection(0, 0.9, (64, 48, 192, 240))])
    bodies = [stream_post(predictor, "k1", t) for t in (0, 67, 134, 201)]
    # 0.9 x 3 >= 2.5: charged once (charge 1), repeated while in view so one lost reply doesn't lose it
    assert [(b["add"] and b["add"]["sku"], b["charge"]) for b in bodies] == [
        (None, 0),
        (None, 0),
        ("COKE-330", 1),
        ("COKE-330", 1),
    ]
    assert post(png_bytes(), predictor=predictor).json()["add"] is None  # no stream: an old kiosk votes itself

    # An older frame arriving after a newer one is skipped before inference.
    calls = predictor.calls
    assert stream_post(predictor, "k1", 100)["skipped"] and predictor.calls == calls

    # The item leaves the frame for REARM_EMPTY_MS, then the next swipe charges again.
    predictor.detections = []
    for t in (300, 800):
        stream_post(predictor, "k1", t)
    predictor.detections = [RawDetection(0, 1.0, (64, 48, 192, 240))]
    first, second, third = (stream_post(predictor, "k1", t) for t in (900, 967, 1034))
    assert first["add"] is None and second["add"] is None
    assert (third["add"]["sku"], third["charge"]) == ("COKE-330", 2)


def test_stream_flags_one_low_confidence_frame_per_swipe():
    from app import streams

    streams.reset()
    predictor = FakePredictor([RawDetection(0, 0.4, (64, 48, 192, 240))])
    assert [stream_post(predictor, "k2", t)["review"] for t in (0, 67)] == ["low_confidence", None]
