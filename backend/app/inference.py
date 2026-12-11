# Loads our trained YOLO model and asks it what it can see in a photo.
# The heavy ML library is only imported when we actually need it, so the API still starts
# on machines that don't have it installed.
#
# Issue #21: AVC_MODEL_PATH accepts either a local checkpoint path (ml/model/best.pt) or
# a pointer JSON (gs://<bucket>/models/latest.json or a local models/latest.json). In
# pointer mode a background thread polls every 60 s, downloads/loads/warms up any new
# version off the request path, reloads catalog.json, and swaps the predictor atomically.

import json
import logging
import os
import re
import shutil
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from PIL import Image
from store import Store

from .catalog import reload_catalog, reset_catalog

logger = logging.getLogger(__name__)


# Raised when there's no model to use: the weights file is missing, or the ML libraries
# aren't installed. The API catches it and says "recognition is unavailable" instead of crashing.
class ModelUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class RawDetection:
    class_id: int
    confidence: float
    box: tuple[float, float, float, float]  # x1, y1, x2, y2 in image pixels


class Predictor(Protocol):
    def predict(self, image: Image.Image) -> list[RawDetection]: ...


PredictorLoader = Callable[[Path, float], Predictor]


def raw_model_path() -> str:
    return os.environ.get("AVC_MODEL_PATH", "ml/model/best.pt")


def model_path() -> Path:
    return Path(raw_model_path())


def conf_threshold() -> float:
    # High enough to drop spurious boxes and weak wrong-class detections on fast swipes, while keeping
    # detections in [0.55, 0.60) eligible for low-confidence review flagging (AVC_LOW_CONFIDENCE=0.6).
    # The retrain gate (ml/scripts/gate.py) reads the same variable, so it charges swipes like the kiosk.
    return float(os.environ.get("AVC_CONF_THRESHOLD", "0.45"))


def use_openvino() -> bool:
    # CPU box: serve an OpenVINO export of the checkpoint. 16 ms vs 50 ms a frame on the c3-standard-8 with
    # the same swipe outcomes (64/70 right at 15 fps). The export must keep dynamic shapes: a fixed 640x640
    # input letterboxes 16:9 frames differently from torch and charged 3 more swipes wrong.
    return os.environ.get("AVC_OPENVINO", "").lower() in ("1", "true", "yes")


def openvino_dir(weights: Path) -> Path:
    return weights.with_name(f"{weights.stem}_openvino_model")


def poll_interval_seconds() -> float:
    return float(os.environ.get("AVC_MODEL_POLL_SECONDS", "60"))


def model_cache_dir() -> Path:
    default = Path(tempfile.gettempdir()) / "avc-models"
    return Path(os.environ.get("AVC_MODEL_CACHE_DIR", str(default)))


def parse_pointer(raw: str) -> tuple[str, str] | None:
    """Return (store_root, pointer_key) when raw is a latest.json pointer, else None."""
    if raw.startswith("gs://"):
        rest = raw.removeprefix("gs://")
        bucket, _, key = rest.partition("/")
        if not bucket or not key or not key.endswith(".json"):
            raise ModelUnavailable(
                f"GCS AVC_MODEL_PATH must point to a .json manifest (e.g. gs://<bucket>/models/latest.json), got {raw!r}."
            )
        return f"gs://{bucket}", key

    if raw.endswith(".json"):
        path = Path(raw)
        store_env = os.environ.get("AVC_STORE")
        if store_env and not store_env.startswith("gs://"):
            try:
                rel = path.resolve().relative_to(Path(store_env).resolve()).as_posix()
                return store_env, rel
            except ValueError:
                pass
        if path.parent.name == "models":
            return str(path.parent.parent), f"models/{path.name}"
        return str(path.parent), path.name

    return None


def warm_up_predictor(predictor: Predictor) -> None:
    # Loading the checkpoint and the first CUDA inference together take ~50s. Running one
    # dummy frame off the request path keeps that wait out of customer scans.
    predictor.predict(Image.new("RGB", (640, 640)))


