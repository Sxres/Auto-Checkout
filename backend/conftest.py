import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

# The capture API imports the shared Store as a top-level module (ml/scripts/store.py);
# make it importable here the same way ml/tests/conftest.py does for the pipeline scripts.
sys.path.insert(0, str(Path(__file__).parents[1] / "ml" / "scripts"))


@pytest.fixture(scope="session")
def gcs_emulator():
    """fake-gcs-server in Docker: unlike the pure-Python emulators it enforces generation
    preconditions (412), which the catalog's conditional-write tests need. -public-host makes
    object mediaLinks point at the mapped port; downloads otherwise follow the container's
    internal 0.0.0.0 address and hang."""
    started = subprocess.run(
        ["docker", "run", "-d", "--rm", "-p", "127.0.0.1:4443:4443", "fsouza/fake-gcs-server",
         "-scheme", "http", "-port", "4443", "-public-host", "127.0.0.1:4443"],
        capture_output=True,
        text=True,
        check=True,
    )
    container = started.stdout.strip()
    host = "http://127.0.0.1:4443"
    try:
        deadline = time.monotonic() + 30
        while True:
            try:
                with urllib.request.urlopen(f"{host}/storage/v1/b", timeout=1) as response:
                    if response.status == 200:
                        break
            except OSError:
                pass
            if time.monotonic() > deadline:
                raise RuntimeError("fake-gcs-server did not become ready")
            time.sleep(0.2)
        yield host
    finally:
        subprocess.run(["docker", "rm", "-f", container], capture_output=True, check=False)


@pytest.fixture(scope="session")
def gcs_signing_credentials():
    """A throwaway service-account key so signed POST policies sign locally, with no IAM call."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from google.oauth2 import service_account

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    return service_account.Credentials.from_service_account_info(
        {
            "type": "service_account",
            "project_id": "test",
            "private_key_id": "test",
            "private_key": pem,
            "client_email": "test@test.iam.gserviceaccount.com",
            "client_id": "test",
            "token_uri": "https://oauth2.googleapis.com/token",
        }
    )


@pytest.fixture(autouse=True)
def _reset_catalog_cache():
    # /recognize caches the catalog by store root; emulator buckets are fresh per test, so
    # clear caches before and after each test to avoid serving stale state.
    from app.captures import reset_capture_caches
    from app.catalog import reset_catalog
    from app.review import reset_review_caches

    reset_catalog()
    reset_capture_caches()
    reset_review_caches()
    yield
    reset_catalog()
    reset_capture_caches()
    reset_review_caches()