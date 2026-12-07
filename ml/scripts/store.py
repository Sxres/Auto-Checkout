"""The bucket layout under a local directory or a GCS bucket, by object key (issue #12).

Kept apart from annotate.py so the capture API (#14) can reuse it with the default
dependencies only: no cv2/numpy/ultralytics here, and google-cloud-storage is imported
lazily for GCS.
"""

import logging
import shutil
from datetime import UTC, datetime
from pathlib import Path


class PreconditionFailed(Exception):
    """A conditional write failed its precondition (GCS 412, or local if_none_match on an existing key)."""


class Store:
    """The bucket layout under a local directory or a GCS bucket ("gs://bucket"), by object key."""

    def __init__(self, root: str):
        self.bucket = root.removeprefix("gs://").strip("/") if root.startswith("gs://") else None
        if self.bucket:
            from google.cloud import storage

            # STORAGE_EMULATOR_HOST switches the client to a local emulator (tests, local runs).
            self.gcs = storage.Client()
        else:
            self.dir = Path(root)

    def get(self, key: str) -> bytes:
        if self.bucket:
            return self.gcs.bucket(self.bucket).blob(key).download_as_bytes()
        return (self.dir / key).read_bytes()

    def get_or_none(self, key: str) -> bytes | None:
        """Read a key in a single round-trip; returns None when absent."""
        if self.bucket:
            from google.api_core import exceptions

            try:
                return self.gcs.bucket(self.bucket).blob(key).download_as_bytes()
            except exceptions.NotFound:
                return None
        path = self.dir / key
        if not path.is_file():
            return None
        return path.read_bytes()

    def get_with_etag(self, key: str) -> tuple[bytes | None, str | None]:
        """(bytes, generation) for a conditional read; (None, None) if the key is missing. Local has no generation."""
        if self.bucket:
            from google.api_core import exceptions

            blob = self.gcs.bucket(self.bucket).get_blob(key)
            if blob is None:
                return None, None
            for _ in range(3):
                try:
                    # Pin the download to the generation we read, so data and token always match.
                    return blob.download_as_bytes(if_generation_match=blob.generation), str(blob.generation)
                except exceptions.PreconditionFailed:
                    blob = self.gcs.bucket(self.bucket).get_blob(key)
                    if blob is None:
                        return None, None
            raise PreconditionFailed(key)
        path = self.dir / key
        if not path.is_file():
            return None, None
        return path.read_bytes(), None

    def put(self, key: str, data: bytes, *, if_match: str | None = None, if_none_match: str | None = None) -> None:
        """Write a key. if_match (GCS generation) makes it a conditional update; if_none_match="*" creates
        only if absent. A failed precondition raises PreconditionFailed. The local store ignores if_match."""
        if if_none_match not in (None, "*"):
            raise ValueError("if_none_match must be '*' or None")
        if self.bucket:
            from google.api_core import exceptions

            kwargs = {}
            if if_match is not None:
                kwargs["if_generation_match"] = int(if_match)
            if if_none_match is not None:
                kwargs["if_generation_match"] = 0
            try:
                self.gcs.bucket(self.bucket).blob(key).upload_from_string(data, **kwargs)
            except exceptions.PreconditionFailed as exc:
                raise PreconditionFailed(key) from exc
            except exceptions.GoogleAPICallError as exc:
                response = getattr(exc, "response", None)
                logging.getLogger("store").error(
                    "GCS write %s failed: %s", key, response.text if response is not None else exc
                )
                raise
        else:
            path = self.dir / key
            if if_none_match == "*" and path.exists():
                raise PreconditionFailed(key)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

    def keys(self, prefix: str) -> list[str]:
        if self.bucket:
            return [blob.name for blob in self.gcs.list_blobs(self.bucket, prefix=prefix)]
        files = (p.relative_to(self.dir).as_posix() for p in (self.dir / prefix.rpartition("/")[0]).rglob("*"))
        return sorted(k for k in files if k.startswith(prefix) and (self.dir / k).is_file())

    def exists(self, key: str) -> bool:
        if self.bucket:
            return self.gcs.bucket(self.bucket).blob(key).exists()
        return (self.dir / key).is_file()

    def delete(self, key: str) -> None:
        """Delete a key if present; no-op when absent."""
        if self.bucket:
            from google.api_core import exceptions

            try:
                self.gcs.bucket(self.bucket).blob(key).delete()
            except exceptions.NotFound:
                pass
            return
        path = self.dir / key
        if path.is_file():
            path.unlink()

    def download(self, key: str, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        if self.bucket:
            self.gcs.bucket(self.bucket).blob(key).download_to_filename(str(path))
        else:
            shutil.copyfile(self.dir / key, path)

    def upload(self, path: Path, key: str) -> None:
        if self.bucket:
            self.gcs.bucket(self.bucket).blob(key).upload_from_filename(str(path))
        else:
            (self.dir / key).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, self.dir / key)

    def signed_post(self, key: str, *, content_type: str, min_bytes: int, max_bytes: int, expires_in: int) -> dict:
        """A signed GCS POST policy: the browser uploads straight to the bucket (fields first, file last)."""
        import google.auth
        from google.auth.transport import requests as auth_requests

        credentials, _ = google.auth.default()
        kwargs = {}
        if hasattr(credentials, "sign_bytes"):
            kwargs["credentials"] = credentials
        else:
            # Cloud Run / GCE metadata credentials can't sign locally; IAM signBlob does it for them.
            credentials.refresh(auth_requests.Request())
            kwargs["service_account_email"] = credentials.service_account_email
            kwargs["access_token"] = credentials.token
        return self.gcs.generate_signed_post_policy_v4(
            self.bucket,
            key,
            expiration=expires_in,
            conditions=[["content-length-range", min_bytes, max_bytes]],
            fields={"Content-Type": content_type},
            **kwargs,
        )


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")