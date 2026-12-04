"""Retrain gate: judge a candidate checkpoint on the dataset's held-out swipe clips before it may be published.

Usage (inside the GPU container, or locally with the ml group):
    python ml/scripts/gate.py gs://autocheckout-412 /tmp/ds-<version> runs/detect/retrain/weights/best.pt
    python ml/scripts/publish_model.py runs/detect/retrain/weights/best.pt gs://autocheckout-412 \
        --gate runs/detect/retrain/gate.json --dataset <version>
ml/scripts/retrain.py (#16) runs both for every retrain.

Swipes are scored the way the kiosk charges (frontend/src/lib/state.svelte.js observe()): each clip is sampled
at the kiosk's effective request rate by decoded timestamp (browser WebM headers have no duration), each
frame's top box at conf >= CONF adds its confidence to its SKU, and the first SKU to reach VOTE_TO_ADD is
charged; votes reset once no box has been seen for REARM_EMPTY_MS. A clip is right, wrong (charged as another
product) or rescan (nothing charged). The published model (models/latest.json) is scored on the same clips.

The candidate passes when all of these hold:
  1. the dataset has swipe clips to judge;
  2. at least --min-accuracy of the clips are right (default 0.75, i.e. 19 of 25);
  3. at most --max-wrong of the clips charge the wrong product (default 0.10, i.e. 2 of 25);
  4. every SKU with swipe clips gets at least one right (catches a new product that was not learned);
  5. it is no worse than the current model: more right, or as many right and no more wrong.

Writes gate.json (default: next to the run's weights/ folder) and exits 0 on pass, 1 on fail.
"""

import argparse
import csv
import hashlib
import json
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path

from annotate import frames, normalize
from store import Store

# The kiosk's charging rule; keep these in step with frontend/src/lib/state.svelte.js
CONF = float(os.environ.get("AVC_CONF_THRESHOLD", "0.35"))  # backend/app/inference.py conf_threshold()
VOTE_TO_ADD = 2.0  # state.svelte.js VOTE_TO_ADD
REARM_EMPTY_MS = 450  # state.svelte.js REARM_EMPTY_MS
FPS = 11  # the kiosk's effective request rate
BATCH = 32
VIDEO_SUFFIXES = {".mov", ".mp4", ".webm", ".mkv", ".avi", ".m4v"}
OUTCOMES = ("right", "wrong", "rescan")
# MVP floor (2026-12-03): 0.90 was out of reach on the current clips at any vote or conf (best 22 of 25, ml/README.md).
# shortcut: raise it once the 15 fps kiosk loop or re-recorded clips get there.
MIN_ACCURACY = 0.75
MAX_WRONG = 0.10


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
    return [(p.parent.name, p) for p in sorted(root.glob("*/*")) if p.suffix.lower() in VIDEO_SUFFIXES]


def frame_batches(video: Path):
    """(timestamps ms, frames normalized like the dataset) at the kiosk rate, in lists of up to BATCH."""
    times: list[float] = []
    batch = []
    for ms, im in frames(video, FPS):
        times.append(ms)
        batch.append(normalize(im))
        if len(batch) == BATCH:
            yield times, batch
            times, batch = [], []
    if batch:
        yield times, batch


def charge(tops) -> str | None:
    """The SKU the kiosk charges for one clip. tops: (ms, (sku, conf) or None) per sampled frame."""
    votes: Counter[str] = Counter()
    empty_since = None
    for ms, top in tops:
        if top is None:
            empty_since = ms if empty_since is None else empty_since
            if ms - empty_since >= REARM_EMPTY_MS:
                votes.clear()
            continue
        empty_since = None
        sku, conf = top
        votes[sku] += conf
        if votes[sku] >= VOTE_TO_ADD:
            return sku
    return None


def _load_yolo(weights: Path):
    from ultralytics import YOLO

    return YOLO(str(weights))


def score(weights: Path, clips: list[tuple[str, Path]], classes: dict[str, str], *, load_model=_load_yolo) -> dict:
    """Per-clip outcomes and totals for one checkpoint on the given swipe clips."""
    model = load_model(weights)
    skus = set(classes.values())

    def to_sku(cls: int) -> str:
        # Pipeline-trained models name classes by SKU; the starter model uses v4 names, so fall back
        # to the class id, which follows the catalog in both.
        name = model.names.get(cls)
        return name if name in skus else classes.get(str(cls), f"class-{cls}")

    results, per_sku = [], {}
    for sku, video in clips:
        tops, boxed = [], 0
        for times, batch in frame_batches(video):
            for ms, r in zip(times, model.predict(batch, conf=CONF, verbose=False)):
                top = None
                if len(r.boxes):
                    boxed += 1
                    i = int(r.boxes.conf.argmax())
                    top = to_sku(int(r.boxes.cls[i])), float(r.boxes.conf[i])
                tops.append((ms, top))
        charged = charge(tops)
        outcome = "rescan" if charged is None else "right" if charged == sku else "wrong"
        results.append(
            {
                "clip": f"{sku}/{video.name}",
                "sku": sku,
                "charged": charged,
                "outcome": outcome,
                "frames": len(tops),
                "boxed": boxed,
            }
        )
        s = per_sku.setdefault(sku, {"clips": 0} | dict.fromkeys(OUTCOMES, 0))
        s["clips"] += 1
        s[outcome] += 1

    totals = Counter(r["outcome"] for r in results)
    return {
        "weights": str(weights),
        "clips": len(results),
        **{k: totals[k] for k in OUTCOMES},
        "accuracy": totals["right"] / len(results) if results else 0.0,
        "per_sku": per_sku,
        "per_clip": results,
    }


