import os
import secrets
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from prometheus_client.parser import text_string_to_metric_families

from app import main
from app.core.config import get_settings
from app.modules.observability.metrics import Metrics

PATH = "/internal/metrics"


@pytest.fixture
def credentials(tmp_path):
    token = secrets.token_urlsafe(32)
    token_file = tmp_path / "metrics-token"
    token_file.write_text(f"{token}\n", encoding="ascii")
    return token_file, {"Authorization": f"Bearer {token}"}


async def test_endpoint_only_accepts_dedicated_authorization(monkeypatch, credentials):
    token_file, headers = credentials
    get_settings.cache_clear()
    monkeypatch.setattr(main.settings, "observability_token_file", token_file)
    monkeypatch.setattr(main, "metrics", Metrics(enabled=True))
    async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://test") as client:
        for denied in ({}, {"Cookie": "bc_access_token=product-credentials"}, {"Authorization": "Bearer incorrect"}):
            assert (await client.get(PATH, headers=denied)).status_code == 404
        assert (await client.get(PATH, headers=list(headers.items()) * 2)).status_code == 404
        assert (await client.get(PATH, params={"token": headers["Authorization"].split()[1]})).status_code == 404
        successful = await client.get(PATH, headers=headers)
        openapi = (await client.get("/openapi.json")).json()
        assert PATH not in openapi["paths"]
        assert successful.status_code == 200
        assert successful.headers["content-type"].startswith("text/plain")
        assert successful.headers["cache-control"] == "no-store"
        assert "bracket_craft_socket_active_connections 0.0" in successful.text
        assert "process_cpu" not in successful.text
        assert "python_info" not in successful.text
        assert PATH not in successful.text
        assert headers["Authorization"] not in successful.text
        token_file.write_text("invalid", encoding="ascii")
        assert (await client.get(PATH, headers=headers)).status_code == 404
        token_file.unlink()
        assert (await client.get(PATH, headers=headers)).status_code == 404
        token_file.write_text(headers["Authorization"].split()[1], encoding="ascii")
        monkeypatch.setattr(main, "metrics", Metrics(enabled=False))
        assert (await client.get(PATH, headers=headers)).status_code == 404


def sample(payload: str, name: str):
    return next(
        (sample.value
         for family in text_string_to_metric_families(payload)
         for sample in family.samples if sample.name == name), None,
    )


@pytest.mark.skipif(sys.platform != "linux", reason="Uses Linux Uvicorn process replacement")
def test_two_api_processes_and_replacement_have_one_aggregate(credentials, tmp_path):
    token_file, headers = credentials
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    backend = Path(__file__).resolve().parents[1]
    env = {
        **os.environ,
        "APP_ENV": "development",
        "OBSERVABILITY_ENABLED": "true",
        "OBSERVABILITY_TOKEN_FILE": str(token_file),
        "PYTHONPATH": str(backend / "tests"),
        "TMPDIR": str(tmp_path),
    }
    env.pop("PROMETHEUS_MULTIPROC_DIR", None)
    with (tmp_path / "uvicorn.log").open("w+") as log:
        proc = subprocess.Popen(
            [sys.executable, "-m", "app.modules.observability.server", "observability_process:app",
             "--host", "127.0.0.1", "--port", str(port), "--workers", "2"],
            cwd=backend, env=env, stdout=log, stderr=subprocess.STDOUT,
        )
        try:
            with httpx.Client(
                base_url=f"http://127.0.0.1:{port}", headers={"Connection": "close"}, timeout=1,
            ) as client:
                pids = set()
                deadline = time.monotonic() + 18
                while time.monotonic() < deadline and len(pids) < 2 and proc.poll() is None:
                    try:
                        pids.add(client.post("/__test/active").json()["pid"])
                    except httpx.TransportError:
                        time.sleep(0.05)
                log.seek(0)
                assert len(pids) == 2, log.read()
                before = client.get(PATH, headers=headers).text
                assert sample(before, "bracket_craft_socket_active_connections") == 2
                assert sample(before, "bracket_craft_socket_connections_total") == 2
                assert 'pid="' not in before

                dead = min(pids)
                os.kill(dead, signal.SIGKILL)
                deadline = time.monotonic() + 18
                while time.monotonic() < deadline and proc.poll() is None:
                    try:
                        pid = client.get("/__test/process").json()["pid"]
                        after = client.get(PATH, headers=headers).text
                        if pid not in pids and sample(after, "bracket_craft_socket_active_connections") == 1:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.05)
                else:
                    log.seek(0)
                    pytest.fail(log.read())
                assert sample(after, "bracket_craft_socket_connections_total") == 2
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
