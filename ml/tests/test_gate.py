"""Unit tests for the retrain swipe gate (ml/scripts/gate.py, #16) and parallel dataset materialize.

Uses synthetic OpenCV videos and stubbed YOLO models so CI can run these without the ml group or a GPU.
"""

import json
from types import SimpleNamespace

import cv2
import gate
import numpy as np
import publish_model
import pytest
from annotate import add_capture, annotate
from dataset import build, materialize
from store import Store


def _make_video(path, *, frames=6, color=(0, 0, 255), size=(64, 48)):
    """Solid-color BGR clip; the stub detector identifies the product by frame color."""
    path.parent.mkdir(parents=True, exist_ok=True)
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, size)
    frame = np.full((size[1], size[0], 3), color, dtype=np.uint8)
    for _ in range(frames):
        out.write(frame)
    out.release()
    return path


class _FakeBoxes:
    def __init__(self, detections: list[tuple[int, float]]):
        self.cls = np.array([c for c, _ in detections], dtype=np.float32)
        self.conf = np.array([p for _, p in detections], dtype=np.float32)

    def __len__(self):
        return len(self.cls)


class _ColorModel:
    """Stub YOLO predictor: maps dominant RGB channel (R->0, G->1, B->2) to a class detection."""

    def __init__(self, names: dict[int, str], *, wrong_class: int | None = None):
        self.names = names
        self.wrong_class = wrong_class

    def predict(self, batch, conf=0.25, verbose=False):
        results = []
        for im in batch:
            arr = np.asarray(im)
            cls = int(arr.mean(axis=(0, 1)).argmax())
            if self.wrong_class is not None:
                cls = self.wrong_class
            boxes = _FakeBoxes([(cls, 0.9)]) if 0.9 >= conf else _FakeBoxes([])
            results.append(SimpleNamespace(boxes=boxes))
        return results


def test_dataset_classes_parses_mapping_and_list_yaml(tmp_path):
    (tmp_path / "data.yaml").write_text(
        "# comment\ntrain: images/train\nval: images/val\nnames:\n  0: COKE-330  # inline\n  1: 'HEINZ-570'\n",
        encoding="utf-8",
    )
    assert gate.dataset_classes(tmp_path) == {"0": "COKE-330", "1": "HEINZ-570"}

    (tmp_path / "data.yaml").write_text("names:\n  - COKE-330\n  - HEINZ-570\n", encoding="utf-8")
    assert gate.dataset_classes(tmp_path) == {"0": "COKE-330", "1": "HEINZ-570"}

    (tmp_path / "data.yaml").write_text("train: images/train\n", encoding="utf-8")
    with pytest.raises(ValueError, match="No classes"):
        gate.dataset_classes(tmp_path)


def summary(per_sku):
    """Gate totals from {sku: (right, wrong, rescan)}."""
    totals = {k: sum(v[i] for v in per_sku.values()) for i, k in enumerate(gate.OUTCOMES)}
    clips = sum(totals.values())
    return totals | {
        "clips": clips,
        "accuracy": totals["right"] / clips if clips else 0.0,
        "per_sku": {s: {"clips": sum(v), "right": v[0], "wrong": v[1], "rescan": v[2]} for s, v in per_sku.items()},
    }


FIVE = ["COKE-330", "HEINZ-570", "BJ-473", "NUT-750", "PRD-004"]


def test_decide_promotes_at_the_thresholds_and_not_worse_than_latest():
    # 18/20 right (90%), 1 wrong (5%), latest had 17 right
    cand = summary({s: (4, 0, 0) for s in FIVE[:3]} | {"NUT-750": (3, 1, 0), "PRD-004": (3, 0, 1)})
    base = summary({s: (4, 0, 0) for s in FIVE[:4]} | {"PRD-004": (1, 0, 3)})
    ok, reasons = gate.decide(cand, base)
    assert ok, reasons


def test_decide_refuses_on_accuracy_and_wrong_charges():
    cand = summary({s: (4, 0, 1) for s in FIVE[:4]} | {"PRD-004": (2, 3, 0)})  # 18 right, 3 wrong
    ok, reasons = gate.decide(cand, None)
    assert not ok
    assert any("below the 90% floor" in r for r in reasons)
    assert any("3/25 swipe clips charged the wrong product" in r for r in reasons)


