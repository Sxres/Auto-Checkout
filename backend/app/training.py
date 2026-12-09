# Retraining API (issues #16 and #28). A retrain runs ml/scripts/retrain.py and keeps its progress in the
# store (training/status.json), so whichever API serves GET /retrain sees it:
#   - Capture API (Cloud Run), AVC_TRAIN_INSTANCE set: POST /retrain starts the L4 training VM, which runs
#     `python -m app.training` on boot and powers off when it ends (infra/train-startup.sh.tftpl).
#   - A machine with a CUDA GPU (the RTX 4060 laptop): POST /retrain runs the job in a thread.
#   - Anywhere else (the CPU recognition VM, CI): POST /retrain answers 503.
# GET /models reads only the store, so it works everywhere.

import importlib.util
import json
import os
import re
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path

from fastapi import APIRouter, HTTPException
from store import PreconditionFailed, Store

from .storage import StoreDep, get_store, store_root

router = APIRouter()

REPO = Path(__file__).resolve().parents[2]
RETRAIN = REPO / "ml" / "scripts" / "retrain.py"
STATUS = "training/status.json"
EPOCH = re.compile(r"^seed (\d+) epoch (\d+)/(\d+)")
VERSION = re.compile(r"^version (\S+)")
# A VM boots in about a minute; a run still marked running this long after its last update, on a VM that
# is not running, died without saying so (out of L4 stock, image pull failed, killed).
STALE_S = 180

_thread: threading.Thread | None = None  # the local run (laptop mode)


def error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def _instance() -> str | None:
    return os.environ.get("AVC_TRAIN_INSTANCE")  # projects/{p}/zones/{z}/instances/{name}


def _compute(method: str, suffix: str = "", path: str | None = None) -> dict:
    """Compute REST call on the training VM (or on `path`) with the service account's credentials (no gcloud)."""
    import google.auth
    from google.auth.transport.requests import AuthorizedSession

    creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    url = f"https://compute.googleapis.com/compute/v1/{path or _instance() + suffix}"
    r = AuthorizedSession(creds).request(method, url)
    r.raise_for_status()
    return r.json()


def _local_gpu() -> bool:
    if importlib.util.find_spec("torch") is None:
        return False
    import torch

    return torch.cuda.is_available()


def _status(state: str, log: list[str], **progress) -> dict:
    keys = ("seed", "epoch", "epochs", "version")
    return {"state": state} | {k: progress.get(k) for k in keys} | {"log": log, "updated": time.time()}


