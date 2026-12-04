import re
from collections.abc import Callable
from hmac import compare_digest
from pathlib import Path
from typing import Protocol

from fastapi import APIRouter, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST

from app.modules.observability.http import METRICS_PATH

TOKEN = re.compile(rb"[A-Za-z0-9_-]{32,512}")
NO_STORE = {"Cache-Control": "no-store"}


class MetricsSource(Protocol):
    enabled: bool

    def render(self) -> bytes: ...


def read_token(path: Path | None) -> bytes | None:
    try:
        if path is None or not path.is_file():
            return None
        with path.open("rb") as stream:
            data = stream.read(515)
    except OSError:
        return None
    token = data.removesuffix(b"\n").removesuffix(b"\r")
    return token if TOKEN.fullmatch(token) else None


def authorized(request: Request, token_file: Path | None) -> bool:
    headers = [value for key, value in request.headers.raw if key.lower() == b"authorization"]
    if len(headers) != 1 or request.scope["query_string"]:
        return False
    scheme, _, supplied = headers[0].partition(b" ")
    if scheme.lower() != b"bearer" or not TOKEN.fullmatch(supplied):
        return False
    expected = read_token(token_file)
    return expected is not None and compare_digest(supplied, expected)


def metrics_router(get_metrics: Callable[[], MetricsSource], get_token_file: Callable[[], Path | None]) -> APIRouter:
    router = APIRouter(include_in_schema=False)

    @router.get(METRICS_PATH)
    def scrape(request: Request) -> Response:
        metrics = get_metrics()
        if not metrics.enabled or not authorized(request, get_token_file()):
            return Response(status_code=404, headers=NO_STORE)
        return Response(metrics.render(), headers={**NO_STORE, "Content-Type": CONTENT_TYPE_LATEST})

    return router