def test_decide_refuses_when_worse_than_latest():
    cand = summary({s: (5, 0, 0) for s in FIVE[:4]} | {"PRD-004": (4, 1, 0)})  # 24 right, 1 wrong
    base = summary({s: (5, 0, 0) for s in FIVE[:4]} | {"PRD-004": (4, 0, 1)})  # 24 right, 0 wrong
    ok, reasons = gate.decide(cand, base)
    assert not ok
    assert any("worse than the current model" in r for r in reasons)


def test_decide_first_model_and_edge_rules():
    ok, reasons = gate.decide(summary({s: (5, 0, 0) for s in FIVE}), None)
    assert ok and "no published model to compare against" in reasons
    assert gate.decide(summary({}), None)[0] is False
    # 18/20 right and 1/20 wrong are exactly the limits; one product with nothing right still fails
    assert gate.decide(summary({"A": (18, 1, 1)}), None)[0] is True
    assert gate.decide(summary({"A": (17, 1, 2)}), None)[0] is False
    assert gate.decide(summary({"A": (18, 2, 0)}), None)[0] is False
    ok, reasons = gate.decide(summary({"A": (15, 0, 0), "NEW-001": (0, 0, 1)}), None)
    assert not ok and any("NEW-001" in r for r in reasons)


def at_kiosk_rate(*tops, step=67):
    return [(i * step, top) for i, top in enumerate(tops)]


def test_charge_first_sku_to_reach_the_vote():
    # B leads early but A reaches the vote (2.5) first
    tops = at_kiosk_rate(("B", 0.9), ("B", 0.9), ("A", 0.9), ("A", 0.9), ("A", 0.8), ("B", 0.9))
    assert gate.charge(tops) == "A"
    assert gate.charge(at_kiosk_rate(("A", 0.6), None, ("A", 0.6), ("A", 0.6))) is None


def test_charge_votes_reset_after_the_frame_is_empty_long_enough():
    # 7 empty frames 67 ms apart span 402 ms: votes kept. 8 span 469 ms: votes cleared, like REARM_EMPTY_MS.
    hit = ("A", 0.9)
    assert gate.charge(at_kiosk_rate(hit, hit, *[None] * 7, hit)) == "A"
    assert gate.charge(at_kiosk_rate(hit, hit, *[None] * 8, hit)) is None


def test_val_metrics_reads_best_epoch_from_ultralytics_csv(tmp_path):
    run_dir = tmp_path / "runs" / "detect" / "retrain"
    weights = run_dir / "weights" / "best.pt"
    weights.parent.mkdir(parents=True)
    weights.write_bytes(b"w")
    assert gate.val_metrics(weights) is None

    (run_dir / "results.csv").write_text(
        "  epoch, metrics/mAP50(B), metrics/mAP50-95(B)\n"
        "      1,          0.80000,            0.55000\n"
        "      2,          0.95000,            0.82000\n"
        "      3,          0.94000,            0.80000\n",
        encoding="utf-8",
    )
    assert gate.val_metrics(weights) == {
        "epoch": 2,
        "epochs_run": 3,
        "mAP50": 0.95,
        "mAP50-95": 0.82,
    }


