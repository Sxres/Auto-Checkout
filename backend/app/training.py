# Retraining API (issue #16). POST /retrain runs ml/scripts/retrain.py on the GPU box as a background
# process; GET /retrain reports its progress from the lines it prints. GET /models reads only the store,
# so it also works on the capture API (Cloud Run), which has no ml group and refuses POST /retrain.

import importlib.util
import json
import re
import subprocess
import sys
import threading
from collections import deque
from pathlib import Path

from fastapi import APIRouter, HTTPException

from .storage import StoreDep, store_root

router = APIRouter()

REPO = Path(__file__).resolve().parents[2]
RETRAIN = REPO / "ml" / "scripts" / "retrain.py"
EPOCH = re.compile(r"^seed (\d+) epoch (\d+)/(\d+)")
VERSION = re.compile(r"^version (\S+)")

# shortcut: run state lives in this process, so a restart mid-run reports idle and a CLI run
# isn't seen; move it to the store if the box ever runs more than one API process.
_lock = threading.Lock()
_proc: subprocess.Popen | None = None
_status: dict = {}
_log: deque[str] = deque(maxlen=50)


def error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def _follow(proc: subprocess.Popen) -> None:
    for raw in proc.stdout:
        line = raw.rstrip().rpartition("\r")[2]  # progress bars redraw with \r; keep the last frame
        if not line:
            continue
        _log.append(line)
        if m := EPOCH.match(line):
            _status.update(seed=int(m[1]), epoch=int(m[2]), epochs=int(m[3]))
        elif m := VERSION.match(line):
            _status["version"] = m[1]


@router.post("/retrain", status_code=202)
def start_retrain() -> dict:
    global _proc
    if importlib.util.find_spec("ultralytics") is None:
        raise error(503, "retrain_unavailable", "Retraining runs on the GPU box, which has the ml group installed.")
    with _lock:
        if _proc is not None and _proc.poll() is None:
            raise error(409, "retrain_running", "A retrain is already running.")
        _status.clear()
        _log.clear()
        _proc = subprocess.Popen(
            [sys.executable, "-u", str(RETRAIN), store_root()],
            cwd=REPO,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        threading.Thread(target=_follow, args=(_proc,), daemon=True).start()
    return retrain_status()


@router.get("/retrain")
def retrain_status() -> dict:
    if _proc is None:
        state = "idle"
    else:
        code = _proc.poll()
        state = "running" if code is None else "done" if code == 0 else "failed"
    return {
        "state": state,
        "seed": _status.get("seed"),
        "epoch": _status.get("epoch"),
        "epochs": _status.get("epochs"),
        "version": _status.get("version"),
        "log": list(_log),
    }


@router.get("/models")
def list_models(store: StoreDep) -> list[dict]:
    """Every model's report.json, newest first, with `latest` marking the one the kiosk serves."""
    data, _ = store.get_with_etag("models/latest.json")
    live = json.loads(data)["version"] if data else None
    reports = [json.loads(store.get(k)) for k in store.keys("models/") if k.endswith("/report.json")]
    reports.sort(key=lambda r: r["version"], reverse=True)
    return [{**r, "latest": r["version"] == live} for r in reports]
