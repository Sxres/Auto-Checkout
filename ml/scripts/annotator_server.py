"""Pub/Sub push HTTP target for the annotator (issue #12): GCS raw/ uploads -> captures/{id}/.

A bucket notification publishes raw/ object.finalized events to Pub/Sub; a push subscription
delivers them as a Pub/Sub push envelope whose message.data is the base64 GCS object resource
(bucket, name). A bare object JSON body is also accepted (used by the tests). The notification
filters to raw/; anything else is acknowledged and ignored here too. Runs on Cloud Run
(infra/annotator.Dockerfile).
"""

import base64
import json
import logging

from annotate import annotate
from fastapi import FastAPI, Request
from fastapi.responses import Response
from google.api_core.exceptions import NotFound
from starlette.concurrency import run_in_threadpool
from store import Store

app = FastAPI(title="Auto Vision Checkout annotator")
logger = logging.getLogger("annotator")


@app.post("/", status_code=204)
async def handle_event(request: Request) -> Response:
    body = await request.json()
    logger.info("event: %s", json.dumps(body)[:600])
    # Accept a Pub/Sub push envelope (message.data), a bare message (data), a CloudEvent data
    # object, or a bare GCS object JSON. Normalize to the object.
    obj = body
    message = body.get("message")
    if isinstance(message, dict) and message.get("data"):
        obj = json.loads(base64.b64decode(message["data"]))
    elif isinstance(body.get("data"), str):
        obj = json.loads(base64.b64decode(body["data"]))
    elif isinstance(body.get("data"), dict):
        obj = body["data"]
    parts = obj.get("name", "").split("/")
    if len(parts) != 3 or parts[0] != "raw":
        return Response(status_code=204)  # not a raw upload: ack so Pub/Sub does not retry
    try:
        manifest = await run_in_threadpool(annotate, Store(f"gs://{obj['bucket']}"), parts[1])
    except (ValueError, FileNotFoundError, NotFound):
        # Permanent input error (unreadable video, missing capture.json, etc.): ack to avoid retries.
        logger.exception("Permanent annotation failure for %s; acknowledging without retry", obj.get("name"))
        return Response(status_code=204)
    except Exception:
        logger.exception("Annotation failed for %s", obj.get("name"))
        return Response(status_code=500)  # transient failure: Pub/Sub retries with backoff (capped by retention)
    print(json.dumps(manifest))  # Cloud Logging
    return Response(status_code=204)