def run_job(store: Store) -> int:
    """Run retrain.py, writing its progress to the store on every epoch line and at the end."""
    log: deque[str] = deque(maxlen=50)
    progress: dict = {}

    def save(state: str = "running") -> None:
        store.put(STATUS, json.dumps(_status(state, list(log), **progress)).encode())

    save()
    proc = subprocess.Popen(
        [sys.executable, "-u", str(RETRAIN), store_root()],
        cwd=REPO,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    for raw in proc.stdout:
        print(raw, end="", flush=True)  # the VM's serial console keeps the full log
        line = raw.rstrip().rpartition("\r")[2]  # progress bars redraw with \r; keep the last frame
        if not line:
            continue
        log.append(line)
        if m := EPOCH.match(line):
            progress.update(seed=int(m[1]), epoch=int(m[2]), epochs=int(m[3]))
            save()
        elif m := VERSION.match(line):
            progress["version"] = m[1]
            save()
    code = proc.wait()
    save("done" if code == 0 else "failed")
    return code


def _read(store: Store) -> tuple[dict | None, str | None]:
    data, etag = store.get_with_etag(STATUS)
    return (json.loads(data) if data else None), etag


def _died(status: dict) -> str | None:
    """Why a run marked running is in fact dead, or None while it may still be alive."""
    if _instance():
        if time.time() - status["updated"] < STALE_S:
            return None
        vm = _compute("GET")["status"]
        return None if vm in ("PROVISIONING", "STAGING", "RUNNING") else f"the training VM is {vm}"
    if _thread is None or not _thread.is_alive():
        return "the API restarted during the run"
    return None


@router.post("/retrain", status_code=202)
def start_retrain(store: StoreDep) -> dict:
    global _thread
    mode = "vm" if _instance() else "local" if _local_gpu() else None
    if mode is None:
        raise error(503, "retrain_unavailable", "Retraining runs on the training VM, started by the capture API.")
    status, etag = _read(store)
    if status and status["state"] == "running" and not _died(status):
        raise error(409, "retrain_running", "A retrain is already running.")
    if mode == "vm" and (vm := _compute("GET")["status"]) != "TERMINATED":
        raise error(409, "retrain_running", f"The training VM is {vm}; try again once it has stopped.")
    claim = _status("running", ["starting the training VM" if mode == "vm" else "starting"])
    try:  # the conditional write makes two clicks start one run
        store.put(STATUS, json.dumps(claim).encode(), **({"if_none_match": "*"} if status is None else {"if_match": etag}))
    except PreconditionFailed:
        raise error(409, "retrain_running", "A retrain is already running.") from None
    if mode == "vm":
        try:
            op = _compute("POST", "/start")
            # /start only queues the boot; an L4 stockout fails it seconds later. Wait (at most 2 min,
            # the API's cap) so the console says so now instead of "run lost" 3 minutes on.
            zone = _instance().rsplit("/instances/", 1)[0]
            op = _compute("POST", path=f"{zone}/operations/{op['name']}/wait")
            if errors := op.get("error", {}).get("errors"):
                stockout = any("RESOURCE_POOL_EXHAUSTED" in e.get("code", "") for e in errors)
                raise RuntimeError(
                    f"no GPU available in {zone.rpartition('/')[2]} right now; try again in a few minutes"
                    if stockout
                    else errors[0].get("message", errors[0].get("code"))
                )
        except Exception as e:  # noqa: BLE001 - auth, network or API error alike: report it and free the claim
            store.put(STATUS, json.dumps(_status("failed", [f"could not start the training VM: {e}"])).encode())
            raise error(502, "train_vm_start_failed", f"Could not start the training VM: {e}") from None
    else:
        _thread = threading.Thread(target=run_job, args=(store,), daemon=True)
        _thread.start()
    return claim


@router.get("/retrain")
def retrain_status(store: StoreDep) -> dict:
    status, _ = _read(store)
    if status is None:
        return _status("idle", [])
    if status["state"] == "running" and (why := _died(status)):
        return status | {"state": "failed", "log": [*status["log"], f"run lost: {why}"]}
    return status


@router.get("/models")
def list_models(store: StoreDep) -> list[dict]:
    """Every model's report.json, newest first, with `latest` marking the one the kiosk serves."""
    data, _ = store.get_with_etag("models/latest.json")
    live = json.loads(data)["version"] if data else None
    reports = [json.loads(store.get(k)) for k in store.keys("models/") if k.endswith("/report.json")]
    reports.sort(key=lambda r: r["version"], reverse=True)
    return [{**r, "latest": r["version"] == live} for r in reports]


MODEL_VERSION = re.compile(r"[A-Za-z0-9._-]{1,64}")


@router.post("/models/{version}/promote")
def promote_model(version: str, store: StoreDep) -> dict:
    """Roll the kiosk to a stored model: point models/latest.json at it. The recognition VM polls the pointer."""
    report = store.get_or_none(f"models/{version}/report.json") if MODEL_VERSION.fullmatch(version) else None
    if report is None:
        raise error(404, "not_found", f"Model {version} not found.")
    report = json.loads(report)
    if not (report.get("gate") or {}).get("passed"):
        raise error(409, "gate_refused", f"Model {version} failed the swipe gate, so it cannot go live.")
    if not store.exists(report["weights"]):
        raise error(409, "weights_missing", f"Model {version} has no weights in the store.")
    # A running retrain gates against the live model and publishes at the end, which would undo this.
    status, _ = _read(store)
    if status and status["state"] == "running" and not _died(status):
        raise error(409, "retrain_running", "A retrain is running; roll back once it has finished.")
    data, _ = store.get_with_etag("models/latest.json")
    previous = json.loads(data)["version"] if data else None
    latest = {
        "version": version,
        "weights": report["weights"],
        "dataset": report.get("dataset"),
        "promoted_at": time.time(),
        "replaced": previous,
    }
    store.put("models/latest.json", json.dumps(latest, indent=2).encode())
    return latest


if __name__ == "__main__":  # the training VM: python -m app.training (from backend/)
    sys.exit(run_job(get_store()))
