from collections.abc import Callable, Mapping
from time import monotonic

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.modules.observability.metrics import Metrics

METRICS_PATH = "/internal/metrics"
HTTP_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE", "CONNECT"})


def route_label(scope: Scope, templates: Mapping[int, str]) -> str:
    if scope["path"] == "/socket.io" or scope["path"].startswith("/socket.io/"):
        return "socket_transport"
    route = scope.get("route")
    return templates.get(id(route)) or getattr(route, "path_format", None) or "unmatched"


class MetricsHTTPMiddleware:
    def __init__(
        self, app: ASGIApp, metrics: Callable[[], Metrics], *,
        templates: Mapping[int, str] | None = None, clock: Callable[[], float] = monotonic,
    ) -> None:
        self.app = app
        self.metrics = metrics
        self.clock = clock
        self.templates = templates or {}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        metrics = self.metrics()
        if scope["type"] != "http" or not metrics.enabled or scope["path"] == METRICS_PATH:
            await self.app(scope, receive, send)
            return

        started = self.clock()
        method = scope["method"] if scope["method"] in HTTP_METHODS else "OTHER"
        label = route_label(scope, self.templates)
        result = "aborted"

        async def observe_send(message: Message) -> None:
            nonlocal label, result
            if message["type"] == "http.response.start":
                label = route_label(scope, self.templates)
                status = message["status"]
                if 100 <= status < 600 and status != 499:
                    result = f"{status // 100}xx"
            await send(message)

        try:
            await self.app(scope, receive, observe_send)
        except Exception:
            if result == "aborted":
                result = "5xx"
            raise
        finally:
            metrics.observe_http(method, label, result, self.clock() - started)
