"""Retrain on the GPU box (issue #16): build the dataset, train 3 seeds, gate on the swipes, publish.

Usage: uv run --group ml python ml/scripts/retrain.py ROOT [--seeds 0 1 2] [--work DIR]

ROOT is gs://bucket or a local directory with the bucket layout (ml/README.md). Every `ready` capture
goes into a new dataset version; each seed trains with ml/configs/train.yaml and is scored on every
swipe clip the way the kiosk charges (gate.py); the seed with the most clips right is gated against
the current models/latest.json on the same clips.
publish_model.py always writes models/{version}/best.pt and report.json, and latest.json only if
the gate passes, last, because the box hot-swaps on it (#21). Prints one line per epoch and one per
seed, which POST /retrain (backend/app/training.py) parses for progress.
"""

import argparse
import json
import os
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

import gate
import motion_blur
from dataset import build, materialize
from publish_model import publish
from store import Store

REPO = Path(__file__).resolve().parents[2]
CFG = REPO / "ml" / "configs" / "train.yaml"
BASE = "yolo11s.pt"  # baked into the GPU image at /app (infra/gpu.Dockerfile); downloaded on first use elsewhere
# Box-only overrides, kept out of train.yaml so laptop runs stay comparable with past results.
# One CPU stays free for the main process (3 workers on the 4-vCPU training VM). Linux only: Windows spawns each worker as a process that loads all of
# torch, and 8 of them exhausted the paging file on the laptop (WinError 1455), so it keeps train.yaml's 2.
OVERRIDES = {"cache": "ram"} | ({"workers": min(8, max(2, (os.cpu_count() or 4) - 1))} if os.name == "posix" else {})


def train(data: Path, seed: int, project: Path) -> tuple[Path, int, float]:
    """(best.pt, epochs run, val mAP50 of best.pt) for one seed."""
    from ultralytics import YOLO

    motion_blur.install()  # swipe frames are blurred; train.yaml alone has no blur (#32)
    model = YOLO(BASE)
    in_epoch = False  # the final validation of best.pt fires on_fit_epoch_end again; skip it

    def epoch_start(_):
        nonlocal in_epoch
        in_epoch = True

    def epoch_end(t):
        nonlocal in_epoch
        if not in_epoch:
            return
        in_epoch = False
        best = " [best]" if t.best_fitness == t.fitness else ""
        m50 = (t.metrics or {}).get("metrics/mAP50(B)", 0.0)
        print(f"seed {seed} epoch {t.epoch + 1}/{t.epochs} val_map50 {m50:.3f}{best}", flush=True)

    model.add_callback("on_train_epoch_start", epoch_start)
    model.add_callback("on_fit_epoch_end", epoch_end)
    metrics = model.train(
        cfg=str(CFG), data=str(data), seed=seed, project=str(project), name=f"seed{seed}", **OVERRIDES
    )
    return Path(model.trainer.best), model.trainer.epoch + 1, float(metrics.box.map50)


def swipe_line(s: dict) -> str:
    return f"swipes {s['right']} right {s['wrong']} wrong {s['rescan']} rescan of {s['clips']}"


def strip(d: dict) -> dict:
    return {k: v for k, v in d.items() if k != "weights"}  # local paths mean nothing in the report


def retrain(root: str, seeds: list[int], work: Path) -> dict:
    start = time.monotonic()
    store = Store(root)
    version = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    print(f"version {version}", flush=True)
    work = work / version  # materialize refuses an existing folder
    m = build(store, version)
    print(f"dataset {version}: {json.dumps(m['counts'])}", flush=True)
    data = work / "data"
    materialize(store, version, data)

    runs = []
    for seed in seeds:
        weights, epochs, m50 = train(data / "data.yaml", seed, work / "runs")
        runs.append({"seed": seed, "epochs": epochs, "val_map50": round(m50, 4), "weights": weights})
        print(f"seed {seed} done: {epochs} epochs, val_map50 {m50:.3f}", flush=True)
    # Pick on the swipes, not val mAP50: on 2026-12-03 the seeds were within 0.01 mAP50 of each other but
    # 13, 14 and 18 swipes right, and mAP50 picked the 13. Choosing on the clips that also gate is mildly
    # optimistic; there are too few clips to hold some out.
    classes, clips = gate.dataset_classes(data), gate.swipe_clips(data)
    for r in runs:
        r["swipes"] = gate.score(r["weights"], clips, classes)
        print(f"seed {r['seed']} {swipe_line(r['swipes'])}", flush=True)
    picked = max(runs, key=lambda r: (r["swipes"]["right"], -r["swipes"]["wrong"], r["val_map50"]))

    # The full gate re-scores the picked seed and compares it with the current latest on the same clips.
    result = gate.run(root, data, picked["weights"])
    if result["baseline"]:
        print(f"latest {result['baseline']['version']} {swipe_line(result['baseline'])}", flush=True)

    extra = {
        "images": sum(sum(m["counts"][split].values()) for split in ("train", "val")),  # labelled frames
        "seeds": [strip(r) | {"swipes": strip(r["swipes"])} for r in runs],
        "picked_seed": picked["seed"],
        "minutes": round((time.monotonic() - start) / 60, 1),
    }
    publish(picked["weights"], root, version=version, dataset=version, gate=result, promote=result["passed"], extra=extra)
    print(f"gate {'passed: published' if result['passed'] else 'refused'} {version}", flush=True)
    for reason in result["reasons"]:
        print(f"  - {reason}", flush=True)
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("root")
    p.add_argument("--seeds", type=int, nargs="+", default=[0, 1, 2])
    p.add_argument("--work", type=Path, default=Path(tempfile.gettempdir()) / "avc-retrain")
    a = p.parse_args()
    retrain(a.root, a.seeds, a.work)