class YoloPredictor:
    def __init__(self, weights: Path, conf: float) -> None:
        if not weights.is_file():
            raise ModelUnavailable(
                f"Model weights not found at {weights}. Set AVC_MODEL_PATH to a valid checkpoint."
            )
        try:
            from ultralytics import YOLO

            if use_openvino():
                exported = openvino_dir(weights)
                if not (exported / "metadata.yaml").is_file():  # exported once per checkpoint (~5 s)
                    YOLO(str(weights)).export(format="openvino", dynamic=True)
                self._model = YOLO(str(exported), task="detect")
            else:
                self._model = YOLO(str(weights))
        except ImportError as exc:
            raise ModelUnavailable(
                "The ml dependency group is not installed. Run: uv sync --group ml"
            ) from exc
        except Exception as exc:
            raise ModelUnavailable(f"Could not load checkpoint {weights}: {exc}") from exc
        self._conf = conf
        self._lock = threading.Lock()

    def predict(self, image: Image.Image) -> list[RawDetection]:
        with self._lock:
            result = self._model.predict(image, conf=self._conf, verbose=False)[0]
        detections = []
        for box in result.boxes:
            x1, y1, x2, y2 = (float(v) for v in box.xyxy[0].tolist())
            detections.append(
                RawDetection(
                    class_id=int(box.cls.item()),
                    confidence=float(box.conf.item()),
                    box=(x1, y1, x2, y2),
                )
            )
        return detections


class ModelReloader:
    """Watches a store's models/latest.json pointer and hot-swaps warmed predictors."""

    def __init__(
        self,
        store: Store,
        pointer_key: str,
        conf: float,
        *,
        loader: PredictorLoader | None = None,
        cache_dir: Path | None = None,
        poll_interval: float = 60.0,
    ) -> None:
        self.store = store
        self.pointer_key = pointer_key
        self.conf = conf
        self._loader = loader
        self.cache_dir = cache_dir if cache_dir is not None else model_cache_dir()
        self.poll_interval = poll_interval

        self._lock = threading.Lock()
        self._refresh_lock = threading.Lock()
        self._predictor: Predictor | None = None
        self._version: str | None = None
        self._last_error: str | None = None
        self._attempted = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def version(self) -> str | None:
        with self._lock:
            return self._version

    def current(self) -> Predictor:
        with self._lock:
            predictor = self._predictor
            last_error = self._last_error
        if predictor is not None:
            return predictor
        raise ModelUnavailable(last_error or f"No model loaded from {self.pointer_key}.")

    def _safe_filename(self, version: str) -> str:
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", version).strip("._")
        return f"{safe or 'model'}.pt"

    def _prune_old_weights(self, keep: Path) -> None:
        for path in self.cache_dir.glob("*.pt"):
            if path == keep:
                continue
            try:
                path.unlink()
            except OSError:
                pass
        for path in self.cache_dir.glob("*_openvino_model"):
            if path != openvino_dir(keep):
                shutil.rmtree(path, ignore_errors=True)

    def check_once(self, *, raise_on_error: bool = False) -> bool:
        """Check latest.json once. Downloads, warms up, reloads catalog, and swaps if changed."""
        if not self._refresh_lock.acquire(blocking=False):
            return False
        tmp_path: Path | None = None
        try:
            self._attempted = True
            data, _ = self.store.get_with_etag(self.pointer_key)
            if data is None:
                raise ModelUnavailable(f"Model pointer not found at {self.pointer_key}.")

            doc = json.loads(data)
            if not isinstance(doc, dict):
                raise ModelUnavailable(f"Invalid model pointer at {self.pointer_key}: expected JSON object.")
            version = doc.get("version")
            weights = doc.get("weights")
            if not isinstance(version, str) or not version.strip():
                raise ModelUnavailable(f"Invalid model pointer at {self.pointer_key}: missing version.")
            if not isinstance(weights, str) or not weights.strip():
                raise ModelUnavailable(f"Invalid model pointer at {self.pointer_key}: missing weights.")

            with self._lock:
                if version == self._version and self._predictor is not None:
                    return False

            self.cache_dir.mkdir(parents=True, exist_ok=True)
            dest = self.cache_dir / self._safe_filename(version)
            tmp_path = self.cache_dir / f".{dest.name}.{threading.get_ident()}.tmp"
            self.store.download(weights, tmp_path)
            os.replace(tmp_path, dest)
            tmp_path = None

            factory = self._loader if self._loader is not None else YoloPredictor
            new_predictor = factory(dest, self.conf)
            warm_up_predictor(new_predictor)
            reload_catalog()

            with self._lock:
                self._predictor = new_predictor
                self._version = version
                self._last_error = None

            self._prune_old_weights(dest)
            logger.info("Loaded model version %s from %s", version, weights)
            return True
        except Exception as exc:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
            with self._lock:
                if self._predictor is None:
                    self._last_error = str(exc)
            logger.error("Failed to reload model from %s: %s", self.pointer_key, exc)
            if raise_on_error:
                if isinstance(exc, ModelUnavailable):
                    raise
                raise ModelUnavailable(f"Failed to load model from {self.pointer_key}: {exc}") from exc
            return False
        finally:
            self._refresh_lock.release()

    def _poll_loop(self) -> None:
        while not self._stop.wait(self.poll_interval):
            self.check_once()

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._poll_loop, name="model-reloader", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            thread = self._thread
            self._thread = None
        if thread is not None and thread.is_alive():
            thread.join(timeout=5.0)


