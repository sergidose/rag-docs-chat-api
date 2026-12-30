"""What a service needs to run in production: API key, JSON logs, request ids and metrics."""

from __future__ import annotations

import hmac
import json
import logging
import os
import re
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.security import APIKeyHeader
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Histogram
from prometheus_client import generate_latest as render

log = logging.getLogger("service")
_header = APIKeyHeader(name="X-API-Key", auto_error=False)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": self.formatTime(record),
            "level": record.levelname,
            "message": record.getMessage(),
            **getattr(record, "fields", {}),
        }
        if record.exc_info:
            entry["error"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)


async def require_api_key(request: Request) -> None:
    """Check X-API-Key against API_KEYS. Several keys, split by commas, allow rotation."""
    keys: list[str] = request.app.state.api_keys
    given = await _header(request) or ""
    if keys and not any(hmac.compare_digest(given.encode(), key.encode()) for key in keys):
        raise HTTPException(401, "missing or wrong X-API-Key")


def install(app: FastAPI) -> CollectorRegistry:
    """Add logging, metrics and the /metrics endpoint. Returns the registry for more metrics."""
    if not log.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter())
        log.addHandler(handler)
        log.propagate = False
    log.setLevel(os.environ.get("LOG_LEVEL", "INFO").upper())
    app.state.api_keys = [k.strip() for k in os.environ.get("API_KEYS", "").split(",") if k.strip()]
    if not app.state.api_keys:
        log.warning("API_KEYS is not set: anyone who can reach this service can use it")

    registry = CollectorRegistry()
    requests = Counter(
        "http_requests_total", "Requests", ["method", "path", "status"], registry=registry
    )
    seconds = Histogram(
        "http_request_seconds", "Time to answer", ["method", "path"], registry=registry
    )

    @app.middleware("http")
    async def observe(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        sent = request.headers.get("X-Request-ID", "")
        request_id = sent if re.fullmatch(r"[\w.-]{1,64}", sent) else uuid.uuid4().hex
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            # The route template and not the real path, which could create endless metrics.
            path = getattr(request.scope.get("route"), "path", "unmatched")
            elapsed = time.perf_counter() - start
            requests.labels(request.method, path, status).inc()
            seconds.labels(request.method, path).observe(elapsed)
            if path not in ("/health", "/metrics"):
                # The content of the request is never logged: it may hold personal data.
                fields = {
                    "request_id": request_id,
                    "method": request.method,
                    "path": path,
                    "status": status,
                    "ms": round(elapsed * 1000, 1),
                }
                log.info("request", extra={"fields": fields})

    @app.get("/metrics", include_in_schema=False)
    def metrics() -> Response:
        return Response(render(registry), media_type=CONTENT_TYPE_LATEST)

    return registry
