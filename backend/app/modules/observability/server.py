import argparse
import os
from collections.abc import Iterator
from contextlib import contextmanager
from tempfile import TemporaryDirectory

import uvicorn
from uvicorn.supervisors import Multiprocess

from app.core.config import get_settings


class MetricsSupervisor(Multiprocess):
    @contextmanager
    def clean_retired_gauges(self) -> Iterator[None]:
        from prometheus_client.multiprocess import mark_process_dead

        previous = tuple(self.processes)
        try:
            yield
        finally:
            for process in previous:
                if process.pid is not None and process.exitcode is not None:
                    mark_process_dead(process.pid)

    def keep_subprocess_alive(self) -> None:
        with self.clean_retired_gauges():
            super().keep_subprocess_alive()

    def restart_all(self) -> None:
        with self.clean_retired_gauges():
            super().restart_all()

    def handle_ttou(self) -> None:
        with self.clean_retired_gauges():
            super().handle_ttou()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("app")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--no-access-log", dest="access_log", action="store_false")
    parser.add_argument("--proxy-headers", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--forwarded-allow-ips")
    args = vars(parser.parse_args())
    if not get_settings().observability_enabled or args["workers"] <= 1:
        uvicorn.run(**args)
        return

    with TemporaryDirectory(prefix="bracket-craft-metrics-") as directory:
        os.environ["PROMETHEUS_MULTIPROC_DIR"] = directory
        config = uvicorn.Config(**args)
        with config.bind_socket() as server_socket:
            MetricsSupervisor(config, sockets=[server_socket]).run()


if __name__ == "__main__":
    main()
