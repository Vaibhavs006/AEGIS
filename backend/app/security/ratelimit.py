"""Fixed-window rate limiter keyed by client address. In-memory, per process."""

from __future__ import annotations

import threading
import time

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

WINDOW_SECONDS = 60.0


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: object, per_minute: int) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self.per_minute = per_minute
        self._hits: dict[str, tuple[float, int]] = {}
        self._lock = threading.Lock()

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        # Long-lived event streams and health probes are not counted.
        if request.url.path.endswith("/events") or request.url.path.endswith("/health"):
            return await call_next(request)
        client = request.client.host if request.client else "unknown"
        now = time.monotonic()
        with self._lock:
            start, count = self._hits.get(client, (now, 0))
            if now - start >= WINDOW_SECONDS:
                start, count = now, 0
            count += 1
            self._hits[client] = (start, count)
            if len(self._hits) > 10_000:
                self._hits = {k: v for k, v in self._hits.items() if now - v[0] < WINDOW_SECONDS}
        if count > self.per_minute:
            retry = max(1, int(WINDOW_SECONDS - (now - start)))
            return JSONResponse(
                {"error": "rate_limited", "detail": f"limit is {self.per_minute} requests per minute"},
                status_code=429,
                headers={"Retry-After": str(retry)},
            )
        return await call_next(request)
