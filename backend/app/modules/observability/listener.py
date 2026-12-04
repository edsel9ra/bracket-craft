import socket
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import Thread

from fastapi import FastAPI
from uvicorn import Config, Server

from app.modules.observability.router import MetricsSource, metrics_router


def metrics_app(source: MetricsSource, token_file: Path | None) -> FastAPI:
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False)
    app.include_router(metrics_router(lambda: source, lambda: token_file))
    return app


@contextmanager
def private_listener(source: MetricsSource, token_file: Path | None, host: str, port: int) -> Iterator[None]:
    if not source.enabled:
        yield
        return

    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    with socket.create_server((host, port), family=family) as sock:
        server = Server(Config(metrics_app(source, token_file), access_log=False, proxy_headers=False,
                               ws="none", timeout_graceful_shutdown=1))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, name="observability", daemon=True)
        thread.start()
        try:
            yield
        finally:
            server.should_exit = True
            thread.join(timeout=2)