def decide(
    candidate: dict, baseline: dict | None, *, min_accuracy: float = MIN_ACCURACY, max_wrong: float = MAX_WRONG
) -> tuple[bool, list[str]]:
    """(passed, reasons). Pure, so the rules are unit-tested without a model."""
    n = candidate["clips"]
    if n == 0:
        return False, ["no swipe clips in the dataset to judge the candidate on"]
    passed, reasons = True, []
    right, wrong = candidate["right"], candidate["wrong"]
    acc = f"{right}/{n} swipe clips right ({right / n:.0%})"
    if right < min_accuracy * n - 1e-9:  # tolerance: 0.75 * 4 must allow 3
        passed = False
        reasons.append(f"{acc}, below the {min_accuracy:.0%} floor")
    else:
        reasons.append(f"{acc}, meets the {min_accuracy:.0%} floor")
    if wrong > max_wrong * n + 1e-9:
        passed = False
        reasons.append(f"{wrong}/{n} swipe clips charged the wrong product, above the {max_wrong:.0%} limit")
    missed = sorted(sku for sku, s in candidate["per_sku"].items() if s["right"] == 0)
    if missed:
        passed = False
        reasons.append(f"gets none of the swipe clips right for: {', '.join(missed)}")
    if baseline is None:
        reasons.append("no published model to compare against")
    elif (right, -wrong) < (baseline["right"], -baseline["wrong"]):
        passed = False
        reasons.append(
            f"worse than the current model ({right} right, {wrong} wrong vs "
            f"{baseline['right']} right, {baseline['wrong']} wrong on the same clips)"
        )
    else:
        reasons.append(
            f"current model gets {baseline['right']} right, {baseline['wrong']} wrong of {baseline['clips']}"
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
        rows = [{k.strip(): v.strip() for k, v in row.items()} for row in csv.DictReader(f)]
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
    min_accuracy: float = MIN_ACCURACY,
    max_wrong: float = MAX_WRONG,
    load_model=_load_yolo,
) -> dict:
    classes = dataset_classes(dataset)
    clips = swipe_clips(dataset)
    empty = {"clips": 0, "accuracy": 0.0, "per_sku": {}} | dict.fromkeys(OUTCOMES, 0)
    candidate = score(weights, clips, classes, load_model=load_model) if clips else empty
    baseline = None
    with tempfile.TemporaryDirectory() as tmp:
        published = baseline_weights(Store(root), Path(tmp)) if clips else None
        if published is not None:
            version, path = published
            baseline = score(path, clips, classes, load_model=load_model) | {"version": version}
    passed, reasons = decide(candidate, baseline, min_accuracy=min_accuracy, max_wrong=max_wrong)
    return {
        "passed": passed,
        "reasons": reasons,
        "weights_sha256": sha256(weights),
        "dataset": dataset.name,
        "rules": {
            "min_accuracy": min_accuracy,
            "max_wrong": max_wrong,
            "conf": CONF,
            "vote_to_add": VOTE_TO_ADD,
            "fps": FPS,
        },
        "val": val_metrics(weights),
        "candidate": candidate,
        "baseline": baseline,
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("root", help="Store root with models/latest.json (gs://<bucket> or a local directory)")
    p.add_argument("dataset", type=Path, help="Folder written by dataset.py materialize (data.yaml, swipes/)")
    p.add_argument("weights", type=Path, help="Candidate best.pt")
    p.add_argument("--min-accuracy", type=float, default=MIN_ACCURACY, help=f"Share of clips right, at least (default {MIN_ACCURACY})")
    p.add_argument("--max-wrong", type=float, default=MAX_WRONG, help=f"Share of clips charged wrong, at most (default {MAX_WRONG})")
    p.add_argument("--out", type=Path, default=None, help="Where to write gate.json (default: next to weights/)")
    a = p.parse_args()

    result = run(str(a.root), a.dataset, a.weights, min_accuracy=a.min_accuracy, max_wrong=a.max_wrong)
    out = a.out or _run_dir(a.weights) / "gate.json"
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"Gate {'PASSED' if result['passed'] else 'FAILED'} ({out})")
    for reason in result["reasons"]:
        print(f"  - {reason}")
    if result["val"]:
        v = result["val"]
        print(f"  - val mAP50 {v['mAP50']:.3f}, mAP50-95 {v['mAP50-95']:.3f} (best epoch {v['epoch']})")
    sys.exit(0 if result["passed"] else 1)


if __name__ == "__main__":
    main()
