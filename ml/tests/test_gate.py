"""Unit tests for the retrain accuracy gate (ml/scripts/gate.py) and parallel dataset materialize.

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


def test_decide_enforces_all_four_gate_rules():
    def summary(per_sku):
        clips = sum(v["clips"] for v in per_sku.values())
        right = sum(v["right"] for v in per_sku.values())
        return {
            "clips": clips,
            "right": right,
            "accuracy": right / clips if clips else 0.0,
            "per_sku": per_sku,
        }

    # 1. No swipe clips
    ok, reasons = gate.decide(summary({}), None, min_accuracy=0.75, tolerance=1)
    assert not ok
    assert any("no swipe clips" in r for r in reasons)

    # 2. Below accuracy floor
    cand = summary({"COKE-330": {"clips": 2, "right": 1}, "HEINZ-570": {"clips": 2, "right": 1}})
    ok, reasons = gate.decide(cand, None, min_accuracy=0.75, tolerance=1)
    assert not ok
    assert any("below" in r for r in reasons)

    # 3. High overall accuracy, but one SKU gets 0 right (missed new product)
    cand = summary({"COKE-330": {"clips": 5, "right": 5}, "NEW-001": {"clips": 1, "right": 0}})
    ok, reasons = gate.decide(cand, None, min_accuracy=0.75, tolerance=1)
    assert not ok
    assert any("NEW-001" in r for r in reasons)

    # 4. Regresses vs baseline by more than tolerance
    cand = summary({"COKE-330": {"clips": 4, "right": 3}, "HEINZ-570": {"clips": 4, "right": 3}})
    base = summary({"COKE-330": {"clips": 4, "right": 4}, "HEINZ-570": {"clips": 4, "right": 4}})
    ok, reasons = gate.decide(cand, base, min_accuracy=0.75, tolerance=1)
    assert not ok
    assert any("regresses" in r for r in reasons)

    # Passes within tolerance (7 vs 8 with tolerance 1)
    cand_ok = summary({"COKE-330": {"clips": 4, "right": 4}, "HEINZ-570": {"clips": 4, "right": 3}})
    ok, _ = gate.decide(cand_ok, base, min_accuracy=0.75, tolerance=1)
    assert ok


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
