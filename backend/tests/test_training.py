import asyncio
import json
import subprocess
import sys
import time

from httpx import ASGITransport, AsyncClient
from store import Store

from app import training
from app.main import app
from app.storage import get_store


def call(method, path, store=None):
    async def run():
        if store is not None:
            app.dependency_overrides[get_store] = lambda: store
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                return await client.request(method, path)
        finally:
            app.dependency_overrides.clear()

    return asyncio.run(run())


def test_retrain_refused_without_ml_group(monkeypatch):
    monkeypatch.setattr(training.importlib.util, "find_spec", lambda name: None)
    response = call("POST", "/retrain")
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "retrain_unavailable"


def test_retrain_conflict_while_running_then_reports_progress(monkeypatch):
    monkeypatch.setattr(training.importlib.util, "find_spec", lambda name: object())
    script = "import time; print('version V1'); print('seed 1 epoch 12/150 val_map50 0.912 [best]'); time.sleep(30)"
    proc = subprocess.Popen(
        [sys.executable, "-u", "-c", script], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )
    monkeypatch.setattr(training, "_proc", proc)
    training._status.clear()
    training._log.clear()
    try:
        training.threading.Thread(target=training._follow, args=(proc,), daemon=True).start()
        assert call("POST", "/retrain").status_code == 409
        deadline = time.monotonic() + 10
        while not training._status.get("epoch") and time.monotonic() < deadline:
            time.sleep(0.05)
        body = call("GET", "/retrain").json()
        assert body | {"log": None} == {
            "state": "running", "seed": 1, "epoch": 12, "epochs": 150, "version": "V1", "log": None
        }
    finally:
        proc.kill()
        proc.wait()
    assert call("GET", "/retrain").json()["state"] == "failed"


def test_models_newest_first_with_latest_marked(tmp_path):
    store = Store(str(tmp_path))
    for v in ("20261201T000000Z", "20261203T000000Z"):
        store.put(f"models/{v}/report.json", json.dumps({"version": v, "gate": {"passed": True}}).encode())
    store.put("models/latest.json", json.dumps({"version": "20261201T000000Z"}).encode())
    body = call("GET", "/models", store).json()
    assert [(r["version"], r["latest"]) for r in body] == [("20261203T000000Z", False), ("20261201T000000Z", True)]


def test_models_empty_store(tmp_path):
    assert call("GET", "/models", Store(str(tmp_path))).json() == []
