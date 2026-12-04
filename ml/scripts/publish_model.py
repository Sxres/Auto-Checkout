"""Publish a trained YOLO checkpoint into the store and point models/latest.json at it (issue #21).

Usage:
    # A retrain: only publishes if gate.py passed for exactly these weights
    uv run python ml/scripts/publish_model.py runs/detect/retrain/weights/best.pt gs://autocheckout-412 \
        --gate runs/detect/retrain/gate.json --dataset 20261203T120000Z
    # The starter checkpoint (no swipe-clip dataset to gate it on yet)
    uv run python ml/scripts/publish_model.py ml/model/best.pt gs://autocheckout-412 --force

Uploads weights first, then report.json, and updates models/latest.json last so a running
recognition server never observes a pointer whose weights have not landed yet.
Default dependencies only — no torch/ultralytics needed.
"""

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from store import Store, now


class GateRefused(Exception):
    """The weights have no passed gate result, so they must not become the live model."""


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check_gate(weights_path: Path, gate: dict | None, *, force: bool) -> dict:
    """The gate record for report.json, or GateRefused if these weights may not be published."""
    if force:
        reasons = ["published with --force, without a swipe-clip gate"]
        if gate is not None:
            reasons.append(
                f"gate result was {'passed' if gate.get('passed') else 'FAILED'}"
            )
        return {"passed": True, "forced": True, "reasons": reasons, "baseline": None}
    if gate is None:
        raise GateRefused(
            "No gate result: run ml/scripts/gate.py and pass --gate gate.json (or --force)."
        )
    if gate.get("weights_sha256") != sha256(weights_path):
        raise GateRefused(
            "gate.json was produced for different weights than the ones being published."
        )
    if not gate.get("passed"):
        raise GateRefused(
            "Gate failed:\n" + "\n".join(f"  - {r}" for r in gate.get("reasons", []))
        )
    return gate_record(gate)


def gate_record(gate: dict) -> dict:
    """The gate summary stored in report.json, passed or not."""
    baseline = gate.get("baseline")
    swipes = ("clips", "right", "wrong", "rescan", "accuracy")
    return {
        "passed": bool(gate.get("passed")),
        "forced": False,
        "reasons": gate.get("reasons", []),
        "baseline": baseline.get("version") if baseline else None,
        # .get: a gate.json from before the kiosk-rule gate (#16) has no wrong/rescan counts
        "candidate_swipes": {k: gate["candidate"].get(k) for k in (*swipes, "per_sku")},
        "baseline_swipes": {k: baseline.get(k) for k in swipes} if baseline else None,
        "rules": gate.get("rules"),
    }


def publish(
    weights_path: Path,
    root: str,
    *,
    version: str | None = None,
    dataset: str = "v4",
    notes: str = "",
    gate: dict | None = None,
    force: bool = False,
    promote: bool = True,
    extra: dict | None = None,
) -> dict | None:
    """Upload the weights and report.json; point models/latest.json at them only if promote.
    promote=False keeps a refused model with its gate scores (#16). extra is merged into report.json."""
    if not weights_path.is_file():
        raise FileNotFoundError(f"Weights file not found: {weights_path}")
    # refuse before uploading anything
    record = check_gate(weights_path, gate, force=force) if promote else gate_record(gate)

    store = Store(root)
    version = version or datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    weights_key = f"models/{version}/best.pt"
    report_key = f"models/{version}/report.json"

    # Upload weights before updating latest.json so the box never fetches a missing object.
    store.upload(weights_path, weights_key)

    report = {
        "version": version,
        "dataset": dataset,
        "weights": weights_key,
        "weights_sha256": sha256(weights_path),
        "published_at": now(),
        "notes": notes,
        "val": gate.get("val") if gate else None,
        "gate": record,
        **(extra or {}),
    }
    store.put(report_key, json.dumps(report, indent=2).encode())
    if not promote:
        return None

    latest = {
        "version": version,
        "weights": weights_key,
        "dataset": dataset,
    }
    store.put("models/latest.json", json.dumps(latest, indent=2).encode())
    return latest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("weights", type=Path, help="Local path to best.pt")
    parser.add_argument(
        "root", help="Target store root (gs://<bucket> or local directory)"
    )
    parser.add_argument(
        "--gate",
        type=Path,
        default=None,
        help="gate.json written by ml/scripts/gate.py",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Publish without a passed gate (starter model only)",
    )
    parser.add_argument(
        "--version", default=None, help="Model version ID (default: UTC timestamp)"
    )
    parser.add_argument(
        "--dataset", default="v4", help="Dataset version label (default: v4)"
    )
    parser.add_argument(
        "--notes", default="", help="Short description stored in report.json"
    )
    args = parser.parse_args()

    gate = json.loads(args.gate.read_text(encoding="utf-8")) if args.gate else None
    try:
        latest = publish(
            args.weights,
            args.root,
            version=args.version,
            dataset=args.dataset,
            notes=args.notes,
            gate=gate,
            force=args.force,
        )
    except GateRefused as exc:
        print(f"Not published. {exc}", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(latest, indent=2))


if __name__ == "__main__":
    main()
