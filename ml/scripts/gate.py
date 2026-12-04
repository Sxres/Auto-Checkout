"""Retrain gate: judge a candidate checkpoint on the dataset's held-out swipe clips before it may be published.

Usage (inside the GPU container, or locally with the ml group):
    python ml/scripts/gate.py gs://autocheckout-412 /tmp/ds-<version> runs/detect/retrain/weights/best.pt
    python ml/scripts/publish_model.py runs/detect/retrain/weights/best.pt gs://autocheckout-412 \
        --gate runs/detect/retrain/gate.json --dataset <version>

Swipes are scored the way ml/scripts/evaluate.py scores them (see ml/README.md): every frame, normalized like
the dataset, and each frame's top box adds its confidence to its class; the clip goes to the highest total.
The currently published model (models/latest.json) is scored on the same clips as the baseline.

The candidate passes when all of these hold:
  1. the dataset has swipe clips to judge;
  2. it gets at least --min-accuracy of the clips right (default 0.75, i.e. 15 of 20);
  3. every SKU with swipe clips gets at least one right (catches a new product that was not learned);
  4. it gets no more than --tolerance clips fewer right than the current model (default 1, seed noise).

Writes gate.json (default: next to the run's weights/ folder) and exits 0 on pass, 1 on fail.
"""

import argparse
import csv
import hashlib
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

import cv2
from annotate import normalize
from PIL import Image
from store import Store

