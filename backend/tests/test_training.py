import asyncio
import json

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


def test_retrain_refused_without_vm_or_gpu(monkeypatch, tmp_path):
    monkeypatch.delenv("AVC_TRAIN_INSTANCE", raising=False)
    monkeypatch.setattr(training, "_local_gpu", lambda: False)
    response = call("POST", "/retrain", Store(str(tmp_path)))
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "retrain_unavailable"


def fake_vm(monkeypatch, status="TERMINATED", fail_start=False, stockout=False):
    calls = []

    def compute(method, suffix="", path=None):
        calls.append((method, path or suffix))
        if suffix == "/start":
            if fail_start:
                raise RuntimeError("403 Forbidden")
            return {"name": "op-1"}
        if path:  # the start operation's /wait
            assert path == "projects/p/zones/z/operations/op-1/wait"
            return {"status": "DONE"} | ({"error": {"errors": [{"code": "ZONE_RESOURCE_POOL_EXHAUSTED"}]}} if stockout else {})
        return {"status": status}

    monkeypatch.setenv("AVC_TRAIN_INSTANCE", "projects/p/zones/z/instances/avc-gpu")
    monkeypatch.setattr(training, "_compute", compute)
    return calls


def test_retrain_starts_the_vm_once(monkeypatch, tmp_path):
    calls, store = fake_vm(monkeypatch), Store(str(tmp_path))
    assert call("POST", "/retrain", store).status_code == 202
    assert ("POST", "/start") in calls
    assert call("GET", "/retrain", store).json()["state"] == "running"
    assert call("POST", "/retrain", store).status_code == 409  # a fresh claim stays running while the VM boots


def test_retrain_vm_start_failure_is_reported(monkeypatch, tmp_path):
    fake_vm(monkeypatch, fail_start=True)
    store = Store(str(tmp_path))
    response = call("POST", "/retrain", store)
    assert response.status_code == 502
    assert call("GET", "/retrain", store).json()["state"] == "failed"


def test_retrain_stockout_is_reported_at_once(monkeypatch, tmp_path):
    fake_vm(monkeypatch, stockout=True)
    store = Store(str(tmp_path))
    response = call("POST", "/retrain", store)
    assert response.status_code == 502
    assert "no GPU available in z" in response.json()["detail"]["message"]
    assert call("GET", "/retrain", store).json()["state"] == "failed"
    assert call("POST", "/retrain", store).status_code == 502  # tried again, not blocked by a stale claim


def test_run_lost_when_the_vm_stopped_without_finishing(monkeypatch, tmp_path):
    fake_vm(monkeypatch, status="TERMINATED")
    store = Store(str(tmp_path))
    old = training._status("running", ["seed 0 epoch 3/150"], seed=0, epoch=3, epochs=150) | {"updated": 0}
    store.put(training.STATUS, json.dumps(old).encode())
    body = call("GET", "/retrain", store).json()
    assert body["state"] == "failed" and body["epoch"] == 3 and "TERMINATED" in body["log"][-1]
    assert call("POST", "/retrain", store).status_code == 202  # a lost run doesn't block the next


def test_run_job_writes_progress_to_the_store(monkeypatch, tmp_path):
    script = tmp_path / "retrain.py"
    script.write_text("print('version V1'); print('seed 1 epoch 12/150 val_map50 0.912 [best]'); print('gate refused V1')")
    monkeypatch.setattr(training, "RETRAIN", script)
    store = Store(str(tmp_path / "store"))
    assert training.run_job(store) == 0
    body = json.loads(store.get(training.STATUS))
    assert (body["state"], body["seed"], body["epoch"], body["epochs"], body["version"]) == ("done", 1, 12, 150, "V1")
    assert body["log"][-1] == "gate refused V1"

def test_models_newest_first_with_latest_marked(tmp_path):
    store = Store(str(tmp_path))
    for v in ("20261201T000000Z", "20261203T000000Z"):
        store.put(f"models/{v}/report.json", json.dumps({"version": v, "gate": {"passed": True}}).encode())
    store.put("models/latest.json", json.dumps({"version": "20261201T000000Z"}).encode())
    body = call("GET", "/models", store).json()
    assert [(r["version"], r["latest"]) for r in body] == [("20261203T000000Z", False), ("20261201T000000Z", True)]


def test_models_empty_store(tmp_path):
    assert call("GET", "/models", Store(str(tmp_path))).json() == []


def stored_model(store, version, passed=True, weights=True):
    store.put(
        f"models/{version}/report.json",
        json.dumps({"version": version, "weights": f"models/{version}/best.pt", "dataset": "D", "gate": {"passed": passed}}).encode(),
    )
    if weights:
        store.put(f"models/{version}/best.pt", b"weights")


def test_promote_rolls_latest_back_to_a_stored_model(tmp_path):
    store = Store(str(tmp_path))
    stored_model(store, "V1")
    stored_model(store, "V2")
    store.put("models/latest.json", json.dumps({"version": "V2", "weights": "models/V2/best.pt"}).encode())
    response = call("POST", "/models/V1/promote", store)
    assert response.status_code == 200
    latest = json.loads(store.get("models/latest.json"))
    assert (latest["version"], latest["weights"], latest["dataset"], latest["replaced"]) == ("V1", "models/V1/best.pt", "D", "V2")
    assert [r["version"] for r in call("GET", "/models", store).json() if r["latest"]] == ["V1"]


def test_promote_refuses_unsafe_versions(tmp_path):
    store = Store(str(tmp_path))
    stored_model(store, "REFUSED", passed=False)
    stored_model(store, "NOWEIGHTS", weights=False)
    stored_model(store, "OK")
    store.put("models/latest.json", json.dumps({"version": "OK", "weights": "models/OK/best.pt"}).encode())

    def code(version):
        return call("POST", f"/models/{version}/promote", store).json()["detail"]["code"]

    assert code("REFUSED") == "gate_refused"
    assert code("NOWEIGHTS") == "weights_missing"
    assert code("MISSING") == "not_found"
    assert call("POST", "/models/..%2Flatest.json/promote", store).status_code == 404
    assert json.loads(store.get("models/latest.json"))["version"] == "OK"  # untouched


def test_promote_refused_while_a_retrain_runs(monkeypatch, tmp_path):
    fake_vm(monkeypatch, status="RUNNING")
    store = Store(str(tmp_path))
    stored_model(store, "V1")
    store.put(training.STATUS, json.dumps(training._status("running", [])).encode())
    response = call("POST", "/models/V1/promote", store)
    assert response.status_code == 409 and response.json()["detail"]["code"] == "retrain_running"