_state_lock = threading.Lock()
_load_lock = threading.Lock()
_predictor: Predictor | None = None
_predictor_key: tuple[str, float] | None = None
_reloader: ModelReloader | None = None


def _get_or_create_reloader(raw: str, conf: float) -> ModelReloader | None:
    global _predictor, _predictor_key, _reloader
    parsed = parse_pointer(raw)
    if parsed is None:
        return None
    store_root, pointer_key = parsed
    key = (raw, conf)
    old_reloader: ModelReloader | None = None
    with _state_lock:
        if _reloader is not None and _predictor_key == key:
            return _reloader
        old_reloader = _reloader
        _predictor = None
        _reloader = ModelReloader(
            Store(store_root),
            pointer_key,
            conf,
            poll_interval=poll_interval_seconds(),
        )
        _predictor_key = key
        reloader = _reloader
    if old_reloader is not None:
        old_reloader.stop()
    return reloader


# Loading the model is slow, so we keep the one we already loaded and reuse it for every scan.
# In local-file mode it reloads only if AVC_MODEL_PATH or AVC_CONF_THRESHOLD changes;
# in pointer mode (latest.json) the background ModelReloader handles version updates.
def get_predictor() -> Predictor:
    global _predictor, _predictor_key, _reloader
    raw = raw_model_path()
    conf = conf_threshold()
    reloader = _get_or_create_reloader(raw, conf)
    if reloader is not None:
        if not reloader._attempted:
            reloader.check_once(raise_on_error=True)
        return reloader.current()

    key = (raw, conf)
    with _state_lock:
        if _predictor is not None and _predictor_key == key:
            return _predictor
    # Serialize the slow load: concurrent first requests wait instead of double-loading CUDA.
    with _load_lock:
        with _state_lock:
            if _predictor is not None and _predictor_key == key:
                return _predictor
            old_reloader = _reloader
            _reloader = None
        if old_reloader is not None:
            old_reloader.stop()
        predictor = YoloPredictor(Path(raw), conf)
        with _state_lock:
            _predictor = predictor
            _predictor_key = key
        reset_catalog()  # a new model may know a different catalog (#20)
        return predictor


def model_loaded() -> bool:
    """Whether this process holds a loaded model, without trying to load one (for monitoring, #27)."""
    with _state_lock:
        predictor, reloader = _predictor, _reloader
    if predictor is not None:
        return True
    if reloader is None:
        return False
    with reloader._lock:
        return reloader._predictor is not None


def get_model_version() -> str | None:
    with _state_lock:
        reloader = _reloader
    return reloader.version if reloader is not None else None


def start_model_watcher() -> None:
    """Startup hook: load & warm up the model, and start the latest.json poller if in pointer mode."""
    try:
        reloader = _get_or_create_reloader(raw_model_path(), conf_threshold())
    except ModelUnavailable as exc:
        logger.warning("Recognition unavailable at startup: %s", exc)
        return

    if reloader is not None:
        if not reloader.check_once():
            logger.warning("Recognition unavailable at startup; will keep polling %s", reloader.pointer_key)
        reloader.start()
        return

    try:
        warm_up_predictor(get_predictor())
    except ModelUnavailable as exc:
        logger.warning("Recognition unavailable at startup: %s", exc)


def stop_model_watcher() -> None:
    with _state_lock:
        reloader = _reloader
    if reloader is not None:
        reloader.stop()


def reset_predictor() -> None:
    global _predictor, _predictor_key, _reloader
    with _state_lock:
        old_reloader = _reloader
        _predictor = None
        _predictor_key = None
        _reloader = None
    if old_reloader is not None:
        old_reloader.stop()
    reset_catalog()