CONF = 0.25  # same as evaluate.py, so gate scores line up with the README tables
BATCH = 32
VIDEO_SUFFIXES = {".mov", ".mp4", ".webm", ".mkv", ".avi", ".m4v"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def dataset_classes(dataset: Path) -> dict[str, str]:
    """Class id (as str) -> SKU, from the data.yaml that dataset.py materialize wrote."""
    classes: dict[str, str] = {}
    in_names = False
    for raw in (dataset / "data.yaml").read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        if not in_names:
            if line.strip() == "names:":
                in_names = True
            continue
        if not raw[0].isspace():
            break
        stripped = line.strip()
        if stripped.startswith("- "):
            classes[str(len(classes))] = stripped[2:].strip().strip("'\"")
            continue
        key, sep, val = stripped.partition(":")
        if sep:
            classes[key.strip()] = val.strip().strip("'\"")
    if not classes:
        raise ValueError(f"No classes found under 'names:' in {dataset / 'data.yaml'}")
    return classes


def swipe_clips(dataset: Path) -> list[tuple[str, Path]]:
    """(sku, video) for every clip under swipes/{sku}/."""
    root = dataset / "swipes"
    if not root.is_dir():
        return []
    return [
        (p.parent.name, p)
        for p in sorted(root.glob("*/*"))
        if p.suffix.lower() in VIDEO_SUFFIXES
    ]


def video_frames(path: Path):
    """Every frame of a video as an RGB image (OpenCV applies the iPhone rotation flag)."""
    cap = cv2.VideoCapture(str(path))
    try:
        while cap.grab():
            ok, bgr = cap.retrieve()
            if ok and bgr is not None:
                yield Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
    finally:
        cap.release()


def frame_batches(video: Path):
    """Every frame, normalized like the dataset, in lists of up to BATCH images."""
    batch: list[Image.Image] = []
    for im in video_frames(video):
        batch.append(normalize(im))
        if len(batch) == BATCH:
            yield batch
            batch = []
    if batch:
        yield batch


def _load_yolo(weights: Path):
    from ultralytics import YOLO

    return YOLO(str(weights))


def score(
    weights: Path,
    clips: list[tuple[str, Path]],
    classes: dict[str, str],
    *,
    load_model=_load_yolo,
) -> dict:
    """Per-clip votes and totals for one checkpoint on the given swipe clips."""
    model = load_model(weights)
    skus = set(classes.values())

    def to_sku(cls: int) -> str:
        # Pipeline-trained models name classes by SKU; the starter model uses v4 names, so fall back
        # to the class id, which follows the catalog in both.
        name = model.names.get(cls)
        return name if name in skus else classes.get(str(cls), f"class-{cls}")

    results, per_sku = [], {}
    for sku, video in clips:
        votes, frames, boxed = Counter(), 0, 0
        for batch in frame_batches(video):
            frames += len(batch)
            for r in model.predict(batch, conf=CONF, verbose=False):
                if len(r.boxes):
                    boxed += 1
                    i = int(r.boxes.conf.argmax())
                    votes[to_sku(int(r.boxes.cls[i]))] += float(r.boxes.conf[i])
        vote = votes.most_common(1)[0][0] if votes else None
        right = vote == sku
        results.append(
            {
                "clip": f"{sku}/{video.name}",
                "sku": sku,
                "vote": vote,
                "right": right,
                "frames": frames,
                "boxed": boxed,
            }
        )
        s = per_sku.setdefault(sku, {"clips": 0, "right": 0})
        s["clips"] += 1
        s["right"] += right

    right = sum(r["right"] for r in results)
    return {
        "weights": str(weights),
        "clips": len(results),
        "right": right,
        "accuracy": right / len(results) if results else 0.0,
        "per_sku": per_sku,
        "per_clip": results,
    }


def decide(
    candidate: dict, baseline: dict | None, *, min_accuracy: float, tolerance: int
) -> tuple[bool, list[str]]:
    """(passed, reasons). Pure, so the rules are unit-tested without a model."""
    if candidate["clips"] == 0:
        return False, ["no swipe clips in the dataset to judge the candidate on"]
    passed, reasons = True, []
    acc = f"{candidate['right']}/{candidate['clips']} swipe clips right ({candidate['accuracy']:.0%})"
    if candidate["accuracy"] < min_accuracy:
        passed = False
        reasons.append(f"{acc}, below the {min_accuracy:.0%} floor")
    else:
        reasons.append(f"{acc}, meets the {min_accuracy:.0%} floor")
    missed = sorted(sku for sku, s in candidate["per_sku"].items() if s["right"] == 0)
    if missed:
        passed = False
        reasons.append(f"gets none of the swipe clips right for: {', '.join(missed)}")
    if baseline is None:
        reasons.append("no published model to compare against")
    elif candidate["right"] < baseline["right"] - tolerance:
        passed = False
        reasons.append(
            f"regresses vs the current model ({candidate['right']} vs {baseline['right']} clips right, "
            f"tolerance {tolerance})"
        )
    else:
        reasons.append(
            f"current model gets {baseline['right']}/{baseline['clips']} on the same clips"
        )
    return passed, reasons


def _run_dir(weights: Path) -> Path:
    return weights.parent.parent if weights.parent.name == "weights" else weights.parent


def val_metrics(weights: Path) -> dict | None:
    """Best-epoch val metrics from the Ultralytics run's results.csv (runs/.../weights/best.pt -> runs/.../)."""
    results_csv = _run_dir(weights) / "results.csv"
    if not results_csv.is_file():
        return None
    with results_csv.open(encoding="utf-8") as f:
        rows = [
            {k.strip(): v.strip() for k, v in row.items()} for row in csv.DictReader(f)
        ]
    key = "metrics/mAP50-95(B)"
    rows = [r for r in rows if r.get(key)]
    if not rows:
        return None
    best = max(rows, key=lambda r: float(r[key]))
    return {
        "epoch": int(float(best["epoch"])),
        "epochs_run": len(rows),
        "mAP50": float(best["metrics/mAP50(B)"]),
        "mAP50-95": float(best[key]),
    }


def baseline_weights(store: Store, tmp: Path) -> tuple[str, Path] | None:
    """(version, local weights) of the published model, or None if nothing is published yet."""
    if not store.exists("models/latest.json"):
        return None
    latest = json.loads(store.get("models/latest.json"))
    path = tmp / "baseline.pt"
    store.download(latest["weights"], path)
    return latest["version"], path


def run(
    root: str,
    dataset: Path,
    weights: Path,
    *,
    min_accuracy: float = 0.75,
    tolerance: int = 1,
    load_model=_load_yolo,
) -> dict:
    classes = dataset_classes(dataset)
    clips = swipe_clips(dataset)
    candidate = (
        score(weights, clips, classes, load_model=load_model)
        if clips
        else {"clips": 0, "right": 0, "accuracy": 0.0, "per_sku": {}}
    )
    baseline = None
    with tempfile.TemporaryDirectory() as tmp:
        published = baseline_weights(Store(root), Path(tmp)) if clips else None
        if published is not None:
            version, path = published
            baseline = score(path, clips, classes, load_model=load_model) | {
                "version": version
            }
    passed, reasons = decide(
        candidate, baseline, min_accuracy=min_accuracy, tolerance=tolerance
    )
    return {
        "passed": passed,
        "reasons": reasons,
        "weights_sha256": sha256(weights),
        "dataset": dataset.name,
        "rules": {"min_accuracy": min_accuracy, "tolerance": tolerance, "conf": CONF},
        "val": val_metrics(weights),
        "candidate": candidate,
        "baseline": baseline,
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument(
        "root",
        help="Store root with models/latest.json (gs://<bucket> or a local directory)",
    )
    p.add_argument(
        "dataset",
        type=Path,
        help="Folder written by dataset.py materialize (data.yaml, swipes/)",
    )
    p.add_argument("weights", type=Path, help="Candidate best.pt")
    p.add_argument(
        "--min-accuracy",
        type=float,
        default=0.75,
        help="Swipe clip accuracy floor (default 0.75)",
    )
    p.add_argument(
        "--tolerance",
        type=int,
        default=1,
        help="Clips the candidate may trail the current model by",
    )
    p.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Where to write gate.json (default: next to weights/)",
    )
    a = p.parse_args()

    result = run(
        str(a.root),
        a.dataset,
        a.weights,
        min_accuracy=a.min_accuracy,
        tolerance=a.tolerance,
    )
    out = a.out or _run_dir(a.weights) / "gate.json"
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"Gate {'PASSED' if result['passed'] else 'FAILED'} ({out})")
    for reason in result["reasons"]:
        print(f"  - {reason}")
    if result["val"]:
        v = result["val"]
        print(
            f"  - val mAP50 {v['mAP50']:.3f}, mAP50-95 {v['mAP50-95']:.3f} (best epoch {v['epoch']})"
        )
    sys.exit(0 if result["passed"] else 1)


if __name__ == "__main__":
    main()