def test_gate_and_publish_end_to_end_with_starter_baseline(tmp_path):
    store_dir = tmp_path / "store"
    store = Store(str(store_dir))

    # Publish a starter baseline that uses v4 class names (not SKUs) — gate must still map it via class id.
    starter_weights = tmp_path / "starter.pt"
    starter_weights.write_bytes(b"starter")
    publish_model.publish(starter_weights, str(store_dir), version="v0", dataset="v4", force=True)

    # Materialized dataset with two SKUs (0=COKE-330 red, 1=HEINZ-570 green)
    ds = tmp_path / "ds-v1"
    ds.mkdir()
    (ds / "data.yaml").write_text(
        "train: images/train\nval: images/val\nnames:\n  0: COKE-330\n  1: HEINZ-570\n",
        encoding="utf-8",
    )
    # BGR: (0,0,255)=red -> RGB R(0)=COKE-330; (0,255,0)=green -> RGB G(1)=HEINZ-570
    _make_video(ds / "swipes" / "COKE-330" / "c1.mp4", color=(0, 0, 255))
    _make_video(ds / "swipes" / "COKE-330" / "c2.mp4", color=(0, 0, 255))
    _make_video(ds / "swipes" / "HEINZ-570" / "h1.mp4", color=(0, 255, 0))
    _make_video(ds / "swipes" / "HEINZ-570" / "h2.mp4", color=(0, 255, 0))

    bad_weights = tmp_path / "bad" / "weights" / "best.pt"
    bad_weights.parent.mkdir(parents=True)
    bad_weights.write_bytes(b"bad")

    good_weights = tmp_path / "good" / "weights" / "best.pt"
    good_weights.parent.mkdir(parents=True)
    good_weights.write_bytes(b"good")

    def loader(path):
        data = path.read_bytes()
        if data == b"starter":
            return _ColorModel({0: "coca_cola", 1: "ketchup"})
        if data == b"bad":
            return _ColorModel({0: "COKE-330", 1: "HEINZ-570"}, wrong_class=0)
        return _ColorModel({0: "COKE-330", 1: "HEINZ-570"})

    # Bad candidate fails and cannot overwrite models/latest.json
    bad_result = gate.run(str(store_dir), ds, bad_weights, load_model=loader)
    assert not bad_result["passed"]
    assert bad_result["baseline"]["version"] == "v0"
    assert bad_result["baseline"]["right"] == 4
    assert bad_result["candidate"]["right"] == 2
    with pytest.raises(publish_model.GateRefused):
        publish_model.publish(bad_weights, str(store_dir), version="v1-bad", dataset="v1", gate=bad_result)
    assert json.loads(store.get("models/latest.json"))["version"] == "v0"
    # retrain.py keeps a refused model with its scores (#16), still without touching latest.json
    kept = publish_model.publish(
        bad_weights, str(store_dir), version="v1-bad", dataset="v1", gate=bad_result, promote=False, extra={"seeds": []}
    )
    assert kept is None
    report = json.loads(store.get("models/v1-bad/report.json"))
    assert report["gate"]["passed"] is False
    assert report["gate"]["candidate_swipes"]["wrong"] == 2
    assert report["seeds"] == []
    assert json.loads(store.get("models/latest.json"))["version"] == "v0"

    # Good candidate passes and promotes cleanly
    good_result = gate.run(str(store_dir), ds, good_weights, load_model=loader)
    assert good_result["passed"]
    assert good_result["candidate"]["right"] == 4
    latest = publish_model.publish(good_weights, str(store_dir), version="v1", dataset="v1", gate=good_result)
    assert latest["version"] == "v1"
    report = json.loads(store.get("models/v1/report.json"))
    assert report["gate"]["passed"] is True
    assert report["gate"]["forced"] is False
    assert report["gate"]["baseline"] == "v0"
    assert report["gate"]["candidate_swipes"]["right"] == 4
    assert report["gate"]["baseline_swipes"]["right"] == 4


def test_parallel_materialize_handles_multiple_captures_across_splits(tmp_path):
    store = Store(str(tmp_path / "store"))
    def fake_detect(_jpg):
        return [0.5, 0.5, 0.2, 0.2]

    skus = [("COKE-330", "0"), ("HEINZ-570", "1"), ("BJ-473", "2"), ("NUT-750", "3")]
    for sku, _ in skus:
        for kind in ("train", "val", "swipe"):
            cid = add_capture(store, _make_video(tmp_path / f"{sku}_{kind}.mp4", frames=10), sku, kind)
            annotate(store, cid, detect=fake_detect)

    m = build(store, "20261203T180000Z")
    out = tmp_path / "yolo"
    materialize(store, m["version"], out, workers=4)

    for split in ("train", "val"):
        labels = list((out / "labels" / split).glob("*.txt"))
        images = list((out / "images" / split).glob("*.jpg"))
        assert len(labels) == len(images) == 4 * 3  # 4 SKUs * 3 frames (1s @ 3fps)
        assert {p.read_text().split()[0] for p in labels} == {"0", "1", "2", "3"}
    assert len(list((out / "swipes").glob("*/*.mp4"))) == 4
