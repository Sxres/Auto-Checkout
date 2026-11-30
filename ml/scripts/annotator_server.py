"""Eventarc HTTP target for the annotator (issue #12): GCS raw/ uploads -> captures/{id}/.

A bucket notification publishes raw/ object.finalized events to Pub/Sub; Eventarc delivers them
as a Pub/Sub push envelope whose message.data is the base64 GCS object resource (bucket, name).
A bare object JSON body is also accepted (used by the tests). The notification filters to raw/;
anything else is acknowledged and ignored here too. Runs on Cloud Run (infra/annotator.Dockerfile).
"""

import base64
import json
import logging

from annotate import annotate
from fastapi import FastAPI, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool
from store import Store

app = FastAPI(title="Auto Vision Checkout annotator")
logger = logging.getLogger("annotator")


@app.post("/", status_code=204)
async def handle_event(request: Request) -> Response:
    body = await request.json()
    logger.info("event: %s", json.dumps(body)[:600])
    # Eventarc may deliver the GCS object as a Pub/Sub push envelope (message.data), the Pub/Sub
    # message itself (data), a CloudEvent data object, or a bare object JSON. Normalize to the object.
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
        return Response(status_code=204)  # not a raw upload: ack so Eventarc does not retry
    try:
        manifest = await run_in_threadpool(annotate, Store(f"gs://{obj['bucket']}"), parts[1])
    except Exception:
        logger.exception("Annotation failed for %s", obj.get("name"))
        return Response(status_code=500)  # Eventarc retries; annotate overwrites, so a rerun is safe
    print(json.dumps(manifest))  # Cloud Logging
    return Response(status_code=204)